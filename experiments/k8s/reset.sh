#!/usr/bin/env bash
#   bash ~/poi-exp/reset.sh [app]
# Roda na VM. Devolve o namespace poi ao estado da 5.1, sem autoscaler; com [app], deixa esse
# app com 1 réplica para o próximo cenário. Todos os pods são recriados: um pod que o VPA
# redimensionou (ou que ficou em Pending por não caber no nó) manteria os recursos alterados
# e roubaria capacidade dos cenários seguintes.
set -euo pipefail
cd ~/poi-exp
APP="${1:-}"

kubectl -n poi delete hpa,vpa --all --wait >/dev/null
kubectl -n poi delete verticalpodautoscalercheckpoints --all >/dev/null
# o recommender guarda o histórico em memória: reiniciar evita herdar o cenário anterior
kubectl -n kube-system rollout restart deployment/vpa-recommender >/dev/null
kubectl -n kube-system rollout status deployment/vpa-recommender --timeout=120s >/dev/null
sleep 5  # dá tempo de o admission controller esquecer os VPAs removidos

kubectl apply -R -f k8s/cpu -f k8s/memory -f k8s/io >/dev/null
if [ -n "$APP" ]; then
  KIND=deployment; [ "$APP" = io ] && KIND=statefulset
  kubectl -n poi scale "$KIND/$APP" --replicas=1 >/dev/null
fi
kubectl -n poi delete pods --all --wait >/dev/null
sleep 5
kubectl -n poi wait --for=condition=Ready pod --all --timeout=300s >/dev/null
if [ -n "$APP" ]; then
  until [ "$(kubectl -n poi get pods -l app="$APP" --no-headers | wc -l)" = 1 ]; do sleep 3; done
fi
kubectl -n poi get pods -o custom-columns=POD:.metadata.name,STATUS:.status.phase,CPU:.spec.containers[0].resources.requests.cpu,MEM:.spec.containers[0].resources.requests.memory
