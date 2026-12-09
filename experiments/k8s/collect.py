#!/usr/bin/env python3
"""Roda na VM: a cada INTERVAL s grava uma linha JSON com o estado do namespace poi.

    python3 collect.py saida.jsonl [intervalo]
"""
import json
import subprocess
import sys
import time

out, interval = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 5


def kubectl(*args):
    res = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=20)
    return json.loads(res.stdout) if res.returncode == 0 and res.stdout else {}


def pods():
    rows = []
    for p in kubectl("get", "pods", "-n", "poi", "-o", "json").get("items", []):
        spec = p["spec"]["containers"][0].get("resources", {})
        statuses = p.get("status", {}).get("containerStatuses") or [{}]
        # com resize in-place, status.resources mostra o que está valendo de fato
        res = statuses[0].get("resources") or spec
        rows.append({
            "name": p["metadata"]["name"],
            "app": p["metadata"].get("labels", {}).get("app"),
            "phase": p["status"].get("phase"),
            "deleting": "deletionTimestamp" in p["metadata"],
            "ready": bool(statuses[0].get("ready")),
            "restarts": statuses[0].get("restartCount", 0),
            "requests": res.get("requests", {}),
            "limits": res.get("limits", {}),
            "resize": [c.get("type") for c in p["status"].get("conditions", []) if "Resize" in c.get("type", "")],
        })
    return rows


def usage():
    data = kubectl("get", "--raw", "/apis/metrics.k8s.io/v1beta1/namespaces/poi/pods")
    return {i["metadata"]["name"]: i["containers"][0]["usage"] for i in data.get("items", [])}


def node():
    data = kubectl("get", "--raw", "/apis/metrics.k8s.io/v1beta1/nodes")
    return data.get("items", [{}])[0].get("usage", {})


def hpas():
    return [{
        "name": h["metadata"]["name"],
        "current": h["status"].get("currentReplicas"),
        "desired": h["status"].get("desiredReplicas"),
        "metrics": h["status"].get("currentMetrics"),
    } for h in kubectl("get", "hpa", "-n", "poi", "-o", "json").get("items", [])]


def vpas():
    return [{
        "name": v["metadata"]["name"],
        "recommendation": (v.get("status", {}).get("recommendation") or {}).get("containerRecommendations"),
    } for v in kubectl("get", "vpa", "-n", "poi", "-o", "json").get("items", [])]


with open(out, "a") as f:
    while True:
        start = time.time()
        tick = {"t": round(start, 1), "pods": pods(), "usage": usage(), "node": node(), "hpa": hpas(), "vpa": vpas()}
        f.write(json.dumps(tick) + "\n")
        f.flush()
        time.sleep(max(0, interval - (time.time() - start)))
