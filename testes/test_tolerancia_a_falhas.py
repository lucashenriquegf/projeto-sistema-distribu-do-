"""Testes do algoritmo de tolerância a falhas: tempo limite, reenvio e descarte."""

from __future__ import annotations

from datetime import timedelta

import pytest
from conftest import AmbienteDeTeste, montar_configuracao, montar_csv

from peptiflow.aplicacao.despachante import TarefaJaFoiReservada
from peptiflow.aplicacao.protocolo import (
    interpretar_mensagem_de_resultado,
    montar_mensagem_de_falha,
)
from peptiflow.dominio.modelos import (
    Embedding,
    FalhaDaTarefa,
    ResultadoDaTarefa,
    SituacaoDaExecucao,
    SituacaoDaTarefa,
    SituacaoDaTentativa,
    SituacaoDoWorker,
)


def test_reenvia_tarefa_quando_a_tentativa_expira(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa_antes = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(
        envio.identificador_da_execucao
    )[0]
    tentativa_antiga = tarefa_antes.identificador_da_tentativa_valida

    ambiente.envelhecer_tentativas(segundos=600)
    relatorio = ambiente.nucleo.supervisor.executar_ronda()

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa_antes.identificador)
    assert relatorio.tarefas_reenviadas == 1
    assert tarefa_depois.tentativas_realizadas == 2
    assert tarefa_depois.identificador_da_tentativa_valida != tentativa_antiga


def test_reenvio_prefere_outro_worker(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]
    worker_original = tarefa.identificador_do_worker

    ambiente.envelhecer_tentativas(segundos=600)
    ambiente.nucleo.supervisor.executar_ronda()

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa.identificador)
    assert tarefa_depois.identificador_do_worker != worker_original


def test_marca_worker_como_inativo_apos_o_limite_sem_sinal(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.envelhecer_sinal_do_worker("worker-b", segundos=300)

    relatorio = ambiente.nucleo.supervisor.executar_ronda()

    worker = ambiente.nucleo.repositorio_de_workers.obter("worker-b")
    assert relatorio.workers_inativados == 1
    assert worker.situacao is SituacaoDoWorker.INATIVO


def test_tarefas_do_worker_derrubado_voltam_para_o_worker_vivo(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    envio = ambiente.enviar_csv(montar_csv(8))
    derrubado = ambiente.workers["worker-b"]
    ambiente.barramento.descartar_fila(derrubado.nome_da_fila)
    ambiente.envelhecer_sinal_do_worker("worker-b", segundos=300)
    ambiente.envelhecer_tentativas(segundos=600)

    ambiente.nucleo.supervisor.executar_ronda()
    ambiente.processar_e_responder()

    andamento = ambiente.nucleo.servico_de_execucoes.consultar_andamento(envio.identificador_da_execucao)
    assert andamento.situacao == SituacaoDaExecucao.CONCLUIDA.value
    assert all(tarefa.identificador_do_worker == "worker-c" for tarefa in andamento.tarefas)


def test_tarefa_e_marcada_como_falha_ao_esgotar_as_tentativas():
    ambiente = AmbienteDeTeste(montar_configuracao(tentativas_maximas=2))
    ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]

    for _ in range(3):
        ambiente.envelhecer_tentativas(segundos=600)
        ambiente.nucleo.supervisor.executar_ronda()

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa.identificador)
    execucao = ambiente.nucleo.repositorio_de_execucoes.obter(envio.identificador_da_execucao)
    assert tarefa_depois.situacao is SituacaoDaTarefa.FALHOU
    assert execucao.situacao is SituacaoDaExecucao.FALHOU


def test_falha_recuperavel_do_worker_gera_nova_tentativa(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]

    falha = FalhaDaTarefa(
        identificador_da_tarefa=tarefa.identificador,
        identificador_da_execucao=tarefa.identificador_da_execucao,
        identificador_da_tentativa=tarefa.identificador_da_tentativa_valida,
        identificador_do_worker=tarefa.identificador_do_worker,
        mensagem="memória de GPU insuficiente",
        recuperavel=True,
    )
    ambiente.nucleo.roteador.tratar(montar_mensagem_de_falha(falha))

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa.identificador)
    assert tarefa_depois.tentativas_realizadas == 2
    assert tarefa_depois.situacao is SituacaoDaTarefa.DESPACHADA


def test_falha_sem_recuperacao_encerra_a_tarefa_na_primeira_resposta(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]

    falha = FalhaDaTarefa(
        identificador_da_tarefa=tarefa.identificador,
        identificador_da_execucao=tarefa.identificador_da_execucao,
        identificador_da_tentativa=tarefa.identificador_da_tentativa_valida,
        identificador_do_worker=tarefa.identificador_do_worker,
        mensagem="sequência com resíduo não suportado pelo tokenizador",
        recuperavel=False,
    )
    ambiente.nucleo.roteador.tratar(montar_mensagem_de_falha(falha))

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa.identificador)
    assert tarefa_depois.situacao is SituacaoDaTarefa.FALHOU
    assert tarefa_depois.tentativas_realizadas == 1


def test_resposta_de_tentativa_antiga_e_descartada(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    envio = ambiente.enviar_csv(montar_csv(2))
    worker = ambiente.workers[
        ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]
        .identificador_do_worker
    ]
    mensagens_antigas = ambiente.barramento.descartar_fila(worker.nome_da_fila)
    ambiente.envelhecer_tentativas(segundos=600)
    ambiente.nucleo.supervisor.executar_ronda()

    worker.processador.processar(mensagens_antigas[0])
    ambiente.barramento.entregar_respostas()

    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]
    execucao = ambiente.nucleo.repositorio_de_execucoes.obter(envio.identificador_da_execucao)
    assert tarefa.situacao is not SituacaoDaTarefa.CONCLUIDA
    assert execucao.tarefas_concluidas == 0
    assert ambiente.eventos.filtrar("RespostaDescartada")


def test_resultado_repetido_conta_apenas_uma_vez(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(2))
    ambiente.workers["worker-b"].processar_tudo(ambiente.barramento)
    mensagem = ambiente.barramento.respostas_pendentes()[0]
    resultado = interpretar_mensagem_de_resultado(mensagem)

    primeira = ambiente.nucleo.recebedor.tratar_resultado(resultado)
    segunda = ambiente.nucleo.recebedor.tratar_resultado(resultado)

    execucao = ambiente.nucleo.repositorio_de_execucoes.obter(envio.identificador_da_execucao)
    assert primeira is True
    assert segunda is False
    assert execucao.tarefas_concluidas == 1


def test_tentativa_expirada_fica_registrada_como_expirada(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]
    identificador_da_tentativa = tarefa.identificador_da_tentativa_valida

    ambiente.envelhecer_tentativas(segundos=600)
    ambiente.nucleo.supervisor.executar_ronda()

    tentativa = ambiente.nucleo.repositorio_de_tentativas.obter(identificador_da_tentativa)
    assert tentativa.situacao is SituacaoDaTentativa.EXPIRADA


def test_tarefa_sem_worker_compativel_fica_pendente_ate_um_aparecer(ambiente: AmbienteDeTeste):
    envio = ambiente.enviar_csv(montar_csv(4))
    assert envio.tarefas_despachadas == 0

    ambiente.registrar_worker("worker-b")
    ambiente.nucleo.supervisor.executar_ronda()
    ambiente.processar_e_responder()

    andamento = ambiente.nucleo.servico_de_execucoes.consultar_andamento(envio.identificador_da_execucao)
    assert andamento.situacao == SituacaoDaExecucao.CONCLUIDA.value


def test_carga_do_worker_que_falhou_e_liberada_no_reenvio(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    ambiente.enviar_csv(montar_csv(8))
    ambiente.barramento.descartar_fila(ambiente.workers["worker-b"].nome_da_fila)
    ambiente.envelhecer_sinal_do_worker("worker-b", segundos=300)
    ambiente.envelhecer_tentativas(segundos=600)

    ambiente.nucleo.supervisor.executar_ronda()

    derrubado = ambiente.nucleo.repositorio_de_workers.obter("worker-b")
    assert derrubado.tarefas_pendentes == 0


def test_resultado_sem_tentativa_nao_conclui_tarefa_pendente(ambiente: AmbienteDeTeste):
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]

    forjado = {
        "versao_do_protocolo": "1.0",
        "tipo": "resultado",
        "identificador_da_execucao": tarefa.identificador_da_execucao,
        "identificador_da_tarefa": tarefa.identificador,
        "identificador_da_tentativa": None,
        "identificador_do_worker": "worker-intruso",
        "embeddings": [{"identificador": "pep-0000", "vetor": [0.1]}],
    }
    aceito = ambiente.nucleo.roteador.tratar(forjado)

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa.identificador)
    execucao = ambiente.nucleo.repositorio_de_execucoes.obter(envio.identificador_da_execucao)
    assert aceito is False
    assert tarefa_depois.situacao is SituacaoDaTarefa.PENDENTE
    assert execucao.tarefas_concluidas == 0


def test_tarefa_sem_worker_compativel_nao_bloqueia_as_demais():
    ambiente = AmbienteDeTeste(montar_configuracao(tamanho_do_lote=2))
    ambiente.registrar_worker("worker-pequeno", memoria_gpu_mb=60, tamanho_maximo_do_lote=2)
    conteudo = (
        b"identificador,sequencia\n"
        b"grande-1," + b"A" * 90 + b"\n"
        b"grande-2," + b"C" * 90 + b"\n"
        b"pequena-1,ACDEFG\n"
        b"pequena-2,KLMNPQ\n"
    )

    envio = ambiente.enviar_csv(conteudo)

    andamento = ambiente.nucleo.servico_de_execucoes.consultar_andamento(envio.identificador_da_execucao)
    pendentes = [tarefa for tarefa in andamento.tarefas if tarefa.situacao == "pendente"]
    despachadas = [tarefa for tarefa in andamento.tarefas if tarefa.situacao == "despachada"]
    assert len(pendentes) == 1
    assert len(despachadas) == 1


def test_tarefa_sem_worker_compativel_vira_falha_depois_do_limite_de_espera():
    configuracao = montar_configuracao()
    ambiente = AmbienteDeTeste(configuracao)
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]
    tarefa.criada_em = tarefa.criada_em - timedelta(
        seconds=configuracao.coordenador.tempo_limite_sem_worker_em_segundos + 60
    )
    ambiente.nucleo.repositorio_de_tarefas.atualizar(tarefa)

    relatorio = ambiente.nucleo.supervisor.executar_ronda()

    execucao = ambiente.nucleo.repositorio_de_execucoes.obter(envio.identificador_da_execucao)
    assert relatorio.tarefas_sem_worker_compativel == 1
    assert execucao.situacao is SituacaoDaExecucao.FALHOU


def test_mesma_tarefa_nao_e_despachada_duas_vezes(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]

    with pytest.raises(TarefaJaFoiReservada):
        ambiente.nucleo.despachante.despachar(tarefa)


def test_worker_responde_falha_em_vez_de_cair_com_mensagem_invalida(ambiente: AmbienteDeTeste):
    worker = ambiente.registrar_worker("worker-b")
    mensagem_truncada = {
        "versao_do_protocolo": "1.0",
        "tipo": "tarefa",
        "identificador_da_execucao": "execucao-1",
        "identificador_da_tarefa": "tarefa-1",
        "identificador_da_tentativa": "tentativa-1",
    }

    worker.processador.processar(mensagem_truncada)

    resposta = ambiente.barramento.respostas_pendentes()[0]
    assert resposta["tipo"] == "falha"
    assert resposta["recuperavel"] is False


def test_sinal_de_atividade_de_versao_incompativel_e_recusado(ambiente: AmbienteDeTeste):
    sinal = {
        "versao_do_protocolo": "0.9",
        "tipo": "sinal_de_atividade",
        "identificador_do_worker": "worker-antigo",
        "nome_da_fila": "peptiflow.worker.worker-antigo",
        "capacidade": {
            "memoria_gpu_mb": 6144,
            "tamanho_maximo_do_lote": 8,
            "comprimento_maximo_da_sequencia": 100,
            "versoes_do_modelo": ["simulado-v1"],
        },
    }

    aceito = ambiente.nucleo.roteador.tratar(sinal)

    assert aceito is False
    assert ambiente.nucleo.repositorio_de_workers.obter("worker-antigo") is None


def test_lote_incompleto_e_recusado_e_reenviado(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]

    resultado = ResultadoDaTarefa(
        identificador_da_tarefa=tarefa.identificador,
        identificador_da_execucao=tarefa.identificador_da_execucao,
        identificador_da_tentativa=tarefa.identificador_da_tentativa_valida,
        identificador_do_worker=tarefa.identificador_do_worker,
        embeddings=(Embedding(tarefa.sequencias[0].identificador_externo, (0.1, 0.2)),),
        duracao_em_segundos=1.0,
        dispositivo="cpu",
    )
    aceito = ambiente.nucleo.recebedor.tratar_resultado(resultado)

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa.identificador)
    execucao = ambiente.nucleo.repositorio_de_execucoes.obter(envio.identificador_da_execucao)
    assert aceito is False
    assert execucao.tarefas_concluidas == 0
    assert tarefa_depois.tentativas_realizadas == 2


def test_lote_incompleto_vira_falha_ao_esgotar_as_tentativas():
    ambiente = AmbienteDeTeste(montar_configuracao(tentativas_maximas=1))
    ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]

    resultado = ResultadoDaTarefa(
        identificador_da_tarefa=tarefa.identificador,
        identificador_da_execucao=tarefa.identificador_da_execucao,
        identificador_da_tentativa=tarefa.identificador_da_tentativa_valida,
        identificador_do_worker=tarefa.identificador_do_worker,
        embeddings=(),
        duracao_em_segundos=1.0,
        dispositivo="cpu",
    )
    ambiente.nucleo.recebedor.tratar_resultado(resultado)

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa.identificador)
    assert tarefa_depois.situacao is SituacaoDaTarefa.FALHOU


def test_tarefa_que_ja_rodou_nao_e_abandonada_por_falta_de_worker():
    configuracao = montar_configuracao()
    ambiente = AmbienteDeTeste(configuracao)
    ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(2))
    tarefa = ambiente.nucleo.repositorio_de_tarefas.listar_por_execucao(envio.identificador_da_execucao)[0]
    tarefa.criada_em = tarefa.criada_em - timedelta(
        seconds=configuracao.coordenador.tempo_limite_sem_worker_em_segundos + 60
    )
    tarefa.marcar_como_pendente()
    tarefa.tentativas_realizadas = 1
    ambiente.nucleo.repositorio_de_tarefas.atualizar(tarefa)

    relatorio = ambiente.nucleo.supervisor.executar_ronda()

    tarefa_depois = ambiente.nucleo.repositorio_de_tarefas.obter(tarefa.identificador)
    assert relatorio.tarefas_sem_worker_compativel == 0
    assert tarefa_depois.situacao is not SituacaoDaTarefa.FALHOU
