#!/usr/bin/env python3
"""pass@k / pass^k over several GAIA job directories of the same patched sha.

    passk.py --job <root>/dm-nightly/jobs/release/release-20261201-0933 \
             --job <root>/dm-nightly/jobs/release/release-20261201-trial2 \
             --job <root>/dm-nightly/jobs/release/release-20261201-trial3

Per task: PASS = reward 1.0, ERROR = agent exception without a pass, FAIL = answered wrongly.
raw      uses every task in all trials (an ERROR is a failure).
product  drops tasks that ERRORed in any trial, so the denominator is what the agent could
         actually be judged on (this is the same "剔除 ERROR" rule the board uses per run).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def buckets(job: Path) -> dict[str, str]:
    out = {}
    for result in job.glob("*/result.json"):
        data = json.loads(result.read_text())
        task = (data.get("task_name") or result.parent.name.split("__")[0]).split("/")[-1]
        rewards = ((data.get("verifier_result") or {}).get("rewards") or {})
        score = rewards.get("reward", rewards.get("score"))
        error = (data.get("exception_info") or {}).get("exception_type")
        if score == 1.0:
            out[task] = "PASS"
        elif error:
            out[task] = "ERROR"
        else:
            out[task] = "FAIL"
    return out


def rate(hit: int, total: int) -> str:
    return f"{hit}/{total} = {hit / total:.1%}" if total else "—"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job", action="append", required=True)
    a = ap.parse_args()
    jobs = [Path(j) for j in a.job]
    maps = [buckets(j) for j in jobs]
    tasks = sorted(set.intersection(*(set(m) for m in maps)))
    print(f"trials {len(jobs)}: {', '.join(j.name for j in jobs)}")
    for job, m in zip(jobs, maps):
        p = sum(v == "PASS" for v in m.values())
        e = sum(v == "ERROR" for v in m.values())
        f = sum(v == "FAIL" for v in m.values())
        print(f"  {job.name}: tasks {len(m)} pass {p} fail {f} error {e} "
              f"| raw {rate(p, len(m))} | product {rate(p, len(m) - e)}")

    print(f"\naligned on {len(tasks)} tasks present in every trial")
    k = len(jobs)
    dist: dict[int, int] = {}
    any_pass = all_pass = 0
    prod_any = prod_all = 0
    prod_tasks = 0
    for task in tasks:
        outcomes = [m[task] for m in maps]
        passes = sum(o == "PASS" for o in outcomes)
        dist[passes] = dist.get(passes, 0) + 1
        any_pass += passes > 0
        all_pass += passes == k
        if "ERROR" not in outcomes:
            prod_tasks += 1
            prod_any += passes > 0
            prod_all += passes == k
    for n in range(k + 1):
        print(f"  passed in {n}/{k} trials: {dist.get(n, 0)} tasks")
    print(f"\npass@{k} (raw, any of {k})     : {rate(any_pass, len(tasks))}")
    print(f"pass^{k} (raw, all {k})        : {rate(all_pass, len(tasks))}")
    print(f"pass@{k} (product, no ERROR)   : {rate(prod_any, prod_tasks)}  (denominator {prod_tasks})")
    print(f"pass^{k} (product, no ERROR)   : {rate(prod_all, prod_tasks)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
