"""Processo do coordenador: trata respostas dos workers e roda o supervisor.

Fica separado da API para ter sua própria conexão com o RabbitMQ, e porque o
estado compartilhado entre os dois processos é o PostgreSQL. A API aceita envios
e consulta; este processo cuida de resultados, falhas e reenvios.
"""

from __future__ import annotations

import logging
import signal
from threading import Event

from peptiflow.montagem import montar_nucleo_de_producao

registrador = logging.getLogger("peptiflow.coordenador")


class LacoDoCoordenador:
    def __init__(self, nucleo, intervalo_em_segundos: int) -> None:
        self._nucleo = nucleo
        self._intervalo = intervalo_em_segundos
        self._parada = Event()

    @property
    def _deve_parar(self) -> bool:
        return self._parada.is_set()

    def pedir_parada(self, *_argumentos) -> None:
        registrador.info("Parada solicitada; encerrando após a ronda atual.")
        self._parada.set()

    def executar(self) -> None:
        while not self._deve_parar:
            try:
                self._executar_uma_volta()
            except Exception:
                # Uma mensagem ruim ou uma falha de banco não pode parar o supervisor:
                # sem ele, nenhuma tarefa é reenviada no sistema inteiro.
                registrador.exception("Erro na volta do coordenador; sigo na próxima.")
                self._esperar_antes_de_tentar_de_novo()

    def _executar_uma_volta(self) -> None:
        barramento = self._nucleo.barramento
        tratadas = barramento.consumir_respostas_por_tempo(self._nucleo.roteador.tratar, self._intervalo)
        relatorio = self._nucleo.supervisor.executar_ronda()
        if tratadas or relatorio.houve_acao:
            registrador.info(
                "respostas=%s inativados=%s reenviadas=%s abandonadas=%s "
                "despachadas=%s sem_worker=%s",
                tratadas,
                relatorio.workers_inativados,
                relatorio.tarefas_reenviadas,
                relatorio.tarefas_abandonadas,
                relatorio.tarefas_despachadas,
                relatorio.tarefas_sem_worker_compativel,
            )

    def _esperar_antes_de_tentar_de_novo(self) -> None:
        self._parada.wait(self._intervalo)


def principal() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    nucleo = montar_nucleo_de_producao()
    laco = LacoDoCoordenador(nucleo, nucleo.configuracao.coordenador.intervalo_do_supervisor_em_segundos)
    signal.signal(signal.SIGTERM, laco.pedir_parada)
    signal.signal(signal.SIGINT, laco.pedir_parada)
    registrador.info("Coordenador no ar.")
    laco.executar()


if __name__ == "__main__":
    principal()
