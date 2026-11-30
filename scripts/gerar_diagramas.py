"""Gera os diagramas do PeptiFlow em formato nativo do draw.io.

O arquivo de saída é `diagramas/peptiflow.drawio`, com uma aba por diagrama:
arquitetura, classes, DER e a sequência da recuperação. Abre no app.diagrams.net
e no Draw.io Integration do VS Code, e de lá exporta para PNG, SVG ou PDF.

A posição de cada caixa é calculada aqui, em faixas e colunas de largura fixa,
para que nada se sobreponha e o diagrama caiba na tela inteira. A versão
anterior era Mermaid, que decide o layout sozinho e, com esse número de caixas,
empilhava tudo em uma coluna longa demais para ler.

Uso:
    python scripts/gerar_diagramas.py
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "diagramas" / "peptiflow.drawio"

LARGURA_DA_FAIXA = 1480
TITULO_DA_FAIXA = 34
ALTURA_DA_LINHA = 26
ALTURA_DO_CABECALHO = 30
ALTURA_DAS_LINHAS_DE_VIDA = 1240

CORES = {
    "cliente": "#f5f5f5;strokeColor=#666666;fontColor=#333333",
    "entrada": "#dae8fc;strokeColor=#6c8ebf;fontColor=#1a1a1a",
    "aplicacao": "#d5e8d4;strokeColor=#82b366;fontColor=#1a1a1a",
    "middleware": "#ffe6cc;strokeColor=#d79b00;fontColor=#1a1a1a",
    "worker": "#e1d5e7;strokeColor=#9673a6;fontColor=#1a1a1a",
    "estado": "#fff2cc;strokeColor=#d6b656;fontColor=#1a1a1a",
    "dominio": "#f8cecc;strokeColor=#b85450;fontColor=#1a1a1a",
}

ESTILO_DE_FAIXA = (
    "swimlane;horizontal=0;startSize={titulo};html=1;whiteSpace=wrap;rounded=0;"
    "fontSize=14;fontStyle=1;fillColor=none;strokeColor=#9e9e9e;"
    "swimlaneFillColor=#ffffff;verticalAlign=middle;align=center"
)
ESTILO_DE_CAIXA = (
    "rounded=1;arcSize=8;whiteSpace=wrap;html=1;fontSize=12;align=center;"
    "verticalAlign=middle;fillColor={cor}"
)
ESTILO_DE_NOTA = (
    "shape=note;whiteSpace=wrap;html=1;size=14;fontSize=11;align=left;"
    "verticalAlign=top;fillColor=#ffffff;strokeColor=#9e9e9e"
)
ESTILO_DE_CLASSE = (
    "swimlane;fontStyle=1;childLayout=stackLayout;horizontal=1;startSize={cabecalho};"
    "horizontalStack=0;resizeParent=0;resizeParentMax=0;html=1;fontSize=13;"
    "align=center;collapsible=0;marginBottom=0;fillColor={cor}"
)
ESTILO_DE_LINHA_DE_CLASSE = (
    "text;strokeColor=none;fillColor=none;align=left;verticalAlign=middle;"
    "spacingLeft=8;spacingRight=6;overflow=hidden;rotatable=0;points=[[0,0.5],[1,0.5]];"
    "portConstraint=eastwest;whiteSpace=wrap;html=1;fontSize=11"
)
ESTILO_DE_SEPARADOR = (
    "line;strokeWidth=1;strokeColor=#999999;fillColor=none;align=left;"
    "verticalAlign=middle;spacingTop=-1;spacingLeft=4;spacingRight=4;rotatable=0;"
    "labelPosition=right;points=[];portConstraint=eastwest;html=1"
)


@dataclass
class Pagina:
    nome: str
    celulas: list[str] = field(default_factory=list)
    _contador: int = 0

    def identificador(self, prefixo: str) -> str:
        self._contador += 1
        return f"{prefixo}-{self._contador}"

    def faixa(self, titulo: str, x: int, y: int, largura: int, altura: int) -> str:
        chave = self.identificador("faixa")
        self.celulas.append(
            _vertice(
                chave,
                titulo,
                ESTILO_DE_FAIXA.format(titulo=TITULO_DA_FAIXA),
                x,
                y,
                largura,
                altura,
                pai="1",
            )
        )
        return chave

    def caixa(
        self,
        texto: str,
        cor: str,
        x: int,
        y: int,
        largura: int,
        altura: int,
        pai: str = "1",
        chave: str | None = None,
    ) -> str:
        chave = chave or self.identificador("caixa")
        self.celulas.append(
            _vertice(
                chave,
                texto,
                ESTILO_DE_CAIXA.format(cor=CORES[cor]),
                x,
                y,
                largura,
                altura,
                pai=pai,
            )
        )
        return chave

    def nota(self, texto: str, x: int, y: int, largura: int, altura: int) -> str:
        chave = self.identificador("nota")
        self.celulas.append(
            _vertice(chave, texto, ESTILO_DE_NOTA, x, y, largura, altura, pai="1")
        )
        return chave

    def classe(
        self,
        nome: str,
        cor: str,
        x: int,
        y: int,
        largura: int,
        secoes: list[list[str]],
        chave: str | None = None,
    ) -> str:
        chave = chave or self.identificador("classe")
        linhas = sum(len(secao) for secao in secoes)
        separadores = max(len(secoes) - 1, 0)
        altura = ALTURA_DO_CABECALHO + linhas * ALTURA_DA_LINHA + separadores * 8
        self.celulas.append(
            _vertice(
                chave,
                nome,
                ESTILO_DE_CLASSE.format(cabecalho=ALTURA_DO_CABECALHO, cor=CORES[cor]),
                x,
                y,
                largura,
                altura,
                pai="1",
            )
        )
        deslocamento = ALTURA_DO_CABECALHO
        for numero, secao in enumerate(secoes):
            if numero:
                self.celulas.append(
                    _vertice(
                        f"{chave}-sep{numero}",
                        "",
                        ESTILO_DE_SEPARADOR,
                        None,
                        deslocamento,
                        largura,
                        8,
                        pai=chave,
                    )
                )
                deslocamento += 8
            for posicao, linha in enumerate(secao):
                self.celulas.append(
                    _vertice(
                        f"{chave}-l{numero}-{posicao}",
                        linha,
                        ESTILO_DE_LINHA_DE_CLASSE,
                        None,
                        deslocamento,
                        largura,
                        ALTURA_DA_LINHA,
                        pai=chave,
                    )
                )
                deslocamento += ALTURA_DA_LINHA
        return chave

    def seta(
        self,
        origem: str,
        destino: str,
        texto: str = "",
        estilo: str = "",
        pontos: list[tuple[int, int]] | None = None,
    ) -> str:
        chave = self.identificador("seta")
        base = (
            "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;jettySize=auto;"
            "orthogonalLoop=1;fontSize=11;labelBackgroundColor=#ffffff;"
            "endArrow=blockThin;endFill=1;strokeColor=#555555"
        )
        geometria = "".join(
            f'<mxPoint x="{x}" y="{y}" as="point"/>' for x, y in (pontos or [])
        )
        if geometria:
            geometria = f"<Array as='points'>{geometria}</Array>".replace("'", '"')
        self.celulas.append(
            f'<mxCell id="{chave}" value="{_texto(texto)}" '
            f'style="{base};{estilo}" edge="1" parent="1" '
            f'source="{origem}" target="{destino}">'
            f'<mxGeometry relative="1" as="geometry">{geometria}</mxGeometry></mxCell>'
        )
        return chave


def _texto(valor: str) -> str:
    return html.escape(valor, quote=True)


def _vertice(
    chave: str,
    texto: str,
    estilo: str,
    x: int | None,
    y: int,
    largura: int,
    altura: int,
    pai: str,
) -> str:
    posicao = f'x="{x}" ' if x is not None else ""
    return (
        f'<mxCell id="{chave}" value="{_texto(texto)}" style="{estilo}" '
        f'vertex="1" parent="{pai}">'
        f'<mxGeometry {posicao}y="{y}" width="{largura}" height="{altura}" as="geometry"/>'
        f"</mxCell>"
    )


def montar_arquitetura() -> Pagina:
    pagina = Pagina("Arquitetura")
    x = 40
    y = 40
    interno = TITULO_DA_FAIXA + 20

    faixa = pagina.faixa("Clientes", x, y, LARGURA_DA_FAIXA, 110)
    pesquisador = pagina.caixa(
        "Pesquisador\nCSV com identificador e sequência", "cliente", interno, 25, 320, 60, faixa
    )
    painel = pagina.caixa(
        "Painel Streamlit\nenvio, andamento e download", "cliente", interno + 380, 25, 320, 60, faixa
    )
    swagger = pagina.caixa(
        "Swagger / curl\n/docs da própria API", "cliente", interno + 760, 25, 320, 60, faixa
    )
    y += 150

    faixa_api = pagina.faixa("Entrada — FastAPI", x, y, LARGURA_DA_FAIXA, 150)
    api_envio = pagina.caixa(
        "POST /execucoes\nrecebe o CSV e responde 202", "entrada", interno, 20, 320, 50, faixa_api
    )
    api_andamento = pagina.caixa(
        "GET /execucoes/{id}\nandamento por tarefa", "entrada", interno + 380, 20, 320, 50, faixa_api
    )
    api_resultado = pagina.caixa(
        "GET /execucoes/{id}/resultado\nCSV de embeddings", "entrada", interno + 760, 20, 320, 50, faixa_api
    )
    api_workers = pagina.caixa(
        "GET /workers e GET /saude\ncarga e vitalidade", "entrada", interno, 85, 320, 50, faixa_api
    )
    api_ronda = pagina.caixa(
        "POST /manutencao/ronda\ndispara uma ronda do supervisor",
        "entrada",
        interno + 380,
        85,
        320,
        50,
        faixa_api,
    )
    y += 190

    faixa_app = pagina.faixa("Coordenação (um processo)", x, y, LARGURA_DA_FAIXA, 300)
    servico = pagina.caixa(
        "ServicoDeExecucoes\norquestra envio, andamento e saída",
        "aplicacao",
        interno,
        20,
        320,
        60,
        faixa_app,
    )
    leitor = pagina.caixa(
        "LeitorDeCsvDeSequencias\nvalidação em cadeia de responsabilidade",
        "aplicacao",
        interno + 380,
        20,
        320,
        60,
        faixa_app,
    )
    divisor = pagina.caixa(
        "DivisorDeExecucao\nStrategy: por quantidade ou por resíduos",
        "aplicacao",
        interno + 760,
        20,
        320,
        60,
        faixa_app,
    )
    despachante = pagina.caixa(
        "Despachante\nreserva a tarefa e publica a tentativa",
        "aplicacao",
        interno,
        110,
        320,
        60,
        faixa_app,
    )
    seletor = pagina.caixa(
        "SeletorDeWorker + estratégias\nmenor carga · rodízio · proporcional à memória",
        "aplicacao",
        interno + 380,
        110,
        320,
        60,
        faixa_app,
    )
    registro = pagina.caixa(
        "RegistroDeWorkers\nsinal de atividade e carga pendente",
        "aplicacao",
        interno + 760,
        110,
        320,
        60,
        faixa_app,
    )
    recebedor = pagina.caixa(
        "RecebedorDeRespostas\nbarreira de tentativa válida e reenvio",
        "aplicacao",
        interno,
        200,
        320,
        60,
        faixa_app,
    )
    supervisor = pagina.caixa(
        "SupervisorDeTarefas\nronda: inativa, reenvia, despacha, abandona",
        "aplicacao",
        interno + 380,
        200,
        320,
        60,
        faixa_app,
    )
    publicador = pagina.caixa(
        "PublicadorDeEventos\nObserver: log e trilha de auditoria",
        "aplicacao",
        interno + 760,
        200,
        320,
        60,
        faixa_app,
    )
    y += 340

    faixa_fila = pagina.faixa("Middleware — RabbitMQ", x, y, LARGURA_DA_FAIXA, 140)
    troca = pagina.caixa(
        "exchange peptiflow.tarefas\ntipo direct, durável",
        "middleware",
        interno,
        40,
        300,
        60,
        faixa_fila,
    )
    fila_b = pagina.caixa(
        "peptiflow.worker.worker-b\ndurável, prefetch 1",
        "middleware",
        interno + 350,
        10,
        300,
        50,
        faixa_fila,
    )
    fila_c = pagina.caixa(
        "peptiflow.worker.worker-c\ndurável, prefetch 1",
        "middleware",
        interno + 350,
        75,
        300,
        50,
        faixa_fila,
    )
    fila_respostas = pagina.caixa(
        "peptiflow.respostas\nresultados, falhas e sinais",
        "middleware",
        interno + 700,
        40,
        300,
        60,
        faixa_fila,
    )
    dlx = pagina.caixa(
        "*.descartadas\ndead letter por fila",
        "middleware",
        interno + 1050,
        40,
        280,
        60,
        faixa_fila,
    )
    y += 180

    faixa_worker = pagina.faixa("Workers em GPU", x, y, LARGURA_DA_FAIXA, 200)
    worker_b = pagina.caixa(
        "worker-b — RTX 5070 (12 GB)\nProcessadorDeTarefa (Template Method)",
        "worker",
        interno,
        20,
        420,
        60,
        faixa_worker,
    )
    extrator_b = pagina.caixa(
        "ExtratorEsm2\nesm2_t33_650M · média com máscara",
        "worker",
        interno,
        100,
        420,
        60,
        faixa_worker,
    )
    worker_c = pagina.caixa(
        "worker-c — RTX 4050 (6 GB)\nProcessadorDeTarefa (Template Method)",
        "worker",
        interno + 480,
        20,
        420,
        60,
        faixa_worker,
    )
    extrator_c = pagina.caixa(
        "ExtratorEsm2\nmesmo modelo, lote menor",
        "worker",
        interno + 480,
        100,
        420,
        60,
        faixa_worker,
    )
    sinal = pagina.caixa(
        "EmissorDeSinalDeAtividade\ncapacidade declarada a cada 10 s",
        "worker",
        interno + 960,
        60,
        370,
        60,
        faixa_worker,
    )
    y += 240

    faixa_estado = pagina.faixa("Estado e saída", x, y, LARGURA_DA_FAIXA, 130)
    banco = pagina.caixa(
        "PostgreSQL\nexecução, tarefa, tentativa, worker, embedding",
        "estado",
        interno,
        30,
        420,
        60,
        faixa_estado,
    )
    volume = pagina.caixa(
        "Volume /dados/peptiflow\nCSV de entrada e de saída",
        "estado",
        interno + 480,
        30,
        420,
        60,
        faixa_estado,
    )
    auditoria = pagina.caixa(
        "evento_de_auditoria\nciclo de vida de cada execução",
        "estado",
        interno + 960,
        30,
        370,
        60,
        faixa_estado,
    )

    pagina.seta(pesquisador, api_envio, "CSV")
    pagina.seta(painel, api_andamento, "HTTP")
    pagina.seta(swagger, api_workers, "HTTP")
    pagina.seta(api_envio, servico, "receber_envio")
    pagina.seta(api_andamento, servico, "consultar_andamento")
    pagina.seta(api_resultado, servico, "obter_resultado")
    pagina.seta(api_ronda, supervisor, "executar_ronda")
    pagina.seta(api_workers, registro, "listar_workers")
    pagina.seta(servico, leitor, "valida")
    pagina.seta(servico, divisor, "divide em lotes")
    pagina.seta(servico, despachante, "despacha")
    pagina.seta(despachante, seletor, "escolhe o worker")
    pagina.seta(seletor, registro, "lê carga e capacidade")
    pagina.seta(despachante, troca, "publica a tentativa")
    pagina.seta(supervisor, recebedor, "tentativa expirada")
    pagina.seta(recebedor, despachante, "reenvia")
    pagina.seta(troca, fila_b, "routing key = fila do worker")
    pagina.seta(troca, fila_c, "")
    pagina.seta(fila_b, worker_b, "tarefa")
    pagina.seta(fila_c, worker_c, "tarefa")
    pagina.seta(worker_b, extrator_b, "")
    pagina.seta(worker_c, extrator_c, "")
    pagina.seta(worker_b, fila_respostas, "resultado ou falha")
    pagina.seta(worker_c, fila_respostas, "resultado ou falha")
    pagina.seta(sinal, fila_respostas, "sinal de atividade")
    pagina.seta(fila_respostas, recebedor, "RoteadorDeRespostas")
    pagina.seta(fila_b, dlx, "mensagem recusada", "dashed=1")
    pagina.seta(recebedor, banco, "grava embeddings")
    pagina.seta(servico, volume, "CSV de saída")
    pagina.seta(publicador, auditoria, "evento")
    pagina.seta(despachante, banco, "reserva com compare-and-set")

    pagina.nota(
        "Tolerância a falhas (algoritmo do grupo)\n"
        "• sinal de atividade a cada 10 s; sem sinal por 45 s o worker é inativado\n"
        "• tentativa com identificador próprio: resultado de tentativa antiga é recusado\n"
        "• tempo limite de 180 s por tentativa, até 3 tentativas, depois falha registrada\n"
        "• reserva da tarefa por compare-and-set: a mesma tarefa não é despachada duas vezes\n\n"
        "Balanceamento de carga (algoritmo do grupo)\n"
        "• filtra por capacidade declarada (memória, lote, comprimento, versão do modelo)\n"
        "• ordena por carga pendente e desempata pela memória da GPU\n"
        "• estratégia trocável por variável de ambiente, sem reimplantar",
        x + LARGURA_DA_FAIXA + 40,
        40,
        430,
        320,
    )
    return pagina


def montar_classes() -> Pagina:
    pagina = Pagina("Classes")
    coluna = [40, 420, 800, 1180, 1560]
    topo = 60

    pagina.nota(
        "Domínio (sem dependência de infraestrutura)",
        coluna[0],
        topo - 50,
        320,
        36,
    )
    execucao = pagina.classe(
        "Execucao",
        "dominio",
        coluna[0],
        topo,
        340,
        [
            [
                "+ identificador: str",
                "+ identificador_do_solicitante: str",
                "+ situacao: SituacaoDaExecucao",
                "+ total_de_sequencias: int",
                "+ caminho_do_resultado: str | None",
            ],
            ["+ marcar_dividida()", "+ marcar_concluida(caminho)", "+ marcar_falha(motivo)"],
        ],
    )
    tarefa = pagina.classe(
        "Tarefa",
        "dominio",
        coluna[0],
        topo + 290,
        340,
        [
            [
                "+ identificador: str",
                "+ identificador_da_execucao: str",
                "+ indice: int",
                "+ sequencias: tuple[Sequencia, ...]",
                "+ situacao: SituacaoDaTarefa",
                "+ tentativas_realizadas: int",
                "+ identificador_da_tentativa_valida: str | None",
            ],
            [
                "+ exigencia(memoria_por_residuo_mb)",
                "+ aceita_resultado_da_tentativa(id) : bool",
                "+ registrar_despacho(tentativa, worker)",
            ],
        ],
    )
    tentativa = pagina.classe(
        "Tentativa",
        "dominio",
        coluna[0],
        topo + 620,
        340,
        [
            [
                "+ identificador: str",
                "+ identificador_da_tarefa: str",
                "+ numero: int",
                "+ identificador_do_worker: str",
                "+ situacao: SituacaoDaTentativa",
            ],
            ["+ expirou(limite, instante) : bool"],
        ],
    )
    sequencia = pagina.classe(
        "Sequencia",
        "dominio",
        coluna[0],
        topo + 830,
        340,
        [["+ identificador_externo: str", "+ residuos: str"], ["+ comprimento : int"]],
    )
    worker = pagina.classe(
        "WorkerRegistrado",
        "dominio",
        coluna[1],
        topo,
        340,
        [
            [
                "+ identificador: str",
                "+ nome_da_fila: str",
                "+ situacao: SituacaoDoWorker",
                "+ capacidade: CapacidadeDoWorker",
                "+ tarefas_pendentes: int",
                "+ ultimo_sinal_de_atividade: datetime",
            ],
            ["+ esta_vivo(limite, instante) : bool"],
        ],
    )
    capacidade = pagina.classe(
        "CapacidadeDoWorker",
        "dominio",
        coluna[1],
        topo + 290,
        340,
        [
            [
                "+ memoria_gpu_mb: int",
                "+ tamanho_maximo_do_lote: int",
                "+ comprimento_maximo_da_sequencia: int",
                "+ versoes_do_modelo: tuple[str, ...]",
            ],
            ["+ atende(exigencia) : bool"],
        ],
    )
    exigencia = pagina.classe(
        "ExigenciaDaTarefa",
        "dominio",
        coluna[1],
        topo + 500,
        340,
        [
            [
                "+ quantidade_de_sequencias: int",
                "+ maior_comprimento: int",
                "+ memoria_gpu_estimada_mb: int",
                "+ versao_do_modelo: str",
            ],
            [],
        ],
    )
    resultado = pagina.classe(
        "ResultadoDaTarefa",
        "dominio",
        coluna[1],
        topo + 680,
        340,
        [
            [
                "+ identificador_da_tarefa: str",
                "+ identificador_da_tentativa: str",
                "+ identificador_do_worker: str",
                "+ embeddings: tuple[Embedding, ...]",
                "+ dispositivo: str",
            ],
            [],
        ],
    )
    embedding = pagina.classe(
        "Embedding",
        "dominio",
        coluna[1],
        topo + 890,
        340,
        [["+ identificador_externo: str", "+ vetor: tuple[float, ...]"], []],
    )

    pagina.nota("Aplicação (casos de uso)", coluna[2], topo - 50, 320, 36)
    servico = pagina.classe(
        "ServicoDeExecucoes",
        "aplicacao",
        coluna[2],
        topo,
        340,
        [
            ["- leitor_de_csv", "- divisor", "- despachante", "- montador_de_saida"],
            [
                "+ receber_envio(solicitante, nome, conteudo)",
                "+ consultar_andamento(id) : Andamento",
                "+ listar_execucoes(solicitante)",
                "+ obter_resultado(id) : tuple[str, bytes]",
            ],
        ],
    )
    despachante = pagina.classe(
        "Despachante",
        "aplicacao",
        coluna[2],
        topo + 250,
        340,
        [
            ["- seletor_de_worker", "- barramento", "- memoria_por_residuo_mb"],
            [
                "+ despachar(tarefa, workers_a_evitar)",
                "+ despachar_pendentes(limite)",
            ],
        ],
    )
    recebedor = pagina.classe(
        "RecebedorDeRespostas",
        "aplicacao",
        coluna[2],
        topo + 450,
        340,
        [
            ["- tentativas_maximas: int"],
            [
                "+ tratar_resultado(resultado)",
                "+ tratar_falha(falha)",
                "+ reenviar_por_tempo_limite(tentativa)",
                "+ abandonar_sem_worker_compativel(tarefa)",
            ],
        ],
    )
    supervisor = pagina.classe(
        "SupervisorDeTarefas",
        "aplicacao",
        coluna[2],
        topo + 680,
        340,
        [
            ["- tempo_limite_da_tarefa_em_segundos: int", "- tempo_limite_sem_worker_em_segundos: int"],
            ["+ executar_ronda() : RelatorioDaRonda"],
        ],
    )
    registro = pagina.classe(
        "RegistroDeWorkers",
        "aplicacao",
        coluna[2],
        topo + 840,
        340,
        [
            ["- limite_sem_sinal_em_segundos: int"],
            [
                "+ tratar_sinal_de_atividade(sinal)",
                "+ listar_workers()",
                "+ marcar_inativos() : list[str]",
            ],
        ],
    )

    pagina.nota("Balanceamento — Strategy (código do grupo)", coluna[3], topo - 50, 320, 36)
    seletor = pagina.classe(
        "SeletorDeWorker",
        "aplicacao",
        coluna[3],
        topo,
        340,
        [
            ["- estrategia: EstrategiaDeBalanceamento", "- limite_sem_sinal_em_segundos: int"],
            ["+ selecionar(workers, exigencia, evitar)"],
        ],
    )
    estrategia = pagina.classe(
        "«interface»\nEstrategiaDeBalanceamento",
        "aplicacao",
        coluna[3],
        topo + 180,
        340,
        [["+ nome: str"], ["+ escolher(candidatos, exigencia)"]],
    )
    menor = pagina.classe(
        "MenorCargaPendente",
        "aplicacao",
        coluna[3],
        topo + 320,
        340,
        [[], ["+ escolher(...) : menor carga, desempate pela GPU"]],
    )
    rodizio = pagina.classe(
        "RodizioCircular",
        "aplicacao",
        coluna[3],
        topo + 420,
        340,
        [[], ["+ escolher(...) : próximo depois do último"]],
    )
    proporcional = pagina.classe(
        "ProporcionalAMemoria",
        "aplicacao",
        coluna[3],
        topo + 520,
        340,
        [[], ["+ escolher(...) : menor carga por GB de GPU"]],
    )
    divisor = pagina.classe(
        "«interface»\nEstrategiaDeDivisao",
        "aplicacao",
        coluna[3],
        topo + 640,
        340,
        [[], ["+ agrupar(sequencias) : list[list[Sequencia]]"]],
    )
    por_quantidade = pagina.classe(
        "DivisaoPorQuantidade",
        "aplicacao",
        coluna[3],
        topo + 740,
        340,
        [["- tamanho_do_lote: int"], []],
    )
    por_residuos = pagina.classe(
        "DivisaoPorResiduos",
        "aplicacao",
        coluna[3],
        topo + 840,
        340,
        [["- residuos_por_lote: int", "- tamanho_maximo_do_lote: int"], []],
    )

    pagina.nota("Portas e adaptadores", coluna[4], topo - 50, 320, 36)
    barramento = pagina.classe(
        "«Protocol»\nBarramentoDeMensagens",
        "entrada",
        coluna[4],
        topo,
        340,
        [
            [],
            [
                "+ declarar_fila_de_worker(nome)",
                "+ publicar_tarefa(fila, mensagem)",
                "+ publicar_resultado(mensagem)",
                "+ consumir_respostas(tratador)",
            ],
        ],
    )
    rabbit = pagina.classe(
        "BarramentoRabbitMq",
        "middleware",
        coluna[4],
        topo + 220,
        340,
        [["- pika, conexão, canal"], ["exchange direct, DLX, ack manual"]],
    )
    memoria = pagina.classe(
        "BarramentoEmMemoria",
        "middleware",
        coluna[4],
        topo + 340,
        340,
        [[], ["usado pelos 80 testes, sem broker"]],
    )
    repositorios = pagina.classe(
        "«Protocol»\nRepositorioDeTarefas",
        "entrada",
        coluna[4],
        topo + 440,
        340,
        [
            [],
            [
                "+ salvar(tarefa)",
                "+ obter(id) : Tarefa",
                "+ reservar_para_despacho(id) : bool",
                "+ listar_pendentes(limite)",
            ],
        ],
    )
    postgres = pagina.classe(
        "RepositorioDeTarefasPostgres",
        "estado",
        coluna[4],
        topo + 660,
        340,
        [["- fabrica: FabricaDeConexoes"], ["UPDATE ... WHERE situacao = 'pendente'"]],
    )
    extrator = pagina.classe(
        "«Protocol»\nExtratorDeEmbeddings",
        "entrada",
        coluna[4],
        topo + 780,
        340,
        [[], ["+ extrair(sequencias) : list[Embedding]"]],
    )
    esm2 = pagina.classe(
        "ExtratorEsm2 / ExtratorSimulado",
        "worker",
        coluna[4],
        topo + 880,
        340,
        [[], ["transformers + torch, ou vetor determinístico"]],
    )

    realizacao = "endArrow=block;endFill=0;endSize=12;dashed=1"
    composicao = "endArrow=diamondThin;endFill=1;endSize=12"
    associacao = "endArrow=open;endFill=0;endSize=10"

    pagina.seta(execucao, tarefa, "1 : n", composicao)
    pagina.seta(tarefa, sequencia, "1 : n", composicao)
    pagina.seta(tarefa, tentativa, "1 : n", composicao)
    pagina.seta(tarefa, exigencia, "produz", associacao)
    pagina.seta(worker, capacidade, "1 : 1", composicao)
    pagina.seta(capacidade, exigencia, "atende", associacao)
    pagina.seta(resultado, embedding, "1 : n", composicao)
    pagina.seta(servico, despachante, "usa", associacao)
    pagina.seta(despachante, seletor, "usa", associacao)
    pagina.seta(recebedor, despachante, "reenvia por", associacao)
    pagina.seta(supervisor, recebedor, "usa", associacao)
    pagina.seta(supervisor, registro, "usa", associacao)
    pagina.seta(seletor, estrategia, "usa", associacao)
    pagina.seta(menor, estrategia, "", realizacao)
    pagina.seta(rodizio, estrategia, "", realizacao)
    pagina.seta(proporcional, estrategia, "", realizacao)
    pagina.seta(por_quantidade, divisor, "", realizacao)
    pagina.seta(por_residuos, divisor, "", realizacao)
    pagina.seta(rabbit, barramento, "", realizacao)
    pagina.seta(memoria, barramento, "", realizacao)
    pagina.seta(postgres, repositorios, "", realizacao)
    pagina.seta(esm2, extrator, "", realizacao)
    pagina.seta(despachante, barramento, "publica por", associacao)
    pagina.seta(recebedor, repositorios, "grava por", associacao)
    pagina.seta(resultado, recebedor, "entra em", associacao)
    pagina.seta(tentativa, resultado, "fecha", associacao)
    return pagina


def montar_der() -> Pagina:
    pagina = Pagina("DER")

    def tabela(nome: str, x: int, y: int, colunas: list[str], chave: str) -> str:
        return pagina.classe(nome, "estado", x, y, 360, [colunas], chave=chave)

    execucao = tabela(
        "execucao",
        40,
        60,
        [
            "PK  id                     uuid",
            "      identificador_do_solicitante  text",
            "      nome_do_arquivo        text",
            "      situacao               text",
            "      total_de_sequencias    int",
            "      caminho_do_resultado   text NULL",
            "      criada_em              timestamptz",
            "      atualizada_em          timestamptz",
        ],
        "t-execucao",
    )
    sequencia = tabela(
        "sequencia",
        40,
        400,
        [
            "PK  id                     uuid",
            "FK  execucao_id            uuid",
            "      identificador_externo  text",
            "      residuos               text",
            "      comprimento            int",
            "UQ  (execucao_id, identificador_externo)",
        ],
        "t-sequencia",
    )
    tarefa = tabela(
        "tarefa",
        480,
        60,
        [
            "PK  id                     uuid",
            "FK  execucao_id            uuid",
            "      indice                 int",
            "      situacao               text",
            "      tentativas_realizadas  int",
            "      id_tentativa_valida    uuid NULL",
            "      worker_id              text NULL",
            "      versao_do_modelo       text",
            "UQ  (execucao_id, indice)",
        ],
        "t-tarefa",
    )
    tarefa_sequencia = tabela(
        "tarefa_sequencia",
        480,
        430,
        [
            "PK FK  tarefa_id            uuid",
            "PK FK  sequencia_id         uuid",
            "         posicao              int",
        ],
        "t-tarefa-sequencia",
    )
    tentativa = tabela(
        "tentativa",
        920,
        60,
        [
            "PK  id                     uuid",
            "FK  tarefa_id              uuid",
            "FK  worker_id              text",
            "      numero                 int",
            "      situacao               text",
            "      despachada_em          timestamptz",
            "      encerrada_em           timestamptz NULL",
            "      mensagem_de_erro       text NULL",
            "UQ  (tarefa_id, numero)",
        ],
        "t-tentativa",
    )
    worker = tabela(
        "worker",
        920,
        430,
        [
            "PK  id                     text",
            "      nome_da_fila           text",
            "      situacao               text",
            "      memoria_gpu_mb         int",
            "      tamanho_maximo_do_lote int",
            "      comprimento_maximo     int",
            "      versoes_do_modelo      text[]",
            "      tarefas_pendentes      int",
            "      ultimo_sinal           timestamptz",
        ],
        "t-worker",
    )
    embedding = tabela(
        "embedding",
        1360,
        60,
        [
            "PK  id                     uuid",
            "FK  execucao_id            uuid",
            "FK  tarefa_id              uuid",
            "FK  sequencia_id           uuid",
            "      identificador_externo  text",
            "      vetor                  float8[]",
            "      versao_do_modelo       text",
            "      dispositivo            text",
            "UQ  (execucao_id, identificador_externo)",
        ],
        "t-embedding",
    )
    auditoria = tabela(
        "evento_de_auditoria",
        1360,
        430,
        [
            "PK  id                     bigserial",
            "      execucao_id            uuid NULL",
            "      tipo                   text",
            "      detalhes               jsonb",
            "      registrado_em          timestamptz",
        ],
        "t-auditoria",
    )

    um_para_muitos = "endArrow=ERmany;startArrow=ERone;endFill=0;startFill=0"
    pagina.seta(execucao, sequencia, "1 : N", um_para_muitos)
    pagina.seta(execucao, tarefa, "1 : N", um_para_muitos)
    pagina.seta(tarefa, tarefa_sequencia, "1 : N", um_para_muitos)
    pagina.seta(sequencia, tarefa_sequencia, "1 : N", um_para_muitos)
    pagina.seta(tarefa, tentativa, "1 : N", um_para_muitos)
    pagina.seta(worker, tentativa, "1 : N", um_para_muitos)
    pagina.seta(tarefa, embedding, "1 : N", um_para_muitos)
    pagina.seta(execucao, embedding, "1 : N", um_para_muitos)
    pagina.seta(sequencia, embedding, "1 : 1", "endArrow=ERone;startArrow=ERone;endFill=0;startFill=0")
    pagina.seta(execucao, auditoria, "1 : N", um_para_muitos)

    pagina.nota(
        "A tabela tarefa_sequencia existe porque o divisor é trocável: a mesma\n"
        "sequência pode cair em lotes diferentes entre duas execuções, e a\n"
        "posição dentro do lote precisa ser guardada para remontar o CSV.\n\n"
        "id_tentativa_valida é a barreira contra resposta antiga: só o\n"
        "resultado da tentativa vigente é aceito.\n\n"
        "A chave única (execucao_id, identificador_externo) em embedding é o\n"
        "que torna a gravação idempotente: um reenvio que chega duas vezes\n"
        "não duplica vetor.",
        40,
        740,
        700,
        240,
    )
    return pagina


def montar_recuperacao() -> Pagina:
    pagina = Pagina("Sequência da recuperação")
    atores = [
        ("Pesquisador", "cliente"),
        ("API", "entrada"),
        ("Coordenador", "aplicacao"),
        ("RabbitMQ", "middleware"),
        ("worker-b (cai)", "worker"),
        ("worker-c (vivo)", "worker"),
        ("PostgreSQL", "estado"),
    ]
    largura = 200
    espaco = 250
    cabecas = []
    for numero, (nome, cor) in enumerate(atores):
        x = 60 + numero * espaco
        cabeca = pagina.caixa(nome, cor, x, 40, largura, 50)
        cabecas.append((cabeca, x + largura // 2))
        pagina.celulas.append(
            f'<mxCell id="linha-{numero}" style="endArrow=none;dashed=1;html=1;'
            f'strokeColor=#9e9e9e" edge="1" parent="1">'
            f'<mxGeometry relative="1" as="geometry">'
            f'<mxPoint x="{x + largura // 2}" y="90" as="sourcePoint"/>'
            f'<mxPoint x="{x + largura // 2}" y="{ALTURA_DAS_LINHAS_DE_VIDA}" as="targetPoint"/>'
            f"</mxGeometry></mxCell>"
        )

    passos = [
        (0, 1, "envia CSV com 200 sequências"),
        (1, 2, "receber_envio: valida, divide em 7 lotes"),
        (2, 6, "grava execução, tarefas e sequências"),
        (2, 2, "SeletorDeWorker: menor carga pendente"),
        (2, 6, "reserva a tarefa (compare-and-set)"),
        (2, 3, "publica tentativa 1 na fila do worker-b"),
        (3, 4, "entrega a tarefa 3"),
        (4, 4, "processa o lote na RTX 5070"),
        (4, 3, "último sinal de atividade"),
        (4, 4, "✗ pod morre no meio do lote"),
        (2, 2, "ronda do supervisor a cada 15 s"),
        (2, 6, "worker-b sem sinal há 45 s → inativo"),
        (2, 2, "tentativa 1 passou de 180 s → expirada"),
        (2, 6, "libera a carga do worker-b"),
        (2, 2, "nova tentativa 2, evitando o worker-b"),
        (2, 3, "publica tentativa 2 na fila do worker-c"),
        (3, 5, "entrega a mesma tarefa 3"),
        (5, 5, "processa o lote na RTX 4050"),
        (5, 3, "resultado da tentativa 2"),
        (3, 2, "RoteadorDeRespostas entrega o resultado"),
        (2, 2, "tentativa válida? sim → aceita"),
        (2, 6, "grava embeddings (idempotente)"),
        (4, 3, "resultado atrasado da tentativa 1"),
        (2, 2, "tentativa válida? não → descarta"),
        (2, 6, "monta o CSV e conclui a execução"),
        (1, 0, "GET /resultado devolve 200 vetores"),
    ]
    y = 130
    for origem, destino, texto in passos:
        x_origem = cabecas[origem][1]
        x_destino = cabecas[destino][1]
        if origem == destino:
            pagina.celulas.append(
                f'<mxCell id="auto-{y}" value="{_texto(texto)}" '
                f'style="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;fontSize=11;'
                f"labelBackgroundColor=#ffffff;endArrow=blockThin;endFill=1;"
                f'strokeColor=#555555;align=left;verticalAlign=bottom" edge="1" parent="1">'
                f'<mxGeometry relative="1" as="geometry">'
                f'<mxPoint x="{x_origem}" y="{y}" as="sourcePoint"/>'
                f'<mxPoint x="{x_origem}" y="{y + 30}" as="targetPoint"/>'
                f'<Array as="points"><mxPoint x="{x_origem + 70}" y="{y}"/>'
                f'<mxPoint x="{x_origem + 70}" y="{y + 30}"/></Array>'
                f"</mxGeometry></mxCell>"
            )
            y += 44
            continue
        pagina.celulas.append(
            f'<mxCell id="passo-{y}" value="{_texto(texto)}" '
            f'style="endArrow=blockThin;endFill=1;html=1;fontSize=11;'
            f'labelBackgroundColor=#ffffff;strokeColor=#555555;verticalAlign=bottom" '
            f'edge="1" parent="1">'
            f'<mxGeometry relative="1" as="geometry">'
            f'<mxPoint x="{x_origem}" y="{y}" as="sourcePoint"/>'
            f'<mxPoint x="{x_destino}" y="{y}" as="targetPoint"/>'
            f"</mxGeometry></mxCell>"
        )
        y += 40
    return pagina


def montar_arquivo(paginas: list[Pagina]) -> str:
    partes = ['<mxfile host="app.diagrams.net" type="device" compressed="false">']
    for numero, pagina in enumerate(paginas, start=1):
        partes.append(
            f'<diagram id="pagina-{numero}" name="{_texto(pagina.nome)}">'
            '<mxGraphModel dx="2000" dy="1400" grid="1" gridSize="10" guides="1" '
            'tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" '
            'pageWidth="1654" pageHeight="1169" math="0" shadow="0">'
            '<root><mxCell id="0"/><mxCell id="1" parent="0"/>'
        )
        partes.extend(pagina.celulas)
        partes.append("</root></mxGraphModel></diagram>")
    partes.append("</mxfile>")
    return "".join(partes)


def principal() -> None:
    paginas = [montar_arquitetura(), montar_classes(), montar_der(), montar_recuperacao()]
    conteudo = montar_arquivo(paginas)
    ElementTree.fromstring(conteudo)
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    SAIDA.write_text(conteudo, encoding="utf-8")
    print(f"{SAIDA.relative_to(RAIZ)} com {len(paginas)} abas:")
    for pagina in paginas:
        print(f"  {pagina.nome}: {len(pagina.celulas)} elementos")


if __name__ == "__main__":
    principal()
