"""Observadores de eventos: registro em log e trilha de auditoria no banco."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from typing import Any

from peptiflow.dominio.eventos import EventoDeDominio
from peptiflow.infraestrutura.persistencia.conexao import FabricaDeConexoes

class RegistroEmLog:
    def __init__(self, nome: str = "peptiflow.eventos") -> None:
        self._registrador = logging.getLogger(nome)

    def notificar(self, evento: EventoDeDominio) -> None:
        self._registrador.info("%s %s", evento.nome, json.dumps(_serializar(evento), default=str))


class TrilhaDeAuditoria:
    """Cada etapa registra o evento, ligando execução, tarefa e worker."""

    def __init__(self, fabrica: FabricaDeConexoes) -> None:
        self._fabrica = fabrica
        self._registrador = logging.getLogger("peptiflow.auditoria")

    def notificar(self, evento: EventoDeDominio) -> None:
        """Falha de auditoria é registrada, nunca derruba o caso de uso."""
        try:
            self._gravar(evento)
        except Exception as erro:
            self._registrador.error("Não gravei o evento %s na auditoria: %s", evento.nome, erro)

    def _gravar(self, evento: EventoDeDominio) -> None:
        conteudo = _serializar(evento)
        with self._fabrica.transacao() as conexao:
            conexao.execute(
                """
                INSERT INTO evento_de_auditoria (
                    nome_do_evento, identificador_execucao, identificador_tarefa,
                    identificador_worker, conteudo, ocorrido_em
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    evento.nome,
                    conteudo.get("identificador_da_execucao") or None,
                    conteudo.get("identificador_da_tarefa"),
                    conteudo.get("identificador_do_worker"),
                    json.dumps(conteudo, default=str),
                    evento.ocorrido_em,
                ),
            )


class ColetorDeEventos:
    """Guarda os eventos em memória para inspeção nos testes e no painel local."""

    def __init__(self) -> None:
        self.eventos: list[EventoDeDominio] = []

    def notificar(self, evento: EventoDeDominio) -> None:
        self.eventos.append(evento)

    def nomes(self) -> list[str]:
        return [evento.nome for evento in self.eventos]

    def filtrar(self, nome: str) -> list[EventoDeDominio]:
        return [evento for evento in self.eventos if evento.nome == nome]


def _serializar(evento: EventoDeDominio) -> dict[str, Any]:
    return asdict(evento)
