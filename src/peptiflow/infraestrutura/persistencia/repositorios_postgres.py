"""Repositórios PostgreSQL: o estado central das execuções, tarefas e tentativas."""

from __future__ import annotations

from typing import Sequence

from peptiflow.dominio.modelos import (
    CapacidadeDoWorker,
    Embedding,
    Execucao,
    Sequencia,
    SituacaoDaExecucao,
    SituacaoDaTarefa,
    SituacaoDaTentativa,
    SituacaoDoWorker,
    Tarefa,
    Tentativa,
    Worker,
)
from peptiflow.infraestrutura.persistencia.conexao import FabricaDeConexoes


class RepositorioDeExecucoesPostgres:
    def __init__(self, fabrica: FabricaDeConexoes) -> None:
        self._fabrica = fabrica

    def inserir(self, execucao: Execucao) -> None:
        with self._fabrica.transacao() as conexao:
            conexao.execute(
                """
                INSERT INTO solicitante (identificador, nome)
                VALUES (%s, %s)
                ON CONFLICT (identificador) DO NOTHING
                """,
                (execucao.identificador_do_solicitante, execucao.identificador_do_solicitante),
            )
            conexao.execute(
                """
                INSERT INTO execucao (
                    identificador, identificador_solicitante, nome_do_arquivo,
                    total_de_sequencias, versao_do_modelo, situacao, total_de_tarefas,
                    tarefas_concluidas, tarefas_com_falha, criada_em
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    execucao.identificador,
                    execucao.identificador_do_solicitante,
                    execucao.nome_do_arquivo,
                    execucao.total_de_sequencias,
                    execucao.versao_do_modelo,
                    execucao.situacao.value,
                    execucao.total_de_tarefas,
                    execucao.tarefas_concluidas,
                    execucao.tarefas_com_falha,
                    execucao.criada_em,
                ),
            )

    def obter(self, identificador: str) -> Execucao | None:
        with self._fabrica.transacao() as conexao:
            registro = conexao.execute(
                f"SELECT {self._colunas()} FROM execucao WHERE identificador = %s", (identificador,)
            ).fetchone()
        return self._montar(registro) if registro else None

    def atualizar(self, execucao: Execucao) -> None:
        with self._fabrica.transacao() as conexao:
            conexao.execute(
                """
                UPDATE execucao
                   SET situacao = %s,
                       total_de_tarefas = %s,
                       tarefas_concluidas = %s,
                       tarefas_com_falha = %s,
                       concluida_em = %s,
                       caminho_do_resultado = %s
                 WHERE identificador = %s
                """,
                (
                    execucao.situacao.value,
                    execucao.total_de_tarefas,
                    execucao.tarefas_concluidas,
                    execucao.tarefas_com_falha,
                    execucao.concluida_em,
                    execucao.caminho_do_resultado,
                    execucao.identificador,
                ),
            )

    def listar_por_solicitante(self, identificador_do_solicitante: str) -> list[Execucao]:
        with self._fabrica.transacao() as conexao:
            registros = conexao.execute(
                f"""
                SELECT {self._colunas()}
                  FROM execucao
                 WHERE identificador_solicitante = %s
                 ORDER BY criada_em DESC
                """,
                (identificador_do_solicitante,),
            ).fetchall()
        return [self._montar(registro) for registro in registros]

    def _colunas(self) -> str:
        return (
            "identificador, identificador_solicitante, nome_do_arquivo, total_de_sequencias, "
            "versao_do_modelo, situacao, total_de_tarefas, tarefas_concluidas, tarefas_com_falha, "
            "criada_em, concluida_em, caminho_do_resultado"
        )

    def _montar(self, registro) -> Execucao:
        return Execucao(
            identificador=registro[0],
            identificador_do_solicitante=registro[1],
            nome_do_arquivo=registro[2],
            total_de_sequencias=registro[3],
            versao_do_modelo=registro[4],
            situacao=SituacaoDaExecucao(registro[5]),
            total_de_tarefas=registro[6],
            tarefas_concluidas=registro[7],
            tarefas_com_falha=registro[8],
            criada_em=registro[9],
            concluida_em=registro[10],
            caminho_do_resultado=registro[11],
        )


class RepositorioDeTarefasPostgres:
    def __init__(self, fabrica: FabricaDeConexoes) -> None:
        self._fabrica = fabrica

    def inserir_muitas(self, tarefas: Sequence[Tarefa]) -> None:
        if not tarefas:
            return
        with self._fabrica.transacao() as conexao:
            for tarefa in tarefas:
                conexao.execute(
                    """
                    INSERT INTO tarefa (
                        identificador, identificador_execucao, indice, versao_do_modelo,
                        situacao, tentativas_realizadas, criada_em
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        tarefa.identificador,
                        tarefa.identificador_da_execucao,
                        tarefa.indice,
                        tarefa.versao_do_modelo,
                        tarefa.situacao.value,
                        tarefa.tentativas_realizadas,
                        tarefa.criada_em,
                    ),
                )
                for sequencia in tarefa.sequencias:
                    identificador_da_sequencia = conexao.execute(
                        """
                        INSERT INTO sequencia (
                            identificador_execucao, identificador_externo, residuos, comprimento
                        )
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (identificador_execucao, identificador_externo)
                        DO UPDATE SET residuos = EXCLUDED.residuos
                        RETURNING identificador
                        """,
                        (
                            tarefa.identificador_da_execucao,
                            sequencia.identificador_externo,
                            sequencia.residuos,
                            sequencia.comprimento,
                        ),
                    ).fetchone()[0]
                    conexao.execute(
                        """
                        INSERT INTO tarefa_sequencia (identificador_tarefa, identificador_sequencia)
                        VALUES (%s, %s)
                        ON CONFLICT DO NOTHING
                        """,
                        (tarefa.identificador, identificador_da_sequencia),
                    )

    def obter(self, identificador: str) -> Tarefa | None:
        with self._fabrica.transacao() as conexao:
            registro = conexao.execute(
                f"SELECT {self._colunas()} FROM tarefa WHERE identificador = %s", (identificador,)
            ).fetchone()
            if registro is None:
                return None
            return self._montar(registro, self._ler_sequencias(conexao, [identificador]))

    def atualizar(self, tarefa: Tarefa) -> None:
        with self._fabrica.transacao() as conexao:
            conexao.execute(
                """
                UPDATE tarefa
                   SET situacao = %s,
                       tentativas_realizadas = %s,
                       identificador_tentativa_valida = %s,
                       identificador_worker = %s
                 WHERE identificador = %s
                """,
                (
                    tarefa.situacao.value,
                    tarefa.tentativas_realizadas,
                    tarefa.identificador_da_tentativa_valida,
                    tarefa.identificador_do_worker,
                    tarefa.identificador,
                ),
            )

    def listar_pendentes(self, limite: int = 100) -> list[Tarefa]:
        return self._listar(
            f"""
            SELECT {self._colunas()}
              FROM tarefa
             WHERE situacao = %s
             ORDER BY criada_em, indice
             LIMIT %s
            """,
            (SituacaoDaTarefa.PENDENTE.value, limite),
        )

    def reservar_para_despacho(self, identificador: str) -> bool:
        """Compare-and-set: a tarefa só sai de pendente para um despachante."""
        with self._fabrica.transacao() as conexao:
            cursor = conexao.execute(
                """
                UPDATE tarefa
                   SET situacao = %s
                 WHERE identificador = %s
                   AND situacao = %s
                """,
                (SituacaoDaTarefa.DESPACHADA.value, identificador, SituacaoDaTarefa.PENDENTE.value),
            )
            return cursor.rowcount == 1

    def listar_por_execucao(self, identificador_da_execucao: str) -> list[Tarefa]:
        return self._listar(
            f"SELECT {self._colunas()} FROM tarefa WHERE identificador_execucao = %s ORDER BY indice",
            (identificador_da_execucao,),
        )

    def _listar(self, consulta: str, parametros: tuple) -> list[Tarefa]:
        with self._fabrica.transacao() as conexao:
            registros = conexao.execute(consulta, parametros).fetchall()
            if not registros:
                return []
            identificadores = [registro[0] for registro in registros]
            sequencias = self._ler_sequencias(conexao, identificadores)
        return [self._montar(registro, sequencias) for registro in registros]

    def _ler_sequencias(self, conexao, identificadores: list[str]) -> dict[str, list[Sequencia]]:
        registros = conexao.execute(
            """
            SELECT vinculo.identificador_tarefa, sequencia.identificador_externo, sequencia.residuos
              FROM tarefa_sequencia AS vinculo
              JOIN sequencia ON sequencia.identificador = vinculo.identificador_sequencia
             WHERE vinculo.identificador_tarefa = ANY(%s)
             ORDER BY sequencia.identificador
            """,
            (identificadores,),
        ).fetchall()
        agrupadas: dict[str, list[Sequencia]] = {}
        for identificador_da_tarefa, identificador_externo, residuos in registros:
            agrupadas.setdefault(identificador_da_tarefa, []).append(
                Sequencia(identificador_externo, residuos)
            )
        return agrupadas

    def _colunas(self) -> str:
        return (
            "identificador, identificador_execucao, indice, versao_do_modelo, situacao, "
            "tentativas_realizadas, identificador_tentativa_valida, identificador_worker, criada_em"
        )

    def _montar(self, registro, sequencias: dict[str, list[Sequencia]]) -> Tarefa:
        return Tarefa(
            identificador=registro[0],
            identificador_da_execucao=registro[1],
            indice=registro[2],
            sequencias=tuple(sequencias.get(registro[0], [])),
            versao_do_modelo=registro[3],
            situacao=SituacaoDaTarefa(registro[4]),
            tentativas_realizadas=registro[5],
            identificador_da_tentativa_valida=registro[6],
            identificador_do_worker=registro[7],
            criada_em=registro[8],
        )


class RepositorioDeTentativasPostgres:
    def __init__(self, fabrica: FabricaDeConexoes) -> None:
        self._fabrica = fabrica

    def inserir(self, tentativa: Tentativa) -> None:
        with self._fabrica.transacao() as conexao:
            conexao.execute(
                """
                INSERT INTO tentativa (
                    identificador, identificador_tarefa, numero, identificador_worker,
                    situacao, despachada_em
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    tentativa.identificador,
                    tentativa.identificador_da_tarefa,
                    tentativa.numero,
                    tentativa.identificador_do_worker,
                    tentativa.situacao.value,
                    tentativa.despachada_em,
                ),
            )

    def obter(self, identificador: str) -> Tentativa | None:
        with self._fabrica.transacao() as conexao:
            registro = conexao.execute(
                f"SELECT {self._colunas()} FROM tentativa WHERE identificador = %s", (identificador,)
            ).fetchone()
        return self._montar(registro) if registro else None

    def atualizar(self, tentativa: Tentativa) -> None:
        with self._fabrica.transacao() as conexao:
            conexao.execute(
                """
                UPDATE tentativa
                   SET situacao = %s, encerrada_em = %s, detalhe_do_erro = %s
                 WHERE identificador = %s
                """,
                (
                    tentativa.situacao.value,
                    tentativa.encerrada_em,
                    tentativa.detalhe_do_erro,
                    tentativa.identificador,
                ),
            )

    def listar_abertas(self) -> list[Tentativa]:
        with self._fabrica.transacao() as conexao:
            registros = conexao.execute(
                f"""
                SELECT {self._colunas()}
                  FROM tentativa
                 WHERE situacao = %s
                 ORDER BY despachada_em
                """,
                (SituacaoDaTentativa.EM_VOO.value,),
            ).fetchall()
        return [self._montar(registro) for registro in registros]

    def _colunas(self) -> str:
        return (
            "identificador, identificador_tarefa, numero, identificador_worker, situacao, "
            "despachada_em, encerrada_em, detalhe_do_erro"
        )

    def _montar(self, registro) -> Tentativa:
        return Tentativa(
            identificador=registro[0],
            identificador_da_tarefa=registro[1],
            numero=registro[2],
            identificador_do_worker=registro[3],
            situacao=SituacaoDaTentativa(registro[4]),
            despachada_em=registro[5],
            encerrada_em=registro[6],
            detalhe_do_erro=registro[7],
        )


class RepositorioDeWorkersPostgres:
    def __init__(self, fabrica: FabricaDeConexoes) -> None:
        self._fabrica = fabrica

    def salvar(self, worker: Worker) -> None:
        with self._fabrica.transacao() as conexao:
            conexao.execute(
                """
                INSERT INTO worker (
                    identificador, nome_da_fila, memoria_gpu_mb, tamanho_maximo_do_lote,
                    comprimento_maximo_da_sequencia, versoes_do_modelo, situacao,
                    tarefas_pendentes, ultimo_sinal_de_atividade
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (identificador) DO UPDATE SET
                    nome_da_fila = EXCLUDED.nome_da_fila,
                    memoria_gpu_mb = EXCLUDED.memoria_gpu_mb,
                    tamanho_maximo_do_lote = EXCLUDED.tamanho_maximo_do_lote,
                    comprimento_maximo_da_sequencia = EXCLUDED.comprimento_maximo_da_sequencia,
                    versoes_do_modelo = EXCLUDED.versoes_do_modelo,
                    situacao = EXCLUDED.situacao,
                    ultimo_sinal_de_atividade = EXCLUDED.ultimo_sinal_de_atividade
                """,
                (
                    worker.identificador,
                    worker.nome_da_fila,
                    worker.capacidade.memoria_gpu_mb,
                    worker.capacidade.tamanho_maximo_do_lote,
                    worker.capacidade.comprimento_maximo_da_sequencia,
                    list(worker.capacidade.versoes_do_modelo),
                    worker.situacao.value,
                    worker.tarefas_pendentes,
                    worker.ultimo_sinal_de_atividade,
                ),
            )

    def obter(self, identificador: str) -> Worker | None:
        with self._fabrica.transacao() as conexao:
            registro = conexao.execute(
                f"SELECT {self._colunas()} FROM worker WHERE identificador = %s", (identificador,)
            ).fetchone()
        return self._montar(registro) if registro else None

    def listar(self) -> list[Worker]:
        with self._fabrica.transacao() as conexao:
            registros = conexao.execute(
                f"SELECT {self._colunas()} FROM worker ORDER BY identificador"
            ).fetchall()
        return [self._montar(registro) for registro in registros]

    def ajustar_carga(self, identificador: str, variacao: int) -> None:
        """Contador aplicado no banco, porque API e coordenador escrevem no mesmo registro."""
        with self._fabrica.transacao() as conexao:
            conexao.execute(
                """
                UPDATE worker
                   SET tarefas_pendentes = GREATEST(0, tarefas_pendentes + %s)
                 WHERE identificador = %s
                """,
                (variacao, identificador),
            )

    def _colunas(self) -> str:
        return (
            "identificador, nome_da_fila, memoria_gpu_mb, tamanho_maximo_do_lote, "
            "comprimento_maximo_da_sequencia, versoes_do_modelo, situacao, tarefas_pendentes, "
            "ultimo_sinal_de_atividade"
        )

    def _montar(self, registro) -> Worker:
        return Worker(
            identificador=registro[0],
            nome_da_fila=registro[1],
            capacidade=CapacidadeDoWorker(
                memoria_gpu_mb=registro[2],
                tamanho_maximo_do_lote=registro[3],
                comprimento_maximo_da_sequencia=registro[4],
                versoes_do_modelo=tuple(registro[5]),
            ),
            situacao=SituacaoDoWorker(registro[6]),
            tarefas_pendentes=registro[7],
            ultimo_sinal_de_atividade=registro[8],
        )


class RepositorioDeEmbeddingsPostgres:
    def __init__(self, fabrica: FabricaDeConexoes) -> None:
        self._fabrica = fabrica

    def gravar_lote(
        self,
        identificador_da_execucao: str,
        identificador_da_tarefa: str,
        identificador_da_tentativa: str,
        embeddings: Sequence[Embedding],
    ) -> None:
        if not embeddings:
            return
        with self._fabrica.transacao() as conexao:
            for embedding in embeddings:
                cursor = conexao.execute(
                    """
                    INSERT INTO embedding (
                        identificador_execucao, identificador_sequencia, identificador_tarefa,
                        identificador_tentativa, dimensao, vetor
                    )
                    SELECT %s, sequencia.identificador, %s, %s, %s, %s
                      FROM sequencia
                     WHERE sequencia.identificador_execucao = %s
                       AND sequencia.identificador_externo = %s
                    ON CONFLICT (identificador_execucao, identificador_sequencia)
                    DO UPDATE SET
                        vetor = EXCLUDED.vetor,
                        identificador_tarefa = EXCLUDED.identificador_tarefa,
                        identificador_tentativa = EXCLUDED.identificador_tentativa
                    """,
                    (
                        identificador_da_execucao,
                        identificador_da_tarefa,
                        identificador_da_tentativa,
                        embedding.dimensao,
                        list(embedding.vetor),
                        identificador_da_execucao,
                        embedding.identificador_externo,
                    ),
                )
                if cursor.rowcount == 0:
                    raise ValueError(
                        f"A sequência {embedding.identificador_externo!r} não pertence à execução "
                        f"{identificador_da_execucao}; o embedding não foi gravado."
                    )

    def listar_por_execucao(self, identificador_da_execucao: str) -> list[Embedding]:
        with self._fabrica.transacao() as conexao:
            registros = conexao.execute(
                """
                SELECT sequencia.identificador_externo, embedding.vetor
                  FROM embedding
                  JOIN sequencia ON sequencia.identificador = embedding.identificador_sequencia
                 WHERE embedding.identificador_execucao = %s
                 ORDER BY sequencia.identificador_externo
                """,
                (identificador_da_execucao,),
            ).fetchall()
        return [Embedding(identificador_externo, tuple(vetor)) for identificador_externo, vetor in registros]
