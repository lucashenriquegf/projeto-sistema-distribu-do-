# PeptiFlow

Plataforma distribuída para extração de embeddings de peptídeos com ESM-2 em GPU.
O solicitante envia um CSV com identificador e sequência, o coordenador divide o
arquivo em lotes, distribui os lotes entre as máquinas com GPU e devolve um
arquivo com um vetor por sequência.

Trabalho final de Sistemas Distribuídos. Os embeddings apoiam comparações e
análises posteriores; eles **não** comprovam atividade biológica.

## Requisitos obrigatórios da atividade

| Requisito | Onde está |
| --- | --- |
| Middleware de comunicação | RabbitMQ, uma fila durável por worker mais a fila de respostas: `src/peptiflow/infraestrutura/mensageria/barramento_rabbitmq.py`. Justificativa em `docs/proposta-de-solucao.md`. |
| VIM | K3s, em `infra/k3s/`. Docker Compose em `docker-compose.yml` serve ao desenvolvimento. |
| Algoritmo de tolerância a falhas (do grupo) | Sinal de atividade, tempo limite por tentativa, reenvio com nova tentativa e descarte de resposta antiga: `src/peptiflow/aplicacao/supervisor.py`, `recebedor_de_respostas.py`, `registro_de_workers.py`. |
| Algoritmo de balanceamento de carga (do grupo) | Worker compatível com menos tarefas pendentes: `src/peptiflow/aplicacao/balanceamento.py`. |

Os recursos nativos do K3s (probes, reinício de pod, PodDisruptionBudget) ficam
como complemento. A decisão de para onde cada tarefa vai e o que fazer quando
uma falha é do nosso código, não do orquestrador.

## Arquitetura em uma frase

A máquina A roda painel, API, coordenador, PostgreSQL e RabbitMQ sem GPU; as
máquinas B e C rodam um worker cada, com sua própria cópia do ESM-2 na GPU.

Diagramas em `diagramas/peptiflow.drawio`, um arquivo com quatro abas:

- **Arquitetura**: implantação e caminho das mensagens, em faixas por camada.
- **Classes**: classes, portas e padrões de projeto, em colunas por pacote.
- **DER**: modelo de dados no PostgreSQL, com chaves e cardinalidades.
- **Sequência da recuperação**: queda de worker, reenvio e descarte da resposta atrasada.

Abra em [app.diagrams.net](https://app.diagrams.net) (Arquivo > Abrir) ou na
extensão Draw.io Integration do VS Code, e exporte de lá para PNG, SVG ou PDF.
O arquivo é XML e é gerado por `python scripts/gerar_diagramas.py`, que calcula a
posição de cada caixa; edições à mão no draw.io são sobrescritas por ele. As
versões em Mermaid ficam em `diagramas/mermaid/`, para embutir em Markdown.

## Como rodar

### 1. Demonstração em um processo (sem GPU, banco ou fila)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements/base.txt
python3 scripts/demonstracao_local.py
```

Mostra envio, divisão, distribuição entre dois workers, queda de um worker,
reenvio, descarte da resposta atrasada e o arquivo final. Usa o extrator
simulado, então não precisa de GPU, banco nem fila.

### 2. Ambiente completo com Docker Compose (sem GPU)

```bash
docker compose up --build
```

Se você já subiu o Compose antes desta versão, apague os volumes antigos uma vez
com `docker compose down -v`: o volume de saída criado pelas versões anteriores
pertence ao root, e a API e o coordenador rodam sem privilégios.

- API e documentação: http://localhost:8000/docs
- Painel: http://localhost:8501
- RabbitMQ: http://localhost:15672 (peptiflow / peptiflow)

Os dois workers sobem com `PEPTIFLOW_TIPO_EXTRATOR=simulado`. Para usar o ESM-2
de verdade, troque para `esm2` e use a imagem do worker com CUDA.

O lote padrão é de 16 sequências (`PEPTIFLOW_TAMANHO_LOTE`), o máximo aceito
pelo `worker-c`. Com lotes maiores, só o `worker-b` recebe trabalho.

### 3. Implantação no K3s com as duas GPUs

Pré-requisitos nas máquinas B e C: driver NVIDIA 570 ou mais novo (a imagem do
worker usa PyTorch 2.7 com CUDA 12.8, necessário para a RTX 5070), NVIDIA
Container Toolkit e o device plugin do Kubernetes, que cria a `RuntimeClass`
`nvidia`. A máquina A precisa de acesso por `ssh` às máquinas B e C.

```bash
# rotule os nós uma vez
kubectl label node <no-coordenador> peptiflow/funcao=coordenador --overwrite
kubectl label node <no-rtx5070>     peptiflow/gpu=rtx5070 --overwrite
kubectl label node <no-rtx4050>     peptiflow/gpu=rtx4050 --overwrite

# rode na máquina A
NOS_WORKERS="usuario@maquina-b usuario@maquina-c" scripts/implantar_k3s.sh 1.0.0
```

O script constrói as quatro imagens, importa as da máquina A no containerd local,
envia a imagem do worker por `scp` para cada endereço de `NOS_WORKERS` e a importa
lá, aplica os manifests com a versão pedida e espera todos os deployments e os
dois workers aparecerem vivos na API. Um `initContainer` em cada worker ajusta o
dono da pasta do cache do modelo (`/var/lib/peptiflow/modelos`) antes de o worker
subir sem privilégios. Depois:

- API: `http://<ip-do-no>:30800/docs`
- Painel: `http://<ip-do-no>:30851`

Antes de ir para produção, troque os valores do Secret em `infra/k3s/00-base.yaml`.

## Testes

```bash
pip install -r requirements/desenvolvimento.txt
python3 -m pytest          # 87 testes, sem rede, banco, fila ou GPU
```

A suíte cobre balanceamento, recuperação de worker, respostas antigas,
duplicadas e incompletas, validação de CSV, contrato de mensagens, o fluxo
completo em memória e a API. Os 8 testes da API são ignorados onde o FastAPI não
está instalado; com `pip install -r requirements/desenvolvimento.txt` eles rodam.

### Carga e injeção de falha

```bash
python3 scripts/gerar_csv.py --quantidade 500 --saida dados_exemplo/lote.csv
PEPTIFLOW_CARGA_ARQUIVO=dados_exemplo/lote.csv \
  locust -f scripts/carga_locust.py --host http://localhost:8000 \
  --headless --users 4 --spawn-rate 1 --run-time 10m --html relatorios/carga.html
scripts/injetar_falha.sh k3s queda-do-worker-b   # Chaos Mesh mata o pod no meio do lote
scripts/comparar_gpus.sh dados_exemplo/lote.csv   # uma GPU contra duas, mesmos dados
```

## API

| Método | Rota | Para quê |
| --- | --- | --- |
| POST | `/execucoes` | Envia o CSV e recebe o identificador da execução. |
| GET | `/execucoes` | Lista as execuções do solicitante (cabeçalho `X-Solicitante`, só agrupa a listagem). |
| GET | `/execucoes/{id}` | Andamento da execução e situação de cada tarefa. |
| GET | `/execucoes/{id}/resultado` | Baixa o CSV de embeddings. |
| GET | `/workers` | Workers conhecidos, carga pendente e último sinal. |
| POST | `/manutencao/ronda` | Dispara uma ronda do supervisor, usada na demonstração. |
| GET | `/saude` | Situação, versão do protocolo e workers vivos. |

Formato do CSV de entrada:

```csv
identificador,sequencia
pep-0001,GIGKFLHSAKKFGKAFVGEIMNS
pep-0002,KWKLFKKIEKVGQNIRDGIIKAGPAVAVVGQATQIAK
```

## Estrutura

```
src/peptiflow/
  dominio/          entidades, situações e portas (sem dependência externa)
  aplicacao/        casos de uso e os dois algoritmos do grupo
  infraestrutura/   RabbitMQ, PostgreSQL, arquivos, auditoria
  extracao/         ESM-2, extrator simulado e processador de tarefa
  api/              FastAPI
  coordenador/      processo do supervisor e das respostas
  worker/           processo que ocupa a GPU
  painel/           Streamlit
  montagem.py       raiz de composição: liga portas e adaptadores
```

`dominio` e `aplicacao` não importam `pika`, `psycopg`, `torch`, `fastapi` nem
`streamlit`. É por isso que a suíte roda sem infraestrutura e que trocar
RabbitMQ ou PostgreSQL não mexe em regra de negócio.

## Padrões de projeto usados

| Padrão | Onde | Por quê neste projeto |
| --- | --- | --- |
| Ports and Adapters | `dominio/contratos.py` + `infraestrutura/` | Permite rodar o fluxo inteiro em memória e trocar middleware e banco. |
| Strategy | `aplicacao/balanceamento.py`, `divisor_de_lotes.py` | Comparar políticas de distribuição e de corte de lote nos testes de desempenho. |
| Factory Method | `balanceamento.criar_estrategia`, `extracao/fabrica.py` | Escolher estratégia e modelo por variável de ambiente. |
| Chain of Responsibility | `aplicacao/validacao.py` | Acrescentar regra de validação sem reescrever a leitura do CSV. |
| Template Method | `extracao/processador_de_tarefas.py` | Fixar o esqueleto interpretar, extrair, medir e responder no worker. |
| Observer | `dominio/eventos.py` + `infraestrutura/observabilidade/` | Log e trilha de auditoria sem poluir os casos de uso. |
| Repository | `infraestrutura/persistencia/` | Mesmos casos de uso contra PostgreSQL e contra memória. |
| Fencing token | `Tarefa.identificador_da_tentativa_valida` | Impede que resposta de tentativa antiga ou repetida conte duas vezes. |

## Bibliotecas e código do grupo

Onde existe biblioteca madura, é ela que resolve o problema:

| Problema | Biblioteca |
| --- | --- |
| Transporte das mensagens, fila durável, dead letter | RabbitMQ via `pika` |
| Contrato das mensagens entre coordenador e workers | `pydantic` |
| Leitura e validação da configuração | `pydantic-settings` |
| Repetição ao conectar no broker e no banco | `tenacity` |
| Pool de conexões e transação | `psycopg[pool]` |
| API, validação de entrada e documentação | `fastapi` + `uvicorn` |
| Painel | `streamlit` + `pandas` |
| Inferência do ESM-2 | `transformers` + `torch` |
| Teste de carga com percentis e relatório | `locust` |
| Injeção de falha no cluster | Chaos Mesh |
| Orquestração, reinício de pod, escala | K3s |

O código do grupo fica no balanceamento de carga (`aplicacao/balanceamento.py`) e
na tolerância a falhas (`aplicacao/supervisor.py`,
`aplicacao/recebedor_de_respostas.py`), porque a atividade exige que esses dois
algoritmos sejam implementados pelo grupo, e porque nenhum balanceador pronto
conhece memória de GPU, tamanho de lote ou versão do modelo. A tabela completa,
com o que foi refeito para usar biblioteca, está na seção 4 de
`docs/relatorio-tecnico.md`.

## Documentos

- `docs/proposta-de-solucao.md`: problema, arquitetura, middleware, VIM e algoritmos.
- `docs/relatorio-tecnico.md`: decisões de projeto e resultados dos testes.
- `docs/roteiro-da-demonstracao.md`: passo a passo da demonstração ao vivo.
- `docs/divisao-das-atividades.md`: responsabilidade de cada integrante.

## Limites desta versão

Sem geração de peptídeos, sem treinamento, sem gêmeo digital e sem integração
com o Antifungipept. Não há autenticação: o cabeçalho
`X-Solicitante` só separa a listagem de `GET /execucoes`. Quem conhece o
identificador de uma execução consegue consultar o andamento e baixar o
resultado, então ele não é controle de acesso. A recuperação cobre
falha de worker; os serviços centrais (API, coordenador, banco e fila) rodam sem
réplica.
