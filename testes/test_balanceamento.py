"""Testes do algoritmo de balanceamento de carga."""

from __future__ import annotations

import pytest

from peptiflow.aplicacao.balanceamento import (
    MenorCargaPendente,
    NenhumWorkerCompativel,
    ProporcionalAMemoria,
    RodizioCircular,
    SeletorDeWorker,
    criar_estrategia,
)
from peptiflow.dominio.modelos import (
    CapacidadeDoWorker,
    ExigenciaDaTarefa,
    SituacaoDoWorker,
    Worker,
    agora,
)
from datetime import timedelta


def montar_worker(
    identificador: str,
    memoria_gpu_mb: int = 12288,
    tarefas_pendentes: int = 0,
    tamanho_maximo_do_lote: int = 32,
    comprimento_maximo_da_sequencia: int = 100,
    versoes: tuple[str, ...] = ("simulado-v1",),
) -> Worker:
    return Worker(
        identificador=identificador,
        nome_da_fila=f"peptiflow.worker.{identificador}",
        capacidade=CapacidadeDoWorker(
            memoria_gpu_mb=memoria_gpu_mb,
            tamanho_maximo_do_lote=tamanho_maximo_do_lote,
            comprimento_maximo_da_sequencia=comprimento_maximo_da_sequencia,
            versoes_do_modelo=versoes,
        ),
        tarefas_pendentes=tarefas_pendentes,
    )


def montar_exigencia(
    quantidade: int = 4,
    comprimento: int = 10,
    memoria: int = 100,
    versao: str = "simulado-v1",
) -> ExigenciaDaTarefa:
    return ExigenciaDaTarefa(
        versao_do_modelo=versao,
        quantidade_de_sequencias=quantidade,
        maior_comprimento=comprimento,
        memoria_gpu_estimada_mb=memoria,
    )


def test_escolhe_o_worker_compativel_com_menos_tarefas_pendentes():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)
    workers = [
        montar_worker("worker-b", tarefas_pendentes=3),
        montar_worker("worker-c", tarefas_pendentes=1),
    ]

    escolhido = seletor.selecionar(workers, montar_exigencia())

    assert escolhido.identificador == "worker-c"


def test_recusa_worker_sem_memoria_para_o_lote():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)
    workers = [
        montar_worker("worker-pequeno", memoria_gpu_mb=6144, tarefas_pendentes=0),
        montar_worker("worker-grande", memoria_gpu_mb=12288, tarefas_pendentes=5),
    ]

    escolhido = seletor.selecionar(workers, montar_exigencia(memoria=8000))

    assert escolhido.identificador == "worker-grande"


def test_recusa_worker_que_nao_carrega_a_versao_do_modelo():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)
    workers = [montar_worker("worker-antigo", versoes=("esm2-t12-35M",))]

    with pytest.raises(NenhumWorkerCompativel):
        seletor.selecionar(workers, montar_exigencia(versao="simulado-v1"))


def test_ignora_worker_sem_sinal_de_atividade_recente():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)
    vivo = montar_worker("worker-vivo", tarefas_pendentes=4)
    calado = montar_worker("worker-calado", tarefas_pendentes=0)
    calado.ultimo_sinal_de_atividade = agora() - timedelta(seconds=120)

    escolhido = seletor.selecionar([calado, vivo], montar_exigencia())

    assert escolhido.identificador == "worker-vivo"


def test_ignora_worker_marcado_como_inativo():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)
    inativo = montar_worker("worker-inativo")
    inativo.situacao = SituacaoDoWorker.INATIVO
    disponivel = montar_worker("worker-disponivel", tarefas_pendentes=9)

    escolhido = seletor.selecionar([inativo, disponivel], montar_exigencia())

    assert escolhido.identificador == "worker-disponivel"


def test_evita_o_worker_indicado_quando_existe_alternativa():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)
    workers = [
        montar_worker("worker-que-falhou", tarefas_pendentes=0),
        montar_worker("worker-alternativo", tarefas_pendentes=7),
    ]

    escolhido = seletor.selecionar(workers, montar_exigencia(), workers_a_evitar=("worker-que-falhou",))

    assert escolhido.identificador == "worker-alternativo"


def test_usa_o_worker_evitado_quando_e_o_unico_compativel():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)
    workers = [montar_worker("worker-unico")]

    escolhido = seletor.selecionar(workers, montar_exigencia(), workers_a_evitar=("worker-unico",))

    assert escolhido.identificador == "worker-unico"


def test_erro_informa_a_exigencia_quando_nenhum_worker_atende():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)

    with pytest.raises(NenhumWorkerCompativel) as erro:
        seletor.selecionar([], montar_exigencia(quantidade=8, memoria=9000))

    assert "9000 MB" in str(erro.value)


def test_empate_de_carga_prefere_a_gpu_com_mais_memoria():
    seletor = SeletorDeWorker(MenorCargaPendente(), limite_sem_sinal_em_segundos=30)
    workers = [
        montar_worker("worker-6gb", memoria_gpu_mb=6144),
        montar_worker("worker-12gb", memoria_gpu_mb=12288),
    ]

    escolhido = seletor.selecionar(workers, montar_exigencia())

    assert escolhido.identificador == "worker-12gb"


def test_rodizio_alterna_entre_os_workers():
    seletor = SeletorDeWorker(RodizioCircular(), limite_sem_sinal_em_segundos=30)
    workers = [montar_worker("worker-b"), montar_worker("worker-c")]
    exigencia = montar_exigencia()

    escolhidos = [seletor.selecionar(workers, exigencia).identificador for _ in range(4)]

    assert escolhidos == ["worker-b", "worker-c", "worker-b", "worker-c"]


def test_proporcional_a_memoria_prefere_a_gpu_maior_com_carga_parecida():
    seletor = SeletorDeWorker(ProporcionalAMemoria(), limite_sem_sinal_em_segundos=30)
    workers = [
        montar_worker("worker-6gb", memoria_gpu_mb=6144, tarefas_pendentes=2),
        montar_worker("worker-12gb", memoria_gpu_mb=12288, tarefas_pendentes=3),
    ]

    escolhido = seletor.selecionar(workers, montar_exigencia())

    assert escolhido.identificador == "worker-12gb"


def test_fabrica_recusa_estrategia_inexistente():
    with pytest.raises(ValueError) as erro:
        criar_estrategia("sorteio")

    assert "menor_carga" in str(erro.value)


def test_rodizio_nao_reinicia_quando_a_lista_de_candidatos_muda():
    seletor = SeletorDeWorker(RodizioCircular(), limite_sem_sinal_em_segundos=30)
    primeiro = montar_worker("worker-a")
    segundo = montar_worker("worker-b")
    terceiro = montar_worker("worker-c")
    exigencia = montar_exigencia()

    escolhidos = [
        seletor.selecionar([primeiro, segundo, terceiro], exigencia).identificador,
        seletor.selecionar([segundo, terceiro], exigencia).identificador,
        seletor.selecionar([primeiro, segundo, terceiro], exigencia).identificador,
    ]

    assert escolhidos == ["worker-a", "worker-b", "worker-c"]
