"""Execução de uma tarefa dentro do worker.

Template Method: o esqueleto (interpretar, extrair, medir, responder) é fixo e
cada etapa pode ser especializada. O worker nunca grava no banco central: ele
só devolve resultado ou erro pelo barramento, o que mantém o coordenador como
único dono do estado.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Any

from peptiflow.aplicacao.protocolo import (
    MensagemIncompativel,
    interpretar_mensagem_de_tarefa,
    montar_mensagem_de_falha,
    montar_mensagem_de_resultado,
)
from peptiflow.dominio.contratos import BarramentoDeMensagens, ExtratorDeEmbeddings
from peptiflow.dominio.modelos import FalhaDaTarefa, ResultadoDaTarefa

registrador = logging.getLogger("peptiflow.worker.processador")


class ErroDeProcessamento(Exception):
    def __init__(self, mensagem: str, recuperavel: bool = True) -> None:
        super().__init__(mensagem)
        self.recuperavel = recuperavel


class ProcessadorDeTarefa(ABC):
    def __init__(self, identificador_do_worker: str, barramento: BarramentoDeMensagens) -> None:
        self._identificador_do_worker = identificador_do_worker
        self._barramento = barramento

    def processar(self, mensagem: dict[str, Any]) -> None:
        """Nunca levanta: uma mensagem ruim vira resposta de falha, não queda do worker."""
        inicio = time.perf_counter()
        try:
            tarefa = interpretar_mensagem_de_tarefa(mensagem)
        except MensagemIncompativel as erro:
            self._responder_falha_de_mensagem(mensagem, str(erro))
            return

        try:
            self._conferir_compatibilidade(tarefa["versao_do_modelo"])
            embeddings = self._extrair(tarefa["sequencias"])
            duracao = time.perf_counter() - inicio
            self._responder_resultado(tarefa, embeddings, duracao)
        except ErroDeProcessamento as erro:
            self._responder_falha(tarefa, str(erro), erro.recuperavel)
        except Exception as erro:
            self._responder_falha(tarefa, f"{type(erro).__name__}: {erro}", recuperavel=True)
        finally:
            self._apos_processar()

    @abstractmethod
    def _extrair(self, sequencias) -> list: ...

    @abstractmethod
    def _conferir_compatibilidade(self, versao_do_modelo: str) -> None: ...

    @abstractmethod
    def _dispositivo(self) -> str: ...

    def _apos_processar(self) -> None:
        return None

    def _responder_resultado(self, tarefa: dict[str, Any], embeddings: list, duracao: float) -> None:
        resultado = ResultadoDaTarefa(
            identificador_da_tarefa=tarefa["identificador_da_tarefa"],
            identificador_da_execucao=tarefa["identificador_da_execucao"],
            identificador_da_tentativa=tarefa["identificador_da_tentativa"],
            identificador_do_worker=self._identificador_do_worker,
            embeddings=tuple(embeddings),
            duracao_em_segundos=round(duracao, 4),
            dispositivo=self._dispositivo(),
        )
        self._barramento.publicar_resultado(montar_mensagem_de_resultado(resultado))

    def _responder_falha_de_mensagem(self, mensagem: dict[str, Any], motivo: str) -> None:
        identificador_da_tarefa = mensagem.get("identificador_da_tarefa")
        identificador_da_tentativa = mensagem.get("identificador_da_tentativa")
        if not identificador_da_tarefa or not identificador_da_tentativa:
            registrador.error("Descartei mensagem sem identificadores legíveis: %s", motivo)
            return
        falha = FalhaDaTarefa(
            identificador_da_tarefa=identificador_da_tarefa,
            identificador_da_execucao=mensagem.get("identificador_da_execucao", ""),
            identificador_da_tentativa=identificador_da_tentativa,
            identificador_do_worker=self._identificador_do_worker,
            mensagem=motivo,
            recuperavel=False,
        )
        self._barramento.publicar_resultado(montar_mensagem_de_falha(falha))

    def _responder_falha(self, tarefa: dict[str, Any], mensagem: str, recuperavel: bool) -> None:
        falha = FalhaDaTarefa(
            identificador_da_tarefa=tarefa["identificador_da_tarefa"],
            identificador_da_execucao=tarefa["identificador_da_execucao"],
            identificador_da_tentativa=tarefa["identificador_da_tentativa"],
            identificador_do_worker=self._identificador_do_worker,
            mensagem=mensagem,
            recuperavel=recuperavel,
        )
        self._barramento.publicar_resultado(montar_mensagem_de_falha(falha))


class ProcessadorComExtrator(ProcessadorDeTarefa):
    def __init__(
        self,
        identificador_do_worker: str,
        barramento: BarramentoDeMensagens,
        extrator: ExtratorDeEmbeddings,
    ) -> None:
        super().__init__(identificador_do_worker, barramento)
        self._extrator = extrator

    def _extrair(self, sequencias) -> list:
        return self._extrator.extrair(sequencias)

    def _conferir_compatibilidade(self, versao_do_modelo: str) -> None:
        if versao_do_modelo != self._extrator.versao_do_modelo:
            raise ErroDeProcessamento(
                f"Este worker carrega {self._extrator.versao_do_modelo} e a tarefa pede "
                f"{versao_do_modelo}.",
                recuperavel=True,
            )

    def _dispositivo(self) -> str:
        return self._extrator.dispositivo

    def _apos_processar(self) -> None:
        liberar = getattr(self._extrator, "liberar_memoria", None)
        if callable(liberar):
            liberar()
