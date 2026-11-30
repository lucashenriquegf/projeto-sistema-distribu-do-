"""Divisão de uma execução em tarefas (lotes) de tamanho controlado."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Sequence

from peptiflow.dominio.modelos import Sequencia, Tarefa, novo_identificador


class EstrategiaDeDivisao(ABC):
    """Strategy: o critério de corte muda sem alterar quem cria as tarefas."""

    @abstractmethod
    def agrupar(self, sequencias: Sequence[Sequencia]) -> list[list[Sequencia]]: ...


class DivisaoPorQuantidade(EstrategiaDeDivisao):
    def __init__(self, tamanho_do_lote: int) -> None:
        if tamanho_do_lote < 1:
            raise ValueError("O tamanho do lote precisa ser maior que zero.")
        self._tamanho_do_lote = tamanho_do_lote

    def agrupar(self, sequencias: Sequence[Sequencia]) -> list[list[Sequencia]]:
        return [
            list(sequencias[inicio : inicio + self._tamanho_do_lote])
            for inicio in range(0, len(sequencias), self._tamanho_do_lote)
        ]


class DivisaoPorResiduos(EstrategiaDeDivisao):
    """Mantém lotes com custo de memória parecido, ordenando por comprimento."""

    def __init__(self, residuos_por_lote: int, tamanho_maximo_do_lote: int) -> None:
        self._residuos_por_lote = residuos_por_lote
        self._tamanho_maximo_do_lote = tamanho_maximo_do_lote

    def agrupar(self, sequencias: Sequence[Sequencia]) -> list[list[Sequencia]]:
        ordenadas = sorted(sequencias, key=lambda sequencia: sequencia.comprimento)
        lotes: list[list[Sequencia]] = []
        lote_atual: list[Sequencia] = []
        residuos_acumulados = 0

        for sequencia in ordenadas:
            excede_residuos = residuos_acumulados + sequencia.comprimento > self._residuos_por_lote
            excede_quantidade = len(lote_atual) >= self._tamanho_maximo_do_lote
            if lote_atual and (excede_residuos or excede_quantidade):
                lotes.append(lote_atual)
                lote_atual = []
                residuos_acumulados = 0
            lote_atual.append(sequencia)
            residuos_acumulados += sequencia.comprimento

        if lote_atual:
            lotes.append(lote_atual)
        return lotes


class DivisorDeExecucao:
    def __init__(self, estrategia: EstrategiaDeDivisao) -> None:
        self._estrategia = estrategia

    def dividir(
        self,
        identificador_da_execucao: str,
        sequencias: Sequence[Sequencia],
        versao_do_modelo: str,
    ) -> list[Tarefa]:
        lotes = self._estrategia.agrupar(sequencias)
        return [
            Tarefa(
                identificador=novo_identificador(),
                identificador_da_execucao=identificador_da_execucao,
                indice=indice,
                sequencias=tuple(lote),
                versao_do_modelo=versao_do_modelo,
            )
            for indice, lote in enumerate(lotes)
        ]
