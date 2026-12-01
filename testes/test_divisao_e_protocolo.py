"""Testes da divisão em lotes e do contrato de mensagens."""

from __future__ import annotations

import pytest

from peptiflow.aplicacao.divisor_de_lotes import (
    DivisaoPorQuantidade,
    DivisaoPorResiduos,
    DivisorDeExecucao,
)
from peptiflow.aplicacao.protocolo import (
    MensagemIncompativel,
    interpretar_mensagem_de_resultado,
    interpretar_mensagem_de_tarefa,
    interpretar_sinal_de_atividade,
    montar_mensagem_de_resultado,
    montar_mensagem_de_tarefa,
    montar_sinal_de_atividade,
)
from peptiflow.dominio.modelos import (
    Embedding,
    ResultadoDaTarefa,
    Sequencia,
    Tarefa,
    Tentativa,
)


def montar_sequencias(quantidade: int, comprimento: int = 10) -> list[Sequencia]:
    return [Sequencia(f"pep-{numero}", "A" * comprimento) for numero in range(quantidade)]


def test_divide_em_lotes_do_tamanho_configurado():
    divisor = DivisorDeExecucao(DivisaoPorQuantidade(3))

    tarefas = divisor.dividir("execucao-1", montar_sequencias(7), "simulado-v1")

    assert [tarefa.quantidade_de_sequencias for tarefa in tarefas] == [3, 3, 1]
    assert [tarefa.indice for tarefa in tarefas] == [0, 1, 2]


def test_preserva_a_associacao_com_a_execucao_de_origem():
    divisor = DivisorDeExecucao(DivisaoPorQuantidade(2))

    tarefas = divisor.dividir("execucao-7", montar_sequencias(4), "simulado-v1")

    assert {tarefa.identificador_da_execucao for tarefa in tarefas} == {"execucao-7"}
    assert len({tarefa.identificador for tarefa in tarefas}) == 2


def test_divisao_por_residuos_respeita_o_orcamento_de_cada_lote():
    sequencias = montar_sequencias(4, comprimento=30)

    lotes = DivisaoPorResiduos(residuos_por_lote=60, tamanho_maximo_do_lote=10).agrupar(sequencias)

    assert [len(lote) for lote in lotes] == [2, 2]


def test_divisao_por_quantidade_recusa_lote_invalido():
    with pytest.raises(ValueError):
        DivisaoPorQuantidade(0)


def test_exigencia_da_tarefa_cresce_com_o_lote_e_o_comprimento():
    tarefa = Tarefa(
        identificador="tarefa-1",
        identificador_da_execucao="execucao-1",
        indice=0,
        sequencias=tuple(montar_sequencias(4, comprimento=50)),
        versao_do_modelo="simulado-v1",
    )

    exigencia = tarefa.exigencia(memoria_por_residuo_mb=0.5)

    assert exigencia.quantidade_de_sequencias == 4
    assert exigencia.maior_comprimento == 50
    assert exigencia.memoria_gpu_estimada_mb == 101


def test_mensagem_de_tarefa_vai_e_volta_sem_perder_informacao():
    tarefa = Tarefa(
        identificador="tarefa-1",
        identificador_da_execucao="execucao-1",
        indice=0,
        sequencias=tuple(montar_sequencias(2)),
        versao_do_modelo="simulado-v1",
    )
    tentativa = Tentativa(
        identificador="tentativa-1",
        identificador_da_tarefa=tarefa.identificador,
        numero=1,
        identificador_do_worker="worker-b",
    )

    interpretada = interpretar_mensagem_de_tarefa(montar_mensagem_de_tarefa(tarefa, tentativa))

    assert interpretada["identificador_da_tentativa"] == "tentativa-1"
    assert [sequencia.identificador_externo for sequencia in interpretada["sequencias"]] == [
        "pep-0",
        "pep-1",
    ]


def test_mensagem_de_resultado_preserva_os_vetores():
    resultado = ResultadoDaTarefa(
        identificador_da_tarefa="tarefa-1",
        identificador_da_execucao="execucao-1",
        identificador_da_tentativa="tentativa-1",
        identificador_do_worker="worker-b",
        embeddings=(Embedding("pep-0", (0.1, 0.2, 0.3)),),
        duracao_em_segundos=1.5,
        dispositivo="cuda:0",
    )

    interpretado = interpretar_mensagem_de_resultado(montar_mensagem_de_resultado(resultado))

    assert interpretado.embeddings[0].vetor == (0.1, 0.2, 0.3)
    assert interpretado.dispositivo == "cuda:0"


def test_recusa_mensagem_de_versao_diferente_do_protocolo():
    mensagem = {"versao_do_protocolo": "0.9", "tipo": "tarefa"}

    with pytest.raises(MensagemIncompativel):
        interpretar_mensagem_de_tarefa(mensagem)


def test_recusa_mensagem_com_tipo_trocado():
    tarefa = Tarefa(
        identificador="tarefa-1",
        identificador_da_execucao="execucao-1",
        indice=0,
        sequencias=tuple(montar_sequencias(1)),
        versao_do_modelo="simulado-v1",
    )
    tentativa = Tentativa("tentativa-1", "tarefa-1", 1, "worker-b")
    mensagem = montar_mensagem_de_tarefa(tarefa, tentativa)

    with pytest.raises(MensagemIncompativel):
        interpretar_mensagem_de_resultado(mensagem)


def test_recusa_resultado_sem_campo_obrigatorio_sem_levantar_keyerror():
    mensagem = {
        "versao_do_protocolo": "1.0",
        "tipo": "resultado",
        "identificador_da_execucao": "execucao-1",
        "identificador_da_tentativa": "tentativa-1",
        "identificador_do_worker": "worker-b",
        "embeddings": [],
    }

    with pytest.raises(MensagemIncompativel) as erro:
        interpretar_mensagem_de_resultado(mensagem)

    assert "identificador_da_tarefa" in str(erro.value)


def test_recusa_sinal_de_atividade_sem_capacidade_completa():
    sinal = {
        "versao_do_protocolo": "1.0",
        "tipo": "sinal_de_atividade",
        "identificador_do_worker": "worker-b",
        "nome_da_fila": "peptiflow.worker.worker-b",
        "capacidade": {"memoria_gpu_mb": 6144},
    }

    with pytest.raises(MensagemIncompativel) as erro:
        interpretar_sinal_de_atividade(sinal)

    assert "tamanho_maximo_do_lote" in str(erro.value)


def test_sinal_de_atividade_valido_e_interpretado():
    sinal = montar_sinal_de_atividade(
        identificador_do_worker="worker-b",
        nome_da_fila="peptiflow.worker.worker-b",
        capacidade={
            "memoria_gpu_mb": 12288,
            "tamanho_maximo_do_lote": 32,
            "comprimento_maximo_da_sequencia": 1024,
            "versoes_do_modelo": ["simulado-v1"],
        },
    )

    interpretado = interpretar_sinal_de_atividade(sinal)

    assert interpretado["identificador_do_worker"] == "worker-b"
    assert interpretado["capacidade"]["memoria_gpu_mb"] == 12288


def test_recusa_embedding_sem_identificador():
    mensagem = {
        "versao_do_protocolo": "1.0",
        "tipo": "resultado",
        "identificador_da_execucao": "execucao-1",
        "identificador_da_tarefa": "tarefa-1",
        "identificador_da_tentativa": "tentativa-1",
        "identificador_do_worker": "worker-b",
        "embeddings": [{"vetor": [0.1, 0.2]}],
    }

    with pytest.raises(MensagemIncompativel) as erro:
        interpretar_mensagem_de_resultado(mensagem)

    assert "identificador" in str(erro.value)


def test_recusa_embedding_com_vetor_nao_numerico():
    mensagem = {
        "versao_do_protocolo": "1.0",
        "tipo": "resultado",
        "identificador_da_execucao": "execucao-1",
        "identificador_da_tarefa": "tarefa-1",
        "identificador_da_tentativa": "tentativa-1",
        "identificador_do_worker": "worker-b",
        "embeddings": [{"identificador": "pep-1", "vetor": ["a", "b"]}],
    }

    with pytest.raises(MensagemIncompativel) as erro:
        interpretar_mensagem_de_resultado(mensagem)

    assert "vetor" in str(erro.value)
    assert "number" in str(erro.value)


def test_recusa_tarefa_com_sequencia_sem_residuos():
    mensagem = {
        "versao_do_protocolo": "1.0",
        "tipo": "tarefa",
        "identificador_da_execucao": "execucao-1",
        "identificador_da_tarefa": "tarefa-1",
        "identificador_da_tentativa": "tentativa-1",
        "numero_da_tentativa": 1,
        "versao_do_modelo": "simulado-v1",
        "sequencias": [{"identificador": "pep-1"}],
    }

    with pytest.raises(MensagemIncompativel) as erro:
        interpretar_mensagem_de_tarefa(mensagem)

    assert "residuos" in str(erro.value)
