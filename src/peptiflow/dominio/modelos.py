"""Entidades e objetos de valor do PeptiFlow."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum


def agora() -> datetime:
    return datetime.now(timezone.utc)


def novo_identificador() -> str:
    return uuid.uuid4().hex


AMINOACIDOS_VALIDOS = frozenset("ACDEFGHIKLMNPQRSTVWY")


class SituacaoDaExecucao(str, Enum):
    RECEBIDA = "recebida"
    DIVIDIDA = "dividida"
    EM_PROCESSAMENTO = "em_processamento"
    CONCLUIDA = "concluida"
    FALHOU = "falhou"


class SituacaoDaTarefa(str, Enum):
    PENDENTE = "pendente"
    DESPACHADA = "despachada"
    CONCLUIDA = "concluida"
    FALHOU = "falhou"


class SituacaoDaTentativa(str, Enum):
    EM_VOO = "em_voo"
    ACEITA = "aceita"
    RECUSADA = "recusada"
    EXPIRADA = "expirada"
    COM_ERRO = "com_erro"


class SituacaoDoWorker(str, Enum):
    DISPONIVEL = "disponivel"
    OCUPADO = "ocupado"
    INATIVO = "inativo"


@dataclass(frozen=True)
class Sequencia:
    """Par identificador/sequência enviado pelo solicitante."""

    identificador_externo: str
    residuos: str

    def __post_init__(self) -> None:
        if not self.identificador_externo.strip():
            raise ValueError("A sequência precisa de um identificador externo.")
        if not self.residuos:
            raise ValueError("A sequência não pode ser vazia.")

    @property
    def comprimento(self) -> int:
        return len(self.residuos)

    def residuos_invalidos(self) -> set[str]:
        return {letra for letra in self.residuos if letra not in AMINOACIDOS_VALIDOS}


@dataclass(frozen=True)
class CapacidadeDoWorker:
    """Limites que tornam um worker compatível ou não com uma tarefa."""

    memoria_gpu_mb: int
    tamanho_maximo_do_lote: int
    comprimento_maximo_da_sequencia: int
    versoes_do_modelo: tuple[str, ...]

    def atende(self, exigencia: "ExigenciaDaTarefa") -> bool:
        return (
            exigencia.versao_do_modelo in self.versoes_do_modelo
            and exigencia.quantidade_de_sequencias <= self.tamanho_maximo_do_lote
            and exigencia.maior_comprimento <= self.comprimento_maximo_da_sequencia
            and exigencia.memoria_gpu_estimada_mb <= self.memoria_gpu_mb
        )


@dataclass(frozen=True)
class ExigenciaDaTarefa:
    """Recursos que uma tarefa exige do worker que a executar."""

    versao_do_modelo: str
    quantidade_de_sequencias: int
    maior_comprimento: int
    memoria_gpu_estimada_mb: int


@dataclass
class Worker:
    identificador: str
    nome_da_fila: str
    capacidade: CapacidadeDoWorker
    situacao: SituacaoDoWorker = SituacaoDoWorker.DISPONIVEL
    tarefas_pendentes: int = 0
    ultimo_sinal_de_atividade: datetime = field(default_factory=agora)

    def esta_vivo(self, limite_sem_sinal: timedelta, instante: datetime | None = None) -> bool:
        referencia = instante or agora()
        return referencia - self.ultimo_sinal_de_atividade <= limite_sem_sinal

    def registrar_sinal_de_atividade(self, instante: datetime | None = None) -> None:
        self.ultimo_sinal_de_atividade = instante or agora()
        if self.situacao is SituacaoDoWorker.INATIVO:
            self.situacao = SituacaoDoWorker.DISPONIVEL

    def marcar_como_inativo(self) -> None:
        self.situacao = SituacaoDoWorker.INATIVO

    def ocupar(self) -> None:
        self.tarefas_pendentes += 1

    def liberar(self) -> None:
        self.tarefas_pendentes = max(0, self.tarefas_pendentes - 1)


@dataclass
class Tentativa:
    """Cada despacho de uma tarefa cria uma tentativa com identificador próprio."""

    identificador: str
    identificador_da_tarefa: str
    numero: int
    identificador_do_worker: str
    situacao: SituacaoDaTentativa = SituacaoDaTentativa.EM_VOO
    despachada_em: datetime = field(default_factory=agora)
    encerrada_em: datetime | None = None
    detalhe_do_erro: str | None = None

    def expirou(self, tempo_limite: timedelta, instante: datetime | None = None) -> bool:
        referencia = instante or agora()
        esta_aberta = self.situacao is SituacaoDaTentativa.EM_VOO
        return esta_aberta and referencia - self.despachada_em > tempo_limite

    def encerrar(self, situacao: SituacaoDaTentativa, detalhe: str | None = None) -> None:
        self.situacao = situacao
        self.encerrada_em = agora()
        self.detalhe_do_erro = detalhe


@dataclass
class Tarefa:
    """Lote de sequências de uma execução, unidade de distribuição do sistema."""

    identificador: str
    identificador_da_execucao: str
    indice: int
    sequencias: tuple[Sequencia, ...]
    versao_do_modelo: str
    situacao: SituacaoDaTarefa = SituacaoDaTarefa.PENDENTE
    tentativas_realizadas: int = 0
    identificador_da_tentativa_valida: str | None = None
    identificador_do_worker: str | None = None
    criada_em: datetime = field(default_factory=agora)

    @property
    def quantidade_de_sequencias(self) -> int:
        return len(self.sequencias)

    @property
    def maior_comprimento(self) -> int:
        return max(sequencia.comprimento for sequencia in self.sequencias)

    def exigencia(self, memoria_por_residuo_mb: float) -> ExigenciaDaTarefa:
        estimativa = self.quantidade_de_sequencias * self.maior_comprimento * memoria_por_residuo_mb
        return ExigenciaDaTarefa(
            versao_do_modelo=self.versao_do_modelo,
            quantidade_de_sequencias=self.quantidade_de_sequencias,
            maior_comprimento=self.maior_comprimento,
            memoria_gpu_estimada_mb=int(estimativa) + 1,
        )

    def registrar_despacho(self, tentativa: Tentativa) -> None:
        self.tentativas_realizadas += 1
        self.identificador_da_tentativa_valida = tentativa.identificador
        self.identificador_do_worker = tentativa.identificador_do_worker
        self.situacao = SituacaoDaTarefa.DESPACHADA

    def aceita_resultado_da_tentativa(self, identificador_da_tentativa: str | None) -> bool:
        """Barreira contra respostas antigas, duplicadas ou sem tentativa."""
        if self.situacao in (SituacaoDaTarefa.CONCLUIDA, SituacaoDaTarefa.FALHOU):
            return False
        if not self.identificador_da_tentativa_valida or not identificador_da_tentativa:
            return False
        return identificador_da_tentativa == self.identificador_da_tentativa_valida

    def concluir(self) -> None:
        self.situacao = SituacaoDaTarefa.CONCLUIDA

    def marcar_como_pendente(self) -> None:
        self.situacao = SituacaoDaTarefa.PENDENTE
        self.identificador_da_tentativa_valida = None
        self.identificador_do_worker = None

    def marcar_como_falha_definitiva(self) -> None:
        self.situacao = SituacaoDaTarefa.FALHOU


@dataclass
class Execucao:
    """Um envio de CSV feito por um solicitante."""

    identificador: str
    identificador_do_solicitante: str
    nome_do_arquivo: str
    total_de_sequencias: int
    versao_do_modelo: str
    situacao: SituacaoDaExecucao = SituacaoDaExecucao.RECEBIDA
    total_de_tarefas: int = 0
    tarefas_concluidas: int = 0
    tarefas_com_falha: int = 0
    criada_em: datetime = field(default_factory=agora)
    concluida_em: datetime | None = None
    caminho_do_resultado: str | None = None

    @property
    def progresso(self) -> float:
        if self.total_de_tarefas == 0:
            return 0.0
        encerradas = self.tarefas_concluidas + self.tarefas_com_falha
        return round(encerradas / self.total_de_tarefas, 4)

    @property
    def esta_encerrada(self) -> bool:
        return self.situacao in (SituacaoDaExecucao.CONCLUIDA, SituacaoDaExecucao.FALHOU)

    def registrar_divisao(self, total_de_tarefas: int) -> None:
        self.total_de_tarefas = total_de_tarefas
        self.situacao = SituacaoDaExecucao.DIVIDIDA

    def registrar_tarefa_concluida(self) -> None:
        self.tarefas_concluidas += 1
        self._reavaliar_situacao()

    def registrar_tarefa_com_falha(self) -> None:
        self.tarefas_com_falha += 1
        self._reavaliar_situacao()

    def _reavaliar_situacao(self) -> None:
        encerradas = self.tarefas_concluidas + self.tarefas_com_falha
        if encerradas < self.total_de_tarefas:
            self.situacao = SituacaoDaExecucao.EM_PROCESSAMENTO
            return
        self.concluida_em = agora()
        if self.tarefas_com_falha == 0:
            self.situacao = SituacaoDaExecucao.CONCLUIDA
        else:
            self.situacao = SituacaoDaExecucao.FALHOU


@dataclass(frozen=True)
class Embedding:
    """Vetor devolvido pelo modelo para uma sequência."""

    identificador_externo: str
    vetor: tuple[float, ...]

    @property
    def dimensao(self) -> int:
        return len(self.vetor)


@dataclass(frozen=True)
class ResultadoDaTarefa:
    identificador_da_tarefa: str
    identificador_da_execucao: str
    identificador_da_tentativa: str
    identificador_do_worker: str
    embeddings: tuple[Embedding, ...]
    duracao_em_segundos: float
    dispositivo: str


@dataclass(frozen=True)
class FalhaDaTarefa:
    identificador_da_tarefa: str
    identificador_da_execucao: str
    identificador_da_tentativa: str
    identificador_do_worker: str
    mensagem: str
    recuperavel: bool = True
