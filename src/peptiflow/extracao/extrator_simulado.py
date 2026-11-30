"""Extrator determinístico, sem GPU, para testes e desenvolvimento local."""

from __future__ import annotations

import hashlib
import math
from typing import Sequence

from peptiflow.dominio.modelos import Embedding, Sequencia


class ExtratorSimulado:
    """Gera vetores reproduzíveis a partir do conteúdo da sequência.

    Não tem valor biológico: existe para exercitar distribuição, recuperação e
    painel sem depender de GPU, modelo baixado ou rede.
    """

    def __init__(self, dimensao: int = 32, versao_do_modelo: str = "simulado-v1") -> None:
        self._dimensao = dimensao
        self._versao_do_modelo = versao_do_modelo

    @property
    def versao_do_modelo(self) -> str:
        return self._versao_do_modelo

    @property
    def dispositivo(self) -> str:
        return "cpu"

    def extrair(self, sequencias: Sequence[Sequencia]) -> list[Embedding]:
        return [
            Embedding(sequencia.identificador_externo, self._vetor_de(sequencia.residuos))
            for sequencia in sequencias
        ]

    def _vetor_de(self, residuos: str) -> tuple[float, ...]:
        semente = hashlib.sha256(residuos.encode("utf-8")).digest()
        valores = []
        for posicao in range(self._dimensao):
            byte = semente[posicao % len(semente)]
            angulo = (byte / 255.0) * math.tau + posicao
            valores.append(round(math.sin(angulo), 6))
        return tuple(valores)
