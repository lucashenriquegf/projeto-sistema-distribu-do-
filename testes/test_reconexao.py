"""Testes da reespera de conexão com a infraestrutura."""

from __future__ import annotations

import pytest

from peptiflow.infraestrutura import reconexao


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    monkeypatch.setattr(reconexao, "ESPERA_INICIAL_EM_SEGUNDOS", 0.0)
    monkeypatch.setattr(reconexao, "ESPERA_MAXIMA_EM_SEGUNDOS", 0.0)


def test_devolve_o_resultado_na_primeira_tentativa_bem_sucedida():
    chamadas = []

    def acao():
        chamadas.append(1)
        return "pronto"

    assert reconexao.insistir(acao, tentativas=3, descricao="teste") == "pronto"
    assert len(chamadas) == 1


def test_repete_ate_conseguir():
    chamadas = []

    def acao():
        chamadas.append(1)
        if len(chamadas) < 3:
            raise ConnectionError("broker ainda subindo")
        return "pronto"

    assert reconexao.insistir(acao, tentativas=5, descricao="teste") == "pronto"
    assert len(chamadas) == 3


def test_relanca_o_erro_original_ao_esgotar_as_tentativas():
    def acao():
        raise ConnectionError("broker fora do ar")

    with pytest.raises(ConnectionError, match="fora do ar"):
        reconexao.insistir(acao, tentativas=2, descricao="teste")


def test_nao_repete_erro_fora_da_lista():
    chamadas = []

    def acao():
        chamadas.append(1)
        raise ValueError("url inválida")

    with pytest.raises(ValueError):
        reconexao.insistir(
            acao, tentativas=5, descricao="teste", erros=(ConnectionError,)
        )
    assert len(chamadas) == 1
