"""Painel do solicitante: envia o CSV, acompanha o andamento e baixa o resultado.

O painel só fala com a API; ele não conhece banco, fila nem worker.
"""

from __future__ import annotations

import os

import httpx
import pandas
import streamlit

ENDERECO_DA_API = os.getenv("PEPTIFLOW_API_URL", "http://localhost:8000")
TEMPO_LIMITE = 30.0


def montar_cliente(solicitante: str) -> httpx.Client:
    return httpx.Client(
        base_url=ENDERECO_DA_API,
        headers={"X-Solicitante": solicitante},
        timeout=TEMPO_LIMITE,
    )


def enviar_arquivo(cliente: httpx.Client, nome: str, conteudo: bytes) -> dict:
    resposta = cliente.post("/execucoes", files={"arquivo": (nome, conteudo, "text/csv")})
    if resposta.status_code >= 400:
        raise RuntimeError(resposta.json().get("detail", resposta.text))
    return resposta.json()


def listar_execucoes(cliente: httpx.Client) -> list[dict]:
    resposta = cliente.get("/execucoes")
    resposta.raise_for_status()
    return resposta.json()


def listar_workers(cliente: httpx.Client) -> list[dict]:
    resposta = cliente.get("/workers")
    resposta.raise_for_status()
    return resposta.json()


def baixar_resultado(cliente: httpx.Client, identificador: str) -> bytes:
    resposta = cliente.get(f"/execucoes/{identificador}/resultado")
    resposta.raise_for_status()
    return resposta.content


def desenhar_envio(cliente: httpx.Client) -> None:
    streamlit.subheader("Enviar sequências")
    streamlit.caption("CSV com as colunas identificador e sequencia.")
    arquivo = streamlit.file_uploader("Arquivo CSV", type=["csv"])
    if arquivo is None:
        return
    if not streamlit.button("Enviar para processamento"):
        return
    try:
        aceito = enviar_arquivo(cliente, arquivo.name, arquivo.getvalue())
    except RuntimeError as erro:
        streamlit.error(str(erro))
        return
    streamlit.success(f"Execução {aceito['identificador_da_execucao']} criada.")
    streamlit.write(
        f"{aceito['total_de_sequencias']} sequências em {aceito['total_de_tarefas']} tarefas, "
        f"{aceito['tarefas_despachadas']} já despachadas."
    )
    if aceito["sequencias_rejeitadas"]:
        streamlit.warning(f"{len(aceito['sequencias_rejeitadas'])} linhas foram recusadas.")
        streamlit.dataframe(pandas.DataFrame(aceito["sequencias_rejeitadas"]), use_container_width=True)


def desenhar_execucoes(cliente: httpx.Client) -> None:
    streamlit.subheader("Minhas execuções")
    execucoes = listar_execucoes(cliente)
    if not execucoes:
        streamlit.info("Nenhum envio ainda.")
        return

    for execucao in execucoes:
        rotulo = f"{execucao['identificador'][:8]} · {execucao['situacao']} · {int(execucao['progresso'] * 100)}%"
        with streamlit.expander(rotulo, expanded=False):
            streamlit.progress(min(1.0, execucao["progresso"]))
            colunas = streamlit.columns(4)
            colunas[0].metric("Sequências", execucao["total_de_sequencias"])
            colunas[1].metric("Tarefas", execucao["total_de_tarefas"])
            colunas[2].metric("Concluídas", execucao["tarefas_concluidas"])
            colunas[3].metric("Com falha", execucao["tarefas_com_falha"])
            if execucao["tarefas"]:
                streamlit.dataframe(pandas.DataFrame(execucao["tarefas"]), use_container_width=True)
            if execucao["resultado_disponivel"]:
                streamlit.download_button(
                    "Baixar embeddings",
                    data=baixar_resultado(cliente, execucao["identificador"]),
                    file_name=f"embeddings_{execucao['identificador']}.csv",
                    mime="text/csv",
                    key=f"baixar-{execucao['identificador']}",
                )


def desenhar_workers(cliente: httpx.Client) -> None:
    streamlit.subheader("Workers")
    workers = listar_workers(cliente)
    if not workers:
        streamlit.warning("Nenhum worker enviou sinal de atividade ainda.")
        return
    streamlit.dataframe(pandas.DataFrame(workers), use_container_width=True)


def principal() -> None:
    streamlit.set_page_config(page_title="PeptiFlow", layout="wide")
    streamlit.title("PeptiFlow")
    streamlit.caption("Extração distribuída de embeddings de peptídeos com ESM-2 em GPU.")

    solicitante = streamlit.sidebar.text_input("Solicitante", value="pesquisador-a")
    if streamlit.sidebar.button("Atualizar"):
        streamlit.rerun()

    with montar_cliente(solicitante) as cliente:
        try:
            saude = cliente.get("/saude").json()
        except httpx.HTTPError as erro:
            streamlit.error(f"A API não respondeu em {ENDERECO_DA_API}: {erro}")
            return
        streamlit.sidebar.metric("Workers vivos", saude["workers_vivos"])
        streamlit.sidebar.write(f"Balanceamento: {saude['estrategia_de_balanceamento']}")

        desenhar_envio(cliente)
        desenhar_execucoes(cliente)
        desenhar_workers(cliente)


principal()
