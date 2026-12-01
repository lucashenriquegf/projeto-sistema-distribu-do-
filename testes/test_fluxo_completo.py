"""Testes do fluxo completo, do CSV ao arquivo de embeddings."""

from __future__ import annotations

from conftest import AmbienteDeTeste, montar_configuracao, montar_csv

from peptiflow.dominio.modelos import SituacaoDaExecucao
from peptiflow.extracao.extrator_simulado import ExtratorSimulado


def test_csv_atravessa_o_sistema_e_volta_com_embeddings(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")

    envio = ambiente.enviar_csv(montar_csv(10))
    ambiente.processar_e_responder()

    andamento = ambiente.nucleo.servico_de_execucoes.consultar_andamento(envio.identificador_da_execucao)
    nome, conteudo = ambiente.nucleo.servico_de_execucoes.obter_resultado(envio.identificador_da_execucao)
    linhas = conteudo.decode("utf-8").strip().split("\n")
    assert andamento.situacao == SituacaoDaExecucao.CONCLUIDA.value
    assert andamento.progresso == 1.0
    assert nome.endswith(".csv")
    assert len(linhas) == 11


def test_as_tarefas_se_espalham_entre_os_dois_workers(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")

    envio = ambiente.enviar_csv(montar_csv(12))

    andamento = ambiente.nucleo.servico_de_execucoes.consultar_andamento(envio.identificador_da_execucao)
    usados = {tarefa.identificador_do_worker for tarefa in andamento.tarefas}
    assert usados == {"worker-b", "worker-c"}


def test_dois_envios_simultaneos_mantem_resultados_separados(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.registrar_worker("worker-c")

    primeiro = ambiente.enviar_csv(montar_csv(6, prefixo="alfa"), solicitante="pesquisador-a")
    segundo = ambiente.enviar_csv(montar_csv(4, prefixo="beta"), solicitante="pesquisador-b")
    ambiente.processar_e_responder()

    _, conteudo_do_primeiro = ambiente.nucleo.servico_de_execucoes.obter_resultado(
        primeiro.identificador_da_execucao
    )
    _, conteudo_do_segundo = ambiente.nucleo.servico_de_execucoes.obter_resultado(
        segundo.identificador_da_execucao
    )
    assert conteudo_do_primeiro.count(b"alfa-") == 6
    assert conteudo_do_primeiro.count(b"beta-") == 0
    assert conteudo_do_segundo.count(b"beta-") == 4


def test_cada_solicitante_ve_apenas_as_proprias_execucoes(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.enviar_csv(montar_csv(2), solicitante="pesquisador-a")
    ambiente.enviar_csv(montar_csv(2, prefixo="beta"), solicitante="pesquisador-b")

    execucoes = ambiente.nucleo.servico_de_execucoes.listar_execucoes("pesquisador-a")

    assert len(execucoes) == 1


def test_lote_grande_vai_para_a_gpu_que_o_suporta():
    ambiente = AmbienteDeTeste(montar_configuracao(tamanho_do_lote=16))
    ambiente.registrar_worker("worker-pequeno", memoria_gpu_mb=100, tamanho_maximo_do_lote=4)
    ambiente.registrar_worker("worker-grande", memoria_gpu_mb=12288, tamanho_maximo_do_lote=32)

    envio = ambiente.enviar_csv(montar_csv(16, comprimento=40))

    andamento = ambiente.nucleo.servico_de_execucoes.consultar_andamento(envio.identificador_da_execucao)
    assert {tarefa.identificador_do_worker for tarefa in andamento.tarefas} == {"worker-grande"}


def test_resultado_so_fica_disponivel_quando_a_execucao_encerra(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    envio = ambiente.enviar_csv(montar_csv(4))

    andamento = ambiente.nucleo.servico_de_execucoes.consultar_andamento(envio.identificador_da_execucao)

    assert andamento.caminho_do_resultado is None


def test_o_mesmo_peptideo_gera_o_mesmo_vetor_em_workers_diferentes():
    primeiro = ExtratorSimulado()
    segundo = ExtratorSimulado()
    from peptiflow.dominio.modelos import Sequencia

    vetor_do_primeiro = primeiro.extrair([Sequencia("pep-1", "ACDEFG")])[0].vetor
    vetor_do_segundo = segundo.extrair([Sequencia("pep-1", "ACDEFG")])[0].vetor

    assert vetor_do_primeiro == vetor_do_segundo


def test_eventos_registram_o_ciclo_de_vida_da_execucao(ambiente: AmbienteDeTeste):
    ambiente.registrar_worker("worker-b")
    ambiente.enviar_csv(montar_csv(4))
    ambiente.processar_e_responder()

    nomes = ambiente.eventos.nomes()

    assert "ExecucaoRecebida" in nomes
    assert "ExecucaoDividida" in nomes
    assert "TarefaDespachada" in nomes
    assert "TarefaConcluida" in nomes
    assert "ExecucaoEncerrada" in nomes
