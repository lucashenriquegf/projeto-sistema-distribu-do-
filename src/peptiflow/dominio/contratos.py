"""Portas do domínio: contratos que a infraestrutura implementa.

A aplicação depende apenas destes protocolos, nunca de RabbitMQ, PostgreSQL ou
PyTorch diretamente. É o que permite executar o fluxo completo em memória nos
testes e trocar qualquer adaptador sem tocar nas regras de negócio.
"""

from __future__ import annotations

from typing import Protocol, Sequence, runtime_checkable

from peptiflow.dominio.modelos import (
    Embedding,
    Execucao,
    Sequencia,
    Tarefa,
    Tentativa,
    Worker,
)


@runtime_checkable
class RepositorioDeExecucoes(Protocol):
    def inserir(self, execucao: Execucao) -> None: ...

    def obter(self, identificador: str) -> Execucao | None: ...

    def atualizar(self, execucao: Execucao) -> None: ...

    def listar_por_solicitante(self, identificador_do_solicitante: str) -> list[Execucao]: ...


@runtime_checkable
class RepositorioDeTarefas(Protocol):
    def inserir_muitas(self, tarefas: Sequence[Tarefa]) -> None: ...

    def obter(self, identificador: str) -> Tarefa | None: ...

    def atualizar(self, tarefa: Tarefa) -> None: ...

    def listar_pendentes(self, limite: int = 100) -> list[Tarefa]: ...

    def reservar_para_despacho(self, identificador: str) -> bool: ...

    def listar_por_execucao(self, identificador_da_execucao: str) -> list[Tarefa]: ...


@runtime_checkable
class RepositorioDeTentativas(Protocol):
    def inserir(self, tentativa: Tentativa) -> None: ...

    def obter(self, identificador: str) -> Tentativa | None: ...

    def atualizar(self, tentativa: Tentativa) -> None: ...

    def listar_abertas(self) -> list[Tentativa]: ...


@runtime_checkable
class RepositorioDeWorkers(Protocol):
    def salvar(self, worker: Worker) -> None: ...

    def obter(self, identificador: str) -> Worker | None: ...

    def listar(self) -> list[Worker]: ...

    def ajustar_carga(self, identificador: str, variacao: int) -> None: ...


@runtime_checkable
class RepositorioDeEmbeddings(Protocol):
    def gravar_lote(
        self,
        identificador_da_execucao: str,
        identificador_da_tarefa: str,
        identificador_da_tentativa: str,
        embeddings: Sequence[Embedding],
    ) -> None: ...

    def listar_por_execucao(self, identificador_da_execucao: str) -> list[Embedding]: ...


@runtime_checkable
class BarramentoDeMensagens(Protocol):
    """Transporte de tarefas, resultados e sinais de atividade."""

    def publicar_tarefa(self, nome_da_fila: str, mensagem: dict) -> None: ...

    def publicar_resultado(self, mensagem: dict) -> None: ...

    def publicar_sinal_de_atividade(self, mensagem: dict) -> None: ...

    def consumir_tarefas(self, nome_da_fila: str, tratador) -> None: ...

    def consumir_respostas(self, tratador) -> None: ...

    def consumir_respostas_por_tempo(self, tratador, segundos: float) -> int: ...

    def declarar_fila_de_worker(self, nome_da_fila: str) -> None: ...


@runtime_checkable
class ExtratorDeEmbeddings(Protocol):
    """Modelo que transforma sequências em vetores."""

    @property
    def versao_do_modelo(self) -> str: ...

    @property
    def dispositivo(self) -> str: ...

    def extrair(self, sequencias: Sequence[Sequencia]) -> list[Embedding]: ...


@runtime_checkable
class ArmazenamentoDeArquivos(Protocol):
    def gravar_csv(
        self,
        caminho_relativo: str,
        linhas: Sequence[Sequence[object]],
        cabecalho: Sequence[str],
    ) -> str: ...

    def ler_bytes(self, caminho_relativo: str) -> bytes: ...


@runtime_checkable
class ObservadorDeEventos(Protocol):
    def notificar(self, evento) -> None: ...
