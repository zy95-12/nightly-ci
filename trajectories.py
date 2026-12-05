#!/usr/bin/env python3
"""Summarize the WorkSwarm/Bee trajectories a bench trial exported.

The adapter copies each runtime's `.jiuwenswarm/.trace` into
`<trial>/workspace/.bench-trajectories/<lane>/` before Nullius tears the trial home down.
Each lane has `traces-YYYY-MM-DD.jsonl` (OTLP resourceSpans batches) and per-session SQLite
stores, so this reads the JSONL and reports what was captured.

    trajectories.py --job <root>/dm-nightly/jobs/release/<job>
    trajectories.py --job <job> --dump /tmp/spans.jsonl
"""
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path


def records(path: Path):
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                batch = json.loads(line)
            except Exception:
                continue
            for resource in batch.get("resourceSpans") or []:
                attrs = {}
                for attr in (resource.get("resource") or {}).get("attributes") or []:
                    if isinstance(attr, dict):
                        value = attr.get("value") or {}
                        attrs[attr.get("key")] = value.get("stringValue") or value.get("intValue")
                for scope in resource.get("scopeSpans") or []:
                    for span in scope.get("spans") or []:
                        yield attrs, span


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job", required=True)
    ap.add_argument("--dump", default="", help="write every span as JSON lines here")
    ap.add_argument("--top", type=int, default=10)
    a = ap.parse_args()

    job = Path(a.job)
    lanes = []
    dump = open(a.dump, "w", encoding="utf-8") if a.dump else None
    for trial in sorted(p for p in job.iterdir() if p.is_dir()):
        base = trial / "workspace" / ".bench-trajectories"
        if not base.is_dir():
            continue
        for lane in sorted(p for p in base.iterdir() if p.is_dir()):
            names = collections.Counter()
            services = collections.Counter()
            errors, first, last, count = 0, None, None, 0
            jsonl = sorted(lane.glob("*.jsonl"))
            for path in jsonl:
                for attrs, span in records(path):
                    count += 1
                    names[span.get("name") or "(unnamed)"] += 1
                    services[attrs.get("service.name")] += 1
                    if (span.get("status") or {}).get("code") in ("STATUS_CODE_ERROR", 2):
                        errors += 1
                    start, end = span.get("startTimeUnixNano"), span.get("endTimeUnixNano")
                    if start:
                        first = start if first is None else min(first, start)
                    if end:
                        last = end if last is None else max(last, end)
                    if dump:
                        dump.write(json.dumps({"lane": lane.name, "trial": trial.name,
                                               "service": attrs.get("service.name"),
                                               "name": span.get("name"),
                                               "start_ns": start, "end_ns": end,
                                               "span_id": span.get("spanId"),
                                               "parent_span_id": span.get("parentSpanId")},
                                              ensure_ascii=False) + "\n")
            dbs = sorted(lane.glob("sessions/*/*.sqlite3"))
            lanes.append({"lane": lane.name, "trial": trial.name,
                          "jsonl_files": [p.name for p in jsonl],
                          "databases": len(dbs), "spans": count,
                          "services": dict(services), "error_spans": errors,
                          "first_start_ns": first, "last_end_ns": last,
                          "top_spans": names.most_common(a.top), "path": str(lane)})
    if dump:
        dump.close()
    if not lanes:
        print(json.dumps({"job": str(job), "lanes": [], "note": "no .bench-trajectories found"},
                         ensure_ascii=False))
        return 1
    print(json.dumps({"job": str(job), "lanes": lanes, "dump": a.dump or None},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
