"""Algoritmo de balanceamento de carga do grupo.

A regra principal do projeto é "worker compatível com menos tarefas pendentes".
A compatibilidade é avaliada antes da carga: uma tarefa grande não pode ir para
a GPU de 6 GB só porque ela está livre. O empate é desfeito pela folga de
memória e, por fim, pelo identificador, para que a escolha seja determinística.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import timedelta
from typing import Sequence

from peptiflow.dominio.modelos import (
    ExigenciaDaTarefa,
    SituacaoDoWorker,
    Worker,
    agora,
)


class NenhumWorkerCompativel(Exception):
    pass


class EstrategiaDeBalanceamento(ABC):
    @property
    @abstractmethod
    def nome(self) -> str: ...

    @abstractmethod
    def escolher(self, candidatos: Sequence[Worker], exigencia: ExigenciaDaTarefa) -> Worker: ...


class MenorCargaPendente(EstrategiaDeBalanceamento):
    @property
    def nome(self) -> str:
        return "menor_carga"

    def escolher(self, candidatos: Sequence[Worker], exigencia: ExigenciaDaTarefa) -> Worker:
        return min(
            candidatos,
            key=lambda worker: (
                worker.tarefas_pendentes,
                -worker.capacidade.memoria_gpu_mb,
                worker.identificador,
            ),
        )


class RodizioCircular(EstrategiaDeBalanceamento):
    """Alternativa usada nos testes de comparação entre uma e duas GPUs.

    Guarda quem foi o último escolhido, e não um iterador: a lista de candidatos
    muda a cada tarefa (vivacidade, compatibilidade, workers a evitar), e um
    iterador recriado recomeçaria sempre do primeiro worker.
    """

    def __init__(self) -> None:
        self._ultimo_escolhido: str | None = None

    @property
    def nome(self) -> str:
        return "rodizio"

    def escolher(self, candidatos: Sequence[Worker], exigencia: ExigenciaDaTarefa) -> Worker:
        ordenados = sorted(candidatos, key=lambda worker: worker.identificador)
        posicao = 0
        if self._ultimo_escolhido is not None:
            anteriores = [
                indice
                for indice, worker in enumerate(ordenados)
                if worker.identificador > self._ultimo_escolhido
            ]
            posicao = anteriores[0] if anteriores else 0
        escolhido = ordenados[posicao]
        self._ultimo_escolhido = escolhido.identificador
        return escolhido


class ProporcionalAMemoria(EstrategiaDeBalanceamento):
    """Carga pendente ponderada pela memória: a GPU maior recebe mais tarefas."""

    @property
    def nome(self) -> str:
        return "proporcional_a_memoria"

    def escolher(self, candidatos: Sequence[Worker], exigencia: ExigenciaDaTarefa) -> Worker:
        return min(
            candidatos,
            key=lambda worker: (
                worker.tarefas_pendentes / max(1, worker.capacidade.memoria_gpu_mb),
                worker.identificador,
            ),
        )


ESTRATEGIAS_DISPONIVEIS: dict[str, type[EstrategiaDeBalanceamento]] = {
    "menor_carga": MenorCargaPendente,
    "rodizio": RodizioCircular,
    "proporcional_a_memoria": ProporcionalAMemoria,
}


def criar_estrategia(nome: str) -> EstrategiaDeBalanceamento:
    """Factory Method das estratégias, para permitir a troca por configuração."""
    try:
        return ESTRATEGIAS_DISPONIVEIS[nome]()
    except KeyError as erro:
        disponiveis = ", ".join(sorted(ESTRATEGIAS_DISPONIVEIS))
        raise ValueError(f"Estratégia '{nome}' não existe. Disponíveis: {disponiveis}.") from erro


class SeletorDeWorker:
    """Filtra os candidatos vivos e compatíveis e aplica a estratégia escolhida."""

    def __init__(self, estrategia: EstrategiaDeBalanceamento, limite_sem_sinal_em_segundos: int) -> None:
        self._estrategia = estrategia
        self._limite_sem_sinal = timedelta(seconds=limite_sem_sinal_em_segundos)

    @property
    def nome_da_estrategia(self) -> str:
        return self._estrategia.nome

    def selecionar(
        self,
        workers: Sequence[Worker],
        exigencia: ExigenciaDaTarefa,
        workers_a_evitar: Sequence[str] = (),
    ) -> Worker:
        instante = agora()
        evitados = set(workers_a_evitar)
        candidatos = [
            worker
            for worker in workers
            if worker.situacao is not SituacaoDoWorker.INATIVO
            and worker.esta_vivo(self._limite_sem_sinal, instante)
            and worker.capacidade.atende(exigencia)
        ]
        preferidos = [worker for worker in candidatos if worker.identificador not in evitados]
        elegiveis = preferidos or candidatos
        if not elegiveis:
            raise NenhumWorkerCompativel(
                "Nenhum worker vivo atende à tarefa "
                f"(modelo {exigencia.versao_do_modelo}, {exigencia.quantidade_de_sequencias} sequências, "
                f"{exigencia.memoria_gpu_estimada_mb} MB estimados)."
            )
        return self._estrategia.escolher(elegiveis, exigencia)
