#!/usr/bin/env bash
# Roda dentro da VM: metrics-server (base do HPA) e VPA.
set -euo pipefail
VPA_TAG=vertical-pod-autoscaler-1.8.1

minikube addons enable metrics-server
# o addon coleta a cada 60 s; 15 s deixa o HPA e o VPA enxergarem a carga mais cedo
kubectl -n kube-system patch deployment metrics-server --type=json -p \
  '[{"op":"replace","path":"/spec/template/spec/containers/0/args/4","value":"--metric-resolution=15s"}]'
kubectl -n kube-system rollout status deployment/metrics-server

if [ ! -d ~/autoscaler ]; then
  git clone --depth 1 --branch "$VPA_TAG" --filter=blob:none --sparse https://github.com/kubernetes/autoscaler.git ~/autoscaler
  git -C ~/autoscaler sparse-checkout set vertical-pod-autoscaler
  # o vpa-up.sh faz checkout da tag, que o clone raso não cria
  git -C ~/autoscaler fetch --depth 1 origin tag "$VPA_TAG"
fi
~/autoscaler/vertical-pod-autoscaler/hack/vpa-up.sh

kubectl -n kube-system get pods | grep -E 'metrics-server|vpa-'
