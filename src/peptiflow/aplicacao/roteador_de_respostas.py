"""Encaminha cada mensagem da fila de respostas para o tratador correto."""

from __future__ import annotations

import logging
from typing import Any

from peptiflow.aplicacao.protocolo import (
    TIPO_FALHA,
    TIPO_RESULTADO,
    TIPO_SINAL_DE_ATIVIDADE,
    MensagemIncompativel,
    interpretar_mensagem_de_falha,
    interpretar_mensagem_de_resultado,
)
from peptiflow.aplicacao.recebedor_de_respostas import RecebedorDeRespostas
from peptiflow.aplicacao.registro_de_workers import RegistroDeWorkers

registrador = logging.getLogger("peptiflow.roteador")


class RoteadorDeRespostas:
    def __init__(self, recebedor: RecebedorDeRespostas, registro_de_workers: RegistroDeWorkers) -> None:
        self._recebedor = recebedor
        self._registro = registro_de_workers

    def tratar(self, mensagem: dict[str, Any]) -> bool:
        tipo = mensagem.get("tipo")
        try:
            if tipo == TIPO_SINAL_DE_ATIVIDADE:
                self._registro.registrar_sinal(mensagem)
                return True
            if tipo == TIPO_RESULTADO:
                return self._recebedor.tratar_resultado(interpretar_mensagem_de_resultado(mensagem))
            if tipo == TIPO_FALHA:
                return self._recebedor.tratar_falha(interpretar_mensagem_de_falha(mensagem))
        except MensagemIncompativel as erro:
            registrador.warning("Mensagem recusada: %s", erro)
            return False

        registrador.warning("Tipo de mensagem desconhecido na fila de respostas: %r", tipo)
        return False
