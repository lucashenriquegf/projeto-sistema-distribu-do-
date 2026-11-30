"""Fábrica de extratores: o worker escolhe o modelo por configuração."""

from __future__ import annotations

from peptiflow.configuracao import ConfiguracaoDoWorker
from peptiflow.dominio.contratos import ExtratorDeEmbeddings
from peptiflow.extracao.extrator_esm2 import ExtratorEsm2
from peptiflow.extracao.extrator_simulado import ExtratorSimulado

TIPO_ESM2 = "esm2"
TIPO_SIMULADO = "simulado"


def criar_extrator(configuracao: ConfiguracaoDoWorker) -> ExtratorDeEmbeddings:
    if configuracao.tipo_de_extrator == TIPO_SIMULADO:
        return ExtratorSimulado(versao_do_modelo=configuracao.versao_do_modelo)
    if configuracao.tipo_de_extrator == TIPO_ESM2:
        return ExtratorEsm2(
            nome_do_modelo=configuracao.nome_do_modelo,
            versao_do_modelo=configuracao.versao_do_modelo,
            dispositivo_preferido=configuracao.dispositivo_preferido,
        )
    raise ValueError(
        f"Tipo de extrator '{configuracao.tipo_de_extrator}' não existe. "
        f"Disponíveis: {TIPO_ESM2}, {TIPO_SIMULADO}."
    )
