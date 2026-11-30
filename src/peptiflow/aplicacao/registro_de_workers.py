"""Registro dos workers conhecidos, alimentado pelos sinais de atividade."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from peptiflow.aplicacao.protocolo import interpretar_sinal_de_atividade
from peptiflow.dominio.contratos import BarramentoDeMensagens, RepositorioDeWorkers
from peptiflow.dominio.eventos import PublicadorDeEventos, WorkerConsideradoInativo
from peptiflow.dominio.modelos import CapacidadeDoWorker, SituacaoDoWorker, Worker, agora


class RegistroDeWorkers:
    """Um worker entra no sistema ao enviar o primeiro sinal de atividade.

    Isso mantém o coordenador sem lista fixa de máquinas: acrescentar um worker
    é subir o container com um identificador novo.
    """

    def __init__(
        self,
        repositorio: RepositorioDeWorkers,
        barramento: BarramentoDeMensagens,
        publicador: PublicadorDeEventos,
        limite_sem_sinal_em_segundos: int,
    ) -> None:
        self._repositorio = repositorio
        self._barramento = barramento
        self._publicador = publicador
        self._limite_sem_sinal = timedelta(seconds=limite_sem_sinal_em_segundos)

    def registrar_sinal(self, mensagem: dict[str, Any]) -> Worker:
        sinal = interpretar_sinal_de_atividade(mensagem)
        identificador = sinal["identificador_do_worker"]
        nome_da_fila = sinal["nome_da_fila"]
        capacidade = self._ler_capacidade(sinal["capacidade"])

        worker = self._repositorio.obter(identificador)
        if worker is None:
            worker = Worker(identificador=identificador, nome_da_fila=nome_da_fila, capacidade=capacidade)
            self._barramento.declarar_fila_de_worker(nome_da_fila)
        else:
            worker.nome_da_fila = nome_da_fila
            worker.capacidade = capacidade

        worker.registrar_sinal_de_atividade()
        self._repositorio.salvar(worker)
        return worker

    def listar_workers(self) -> list[Worker]:
        return self._repositorio.listar()

    def marcar_inativos(self) -> list[Worker]:
        """Detecção de falha: quem passou do limite sem sinal sai da seleção."""
        instante = agora()
        inativados: list[Worker] = []
        for worker in self._repositorio.listar():
            if worker.esta_vivo(self._limite_sem_sinal, instante):
                continue
            if worker.situacao is SituacaoDoWorker.INATIVO:
                continue
            worker.marcar_como_inativo()
            self._repositorio.salvar(worker)
            inativados.append(worker)
            segundos = (instante - worker.ultimo_sinal_de_atividade).total_seconds()
            self._publicador.publicar(
                WorkerConsideradoInativo(
                    identificador_da_execucao="",
                    identificador_do_worker=worker.identificador,
                    segundos_sem_sinal=round(segundos, 2),
                )
            )
        return inativados

    def _ler_capacidade(self, bruta: dict[str, Any]) -> CapacidadeDoWorker:
        return CapacidadeDoWorker(
            memoria_gpu_mb=int(bruta["memoria_gpu_mb"]),
            tamanho_maximo_do_lote=int(bruta["tamanho_maximo_do_lote"]),
            comprimento_maximo_da_sequencia=int(bruta["comprimento_maximo_da_sequencia"]),
            versoes_do_modelo=tuple(bruta["versoes_do_modelo"]),
        )
