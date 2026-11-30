"""Contrato das mensagens trocadas entre coordenador e workers.

Combinado antes da divisão das atividades: identificador da execução, da
tarefa, da tentativa, versão do modelo, sequências e resultado ou erro. Toda
mensagem carrega a versão do protocolo para que um worker antigo possa ser
recusado em vez de produzir resultado inválido.

A validação é do pydantic: tipo, campo obrigatório, item aninhado e número do
vetor são declarados no modelo, e qualquer violação sai como
`MensagemIncompativel` com o caminho do campo. Escrever essa checagem à mão foi
fonte de defeito antes (campo lido com `[]` virava `KeyError` e derrubava o
coordenador), e o pydantic já é dependência do projeto por causa da API.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from peptiflow.dominio.modelos import (
    Embedding,
    FalhaDaTarefa,
    ResultadoDaTarefa,
    Sequencia,
    Tarefa,
    Tentativa,
)

VERSAO_DO_PROTOCOLO = "1.0"

TIPO_TAREFA = "tarefa"
TIPO_RESULTADO = "resultado"
TIPO_FALHA = "falha"
TIPO_SINAL_DE_ATIVIDADE = "sinal_de_atividade"

TextoObrigatorio = Annotated[str, Field(min_length=1)]


class MensagemIncompativel(Exception):
    pass


class _MensagemBase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    versao_do_protocolo: Literal[VERSAO_DO_PROTOCOLO]


class SequenciaNaMensagem(BaseModel):
    identificador: TextoObrigatorio
    residuos: TextoObrigatorio


class EmbeddingNaMensagem(BaseModel):
    identificador: TextoObrigatorio
    vetor: Annotated[list[float], Field(min_length=1)]


class CapacidadeNaMensagem(BaseModel):
    memoria_gpu_mb: Annotated[int, Field(gt=0)]
    tamanho_maximo_do_lote: Annotated[int, Field(gt=0)]
    comprimento_maximo_da_sequencia: Annotated[int, Field(gt=0)]
    versoes_do_modelo: Annotated[list[TextoObrigatorio], Field(min_length=1)]


class MensagemDeTarefa(_MensagemBase):
    tipo: Literal[TIPO_TAREFA] = TIPO_TAREFA
    identificador_da_execucao: TextoObrigatorio
    identificador_da_tarefa: TextoObrigatorio
    identificador_da_tentativa: TextoObrigatorio
    numero_da_tentativa: Annotated[int, Field(gt=0)]
    versao_do_modelo: TextoObrigatorio
    sequencias: Annotated[list[SequenciaNaMensagem], Field(min_length=1)]


class MensagemDeResultado(_MensagemBase):
    tipo: Literal[TIPO_RESULTADO] = TIPO_RESULTADO
    identificador_da_execucao: TextoObrigatorio
    identificador_da_tarefa: TextoObrigatorio
    identificador_da_tentativa: TextoObrigatorio
    identificador_do_worker: TextoObrigatorio
    dispositivo: str = "desconhecido"
    duracao_em_segundos: float = 0.0
    embeddings: list[EmbeddingNaMensagem] = Field(default_factory=list)


class MensagemDeFalha(_MensagemBase):
    tipo: Literal[TIPO_FALHA] = TIPO_FALHA
    identificador_da_execucao: TextoObrigatorio
    identificador_da_tarefa: TextoObrigatorio
    identificador_da_tentativa: TextoObrigatorio
    identificador_do_worker: TextoObrigatorio
    mensagem: str = "erro não informado"
    recuperavel: bool = True


class MensagemDeSinalDeAtividade(_MensagemBase):
    tipo: Literal[TIPO_SINAL_DE_ATIVIDADE] = TIPO_SINAL_DE_ATIVIDADE
    identificador_do_worker: TextoObrigatorio
    nome_da_fila: TextoObrigatorio
    capacidade: CapacidadeNaMensagem


def montar_mensagem_de_tarefa(tarefa: Tarefa, tentativa: Tentativa) -> dict[str, Any]:
    return MensagemDeTarefa(
        versao_do_protocolo=VERSAO_DO_PROTOCOLO,
        identificador_da_execucao=tarefa.identificador_da_execucao,
        identificador_da_tarefa=tarefa.identificador,
        identificador_da_tentativa=tentativa.identificador,
        numero_da_tentativa=tentativa.numero,
        versao_do_modelo=tarefa.versao_do_modelo,
        sequencias=[
            SequenciaNaMensagem(
                identificador=sequencia.identificador_externo, residuos=sequencia.residuos
            )
            for sequencia in tarefa.sequencias
        ],
    ).model_dump()


def interpretar_mensagem_de_tarefa(mensagem: dict[str, Any]) -> dict[str, Any]:
    validada = _validar(MensagemDeTarefa, mensagem)
    return {
        "identificador_da_execucao": validada.identificador_da_execucao,
        "identificador_da_tarefa": validada.identificador_da_tarefa,
        "identificador_da_tentativa": validada.identificador_da_tentativa,
        "numero_da_tentativa": validada.numero_da_tentativa,
        "versao_do_modelo": validada.versao_do_modelo,
        "sequencias": [
            Sequencia(item.identificador, item.residuos) for item in validada.sequencias
        ],
    }


def montar_mensagem_de_resultado(resultado: ResultadoDaTarefa) -> dict[str, Any]:
    return MensagemDeResultado(
        versao_do_protocolo=VERSAO_DO_PROTOCOLO,
        identificador_da_execucao=resultado.identificador_da_execucao,
        identificador_da_tarefa=resultado.identificador_da_tarefa,
        identificador_da_tentativa=resultado.identificador_da_tentativa,
        identificador_do_worker=resultado.identificador_do_worker,
        dispositivo=resultado.dispositivo,
        duracao_em_segundos=resultado.duracao_em_segundos,
        embeddings=[
            EmbeddingNaMensagem(identificador=embedding.identificador_externo, vetor=list(embedding.vetor))
            for embedding in resultado.embeddings
        ],
    ).model_dump()


def interpretar_mensagem_de_resultado(mensagem: dict[str, Any]) -> ResultadoDaTarefa:
    validada = _validar(MensagemDeResultado, mensagem)
    return ResultadoDaTarefa(
        identificador_da_tarefa=validada.identificador_da_tarefa,
        identificador_da_execucao=validada.identificador_da_execucao,
        identificador_da_tentativa=validada.identificador_da_tentativa,
        identificador_do_worker=validada.identificador_do_worker,
        embeddings=tuple(
            Embedding(item.identificador, tuple(item.vetor)) for item in validada.embeddings
        ),
        duracao_em_segundos=validada.duracao_em_segundos,
        dispositivo=validada.dispositivo,
    )


def montar_mensagem_de_falha(falha: FalhaDaTarefa) -> dict[str, Any]:
    return MensagemDeFalha(
        versao_do_protocolo=VERSAO_DO_PROTOCOLO,
        identificador_da_execucao=falha.identificador_da_execucao,
        identificador_da_tarefa=falha.identificador_da_tarefa,
        identificador_da_tentativa=falha.identificador_da_tentativa,
        identificador_do_worker=falha.identificador_do_worker,
        mensagem=falha.mensagem,
        recuperavel=falha.recuperavel,
    ).model_dump()


def interpretar_mensagem_de_falha(mensagem: dict[str, Any]) -> FalhaDaTarefa:
    validada = _validar(MensagemDeFalha, mensagem)
    return FalhaDaTarefa(
        identificador_da_tarefa=validada.identificador_da_tarefa,
        identificador_da_execucao=validada.identificador_da_execucao,
        identificador_da_tentativa=validada.identificador_da_tentativa,
        identificador_do_worker=validada.identificador_do_worker,
        mensagem=validada.mensagem,
        recuperavel=validada.recuperavel,
    )


def montar_sinal_de_atividade(
    identificador_do_worker: str,
    nome_da_fila: str,
    capacidade: dict[str, Any],
) -> dict[str, Any]:
    return MensagemDeSinalDeAtividade(
        versao_do_protocolo=VERSAO_DO_PROTOCOLO,
        identificador_do_worker=identificador_do_worker,
        nome_da_fila=nome_da_fila,
        capacidade=CapacidadeNaMensagem(**capacidade),
    ).model_dump()


def interpretar_sinal_de_atividade(mensagem: dict[str, Any]) -> dict[str, Any]:
    validada = _validar(MensagemDeSinalDeAtividade, mensagem)
    return {
        "identificador_do_worker": validada.identificador_do_worker,
        "nome_da_fila": validada.nome_da_fila,
        "capacidade": validada.capacidade.model_dump(),
    }


def _validar(modelo: type[BaseModel], mensagem: dict[str, Any]):
    if not isinstance(mensagem, dict):
        raise MensagemIncompativel("A mensagem precisa ser um objeto JSON.")
    try:
        return modelo.model_validate(mensagem)
    except ValidationError as erro:
        raise MensagemIncompativel(_descrever(modelo, erro)) from erro


def _descrever(modelo: type[BaseModel], erro: ValidationError) -> str:
    problemas = []
    for detalhe in erro.errors():
        campo = ".".join(str(parte) for parte in detalhe["loc"]) or "mensagem"
        problemas.append(f"{campo}: {detalhe['msg']}")
    return f"Mensagem recusada por {modelo.__name__}: " + "; ".join(problemas)
