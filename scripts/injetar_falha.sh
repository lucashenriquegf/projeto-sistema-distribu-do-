#!/usr/bin/env bash
# Dispara um experimento de falha para demonstrar a recuperação.
#
# No K3s quem injeta a falha é o Chaos Mesh, com os experimentos declarados em
# infra/k3s/40-caos.yaml. Este script só liga e desliga o experimento escolhido.
# No docker compose, onde não há Chaos Mesh, continua parando o container.
#
# Uso:
#   scripts/injetar_falha.sh k3s queda-do-worker-b
#   scripts/injetar_falha.sh k3s particao-do-worker-c
#   scripts/injetar_falha.sh k3s desligar queda-do-worker-b
#   scripts/injetar_falha.sh compose worker-c
set -euo pipefail

AMBIENTE="${1:-k3s}"
NAMESPACE="${NAMESPACE:-peptiflow}"

EXPERIMENTOS="queda-do-worker-b particao-do-worker-c worker-b-travado queda-do-coordenador disco-lento-do-coordenador"

tipo_do_experimento() {
  case "$1" in
    queda-do-worker-b | queda-do-coordenador) echo podchaos ;;
    particao-do-worker-c) echo networkchaos ;;
    worker-b-travado) echo stresschaos ;;
    disco-lento-do-coordenador) echo iochaos ;;
    *)
      echo "Experimento desconhecido: $1. Use um destes: ${EXPERIMENTOS}" >&2
      exit 1
      ;;
  esac
}

alternar_no_k3s() {
  local experimento="$1" pausado="$2"
  local tipo
  tipo="$(tipo_do_experimento "${experimento}")"
  kubectl -n "${NAMESPACE}" annotate "${tipo}" "${experimento}" \
    "experiment.chaos-mesh.org/pause=${pausado}" --overwrite
  if [[ "${pausado}" == "false" ]]; then
    echo "Experimento ${experimento} em curso. Acompanhe os eventos:"
    echo "  kubectl -n ${NAMESPACE} describe ${tipo} ${experimento}"
  else
    echo "Experimento ${experimento} desligado."
  fi
}

derrubar_no_compose() {
  local worker="${1:-worker-b}"
  echo "Parando o container do ${worker}."
  docker compose kill "${worker}"
  echo "Container parado. Rode 'docker compose start ${worker}' para trazê-lo de volta."
}

case "${AMBIENTE}" in
  k3s)
    if [[ "${2:-}" == "desligar" ]]; then
      alternar_no_k3s "${3:-queda-do-worker-b}" true
    else
      alternar_no_k3s "${2:-queda-do-worker-b}" false
    fi
    ;;
  compose) derrubar_no_compose "${2:-worker-b}" ;;
  *)
    echo "Ambiente desconhecido: ${AMBIENTE}. Use k3s ou compose." >&2
    exit 1
    ;;
esac

echo
echo "Acompanhe a recuperação:"
echo "  curl -s localhost:8000/workers | python3 -m json.tool"
echo "  curl -s localhost:8000/execucoes/<identificador> | python3 -m json.tool"
