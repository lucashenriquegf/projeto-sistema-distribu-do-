"""Recepção de resultados e falhas devolvidos pelos workers."""

from __future__ import annotations

import logging

from peptiflow.aplicacao.balanceamento import NenhumWorkerCompativel
from peptiflow.aplicacao.despachante import (
    Despachante,
    FalhaAoPublicarTarefa,
    TarefaJaFoiReservada,
)
from peptiflow.aplicacao.montador_de_saida import MontadorDeSaida
from peptiflow.dominio.contratos import (
    RepositorioDeEmbeddings,
    RepositorioDeExecucoes,
    RepositorioDeTarefas,
    RepositorioDeTentativas,
    RepositorioDeWorkers,
)
from peptiflow.dominio.eventos import (
    ExecucaoEncerrada,
    PublicadorDeEventos,
    RespostaDescartada,
    TarefaAbandonada,
    TarefaConcluida,
    TarefaReenviada,
)
from peptiflow.dominio.modelos import (
    Execucao,
    FalhaDaTarefa,
    ResultadoDaTarefa,
    SituacaoDaTentativa,
    Tarefa,
)


registrador = logging.getLogger("peptiflow.recebedor")


class RecebedorDeRespostas:
    """Aplica o resultado de uma tentativa somente se ela ainda é a válida.

    Essa checagem é o que impede dupla contagem quando a mesma mensagem chega
    duas vezes ou quando um worker considerado morto responde depois do reenvio.
    """

    def __init__(
        self,
        repositorio_de_execucoes: RepositorioDeExecucoes,
        repositorio_de_tarefas: RepositorioDeTarefas,
        repositorio_de_tentativas: RepositorioDeTentativas,
        repositorio_de_workers: RepositorioDeWorkers,
        repositorio_de_embeddings: RepositorioDeEmbeddings,
        despachante: Despachante,
        montador_de_saida: MontadorDeSaida,
        publicador: PublicadorDeEventos,
        tentativas_maximas: int,
    ) -> None:
        self._execucoes = repositorio_de_execucoes
        self._tarefas = repositorio_de_tarefas
        self._tentativas = repositorio_de_tentativas
        self._workers = repositorio_de_workers
        self._embeddings = repositorio_de_embeddings
        self._despachante = despachante
        self._montador = montador_de_saida
        self._publicador = publicador
        self._tentativas_maximas = tentativas_maximas

    def tratar_resultado(self, resultado: ResultadoDaTarefa) -> bool:
        tarefa = self._tarefas.obter(resultado.identificador_da_tarefa)
        if tarefa is None:
            self._descartar(resultado.identificador_da_execucao, resultado.identificador_da_tarefa,
                            resultado.identificador_da_tentativa, "tarefa desconhecida")
            return False

        identificador_do_worker = tarefa.identificador_do_worker
        if not tarefa.aceita_resultado_da_tentativa(resultado.identificador_da_tentativa):
            self._encerrar_tentativa(resultado.identificador_da_tentativa, SituacaoDaTentativa.RECUSADA)
            self._descartar(tarefa.identificador_da_execucao, tarefa.identificador,
                            resultado.identificador_da_tentativa, "tentativa não é a válida")
            return False

        motivo_da_recusa = self._conferir_cobertura(tarefa, resultado)
        if motivo_da_recusa is None:
            try:
                self._embeddings.gravar_lote(
                    tarefa.identificador_da_execucao,
                    tarefa.identificador,
                    resultado.identificador_da_tentativa,
                    resultado.embeddings,
                )
            except ValueError as erro:
                motivo_da_recusa = str(erro)

        if motivo_da_recusa is not None:
            registrador.warning(
                "Resultado da tarefa %s recusado: %s", tarefa.identificador, motivo_da_recusa
            )
            self._encerrar_tentativa(
                resultado.identificador_da_tentativa, SituacaoDaTentativa.COM_ERRO, motivo_da_recusa
            )
            self._liberar_worker(identificador_do_worker)
            self._tratar_resultado_recusado(tarefa, motivo_da_recusa, identificador_do_worker)
            return False

        tarefa.concluir()
        self._tarefas.atualizar(tarefa)
        self._encerrar_tentativa(resultado.identificador_da_tentativa, SituacaoDaTentativa.ACEITA)
        self._liberar_worker(identificador_do_worker)

        self._publicador.publicar(
            TarefaConcluida(
                identificador_da_execucao=tarefa.identificador_da_execucao,
                identificador_da_tarefa=tarefa.identificador,
                identificador_do_worker=resultado.identificador_do_worker,
                duracao_em_segundos=resultado.duracao_em_segundos,
            )
        )

        execucao = self._execucoes.obter(tarefa.identificador_da_execucao)
        if execucao is not None:
            execucao.registrar_tarefa_concluida()
            self._execucoes.atualizar(execucao)
            self._encerrar_execucao_se_preciso(execucao)
        return True

    def tratar_falha(self, falha: FalhaDaTarefa) -> bool:
        tarefa = self._tarefas.obter(falha.identificador_da_tarefa)
        if tarefa is None:
            return False

        if not tarefa.aceita_resultado_da_tentativa(falha.identificador_da_tentativa):
            self._encerrar_tentativa(falha.identificador_da_tentativa, SituacaoDaTentativa.RECUSADA)
            self._descartar(tarefa.identificador_da_execucao, tarefa.identificador,
                            falha.identificador_da_tentativa, "falha de tentativa não válida")
            return False

        identificador_do_worker = tarefa.identificador_do_worker
        self._encerrar_tentativa(falha.identificador_da_tentativa, SituacaoDaTentativa.COM_ERRO, falha.mensagem)
        self._liberar_worker(identificador_do_worker)

        pode_tentar_de_novo = falha.recuperavel and tarefa.tentativas_realizadas < self._tentativas_maximas
        if pode_tentar_de_novo:
            self._reenviar(tarefa, f"erro no worker: {falha.mensagem}", (identificador_do_worker,))
            return True

        self._marcar_falha_definitiva(tarefa)
        return True

    def reenviar_por_tempo_limite(self, tarefa: Tarefa, identificador_do_worker: str) -> bool:
        self._liberar_worker(identificador_do_worker)
        if tarefa.tentativas_realizadas >= self._tentativas_maximas:
            self._marcar_falha_definitiva(tarefa)
            return False
        self._reenviar(tarefa, "tempo limite da tentativa excedido", (identificador_do_worker,))
        return True

    def _conferir_cobertura(self, tarefa: Tarefa, resultado: ResultadoDaTarefa) -> str | None:
        """Lote incompleto é falha do worker, não execução concluída pela metade."""
        esperados = {sequencia.identificador_externo for sequencia in tarefa.sequencias}
        recebidos = {embedding.identificador_externo for embedding in resultado.embeddings}
        faltantes = esperados - recebidos
        if faltantes:
            return f"o lote voltou sem {len(faltantes)} de {len(esperados)} embeddings"
        sobrando = recebidos - esperados
        if sobrando:
            return f"o lote voltou com {len(sobrando)} embeddings que não são desta tarefa"
        return None

    def _tratar_resultado_recusado(
        self,
        tarefa: Tarefa,
        motivo: str,
        identificador_do_worker: str | None,
    ) -> None:
        if tarefa.tentativas_realizadas < self._tentativas_maximas:
            evitar = (identificador_do_worker,) if identificador_do_worker else ()
            self._reenviar(tarefa, f"resultado recusado: {motivo}", evitar)
            return
        self._marcar_falha_definitiva(tarefa)

    def abandonar_sem_worker_compativel(self, tarefa: Tarefa, segundos_esperando: float) -> None:
        """Encerra a tarefa que nenhum worker atende, para a execução não ficar parada."""
        self._publicador.publicar(
            TarefaAbandonada(
                identificador_da_execucao=tarefa.identificador_da_execucao,
                identificador_da_tarefa=tarefa.identificador,
                motivo=f"nenhum worker compatível em {segundos_esperando:.0f}s de espera",
            )
        )
        self._marcar_falha_definitiva(tarefa)

    def _reenviar(self, tarefa: Tarefa, motivo: str, workers_a_evitar: tuple[str, ...]) -> None:
        tarefa.marcar_como_pendente()
        self._tarefas.atualizar(tarefa)
        self._publicador.publicar(
            TarefaReenviada(
                identificador_da_execucao=tarefa.identificador_da_execucao,
                identificador_da_tarefa=tarefa.identificador,
                motivo=motivo,
            )
        )
        try:
            self._despachante.despachar(tarefa, workers_a_evitar)
        except (NenhumWorkerCompativel, TarefaJaFoiReservada, FalhaAoPublicarTarefa):
            # A tarefa fica pendente e a próxima ronda do supervisor a despacha.
            return

    def _marcar_falha_definitiva(self, tarefa: Tarefa) -> None:
        tarefa.marcar_como_falha_definitiva()
        self._tarefas.atualizar(tarefa)
        execucao = self._execucoes.obter(tarefa.identificador_da_execucao)
        if execucao is None:
            return
        execucao.registrar_tarefa_com_falha()
        self._execucoes.atualizar(execucao)
        self._encerrar_execucao_se_preciso(execucao)

    def _encerrar_execucao_se_preciso(self, execucao: Execucao) -> None:
        if not execucao.esta_encerrada:
            return
        if execucao.tarefas_concluidas > 0:
            execucao.caminho_do_resultado = self._montador.montar(execucao)
            self._execucoes.atualizar(execucao)
        self._publicador.publicar(
            ExecucaoEncerrada(
                identificador_da_execucao=execucao.identificador,
                situacao=execucao.situacao.value,
                caminho_do_resultado=execucao.caminho_do_resultado,
            )
        )

    def _encerrar_tentativa(
        self,
        identificador_da_tentativa: str,
        situacao: SituacaoDaTentativa,
        detalhe: str | None = None,
    ) -> None:
        tentativa = self._tentativas.obter(identificador_da_tentativa)
        # Uma resposta repetida ou atrasada não altera uma tentativa já encerrada:
        # a aceita continua aceita e a expirada continua expirada.
        if tentativa is None or tentativa.situacao is not SituacaoDaTentativa.EM_VOO:
            return
        tentativa.encerrar(situacao, detalhe)
        self._tentativas.atualizar(tentativa)

    def _liberar_worker(self, identificador_do_worker: str | None) -> None:
        if not identificador_do_worker:
            return
        self._workers.ajustar_carga(identificador_do_worker, -1)

    def _descartar(
        self,
        identificador_da_execucao: str,
        identificador_da_tarefa: str,
        identificador_da_tentativa: str,
        motivo: str,
    ) -> None:
        self._publicador.publicar(
            RespostaDescartada(
                identificador_da_execucao=identificador_da_execucao,
                identificador_da_tarefa=identificador_da_tarefa,
                identificador_da_tentativa=identificador_da_tentativa,
                motivo=motivo,
            )
        )
