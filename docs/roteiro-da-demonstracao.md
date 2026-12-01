# Roteiro da demonstração ao vivo

Tempo alvo: 12 a 15 minutos de demonstração, com os pontos de arguição marcados.

## Antes de começar

```bash
# na máquina A, uma vez (envia a imagem do worker por scp para B e C)
NOS_WORKERS="usuario@maquina-b usuario@maquina-c" scripts/implantar_k3s.sh 1.0.0
kubectl -n peptiflow get pods -o wide        # confirme um worker em cada GPU

# dados da demonstração, já gerados
python3 scripts/gerar_csv.py --quantidade 500 --saida dados_exemplo/lote.csv
python3 scripts/gerar_csv.py --quantidade 40  --prefixo demo --saida dados_exemplo/pequeno.csv
```

Abra em abas: painel (`:30851`), documentação da API (`:30800/docs`), painel do
RabbitMQ (`:15672`) e dois terminais, um com
`kubectl -n peptiflow get pods -w` e outro com
`kubectl -n peptiflow logs -f deployment/coordenador`.

Plano B, se a rede ou as GPUs falharem no dia: `python3 scripts/demonstracao_local.py`
mostra o mesmo fluxo, inclusive a recuperação, em um processo só.

## 1. Primeiro envio ponta a ponta (2 min)

No painel, envie `dados_exemplo/pequeno.csv`. Mostre o identificador da execução,
a barra de progresso e a lista de tarefas com o worker de cada uma. Baixe o CSV
de embeddings e abra a primeira linha.

**Diga**: o CSV entra, o coordenador divide em lotes, cada lote vira uma tarefa
com tentativa própria, os workers calculam na GPU e o coordenador reúne o arquivo.

## 2. Balanceamento de carga (3 min)

Envie `dados_exemplo/lote.csv` e, enquanto roda, abra `GET /workers`.

**Mostre**: `tarefas_pendentes` diferente entre os dois workers, e a coluna de
worker na lista de tarefas alternando.

**Diga**: a escolha é "worker compatível com menos tarefas pendentes". No painel
do RabbitMQ, mostre que existem duas filas de worker, uma para cada máquina, e
que o broker não está distribuindo nada: quem decide é o coordenador.

**Para a arguição**: por que não uma fila única com dois consumidores? Porque aí o
balanceamento seria do RabbitMQ, e a GPU de 6 GB receberia lotes que não cabem
nela. A compatibilidade é verificada antes da carga.

## 3. Lote que não cabe na GPU menor (1 min)

Envie um CSV com sequências longas e lote grande. O padrão é 16, que cabe nas
duas placas; para esta etapa, ajuste `PEPTIFLOW_TAMANHO_LOTE` para 32 e use
sequências de 200 resíduos, depois volte para 16.

**Mostre**: todas as tarefas foram para o worker de 12 GB.

**Diga**: a estimativa de memória do lote reprovou o worker de 6 GB antes de
tentar, em vez de descobrir com um erro de CUDA.

## 4. Vários solicitantes ao mesmo tempo (2 min)

```bash
PEPTIFLOW_CARGA_ARQUIVO=dados_exemplo/lote.csv \
  locust -f scripts/carga_locust.py --host http://localhost:8000 \
  --users 4 --spawn-rate 1
```

**Mostre**: a tela do Locust em http://localhost:8089 com requisições por
segundo, mediana e p95 por rota, e as tarefas por worker impressas ao parar; no
painel, cada solicitante vendo somente as suas execuções.

**Diga**: cada envio mantém identificador, progresso e arquivo próprios; as GPUs
são compartilhadas entre os solicitantes, tarefa por tarefa.

## 5. Recuperação depois da queda de um worker (4 min)

Comece um envio grande e, com ele em andamento, derrube um worker:

```bash
PEPTIFLOW_CARGA_ARQUIVO=dados_exemplo/lote.csv \
  locust -f scripts/carga_locust.py --host http://localhost:8000 \
  --headless --users 1 --spawn-rate 1 --run-time 10m &
scripts/injetar_falha.sh k3s queda-do-worker-b
```

**Mostre, na ordem**:

1. No log do coordenador: o worker marcado inativo depois do limite sem sinal.
2. `inativados=1` e `reenviadas=N` na linha da ronda do supervisor.
3. Na lista de tarefas: `tentativas_realizadas` em 2 e o worker trocado.
4. O K3s recriando o pod do worker-b (é o complemento nativo, não a recuperação).
5. A execução terminando sem intervenção, e o arquivo disponível.
6. Quando o worker-b volta e responde a tentativa antiga:
   `RespostaDescartada` no log.

Feche com a auditoria no banco:

```bash
kubectl -n peptiflow exec deployment/banco -- psql -U peptiflow -d peptiflow -c \
  "SELECT nome_do_evento, count(*) FROM evento_de_auditoria GROUP BY 1 ORDER BY 2 DESC;"
```

**Diga**: a tarefa tem uma tentativa válida por vez. Resultado de tentativa
antiga é recusado, então o worker que voltou não conta trabalho duas vezes nem
sobrescreve o resultado bom.

**Para a arguição**: e se o worker não morresse, só travasse? É o mesmo caminho:
o sinal de atividade para de chegar e a tentativa expira. O sinal sai de uma
thread própria, então lote longo não é confundido com trava.

## 6. Uma GPU contra duas (2 min)

```bash
scripts/comparar_gpus.sh dados_exemplo/lote.csv
```

**Mostre**: as duas rodadas com os mesmos dados e a diferença de tempo e vazão.

**Diga**: o ganho fica abaixo de 2×, porque a GPU de 6 GB usa lotes menores e
parte do tempo é de rede e banco. O número é medido, não prometido.

## 7. Fechamento (1 min)

- Middleware: RabbitMQ, fila por worker, confirmação manual, dead letter.
- VIM: K3s, com nó rotulado por GPU, probes e volume persistente.
- Algoritmos do grupo: balanceamento por compatibilidade e carga; tolerância a
  falhas por sinal de atividade, tempo limite, reenvio e barreira de tentativa.
- Limites: serviços centrais sem réplica, supervisor com uma réplica por desenho.

## Perguntas prováveis e respostas curtas

**O K3s não faz isso sozinho?** Ele reinicia pod e checa saúde. Ele não escolhe
qual worker recebe cada lote nem reenvia uma tarefa perdida sem contar o
resultado duas vezes.

**Por que não Kafka?** O trabalho é de tarefa consumida uma vez, não de log
relido por offset; e precisamos endereçar um worker específico.

**O que acontece se a máquina A cair?** O sistema para até ela voltar, sem perder
estado: execuções, tarefas, tentativas e embeddings estão no PostgreSQL. Réplica
dos serviços centrais está fora desta entrega.

**Como vocês sabem que a recuperação funciona?** Está em teste automatizado:
`testes/test_tolerancia_a_falhas.py`, 17 casos, inclusive resposta antiga e
resultado duplicado, e `testes/test_correcoes_da_entrega.py`, que cobre a ronda
com sinais chegando sem parar, a publicação depois de conexão ociosa e o
histórico das tentativas.

**E se o reenvio nunca der certo?** Há limite de tentativas. Esgotado, a tarefa é
registrada como falha e aparece na execução; ela não desaparece em silêncio.

## Qual teste comprova cada requisito

Marque na coluna "Ambiente" onde cada teste foi executado de fato. Medições com
o extrator simulado não valem como tempo de GPU.

| Requisito | Teste | Como rodar | Ambiente |
| --- | --- | --- | --- |
| Middleware (RabbitMQ, fila por worker) | T02, T05 | Compose ou K3s, envio pelo painel e pela API | simulado: ___ · real: ___ |
| Balanceamento do grupo | T06, T11 | `testes/test_balanceamento.py`; 128 sequências com lote 16 | simulado: ___ · real: ___ |
| Tolerância a falhas do grupo | T07, T08, T09, T12 | `testes/test_tolerancia_a_falhas.py`; etapa 5 deste roteiro | simulado: ___ · real: ___ |
| Recuperação do coordenador | T10 | `docker compose restart coordenador` com tarefa em voo | simulado: ___ |
| VIM (K3s) | T11, T12 | `scripts/implantar_k3s.sh`; `kubectl get pods -o wide` | real: ___ |
| Inferência ESM-2 nas duas GPUs | T11 | um lote concluído por `worker-b` e um por `worker-c`, CSV com 1280 dimensões | real: ___ |
| Uma GPU contra duas | T13 | `scripts/comparar_gpus.sh dados_exemplo/lote.csv` | real: ___ |
