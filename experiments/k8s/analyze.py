#!/usr/bin/env python3
"""Junta a saída do k6 e do coletor de cada cenário, gera o resumo e os gráficos.

    uv run --no-project --with matplotlib python experiments/k8s/analyze.py results/k8s
"""
import csv
import gzip
import json
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

POLICIES = ["baseline", "hpa-conservador", "hpa-agressivo", "vpa-inplace", "vpa-recreate"]
LABELS = {
    "baseline": "Sem autoscaler",
    "hpa-conservador": "HPA conservador",
    "hpa-agressivo": "HPA agressivo",
    "vpa-inplace": "VPA in-place",
    "vpa-recreate": "VPA recreate",
}
COLORS = {
    "baseline": "#6b7280",
    "hpa-conservador": "#2563eb",
    "hpa-agressivo": "#0891b2",
    "vpa-inplace": "#d97706",
    "vpa-recreate": "#dc2626",
}
BIN = 10


def cpu_m(value):
    if not value:
        return 0.0
    if value.endswith("n"):
        return int(value[:-1]) / 1e6
    if value.endswith("u"):
        return int(value[:-1]) / 1e3
    if value.endswith("m"):
        return float(value[:-1])
    return float(value) * 1000


def mem_mi(value):
    if not value:
        return 0.0
    units = {"Ki": 1 / 1024, "Mi": 1, "Gi": 1024, "k": 1e3 / 2**20, "M": 1e6 / 2**20, "G": 1e9 / 2**20}
    for suffix, factor in units.items():
        if value.endswith(suffix):
            return float(value[: -len(suffix)]) * factor
    return float(value) / 2**20


def stages(meta):
    """Lista de (início, fim, taxa) em segundos desde o início da carga, sem a rampa de 5 s
    que antecede cada degrau (nela a taxa ainda está mudando)."""
    out, t = [], 0
    for item in meta["stages"].split(","):
        rate, dur = item.split(":")
        dur = int(dur.rstrip("s"))
        out.append((t + 5, t + 5 + dur, int(rate)))
        t += dur + 5
    return out


def percentile(values, q):
    if not values:
        return math.nan
    values = sorted(values)
    k = (len(values) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def load_k6(path, start):
    # o k6 registra a requisição quando ela termina; atribuímos ao instante de envio, para que a fila
    # acumulada num degrau sobrecarregado não apareça como vazão do degrau seguinte
    reqs = []  # (t de envio, duração ms, falhou, endpoint, status)
    pending = {}
    with gzip.open(path, "rt", newline="") as f:
        for row in csv.DictReader(f):
            name = row["metric_name"]
            if name not in ("http_req_duration", "http_req_failed"):
                continue
            t = float(row["timestamp"]) - start
            key = (row["timestamp"], row["url"], row["name"])
            entry = pending.setdefault(key, {})
            entry["t"] = t
            entry["ep"], entry["status"] = row["name"], row["status"]
            entry[name] = float(row["metric_value"])
            if "http_req_duration" in entry and "http_req_failed" in entry:
                dur = entry["http_req_duration"]
                reqs.append((t - dur / 1000, dur, entry["http_req_failed"] > 0, entry["ep"], entry["status"]))
                del pending[key]
    return reqs


def load_cluster(path, app, start):
    ticks = []
    for line in open(path):
        tick = json.loads(line)
        pods = [p for p in tick["pods"] if p["app"] == app and p["phase"] == "Running" and not p["deleting"]]
        names = {p["name"] for p in pods}
        usage = {k: v for k, v in tick["usage"].items() if k in names}
        vpa = next((v["recommendation"] for v in tick["vpa"] if v["recommendation"]), None)
        ticks.append({
            "t": tick["t"] - start,
            "replicas": sum(p["ready"] for p in pods),
            "pods": len(pods),
            "cpu_used": sum(cpu_m(u.get("cpu")) for u in usage.values()),
            "mem_used": sum(mem_mi(u.get("memory")) for u in usage.values()),
            "cpu_req": sum(cpu_m(p["requests"].get("cpu")) for p in pods),
            "mem_req": sum(mem_mi(p["requests"].get("memory")) for p in pods),
            "cpu_lim_pod": max((cpu_m(p["limits"].get("cpu")) for p in pods), default=0),
            "restarts": sum(p["restarts"] for p in tick["pods"] if p["app"] == app),
            "vpa_cpu": cpu_m(vpa[0]["target"]["cpu"]) if vpa else math.nan,
            "vpa_mem": mem_mi(vpa[0]["target"]["memory"]) if vpa else math.nan,
            "node_cpu": cpu_m(tick["node"].get("cpu")),
        })
    return ticks


def bins(reqs, end):
    out = []
    for b in range(0, int(end) + BIN, BIN):
        window = [r for r in reqs if b <= r[0] < b + BIN]
        if not window:
            out.append((b, 0.0, math.nan, math.nan))
            continue
        ok = [r[1] for r in window if not r[2]]
        out.append((b, len(ok) / BIN, percentile(ok, 0.95), 100 * sum(r[2] for r in window) / len(window)))
    return out


def cache_miss(reqs):
    # app memory: GET de chave que outra réplica guardou (ou que se perdeu num reinício) volta 404
    answered = [r[4] for r in reqs if r[3] == "cache_get" and r[4] in ("200", "404")]
    return 100 * answered.count("404") / len(answered) if answered else math.nan


def summarize(scenario):
    rows = []
    reqs, ticks = scenario["reqs"], scenario["ticks"]
    for i, (s, e, rate) in enumerate(scenario["stages"]):
        window = [r for r in reqs if s <= r[0] < e]
        ok = [r[1] for r in window if not r[2]]
        tw = [t for t in ticks if s <= t["t"] < e]
        mean = lambda key: sum(t[key] for t in tw) / len(tw) if tw else math.nan
        rows.append({
            "stage": i + 1,
            "rate_target": rate,
            "throughput_rps": len(ok) / (e - s),
            "p50_ms": percentile(ok, 0.5),
            "p95_ms": percentile(ok, 0.95),
            "errors_pct": 100 * sum(r[2] for r in window) / len(window) if window else math.nan,
            "cache_miss_pct": cache_miss(window),
            "replicas_avg": mean("replicas"),
            "replicas_max": max((t["replicas"] for t in tw), default=math.nan),
            "cpu_used_m": mean("cpu_used"),
            "cpu_req_m": mean("cpu_req"),
            "mem_used_mi": mean("mem_used"),
            "mem_req_mi": mean("mem_req"),
        })
    return rows


def load(root):
    data = {}
    for meta_path in sorted(root.glob("*/*/meta.json")):
        meta = json.loads(meta_path.read_text())
        d = meta_path.parent
        start, end = meta["load_start"], meta["load_end"]
        scenario = {
            "meta": meta,
            "stages": stages(meta),
            "reqs": load_k6(d / "k6_raw.csv.gz", start),
            "ticks": load_cluster(d / "cluster.jsonl", meta["app"], start),
            "duration": end - start,
        }
        scenario["bins"] = bins(scenario["reqs"], scenario["duration"])
        scenario["summary"] = summarize(scenario)
        data.setdefault(meta["app"], {})[meta["policy"]] = scenario
    return data


def shade(ax, scenario):
    for i, (s, e, rate) in enumerate(scenario["stages"]):
        if i % 2:
            ax.axvspan(s / 60, e / 60, color="#f3f4f6", zorder=0)


def timeline(app, scenarios, out):
    fig, axes = plt.subplots(5, 1, figsize=(8, 11), sharex=True)
    ref = next(iter(scenarios.values()))
    for ax in axes:
        shade(ax, ref)
    target_x, target_y = [], []
    for s, e, rate in ref["stages"]:
        target_x += [s / 60, e / 60]
        target_y += [rate, rate]
    axes[0].plot(target_x, target_y, color="black", lw=1, ls="--", label="Demanda (req/s)")
    for policy, sc in scenarios.items():
        kw = dict(color=COLORS[policy], lw=1.4, label=LABELS[policy])
        b = sc["bins"]
        axes[0].plot([x[0] / 60 for x in b], [x[1] for x in b], **kw)
        axes[1].plot([x[0] / 60 for x in b], [x[2] for x in b], **kw)
        axes[2].plot([x[0] / 60 for x in b], [x[3] for x in b], **kw)
        tk = sc["ticks"]
        axes[3].step([t["t"] / 60 for t in tk], [t["replicas"] for t in tk], where="post", **kw)
        axes[4].plot([t["t"] / 60 for t in tk], [t["cpu_req"] for t in tk], **kw)
        axes[4].plot([t["t"] / 60 for t in tk], [t["cpu_used"] for t in tk], color=COLORS[policy], lw=0.8, ls=":")
    axes[0].set_ylabel("Vazão com sucesso (req/s)")
    axes[1].set_ylabel("Latência p95 (ms)")
    axes[1].set_yscale("log")
    axes[2].set_ylabel("Erros (%)")
    axes[3].set_ylabel("Réplicas prontas")
    axes[4].set_ylabel("CPU (milicores)")
    axes[4].set_xlabel("Tempo desde o início da carga (min)")
    axes[4].text(0.01, 0.95, "linha cheia: CPU reservada (requests)  ·  pontilhada: CPU usada",
                 transform=axes[4].transAxes, fontsize=8, va="top", color="#374151")
    for ax in axes:
        ax.grid(alpha=0.3)
        ax.set_xlim(left=-0.5)
    axes[0].legend(fontsize=8, ncol=3, loc="upper left")
    fig.suptitle(f"Aplicação {app}: comportamento ao longo do tempo", fontsize=12)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def memory_timeline(app, scenarios, out):
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ref = next(iter(scenarios.values()))
    shade(ax, ref)
    for policy, sc in scenarios.items():
        tk = sc["ticks"]
        ax.plot([t["t"] / 60 for t in tk], [t["mem_req"] for t in tk], color=COLORS[policy], lw=1.4, label=LABELS[policy])
        ax.plot([t["t"] / 60 for t in tk], [t["mem_used"] for t in tk], color=COLORS[policy], lw=0.8, ls=":")
    ax.set_ylabel("Memória (MiB)")
    ax.set_xlabel("Tempo desde o início da carga (min)")
    ax.set_title(f"Aplicação {app}: memória reservada (cheia) e usada (pontilhada)", fontsize=11)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, ncol=3)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def bars(app, scenarios, out):
    policies = [p for p in POLICIES if p in scenarios]
    nstages = len(next(iter(scenarios.values()))["stages"])
    rates = [s[2] for s in next(iter(scenarios.values()))["stages"]]
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
    width = 0.8 / len(policies)
    for k, policy in enumerate(policies):
        summ = scenarios[policy]["summary"]
        xs = [i + (k - (len(policies) - 1) / 2) * width for i in range(nstages)]
        axes[0].bar(xs, [r["p95_ms"] for r in summ], width, color=COLORS[policy], label=LABELS[policy])
        axes[1].bar(xs, [r["throughput_rps"] / r["rate_target"] * 100 for r in summ], width, color=COLORS[policy])
        axes[2].bar(xs, [r["cpu_req_m"] for r in summ], width, color=COLORS[policy])
    ticks = [f"{i + 1}\n{r} req/s" for i, r in enumerate(rates)]
    for ax, title in zip(axes, ["Latência p95 (ms)", "Atendidas com sucesso (% da demanda)", "CPU reservada média (m)"]):
        ax.set_xticks(range(nstages))
        ax.set_xticklabels(ticks, fontsize=8)
        ax.set_title(title, fontsize=10)
        ax.grid(axis="y", alpha=0.3)
    axes[0].set_yscale("log")
    axes[0].legend(fontsize=7)
    fig.suptitle(f"Aplicação {app}: comparação por degrau de demanda", fontsize=12)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "results/k8s")
    data = load(root)
    rows = []
    for app, scenarios in data.items():
        ordered = {p: scenarios[p] for p in POLICIES if p in scenarios}
        timeline(app, ordered, root / f"{app}_tempo.png")
        memory_timeline(app, ordered, root / f"{app}_memoria.png")
        bars(app, ordered, root / f"{app}_degraus.png")
        for policy, sc in ordered.items():
            reqs = sc["reqs"]
            ok = [r[1] for r in reqs if not r[2]]
            tk = sc["ticks"]
            dt = (tk[1]["t"] - tk[0]["t"]) if len(tk) > 1 else 5
            during = [t for t in tk if 0 <= t["t"] <= sc["duration"]]
            restarts = (tk[-1]["restarts"] - tk[0]["restarts"]) if tk else 0
            for r in sc["summary"]:
                rows.append({"app": app, "policy": policy, **{k: round(v, 2) if isinstance(v, float) else v for k, v in r.items()}})
            rows.append({
                "app": app, "policy": policy, "stage": "total",
                "rate_target": "", "throughput_rps": round(len(ok) / sc["duration"], 2),
                "p50_ms": round(percentile(ok, 0.5), 1), "p95_ms": round(percentile(ok, 0.95), 1),
                "errors_pct": round(100 * sum(r[2] for r in reqs) / len(reqs), 2) if reqs else "",
                "cache_miss_pct": round(cache_miss(reqs), 1),
                "replicas_avg": round(sum(t["replicas"] for t in during) / len(during), 2) if during else "",
                "replicas_max": max((t["replicas"] for t in during), default=""),
                "cpu_used_m": round(sum(t["cpu_used"] for t in during) / len(during), 1) if during else "",
                "cpu_req_m": round(sum(t["cpu_req"] for t in during) / len(during), 1) if during else "",
                "mem_used_mi": round(sum(t["mem_used"] for t in during) / len(during), 1) if during else "",
                "mem_req_mi": round(sum(t["mem_req"] for t in during) / len(during), 1) if during else "",
                "restarts": restarts,
                "cpu_core_min": round(sum(t["cpu_req"] for t in during) * dt / 1000 / 60, 2),
            })
    fields = ["app", "policy", "stage", "rate_target", "throughput_rps", "p50_ms", "p95_ms", "errors_pct",
              "cache_miss_pct", "replicas_avg", "replicas_max", "cpu_used_m", "cpu_req_m", "mem_used_mi", "mem_req_mi",
              "restarts", "cpu_core_min"]
    with open(root / "summary.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows({k: ("" if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()} for r in rows)
    print(f"{len(rows)} linhas em {root / 'summary.csv'}")


if __name__ == "__main__":
    main()
