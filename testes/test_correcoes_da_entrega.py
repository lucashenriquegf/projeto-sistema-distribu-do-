"""Testes das correções feitas antes da entrega (parecer de 01/12/2026).

Cobrem o histórico das tentativas, a tarefa reservada sem tentativa e o
adaptador RabbitMQ (prazo da volta do coordenador e publicação após conexão
perdida). O adaptador é testado com um canal falso, sem broker.
"""

from __future__ import annotations

import copy
import json
import time

import pika
import pytest

from conftest import AmbienteDeTeste, montar_csv
from peptiflow.configuracao import ConfiguracaoDaMensageria
from peptiflow.dominio.modelos import SituacaoDaTarefa, SituacaoDaTentativa
from peptiflow.infraestrutura.mensageria.barramento_rabbitmq import BarramentoRabbitMq


def _tarefa_unica(ambiente: AmbienteDeTeste, envio):
    return ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]


def _situacao_da_tentativa(ambiente: AmbienteDeTeste, identificador: str) -> SituacaoDaTentativa:
    return ambiente.nucleo.repositorio_de_tentativas.obter(identificador).situacao


def test_resposta_duplicada_nao_altera_a_tentativa_aceita(ambiente: AmbienteDeTeste):
    worker = ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(2))
    worker.processar_tudo(ambiente.barramento)
    duplicata = copy.deepcopy(ambiente.barramento.respostas_pendentes()[0])
    ambiente.barramento.entregar_respostas()
    tentativa = _tarefa_unica(ambiente, envio).identificador_da_tentativa_valida

    ambiente.nucleo.roteador.tratar(duplicata)

    assert _situacao_da_tentativa(ambiente, tentativa) is SituacaoDaTentativa.ACEITA
    assert ambiente.eventos.filtrar("RespostaDescartada")


def test_resposta_atrasada_nao_altera_a_tentativa_expirada(ambiente: AmbienteDeTeste):
    worker_b = ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = _tarefa_unica(ambiente, envio)
    tentativa_antiga = tarefa.identificador_da_tentativa_valida
    fila_do_worker = f"peptiflow.worker.{tarefa.identificador_do_worker}"
    mensagem_perdida = ambiente.barramento.descartar_fila(fila_do_worker)[0]

    ambiente.envelhecer_tentativas(segundos=600)
    ambiente.nucleo.supervisor.executar_ronda()
    worker_b.processador.processar(mensagem_perdida)
    ambiente.barramento.entregar_respostas()

    assert _situacao_da_tentativa(ambiente, tentativa_antiga) is SituacaoDaTentativa.EXPIRADA


def test_falha_ao_gravar_a_tentativa_devolve_a_tarefa_para_pendente(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    repositorio = ambiente.nucleo.repositorio_de_tentativas
    inserir_original = repositorio.inserir

    def falhar_uma_vez(tentativa):
        repositorio.inserir = inserir_original
        raise RuntimeError("banco indisponível entre a reserva e a tentativa")

    repositorio.inserir = falhar_uma_vez

    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = _tarefa_unica(ambiente, envio)
    assert envio.tarefas_despachadas == 0
    assert tarefa.situacao is SituacaoDaTarefa.PENDENTE
    assert tarefa.tentativas_realizadas == 0

    relatorio = ambiente.nucleo.supervisor.executar_ronda()
    ambiente.processar_e_responder()

    assert relatorio.tarefas_despachadas == 1
    assert _tarefa_unica(ambiente, envio).situacao is SituacaoDaTarefa.CONCLUIDA


class _CanalFalso:
    """Canal Pika mínimo: entrega uma mensagem a cada `intervalo` segundos, sem fim."""

    def __init__(self, intervalo: float = 0.05, falhas_ao_publicar: int = 0) -> None:
        self.is_open = True
        self._intervalo = intervalo
        self._falhas_ao_publicar = falhas_ao_publicar
        self.publicadas: list[bytes] = []
        self.confirmadas: list[int] = []
        self.cancelado = False

    def consume(self, queue, inactivity_timeout, auto_ack):
        etiqueta = 0
        while True:
            time.sleep(min(self._intervalo, inactivity_timeout))
            etiqueta += 1
            metodo = type("Metodo", (), {"delivery_tag": etiqueta})()
            yield metodo, None, json.dumps({"tipo": "sinal"}).encode()

    def basic_ack(self, delivery_tag):
        self.confirmadas.append(delivery_tag)

    def basic_nack(self, delivery_tag, requeue):
        pass

    def cancel(self):
        self.cancelado = True

    def basic_publish(self, exchange, routing_key, body, properties, mandatory):
        if self._falhas_ao_publicar:
            self._falhas_ao_publicar -= 1
            self.is_open = False
            raise pika.exceptions.StreamLostError("conexão ociosa fechada pelo broker")
        self.publicadas.append(body)


def _barramento_com(canal: _CanalFalso, canal_novo: _CanalFalso | None = None) -> BarramentoRabbitMq:
    barramento = BarramentoRabbitMq(ConfiguracaoDaMensageria(tentativas_de_conexao=1))
    barramento._canal = canal

    def reabrir():
        barramento._canal = canal_novo or canal
        barramento._canal.is_open = True

    barramento._abrir_canal = reabrir
    return barramento


def test_volta_do_coordenador_respeita_o_prazo_com_mensagens_sem_parar():
    canal = _CanalFalso(intervalo=0.05)
    barramento = _barramento_com(canal)

    inicio = time.monotonic()
    tratadas = barramento.consumir_respostas_por_tempo(lambda mensagem: None, segundos=0.5)
    duracao = time.monotonic() - inicio

    assert duracao < 1.5
    assert tratadas > 0
    assert canal.cancelado


def test_volta_do_coordenador_respeita_o_limite_de_mensagens():
    canal = _CanalFalso(intervalo=0.0)
    barramento = _barramento_com(canal)

    tratadas = barramento.consumir_respostas_por_tempo(
        lambda mensagem: None, segundos=30, maximo_de_mensagens=5
    )

    assert tratadas == 5


def test_publicacao_reconecta_uma_vez_quando_a_conexao_ociosa_caiu():
    canal_morto = _CanalFalso(falhas_ao_publicar=1)
    canal_novo = _CanalFalso()
    barramento = _barramento_com(canal_morto, canal_novo)

    barramento.publicar_tarefa("peptiflow.worker.worker-b", {"identificador_da_tarefa": "t1"})

    assert canal_morto.publicadas == []
    assert len(canal_novo.publicadas) == 1


def test_publicacao_sobe_o_erro_se_a_segunda_tentativa_tambem_falha():
    canal_morto = _CanalFalso(falhas_ao_publicar=1)
    outro_canal_morto = _CanalFalso(falhas_ao_publicar=1)
    barramento = _barramento_com(canal_morto, outro_canal_morto)

    with pytest.raises(pika.exceptions.StreamLostError):
        barramento.publicar_tarefa("peptiflow.worker.worker-b", {"identificador_da_tarefa": "t1"})
