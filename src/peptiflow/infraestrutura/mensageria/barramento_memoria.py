"""Barramento em memória, usado nos testes e na execução local de um processo.

Mesma porta do adaptador RabbitMQ, então o fluxo completo pode ser exercitado
sem middleware. A entrega é explícita: o teste decide quando cada mensagem é
consumida, o que permite reproduzir atraso, duplicação e resposta tardia.
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any, Callable


class BarramentoEmMemoria:
    def __init__(self) -> None:
        self._filas_de_tarefas: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
        self._respostas: deque[dict[str, Any]] = deque()
        self._sinais: deque[dict[str, Any]] = deque()
        self._tratadores_de_tarefa: dict[str, Callable[[dict[str, Any]], None]] = {}
        self._tratador_de_respostas: Callable[[dict[str, Any]], None] | None = None

    def declarar_fila_de_worker(self, nome_da_fila: str) -> None:
        self._filas_de_tarefas.setdefault(nome_da_fila, deque())

    def publicar_tarefa(self, nome_da_fila: str, mensagem: dict[str, Any]) -> None:
        self._filas_de_tarefas[nome_da_fila].append(mensagem)

    def publicar_resultado(self, mensagem: dict[str, Any]) -> None:
        self._respostas.append(mensagem)

    def publicar_sinal_de_atividade(self, mensagem: dict[str, Any]) -> None:
        self._sinais.append(mensagem)

    def consumir_tarefas(self, nome_da_fila: str, tratador: Callable[[dict[str, Any]], None]) -> None:
        self._tratadores_de_tarefa[nome_da_fila] = tratador

    def consumir_respostas(self, tratador: Callable[[dict[str, Any]], None]) -> None:
        self._tratador_de_respostas = tratador

    def respostas_pendentes(self) -> list[dict[str, Any]]:
        return list(self._respostas)

    def sinais_publicados(self) -> list[dict[str, Any]]:
        return list(self._sinais)

    def entregar_tarefas(self, nome_da_fila: str, quantidade: int | None = None) -> int:
        tratador = self._tratadores_de_tarefa.get(nome_da_fila)
        if tratador is None:
            return 0
        fila = self._filas_de_tarefas[nome_da_fila]
        entregues = 0
        alvo = len(fila) if quantidade is None else min(quantidade, len(fila))
        while entregues < alvo and fila:
            tratador(fila.popleft())
            entregues += 1
        return entregues

    def entregar_respostas(self, quantidade: int | None = None) -> int:
        if self._tratador_de_respostas is None:
            return 0
        entregues = 0
        alvo = len(self._respostas) if quantidade is None else min(quantidade, len(self._respostas))
        while entregues < alvo and self._respostas:
            self._tratador_de_respostas(self._respostas.popleft())
            entregues += 1
        return entregues

    def consumir_respostas_por_tempo(
        self,
        tratador: Callable[[dict[str, Any]], None],
        segundos: float,
    ) -> int:
        self.consumir_respostas(tratador)
        return self.entregar_respostas()

    def descartar_fila(self, nome_da_fila: str) -> list[dict[str, Any]]:
        """Simula a queda de um worker: o que estava na fila dele é perdido."""
        fila = self._filas_de_tarefas[nome_da_fila]
        descartadas = list(fila)
        fila.clear()
        return descartadas
