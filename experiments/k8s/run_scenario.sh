#!/usr/bin/env bash
#   experiments/k8s/run_scenario.sh <cpu|memory|io> <baseline|hpa-conservador|hpa-agressivo|vpa-inplace|vpa-recreate>
# Roda nesta máquina: prepara o cluster por SSH, gera a carga com o k6 pelo balanceador e
# traz as métricas coletadas na VM. Saída em results/k8s/<app>/<política>/.
set -euo pipefail
[ $# -eq 2 ] || { sed -n '2p' "$0"; exit 1; }
APP="$1" POLICY="$2"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/experiments/k8s/config.env"

OUT="$ROOT/results/k8s/$APP/$POLICY"
rm -rf "$OUT" && mkdir -p "$OUT"
STAGES_VAR="STAGES_${APP^^}"
STAGES="${!STAGES_VAR}"
PORT_VAR="PORT_${APP^^}"

remote() { ssh -o ServerAliveInterval=20 -p "$SSH_PORT" "$SSH_HOST" "$@"; }
log() { echo "[$(date +%H:%M:%S)] $APP/$POLICY: $*"; }

log "copiando manifestos e coletor para a VM"
remote "mkdir -p ~/poi-exp/runs"
scp -q -P "$SSH_PORT" -r "$ROOT/k8s" "$ROOT/experiments/k8s/collect.py" "$ROOT/experiments/k8s/reset.sh" "$SSH_HOST:poi-exp/"

log "voltando ao estado inicial (1 réplica, recursos da 5.1, sem autoscaler)"
remote "bash ~/poi-exp/reset.sh $APP" >/dev/null

if [ "$POLICY" != baseline ]; then
  log "aplicando k8s/autoscaling/$APP/$POLICY.yaml"
  remote "kubectl apply -f ~/poi-exp/k8s/autoscaling/$APP/$POLICY.yaml"
fi

RUN="$APP-$POLICY-$(date +%s)"
remote "nohup python3 ~/poi-exp/collect.py ~/poi-exp/runs/$RUN.jsonl $COLLECT_INTERVAL >/dev/null 2>&1 & echo \$! > ~/poi-exp/runs/$RUN.pid"
log "coletor iniciado; ${WARMUP}s de repouso antes da carga"
sleep "$WARMUP"

START=$(date +%s)
log "carga: $STAGES"
STAGES="$STAGES" RAW=1 ALLOC_MB="$ALLOC_MB" "$ROOT/loadtest/run_k6.sh" "$APP" 1 1s "$OUT" "http://$LB_IP:${!PORT_VAR}" | tee "$OUT/k6.txt"
END=$(date +%s)

log "${COOLDOWN}s de observação depois da carga"
sleep "$COOLDOWN"
remote bash -s <<REMOTE
kill \$(cat ~/poi-exp/runs/$RUN.pid)
kubectl -n poi get events --sort-by=.lastTimestamp > ~/poi-exp/runs/$RUN.events.txt
kubectl -n poi describe hpa > ~/poi-exp/runs/$RUN.hpa.txt 2>&1
kubectl -n poi get vpa -o yaml > ~/poi-exp/runs/$RUN.vpa.yaml 2>&1
kubectl -n poi get pods -o wide > ~/poi-exp/runs/$RUN.pods.txt
REMOTE
scp -q -P "$SSH_PORT" "$SSH_HOST:poi-exp/runs/$RUN.jsonl" "$OUT/cluster.jsonl"
for ext in events.txt hpa.txt vpa.yaml pods.txt; do
  scp -q -P "$SSH_PORT" "$SSH_HOST:poi-exp/runs/$RUN.$ext" "$OUT/$ext"
done
cat > "$OUT/meta.json" <<JSON
{"app": "$APP", "policy": "$POLICY", "stages": "$STAGES", "load_start": $START, "load_end": $END, "alloc_mb": "$ALLOC_MB"}
JSON
log "pronto: $OUT"
