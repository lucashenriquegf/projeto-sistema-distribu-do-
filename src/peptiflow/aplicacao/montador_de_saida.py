"""Reunião dos embeddings de uma execução em um único arquivo de saída."""

from __future__ import annotations

from peptiflow.aplicacao.servico_de_execucoes import caminho_do_resultado_da_execucao
from peptiflow.dominio.contratos import ArmazenamentoDeArquivos, RepositorioDeEmbeddings
from peptiflow.dominio.modelos import Execucao


class MontadorDeSaida:
    def __init__(
        self,
        repositorio_de_embeddings: RepositorioDeEmbeddings,
        armazenamento: ArmazenamentoDeArquivos,
    ) -> None:
        self._embeddings = repositorio_de_embeddings
        self._armazenamento = armazenamento

    def montar(self, execucao: Execucao) -> str:
        embeddings = self._embeddings.listar_por_execucao(execucao.identificador)
        if not embeddings:
            raise ValueError(f"A execução {execucao.identificador} não tem embeddings para reunir.")

        dimensao = embeddings[0].dimensao
        cabecalho = ["identificador", *[f"d{posicao}" for posicao in range(dimensao)]]
        linhas = [
            [embedding.identificador_externo, *embedding.vetor]
            for embedding in sorted(embeddings, key=lambda item: item.identificador_externo)
        ]
        caminho_relativo = caminho_do_resultado_da_execucao(execucao.identificador)
        return self._armazenamento.gravar_csv(caminho_relativo, linhas, cabecalho)
