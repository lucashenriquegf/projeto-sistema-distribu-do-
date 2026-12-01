"""Apoio dos testes: núcleo em memória, workers simulados e CSV de exemplo."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import pytest

from peptiflow.aplicacao.protocolo import montar_sinal_de_atividade
from peptiflow.configuracao import (
    Configuracao,
    ConfiguracaoDaMensageria,
    ConfiguracaoDoCoordenador,
    ConfiguracaoDoWorker,
)
from peptiflow.dominio.eventos import PublicadorDeEventos
from peptiflow.dominio.modelos import CapacidadeDoWorker, Worker, agora
from peptiflow.extracao.extrator_simulado import ExtratorSimulado
from peptiflow.extracao.processador_de_tarefas import ProcessadorComExtrator
from peptiflow.infraestrutura.observabilidade.auditoria import ColetorDeEventos
from peptiflow.montagem import montar_nucleo_em_memoria

VERSAO_DO_MODELO = "simulado-v1"


def montar_configuracao(
    tamanho_do_lote: int = 2,
    tentativas_maximas: int = 3,
    tempo_limite_da_tarefa_em_segundos: int = 60,
    limite_sem_sinal_em_segundos: int = 30,
    estrategia_de_balanceamento: str = "menor_carga",
) -> Configuracao:
    return Configuracao(
        mensageria=ConfiguracaoDaMensageria(),
        coordenador=ConfiguracaoDoCoordenador(
            tamanho_do_lote=tamanho_do_lote,
            tentativas_maximas=tentativas_maximas,
            tempo_limite_da_tarefa_em_segundos=tempo_limite_da_tarefa_em_segundos,
            limite_sem_sinal_em_segundos=limite_sem_sinal_em_segundos,
            estrategia_de_balanceamento=estrategia_de_balanceamento,
            memoria_por_residuo_mb=0.5,
            comprimento_maximo_da_sequencia=100,
            sequencias_maximas_por_execucao=1000,
        ),
        worker=ConfiguracaoDoWorker(versao_do_modelo=VERSAO_DO_MODELO, tipo_de_extrator="simulado"),
    )


@dataclass
class WorkerSimulado:
    """Worker de teste: consome a própria fila do barramento em memória."""

    identificador: str
    nome_da_fila: str
    capacidade: CapacidadeDoWorker
    processador: ProcessadorComExtrator

    def processar_tudo(self, barramento) -> int:
        return barramento.entregar_tarefas(self.nome_da_fila)

    def processar_uma(self, barramento) -> int:
        return barramento.entregar_tarefas(self.nome_da_fila, quantidade=1)


class AmbienteDeTeste:
    def __init__(self, configuracao: Configuracao) -> None:
        self.eventos = ColetorDeEventos()
        publicador = PublicadorDeEventos()
        publicador.inscrever(self.eventos)
        self.nucleo = montar_nucleo_em_memoria(configuracao, publicador)
        self.barramento = self.nucleo.barramento
        self.barramento.consumir_respostas(self.nucleo.roteador.tratar)
        self.workers: dict[str, WorkerSimulado] = {}

    def registrar_worker(
        self,
        identificador: str,
        memoria_gpu_mb: int = 12288,
        tamanho_maximo_do_lote: int = 32,
        comprimento_maximo_da_sequencia: int = 100,
        versoes_do_modelo: tuple[str, ...] = (VERSAO_DO_MODELO,),
    ) -> WorkerSimulado:
        nome_da_fila = f"peptiflow.worker.{identificador}"
        capacidade = CapacidadeDoWorker(
            memoria_gpu_mb=memoria_gpu_mb,
            tamanho_maximo_do_lote=tamanho_maximo_do_lote,
            comprimento_maximo_da_sequencia=comprimento_maximo_da_sequencia,
            versoes_do_modelo=versoes_do_modelo,
        )
        self.nucleo.registro_de_workers.registrar_sinal(
            montar_sinal_de_atividade(
                identificador_do_worker=identificador,
                nome_da_fila=nome_da_fila,
                capacidade={
                    "memoria_gpu_mb": memoria_gpu_mb,
                    "tamanho_maximo_do_lote": tamanho_maximo_do_lote,
                    "comprimento_maximo_da_sequencia": comprimento_maximo_da_sequencia,
                    "versoes_do_modelo": list(versoes_do_modelo),
                },
            )
        )
        processador = ProcessadorComExtrator(
            identificador_do_worker=identificador,
            barramento=self.barramento,
            extrator=ExtratorSimulado(versao_do_modelo=VERSAO_DO_MODELO),
        )
        self.barramento.consumir_tarefas(nome_da_fila, processador.processar)
        worker = WorkerSimulado(identificador, nome_da_fila, capacidade, processador)
        self.workers[identificador] = worker
        return worker

    def enviar_csv(self, conteudo: bytes, solicitante: str = "pesquisador-a"):
        return self.nucleo.servico_de_execucoes.receber_envio(solicitante, "entrada.csv", conteudo)

    def processar_e_responder(self) -> None:
        """Entrega as tarefas aos workers e as respostas ao coordenador."""
        houve_trabalho = True
        while houve_trabalho:
            houve_trabalho = False
            for worker in self.workers.values():
                if worker.processar_tudo(self.barramento):
                    houve_trabalho = True
            if self.barramento.entregar_respostas():
                houve_trabalho = True

    def envelhecer_tentativas(self, segundos: int) -> None:
        """Move as tentativas abertas para o passado, sem esperar o tempo real."""
        deslocamento = timedelta(seconds=segundos)
        for tentativa in self.nucleo.repositorio_de_tentativas.listar_abertas():
            tentativa.despachada_em = tentativa.despachada_em - deslocamento
            self.nucleo.repositorio_de_tentativas.atualizar(tentativa)

    def envelhecer_sinal_do_worker(self, identificador: str, segundos: int) -> None:
        worker: Worker = self.nucleo.repositorio_de_workers.obter(identificador)
        worker.ultimo_sinal_de_atividade = agora() - timedelta(seconds=segundos)
        self.nucleo.repositorio_de_workers.salvar(worker)


@pytest.fixture
def ambiente() -> AmbienteDeTeste:
    return AmbienteDeTeste(montar_configuracao())


def montar_csv(quantidade: int, comprimento: int = 10, prefixo: str = "pep") -> bytes:
    residuos = "ACDEFGHIKLMNPQRSTVWY"
    linhas = ["identificador,sequencia"]
    for numero in range(quantidade):
        sequencia = "".join(residuos[(numero + posicao) % len(residuos)] for posicao in range(comprimento))
        linhas.append(f"{prefixo}-{numero:04d},{sequencia}")
    return ("\n".join(linhas) + "\n").encode("utf-8")
