"""Raiz de composição: liga as portas aos adaptadores escolhidos.

É o único lugar do projeto onde infraestrutura e casos de uso se encontram.
Trocar PostgreSQL por memória, ou RabbitMQ pelo barramento em memória, é trocar
a função de montagem usada, sem tocar em regra de negócio.
"""

from __future__ import annotations

from dataclasses import dataclass

from peptiflow.aplicacao.balanceamento import SeletorDeWorker, criar_estrategia
from peptiflow.aplicacao.despachante import Despachante
from peptiflow.aplicacao.divisor_de_lotes import DivisaoPorQuantidade, DivisorDeExecucao
from peptiflow.aplicacao.montador_de_saida import MontadorDeSaida
from peptiflow.aplicacao.recebedor_de_respostas import RecebedorDeRespostas
from peptiflow.aplicacao.registro_de_workers import RegistroDeWorkers
from peptiflow.aplicacao.roteador_de_respostas import RoteadorDeRespostas
from peptiflow.aplicacao.servico_de_execucoes import ServicoDeExecucoes
from peptiflow.aplicacao.supervisor import SupervisorDeTarefas
from peptiflow.aplicacao.validacao import LeitorDeCsvDeSequencias
from peptiflow.configuracao import Configuracao, carregar_configuracao
from peptiflow.dominio.contratos import (
    ArmazenamentoDeArquivos,
    BarramentoDeMensagens,
    RepositorioDeEmbeddings,
    RepositorioDeExecucoes,
    RepositorioDeTarefas,
    RepositorioDeTentativas,
    RepositorioDeWorkers,
)
from peptiflow.dominio.eventos import PublicadorDeEventos


@dataclass
class NucleoDoCoordenador:
    configuracao: Configuracao
    publicador: PublicadorDeEventos
    barramento: BarramentoDeMensagens
    armazenamento: ArmazenamentoDeArquivos
    repositorio_de_execucoes: RepositorioDeExecucoes
    repositorio_de_tarefas: RepositorioDeTarefas
    repositorio_de_tentativas: RepositorioDeTentativas
    repositorio_de_workers: RepositorioDeWorkers
    repositorio_de_embeddings: RepositorioDeEmbeddings
    registro_de_workers: RegistroDeWorkers
    despachante: Despachante
    recebedor: RecebedorDeRespostas
    roteador: RoteadorDeRespostas
    supervisor: SupervisorDeTarefas
    servico_de_execucoes: ServicoDeExecucoes


def montar_nucleo(
    configuracao: Configuracao,
    barramento: BarramentoDeMensagens,
    armazenamento: ArmazenamentoDeArquivos,
    repositorio_de_execucoes: RepositorioDeExecucoes,
    repositorio_de_tarefas: RepositorioDeTarefas,
    repositorio_de_tentativas: RepositorioDeTentativas,
    repositorio_de_workers: RepositorioDeWorkers,
    repositorio_de_embeddings: RepositorioDeEmbeddings,
    publicador: PublicadorDeEventos | None = None,
) -> NucleoDoCoordenador:
    opcoes = configuracao.coordenador
    publicador = publicador or PublicadorDeEventos()

    registro_de_workers = RegistroDeWorkers(
        repositorio=repositorio_de_workers,
        barramento=barramento,
        publicador=publicador,
        limite_sem_sinal_em_segundos=opcoes.limite_sem_sinal_em_segundos,
    )

    seletor = SeletorDeWorker(
        estrategia=criar_estrategia(opcoes.estrategia_de_balanceamento),
        limite_sem_sinal_em_segundos=opcoes.limite_sem_sinal_em_segundos,
    )

    despachante = Despachante(
        repositorio_de_tarefas=repositorio_de_tarefas,
        repositorio_de_tentativas=repositorio_de_tentativas,
        repositorio_de_workers=repositorio_de_workers,
        seletor_de_worker=seletor,
        barramento=barramento,
        publicador=publicador,
        memoria_por_residuo_mb=opcoes.memoria_por_residuo_mb,
    )

    montador = MontadorDeSaida(repositorio_de_embeddings, armazenamento)

    recebedor = RecebedorDeRespostas(
        repositorio_de_execucoes=repositorio_de_execucoes,
        repositorio_de_tarefas=repositorio_de_tarefas,
        repositorio_de_tentativas=repositorio_de_tentativas,
        repositorio_de_workers=repositorio_de_workers,
        repositorio_de_embeddings=repositorio_de_embeddings,
        despachante=despachante,
        montador_de_saida=montador,
        publicador=publicador,
        tentativas_maximas=opcoes.tentativas_maximas,
    )

    supervisor = SupervisorDeTarefas(
        repositorio_de_tarefas=repositorio_de_tarefas,
        repositorio_de_tentativas=repositorio_de_tentativas,
        registro_de_workers=registro_de_workers,
        recebedor=recebedor,
        despachante=despachante,
        tempo_limite_da_tarefa_em_segundos=opcoes.tempo_limite_da_tarefa_em_segundos,
        tempo_limite_sem_worker_em_segundos=opcoes.tempo_limite_sem_worker_em_segundos,
    )

    servico_de_execucoes = ServicoDeExecucoes(
        repositorio_de_execucoes=repositorio_de_execucoes,
        repositorio_de_tarefas=repositorio_de_tarefas,
        leitor_de_csv=LeitorDeCsvDeSequencias(
            comprimento_maximo=opcoes.comprimento_maximo_da_sequencia,
            sequencias_maximas=opcoes.sequencias_maximas_por_execucao,
        ),
        divisor=DivisorDeExecucao(DivisaoPorQuantidade(opcoes.tamanho_do_lote)),
        despachante=despachante,
        armazenamento=armazenamento,
        publicador=publicador,
        versao_do_modelo=configuracao.worker.versao_do_modelo,
    )

    return NucleoDoCoordenador(
        configuracao=configuracao,
        publicador=publicador,
        barramento=barramento,
        armazenamento=armazenamento,
        repositorio_de_execucoes=repositorio_de_execucoes,
        repositorio_de_tarefas=repositorio_de_tarefas,
        repositorio_de_tentativas=repositorio_de_tentativas,
        repositorio_de_workers=repositorio_de_workers,
        repositorio_de_embeddings=repositorio_de_embeddings,
        registro_de_workers=registro_de_workers,
        despachante=despachante,
        recebedor=recebedor,
        roteador=RoteadorDeRespostas(recebedor, registro_de_workers),
        supervisor=supervisor,
        servico_de_execucoes=servico_de_execucoes,
    )


def montar_nucleo_em_memoria(
    configuracao: Configuracao | None = None,
    publicador: PublicadorDeEventos | None = None,
) -> NucleoDoCoordenador:
    from peptiflow.infraestrutura.armazenamento.sistema_de_arquivos import ArmazenamentoEmMemoria
    from peptiflow.infraestrutura.mensageria.barramento_memoria import BarramentoEmMemoria
    from peptiflow.infraestrutura.persistencia.repositorios_em_memoria import (
        RepositorioDeEmbeddingsEmMemoria,
        RepositorioDeExecucoesEmMemoria,
        RepositorioDeTarefasEmMemoria,
        RepositorioDeTentativasEmMemoria,
        RepositorioDeWorkersEmMemoria,
    )

    return montar_nucleo(
        configuracao=configuracao or carregar_configuracao(),
        barramento=BarramentoEmMemoria(),
        armazenamento=ArmazenamentoEmMemoria(),
        repositorio_de_execucoes=RepositorioDeExecucoesEmMemoria(),
        repositorio_de_tarefas=RepositorioDeTarefasEmMemoria(),
        repositorio_de_tentativas=RepositorioDeTentativasEmMemoria(),
        repositorio_de_workers=RepositorioDeWorkersEmMemoria(),
        repositorio_de_embeddings=RepositorioDeEmbeddingsEmMemoria(),
        publicador=publicador,
    )


def montar_nucleo_de_producao(configuracao: Configuracao | None = None) -> NucleoDoCoordenador:
    from peptiflow.infraestrutura.armazenamento.sistema_de_arquivos import ArmazenamentoLocal
    from peptiflow.infraestrutura.mensageria.barramento_rabbitmq import BarramentoRabbitMq
    from peptiflow.infraestrutura.observabilidade.auditoria import RegistroEmLog, TrilhaDeAuditoria
    from peptiflow.infraestrutura.persistencia.conexao import FabricaDeConexoes
    from peptiflow.infraestrutura.persistencia.repositorios_postgres import (
        RepositorioDeEmbeddingsPostgres,
        RepositorioDeExecucoesPostgres,
        RepositorioDeTarefasPostgres,
        RepositorioDeTentativasPostgres,
        RepositorioDeWorkersPostgres,
    )

    configuracao = configuracao or carregar_configuracao()
    fabrica = FabricaDeConexoes(configuracao.banco)
    fabrica.aplicar_esquema()

    publicador = PublicadorDeEventos()
    publicador.inscrever(RegistroEmLog())
    publicador.inscrever(TrilhaDeAuditoria(fabrica))

    barramento = BarramentoRabbitMq(configuracao.mensageria)
    barramento.conectar()

    return montar_nucleo(
        configuracao=configuracao,
        barramento=barramento,
        armazenamento=ArmazenamentoLocal(configuracao.armazenamento.diretorio_base),
        repositorio_de_execucoes=RepositorioDeExecucoesPostgres(fabrica),
        repositorio_de_tarefas=RepositorioDeTarefasPostgres(fabrica),
        repositorio_de_tentativas=RepositorioDeTentativasPostgres(fabrica),
        repositorio_de_workers=RepositorioDeWorkersPostgres(fabrica),
        repositorio_de_embeddings=RepositorioDeEmbeddingsPostgres(fabrica),
        publicador=publicador,
    )
