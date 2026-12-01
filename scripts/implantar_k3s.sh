#!/usr/bin/env bash
# Constrói as imagens, distribui para os nós, aplica os manifests e espera tudo subir.
#
# Uso:
#   NOS_WORKERS="usuario@maquina-b usuario@maquina-c" scripts/implantar_k3s.sh [versao]
#
# Roda na máquina A (coordenador). As imagens de API, coordenador e painel são
# importadas no K3s local. A imagem do worker vai por scp para cada endereço de
# NOS_WORKERS e é importada lá com `sudo k3s ctr images import`, porque os
# workers rodam nas máquinas B e C e o K3s não busca imagem em outro nó.
set -euo pipefail

VERSAO="${1:-1.0.0}"
NAMESPACE="${NAMESPACE:-peptiflow}"
NOS_WORKERS="${NOS_WORKERS:-}"
ESPERA_DO_ROLLOUT="${ESPERA_DO_ROLLOUT:-600s}"
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMPORARIO="$(mktemp -d)"
trap 'rm -rf "${TEMPORARIO}"' EXIT

cd "${RAIZ}"

construir() {
  local nome="$1"
  local arquivo="$2"
  echo "== Construindo peptiflow/${nome}:${VERSAO} =="
  docker build -f "containers/${arquivo}" -t "peptiflow/${nome}:${VERSAO}" .
}

importar_aqui() {
  local nome="$1"
  docker save "peptiflow/${nome}:${VERSAO}" | sudo k3s ctr images import -
}

distribuir_worker() {
  local pacote="${TEMPORARIO}/worker-${VERSAO}.tar"
  docker save "peptiflow/worker:${VERSAO}" -o "${pacote}"
  if [[ -z "${NOS_WORKERS}" ]]; then
    echo "AVISO: NOS_WORKERS vazio. Copie a imagem do worker para as máquinas B e C:"
    echo "  docker save peptiflow/worker:${VERSAO} -o worker.tar"
    echo "  scp worker.tar <usuario>@<maquina>:/tmp/ && ssh <usuario>@<maquina> sudo k3s ctr images import /tmp/worker.tar"
    return
  fi
  for destino in ${NOS_WORKERS}; do
    echo "== Enviando peptiflow/worker:${VERSAO} para ${destino} =="
    scp "${pacote}" "${destino}:/tmp/peptiflow-worker.tar"
    ssh "${destino}" "sudo k3s ctr images import /tmp/peptiflow-worker.tar && rm -f /tmp/peptiflow-worker.tar"
  done
}

# Os manifests guardam a tag 1.0.0; aqui ela vira a versão pedida, para que a
# imagem construída e a imagem usada pelos pods sejam sempre a mesma.
aplicar() {
  sed -E "s#(image: peptiflow/[a-z]+):1\.0\.0#\1:${VERSAO}#" "$1" | kubectl apply -f -
}

esperar() {
  kubectl -n "${NAMESPACE}" rollout status "deployment/$1" --timeout="${ESPERA_DO_ROLLOUT}"
}

construir api Dockerfile.api
construir coordenador Dockerfile.coordenador
construir painel Dockerfile.painel
construir worker Dockerfile.worker

echo "== Importando as imagens da máquina A =="
importar_aqui api
importar_aqui coordenador
importar_aqui painel
distribuir_worker

echo "== Conferindo os nós =="
kubectl get nodes -L peptiflow/funcao -L peptiflow/gpu
if ! kubectl get runtimeclass nvidia >/dev/null 2>&1; then
  echo "AVISO: RuntimeClass 'nvidia' não existe. Instale o NVIDIA Container Toolkit e o device plugin nos nós GPU."
fi
echo "Se faltar rótulo, rode:"
echo "  kubectl label node <no-coordenador> peptiflow/funcao=coordenador --overwrite"
echo "  kubectl label node <no-rtx5070> peptiflow/gpu=rtx5070 --overwrite"
echo "  kubectl label node <no-rtx4050> peptiflow/gpu=rtx4050 --overwrite"

echo "== Aplicando os manifests =="
aplicar infra/k3s/00-base.yaml
aplicar infra/k3s/10-infraestrutura.yaml
esperar banco
esperar fila
aplicar infra/k3s/20-coordenacao.yaml
aplicar infra/k3s/30-workers.yaml
for deployment in api coordenador painel worker-b worker-c; do
  esperar "${deployment}"
done

echo "== Esperando os dois workers enviarem sinal de atividade =="
for _ in $(seq 1 30); do
  vivos="$(kubectl -n "${NAMESPACE}" exec deploy/api -- python -c \
    "import json, urllib.request; print(json.load(urllib.request.urlopen('http://localhost:8000/saude'))['workers_vivos'])" \
    2>/dev/null || echo 0)"
  if [[ "${vivos}" -ge 2 ]]; then
    echo "Workers vivos: ${vivos}"
    break
  fi
  sleep 10
done
if [[ "${vivos:-0}" -lt 2 ]]; then
  echo "Só ${vivos:-0} worker(s) vivo(s). Confira os logs dos dois workers." >&2
  kubectl -n "${NAMESPACE}" get pods -o wide
  exit 1
fi
kubectl -n "${NAMESPACE}" get pods -o wide

if kubectl get crd podchaos.chaos-mesh.org >/dev/null 2>&1; then
  echo "== Aplicando os experimentos de falha (pausados) =="
  kubectl apply -f infra/k3s/40-caos.yaml
else
  echo "Chaos Mesh não está instalado; os experimentos de falha ficam de fora."
  echo "Instruções de instalação no cabeçalho de infra/k3s/40-caos.yaml."
fi

echo
echo "API:    http://<ip-do-no>:30800/docs"
echo "Painel: http://<ip-do-no>:30851"
