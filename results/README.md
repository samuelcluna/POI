# Resultados

Gerado por `experiments/run_experiment.sh`.

```
results/<app>/<vcpus>cpu_<mem>mb/<demanda>rps/
  k6_summary.json   latência (avg, min, p50, p90, p95, p99, max em ms), vazão, taxa de erro
  vm_metrics.csv    uma amostra por segundo do uso de recursos dentro da VM
  meta.json         cenário, demanda alvo e horário de início/fim (epoch)
  k6_raw.csv.gz     todas as amostras do k6 (somente com RAW=1)
results/<app>/summary.csv   uma linha por (cenário, demanda), com tudo agregado
```

## Colunas de `summary.csv`

| Coluna | Significado |
|---|---|
| `cpus`, `mem_mb` | provisionamento do cenário |
| `rate_target` | demanda aplicada (req/s) |
| `throughput_rps` | requisições encerradas por segundo, incluindo as que deram erro ou timeout |
| `goodput_rps` | vazão útil: requisições respondidas com sucesso por segundo |
| `error_rate` | fração de requisições com erro ou timeout (30 s) |
| `dropped_iterations` | requisições que o gerador não conseguiu disparar por falta de VUs livres |
| `latency_*_ms` | tempo de resposta |
| `cpu_avg_pct`, `cpu_max_pct` | uso de CPU da VM (100% = todas as vCPUs ocupadas) |
| `iowait_avg_pct` | tempo de CPU esperando IO |
| `mem_used_*_mb`, `swap_used_max_mb` | memória em uso (total − disponível) e swap |
| `disk_*_avg_bytes_s` | bytes lidos/escritos em disco por segundo |
| `proc_cpu_avg_pct` | CPU dos processos da aplicação (100% = uma vCPU) |
| `proc_rss_max_mb` | memória residente dos processos da aplicação |

`vm_metrics.csv` traz as mesmas grandezas por segundo, além do uso de cada vCPU (`cpuN_pct`).
Para regenerar o `summary.csv`: `python3 experiments/summarize.py results/<app>`.
Para gerar os gráficos em `results/<app>/figures/`: `uv run --no-project --with matplotlib python experiments/plot.py results/<app>`.

## Autoescalonamento no Kubernetes (atividade 5.2)

Gerado por `experiments/k8s/run_all.sh` (um cenário: `experiments/k8s/run_scenario.sh <app> <política>`).
Os gráficos e o `summary.csv` saem de `uv run --no-project --with matplotlib python experiments/k8s/analyze.py results/k8s`.

```
results/k8s/<app>/<política>/      política: baseline, hpa-conservador, hpa-agressivo, vpa-inplace, vpa-recreate
  k6_raw.csv.gz     todas as requisições (instante, duração, endpoint, status)
  k6_summary.json   resumo do k6
  cluster.jsonl     a cada 5 s: pods (pronto, reinícios, requests/limits efetivos), uso do metrics-server, HPA e VPA
  events.txt        eventos do namespace poi ao fim do cenário (a última hora)
  hpa.txt, vpa.yaml estado final do HPA e do VPA
  meta.json         app, política, degraus e horário de início/fim da carga (epoch)
results/k8s/<app>_tempo.png      vazão, p95, erros, réplicas e CPU ao longo do tempo
results/k8s/<app>_degraus.png    p95, % da demanda atendida e CPU reservada por degrau
results/k8s/<app>_memoria.png    memória reservada e usada ao longo do tempo
results/k8s/summary.csv          uma linha por (app, política, degrau) e uma de total
```

| Coluna | Significado |
|---|---|
| `stage`, `rate_target` | degrau e demanda (req/s); as médias descartam os 5 s de rampa |
| `throughput_rps` | requisições bem-sucedidas por segundo, contadas no instante de envio |
| `p50_ms`, `p95_ms` | latência das requisições bem-sucedidas |
| `errors_pct` | requisições com timeout (30 s), erro de conexão ou status 5xx |
| `cache_miss_pct` | memory: `GET /cache` respondidos com 404 |
| `replicas_avg`, `replicas_max` | réplicas prontas |
| `cpu_used_m`, `cpu_req_m` | CPU usada (metrics-server) e reservada (soma dos requests), em milicores |
| `mem_used_mi`, `mem_req_mi` | idem para memória, em MiB |
| `restarts` | reinícios de container nos pods que existiam no fim do cenário |
| `cpu_core_min` | CPU reservada integrada durante a carga |
