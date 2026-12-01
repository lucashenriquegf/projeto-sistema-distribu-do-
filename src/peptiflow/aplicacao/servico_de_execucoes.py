"""Casos de uso que a API expõe ao solicitante."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from peptiflow.aplicacao.balanceamento import NenhumWorkerCompativel
from peptiflow.aplicacao.despachante import (
    Despachante,
    FalhaAoPublicarTarefa,
    TarefaJaFoiReservada,
)
from peptiflow.aplicacao.divisor_de_lotes import DivisorDeExecucao
from peptiflow.aplicacao.validacao import LeitorDeCsvDeSequencias, Rejeicao
from peptiflow.dominio.contratos import (
    ArmazenamentoDeArquivos,
    RepositorioDeExecucoes,
    RepositorioDeTarefas,
)
from peptiflow.dominio.eventos import (
    ExecucaoDividida,
    ExecucaoRecebida,
    PublicadorDeEventos,
)
from peptiflow.dominio.modelos import Execucao, Tarefa, novo_identificador

SOLICITANTE_PADRAO = "anonimo"

registrador = logging.getLogger("peptiflow.servico")


def caminho_do_resultado_da_execucao(identificador_da_execucao: str) -> str:
    return f"execucoes/{identificador_da_execucao}/embeddings.csv"


class ExecucaoNaoEncontrada(Exception):
    pass


class ResultadoIndisponivel(Exception):
    pass


@dataclass(frozen=True)
class EnvioAceito:
    identificador_da_execucao: str
    total_de_sequencias: int
    total_de_tarefas: int
    tarefas_despachadas: int
    rejeicoes: tuple[Rejeicao, ...]


@dataclass(frozen=True)
class AndamentoDaTarefa:
    identificador: str
    indice: int
    situacao: str
    tentativas_realizadas: int
    identificador_do_worker: str | None
    quantidade_de_sequencias: int


@dataclass(frozen=True)
class AndamentoDaExecucao:
    identificador: str
    situacao: str
    progresso: float
    total_de_sequencias: int
    total_de_tarefas: int
    tarefas_concluidas: int
    tarefas_com_falha: int
    caminho_do_resultado: str | None
    tarefas: tuple[AndamentoDaTarefa, ...]


class ServicoDeExecucoes:
    def __init__(
        self,
        repositorio_de_execucoes: RepositorioDeExecucoes,
        repositorio_de_tarefas: RepositorioDeTarefas,
        leitor_de_csv: LeitorDeCsvDeSequencias,
        divisor: DivisorDeExecucao,
        despachante: Despachante,
        armazenamento: ArmazenamentoDeArquivos,
        publicador: PublicadorDeEventos,
        versao_do_modelo: str,
    ) -> None:
        self._execucoes = repositorio_de_execucoes
        self._tarefas = repositorio_de_tarefas
        self._leitor = leitor_de_csv
        self._divisor = divisor
        self._despachante = despachante
        self._armazenamento = armazenamento
        self._publicador = publicador
        self._versao_do_modelo = versao_do_modelo

    def receber_envio(
        self,
        identificador_do_solicitante: str,
        nome_do_arquivo: str,
        conteudo: bytes,
    ) -> EnvioAceito:
        validacao = self._leitor.ler(conteudo)

        execucao = Execucao(
            identificador=novo_identificador(),
            identificador_do_solicitante=identificador_do_solicitante,
            nome_do_arquivo=nome_do_arquivo,
            total_de_sequencias=len(validacao.sequencias),
            versao_do_modelo=self._versao_do_modelo,
        )
        self._execucoes.inserir(execucao)
        self._publicador.publicar(
            ExecucaoRecebida(
                identificador_da_execucao=execucao.identificador,
                total_de_sequencias=execucao.total_de_sequencias,
            )
        )

        tarefas = self._divisor.dividir(execucao.identificador, validacao.sequencias, self._versao_do_modelo)
        self._tarefas.inserir_muitas(tarefas)
        execucao.registrar_divisao(len(tarefas))
        self._execucoes.atualizar(execucao)
        self._publicador.publicar(
            ExecucaoDividida(
                identificador_da_execucao=execucao.identificador,
                total_de_tarefas=len(tarefas),
            )
        )

        despachadas = self._despachar(tarefas)
        return EnvioAceito(
            identificador_da_execucao=execucao.identificador,
            total_de_sequencias=execucao.total_de_sequencias,
            total_de_tarefas=len(tarefas),
            tarefas_despachadas=despachadas,
            rejeicoes=tuple(validacao.rejeicoes),
        )

    def consultar_andamento(self, identificador_da_execucao: str) -> AndamentoDaExecucao:
        execucao = self._execucoes.obter(identificador_da_execucao)
        if execucao is None:
            raise ExecucaoNaoEncontrada(f"Execução {identificador_da_execucao} não existe.")

        tarefas = self._tarefas.listar_por_execucao(identificador_da_execucao)
        return AndamentoDaExecucao(
            identificador=execucao.identificador,
            situacao=execucao.situacao.value,
            progresso=execucao.progresso,
            total_de_sequencias=execucao.total_de_sequencias,
            total_de_tarefas=execucao.total_de_tarefas,
            tarefas_concluidas=execucao.tarefas_concluidas,
            tarefas_com_falha=execucao.tarefas_com_falha,
            caminho_do_resultado=execucao.caminho_do_resultado,
            tarefas=tuple(
                AndamentoDaTarefa(
                    identificador=tarefa.identificador,
                    indice=tarefa.indice,
                    situacao=tarefa.situacao.value,
                    tentativas_realizadas=tarefa.tentativas_realizadas,
                    identificador_do_worker=tarefa.identificador_do_worker,
                    quantidade_de_sequencias=tarefa.quantidade_de_sequencias,
                )
                for tarefa in sorted(tarefas, key=lambda item: item.indice)
            ),
        )

    def listar_execucoes(self, identificador_do_solicitante: str) -> list[AndamentoDaExecucao]:
        execucoes = self._execucoes.listar_por_solicitante(identificador_do_solicitante)
        return [self.consultar_andamento(execucao.identificador) for execucao in execucoes]

    def obter_resultado(self, identificador_da_execucao: str) -> tuple[str, bytes]:
        execucao = self._execucoes.obter(identificador_da_execucao)
        if execucao is None:
            raise ExecucaoNaoEncontrada(f"Execução {identificador_da_execucao} não existe.")
        if not execucao.caminho_do_resultado:
            raise ResultadoIndisponivel(
                f"A execução {identificador_da_execucao} está em {execucao.situacao.value}; "
                "o arquivo fica disponível quando ela encerrar."
            )
        caminho_relativo = caminho_do_resultado_da_execucao(execucao.identificador)
        return f"embeddings_{execucao.identificador}.csv", self._armazenamento.ler_bytes(caminho_relativo)

    def _despachar(self, tarefas: list[Tarefa]) -> int:
        despachadas = 0
        for tarefa in tarefas:
            try:
                self._despachante.despachar(tarefa)
            except (NenhumWorkerCompativel, TarefaJaFoiReservada):
                # A execução já existe e o supervisor cuida do que não saiu agora.
                continue
            except FalhaAoPublicarTarefa as erro:
                registrador.error("%s A tentativa expira e o supervisor reenvia.", erro)
                continue
            except Exception:
                # A execução já foi aceita; a tarefa voltou a pendente e a ronda a despacha.
                registrador.exception("Falha ao despachar a tarefa %s.", tarefa.identificador)
                continue
            despachadas += 1
        return despachadas
