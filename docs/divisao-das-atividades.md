# Divisão das atividades

> As referências a testes e experimentos descrevem o projeto completo. A suíte e os scripts desses experimentos são mantidos fora desta publicação.

Uma responsabilidade principal por integrante, com todos integrando o sistema
desde o início e documentando a própria parte.

## Pessoa 1 — coordenador e controle

**Entrega**: API completa com distribuição, acompanhamento e recuperação de tarefas.

| Frente | Arquivos |
| --- | --- |
| Receber o CSV, criar a execução, validar e dividir em tarefas | `src/peptiflow/api/principal.py`, `aplicacao/servico_de_execucoes.py`, `aplicacao/validacao.py`, `aplicacao/divisor_de_lotes.py` |
| Registrar tarefas e tentativas no banco; reunir a saída de cada execução | `infraestrutura/persistencia/`, `migracoes/001_esquema.sql`, `aplicacao/montador_de_saida.py` |
| Algoritmos do grupo: balanceamento e recuperação | `aplicacao/balanceamento.py`, `aplicacao/despachante.py`, `aplicacao/supervisor.py`, `aplicacao/recebedor_de_respostas.py` |
| Testes dos algoritmos | `testes/test_balanceamento.py`, `testes/test_tolerancia_a_falhas.py` |

## Pessoa 2 — worker e modelo na GPU

**Entrega**: o mesmo worker executando nas duas máquinas com GPU.

| Frente | Arquivos |
| --- | --- |
| Carregar o modelo pré-treinado e extrair um embedding por sequência | `src/peptiflow/extracao/extrator_esm2.py`, `extracao/fabrica.py` |
| Testar o mesmo modelo nas GPUs de 6 e 12 GB e ajustar os lotes | `docs/relatorio-tecnico.md` seção 2.3, teste 1; `PEPTIFLOW_WORKER_LOTE_MAXIMO` e `PEPTIFLOW_MEMORIA_POR_RESIDUO_MB` |
| Protocolo do worker: receber tarefa, devolver resultado e erro, enviar sinais | `extracao/processador_de_tarefas.py`, `worker/principal.py`, `aplicacao/protocolo.py` |
| Imagem do worker com CUDA | `containers/Dockerfile.worker`, `requirements/worker.txt` |

## Pessoa 3 — infraestrutura e painel

**Entrega**: ambiente integrado, painel e demonstração reproduzível.

| Frente | Arquivos |
| --- | --- |
| Docker e K3s, serviços, configurações e comunicação | `containers/`, `docker-compose.yml`, `infra/k3s/`, `scripts/implantar_k3s.sh` |
| Interface: enviar CSV, mostrar identificador e progresso, baixar resultados | `src/peptiflow/painel/aplicacao_streamlit.py` |
| Integração e demonstração: vários envios, uma e duas GPUs, passos de instalação | `scripts/carga_locust.py`, `scripts/comparar_gpus.sh`, `scripts/injetar_falha.sh`, `README.md`, `docs/roteiro-da-demonstracao.md` |
| Validar acesso às GPUs com a pessoa 2 | `infra/k3s/30-workers.yaml` (`runtimeClassName: nvidia`, `nvidia.com/gpu: 1`, rótulos de nó) |

## Combinado antes de trabalhar em paralelo

O contrato das mensagens está em `src/peptiflow/aplicacao/protocolo.py` e é o
ponto de encontro das três frentes:

- identificador da execução, da tarefa e da tentativa;
- número da tentativa e versão do modelo;
- sequências na ida; embeddings ou erro na volta;
- versão do protocolo em toda mensagem, para que um worker desatualizado seja
  recusado com erro claro em vez de produzir resultado inválido.

A pessoa 1 integra o protocolo com a pessoa 2; a pessoa 3 consome a API no painel.

Mudança no contrato exige versão nova do protocolo e uma linha no relatório
dizendo como o coordenador trata um worker antigo.

## Primeira entrega conjunta

Um CSV pequeno atravessa o sistema e volta com embeddings reais. Depois, dois
envios simultâneos e a interrupção de um worker para verificar a recuperação.

Estado atual: o fluxo completo, inclusive a recuperação, está coberto por teste
automatizado e pelo `scripts/demonstracao_local.py`, que roda sem GPU. Falta
executar os quatro testes da seção 2.3 do relatório nas máquinas com GPU.
