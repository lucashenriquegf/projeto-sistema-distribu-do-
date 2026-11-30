"""Algoritmo de tolerância a falhas do grupo.

O supervisor roda em intervalos fixos no coordenador e faz três coisas:

1. marca como inativo o worker que parou de enviar sinais de atividade;
2. reenvia as tarefas cujas tentativas passaram do tempo limite, preferindo
   outro worker e criando sempre uma tentativa nova;
3. volta a despachar as tarefas pendentes quando um worker compatível aparece;
4. encerra como falha a tarefa que nenhum worker atende depois de um limite de
   espera, para que a execução não fique parada em 0% para sempre.

A tarefa só é considerada perdida depois do limite de tentativas, e nunca é
descartada em silêncio: ela termina como falha registrada na execução.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from peptiflow.aplicacao.balanceamento import NenhumWorkerCompativel
from peptiflow.aplicacao.despachante import Despachante
from peptiflow.aplicacao.recebedor_de_respostas import RecebedorDeRespostas
from peptiflow.aplicacao.registro_de_workers import RegistroDeWorkers
from peptiflow.dominio.contratos import RepositorioDeTarefas, RepositorioDeTentativas
from peptiflow.dominio.modelos import SituacaoDaTentativa, agora


@dataclass(frozen=True)
class RelatorioDaRonda:
    workers_inativados: int = 0
    tarefas_reenviadas: int = 0
    tarefas_abandonadas: int = 0
    tarefas_despachadas: int = 0
    tarefas_sem_worker_compativel: int = 0

    @property
    def houve_acao(self) -> bool:
        return any(
            (
                self.workers_inativados,
                self.tarefas_reenviadas,
                self.tarefas_abandonadas,
                self.tarefas_despachadas,
                self.tarefas_sem_worker_compativel,
            )
        )


class SupervisorDeTarefas:
    def __init__(
        self,
        repositorio_de_tarefas: RepositorioDeTarefas,
        repositorio_de_tentativas: RepositorioDeTentativas,
        registro_de_workers: RegistroDeWorkers,
        recebedor: RecebedorDeRespostas,
        despachante: Despachante,
        tempo_limite_da_tarefa_em_segundos: int,
        tempo_limite_sem_worker_em_segundos: int,
    ) -> None:
        self._tarefas = repositorio_de_tarefas
        self._tentativas = repositorio_de_tentativas
        self._registro = registro_de_workers
        self._recebedor = recebedor
        self._despachante = despachante
        self._tempo_limite = timedelta(seconds=tempo_limite_da_tarefa_em_segundos)
        self._tempo_limite_sem_worker = timedelta(seconds=tempo_limite_sem_worker_em_segundos)

    def executar_ronda(self) -> RelatorioDaRonda:
        inativados = self._registro.marcar_inativos()
        reenviadas, abandonadas = self._tratar_tentativas_expiradas()
        despachadas = self._despachar_pendentes()
        sem_worker = self._encerrar_pendentes_sem_worker()
        return RelatorioDaRonda(
            workers_inativados=len(inativados),
            tarefas_reenviadas=reenviadas,
            tarefas_abandonadas=abandonadas,
            tarefas_despachadas=despachadas,
            tarefas_sem_worker_compativel=sem_worker,
        )

    def _tratar_tentativas_expiradas(self) -> tuple[int, int]:
        instante = agora()
        reenviadas = 0
        abandonadas = 0

        for tentativa in self._tentativas.listar_abertas():
            if not tentativa.expirou(self._tempo_limite, instante):
                continue
            tentativa.encerrar(SituacaoDaTentativa.EXPIRADA, "sem resposta dentro do tempo limite")
            self._tentativas.atualizar(tentativa)

            tarefa = self._tarefas.obter(tentativa.identificador_da_tarefa)
            if tarefa is None:
                continue
            if tarefa.identificador_da_tentativa_valida != tentativa.identificador:
                continue

            try:
                foi_reenviada = self._recebedor.reenviar_por_tempo_limite(
                    tarefa, tentativa.identificador_do_worker
                )
            except NenhumWorkerCompativel:
                continue

            if foi_reenviada:
                reenviadas += 1
            else:
                abandonadas += 1
        return reenviadas, abandonadas

    def _despachar_pendentes(self) -> int:
        try:
            return self._despachante.despachar_pendentes()
        except NenhumWorkerCompativel:
            return 0

    def _encerrar_pendentes_sem_worker(self) -> int:
        instante = agora()
        encerradas = 0
        for tarefa in self._tarefas.listar_pendentes():
            if tarefa.tentativas_realizadas > 0:
                # Já rodou em algum worker; quem encerra essa é o limite de tentativas.
                continue
            espera = instante - tarefa.criada_em
            if espera <= self._tempo_limite_sem_worker:
                continue
            self._recebedor.abandonar_sem_worker_compativel(tarefa, espera.total_seconds())
            encerradas += 1
        return encerradas
