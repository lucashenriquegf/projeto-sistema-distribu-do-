"""Esquemas de entrada e saída da API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class RejeicaoRespondida(BaseModel):
    linha: int
    identificador: str
    motivo: str


class EnvioRespondido(BaseModel):
    identificador_da_execucao: str
    total_de_sequencias: int
    total_de_tarefas: int
    tarefas_despachadas: int
    sequencias_rejeitadas: list[RejeicaoRespondida] = Field(default_factory=list)


class TarefaRespondida(BaseModel):
    identificador: str
    indice: int
    situacao: str
    tentativas_realizadas: int
    identificador_do_worker: str | None
    quantidade_de_sequencias: int


class ExecucaoRespondida(BaseModel):
    identificador: str
    situacao: str
    progresso: float
    total_de_sequencias: int
    total_de_tarefas: int
    tarefas_concluidas: int
    tarefas_com_falha: int
    resultado_disponivel: bool
    tarefas: list[TarefaRespondida] = Field(default_factory=list)


class WorkerRespondido(BaseModel):
    identificador: str
    nome_da_fila: str
    situacao: str
    tarefas_pendentes: int
    memoria_gpu_mb: int
    tamanho_maximo_do_lote: int
    versoes_do_modelo: list[str]
    segundos_desde_o_ultimo_sinal: float


class RondaRespondida(BaseModel):
    workers_inativados: int
    tarefas_reenviadas: int
    tarefas_abandonadas: int
    tarefas_despachadas: int
    tarefas_sem_worker_compativel: int


class SaudeRespondida(BaseModel):
    situacao: str
    versao_do_protocolo: str
    estrategia_de_balanceamento: str
    workers_vivos: int
