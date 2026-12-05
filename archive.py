#!/usr/bin/env python3
"""Evidence archive for one nightly bench run.

Follows docs/obs-evidence-storage-guide.md (object layout, manifest v1, redaction, upload
verification) and docs/bench-e2e-st-issue-creation-guide.md (issue drafts live under reports/).

A run gets its archive id before it starts (archive-run-id.txt, create-exclusive) and reuses it
for any retry of the same attempt. Collection copies evidence, never the originals; `.home/` is
excluded on purpose (a live trial keeps its model credentials there).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import time
import tarfile
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import paths

REPO = "openJiuwen-ai/DigitalMate"
SOURCE = "bench"
LANE = "bench"
BUCKET = "digitalmate-ci-log"
PREFIX = ("digitalmate/v1/repos/" + REPO + "/sources/" + SOURCE +
          "/runs/{run_id}/attempts/{attempt}/lanes/" + LANE)
RUNTIME_ROOT = paths.RUNTIME_DIR
TOKEN_FILE = paths.TOKEN_FILE
SETTINGS = paths.SETTINGS


# ------------------------------------------------------------------ helpers

def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def new_archive_run(state_dir: Path) -> dict:
    """A per-run directory and its archive id, created before the run starts."""
    run_dir = state_dir / f"archive-{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=False)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + str(uuid.uuid4())
    with (run_dir / "archive-run-id.txt").open("x", encoding="utf-8") as fh:
        fh.write(run_id + "\n")
    return {"run_id": run_id, "dir": str(run_dir), "attempt": 1}


# ------------------------------------------------------------------ redaction

def _literal_secrets() -> list[str]:
    out = []
    try:
        values = json.loads(SETTINGS.read_text())
        key = values.get("MODEL_API_KEY") or ""
        if len(key) >= 16:
            out.append(key)
    except Exception:
        pass
    try:
        token = TOKEN_FILE.read_text().strip()
        if len(token) >= 16:
            out.append(token)
    except Exception:
        pass
    feishu = paths.FEISHU_ENV
    for line in (feishu.read_text().splitlines() if feishu.exists() else []):
        if "=" in line and not line.lstrip().startswith("#"):
            value = line.split("=", 1)[1].strip()
            if len(value) >= 16:
                out.append(value)
    return out


PATTERNS = [
    ("model-key", re.compile(r"sk-[A-Za-z0-9]{16,}")),
    ("bearer", re.compile(r"Bearer\s+[A-Za-z0-9._\-]{16,}")),
    ("secret-assignment", re.compile(
        r"(?i)\b(api[_-]?key|access[_-]?key|secret[_-]?key|password|passwd|token)\b"
        r"\s*[:=]\s*[\"']?[A-Za-z0-9._\-]{12,}")),
    ("gateway-host", re.compile(r"aigw\.openjiuwen\.com")),
    # Where the operator keeps things is itself a hint worth redacting: it names the account
    # and the layout. Match this install's real root rather than assuming /root.
    ("home-path", re.compile(re.escape(str(paths.ROOT)) + r"/")),
]


def _redact(text: str, literals: list[str]) -> tuple[str, dict]:
    hits = {}
    for value in literals:
        if value and value in text:
            hits["literal-secret"] = text.count(value)
            text = text.replace(value, "[REDACTED]")
    for name, pattern in PATTERNS:
        text, count = pattern.subn("[REDACTED]" if name != "home-path" else "<home>/", text)
        if count:
            hits[name] = hits.get(name, 0) + count
    return text, hits


def copy_redacted(src: Path, dst: Path, literals: list[str], hits: dict[str, int]) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    raw = src.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        dst.write_bytes(raw)                      # an image or other binary input: copied as is
        return
    clean, found = _redact(text, literals)
    dst.write_text(clean, encoding="utf-8")
    rel = str(dst)
    for key, count in found.items():
        hits[f"{key}:{rel}"] = hits.get(f"{key}:{rel}", 0) + count


def targz(src: Path, out: Path) -> None:
    """Deterministic archive: sorted names, zero mtimes, no owner names."""
    out.parent.mkdir(parents=True, exist_ok=True)
    names = sorted(p for p in src.rglob("*") if p.is_file())
    with tarfile.open(out, "w:gz", compresslevel=6) as tar:
        for path in names:
            info = tar.gettarinfo(str(path), arcname=str(path.relative_to(src)))
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            with path.open("rb") as fh:
                tar.addfile(info, fh)


# ------------------------------------------------------------------ identity

def image_identity(ref: str | None) -> dict:
    """The image the run actually used: a registry digest, never just the tag."""
    if not ref:
        return {"registry_reference": None, "obs_key": None, "archive_format": None,
                "archive_sha256": None, "status": "missing", "reason": "no image recorded"}
    try:
        out = subprocess.run(["docker", "image", "inspect", ref, "--format", "{{json .}}"],
                             capture_output=True, text=True, timeout=30)
        if out.returncode != 0:
            raise RuntimeError((out.stderr or "").strip()[:200])
        data = json.loads(out.stdout)
    except Exception as error:
        return {"registry_reference": None, "obs_key": None, "archive_format": None,
                "archive_sha256": None, "status": "missing", "tag": ref,
                "reason": f"cannot inspect the image: {error}"}
    digests = data.get("RepoDigests") or []
    return {"registry_reference": digests[0] if digests else None,
            "image_id": data.get("Id"),
            "platform": f"{data.get('Os')}/{data.get('Architecture')}",
            "tag": ref,
            "obs_key": None, "archive_format": None, "archive_sha256": None,
            "status": "available" if digests else "missing",
            "reason": None if digests else "the image has no registry digest (local tag/build)"}


def product_runtime(source_commit: str, catalogue: str | None, harness: str | None = None) -> dict:
    """DigitalMate is not a container image here: it is a venv built from the source commit.

    A competitor catalogue (e.g. jiuwenswarm) is an external harness plugged into nullius, so it
    gets its own `kind` instead of claiming to be a DigitalMate source build.
    """
    if harness:
        return {"kind": "external-harness", "harness": harness,
                "source_commit": source_commit or None,
                "note": ("Runs as a nullius catalogue agent (`standard.plugged`); no source build "
                         "or adapter of ours is involved, so the harness version is the identity.")}
    found = None
    for marker in (RUNTIME_ROOT.glob("*/.digitalmate-runtime-ready")
                   if source_commit else []):
        try:
            lines = marker.read_text().splitlines()
        except Exception:
            continue
        if len(lines) >= 2 and source_commit.startswith(lines[1].strip()):
            found = marker.parent
            break
    block = {"kind": "source-built-venv",
             "source_commit": source_commit,
             "runtime_dir": str(found) if found else None,
             "runtime_present": bool(found),
             "marker": None,
             "note": ("DigitalMate runs from a prepared Python environment built from the source "
                      "commit, inside the benchmark's container image; it is not shipped as its own image.")}
    if found:
        block["marker"] = (found / ".digitalmate-runtime-ready").read_text().strip()
    adapters = {}
    if catalogue:
        for name in ("agent.json", "run.py", "gateway.py", "prepare.py"):
            path = Path(catalogue) / "agents/digitalmate" / name
            if path.is_file():
                adapters[name] = {"sha256": sha256(path), "size_bytes": path.stat().st_size}
    block["adapters"] = adapters
    return block


# ------------------------------------------------------------------ collection

TRIAL_LOG_FILES = ("agent/agent.log", "agent/gateway.log",
                   ".work/relay/egress.log", ".work/relay/relay.log")
TRIAL_REPORT_FILES = ("result.json", "verifier/score.json", "verifier/reward.txt",
                      "agent/calls.jsonl", "agent/trace.json", "agent/trajectory.json",
                      "agent/acp.jsonl")


def _collect_trials(job: Path, staging: Path, literals: list[str],
                    hits: dict[str, int]) -> tuple[int, list[str]]:
    logs, reports = staging / "logs" / "trials", staging / "reports" / "trials"
    cases, errors = [], []
    for trial in sorted(p for p in job.iterdir() if p.is_dir()):
        if not (trial / "result.json").is_file():
            continue
        name = trial.name.split("__")[0]
        cases.append(name)
        for rel in TRIAL_LOG_FILES:
            src = trial / rel
            if src.is_file():
                copy_redacted(src, logs / name / Path(rel).name, literals, hits)
        for rel in TRIAL_REPORT_FILES:
            src = trial / rel
            if src.is_file():
                copy_redacted(src, reports / name / Path(rel).name, literals, hits)
        try:
            result = json.loads((trial / "result.json").read_text())
            exc = (result.get("exception_info") or {}).get("exception_type")
            if exc:
                errors.append(f"{name}: {exc}")
        except Exception:
            pass
    return cases, errors


def _collect_inputs(job: Path, staging: Path) -> int:
    """Task attachments an agent worked with (public GAIA files), minus git plumbing."""
    inputs = staging / "repro" / "inputs"
    count = 0
    for trial in sorted(p for p in job.iterdir() if p.is_dir()):
        workspace = trial / "workspace"
        if not workspace.is_dir():
            continue
        for path in sorted(p for p in workspace.rglob("*") if p.is_file()):
            rel = path.relative_to(workspace)
            if ".git" in rel.parts:
                continue
            dst = inputs / trial.name.split("__")[0] / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
            count += 1
    return count


def repro_text(ctx: dict) -> str:
    product = ctx.get("product") or "DigitalMate"
    if product != "DigitalMate":
        title_ref = ctx.get("ref") or ""
        if title_ref.lower().startswith(product.lower()):
            title_ref = ""
        return f"""# Repro: {product} {title_ref} on GAIA ({ctx.get('target')})

Everything here is pinned to the run recorded in the manifest.

1. Harness: `{ctx.get('harness') or product}` (a nullius catalogue agent; no DigitalMate source or
   adapter of ours is involved, so the harness version is the identity).
2. Image: `{ctx.get('image') or '未记录'}` (a registry digest when the manifest has one).
3. Command: see `command.sh`; the benchmark is GAIA validation, container backend, -j {ctx.get('concurrency') or 4}.
4. One task: pass `failing-units.txt` to `--units` (ids that failed on the agent this run).
5. Judgment: `verifier/score.json` holds reward and reason; PASS is reward 1.0.
"""
    return f"""# Repro: DigitalMate {ctx.get('ref') or 'branch'} + nullius patch on GAIA ({ctx.get('target')})

Everything here is pinned to the run recorded in the manifest.

1. Source: openJiuwen-ai/DigitalMate `{ctx.get('sha') or '未记录'}` (branch head with the 5-commit
   nullius integration series; adapter files are copied beside this README).
2. Image: `{ctx.get('image') or '未记录'}` (a registry digest when the manifest has one; the product
   itself is a venv built from the source commit, not an image).
3. Command: see `command.sh`; the benchmark is GAIA validation, container backend, -j {ctx.get('concurrency') or 4}.
4. Environment: page reads use the operator HTTP proxy (`DIGITALMATE_PAGE_READ_PROXY=1`);
   Keenable is off (`DIGITALMATE_FREE_SEARCH_KEENABLE=0`) because its public endpoint is
   unreachable in the trial network and no API key is configured.
5. One task: pass `failing-units.txt` to `--units` (ids that failed on the agent this run).
6. Judgment: `verifier/score.json` holds reward and reason; PASS is reward 1.0.
"""


def _adapter_names(catalogue: str | None) -> list[str]:
    if not catalogue:
        return []
    folder = Path(catalogue) / "agents/digitalmate"
    return sorted(p.name for p in folder.glob("*.py")) + (
        ["agent.json"] if (folder / "agent.json").is_file() else [])


def collect(ctx: dict) -> Path:
    """Build the staging tree the manifest describes. Returns its path."""
    staging = Path(ctx["run_dir"]) / "evidence"
    if staging.exists():
        shutil.rmtree(staging)
    for sub in ("logs", "reports", "repro"):
        (staging / sub).mkdir(parents=True)

    literals = _literal_secrets()
    hits: dict[str, int] = {}
    job = Path(ctx["job"]) if ctx.get("job") else None

    # job-level logs and reports
    if job and job.is_dir():
        for name in ("events.jsonl", "progress.jsonl", "result.json", "config.json"):
            src = job / name
            if src.is_file():
                copy_redacted(src, staging / ("reports" if name in ("result.json", "config.json")
                                              else "logs") / name, literals, hits)
        for src in sorted(job.glob(".work/*.log")):
            copy_redacted(src, staging / "logs" / src.name, literals, hits)
        for src in (paths.LOGS / f"{ctx['target']}-nullius.log",
                    paths.LOGS / f"prepare-{ctx['target']}.log"):
            if src.is_file():
                copy_redacted(src, staging / "logs" / src.name, literals, hits)
        cases, error_lines = _collect_trials(job, staging, literals, hits)
        inputs = _collect_inputs(job, staging)
        if (staging / "logs" / "trials").exists():
            targz(staging / "logs" / "trials", staging / "logs" / "trials.tar.gz")
            shutil.rmtree(staging / "logs" / "trials")
        if (staging / "reports" / "trials").exists():
            targz(staging / "reports" / "trials", staging / "reports" / "trials.tar.gz")
            shutil.rmtree(staging / "reports" / "trials")
        if (staging / "repro" / "inputs").exists():
            targz(staging / "repro" / "inputs", staging / "repro" / "inputs.tar.gz")
            shutil.rmtree(staging / "repro" / "inputs")
    else:
        cases, error_lines, inputs = [], [], 0
    ctx["cases"] = list(cases)

    # issue drafts prepared by issues.py (before the manifest, so they are part of it)
    issues_dir = ctx.get("issues_dir")
    if issues_dir and Path(issues_dir).is_dir():
        shutil.copytree(issues_dir, staging / "reports" / "issues", dirs_exist_ok=True)

    # digest and machine-readable repro beside the human ones (same shape as existing archives)
    (staging / "reports" / "digest.json").write_text(json.dumps({
        "schema": "digitalmate.bench-digest/v1",
        "source_commit": ctx.get("sha"), "ref": ctx.get("ref"),
        "patch_series": ctx.get("patch_series"),
        "image": (ctx.get("image_block") or {}).get("registry_reference"),
        "image_tag": (ctx.get("image_block") or {}).get("tag"),
        "platform": (ctx.get("image_block") or {}).get("platform"),
        "product_runtime": ctx.get("product_runtime"),
        "model": ctx.get("model"), "concurrency": ctx.get("concurrency"),
        "dataset": "gaia-validation", "counts": ctx.get("counts"),
        "window": ctx.get("window"), "tokens": ctx.get("aggregate"),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    (staging / "repro" / "repro.json").write_text(json.dumps({
        "schema": "digitalmate.bench-repro/v1",
        "command": ctx.get("command"),
        "units_file": "failing-units.txt",
        "environment": ctx.get("product_env"),
        "image": (ctx.get("image_block") or {}).get("registry_reference")
        or (ctx.get("image_block") or {}).get("tag"),
        "source_commit": ctx.get("sha"),
        "adapter_files": _adapter_names(ctx.get("catalogue")),
        "expected": "verifier/score.json in reports/trials.tar.gz; PASS is reward 1.0",
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    # board JSON and our own aggregate
    board = ctx.get("board_file")
    if board and Path(board).is_file():
        shutil.copy2(board, staging / "reports" / "board.json")
    summary = ctx.get("summary") or {}
    (staging / "reports" / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    # repro package
    repro = staging / "repro"
    (repro / "run-config.json").write_text(
        json.dumps(ctx.get("run_config") or {}, ensure_ascii=False, indent=1), encoding="utf-8")
    catalogue = ctx.get("catalogue")
    if catalogue:
        adapter_dir = Path(catalogue) / "agents/digitalmate"
        for name in ("agent.json", "run.py", "gateway.py", "prepare.py"):
            if (adapter_dir / name).is_file():
                shutil.copy2(adapter_dir / name, repro / name)
    domains = {
        "target": ctx["target"], "ref": ctx.get("ref"), "source_commit": ctx.get("sha"),
        "patch_series": ctx.get("patch_series"), "model": ctx.get("model"),
        "concurrency": ctx.get("concurrency"), "product_env": ctx.get("product_env"),
    }
    (repro / "run-identity.json").write_text(json.dumps(domains, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
    units = ctx.get("failing_units") or []
    (repro / "failing-units.txt").write_text("\n".join(units) + ("\n" if units else ""),
                                             encoding="utf-8")
    (repro / "command.sh").write_text(ctx.get("command") or "# no command recorded\n", encoding="utf-8")
    (repro / "README.md").write_text(ctx.get("repro_readme") or repro_text(ctx), encoding="utf-8")

    (staging / "reports" / "redaction-report.json").write_text(
        json.dumps({"hits": hits, "files_scanned": len(hits)}, ensure_ascii=False, indent=1),
        encoding="utf-8")

    (staging / "layout.txt").write_text(LAYOUT, encoding="utf-8")
    (staging / "summary.md").write_text(summary_md(ctx, len(cases), inputs), encoding="utf-8")
    return staging


def summary_md(ctx: dict, cases: int, inputs: int) -> str:
    c = ctx.get("counts") or {}
    judged = (c.get("results") or 0) - (c.get("error") or 0)
    raw = f"{c.get('pass', 0)}/{c.get('results', 0)}"
    product = (f"{c.get('pass', 0)}/{judged} ({c.get('pass', 0) / judged:.1%})"
               if judged else "—")
    runtime = ctx.get("product_runtime") or {}
    subject = ctx.get("product") or "DigitalMate"
    lines = [
        f"# {subject} bench evidence — {ctx.get('target')} {ctx.get('date', '')}",
        "",
        f"- archive run id: `{ctx['run_id']}` (generated; attempt {ctx['attempt']}, lane {LANE})",
        f"- source run id: `{ctx.get('job_name') or '无'}` (bench job, no native GitHub run id)",
        f"- source commit: `{ctx.get('sha')}` · ref `{ctx.get('ref')}`"
        + (f" · patch series `{ctx.get('patch_series')}`" if ctx.get("patch_series") else "")
        + (f" · harness `{ctx.get('harness')}`" if ctx.get("harness") else ""),
        f"- model / concurrency: `{ctx.get('model')}` · {ctx.get('concurrency')} · "
        f"timeout agent={ctx.get('timeout') if ctx.get('timeout') is not None else '—'}s",
        f"- window: {ctx.get('window') or '未记录'}",
        f"- test status: **{ctx.get('test_status')}** · raw {raw}"
        + (f" · product {product}" if product != "—" else ""),
        f"- agent errors: {json.dumps((c.get('types') or {}), ensure_ascii=False)}",
        f"- tokens / cost: {json.dumps(ctx.get('aggregate') or {}, ensure_ascii=False)}",
        f"- cases: {cases} · task inputs: {inputs}",
        f"- image: `{ctx.get('image') or '未记录'}`",
        f"- runtime: {runtime.get('kind', '未记录')} · present={runtime.get('runtime_present')} "
        + (f"· harness={runtime.get('harness')} " if runtime.get("harness") else "")
        + f"· marker={json.dumps(runtime.get('marker'))}",
        f"- environment: {json.dumps(ctx.get('product_env') or {}, ensure_ascii=False)}",
        f"- issue drafts: {ctx.get('issue_count', 0)}（reports/issues/）",
        f"- reproduction: {ctx.get('reproduction_status')}（见 repro/README.md；未在独立环境重跑）",
        *([f"- note: {n}" for n in (ctx.get("notes") or [])]),
        "- archive status: 见 manifest.json（complete / partial / failed 与 missing 原因）",
        "",
        "缺失项以 manifest 的 `missing` 为准；本文件在归档打包时生成，上传后的状态只看 manifest。",
    ]
    return "\n".join(lines) + "\n"


def aggregate(job: Path | None) -> dict:
    """Token/cost/model-call totals straight from the trials."""
    totals = {"input_tokens": 0, "output_tokens": 0, "cache_tokens": 0,
              "model_calls": 0, "cost_usd": 0.0}
    if not job or not job.is_dir():
        return totals
    for result in job.glob("*/result.json"):
        try:
            data = json.loads(result.read_text())
        except Exception:
            continue
        agent = data.get("agent_result") or {}
        totals["input_tokens"] += agent.get("n_input_tokens") or 0
        totals["output_tokens"] += agent.get("n_output_tokens") or 0
        totals["cache_tokens"] += agent.get("n_cache_tokens") or 0
        totals["model_calls"] += agent.get("n_model_calls") or 0
        totals["cost_usd"] += agent.get("cost_usd") or 0.0
    totals["cost_usd"] = round(totals["cost_usd"], 4)
    return totals


LAYOUT = """\
manifest.json                  published last; lists every object with size and sha256
summary.md                     run identity, result, archive status
logs/                          job-level logs and trials.tar.gz (per-trial agent/gateway/egress logs)
reports/                       result.json, config.json, summary.json, board.json, trials.tar.gz,
                               issues/ (draft bug reports), redaction-report.json
repro/                         README, command.sh, run-identity.json, run-config.json, adapter files,
                               failing-units.txt, inputs.tar.gz (public task attachments)
"""


def manifest(ctx: dict, staging: Path, archive_status: str, missing: list[str],
             image: dict, runtime: dict) -> dict:
    objects = []
    for path in sorted(p for p in staging.rglob("*") if p.is_file()):
        rel = path.relative_to(staging).as_posix()
        if rel == "manifest.json":
            continue
        objects.append({"key": rel, "purpose": _purpose(rel),
                        "size_bytes": path.stat().st_size, "sha256": sha256(path)})
    source = ctx.get("source") or SOURCE
    prefix = prefix_for(ctx["run_id"], ctx["attempt"], source)
    return {
        "schema": "digitalmate.evidence-manifest/v1",
        "repository": REPO,
        "source": source,
        "run_id": ctx["run_id"],
        "source_run_id": ctx.get("job_name"),
        "run_id_origin": "generated",
        "attempt": str(ctx["attempt"]),
        "lane": LANE,
        "run_url": None,
        "created_at_utc": utcnow(),
        "source_commit": ctx.get("sha"),
        "test_status": ctx.get("test_status", "unknown"),
        "reproduction_status": ctx.get("reproduction_status", "not_verified"),
        "archive_status": archive_status,
        "cases": ctx.get("cases", []),
        "image": image,
        "product_runtime": runtime,
        "target": {"name": ctx["target"], "ref": ctx.get("ref"),
                   "model": ctx.get("model"), "concurrency": ctx.get("concurrency"),
                   "harness": ctx.get("harness"), "window": ctx.get("window")},
        "objects": [dict(o, key=f"{prefix}/{o['key']}") for o in objects],
        "missing": missing,
        "notes": ctx.get("notes") or [],
    }


def _purpose(rel: str) -> str:
    if rel.startswith("logs/"):
        return "log"
    if rel.startswith("reports/issues/"):
        return "issue-draft"
    if rel.startswith("reports/"):
        return "report"
    if rel.startswith("repro/"):
        return "repro"
    if rel == "summary.md":
        return "summary"
    return "metadata"


# ------------------------------------------------------------------ upload

def prefix_for(run_id: str, attempt: int, source: str | None = None) -> str:
    src = source or os.environ.get("OBS_SOURCE", SOURCE)
    return (f"digitalmate/v1/repos/{REPO}/sources/{src}/runs/{run_id}"
            f"/attempts/{attempt}/lanes/{LANE}")


def _obs_client() -> dict:
    return {"cli": os.environ.get("OBS_CLI", "").strip(),
            "ak": os.environ.get("OBS_AK", "").strip(),
            "sk": os.environ.get("OBS_SK", "").strip(),
            "creds_file": os.environ.get("OBS_CREDS_FILE", "").strip(),
            "bucket": os.environ.get("OBS_BUCKET", BUCKET),
            "region": os.environ.get("OBS_REGION", "ap-southeast-1"),
            "endpoint": os.environ.get("OBS_ENDPOINT", ""),
            "from_k8s": os.environ.get("OBS_FROM_K8S", "").strip().lower() in ("1", "true", "yes"),
            "boto3_python": os.environ.get("BOTO3_PYTHON", "/usr/bin/python3")}


def _creds(client: dict) -> tuple[str, str]:
    """AK/SK from the environment, else from a 600 creds file (OBS_AK/OBS_SK or AWS_* names)."""
    if client["ak"] and client["sk"]:
        return client["ak"], client["sk"]
    path = client["creds_file"]
    if path and Path(path).is_file():
        values = {}
        for line in Path(path).read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip("\"'")
        ak = values.get("OBS_AK") or values.get("AWS_ACCESS_KEY_ID") or ""
        sk = values.get("OBS_SK") or values.get("AWS_SECRET_ACCESS_KEY") or ""
        return ak, sk
    return "", ""


def _cli_argv(client: dict, ak: str, sk: str) -> tuple[list[str], dict]:
    cli = client["cli"]
    argv = [cli] if os.access(cli, os.X_OK) else ["python3", cli]
    argv += ["--bucket", client["bucket"], "--region", client["region"], "--quiet"]
    if client["creds_file"] and Path(client["creds_file"]).is_file():
        argv += ["--creds-file", client["creds_file"]]
    elif client["from_k8s"]:
        argv += ["--from-k8s"]
    return argv, {}


def _run_cli(argv: list[str], env: dict, timeout: int = 300) -> tuple[int, str]:
    done = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout)
    return done.returncode, (done.stderr or done.stdout or "").strip()


def upload(staging: Path, prefix: str) -> tuple[str, list[str]]:
    """Upload every object under the prefix, then verify each by download+sha256.

    Returns (status, missing). status: complete | partial | failed.
    """
    client = _obs_client()
    files = sorted(p for p in staging.rglob("*") if p.is_file())
    if not files:
        return "failed", ["nothing to upload"]
    keys = {p: f"{prefix}/{p.relative_to(staging).as_posix()}" for p in files}
    ak, sk = _creds(client)

    if client["cli"] and Path(client["cli"]).is_file() and (ak or client["creds_file"] or client["from_k8s"]):
        argv, extra = _cli_argv(client, ak, sk)
        env = dict(os.environ, **extra)
        if ak and sk:
            env.update(OBS_AK=ak, OBS_SK=sk)
        missing, done = [], []
        for path, key in keys.items():
            for attempt in range(3):
                code, detail = _run_cli(argv + ["put", str(path), key], env)
                if code == 0:
                    done.append((path, key))
                    break
                if attempt == 2:
                    missing.append(f"{key}: upload failed ({detail[:120]})")
                else:
                    time.sleep(2 * (attempt + 1))
        for path, key in done:
            if not _verify_cli(argv, env, path, key):
                missing.append(f"{key}: verify failed (head/get/sha256)")
        if not done:
            return "failed", missing
        return ("partial" if missing else "complete"), missing

    if Path(client["boto3_python"]).is_file() and ak and sk:
        return _upload_boto3(keys, client, ak, sk)

    return "failed", ["待归档：缺少 OBS 凭据（OBS_AK/OBS_SK、OBS_CREDS_FILE 或 --from-k8s）"]


def _verify_cli(argv: list[str], env: dict, path: Path, key: str) -> bool:
    """head, then get into a temp file and compare sha256 (the guide's check)."""
    code, _ = _run_cli(argv + ["head", key], env, timeout=120)
    if code != 0:
        return False
    with tempfile.TemporaryDirectory() as tmp:
        got = Path(tmp) / "check"
        code, _ = _run_cli(argv + ["get", key, str(got)], env, timeout=300)
        return code == 0 and got.is_file() and sha256(got) == sha256(path)


def _upload_boto3(keys: dict[Path, str], client: dict, ak: str, sk: str) -> tuple[str, list[str]]:
    """boto3 lives in the system interpreter here, so the transfer runs in obs_put.py."""
    helper = Path(__file__).with_name("obs_put.py")
    jobs = [{"local": str(path), "key": key, "sha256": sha256(path),
             "content_type": _content_type(path)} for path, key in keys.items()]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump({"objects": jobs}, fh)
        job_file = fh.name
    try:
        env = dict(os.environ, OBS_AK=ak, OBS_SK=sk)
        cmd = [client["boto3_python"], str(helper), "--jobs", job_file,
               "--bucket", client["bucket"], "--region", client["region"]]
        if client["endpoint"]:
            cmd += ["--endpoint", client["endpoint"]]
        done = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)
        data = json.loads((done.stdout or "{}").strip().splitlines()[-1] or "{}")
    except Exception as error:
        return "failed", [f"boto3 uploader failed: {type(error).__name__}: {error}"]
    finally:
        Path(job_file).unlink(missing_ok=True)
    missing = data.get("missing") or []
    uploaded = data.get("uploaded") or []
    if not uploaded:
        return "failed", missing or ["nothing uploaded"]
    return ("partial" if missing else "complete"), missing


def _content_type(path: Path) -> str:
    return {".json": "application/json", ".md": "text/markdown", ".txt": "text/plain",
            ".log": "text/plain", ".jsonl": "application/x-ndjson",
            ".gz": "application/gzip", ".sh": "text/x-shellscript",
            ".py": "text/x-python"}.get(path.suffix, "application/octet-stream")


# ------------------------------------------------------------------ entry

def archive_run(ctx: dict, *, do_upload: bool = True) -> dict:
    """Collect, manifest and (optionally) upload one run. Never raises for archive problems."""
    result = {"run_id": ctx["run_id"], "dir": ctx["run_dir"], "attempt": ctx["attempt"]}
    try:
        image = image_identity(ctx.get("image_ref"))
        runtime = product_runtime(ctx.get("sha") or "", ctx.get("catalogue"),
                                  ctx.get("harness"))
        source = ctx.get("source") or SOURCE
        ctx["source"] = source
        ctx["image"] = image.get("registry_reference") or image.get("tag")
        ctx["product_runtime"] = runtime
        ctx["image_block"] = image
        ctx.setdefault("reproduction_status", "not_verified")
        if not ctx.get("aggregate"):
            ctx["aggregate"] = aggregate(Path(ctx["job"]) if ctx.get("job") else None)
        staging = collect(ctx)
        missing = []
        status = "failed"
        if do_upload:
            prefix = prefix_for(ctx["run_id"], ctx["attempt"], source)
            status, missing = upload(staging, prefix)
        elif status == "failed":
            # Collected, deliberately not shipped: a smoke run keeps its evidence on disk.
            # "failed" here means "not in the store", which is true but not a failure.
            status = "local"
            missing = ["not uploaded (smoke run; evidence kept locally)"]
        doc = manifest(ctx, staging, status, missing, image, runtime)
        (staging / "manifest.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1),
                                               encoding="utf-8")
        if do_upload and status != "failed":
            client = _obs_client()
            prefix = prefix_for(ctx["run_id"], ctx["attempt"], source)
            if client["cli"] and Path(client["cli"]).is_file():
                subprocess.run(["python3", client["cli"], "put", str(staging / "manifest.json"),
                                f"{prefix}/manifest.json", "--content-type", "application/json"],
                               env=dict(os.environ, OBS_AK=client["ak"], OBS_SK=client["sk"]),
                               capture_output=True)
            else:
                ak, sk = _creds(client)
                if Path(client["boto3_python"]).is_file() and ak and sk:
                    mstatus, mmissing = _upload_boto3(
                        {staging / "manifest.json": f"{prefix}/manifest.json"}, client, ak, sk)
                    if mstatus == "failed":
                        status = "partial"
                        missing.extend(mmissing or ["manifest.json: upload failed"])
        result.update(status=status, manifest=str(staging / "manifest.json"),
                      missing=missing, objects=len(doc["objects"]),
                      bytes=sum(o["size_bytes"] for o in doc["objects"]),
                      image=image.get("registry_reference") or image.get("tag"))
    except Exception as error:                      # an archive fault must not change the test result
        result.update(status="failed", error=f"{type(error).__name__}: {error}")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job", default="", help="nullius job dir")
    ap.add_argument("--target", default="release")
    ap.add_argument("--sha", default="")
    ap.add_argument("--catalogue", default="")
    ap.add_argument("--image-ref", default="nullius/base:ede782af55a8")
    ap.add_argument("--board-file", default="")
    ap.add_argument("--run-dir", default="", help="reuse an existing archive dir")
    ap.add_argument("--source", default="", help="OBS source segment (bench, jiuwenswarm, ...)")
    ap.add_argument("--product", default="", help="product name for summary/README (DigitalMate)")
    ap.add_argument("--harness", default="", help="external harness version, e.g. jiuwenswarm@0.2.8")
    ap.add_argument("--ref", default="", help="branch/ref the run used")
    ap.add_argument("--patch-series", default="", help="patch series path or id")
    ap.add_argument("--window", default="", help="run window, local time")
    ap.add_argument("--command", default="", help="exact command that produced the run")
    ap.add_argument("--issues-dir", default="", help="prepared issue drafts to include")
    ap.add_argument("--summary-file", default="", help="run summary JSON to record verbatim")
    ap.add_argument("--counts-json", default="", help="counts JSON when the job dir is gone")
    ap.add_argument("--note", default="", help="operator note; goes to summary.md and manifest missing[]")
    ap.add_argument("--no-upload", action="store_true")
    a = ap.parse_args()

    run_dir = Path(a.run_dir) if a.run_dir else Path(tempfile.mkdtemp(prefix="dm-evidence-"))
    if a.run_dir:
        run_id = (run_dir / "archive-run-id.txt").read_text().strip()
    else:
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + str(uuid.uuid4())
        (run_dir / "archive-run-id.txt").write_text(run_id + "\n", encoding="utf-8")

    counts, model, concurrency, timeout, harness, image_ref = {}, None, None, None, a.harness, a.image_ref
    if a.counts_json:
        counts = json.loads(a.counts_json)
    if a.job and (Path(a.job) / "config.json").is_file():
        config = json.loads((Path(a.job) / "config.json").read_text())
        model = (config.get("agents") or [{}])[0].get("model_name")
        concurrency = config.get("n_concurrent_trials")
        timeout = (config.get("timeouts") or {}).get("agent")
        standard = config.get("standard") or {}
        if standard.get("image"):
            image_ref = standard["image"]
        if not harness and standard.get("plugged"):
            harness = standard["plugged"]
        trial_counts = {"results": 0, "pass": 0, "error": 0, "types": {}}
        for result in Path(a.job).glob("*/result.json"):
            data = json.loads(result.read_text())
            trial_counts["results"] += 1
            reward = (data.get("verifier_result") or {}).get("rewards", {}).get("reward")
            exc = (data.get("exception_info") or {}).get("exception_type")
            trial_counts["pass"] += reward == 1.0
            if exc and reward != 1.0:
                trial_counts["error"] += 1
                trial_counts["types"][exc] = trial_counts["types"].get(exc, 0) + 1
        counts = trial_counts
    issues_dir = a.issues_dir or (str(run_dir / "issues")
                                  if (run_dir / "issues").is_dir() else "")
    product = a.product or "DigitalMate"
    if product == "DigitalMate":
        harness = None          # DigitalMate is a source build, not a plugged-in harness
    summary = {"manual": True}
    if a.summary_file and Path(a.summary_file).is_file():
        try:
            summary = json.loads(Path(a.summary_file).read_text())
        except Exception:
            pass
    ctx = {"run_id": run_id, "run_dir": str(run_dir), "attempt": 1, "target": a.target,
           "sha": a.sha, "catalogue": a.catalogue, "image_ref": image_ref,
           "job": a.job, "board_file": a.board_file,
           "job_name": Path(a.job).name if a.job else None,
           "counts": counts, "model": model, "concurrency": concurrency, "timeout": timeout,
           "date": datetime.now().strftime("%Y-%m-%d"),
           "source": a.source or SOURCE, "product": product,
           "harness": harness or None, "ref": a.ref, "patch_series": a.patch_series,
           "window": a.window, "command": a.command, "issues_dir": issues_dir,
           "notes": [a.note] if a.note else [],
           "test_status": "passed" if counts and counts.get("results") else "unknown",
           "summary": summary}
    if issues_dir and (Path(issues_dir) / "index.json").is_file():
        ctx["issue_count"] = len(json.loads((Path(issues_dir) / "index.json").read_text())
                                 .get("issues", []))
    print(json.dumps(archive_run(ctx, do_upload=not a.no_upload), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
