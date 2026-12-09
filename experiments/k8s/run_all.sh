#!/usr/bin/env bash
#   experiments/k8s/run_all.sh [apps...]
# Roda os cinco cenários de cada app (pula os que já têm resultado) e no fim devolve o
# cluster ao estado da atividade 5.1.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/experiments/k8s/config.env"
if [ $# -gt 0 ]; then APPS=("$@"); else APPS=(cpu memory io); fi

for app in "${APPS[@]}"; do
  for policy in baseline hpa-conservador hpa-agressivo vpa-inplace vpa-recreate; do
    if [ -f "$ROOT/results/k8s/$app/$policy/meta.json" ]; then
      echo "pulando $app/$policy (já existe)"; continue
    fi
    "$ROOT/experiments/k8s/run_scenario.sh" "$app" "$policy" || echo "FALHOU: $app/$policy"
  done
done

echo "restaurando o estado da 5.1"
ssh -p "$SSH_PORT" "$SSH_HOST" 'bash ~/poi-exp/reset.sh'
