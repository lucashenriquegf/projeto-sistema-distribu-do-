"""API do PeptiFlow: recebe envios, informa andamento e entrega resultados."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile, status
from fastapi.responses import Response

from peptiflow.api.esquemas import (
    EnvioRespondido,
    ExecucaoRespondida,
    RejeicaoRespondida,
    RondaRespondida,
    SaudeRespondida,
    TarefaRespondida,
    WorkerRespondido,
)
from peptiflow.aplicacao.protocolo import VERSAO_DO_PROTOCOLO
from peptiflow.aplicacao.servico_de_execucoes import (
    SOLICITANTE_PADRAO,
    AndamentoDaExecucao,
    ExecucaoNaoEncontrada,
    ResultadoIndisponivel,
)
from peptiflow.aplicacao.validacao import ArquivoInvalido
from peptiflow.dominio.modelos import agora
from peptiflow.montagem import NucleoDoCoordenador, montar_nucleo_de_producao

registrador = logging.getLogger("peptiflow.api")

TAMANHO_MAXIMO_DO_ARQUIVO = 64 * 1024 * 1024

# O nome da constante 422 mudou entre versões do FastAPI; o número não.
CODIGO_ARQUIVO_INVALIDO = 422

_nucleo: NucleoDoCoordenador | None = None


@asynccontextmanager
async def ciclo_de_vida(_aplicacao: FastAPI):
    global _nucleo
    if _nucleo is None:
        # Sem isso os avisos do despacho e da mensageria não aparecem no log do container.
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        _nucleo = montar_nucleo_de_producao()
        registrador.info("API ligada ao coordenador.")
    yield


aplicacao = FastAPI(
    title="PeptiFlow",
    version="1.0.0",
    description="Extração distribuída de embeddings de peptídeos com ESM-2 em GPU.",
    lifespan=ciclo_de_vida,
)


def definir_nucleo(nucleo: NucleoDoCoordenador | None) -> None:
    """Permite que os testes injetem o núcleo em memória e o limpem depois."""
    global _nucleo
    _nucleo = nucleo


def obter_nucleo() -> NucleoDoCoordenador:
    if _nucleo is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A API ainda não terminou de iniciar.",
        )
    return _nucleo


Nucleo = Annotated[NucleoDoCoordenador, Depends(obter_nucleo)]


@aplicacao.get("/saude", response_model=SaudeRespondida)
def consultar_saude(nucleo: Nucleo) -> SaudeRespondida:
    limite = timedelta(seconds=nucleo.configuracao.coordenador.limite_sem_sinal_em_segundos)
    instante = agora()
    vivos = sum(1 for worker in nucleo.registro_de_workers.listar_workers() if worker.esta_vivo(limite, instante))
    return SaudeRespondida(
        situacao="no ar",
        versao_do_protocolo=VERSAO_DO_PROTOCOLO,
        estrategia_de_balanceamento=nucleo.configuracao.coordenador.estrategia_de_balanceamento,
        workers_vivos=vivos,
    )


@aplicacao.post("/execucoes", response_model=EnvioRespondido, status_code=status.HTTP_202_ACCEPTED)
async def enviar_csv(
    nucleo: Nucleo,
    arquivo: UploadFile,
    solicitante: Annotated[str, Header(alias="X-Solicitante")] = SOLICITANTE_PADRAO,
) -> EnvioRespondido:
    conteudo = await arquivo.read()
    if len(conteudo) > TAMANHO_MAXIMO_DO_ARQUIVO:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"O arquivo passa de {TAMANHO_MAXIMO_DO_ARQUIVO // (1024 * 1024)} MB.",
        )

    try:
        aceito = nucleo.servico_de_execucoes.receber_envio(
            identificador_do_solicitante=solicitante,
            nome_do_arquivo=arquivo.filename or "sem_nome.csv",
            conteudo=conteudo,
        )
    except ArquivoInvalido as erro:
        raise HTTPException(status_code=CODIGO_ARQUIVO_INVALIDO, detail=str(erro)) from erro

    return EnvioRespondido(
        identificador_da_execucao=aceito.identificador_da_execucao,
        total_de_sequencias=aceito.total_de_sequencias,
        total_de_tarefas=aceito.total_de_tarefas,
        tarefas_despachadas=aceito.tarefas_despachadas,
        sequencias_rejeitadas=[
            RejeicaoRespondida(
                linha=rejeicao.linha,
                identificador=rejeicao.identificador_externo,
                motivo=rejeicao.motivo,
            )
            for rejeicao in aceito.rejeicoes
        ],
    )


@aplicacao.get("/execucoes", response_model=list[ExecucaoRespondida])
def listar_execucoes(
    nucleo: Nucleo,
    solicitante: Annotated[str, Header(alias="X-Solicitante")] = SOLICITANTE_PADRAO,
) -> list[ExecucaoRespondida]:
    andamentos = nucleo.servico_de_execucoes.listar_execucoes(solicitante)
    return [_responder_execucao(andamento) for andamento in andamentos]


@aplicacao.get("/execucoes/{identificador}", response_model=ExecucaoRespondida)
def consultar_execucao(nucleo: Nucleo, identificador: str) -> ExecucaoRespondida:
    try:
        andamento = nucleo.servico_de_execucoes.consultar_andamento(identificador)
    except ExecucaoNaoEncontrada as erro:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(erro)) from erro
    return _responder_execucao(andamento)


@aplicacao.get("/execucoes/{identificador}/resultado")
def baixar_resultado(nucleo: Nucleo, identificador: str) -> Response:
    try:
        nome, conteudo = nucleo.servico_de_execucoes.obter_resultado(identificador)
    except ExecucaoNaoEncontrada as erro:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(erro)) from erro
    except ResultadoIndisponivel as erro:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(erro)) from erro
    return Response(
        content=conteudo,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


@aplicacao.get("/workers", response_model=list[WorkerRespondido])
def listar_workers(nucleo: Nucleo) -> list[WorkerRespondido]:
    instante = agora()
    return [
        WorkerRespondido(
            identificador=worker.identificador,
            nome_da_fila=worker.nome_da_fila,
            situacao=worker.situacao.value,
            tarefas_pendentes=worker.tarefas_pendentes,
            memoria_gpu_mb=worker.capacidade.memoria_gpu_mb,
            tamanho_maximo_do_lote=worker.capacidade.tamanho_maximo_do_lote,
            versoes_do_modelo=list(worker.capacidade.versoes_do_modelo),
            segundos_desde_o_ultimo_sinal=round(
                (instante - worker.ultimo_sinal_de_atividade).total_seconds(), 1
            ),
        )
        for worker in nucleo.registro_de_workers.listar_workers()
    ]


@aplicacao.post("/manutencao/ronda", response_model=RondaRespondida)
def executar_ronda(nucleo: Nucleo) -> RondaRespondida:
    """Dispara uma ronda do supervisor, usada na demonstração de recuperação."""
    relatorio = nucleo.supervisor.executar_ronda()
    return RondaRespondida(
        workers_inativados=relatorio.workers_inativados,
        tarefas_reenviadas=relatorio.tarefas_reenviadas,
        tarefas_abandonadas=relatorio.tarefas_abandonadas,
        tarefas_despachadas=relatorio.tarefas_despachadas,
        tarefas_sem_worker_compativel=relatorio.tarefas_sem_worker_compativel,
    )


def _responder_execucao(andamento: AndamentoDaExecucao) -> ExecucaoRespondida:
    return ExecucaoRespondida(
        identificador=andamento.identificador,
        situacao=andamento.situacao,
        progresso=andamento.progresso,
        total_de_sequencias=andamento.total_de_sequencias,
        total_de_tarefas=andamento.total_de_tarefas,
        tarefas_concluidas=andamento.tarefas_concluidas,
        tarefas_com_falha=andamento.tarefas_com_falha,
        resultado_disponivel=bool(andamento.caminho_do_resultado),
        tarefas=[
            TarefaRespondida(
                identificador=tarefa.identificador,
                indice=tarefa.indice,
                situacao=tarefa.situacao,
                tentativas_realizadas=tarefa.tentativas_realizadas,
                identificador_do_worker=tarefa.identificador_do_worker,
                quantidade_de_sequencias=tarefa.quantidade_de_sequencias,
            )
            for tarefa in andamento.tarefas
        ],
    )
