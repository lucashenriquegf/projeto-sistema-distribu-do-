"""Demonstração do fluxo completo em um processo, sem GPU, banco ou RabbitMQ.

Mostra, na ordem: envio do CSV, divisão em tarefas, distribuição entre dois
workers, queda de um worker, reenvio das tarefas pelo supervisor, descarte da
resposta atrasada e arquivo final de embeddings.

Uso: python scripts/demonstracao_local.py
"""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from peptiflow.aplicacao.protocolo import montar_sinal_de_atividade  # noqa: E402
from peptiflow.configuracao import (  # noqa: E402
    Configuracao,
    ConfiguracaoDoCoordenador,
    ConfiguracaoDoWorker,
)
from peptiflow.dominio.eventos import PublicadorDeEventos  # noqa: E402
from peptiflow.extracao.extrator_simulado import ExtratorSimulado  # noqa: E402
from peptiflow.extracao.processador_de_tarefas import ProcessadorComExtrator  # noqa: E402
from peptiflow.infraestrutura.observabilidade.auditoria import ColetorDeEventos  # noqa: E402
from peptiflow.montagem import montar_nucleo_em_memoria  # noqa: E402

VERSAO_DO_MODELO = "simulado-v1"
AMINOACIDOS = "ACDEFGHIKLMNPQRSTVWY"


def montar_csv(quantidade: int) -> bytes:
    linhas = ["identificador,sequencia"]
    for numero in range(quantidade):
        sequencia = "".join(AMINOACIDOS[(numero + posicao) % 20] for posicao in range(12))
        linhas.append(f"pep-{numero:04d},{sequencia}")
    return ("\n".join(linhas) + "\n").encode("utf-8")


def registrar_worker(nucleo, identificador: str, memoria_gpu_mb: int):
    nome_da_fila = f"peptiflow.worker.{identificador}"
    nucleo.registro_de_workers.registrar_sinal(
        montar_sinal_de_atividade(
            identificador_do_worker=identificador,
            nome_da_fila=nome_da_fila,
            capacidade={
                "memoria_gpu_mb": memoria_gpu_mb,
                "tamanho_maximo_do_lote": 32,
                "comprimento_maximo_da_sequencia": 100,
                "versoes_do_modelo": [VERSAO_DO_MODELO],
            },
        )
    )
    processador = ProcessadorComExtrator(
        identificador_do_worker=identificador,
        barramento=nucleo.barramento,
        extrator=ExtratorSimulado(versao_do_modelo=VERSAO_DO_MODELO),
    )
    nucleo.barramento.consumir_tarefas(nome_da_fila, processador.processar)
    return nome_da_fila, processador


def envelhecer_tentativas(nucleo, segundos: int) -> None:
    for tentativa in nucleo.repositorio_de_tentativas.listar_abertas():
        tentativa.despachada_em = tentativa.despachada_em - timedelta(seconds=segundos)
        nucleo.repositorio_de_tentativas.atualizar(tentativa)


def mostrar_distribuicao(nucleo, identificador_da_execucao: str) -> None:
    andamento = nucleo.servico_de_execucoes.consultar_andamento(identificador_da_execucao)
    for tarefa in andamento.tarefas:
        print(
            f"  tarefa {tarefa.indice:>2} | {tarefa.situacao:<10} | "
            f"tentativas {tarefa.tentativas_realizadas} | worker {tarefa.identificador_do_worker}"
        )


def principal() -> None:
    configuracao = Configuracao(
        coordenador=ConfiguracaoDoCoordenador(tamanho_do_lote=4, tentativas_maximas=3),
        worker=ConfiguracaoDoWorker(versao_do_modelo=VERSAO_DO_MODELO, tipo_de_extrator="simulado"),
    )
    eventos = ColetorDeEventos()
    publicador = PublicadorDeEventos()
    publicador.inscrever(eventos)
    nucleo = montar_nucleo_em_memoria(configuracao, publicador)
    barramento = nucleo.barramento
    barramento.consumir_respostas(nucleo.roteador.tratar)

    fila_b, processador_b = registrar_worker(nucleo, "worker-b", memoria_gpu_mb=12288)
    fila_c, _ = registrar_worker(nucleo, "worker-c", memoria_gpu_mb=6144)

    print("1. Envio do CSV com 20 sequências, lotes de 4")
    envio = nucleo.servico_de_execucoes.receber_envio("pesquisador-a", "demo.csv", montar_csv(20))
    print(f"   execução {envio.identificador_da_execucao}")
    print(f"   {envio.total_de_tarefas} tarefas, {envio.tarefas_despachadas} despachadas")
    mostrar_distribuicao(nucleo, envio.identificador_da_execucao)

    print("\n2. O worker-b cai: as mensagens da fila dele se perdem")
    mensagens_perdidas = barramento.descartar_fila(fila_b)
    print(f"   {len(mensagens_perdidas)} tarefas estavam na fila do worker-b")

    print("\n3. O worker-c processa o que recebeu")
    barramento.entregar_tarefas(fila_c)
    barramento.entregar_respostas()
    mostrar_distribuicao(nucleo, envio.identificador_da_execucao)

    print("\n4. O supervisor detecta o tempo limite e reenvia para o worker-c")
    envelhecer_tentativas(nucleo, segundos=600)
    relatorio = nucleo.supervisor.executar_ronda()
    print(
        f"   reenviadas {relatorio.tarefas_reenviadas}, "
        f"despachadas {relatorio.tarefas_despachadas}, "
        f"abandonadas {relatorio.tarefas_abandonadas}"
    )
    barramento.entregar_tarefas(fila_c)
    barramento.entregar_respostas()

    print("\n5. O worker-b volta e responde a tentativa antiga")
    processador_b.processar(mensagens_perdidas[0])
    barramento.entregar_respostas()
    descartadas = eventos.filtrar("RespostaDescartada")
    print(f"   respostas descartadas por tentativa inválida: {len(descartadas)}")

    print("\n6. Situação final da execução")
    andamento = nucleo.servico_de_execucoes.consultar_andamento(envio.identificador_da_execucao)
    print(f"   situação {andamento.situacao}, progresso {andamento.progresso:.0%}")
    mostrar_distribuicao(nucleo, envio.identificador_da_execucao)

    nome, conteudo = nucleo.servico_de_execucoes.obter_resultado(envio.identificador_da_execucao)
    linhas = conteudo.decode("utf-8").strip().split("\n")
    print(f"\n7. Arquivo de saída {nome}: {len(linhas) - 1} embeddings, "
          f"{len(linhas[0].split(',')) - 1} dimensões")

    print("\nEventos registrados na ordem:")
    for nome_do_evento, quantidade in _contar(eventos.nomes()).items():
        print(f"  {nome_do_evento}: {quantidade}")


def _contar(nomes: list[str]) -> dict[str, int]:
    contagem: dict[str, int] = {}
    for nome in nomes:
        contagem[nome] = contagem.get(nome, 0) + 1
    return contagem


if __name__ == "__main__":
    principal()
