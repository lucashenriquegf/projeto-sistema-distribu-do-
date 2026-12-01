"""Despacho de tarefas: seleciona o worker, cria a tentativa e publica a mensagem.

Cada despacho cria uma tentativa com identificador próprio e grava esse
identificador na tarefa como a única tentativa válida. O resultado de qualquer
outra tentativa é descartado na volta, o que torna o reenvio seguro mesmo quando
o worker antigo volta a responder depois do tempo limite.

A ordem é reservar, gravar e só então publicar. Se a publicação falhar depois da
gravação, a tarefa fica com uma tentativa em voo que nunca recebe resposta, e o
tempo limite do supervisor a reenvia: é a mesma recuperação da queda de worker,
e não existe estado perdido em silêncio. Se a gravação da tentativa falhar
depois da reserva, a tarefa volta a pendente para a próxima ronda.
"""

from __future__ import annotations

import logging

from peptiflow.aplicacao.balanceamento import NenhumWorkerCompativel, SeletorDeWorker
from peptiflow.aplicacao.protocolo import montar_mensagem_de_tarefa
from peptiflow.dominio.contratos import (
    BarramentoDeMensagens,
    RepositorioDeTarefas,
    RepositorioDeTentativas,
    RepositorioDeWorkers,
)
from peptiflow.dominio.eventos import PublicadorDeEventos, TarefaDespachada
from peptiflow.dominio.modelos import Tarefa, Tentativa, novo_identificador


registrador = logging.getLogger("peptiflow.despachante")


class TarefaJaFoiReservada(Exception):
    """Outro despachante levou a tarefa antes desta chamada."""


class FalhaAoPublicarTarefa(Exception):
    """A tarefa foi gravada como despachada, mas a mensagem não saiu."""


class Despachante:
    def __init__(
        self,
        repositorio_de_tarefas: RepositorioDeTarefas,
        repositorio_de_tentativas: RepositorioDeTentativas,
        repositorio_de_workers: RepositorioDeWorkers,
        seletor_de_worker: SeletorDeWorker,
        barramento: BarramentoDeMensagens,
        publicador: PublicadorDeEventos,
        memoria_por_residuo_mb: float,
    ) -> None:
        self._tarefas = repositorio_de_tarefas
        self._tentativas = repositorio_de_tentativas
        self._workers = repositorio_de_workers
        self._seletor = seletor_de_worker
        self._barramento = barramento
        self._publicador = publicador
        self._memoria_por_residuo_mb = memoria_por_residuo_mb

    def despachar(self, tarefa: Tarefa, workers_a_evitar: tuple[str, ...] = ()) -> Tentativa:
        exigencia = tarefa.exigencia(self._memoria_por_residuo_mb)
        worker = self._seletor.selecionar(self._workers.listar(), exigencia, workers_a_evitar)

        if not self._tarefas.reservar_para_despacho(tarefa.identificador):
            raise TarefaJaFoiReservada(
                f"A tarefa {tarefa.identificador} não está mais pendente."
            )

        tentativas_antes = tarefa.tentativas_realizadas
        tentativa = Tentativa(
            identificador=novo_identificador(),
            identificador_da_tarefa=tarefa.identificador,
            numero=tentativas_antes + 1,
            identificador_do_worker=worker.identificador,
        )
        try:
            self._tentativas.inserir(tentativa)
            tarefa.registrar_despacho(tentativa)
            self._tarefas.atualizar(tarefa)
        except Exception:
            # Reservada sem tentativa gravada, a tarefa não seria vista por nenhuma
            # ronda (elas olham tentativas abertas e tarefas pendentes).
            self._devolver_para_pendente(tarefa, tentativas_antes)
            raise

        self._workers.ajustar_carga(worker.identificador, 1)

        try:
            self._barramento.publicar_tarefa(
                worker.nome_da_fila, montar_mensagem_de_tarefa(tarefa, tentativa)
            )
        except Exception as erro:
            raise FalhaAoPublicarTarefa(
                f"Não publiquei a tarefa {tarefa.identificador} na fila {worker.nome_da_fila}: {erro}"
            ) from erro

        self._publicador.publicar(
            TarefaDespachada(
                identificador_da_execucao=tarefa.identificador_da_execucao,
                identificador_da_tarefa=tarefa.identificador,
                identificador_do_worker=worker.identificador,
                numero_da_tentativa=tentativa.numero,
            )
        )
        return tentativa

    def _devolver_para_pendente(self, tarefa: Tarefa, tentativas_antes: int) -> None:
        tarefa.marcar_como_pendente()
        tarefa.tentativas_realizadas = tentativas_antes
        try:
            self._tarefas.atualizar(tarefa)
        except Exception:
            registrador.exception(
                "A tarefa %s ficou reservada sem tentativa e não voltou a pendente.",
                tarefa.identificador,
            )

    def despachar_pendentes(self, limite: int = 100) -> int:
        """Tenta despachar cada pendente; uma tarefa sem worker não bloqueia as outras.

        Um lote grande pode não caber em nenhuma GPU livre enquanto o lote
        seguinte cabe, então a varredura continua em vez de parar na primeira
        tarefa sem destino.
        """
        despachadas = 0
        for tarefa in self._tarefas.listar_pendentes(limite):
            try:
                self.despachar(tarefa)
            except (NenhumWorkerCompativel, TarefaJaFoiReservada):
                continue
            except FalhaAoPublicarTarefa as erro:
                registrador.error("%s A tentativa expira e a tarefa volta na próxima ronda.", erro)
                continue
            despachadas += 1
        return despachadas
