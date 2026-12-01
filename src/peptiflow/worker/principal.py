"""Processo do worker: carrega o modelo, consome sua fila e devolve embeddings.

O worker é a única parte que toca a GPU. Ele não conhece o banco nem os outros
workers: recebe tarefas pela sua fila, responde pelo barramento e envia sinais
de atividade para que o coordenador saiba que continua vivo. Essa separação é o
que permite acrescentar máquinas sem alterar o coordenador.
"""

from __future__ import annotations

import logging
import signal
import threading
import time

from peptiflow.aplicacao.protocolo import montar_sinal_de_atividade
from peptiflow.configuracao import Configuracao, carregar_configuracao
from peptiflow.dominio.contratos import BarramentoDeMensagens, ExtratorDeEmbeddings
from peptiflow.extracao.fabrica import criar_extrator
from peptiflow.extracao.processador_de_tarefas import ProcessadorComExtrator
from peptiflow.infraestrutura.mensageria.barramento_rabbitmq import BarramentoRabbitMq

registrador = logging.getLogger("peptiflow.worker")

ESPERA_PARA_RECONECTAR_EM_SEGUNDOS = 5


class EmissorDeSinais:
    """Publica sinais de atividade em intervalos fixos, em conexão própria.

    Thread separada com barramento próprio: assim o sinal continua saindo
    enquanto a GPU está ocupada com um lote longo, e o coordenador não trata o
    worker como morto durante o processamento normal.
    """

    def __init__(
        self,
        configuracao: Configuracao,
        nome_da_fila: str,
        capacidade: dict,
    ) -> None:
        self._configuracao = configuracao
        self._nome_da_fila = nome_da_fila
        self._capacidade = capacidade
        self._parar = threading.Event()
        self._thread = threading.Thread(target=self._laco, name="sinais-de-atividade", daemon=True)

    def iniciar(self) -> None:
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()

    def _laco(self) -> None:
        barramento = BarramentoRabbitMq(self._configuracao.mensageria)
        intervalo = self._configuracao.worker.intervalo_do_sinal_em_segundos
        try:
            while not self._parar.is_set():
                mensagem = montar_sinal_de_atividade(
                    identificador_do_worker=self._configuracao.worker.identificador,
                    nome_da_fila=self._nome_da_fila,
                    capacidade=self._capacidade,
                )
                try:
                    barramento.publicar_sinal_de_atividade(mensagem)
                except Exception as erro:
                    registrador.warning("Falha ao publicar sinal de atividade: %s", erro)
                    barramento.fechar()
                self._parar.wait(intervalo)
        finally:
            barramento.fechar()


def montar_capacidade(configuracao: Configuracao) -> dict:
    opcoes = configuracao.worker
    return {
        "memoria_gpu_mb": opcoes.memoria_gpu_mb,
        "tamanho_maximo_do_lote": opcoes.tamanho_maximo_do_lote,
        "comprimento_maximo_da_sequencia": opcoes.comprimento_maximo_da_sequencia,
        "versoes_do_modelo": [opcoes.versao_do_modelo],
    }


def montar_nome_da_fila(configuracao: Configuracao) -> str:
    return f"{configuracao.mensageria.prefixo_das_filas_de_worker}{configuracao.worker.identificador}"


class ServicoDoWorker:
    def __init__(
        self,
        configuracao: Configuracao,
        barramento: BarramentoDeMensagens,
        extrator: ExtratorDeEmbeddings,
    ) -> None:
        self._configuracao = configuracao
        self._barramento = barramento
        self._extrator = extrator
        self._nome_da_fila = montar_nome_da_fila(configuracao)
        self._processador = ProcessadorComExtrator(
            identificador_do_worker=configuracao.worker.identificador,
            barramento=barramento,
            extrator=extrator,
        )
        self._emissor = EmissorDeSinais(
            configuracao=configuracao,
            nome_da_fila=self._nome_da_fila,
            capacidade=montar_capacidade(configuracao),
        )

    def executar(self) -> None:
        self._barramento.declarar_fila_de_worker(self._nome_da_fila)
        self._emissor.iniciar()
        registrador.info(
            "Worker %s pronto na fila %s, modelo %s em %s.",
            self._configuracao.worker.identificador,
            self._nome_da_fila,
            self._configuracao.worker.versao_do_modelo,
            self._extrator.dispositivo,
        )
        while True:
            try:
                self._barramento.consumir_tarefas(self._nome_da_fila, self._processador.processar)
                return
            except Exception:
                # Conexão perdida ou resposta que não saiu: a tarefa em curso não foi
                # confirmada e volta para a fila. O worker reconecta em vez de morrer.
                registrador.exception(
                    "Consumo interrompido; reconecto em %ss.", ESPERA_PARA_RECONECTAR_EM_SEGUNDOS
                )
                self._barramento.fechar()
                time.sleep(ESPERA_PARA_RECONECTAR_EM_SEGUNDOS)

    def encerrar(self, *_argumentos) -> None:
        registrador.info("Encerrando o worker.")
        self._emissor.parar()
        raise SystemExit(0)


def principal() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    configuracao = carregar_configuracao()
    barramento = BarramentoRabbitMq(configuracao.mensageria)
    servico = ServicoDoWorker(configuracao, barramento, criar_extrator(configuracao.worker))
    signal.signal(signal.SIGTERM, servico.encerrar)
    signal.signal(signal.SIGINT, servico.encerrar)
    servico.executar()


if __name__ == "__main__":
    principal()
