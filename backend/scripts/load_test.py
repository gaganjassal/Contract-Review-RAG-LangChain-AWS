"""Stepped load test of the API: 1 -> 5 -> 10 -> 20 simulated lawyers, one minute each.

    python backend/scripts/load_test.py                  # offline server -> docs/load-results.*
    python backend/scripts/load_test.py --steps 1,5 --step-seconds 30 --out ""   # quick, no files
    python backend/scripts/load_test.py --host https://<api>   # an API that is already running

By default it starts the offline server (`e2e_server.py --seed --realistic`): real Postgres,
retrieval, cross-encoder reranker and PII redaction, with a scripted model and hashing
embeddings. So it measures this application's own cost per request - no API keys, no spend -
and not the model's latency, which dominates a real answer and is measured by the eval run.
The request mix is in backend/loadtest/locustfile.py.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import date
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
LOCUSTFILE = ROOT / "backend" / "loadtest" / "locustfile.py"
PCTS = ["50%", "95%", "99%"]


def wait_for_library(host: str, timeout: float = 600) -> int:
    """Wait until the API answers and the sample library is loaded; return the contract count."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{host}/documents", timeout=5) as r:
                n = len(json.load(r))
            if n >= 40:
                return n
        except OSError:
            pass
        time.sleep(2)
    raise SystemExit("the API did not come up with the sample library in time")


def run_step(host: str, users: int, seconds: int, workdir: Path, server: psutil.Process | None):
    prefix = workdir / f"u{users}"
    cpu: list[float] = []
    stop = threading.Event()

    def sample() -> None:  # the API server's CPU use, in % of one core
        if server is None:
            return
        procs = [server, *server.children(recursive=True)]
        for p in procs:
            p.cpu_percent(None)
        while not stop.wait(1):
            cpu.append(sum(p.cpu_percent(None) for p in procs if p.is_running()))

    t = threading.Thread(target=sample, daemon=True)
    t.start()
    cmd = [
        sys.executable, "-m", "locust", "-f", str(LOCUSTFILE), "--headless",
        "-u", str(users), "-r", str(users), "-t", f"{seconds}s", "--host", host,
        "--csv", str(prefix), "--only-summary", "--stop-timeout", "30", "--loglevel", "WARNING",
    ]  # fmt: skip
    subprocess.run(cmd, check=False, cwd=ROOT)
    stop.set()
    t.join()

    rows = {}
    with open(f"{prefix}_stats.csv", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            rows[row["Name"]] = {
                "requests": int(row["Request Count"]),
                "failures": int(row["Failure Count"]),
                "rps": round(float(row["Requests/s"]), 2),
                **{
                    f"p{p[:-1]}_ms": float(row[p]) if row[p] not in ("", "N/A") else None
                    for p in PCTS
                },
            }
    busy = sorted(cpu)
    return {
        "users": users,
        "seconds": seconds,
        "endpoints": rows,
        "server_cpu_pct": {
            "avg": round(sum(busy) / len(busy)) if busy else None,
            "p95": round(busy[int(len(busy) * 0.95) - 1]) if busy else None,
        },
    }


def markdown(result: dict) -> str:
    names = [
        "POST /ask", "POST /compare", "POST /chat", "POST /chat (first token)",
        "GET /documents", "GET /documents/{id}/clauses",
    ]  # fmt: skip
    m = result["machine"]
    out = [
        "# Load test results",
        "",
        f"Run {result['date']} at `{result['commit']}` with `backend/scripts/load_test.py`, "
        f"{result['mode']}. Machine: {m['cpus']} logical CPUs, {m['ram_gb']} GB RAM, {m['os']}, "
        "one API process (as one ECS task runs).",
        "",
        "Latency in milliseconds (p50 / p95 / p99). The model is scripted, so these are the "
        "application's own costs - retrieval, reranking, PII redaction, the database and "
        "streaming - not Claude's response time.",
        "",
    ]
    for step in result["steps"]:
        total = step["endpoints"].get("Aggregated", {})
        out += [
            f"## {step['users']} concurrent users ({step['seconds']} s)",
            "",
            f"{total.get('requests', 0)} requests, {total.get('failures', 0)} failed, "
            f"{total.get('rps', 0)} requests/s; API server CPU avg "
            f"{step['server_cpu_pct']['avg']}% (p95 {step['server_cpu_pct']['p95']}%) of one core.",
            "",
            "| Endpoint | Requests | Failed | p50 | p95 | p99 |",
            "|---|---|---|---|---|---|",
        ]
        for n in names:
            e = step["endpoints"].get(n)
            if e:
                out.append(
                    f"| `{n}` | {e['requests']} | {e['failures']} | {e['p50_ms']:.0f} | "
                    f"{e['p95_ms']:.0f} | {e['p99_ms']:.0f} |"
                )
        out.append("")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--steps", default="1,5,10,20", help="concurrent users per step")
    ap.add_argument("--step-seconds", type=int, default=60)
    ap.add_argument(
        "--host", help="an API that is already running (default: start the offline one)"
    )
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument(
        "--out", default="docs/load-results", help="path prefix for .json/.md; '' = none"
    )
    args = ap.parse_args()

    server = None
    host = args.host
    if not host:
        host = f"http://127.0.0.1:{args.port}"
        server = subprocess.Popen(
            [sys.executable, str(ROOT / "backend" / "scripts" / "e2e_server.py"),
             "--port", str(args.port), "--seed", "--realistic"],
            cwd=ROOT,
        )  # fmt: skip
    try:
        n = wait_for_library(host)
        print(f"API ready with {n} contracts; warming up", flush=True)
        urllib.request.urlopen(  # load the reranker and spaCy before measuring
            urllib.request.Request(
                f"{host}/ask",
                data=json.dumps(
                    {"question": "What is the governing law of the Skylark MSA?"}
                ).encode(),
                headers={"Content-Type": "application/json"},
            ),
            timeout=300,
        ).read()
        proc = psutil.Process(server.pid) if server else None
        with tempfile.TemporaryDirectory() as tmp:
            steps = []
            for users in [int(u) for u in args.steps.split(",")]:
                print(f"step: {users} users for {args.step_seconds} s", flush=True)
                steps.append(run_step(host, users, args.step_seconds, Path(tmp), proc))
                agg = steps[-1]["endpoints"].get("Aggregated", {})
                print(f"  {agg.get('requests')} requests, {agg.get('failures')} failed, "
                      f"p95 {agg.get('p95_ms')} ms", flush=True)  # fmt: skip
    finally:
        if server:
            for p in psutil.Process(server.pid).children(recursive=True):
                p.terminate()
            server.terminate()
            server.wait(timeout=60)

    commit = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT
    ).stdout.strip()
    result = {
        "date": date.today().isoformat(),
        "commit": commit,
        "mode": "against a running API"
        if args.host
        else "offline server: real retrieval, reranker and PII redaction; scripted model",
        "machine": {
            "cpus": os.cpu_count(),
            "ram_gb": round(psutil.virtual_memory().total / 2**30),
            "os": f"{platform.system()} {platform.release()}",
        },
        "steps": steps,
    }
    print(markdown(result))
    if args.out:
        out = ROOT / args.out
        out.with_suffix(".json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        out.with_suffix(".md").write_text(markdown(result) + "\n", encoding="utf-8")
        print(f"wrote {out.with_suffix('.json')} and .md")


if __name__ == "__main__":
    main()
