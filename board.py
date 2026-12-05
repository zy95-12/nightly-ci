#!/usr/bin/env python3
"""Build the dashboard's digitalmate-bench-gaia-165/v2 file from one Nullius GAIA job.

Runs under an interpreter that has pyarrow (nightly.py picks the GAIA driver venv).
Writes the v2 file and, beside it, ``<out>.entry.json``: the row runs.json needs for this run.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import json
import os
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
META_GLOBS = [
    "/root/.local/share/nullius/standard/upstreams/gaia/*/.gaia-cache/"
    "hub/datasets--gaia-benchmark--GAIA/snapshots/*/2023/validation/metadata.parquet",
    "/root/.local/share/nullius/standard/upstreams/gaia/*/.gaia-cache/"
    "datasets/parquet/default-*/0.0.0/*/parquet-train.arrow",
]


def metadata() -> list[dict]:
    """The GAIA validation split: 165 rows with their annotations."""
    paths = [p for pattern in META_GLOBS for p in glob.glob(pattern)]
    if not paths:
        raise SystemExit("no GAIA metadata copy under .gaia-cache")
    import pyarrow as pa
    import pyarrow.parquet as pq

    for path in sorted(paths):
        try:
            if path.endswith(".parquet"):
                rows = pq.read_table(path).to_pylist()
            else:
                with open(path, "rb") as fh:
                    try:
                        rows = pa.ipc.open_stream(fh).read_all().to_pylist()
                    except pa.ArrowInvalid:
                        fh.seek(0)
                        rows = pa.ipc.open_file(fh).read_all().to_pylist()
        except Exception:
            continue
        if len(rows) == 165 and "Annotator Metadata" in rows[0]:
            return rows
    raise SystemExit("no 165-row GAIA validation table under .gaia-cache")


def millis(start: str | None, end: str | None) -> int | None:
    try:
        return int((dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(start)).total_seconds() * 1000)
    except Exception:
        return None


def local(ts: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts).astimezone(TZ)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--target", required=True, help="main | release, for the report's wording")
    ap.add_argument("--sha", required=True)
    ap.add_argument("--client", required=True)
    ap.add_argument("--backend", required=True)
    ap.add_argument("--note", default="")
    ap.add_argument("--classification-note", default="")
    a = ap.parse_args()

    rows = metadata()
    rows.sort(key=lambda r: r["task_id"])
    meta = {}
    for i, r in enumerate(rows):
        tid = f"GAIA-VAL-{hashlib.sha256(r['task_id'].encode()).hexdigest()[:10].upper()}-{i + 1:02d}"
        ann = r.get("Annotator Metadata") or {}

        def num(key: str) -> int | None:
            try:
                return int(str(ann.get(key, "")).strip())
            except Exception:
                return None

        meta[tid] = {"task_id": r["task_id"], "level": int(float(r["Level"])),
                     "tools": num("Number of tools"), "steps": num("Number of steps"),
                     "hasFile": bool(r.get("file_name"))}
    by_uuid = {v["task_id"]: k for k, v in meta.items()}

    tasks, starts, ends = [], [], []
    for path in glob.glob(os.path.join(a.job, "*/result.json")):
        d = json.load(open(path))
        uuid = (d.get("task_name") or "").split("/")[-1]
        tid = by_uuid.get(uuid)
        if not tid:
            continue
        reward = (d.get("verifier_result") or {}).get("rewards", {}).get("reward")
        exc = ((d.get("exception_info") or {}).get("exception_type") or "")
        execution = d.get("agent_execution") or {}
        if execution.get("started_at"):
            starts.append(execution["started_at"])
        if execution.get("finished_at"):
            ends.append(execution["finished_at"])
        agent = d.get("agent_result") or {}
        m = meta[tid]
        if reward == 1.0:
            bucket, reason = "PASS", None
        elif exc:
            bucket, reason = "ERROR", exc
        else:
            trajectory = os.path.join(os.path.dirname(path), "agent", "trajectory.json")
            answered = False
            if os.path.exists(trajectory):
                try:
                    steps = json.load(open(trajectory)).get("steps") or []
                    messages = [s["message"] for s in steps if s.get("source") == "agent"]
                    answered = bool(messages) and "FINAL ANSWER" in messages[-1].upper()
                except Exception:
                    pass
            bucket, reason = "FAIL", ("wrong-answer" if answered else "no-final-answer")
        tasks.append({"id": tid, "level": m["level"], "bucket": bucket, "reason": reason,
                      "durationMs": millis(execution.get("started_at"), execution.get("finished_at")),
                      "type": "纯推理" if (m["tools"] or 0) == 0 else "工具/检索",
                      "steps": m["steps"], "tools": m["tools"], "hasFile": m["hasFile"],
                      "calls": agent.get("n_model_calls"),
                      "tokensIn": agent.get("n_input_tokens"), "tokensOut": agent.get("n_output_tokens")})

    tasks.sort(key=lambda x: x["id"])
    buckets = {"PASS": 0, "ERROR": 0, "FAIL": 0, "NOT_RUN": 0}
    fail = {}
    for t in tasks:
        buckets[t["bucket"]] += 1
        if t["bucket"] in ("FAIL", "ERROR"):
            fail[t["reason"]] = fail.get(t["reason"], 0) + 1
    n, passed = len(tasks), buckets["PASS"]
    judged = n - buckets["NOT_RUN"] - buckets["ERROR"]
    latencies = sorted(t["durationMs"] for t in tasks if t["durationMs"])

    groups = {}
    for t in tasks:
        g = groups.setdefault(t["type"], {"key": t["type"], "n": 0, "passed": 0, "judged": 0,
                                          "notRun": 0, "errors": 0})
        g["n"] += 1
        g["passed"] += t["bucket"] == "PASS"
        g["judged"] += t["bucket"] in ("PASS", "FAIL")
        g["errors"] += t["bucket"] == "ERROR"
        g["notRun"] += t["bucket"] == "NOT_RUN"
    for g in groups.values():
        g["raw"] = round(g["passed"] / g["n"], 3) if g["n"] else 0
        g["product"] = round(g["passed"] / g["judged"], 3) if g["judged"] else 0

    window = "—"
    if starts and ends:
        window = (f"{local(min(starts)).strftime('%Y-%m-%d %H:%M')} → "
                  f"{local(max(ends)).strftime('%Y-%m-%d %H:%M')} (Asia/Shanghai)")

    out = {
        "schema": "digitalmate-bench-gaia-165/v2",
        "runId": a.run_id,
        "benchmark": "GAIA validation (165 tasks)",
        "split": "validation",
        "official_leaderboard": False,
        "window": window,
        "image": "nullius/base:ede782af55a8 · nullius-eval 0.1.1",
        "source_commit": a.sha,
        "client_commit": a.client,
        "runner_commit": "nullius standard run · container · -j 4 · timeout agent=1800s",
        "sealed_tag": "",
        "backend": a.backend,
        "trials": 1,
        "raw": {"pass": passed, "n": n, "rate": round(passed / n, 3) if n else 0},
        "product": {"pass": passed, "den": judged, "rate": round(passed / judged, 3) if judged else 0},
        "buckets": buckets,
        "not_run": {},
        "fail": fail,
        "latency_ms": {"p50": latencies[len(latencies) // 2] if latencies else None,
                       "p95": latencies[int(len(latencies) * 0.95) - 1] if len(latencies) > 1
                       else (latencies[0] if latencies else None), "n": len(latencies)},
        "classification_note": a.classification_note,
        "groups": {"type": [groups[k] for k in sorted(groups)]},
        "tasks": tasks,
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(out, open(a.out, "w"), ensure_ascii=False, indent=1)

    entry = {
        "id": a.run_id,
        "label": a.label,
        "file": os.path.basename(a.out),
        "window": window,
        "note": a.note,
        "raw": f"{passed}/{n}",
        "rate": out["raw"]["rate"],
        "product": out["product"]["rate"],
        "byType": {g["key"]: g["product"] for g in out["groups"]["type"]},
        "date": (local(max(ends)) if ends else dt.datetime.now(TZ)).strftime("%Y-%m-%d"),
        "commit": a.sha[:12],
    }
    json.dump(entry, open(a.out + ".entry.json", "w"), ensure_ascii=False, indent=1)
    print(json.dumps({"out": a.out, "raw": out["raw"], "product": out["product"],
                      "buckets": buckets, "fail": fail, "window": window, "entry": entry},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
