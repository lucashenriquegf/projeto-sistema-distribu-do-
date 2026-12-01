# PeptiFlow — relatório técnico

Decisões de projeto e resultados dos testes.

## 1. Decisões de projeto

### 1.1 O coordenador é o dono único do estado

Só o coordenador e a API escrevem no PostgreSQL. O worker recebe tarefa pela
fila e responde pela fila; ele não conhece banco, não conhece os outros workers
e não precisa de credencial de banco.

**Por quê**: tira do caminho o problema mais caro de um trabalho distribuído com
prazo curto, que é acordo entre réplicas. Com um dono único, "qual tentativa é a
válida" é uma linha no banco, não um consenso. O custo assumido está em 5.1.

### 1.2 API e coordenador em processos separados

A API aceita envios, valida, divide e despacha. Um segundo processo consome a
fila de respostas e roda o supervisor.

**Por quê**: o cliente do RabbitMQ que usamos (`pika`, conexão bloqueante) não é
seguro para uso em várias threads sobre a mesma conexão. Em vez de proteger uma
conexão compartilhada com travas, cada processo tem a sua. O estado continua
compartilhado porque está no banco. De bônus, reiniciar o coordenador não derruba
a API.

Alternativa descartada: uma thread de consumo dentro do processo da API. Ficaria
mais simples de implantar e mais frágil exatamente no ponto que o trabalho quer
demonstrar.

### 1.3 Uma fila por worker, não uma fila única

**Por quê**: com fila única e vários consumidores, quem distribui é o RabbitMQ, e
o algoritmo de balanceamento do grupo deixaria de existir. Com fila por worker, a
decisão é do nosso código e dá para ver no banco por que cada lote foi para onde foi.

**Custo**: se um worker morre, as mensagens que estavam na fila dele continuam ali
até ele voltar. É o supervisor que tira a tarefa daquela fila, criando uma
tentativa nova em outro worker; a mensagem antiga, quando for consumida, vira
resposta descartada pela barreira de tentativa.

### 1.4 Tentativa como entidade, não contador

Cada despacho cria uma `Tentativa` com identificador próprio, e a `Tarefa` guarda
qual é a tentativa válida agora.

**Por quê**: é a parte que faz o reenvio ser correto em vez de apenas rápido. Sem
isso, o worker lento que volta a responder depois do reenvio contaria a tarefa
duas vezes, e a execução poderia fechar com embeddings de duas origens para a
mesma sequência. Com isso, a resposta antiga é descartada e registrada.

O padrão é o mesmo de um *fencing token* de lock distribuído: o portador antigo
pode voltar, mas seu token já não é o válido.

### 1.5 Compatibilidade antes da carga

A GPU de 6 GB e a de 12 GB não são intercambiáveis. A seleção filtra por versão
do modelo, tamanho do lote, comprimento da maior sequência e memória estimada, e
só então aplica "menos tarefas pendentes".

**Por quê**: sem o filtro, o algoritmo mandaria o lote maior para a GPU livre e
menor, que falharia por falta de memória; o reenvio consertaria, mas o sistema
gastaria uma tentativa inteira para descobrir algo que já sabia.

A estimativa de memória é grosseira de propósito
(`sequências × maior comprimento × memória por resíduo`), ajustável por
`PEPTIFLOW_MEMORIA_POR_RESIDUO_MB`. O primeiro teste na máquina do grupo serve
para calibrar esse número.

### 1.6 Portas e adaptadores

`dominio` e `aplicacao` não importam `pika`, `psycopg`, `torch`, `fastapi` nem
`streamlit`. Infraestrutura entra por protocolos declarados em
`dominio/contratos.py`, e a ligação acontece em um único arquivo, `montagem.py`.

**Por quê**: a suíte de testes roda o fluxo completo, inclusive queda de worker e
reenvio, sem subir banco, fila ou GPU — em menos de um segundo. Foi isso que
permitiu testar os dois algoritmos do grupo com casos de borda em vez de só
"funcionou na demonstração".

### 1.7 Confirmação manual no RabbitMQ

`prefetch_count=1` e `basic_ack` depois de publicar a resposta. O worker segura
apenas a tarefa que está processando, e morrer antes de confirmar devolve a
mensagem para a fila. Mensagem que o coordenador recusa vai para a dead letter
exchange da fila, onde pode ser inspecionada.

### 1.8 Idempotência na gravação dos embeddings

A gravação usa `ON CONFLICT (identificador_execucao, identificador_sequencia)`,
então reprocessar um lote sobrescreve o vetor em vez de duplicar linhas. Junto
com a barreira de tentativa, o pior caso de uma mensagem entregue duas vezes é
trabalho repetido, nunca resultado inconsistente.

## 2. Resultados dos testes

### 2.1 Suíte automatizada

Registro da suíte antes das correções da entrega, em Python 3.13, sem banco,
fila ou GPU:

```
$ python3 -m pytest
80 passed in 1.07s
```

Após as correções, a suíte passou com **87 testes em Python 3.12**. Os sete
casos adicionais cobrem o histórico de tentativas, a falha ao gravar uma
tentativa, o prazo da ronda e a reconexão. Os testes de mensageria dessa bateria
usam um canal simulado. O benchmark e a inferência nas GPUs são verificações
separadas. Instale `requirements/desenvolvimento.txt` para executar a suíte,
incluindo os testes da API.

Cobertura por comportamento:

| Arquivo | Testes | O que garante |
| --- | --- | --- |
| `test_balanceamento.py` | 13 | Menos tarefas pendentes entre compatíveis; recusa por memória, por versão de modelo e por tamanho de lote; ignora worker sem sinal e worker inativo; evita o worker que falhou quando há alternativa; empate pela GPU maior; rodízio e política ponderada. |
| `test_tolerancia_a_falhas.py` | 20 | Reenvio por tempo limite com nova tentativa; preferência por outro worker; worker sem sinal marcado inativo; tarefas do worker derrubado concluídas pelo worker vivo; falha definitiva ao esgotar tentativas; falha recuperável e não recuperável; resposta de tentativa antiga descartada; resultado repetido contado uma vez; tarefa sem worker compatível aguarda e é despachada quando um aparece. |
| `test_validacao.py` | 11 | Coluna ausente, arquivo vazio, nenhuma sequência válida, caractere desconhecido, identificador repetido, comprimento fora do limite, limite de sequências, normalização e arquivo fora de UTF-8. |
| `test_divisao_e_protocolo.py` | 15 | Tamanho do lote, associação com a execução, divisão por resíduos, estimativa de memória, ida e volta das mensagens, recusa por versão e por tipo de mensagem. |
| `test_fluxo_completo.py` | 8 | CSV atravessa o sistema; tarefas se espalham entre dois workers; envios simultâneos com resultados separados; isolamento por solicitante; lote grande vai para a GPU que o suporta; resultado só após o encerramento; eventos do ciclo de vida. |
| `test_api.py` | 8 | Envio aceito, CSV inválido em 422, execução inexistente em 404, resultado antes do fim em 409, resultado disponível após o processamento, isolamento por solicitante, carga pendente por worker e saúde com a estratégia em uso. |
| `test_reconexao.py` | 4 | Sucesso na primeira tentativa; repetição até conseguir; erro original relançado ao esgotar o limite; erro fora da lista não é repetido. |
| `test_correcoes_da_entrega.py` | 7 | Preserva tentativas encerradas; recupera uma reserva quando a gravação falha; verifica prazo e limite de mensagens; repete publicação após reconexão. |

### 2.2 Demonstração de recuperação, medida

`python3 scripts/demonstracao_local.py`, com 20 sequências em 5 lotes de 4, dois
workers (12 GB e 6 GB) e o extrator simulado:

```
1. 5 tarefas, 5 despachadas    worker-b: 3 tarefas | worker-c: 2 tarefas
2. worker-b cai                3 tarefas estavam na fila dele
3. worker-c conclui as suas    2 concluídas
4. ronda do supervisor         reenviadas 3, abandonadas 0
5. worker-b volta e responde   1 resposta descartada (tentativa inválida)
6. execução concluída, 100%    5 tarefas concluídas, 3 com 2 tentativas
7. saída                       20 embeddings, 32 dimensões
```

Eventos: `TarefaDespachada` 8 (5 iniciais + 3 reenvios), `TarefaConcluida` 5,
`TarefaReenviada` 3, `RespostaDescartada` 1, `ExecucaoEncerrada` 1.

Dois números importam aqui. **`TarefaConcluida` = 5 com 8 despachos** mostra que o
reenvio não contou trabalho duas vezes. **`RespostaDescartada` = 1** mostra a
barreira de tentativa funcionando: o worker que voltou foi recusado, e a execução
fechou com o resultado do worker que realmente terminou.

Com a distribuição por "menos tarefas pendentes", o lote inicial saiu 3 contra 2
entre os dois workers, e não 5 para um só.

### 2.3 Testes a rodar na máquina do grupo

Estes dependem das duas GPUs e ficam pendentes para a semana da entrega. Os
comandos e as tabelas estão prontos; basta preencher os números medidos.

**Teste 1 — mesmo modelo nas duas GPUs, ajuste do lote à memória.**

```bash
PEPTIFLOW_WORKER_LOTE_MAXIMO=<8|16|32> kubectl rollout restart deployment/worker-c -n peptiflow
PEPTIFLOW_CARGA_ARQUIVO=dados_exemplo/lote.csv \
  locust -f scripts/carga_locust.py --host http://localhost:8000 \
  --headless --users 1 --spawn-rate 1 --run-time 10m --html relatorios/uma-gpu.html
```

| GPU | Memória | Lote máximo sem erro | Tempo do lote de 500 | Observação |
| --- | --- | --- | --- | --- |
| RTX 5070 | 12 GB | | | |
| RTX 4050 | 6 GB | | | |

**Teste 2 — uma GPU contra duas, mesmos dados.**

```bash
scripts/comparar_gpus.sh dados_exemplo/lote.csv
```

| Configuração | Sequências | Tempo de parede | Vazão (seq/s) | Tarefas por worker |
| --- | --- | --- | --- | --- |
| Só worker-b | 500 | | | |
| worker-b + worker-c | 500 | | | |

O ganho esperado fica abaixo de 2×, porque a GPU de 6 GB processa lotes menores e
porque parte do tempo é de rede e de banco. Nenhum ganho foi prometido antes da
medição.

**Teste 3 — vários envios simultâneos.**

```bash
PEPTIFLOW_CARGA_ARQUIVO=dados_exemplo/lote.csv \
  locust -f scripts/carga_locust.py --host http://localhost:8000 \
  --headless --users 4 --spawn-rate 1 --run-time 10m --html relatorios/carga.html
```

| Usuários | Requisições | Mediana (ms) | p95 (ms) | Falhas |
| --- | --- | --- | --- | --- |
| 4 | | | | |

**Teste 4 — recuperação com GPU real.**

```bash
PEPTIFLOW_CARGA_ARQUIVO=dados_exemplo/lote.csv \
  locust -f scripts/carga_locust.py --host http://localhost:8000 \
  --headless --users 1 --spawn-rate 1 --run-time 10m &
scripts/injetar_falha.sh k3s queda-do-worker-b
```

| Medida | Valor |
| --- | --- |
| Segundos entre a queda e o worker marcado inativo | |
| Tarefas reenviadas | |
| Respostas descartadas por tentativa inválida | |
| Execução concluiu sem intervenção | |

A trilha de auditoria responde a essas quatro linhas direto do banco:

```sql
SELECT nome_do_evento, count(*)
  FROM evento_de_auditoria
 WHERE identificador_execucao = '<id>'
 GROUP BY nome_do_evento
 ORDER BY 2 DESC;
```

## 3. Revisão de código e o que ela mudou

O projeto passou por uma revisão dedicada à correção em sistema distribuído,
depois da primeira versão funcionando. Ela encontrou defeitos que os testes de
então não pegavam, e cada correção veio acompanhada de um teste novo:

| Defeito | Efeito em produção | Correção |
| --- | --- | --- |
| O caminho de tempo limite não liberava a carga do worker | `tarefas_pendentes` do worker que falhou nunca voltava a cair, e o balanceamento passava a evitá-lo para sempre | `reenviar_por_tempo_limite` libera a carga antes de reenviar |
| A barreira de tentativa comparava `None == None` | Uma mensagem forjada, sem tentativa, concluía uma tarefa que nunca foi despachada | `aceita_resultado_da_tentativa` recusa tentativa vazia, e o protocolo exige o campo |
| `break` na primeira tarefa sem worker compatível | Um lote grande travava a execução em 0% para sempre, e as tarefas seguintes nem eram tentadas | `continue` na varredura, e o supervisor encerra como falha a tarefa que ninguém atende depois de `PEPTIFLOW_TEMPO_LIMITE_SEM_WORKER` |
| Campos obrigatórios lidos com `[]` | Uma mensagem truncada levantava `KeyError`, escapava do roteador e derrubava o laço do coordenador | `conferir_mensagem` recusa com `MensagemIncompativel` nomeando o campo |
| Reenvio chamava `despachar` sem rede de proteção | Se o único worker tinha acabado de morrer, o coordenador caía junto | o reenvio deixa a tarefa pendente para a próxima ronda |
| O upsert do worker regravava `tarefas_pendentes` | Um sinal de atividade desfazia o incremento feito pelo outro processo | contador aplicado no banco com `GREATEST(0, tarefas_pendentes + %s)`, fora do upsert |
| `FOR UPDATE SKIP LOCKED` fora da transação da mudança de estado | API e coordenador podiam despachar a mesma tarefa, violando a unicidade da tentativa | `reservar_para_despacho`: `UPDATE ... WHERE situacao='pendente'` como compare-and-set |
| Sinal de atividade sem conferir versão do protocolo | Worker desatualizado se registrava e recebia tarefas | `interpretar_sinal_de_atividade` confere versão, tipo e capacidade |
| `interpretar_mensagem_de_tarefa` fora do `try` do worker | Mensagem ruim derrubava o consumidor sem publicar falha | interpretação dentro do `try`, com resposta de falha não recuperável |
| `truncation=True` sem `max_length` | Sequência longa devolvia o embedding de um peptídeo cortado, em silêncio | o extrator recusa sequência acima da janela do modelo |
| Auditoria gravando dentro do fluxo de negócio | Erro de banco em um evento abortava o caso de uso | a trilha registra o erro e não propaga |
| `mkdir(exist_ok=True)` em volume de outro dono | A falha aparecia só ao encerrar a primeira execução | conferência de escrita na subida, com mensagem sobre `fsGroup` |
| Rodízio recriando o iterador | A lista de candidatos muda a cada tarefa, então o rodízio recomeçava sempre no primeiro worker | guarda o último escolhido, não o iterador |

Uma segunda passada do revisor verificou cada correção e encontrou mais três
defeitos de média gravidade, também corrigidos:

| Defeito | Efeito | Correção |
| --- | --- | --- |
| Erro ao gravar embedding escapava do roteador | O processo do coordenador caía ao receber um resultado com sequência de outra execução | o resultado é recusado como falha do worker, e o laço do coordenador registra e continua |
| Resultado incompleto concluía a tarefa | Um lote que voltasse sem parte dos embeddings fechava a execução com arquivo incompleto | `_conferir_cobertura` compara o que foi pedido com o que voltou e recusa o lote |
| Limite de 1024 resíduos contra janela real de 1022 | Sequência de 1023 passava na API e falhava no extrator | os dois limites passaram a 1022, com a margem dos tokens especiais nomeada |

A suíte foi de 51 para 76 testes por causa das duas revisões, e chegou a 80 com
os testes da repetição de conexão.

## 4. Biblioteca pronta ou código do grupo

A regra que seguimos: onde existe biblioteca madura que resolve o problema, é ela
que resolve. O código do grupo fica onde a atividade exige que o algoritmo seja
nosso, e onde o problema é do domínio do PeptiFlow e nenhuma biblioteca sabe dele.

### O que é biblioteca

| Problema | Biblioteca | Observação |
| --- | --- | --- |
| Transporte das mensagens, fila durável, confirmação, dead letter | RabbitMQ via `pika` | nada de socket ou protocolo próprio |
| Validação do contrato das mensagens | `pydantic` | campo obrigatório, tipo, item aninhado e número do vetor declarados no modelo; o erro sai com o caminho do campo |
| Leitura e validação da configuração | `pydantic-settings` | prefixo `PEPTIFLOW_`, tipo e faixa; valor errado falha na subida, nomeando o campo |
| Repetição ao conectar no broker e no banco | `tenacity` | intervalo crescente, limite de tentativas, último erro relançado |
| Pool de conexões e transação | `psycopg[pool]` | `ConnectionPool`, `with conexao.transaction()` |
| API HTTP, validação de entrada, documentação | `fastapi` + `uvicorn` | `/docs` sai de graça |
| Painel | `streamlit` + `pandas` | |
| Inferência do ESM-2 | `transformers` + `torch` | modelo pré-treinado, sem treino |
| Leitura de CSV | `csv` da biblioteca padrão | |
| Teste de carga: carga, percentis, rampa de usuários, relatório | `locust` | `scripts/carga_locust.py` descreve só o que um usuário faz |
| Injeção de falha: queda de pod, partição de rede, processo travado, disco lento | Chaos Mesh | `infra/k3s/40-caos.yaml` |
| Reinício de pod, sonda de vitalidade, escala, agendamento por rótulo de GPU | K3s | complemento, não a recuperação |
| Testes | `pytest` | |

### O que é código do grupo, e por quê

| Código | Arquivo | Por que não é biblioteca |
| --- | --- | --- |
| Algoritmo de balanceamento de carga | `aplicacao/balanceamento.py` | a atividade exige que o algoritmo seja implementado pelo grupo. Além disso, nenhum balanceador pronto (nginx, HAProxy, o round-robin do RabbitMQ) conhece memória de GPU, tamanho de lote ou versão do modelo, que é o que decide se o worker aceita a tarefa |
| Algoritmo de tolerância a falhas | `aplicacao/supervisor.py`, `aplicacao/recebedor_de_respostas.py`, `dominio/modelos.py` | mesma exigência da atividade. O reenvio precisa da barreira de tentativa válida, que é uma regra do nosso modelo de tarefa |
| Divisão da execução em lotes | `aplicacao/divisor_de_lotes.py` | o critério é orçamento de resíduos por lote, específico do ESM-2 |
| Validação do CSV de peptídeos | `aplicacao/validacao.py` | alfabeto de aminoácidos, comprimento máximo pela janela do modelo, identificador repetido |
| Casos de uso e modelo de domínio | `aplicacao/`, `dominio/` | é o projeto em si |

### O que foi refeito nesta etapa

Quatro trechos tinham sido escritos à mão sem necessidade, e passaram a usar
biblioteca:

| Antes | Depois | O que melhorou |
| --- | --- | --- |
| `conferir_mensagem` com checagem de campo por campo | modelos `pydantic` em `aplicacao/protocolo.py` | menos código, mensagem de erro com o caminho do campo, e o defeito que derrubava o coordenador (campo lido com `[]` virando `KeyError`) deixa de ser possível |
| `os.getenv` com `int()` e `float()` à mão | `pydantic-settings` em `configuracao.py` | valor fora do tipo ou da faixa falha na subida do serviço, nomeando a variável, em vez de aparecer no meio do processamento |
| Nenhuma repetição: a primeira conexão que falhava derrubava o serviço | `tenacity` em `infraestrutura/reconexao.py` | o serviço espera o broker e o banco subirem, com intervalo crescente e limite de tentativas |
| `scripts/teste_de_carga.py`: threads, `statistics` e impressão própria | `locust` em `scripts/carga_locust.py` | percentis, rampa de usuários, relatório HTML e tela ao vivo, que a versão à mão não tinha |
| `kubectl delete pod --force` dentro do script de falha | experimentos do Chaos Mesh | além da queda abrupta, dá para reproduzir partição de rede e processo travado, que são os casos que exercitam o limite sem sinal e o tempo limite da tentativa |

O que não mudou: o balanceamento e a tolerância a falhas seguem sendo código do
grupo, pela exigência da atividade.

## 5. Problemas encontrados durante o desenvolvimento

- **A primeira versão contava progresso no recebimento da resposta, sem checar a
  tentativa.** Um teste de resposta duplicada fechou a execução com mais tarefas
  concluídas do que tarefas existentes. Daí veio
  `Tarefa.aceita_resultado_da_tentativa`, que é hoje o centro da recuperação.
- **O sinal de atividade saía do mesmo laço que processava o lote.** Em lote
  longo, o worker ficava sem enviar sinal e era marcado inativo durante trabalho
  normal, o que gerava reenvio inútil. O sinal passou para uma thread própria,
  com conexão própria.
- **O reenvio podia voltar para o mesmo worker que acabou de falhar.** Hoje a
  seleção recebe uma lista de workers a evitar, e só usa o evitado quando não há
  outro compatível.

## 6. Limites conhecidos

### 5.1 Serviços centrais sem réplica

API, coordenador, banco e fila rodam em uma máquina só. A queda da máquina A
para o sistema até ela voltar. Nada é perdido, porque execuções, tarefas,
tentativas e embeddings estão no PostgreSQL e os arquivos no volume, mas não há
continuidade de serviço. Replicar isso exigiria eleição de líder para o
supervisor e quorum queues no RabbitMQ, o que está fora desta entrega.

### 5.2 Supervisor com uma réplica por desenho

O `Deployment` do coordenador tem `replicas: 1` e estratégia `Recreate`. A
reserva de tarefa (`reservar_para_despacho`) já impede que dois despachantes
levem a mesma tarefa, inclusive entre a API e o coordenador, então duas réplicas
do supervisor não produziriam resultado errado. O que falta para replicar de fato
é eleição de líder, para que a ordem das rondas seja de um processo só, e quorum
queues no RabbitMQ. Está fora desta entrega.

### 5.3 Demais limites

Sem gestão de contas: o solicitante é um cabeçalho HTTP. A estimativa de memória
por lote é heurística. Embeddings não comprovam atividade biológica.

## 7. Referências usadas nas decisões

- COULOURIS, G. et al. *Sistemas Distribuídos: Conceitos e Projeto*. 5. ed., cap. 6 (comunicação indireta).
- TANENBAUM, A. S.; VAN STEEN, M. *Distributed Systems*. 4. ed., cap. 8 (tolerância a falhas).
- Documentação do RabbitMQ: confirmações de consumidor e dead letter exchanges.
- Documentação do Kubernetes: Deployments, probes e PodDisruptionBudget.
- LIN et al. (2023), *Science*: modelo de linguagem de proteínas ESM-2.
