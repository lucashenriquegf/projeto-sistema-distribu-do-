"""Repositórios em memória, com trava para uso entre threads.

Implementam as mesmas portas dos repositórios PostgreSQL, então os testes e a
execução local em um processo usam exatamente os casos de uso de produção.
"""

from __future__ import annotations

from collections import defaultdict
from threading import RLock
from typing import Sequence

from peptiflow.dominio.modelos import (
    Embedding,
    Execucao,
    SituacaoDaTarefa,
    SituacaoDaTentativa,
    Tarefa,
    Tentativa,
    Worker,
)


class RepositorioDeExecucoesEmMemoria:
    def __init__(self) -> None:
        self._por_identificador: dict[str, Execucao] = {}
        self._trava = RLock()

    def inserir(self, execucao: Execucao) -> None:
        with self._trava:
            self._por_identificador[execucao.identificador] = execucao

    def obter(self, identificador: str) -> Execucao | None:
        with self._trava:
            return self._por_identificador.get(identificador)

    def atualizar(self, execucao: Execucao) -> None:
        with self._trava:
            self._por_identificador[execucao.identificador] = execucao

    def listar_por_solicitante(self, identificador_do_solicitante: str) -> list[Execucao]:
        with self._trava:
            return sorted(
                (
                    execucao
                    for execucao in self._por_identificador.values()
                    if execucao.identificador_do_solicitante == identificador_do_solicitante
                ),
                key=lambda execucao: execucao.criada_em,
                reverse=True,
            )


class RepositorioDeTarefasEmMemoria:
    def __init__(self) -> None:
        self._por_identificador: dict[str, Tarefa] = {}
        self._trava = RLock()

    def inserir_muitas(self, tarefas: Sequence[Tarefa]) -> None:
        with self._trava:
            for tarefa in tarefas:
                self._por_identificador[tarefa.identificador] = tarefa

    def obter(self, identificador: str) -> Tarefa | None:
        with self._trava:
            return self._por_identificador.get(identificador)

    def atualizar(self, tarefa: Tarefa) -> None:
        with self._trava:
            self._por_identificador[tarefa.identificador] = tarefa

    def listar_pendentes(self, limite: int = 100) -> list[Tarefa]:
        with self._trava:
            pendentes = [
                tarefa
                for tarefa in self._por_identificador.values()
                if tarefa.situacao is SituacaoDaTarefa.PENDENTE
            ]
        pendentes.sort(key=lambda tarefa: (tarefa.criada_em, tarefa.indice))
        return pendentes[:limite]

    def reservar_para_despacho(self, identificador: str) -> bool:
        """Só um despachante leva a tarefa, mesmo com API e coordenador juntos."""
        with self._trava:
            tarefa = self._por_identificador.get(identificador)
            if tarefa is None or tarefa.situacao is not SituacaoDaTarefa.PENDENTE:
                return False
            tarefa.situacao = SituacaoDaTarefa.DESPACHADA
            return True

    def listar_por_execucao(self, identificador_da_execucao: str) -> list[Tarefa]:
        with self._trava:
            return [
                tarefa
                for tarefa in self._por_identificador.values()
                if tarefa.identificador_da_execucao == identificador_da_execucao
            ]


class RepositorioDeTentativasEmMemoria:
    def __init__(self) -> None:
        self._por_identificador: dict[str, Tentativa] = {}
        self._trava = RLock()

    def inserir(self, tentativa: Tentativa) -> None:
        with self._trava:
            self._por_identificador[tentativa.identificador] = tentativa

    def obter(self, identificador: str) -> Tentativa | None:
        with self._trava:
            return self._por_identificador.get(identificador)

    def atualizar(self, tentativa: Tentativa) -> None:
        with self._trava:
            self._por_identificador[tentativa.identificador] = tentativa

    def listar_abertas(self) -> list[Tentativa]:
        with self._trava:
            return [
                tentativa
                for tentativa in self._por_identificador.values()
                if tentativa.situacao is SituacaoDaTentativa.EM_VOO
            ]


class RepositorioDeWorkersEmMemoria:
    def __init__(self) -> None:
        self._por_identificador: dict[str, Worker] = {}
        self._trava = RLock()

    def salvar(self, worker: Worker) -> None:
        with self._trava:
            self._por_identificador[worker.identificador] = worker

    def obter(self, identificador: str) -> Worker | None:
        with self._trava:
            return self._por_identificador.get(identificador)

    def listar(self) -> list[Worker]:
        with self._trava:
            return list(self._por_identificador.values())

    def ajustar_carga(self, identificador: str, variacao: int) -> None:
        with self._trava:
            worker = self._por_identificador.get(identificador)
            if worker is None:
                return
            if variacao > 0:
                for _ in range(variacao):
                    worker.ocupar()
            else:
                for _ in range(-variacao):
                    worker.liberar()


class RepositorioDeEmbeddingsEmMemoria:
    def __init__(self) -> None:
        self._por_execucao: dict[str, dict[str, list[Embedding]]] = defaultdict(dict)
        self._trava = RLock()

    def gravar_lote(
        self,
        identificador_da_execucao: str,
        identificador_da_tarefa: str,
        identificador_da_tentativa: str,
        embeddings: Sequence[Embedding],
    ) -> None:
        with self._trava:
            self._por_execucao[identificador_da_execucao][identificador_da_tarefa] = list(embeddings)

    def listar_por_execucao(self, identificador_da_execucao: str) -> list[Embedding]:
        with self._trava:
            por_tarefa = self._por_execucao.get(identificador_da_execucao, {})
            return [embedding for lote in por_tarefa.values() for embedding in lote]
