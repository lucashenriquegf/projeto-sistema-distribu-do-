# PeptiFlow — proposta de solução

> As referências a testes e experimentos descrevem o projeto completo. A suíte e os scripts desses experimentos são mantidos fora desta publicação.

Trabalho final de Sistemas Distribuídos. Entrega em 07/12/2026.

## 1. Problema escolhido

Extrair embeddings de peptídeos com um modelo de linguagem de proteínas é caro:
cada sequência passa por uma rede com centenas de milhões de parâmetros, e o
trabalho só roda em tempo razoável na GPU. Um grupo de pesquisa tem poucas GPUs,
de tamanhos diferentes, e várias pessoas querendo usá-las ao mesmo tempo.

O problema distribuído é esse: **compartilhar duas GPUs de capacidades
diferentes entre vários solicitantes, dividindo o trabalho em lotes, sem perder
trabalho quando uma das máquinas cai.**

O que o sistema faz: o solicitante envia um CSV com identificador e sequência; o
ESM-2 pré-treinado transforma cada sequência em um vetor (embedding); o
solicitante acompanha o andamento e baixa um arquivo com um vetor por sequência.
Não há geração de sequências nem treinamento de modelo nesta entrega, e
embeddings não comprovam atividade biológica.

## 2. Arquitetura

Três máquinas, uma função por máquina:

- **Máquina A, sem GPU**: painel Streamlit, API FastAPI, processo coordenador,
  PostgreSQL e RabbitMQ.
- **Worker B, RTX 5070 12 GB** e **Worker C, RTX 4050 6 GB**: um processo worker
  por máquina, cada um com sua própria cópia do ESM-2 carregada na GPU.

Caminho de uma execução:

1. O solicitante envia o CSV pelo painel e recebe um identificador de execução.
2. A API valida o arquivo linha a linha e divide a execução em tarefas (lotes de
   sequências), preservando a associação com o envio original.
3. Para cada tarefa, o coordenador escolhe um worker compatível e publica a
   tarefa na fila daquele worker, criando uma tentativa com identificador próprio.
4. O worker calcula os embeddings do lote na GPU e devolve resultado ou erro pela
   fila de respostas, enviando sinais de atividade enquanto trabalha.
5. O coordenador grava os embeddings, atualiza o progresso e, ao fim da execução,
   reúne tudo em um CSV no volume persistente.

O estado central (execuções, sequências, tarefas, tentativas, embeddings e
auditoria) fica só no PostgreSQL, e só o coordenador escreve nele. O worker não
tem acesso ao banco: ele recebe tarefa e responde. Isso elimina a necessidade de
coordenação entre workers e deixa a decisão em um lugar único.

Diagramas: `diagramas/peptiflow.drawio`, com as abas Arquitetura, Classes, DER e
Sequência da recuperação.

## 3. Middleware: RabbitMQ

**Escolha**: RabbitMQ, com uma fila durável por worker, uma fila de respostas e
uma dead letter exchange por fila de worker.

**Por que**, diante das alternativas:

- O trabalho é de tarefa, não de fluxo de eventos: cada lote é consumido por um
  worker, uma vez, e some. Isso é exatamente o modelo de fila do RabbitMQ.
  O Kafka é feito para log particionado e releitura por offset, que não usamos, e
  traz operação mais pesada para duas máquinas.
- Precisamos escolher **qual** worker recebe cada tarefa, porque as GPUs têm
  capacidades diferentes. Com uma fila por worker e roteamento direto, a escolha
  é nossa. Se usássemos uma fila única com vários consumidores, o balanceamento
  passaria a ser do broker e o requisito do algoritmo próprio ficaria vazio.
- Confirmação manual de consumidor (`basic_ack` depois de publicar a resposta) e
  `prefetch_count=1` dão a garantia que a recuperação precisa: se o worker morre
  antes de confirmar, a mensagem volta para a fila.
- gRPC é chamada síncrona: o solicitante ficaria esperando o lote terminar, e a
  queda do worker viraria erro na cara do usuário em vez de reenvio. MQTT é
  feito para telemetria de dispositivos, com entrega mais fraca do que queremos
  para um lote que custa minutos de GPU. ZeroMQ não tem broker: a fila durável
  ficaria por nossa conta.

As mensagens trafegam em JSON com versão de protocolo. Um worker de versão
diferente é recusado com erro claro em vez de produzir resultado inválido.

## 4. VIM: K3s

**Escolha**: K3s nas três máquinas, com os manifests em `infra/k3s/`.

**Por que**: é Kubernetes de verdade, com Deployment, Service, probes, volumes e
PodDisruptionBudget, mas em um binário que roda em máquina de laboratório sem
painel de controle dedicado. O Docker Swarm é mais simples, porém sem o
ferramental de probes e agendamento por rótulo de nó que usamos para fixar cada
worker na sua GPU. O OpenStack resolve outro problema, o de nuvem de máquinas
virtuais, e seria desproporcional para três máquinas.

O que o K3s faz por nós: coloca cada container na máquina certa (rótulos
`peptiflow/funcao` e `peptiflow/gpu`), reinicia container que morre, expõe a API
e o painel por NodePort, mantém o volume de saída e checa a saúde da API.

O que o K3s **não** faz: decidir qual worker recebe cada lote, perceber que um
worker travou sem morrer, e reenviar trabalho perdido sem contar o resultado
duas vezes. Isso é dos nossos algoritmos.

## 5. Algoritmo de balanceamento de carga (do grupo)

**Regra**: entre os workers vivos e **compatíveis** com a tarefa, escolher o de
menos tarefas pendentes. Empate vai para a GPU de mais memória; empate seguinte,
para o identificador, para que a escolha seja determinística e testável.

Compatibilidade é verificada antes da carga, e é o que torna o algoritmo
necessário em vez de um round-robin: a GPU de 6 GB não pode receber um lote que
não cabe nela só porque está livre. Um worker é compatível quando carrega a
versão do modelo pedida, aceita o tamanho do lote, aceita o comprimento da maior
sequência e tem memória para a estimativa do lote
(`sequências × maior comprimento × memória por resíduo`).

Implementação: `src/peptiflow/aplicacao/balanceamento.py`. A carga pendente de
cada worker é contada pelo coordenador quando ele despacha e quando recebe a
resposta, então ela mede trabalho realmente em voo, não tamanho de fila no broker.

Duas políticas alternativas ficam no código atrás da mesma interface, para a
comparação do relatório: rodízio circular e carga ponderada pela memória da GPU.
Trocar é mudar `PEPTIFLOW_ESTRATEGIA_BALANCEAMENTO`.

## 6. Algoritmo de tolerância a falhas (do grupo)

Quatro peças, todas nossas:

1. **Sinal de atividade**: cada worker publica, a cada poucos segundos e em
   conexão própria, seu identificador, sua fila, sua capacidade e a tarefa que
   está executando. A thread do sinal é separada do processamento, então o sinal
   continua saindo durante um lote longo.
2. **Detecção de falha**: o supervisor do coordenador marca como inativo o worker
   que passou do limite sem sinal. Worker inativo sai da seleção, mas volta
   sozinho ao enviar o próximo sinal.
3. **Tempo limite e reenvio**: cada despacho cria uma **tentativa** com
   identificador próprio. A tentativa que passa do tempo limite é marcada como
   expirada, a tarefa volta a pendente e é despachada de novo, preferindo um
   worker diferente. O limite de tentativas evita reenvio infinito: esgotado, a
   tarefa é registrada como falha e aparece na execução, nunca desaparece em
   silêncio.
4. **Barreira contra resposta antiga ou repetida** (fencing token): a tarefa
   guarda qual é a tentativa válida no momento. Resultado de qualquer outra
   tentativa é descartado e registrado na auditoria. É o que torna o reenvio
   seguro: o worker considerado morto pode voltar e responder, e isso não conta
   duas vezes nem sobrescreve o resultado bom.

Implementação: `src/peptiflow/aplicacao/supervisor.py`,
`recebedor_de_respostas.py` e `registro_de_workers.py`. Os testes em
`testes/test_tolerancia_a_falhas.py` cobrem cada uma das quatro peças.

## 7. Base técnica

Python 3.12, FastAPI, RabbitMQ, PostgreSQL, Streamlit; PyTorch com CUDA e
Transformers nos workers; containers Linux e K3s. O coordenador não precisa de GPU.

## 8. Entregáveis e como verificar

| Entregável | Onde |
| --- | --- |
| Proposta de solução | este documento |
| Repositório com código e instruções de implantação | `README.md`, `scripts/implantar_k3s.sh`, `infra/k3s/` |
| Relatório técnico com decisões e resultados de teste | `docs/relatorio-tecnico.md` |
| Apresentação com demonstração ao vivo | `docs/roteiro-da-demonstracao.md` |

## 9. Limites assumidos

Sem geração de peptídeos, treinamento, gêmeo digital ou integração com o
Antifungipept. Sem gestão completa de contas. A recuperação cobre falha de
worker; os serviços centrais rodam sem réplica, e a queda da máquina A
interrompe o sistema até ela voltar (o estado sobrevive, porque está no banco e
no volume). Embeddings não comprovam atividade biológica.
