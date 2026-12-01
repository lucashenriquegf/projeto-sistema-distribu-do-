"""Testes da API com o núcleo em memória.

Só rodam onde o FastAPI está instalado; o restante da suíte não depende dele.
"""

from __future__ import annotations

import pytest
from conftest import AmbienteDeTeste, montar_configuracao, montar_csv

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from peptiflow.api import principal as modulo_da_api  # noqa: E402


@pytest.fixture
def cliente_e_ambiente():
    ambiente = AmbienteDeTeste(montar_configuracao())
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    modulo_da_api.definir_nucleo(ambiente.nucleo)
    try:
        with TestClient(modulo_da_api.aplicacao) as cliente:
            yield cliente, ambiente
    finally:
        modulo_da_api.definir_nucleo(None)


def enviar(cliente, conteudo: bytes, solicitante: str = "pesquisador-a"):
    return cliente.post(
        "/execucoes",
        files={"arquivo": ("entrada.csv", conteudo, "text/csv")},
        headers={"X-Solicitante": solicitante},
    )


def test_envio_devolve_o_identificador_da_execucao(cliente_e_ambiente):
    cliente, _ = cliente_e_ambiente

    resposta = enviar(cliente, montar_csv(6))

    assert resposta.status_code == 202
    assert resposta.json()["total_de_tarefas"] == 3


def test_envio_de_csv_invalido_devolve_422(cliente_e_ambiente):
    cliente, _ = cliente_e_ambiente

    resposta = enviar(cliente, b"nome,cadeia\npep-1,ACDE\n")

    assert resposta.status_code == 422


def test_consulta_de_execucao_inexistente_devolve_404(cliente_e_ambiente):
    cliente, _ = cliente_e_ambiente

    resposta = cliente.get("/execucoes/inexistente")

    assert resposta.status_code == 404


def test_resultado_antes_do_fim_devolve_409(cliente_e_ambiente):
    cliente, _ = cliente_e_ambiente
    identificador = enviar(cliente, montar_csv(4)).json()["identificador_da_execucao"]

    resposta = cliente.get(f"/execucoes/{identificador}/resultado")

    assert resposta.status_code == 409


def test_resultado_fica_disponivel_depois_do_processamento(cliente_e_ambiente):
    cliente, ambiente = cliente_e_ambiente
    identificador = enviar(cliente, montar_csv(4)).json()["identificador_da_execucao"]

    ambiente.processar_e_responder()
    resposta = cliente.get(f"/execucoes/{identificador}/resultado")

    assert resposta.status_code == 200
    assert resposta.headers["content-type"].startswith("text/csv")


def test_listagem_mostra_apenas_as_execucoes_do_solicitante(cliente_e_ambiente):
    cliente, _ = cliente_e_ambiente
    enviar(cliente, montar_csv(2), solicitante="pesquisador-a")
    enviar(cliente, montar_csv(2, prefixo="beta"), solicitante="pesquisador-b")

    resposta = cliente.get("/execucoes", headers={"X-Solicitante": "pesquisador-b"})

    assert len(resposta.json()) == 1


def test_listagem_de_workers_mostra_a_carga_pendente(cliente_e_ambiente):
    cliente, _ = cliente_e_ambiente
    enviar(cliente, montar_csv(8))

    workers = cliente.get("/workers").json()

    assert sum(worker["tarefas_pendentes"] for worker in workers) == 4


def test_saude_informa_a_estrategia_de_balanceamento(cliente_e_ambiente):
    cliente, _ = cliente_e_ambiente

    saude = cliente.get("/saude").json()

    assert saude["estrategia_de_balanceamento"] == "menor_carga"
    assert saude["workers_vivos"] == 2
