"""Eventos de domínio e o publicador que os entrega aos observadores."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from peptiflow.dominio.modelos import agora


@dataclass(frozen=True)
class EventoDeDominio:
    identificador_da_execucao: str
    ocorrido_em: datetime = field(default_factory=agora)

    @property
    def nome(self) -> str:
        return type(self).__name__


@dataclass(frozen=True)
class ExecucaoRecebida(EventoDeDominio):
    total_de_sequencias: int = 0


@dataclass(frozen=True)
class ExecucaoDividida(EventoDeDominio):
    total_de_tarefas: int = 0


@dataclass(frozen=True)
class TarefaDespachada(EventoDeDominio):
    identificador_da_tarefa: str = ""
    identificador_do_worker: str = ""
    numero_da_tentativa: int = 0


@dataclass(frozen=True)
class TarefaConcluida(EventoDeDominio):
    identificador_da_tarefa: str = ""
    identificador_do_worker: str = ""
    duracao_em_segundos: float = 0.0


@dataclass(frozen=True)
class TarefaReenviada(EventoDeDominio):
    identificador_da_tarefa: str = ""
    motivo: str = ""


@dataclass(frozen=True)
class TarefaAbandonada(EventoDeDominio):
    identificador_da_tarefa: str = ""
    motivo: str = ""


@dataclass(frozen=True)
class RespostaDescartada(EventoDeDominio):
    identificador_da_tarefa: str = ""
    identificador_da_tentativa: str = ""
    motivo: str = ""


@dataclass(frozen=True)
class WorkerConsideradoInativo(EventoDeDominio):
    identificador_do_worker: str = ""
    segundos_sem_sinal: float = 0.0


@dataclass(frozen=True)
class ExecucaoEncerrada(EventoDeDominio):
    situacao: str = ""
    caminho_do_resultado: str | None = None


class PublicadorDeEventos:
    """Observer: a aplicação publica, auditoria e painel apenas escutam."""

    def __init__(self) -> None:
        self._observadores: list = []

    def inscrever(self, observador) -> None:
        self._observadores.append(observador)

    def publicar(self, evento: EventoDeDominio) -> None:
        for observador in self._observadores:
            observador.notificar(evento)
