#!/usr/bin/env python3
"""Three-line run report for the GAIA release benchmark.

The nightly publishes each run as a board JSON (``dm-<target>-<stamp>.json``) with one entry
per task.  This module turns two consecutive runs plus a pass@3 noise baseline into the
short report the bench page shows above the KPI cards:

1. this run's metrics (buckets, raw/product, p50);
2. the change against the previous run, including task-level flips (not-pass -> pass and
   pass -> not-pass);
3. whether that change is within the run-to-run spread measured by previous pass@3 series
   (three serial trials of the same commit), so a normal night is not mistaken for a
   regression and a real jump is not waved away.

The report is data-only: it is written into the run JSON and the ``runs.json`` entry; the
board page decides how to render it.  Kept import-light so nightly.py can use it directly.

Usage (inspect one run, without publishing):
    runreport.py --run state/release/dm-release-20261202-1814.json \
        --state-dir state/release --target release

Refresh the pass@3 noise baseline after another same-commit three-run series:
    runreport.py --update-pass3 --target release --state-dir state/release \
        --series-label 2026-12-03 --series-commit abcdef123456 \
        --job <root>/dm-nightly/jobs/release/release-20261203-0400 \
        --job <root>/dm-nightly/jobs/release/release-20261203-trial2 \
        --job <root>/dm-nightly/jobs/release/release-20261203-trial3
"""
from __future__ import annotations

import argparse
import json
import statistics
from datetime import datetime
from pathlib import Path

SCHEMA = "digitalmate.bench.run-report/v1"
PASS3_SCHEMA = "digitalmate.bench.pass3-noise/v1"

# Used only until state/<target>/pass3.json exists.  This is the spread the 2026-12-01
# pass@3 study measured (63.0%-69.1% over three serial trials of one commit), i.e. +-6pp.
DEFAULT_NOISE = {
    "band_pp": 6.0,
    "sigma_pp": 3.0,
    "range_pp": 6.0,
    "basis": "默认 ±6pp（2026-12-01 pass@3 实测）",
    "source": "default",
}

# A task that is not PASS in the previous run and PASS now (and the reverse) drives line 2.
NOT_PASS = {"FAIL", "ERROR", "NOT_RUN"}


def _load(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def _buckets(doc: dict) -> dict[str, str]:
    out = {}
    for task in doc.get("tasks") or []:
        tid = task.get("id")
        if tid:
            out[str(tid)] = str(task.get("bucket") or "NOT_RUN").upper()
    return out


def _counts(doc: dict) -> dict:
    buckets = doc.get("buckets") or {}
    tasks = doc.get("tasks") or []
    n = int((doc.get("raw") or {}).get("n") or len(tasks))
    passed = int((doc.get("raw") or {}).get("pass") or buckets.get("PASS") or 0)
    fail = int(buckets.get("FAIL") or 0)
    error = int(buckets.get("ERROR") or 0)
    not_run = int(buckets.get("NOT_RUN") or 0)
    judged = n - not_run - error
    return {
        "n": n,
        "pass": passed,
        "fail": fail,
        "error": error,
        "notRun": not_run,
        "judged": judged,
        "raw": passed / n if n else None,
        "product": passed / judged if judged else None,
        "p50": (doc.get("latency_ms") or {}).get("p50"),
    }


def _short_time(doc: dict) -> str:
    """'2026-12-02 04:04 → …' -> '12-02 04:04'; fall back to the run id's stamp."""
    window = str(doc.get("window") or "")
    head = window.split("→")[0].strip()
    if len(head) >= 16 and head[4] == "-" and head[7] == "-":
        return head[5:16]
    return str(doc.get("runId") or "")


def _commit(doc: dict) -> str:
    return str(doc.get("source_commit") or "")


def _pct(rate: float | None) -> str:
    return f"{rate * 100:.1f}%" if rate is not None else "—"


def _pp(delta: float | None) -> str:
    return f"{delta:+.1f}pp" if delta is not None else "—"


def previous_run(state_dir: Path, current_name: str, target: str) -> tuple[Path, dict] | None:
    """The newest earlier full run for this target (smoke and canary runs do not count)."""
    candidates = []
    for path in state_dir.glob(f"dm-{target}-*.json"):
        if path.name == current_name or path.name.endswith(".entry.json"):
            continue
        if "-smoke" in path.name or "-canary" in path.name:
            continue
        doc = _load(path)
        if not doc or len(doc.get("tasks") or []) < 150:
            continue
        candidates.append((path.name, path, doc))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    _, path, doc = candidates[-1]
    return path, doc


def transitions(previous: dict[str, str], current: dict[str, str]) -> dict:
    """Task-level movement between two runs, aligned on task id."""
    shared = sorted(set(previous) & set(current))
    out = {
        "aligned": len(shared),
        "failToPass": 0,
        "errorToPass": 0,
        "passToFail": 0,
        "passToError": 0,
        "notPassToPass": 0,
        "passToNotPass": 0,
    }
    for tid in shared:
        before, after = previous[tid], current[tid]
        if after == "PASS" and before != "PASS":
            out["notPassToPass"] += 1
            if before == "ERROR":
                out["errorToPass"] += 1
            elif before == "FAIL":
                out["failToPass"] += 1
        if before == "PASS" and after != "PASS":
            out["passToNotPass"] += 1
            if after == "ERROR":
                out["passToError"] += 1
            elif after == "FAIL":
                out["passToFail"] += 1
    return out


def noise_baseline(state_dir: Path) -> dict:
    doc = _load(state_dir / "pass3.json")
    if not doc:
        return dict(DEFAULT_NOISE)
    band = doc.get("band_pp")
    return {
        "band_pp": float(band if band is not None else DEFAULT_NOISE["band_pp"]),
        "sigma_pp": float(doc.get("sigma_pp") or DEFAULT_NOISE["sigma_pp"]),
        "range_pp": float(doc.get("range_pp") or DEFAULT_NOISE["range_pp"]),
        "basis": str(doc.get("basis") or doc.get("source") or "pass@3 实测"),
        "source": "state/pass3.json",
    }


def _judge(delta_pp: float | None, band: float) -> str:
    """Compare a single-run move with the pass@3 band: in-band, <2x, or >2x."""
    if delta_pp is None:
        return "unknown"
    size = abs(delta_pp)
    if size <= band:
        return "normal"
    if size <= 2 * band:
        return "warn"
    return "bad"


def build_report(run_file: Path, state_dir: Path, target: str) -> dict | None:
    """Build the three-line report for ``run_file`` against the previous full run."""
    run_file = Path(run_file)
    state_dir = Path(state_dir)
    current = _load(run_file)
    if not current or not current.get("tasks"):
        return None

    now = _counts(current)
    prev_pair = previous_run(state_dir, run_file.name, target)
    noise = noise_baseline(state_dir)
    band = noise["band_pp"]

    lines: list[str] = []
    metrics_line = (
        f"本轮 {target} @ {_commit(current)[:8] or '—'}：{now['n']} 题 · "
        f"PASS {now['pass']} · FAIL {now['fail']} · ERROR {now['error']}"
        + (f" · NOT_RUN {now['notRun']}" if now["notRun"] else "")
        + f" · raw {_pct(now['raw'])} · product {_pct(now['product'])}"
        + (f" · p50 {round(now['p50'] / 1000)}s" if now["p50"] else "")
    )
    lines.append(metrics_line)

    previous_block = None
    trans_block = None
    noise_block = {
        "bandPp": band,
        "sigmaPp": noise["sigma_pp"],
        "rangePp": noise["range_pp"],
        "basis": noise["basis"],
        "deltaPp": None,
        "status": "unknown",
    }

    if prev_pair:
        prev_path, previous = prev_pair
        before = _counts(previous)
        trans = transitions(_buckets(previous), _buckets(current))
        same_commit = bool(_commit(previous)) and _commit(previous) == _commit(current)
        delta_pp = ((now["raw"] or 0) - (before["raw"] or 0)) * 100 if now["raw"] is not None and before["raw"] is not None else None
        status = _judge(delta_pp, band)

        previous_block = {
            "id": str(previous.get("runId") or prev_path.stem),
            "file": prev_path.name,
            "time": _short_time(previous),
            "commit": _commit(previous),
            "counts": {k: before[k] for k in ("n", "pass", "fail", "error", "notRun")},
            "raw": before["raw"],
            "product": before["product"],
        }
        trans_block = trans
        noise_block.update({"deltaPp": round(delta_pp, 2) if delta_pp is not None else None,
                            "status": status, "sameCommit": same_commit})

        version = "同版本" if same_commit else (
            f"跨版本 {_commit(previous)[:8] or '—'}→{_commit(current)[:8] or '—'}")
        lines.append(
            f"较上轮 {previous_block['time']}（{_commit(previous)[:8] or '—'}）："
            f"PASS {before['pass']}→{now['pass']}（{now['pass'] - before['pass']:+d}）· "
            f"FAIL {before['fail']}→{now['fail']}（{now['fail'] - before['fail']:+d}）· "
            f"ERROR {before['error']}→{now['error']}（{now['error'] - before['error']:+d}）· "
            f"未通过→通过 {trans['notPassToPass']} 题 · 通过→未通过 {trans['passToNotPass']} 题"
        )

        prefix = {
            "normal": "波动正常",
            "warn": "波动偏大",
            "bad": "波动异常",
        }.get(status, "波动")
        detail = (
            f"raw {_pct(now['raw'])} vs 上轮 {_pct(before['raw'])}"
            f"（Δ {_pp(delta_pp)}，{version}）"
        )
        if status == "normal":
            verdict = f"在 pass@3 实测波动带 ±{band:.1f}pp 内"
        elif status == "warn":
            verdict = f"超出 pass@3 波动带 ±{band:.1f}pp（<2×），建议复核"
        elif status == "bad":
            verdict = f"超过 2× 波动带（±{2 * band:.1f}pp），需排查"
        else:
            verdict = f"pass@3 波动带 ±{band:.1f}pp"
        lines.append(f"{prefix}：{detail}，{verdict}")
    else:
        lines.append("较上轮：无上一轮全量结果可对比（首轮或历史文件缺失）")
        lines.append(
            f"波动：无上轮基线；pass@3 实测波动带 ±{band:.1f}pp（{noise['basis']}），"
            f"本轮 raw {_pct(now['raw'])} 供后续对比"
        )

    return {
        "schema": SCHEMA,
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target": target,
        "lines": lines,
        "tone": {"normal": "ok", "warn": "warn", "bad": "bad"}.get(noise_block["status"], ""),
        "metrics": now,
        "previous": previous_block,
        "transitions": trans_block,
        "noise": noise_block,
    }


# ------------------------------------------------------------------ pass@3 baseline

def _series_stats(rates: list[float]) -> tuple[float, float]:
    """Sample standard deviation and range, in percentage points."""
    if len(rates) < 2:
        return 0.0, 0.0
    return statistics.stdev(rates) * 100, (max(rates) - min(rates)) * 100


def _job_rates(job: Path) -> tuple[int, float, float]:
    """(tasks, raw rate, product rate) for one Nullius GAIA job directory."""
    from passk import buckets  # local import keeps the numeric core dependency-free

    result = buckets(Path(job))
    total = len(result)
    passed = sum(value == "PASS" for value in result.values())
    errors = sum(value == "ERROR" for value in result.values())
    judged = total - errors
    return total, (passed / total if total else 0.0), (passed / judged if judged else 0.0)


def update_pass3(state_dir: Path, target: str, label: str, commit: str,
                 jobs: list[Path]) -> dict:
    """Record one three-run series and recompute the aggregate noise band.

    band_pp = max(observed within-series range, 2 * pooled sigma).  Using the range keeps a
    series that happened to be calm from making the next normal night look anomalous.
    """
    if len(jobs) < 2:
        raise SystemExit("--update-pass3 needs at least two --job arguments")
    trials = []
    for job in jobs:
        total, raw, product = _job_rates(job)
        if total != 165:
            raise SystemExit(f"{job}: expected 165 results, got {total}")
        trials.append({"job": Path(job).name, "tasks": total,
                       "raw": round(raw, 4), "product": round(product, 4)})
    raw_rates = [t["raw"] for t in trials]
    sigma, spread = _series_stats(raw_rates)
    series = {
        "label": label,
        "commit": commit,
        "trials": trials,
        "raw_mean": round(statistics.mean(raw_rates), 4),
        "sigma_pp": round(sigma, 2),
        "range_pp": round(spread, 2),
    }

    path = Path(state_dir) / "pass3.json"
    doc = _load(path) or {"schema": PASS3_SCHEMA, "target": target, "series": []}
    doc["schema"] = PASS3_SCHEMA
    doc["target"] = target
    doc["series"] = [s for s in doc.get("series", []) if s.get("label") != label] + [series]

    variances = [(float(s.get("sigma_pp") or 0) / 100) ** 2 for s in doc["series"]
                 if s.get("sigma_pp") is not None]
    pooled = (sum(variances) / len(variances)) ** 0.5 * 100 if variances else sigma
    widest = max(float(s.get("range_pp") or 0) for s in doc["series"])
    band = max(widest, 2 * pooled)
    doc.update({
        "sigma_pp": round(pooled, 2),
        "range_pp": round(widest, 2),
        "band_pp": round(band, 2),
        "basis": f"pass@3 实测：{'、'.join(s['label'] for s in doc['series'])} "
                 f"同版本三连跑（{len(doc['series'])} 组）",
        "updated": datetime.now().astimezone().strftime("%Y-%m-%d"),
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", help="board JSON of the run to summarize")
    ap.add_argument("--state-dir", default="state/release")
    ap.add_argument("--target", default="release")
    ap.add_argument("--update-pass3", action="store_true",
                    help="record a same-commit three-run series as the noise baseline")
    ap.add_argument("--series-label", default="")
    ap.add_argument("--series-commit", default="")
    ap.add_argument("--job", action="append", default=[])
    a = ap.parse_args()

    if a.update_pass3:
        label = a.series_label or datetime.now().strftime("%Y-%m-%d")
        doc = update_pass3(Path(a.state_dir), a.target, label, a.series_commit,
                           [Path(j) for j in a.job])
        print(json.dumps(doc, ensure_ascii=False, indent=1))
        return 0

    if not a.run:
        ap.error("--run is required unless --update-pass3 is used")
    report = build_report(Path(a.run), Path(a.state_dir), a.target)
    if not report:
        print("no report: run JSON missing or has no tasks")
        return 1
    for line in report["lines"]:
        print(line)
    print(json.dumps({k: report[k] for k in ("tone", "previous", "transitions", "noise")},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
