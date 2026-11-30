#!/usr/bin/env bash
# Constrói as imagens, importa no K3s e aplica os manifests.
#
# Uso: scripts/implantar_k3s.sh [versao]
set -euo pipefail

VERSAO="${1:-1.0.0}"
NAMESPACE="${NAMESPACE:-peptiflow}"
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "${RAIZ}"

construir() {
  local nome="$1"
  local arquivo="$2"
  echo "== Construindo peptiflow/${nome}:${VERSAO} =="
  docker build -f "containers/${arquivo}" -t "peptiflow/${nome}:${VERSAO}" .
  docker save "peptiflow/${nome}:${VERSAO}" | sudo k3s ctr images import -
}

construir api Dockerfile.api
construir coordenador Dockerfile.coordenador
construir painel Dockerfile.painel
construir worker Dockerfile.worker

echo "== Rotulando os nós =="
echo "Ajuste os nomes dos nós antes de rodar em outra máquina:"
echo "  kubectl label node <no-coordenador> peptiflow/funcao=coordenador --overwrite"
echo "  kubectl label node <no-rtx5070> peptiflow/gpu=rtx5070 --overwrite"
echo "  kubectl label node <no-rtx4050> peptiflow/gpu=rtx4050 --overwrite"

echo "== Aplicando os manifests =="
kubectl apply -f infra/k3s/00-base.yaml
kubectl apply -f infra/k3s/10-infraestrutura.yaml
kubectl -n "${NAMESPACE}" rollout status deployment/banco
kubectl -n "${NAMESPACE}" rollout status deployment/fila
kubectl apply -f infra/k3s/20-coordenacao.yaml
kubectl apply -f infra/k3s/30-workers.yaml
kubectl -n "${NAMESPACE}" rollout status deployment/api

echo
echo "API:    http://<ip-do-no>:30800/docs"
echo "Painel: http://<ip-do-no>:30851"
