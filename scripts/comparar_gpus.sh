#!/usr/bin/env bash
# Compara o mesmo lote com uma e com duas GPUs, usando os mesmos dados.
#
# A carga de cada rodada é gerada pelo Locust (scripts/carga_locust.py).
#
# Uso: scripts/comparar_gpus.sh dados_exemplo/lote.csv
#      DURACAO=5m scripts/comparar_gpus.sh dados_exemplo/lote.csv
set -euo pipefail

ARQUIVO="${1:-dados_exemplo/lote.csv}"
NAMESPACE="${NAMESPACE:-peptiflow}"
API="${API:-http://localhost:8000}"
DURACAO="${DURACAO:-10m}"

if [[ ! -f "${ARQUIVO}" ]]; then
  echo "Arquivo não encontrado: ${ARQUIVO}" >&2
  exit 1
fi

aguardar_workers() {
  local esperados="$1"
  for _ in $(seq 1 30); do
    local vivos
    vivos=$(curl -s "${API}/saude" | python3 -c 'import json,sys; print(json.load(sys.stdin)["workers_vivos"])')
    if [[ "${vivos}" == "${esperados}" ]]; then
      return 0
    fi
    sleep 5
  done
  echo "Os ${esperados} workers esperados não ficaram vivos em tempo." >&2
  return 1
}

echo "== Rodada com uma GPU (apenas worker-b) =="
kubectl -n "${NAMESPACE}" scale deployment worker-c --replicas=0
aguardar_workers 1
PEPTIFLOW_CARGA_ARQUIVO="${ARQUIVO}" locust -f scripts/carga_locust.py \
  --host "${API}" --headless --users 1 --spawn-rate 1 --run-time "${DURACAO}" \
  --only-summary

echo
echo "== Rodada com duas GPUs (worker-b e worker-c) =="
kubectl -n "${NAMESPACE}" scale deployment worker-c --replicas=1
aguardar_workers 2
PEPTIFLOW_CARGA_ARQUIVO="${ARQUIVO}" locust -f scripts/carga_locust.py \
  --host "${API}" --headless --users 1 --spawn-rate 1 --run-time "${DURACAO}" \
  --only-summary

echo
echo "Compare a vazão e a mediana das duas rodadas; os dados são os mesmos."
