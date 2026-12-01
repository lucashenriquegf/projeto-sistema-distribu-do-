"""Configuração central, lida de variáveis de ambiente.

Quem lê, valida e converte as variáveis é o pydantic-settings: o prefixo
`PEPTIFLOW_` e os tipos estão declarados aqui, e um valor fora do tipo ou fora
da faixa falha na subida do serviço, com o nome do campo. A versão anterior
fazia isso com `os.getenv` mais `int()` à mão, e um valor errado só aparecia
mais tarde, no meio do processamento.
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# A janela do ESM-2 é de 1024 tokens e dois deles são especiais (cls e eos),
# então o maior peptídeo aceito tem 1022 resíduos. Os limites da API e do worker
# usam esse número para que a recusa aconteça na entrada, não no extrator.
MARGEM_DE_TOKENS_ESPECIAIS = 2


class _Secao(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PEPTIFLOW_", extra="ignore", frozen=True, populate_by_name=True
    )


class ConfiguracaoDoBanco(_Secao):
    url: str = Field(
        default="postgresql://peptiflow:peptiflow@localhost:5432/peptiflow",
        validation_alias="PEPTIFLOW_BANCO_URL",
    )
    tentativas_de_conexao: int = Field(default=10, gt=0, validation_alias="PEPTIFLOW_BANCO_TENTATIVAS")


class ConfiguracaoDaMensageria(_Secao):
    url: str = Field(
        default="amqp://peptiflow:peptiflow@localhost:5672/",
        validation_alias="PEPTIFLOW_RABBITMQ_URL",
    )
    troca_de_tarefas: str = Field(default="peptiflow.tarefas", validation_alias="PEPTIFLOW_TROCA_TAREFAS")
    fila_de_respostas: str = Field(default="peptiflow.respostas", validation_alias="PEPTIFLOW_FILA_RESPOSTAS")
    prefixo_das_filas_de_worker: str = Field(
        default="peptiflow.worker.", validation_alias="PEPTIFLOW_PREFIXO_FILAS"
    )
    tentativas_de_conexao: int = Field(
        default=10, gt=0, validation_alias="PEPTIFLOW_RABBITMQ_TENTATIVAS"
    )


class ConfiguracaoDoCoordenador(_Secao):
    tamanho_do_lote: int = Field(default=16, gt=0, validation_alias="PEPTIFLOW_TAMANHO_LOTE")
    tentativas_maximas: int = Field(default=3, gt=0, validation_alias="PEPTIFLOW_TENTATIVAS_MAXIMAS")
    tempo_limite_da_tarefa_em_segundos: int = Field(
        default=180, gt=0, validation_alias="PEPTIFLOW_TEMPO_LIMITE_TAREFA"
    )
    limite_sem_sinal_em_segundos: int = Field(
        default=45, gt=0, validation_alias="PEPTIFLOW_LIMITE_SEM_SINAL"
    )
    intervalo_do_supervisor_em_segundos: int = Field(
        default=15, gt=0, validation_alias="PEPTIFLOW_INTERVALO_SUPERVISOR"
    )
    tempo_limite_sem_worker_em_segundos: int = Field(
        default=1800, gt=0, validation_alias="PEPTIFLOW_TEMPO_LIMITE_SEM_WORKER"
    )
    memoria_por_residuo_mb: float = Field(
        default=0.6, gt=0, validation_alias="PEPTIFLOW_MEMORIA_POR_RESIDUO_MB"
    )
    estrategia_de_balanceamento: str = Field(
        default="menor_carga", validation_alias="PEPTIFLOW_ESTRATEGIA_BALANCEAMENTO"
    )
    comprimento_maximo_da_sequencia: int = Field(
        default=1022, gt=0, validation_alias="PEPTIFLOW_COMPRIMENTO_MAXIMO"
    )
    sequencias_maximas_por_execucao: int = Field(
        default=50_000, gt=0, validation_alias="PEPTIFLOW_SEQUENCIAS_MAXIMAS"
    )


class ConfiguracaoDoWorker(_Secao):
    identificador: str = Field(default="worker-local", validation_alias="PEPTIFLOW_WORKER_ID")
    memoria_gpu_mb: int = Field(default=6144, gt=0, validation_alias="PEPTIFLOW_WORKER_MEMORIA_GPU_MB")
    tamanho_maximo_do_lote: int = Field(
        default=32, gt=0, validation_alias="PEPTIFLOW_WORKER_LOTE_MAXIMO"
    )
    comprimento_maximo_da_sequencia: int = Field(
        default=1022, gt=0, validation_alias="PEPTIFLOW_WORKER_COMPRIMENTO_MAXIMO"
    )
    nome_do_modelo: str = Field(default="facebook/esm2_t33_650M_UR50D", validation_alias="PEPTIFLOW_MODELO")
    versao_do_modelo: str = Field(default="esm2-t33-650M", validation_alias="PEPTIFLOW_VERSAO_MODELO")
    tipo_de_extrator: str = Field(default="esm2", validation_alias="PEPTIFLOW_TIPO_EXTRATOR")
    dispositivo_preferido: str = Field(default="cuda", validation_alias="PEPTIFLOW_DISPOSITIVO")
    intervalo_do_sinal_em_segundos: int = Field(
        default=10, gt=0, validation_alias="PEPTIFLOW_INTERVALO_SINAL"
    )


class ConfiguracaoDoArmazenamento(_Secao):
    diretorio_base: str = Field(default="/dados/peptiflow", validation_alias="PEPTIFLOW_DIRETORIO_SAIDA")


class Configuracao(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    banco: ConfiguracaoDoBanco = Field(default_factory=ConfiguracaoDoBanco)
    mensageria: ConfiguracaoDaMensageria = Field(default_factory=ConfiguracaoDaMensageria)
    coordenador: ConfiguracaoDoCoordenador = Field(default_factory=ConfiguracaoDoCoordenador)
    worker: ConfiguracaoDoWorker = Field(default_factory=ConfiguracaoDoWorker)
    armazenamento: ConfiguracaoDoArmazenamento = Field(default_factory=ConfiguracaoDoArmazenamento)


def carregar_configuracao() -> Configuracao:
    return Configuracao()
