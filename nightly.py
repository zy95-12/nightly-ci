#!/usr/bin/env python3
"""Nightly GAIA benchmark for DigitalMate's main and release_v0.1.13 branches.

One run: fetch the branch head, put the Nullius integration patch series on top, prepare the
agent runtime, run GAIA-165 at -j 4, then publish the run to the dashboard's digitalmate branch.
If the head fails in a version-related way, retry the last commit that produced a full, sane
result (see the last-good fallback section) once, and mark that run on the board.

Usage: nightly.py --target main|release [--limit N] [--no-publish] [--dry-run]

Exit codes: 0 ran (or deliberately skipped), 3 blocked (patch conflict / gateway / fit / no
baseline), 1 error.
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

import archive as evidence
import contracts
import issues as issue_drafts
import paths
import runreport

HOME = paths.HOME
SRC = paths.SRC
WORK = paths.WORK
PATCHES = paths.PATCHES
STATE = paths.STATE
LOGS = paths.LOGS
JOBS = paths.JOBS
VENV = paths.VENV
NULLIUS = paths.NULLIUS
PY = paths.PY
TOKEN_FILE = paths.TOKEN_FILE
SETTINGS = paths.SETTINGS
BUNDLED_AGENT = paths.BUNDLED_AGENT
RUNTIME_DIR = paths.RUNTIME_DIR
ENV_FILE = paths.ENV_FILE
FEISHU_ENV = paths.FEISHU_ENV


MODEL = os.environ.get("DM_MODEL", "deepseek-flash")
CONCURRENCY = os.environ.get("DM_CONCURRENCY", "4")
DATASET = os.environ.get("DM_DATASET", "gaia-validation")
AGENT_TIMEOUT = int(os.environ.get("DM_AGENT_TIMEOUT", "1800"))
ADAPTER_TIMEOUT = int(os.environ.get("DM_ADAPTER_TIMEOUT", "1800"))
KEEP_DAYS = int(os.environ.get("DM_KEEP_DAYS", "3"))
KEEP_RUNTIMES = int(os.environ.get("DM_KEEP_RUNTIMES", "2"))
DISK_MIN_GB = float(os.environ.get("DM_DISK_MIN_GB", "5"))


def product_env(target: str = "release") -> dict:
    """Product settings the trial's network makes necessary (passed to the agent, see README).

    release: a trial container has no direct route out: it reaches the internet only through
    the benchmark's egress proxy. Page reads default to a direct, address-pinned path
    (ADR-0036), so they need the operator-proxy opt-in. Keenable is a newer default-on
    search engine whose public endpoint is unreachable here and whose API key is not
    part of this machine's secrets: leave it off unless a key is supplied.

    main (v3.1): the Plugin Gateway's web tools read the environment proxies on their own
    (plain urllib), so no page-read switch exists; the search source is pinned at prepare
    time in web_tools.toml (keenable only when a key is present). What the agent still needs
    is the Bee trajectory switch, and the search key when one exists.
    """
    keenable = os.environ.get("DM_SEARCH_KEENABLE") or (
        "1" if os.environ.get("DIGITALMATE_KEENABLE_API_KEY") else "0")
    if target == "main":
        env = {"DIGITALMATE_WORKSWARM_TRAJECTORY_ENABLED": os.environ.get("DM_TRAJECTORY_ENABLED", "true")}
        if os.environ.get("DIGITALMATE_KEENABLE_API_KEY"):
            env["DIGITALMATE_KEENABLE_API_KEY"] = os.environ["DIGITALMATE_KEENABLE_API_KEY"]
        if os.environ.get("DM_KEEP_STATE"):
            env["DIGITALMATE_KEEP_STATE"] = "1"   # debugging: keep the trial state for inspection
        if os.environ.get("DM_GATEWAY_TRACE"):
            env["DIGITALMATE_GATEWAY_TRACE"] = "1"   # debugging: gateway message flow to stderr
        return env
    env = {"DIGITALMATE_PAGE_READ_PROXY": os.environ.get("DM_PAGE_READ_PROXY", "1"),
           "DIGITALMATE_FREE_SEARCH_KEENABLE": keenable,
           # WorkSwarm's trajectory UI/recording is off by default; bench runs want the
           # Beebou/Bee trajectories for evidence (read before dotenv, so it must be forwarded).
           "DIGITALMATE_WORKSWARM_TRAJECTORY_ENABLED": os.environ.get("DM_TRAJECTORY_ENABLED", "true")}
    if os.environ.get("DM_FREE_SEARCH_FALLBACK"):
        env["DIGITALMATE_FREE_SEARCH_FALLBACK"] = os.environ["DM_FREE_SEARCH_FALLBACK"]
    return env

def load_env_file() -> None:
    """Operator settings in <home>/env (KEY=VALUE), e.g. the model key or a search key."""
    path = ENV_FILE
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


DASH = {"repo": "agent-ci-infra/dashboard", "branch": "digitalmate",
        "dir": "site/data/bench/gaia-165", "workflow": "deploy.yml", "workflow_ref": "main"}

TARGETS = {
    "main": {
        "ref": "main",
        "catalogue": paths.catalogue("main"),
        "title": "main (v3.1) + nullius adapter",
        # v3.1 main: no patch series, the adapter talks the public HM-C1 API
        "start_after": "",
        # a main fallback must be done before the 04:00 release slot
        "fallback_by": "03:00",
        # 不上看板：产品侧 Bee 回报链路断（见 reports/2026-12-03-main-v31-gaia.md），分数
        # 只反映「Home 直接答对」，上板会污染趋势线。--force-publish 可强制。
        "on_board": False,
    },
    "release": {
        "ref": "release_v0.1.13",
        "catalogue": paths.catalogue("release"),
        "title": "release_v0.1.13 + nullius patch",
        "start_after": "",
        # do not start a second full run just before the next 00:00 main slot
        "fallback_by": "23:00",
    },
}


def say(*a):
    print(datetime.now().strftime("[%Y-%m-%d %H:%M:%S]"), *a, flush=True)


def run(cmd, *, check=True, env=None, cwd=None, timeout=None, quiet=False):
    p = subprocess.run(cmd, env=env, cwd=cwd, timeout=timeout, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if check and p.returncode != 0:
        if not quiet:
            say("command failed:", " ".join(map(str, cmd)))
            say((p.stdout or "")[-2000:])
        raise RuntimeError(f"exit {p.returncode}: {' '.join(map(str, cmd))}")
    return p


def token() -> str:
    return TOKEN_FILE.read_text().strip()


def auth_env(base: dict | None = None) -> dict:
    env = dict(os.environ if base is None else base)
    env["GIT_CONFIG_COUNT"] = "1"
    env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
    env["GIT_CONFIG_VALUE_0"] = "Authorization: Basic " + base64.b64encode(
        f"x-access-token:{token()}".encode()).decode()
    return env


# ---------------------------------------------------------------- model gateway

def preflight() -> tuple[bool, str]:
    """One 1-token call: tells a live key from an exhausted one in seconds."""
    try:
        values = json.loads(SETTINGS.read_text())
        base, key = values.get("MODEL_API_URL", ""), values.get("MODEL_API_KEY", "")
    except Exception as e:
        return False, f"cannot read {SETTINGS}: {e}"
    if not base or not key:
        return False, "settings.json has no MODEL_API_URL / MODEL_API_KEY"
    body = json.dumps({"model": MODEL, "messages": [{"role": "user", "content": "hi"}],
                       "max_tokens": 1}).encode()
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            served = (json.load(r) or {}).get("model")
            return r.status == 200, f"HTTP {r.status} model={served}"
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode()).get("error", {}).get("message", "")[:160]
        except Exception:
            pass
        return False, f"HTTP {e.code} {detail}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


# ---------------------------------------------------------------- source + patch

def fetch(ref: str) -> None:
    run(["git", "-C", str(SRC), "fetch", "--depth", "1", "origin",
         f"+refs/heads/{ref}:refs/remotes/origin/{ref}"], env=auth_env(), timeout=600)


def worktree(target: str) -> Path:
    return WORK / target


def build_source(target: str, cfg: dict) -> tuple[str | None, str]:
    """Reset the branch worktree to its head and apply the patch series.

    Returns (sha, "") or (None, reason). A patch that no longer applies is reported, not forced:
    a silently mis-merged product would make the benchmark numbers meaningless.
    """
    ref, wt = cfg["ref"], worktree(target)
    fetch(ref)
    run(["git", "-C", str(SRC), "worktree", "prune"], quiet=True)
    if (wt / ".git").exists():
        run(["git", "-C", str(wt), "checkout", "-q", "--force", "--detach"], quiet=True)
        run(["git", "-C", str(wt), "reset", "-q", "--hard", f"refs/remotes/origin/{ref}"], quiet=True)
        run(["git", "-C", str(wt), "clean", "-qfdx"], quiet=True)
    else:
        wt.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "-C", str(SRC), "worktree", "add", "--detach", str(wt),
             f"refs/remotes/origin/{ref}"], timeout=1800)

    patch = PATCHES / f"{target}.mbox"
    # main (v3.1) carries no patch series: the adapter speaks the public HM-C1 API.
    if patch.is_file():
        p = run(["git", "-C", str(wt), "am", "-3", "--keep-cr", "--committer-date-is-author-date", str(patch)],
                check=False, quiet=True)
    if patch.is_file() and p.returncode != 0:
        # docs/changelog files move with every upstream merge and say nothing about the run:
        # keep upstream there and carry on. Anything else is a real port and must be looked at.
        conflicted = run(["git", "-C", str(wt), "diff", "--name-only", "--diff-filter=U"],
                         quiet=True).stdout.split()
        docs_only = conflicted and all(path.startswith("docs/") for path in conflicted)
        if docs_only:
            for path in conflicted:
                run(["git", "-C", str(wt), "checkout", "--ours", "--", path], quiet=True)
                run(["git", "-C", str(wt), "add", "--", path], quiet=True)
            say("patch: kept upstream for", ", ".join(conflicted))
            env = dict(os.environ, GIT_EDITOR="true")
            p = run(["git", "-C", str(wt), "am", "--continue"], check=False, quiet=True, env=env)
            if p.returncode == 0:
                say("patch: series continued after the docs-only conflict")
        if p.returncode != 0:
            detail = (p.stdout or "").strip().splitlines()
            run(["git", "-C", str(wt), "am", "--abort"], check=False, quiet=True)
            return None, ("patch conflict on " + ref + " in " + (", ".join(conflicted) or "unknown file")
                          + ": " + (" | ".join(detail[-6:]) or "git am failed"))

    sha = run(["git", "-C", str(wt), "rev-parse", "HEAD"], quiet=True).stdout.strip()
    subject = run(["git", "-C", str(wt), "log", "-1", "--format=%h %s"], quiet=True).stdout.strip()
    # make the commit reachable by a ref so prepare.py can fetch it from the source repo
    run(["git", "-C", str(wt), "update-ref", f"refs/heads/nightly/{target}", sha], quiet=True)
    say(f"source {ref} + patch -> {sha} ({subject})")
    return sha, ""


# ---------------------------------------------------------------- last-good fallback

LAST_GOOD = "last-good.json"
RETRYABLE_KINDS = {"patch-conflict", "prepare-catalogue", "contracts", "canary",
                   "no-results", "mostly-error"}
FALLBACK_REASONS = {
    "patch-conflict": "补丁串与 head 冲突",
    "prepare-catalogue": "上游 adapter 锚点漂移",
    "contracts": "接口契约检查失败",
    "canary": "canary 两题秒挂",
    "no-results": "未产出 result.json",
    "mostly-error": "整轮几乎全部 agent 异常",
    "manual": "手动回退",
}


class Retryable(RuntimeError):
    """A version-related failure that the last known-good commit may avoid."""

    def __init__(self, kind: str, reason: str):
        super().__init__(reason)
        self.kind = kind
        self.reason = reason


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def last_good_path(state_dir: Path) -> Path:
    return state_dir / LAST_GOOD


def read_last_good(state_dir: Path) -> dict | None:
    try:
        data = json.loads(last_good_path(state_dir).read_text())
    except Exception:
        return None
    return data if data.get("sha") else None


def record_last_good(target: str, state_dir: Path, sha: str, counts: dict,
                     run_id: str, seconds: float) -> None:
    """Remember the commit a full, sane run just used; future nights may fall back to it."""
    patch = PATCHES / f"{target}.mbox"
    data = {"target": target, "sha": sha, "date": date.today().isoformat(),
            "run_id": run_id, "counts": counts, "seconds": round(seconds, 1),
            "mbox_sha256": _file_sha256(patch) if patch.is_file() else None,
            "recorded": datetime.now().isoformat(timespec="seconds")}
    last_good_path(state_dir).write_text(json.dumps(data, ensure_ascii=False, indent=1))
    # keep the commit reachable: prepare.py checks it with `git cat-file -e` against SRC
    run(["git", "-C", str(SRC), "update-ref", f"refs/heads/last-good/{target}", sha], quiet=True)
    say("last-good:", sha, f"({counts.get('pass')}/{counts.get('results')})")


def should_record_last_good(attempt: str, smoke: bool, counts: dict | None) -> bool:
    """Only a full, sane run at the branch head may become the next baseline."""
    if attempt != "head" or smoke or not counts:
        return False
    results = counts.get("results", 0)
    mostly_error = counts.get("pass") == 0 and counts.get("error", 0) >= 0.9 * results
    return results > 0 and not mostly_error


def prepare_last_good_source(target: str, cfg: dict,
                             baseline: dict) -> tuple[str | None, str]:
    """Check out the already-patched commit of the last successful full run.

    The patch series is not replayed: last-good is the commit that series produced when it
    last applied, so replaying the current mbox on top would conflict or duplicate it.
    """
    sha = str(baseline.get("sha") or "")
    if not sha:
        return None, "last-good record has no sha"
    try:
        run(["git", "-C", str(SRC), "cat-file", "-e", f"{sha}^{{commit}}"], quiet=True)
    except RuntimeError:
        return None, f"last-good commit {sha[:12]} is no longer in {SRC}"

    wt = worktree(target)
    run(["git", "-C", str(SRC), "worktree", "prune"], quiet=True)
    if (wt / ".git").exists():
        # a killed run can leave a `git am` in progress; clear it before touching the tree
        run(["git", "-C", str(wt), "am", "--abort"], check=False, quiet=True)
        run(["git", "-C", str(wt), "checkout", "-q", "--force", "--detach"], quiet=True)
        run(["git", "-C", str(wt), "reset", "-q", "--hard", sha], quiet=True)
        run(["git", "-C", str(wt), "clean", "-qfdx"], quiet=True)
    else:
        wt.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "-C", str(SRC), "worktree", "add", "--detach", str(wt), sha], timeout=1800)
    head = run(["git", "-C", str(wt), "rev-parse", "HEAD"], quiet=True).stdout.strip()
    if head != sha:
        return None, f"worktree HEAD {head[:12]} does not match last-good {sha[:12]}"
    run(["git", "-C", str(SRC), "update-ref", f"refs/heads/last-good/{target}", sha], quiet=True)
    subject = run(["git", "-C", str(wt), "log", "-1", "--format=%h %s"], quiet=True).stdout.strip()
    say(f"fallback source {cfg['ref']} @ last-good -> {sha} ({subject})")
    return sha, ""


def within_fallback_window(cfg: dict, now: datetime | None = None) -> tuple[bool, str]:
    limit = cfg.get("fallback_by", "")
    if not limit:
        return True, ""
    now = now or datetime.now()
    hour, minute = (int(part) for part in limit.split(":"))
    cutoff = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now >= cutoff:
        return False, f"past the fallback cutoff {limit}"
    return True, ""


def should_fallback(kind: str, *, smoke: bool, disabled: bool, baseline: dict | None,
                    cfg: dict, now: datetime | None = None) -> tuple[bool, str]:
    if disabled:
        return False, "fallback disabled"
    if smoke:
        return False, "smoke run"
    if kind not in RETRYABLE_KINDS:
        return False, f"not a fallback trigger: {kind}"
    if not baseline or not baseline.get("sha"):
        return False, "no last-good baseline yet"
    return within_fallback_window(cfg, now)


def fallback_note(baseline: dict, reason_cn: str) -> str:
    return (f"fallback：回退到 {baseline.get('date', '?')} 的 "
            f"{str(baseline.get('sha', ''))[:8]}（{reason_cn}）；")


def note_attempt(state: dict, kind: str, sha: str | None, status: str,
                 reason: str = "") -> None:
    entry = {"kind": kind, "sha": sha, "status": status}
    if reason:
        entry["reason"] = reason
    state.setdefault("attempts", []).append(entry)


def update_attempt(state: dict, status: str, reason: str = "") -> None:
    if not state.get("attempts"):
        return
    entry = state["attempts"][-1]
    entry["status"] = status
    if reason:
        entry["reason"] = reason
    for key in ("counts", "seconds", "job"):
        if state.get(key) is not None:
            entry[key] = state[key]


def finish_failure(args, state: dict, kind: str, reason: str, extra: str = "") -> int:
    status = {"patch-conflict": "blocked", "canary": "broken",
              "mostly-error": "broken"}.get(kind, "failed")
    state["status"] = status
    detail = reason
    if extra:
        detail += f"（{extra}）"
    state["reason"] = f"{kind}: {detail}"
    say({"blocked": "BLOCKED", "broken": "BROKEN", "failed": "FAILED"}[status] + ":",
        state["reason"])
    hint = (f"\n补丁串需要在 {PATCHES}/{args.target}.mbox 上重做。"
            if kind == "patch-conflict" else "")
    feishu_text(f"DigitalMate 夜间 GAIA（{args.target}）"
                f"{'被跳过' if status == 'blocked' else '失败'}：{state['reason']}{hint}")
    return 3 if status == "blocked" else 1


# ---------------------------------------------------------------- catalogue + runtime

def prepare_catalogue(target: str, cfg: dict, sha: str) -> Path:
    cat = Path(cfg["catalogue"])
    adapter = cat / "agents/digitalmate"
    # main (v3.1) has no .nullius directory: the adapter is entirely ours (dmcat-main).
    # release ships its own .nullius adapter, and our override fixes the answer semantics.
    source = worktree(target) / ".nullius/agents/digitalmate"
    if source.is_dir():
        for name in ("run.py", "gateway.py", "prepare.py"):
            shutil.copy2(source / name, adapter / name)

    bundled = json.loads(BUNDLED_AGENT.read_text())
    pinned = bundled["versions"]["hive-workspace-pr699"]
    keep = ["agent.task/v1", "agent.workspace/v1", "agent.search/v1"]
    proven = {k: v for k, v in (pinned.get("proven") or {}).items() if k in keep}
    definition = json.loads((adapter / "agent.json").read_text())
    definition["upstream"]["tested"] = sha
    definition["summary"] = f"DigitalMate {cfg['title']} (nightly pin)"
    definition["offers"] = list(proven)
    definition["proven"] = proven
    definition["env"] = product_env(target)
    (adapter / "agent.json").write_text(json.dumps(definition, indent=2) + "\n")

    # Bench-maintained adapter overrides (see README): a fix that must land before the product
    # repo's own .nullius adapter catches up. Only gateway.py is overridden today.
    override = HOME / "adapter" / target
    if (override / "gateway.py").is_file():
        shutil.copy2(override / "gateway.py", adapter / "gateway.py")
        say(f"adapter: applied {override/'gateway.py'}")

    # The adapter's own per-task deadline: 600s cuts off about one task in ten (release's
    # .nullius default); v3.1's gateway ships 1800, which ADAPTER_TIMEOUT also defaults to.
    gateway = adapter / "gateway.py"
    text = gateway.read_text()
    for default in ("timeout: float = 600", "timeout: float = 1800"):
        if default in text:
            gateway.write_text(text.replace(default, f"timeout: float = {ADAPTER_TIMEOUT}"))
            break
    else:
        if f"timeout: float = {ADAPTER_TIMEOUT}" not in text:
            say(f"warning: no submit_task timeout default found in {gateway}; adapter timeout left as is")

    # run.py drops every DIGITALMATE_* variable before starting the product (trial isolation),
    # so the settings above only reach it when the adapter forwards them on purpose.
    # v3.1's run.py (main) forwards its own list; only the release adapter needs this stitch.
    runner = adapter / "run.py"
    text = runner.read_text()
    anchor = '        for key in ("NO_PROXY", "no_proxy"):'
    if anchor not in text and target != "main":
        raise RuntimeError(f"{runner} no longer has the env anchor the search settings need; "
                           "check the adapter after the next upstream change")
    if "DIGITALMATE_PAGE_READ_PROXY" not in text and target != "main":
        forward = ('        # Bench settings the operator passes in (see dm-cron): the sandbox reaches the\n'
                   '        # internet only through its HTTP proxy, and the product defaults to direct reads.\n'
                   '        for name in ("DIGITALMATE_PAGE_READ_PROXY", "DIGITALMATE_FREE_SEARCH_KEENABLE",\n'
                   '                     "DIGITALMATE_KEENABLE_API_KEY", "DIGITALMATE_SEARCH_KEENABLE_KEY_FILE",\n'
                   '                     "DIGITALMATE_FREE_SEARCH_FALLBACK",\n'
                   '                     "DIGITALMATE_WORKSWARM_TRAJECTORY_ENABLED"):\n'
                   '            if os.environ.get(name):\n'
                   '                env[name] = os.environ[name]\n')
        text = text.replace(anchor, forward + anchor)

    # The trial state (and the trajectory store inside it) is a temp dir removed on exit.
    # Copy the WorkSwarm/Bee trajectories into the task workspace, which Nullius keeps.
    if "digitalmate-trajectories" not in text and ".bench-trajectories" not in text and target != "main":
        end_anchor = '            for signum, handler in previous.items():'
        if end_anchor not in text:
            raise RuntimeError(f"{runner} no longer has the shutdown anchor for the trajectory export")
        export = ('            # Bench evidence: export trajectory_ui stores before trial state is deleted.\n'
                  '            traces = Path.cwd() / ".bench-trajectories"\n'
                  '            for lane_name in ("workswarm", "bee-workswarm"):\n'
                  '                source_trace = state / lane_name / ".jiuwenswarm" / ".trace"\n'
                  '                if not source_trace.is_dir():\n'
                  '                    continue\n'
                  '                target_trace = traces / lane_name\n'
                  '                target_trace.mkdir(parents=True, exist_ok=True)\n'
                  '                for item in source_trace.iterdir():\n'
                  '                    if item.is_dir():\n'
                  '                        shutil.copytree(item, target_trace / item.name, dirs_exist_ok=True)\n'
                  '                    else:\n'
                  '                        shutil.copy2(item, target_trace / item.name)\n')
        text = text.replace(end_anchor, export + end_anchor)
    if "import shutil" not in text:
        text = text.replace("import signal\n", "import shutil\nimport signal\n")
    runner.write_text(text)
    return cat


def prepare_runtime(target: str, cat: Path) -> None:
    env = dict(os.environ)
    env["NULLIUS_CATALOGUE"] = str(cat)
    log = LOGS / f"prepare-{target}.log"
    LOGS.mkdir(parents=True, exist_ok=True)
    before = {d.name for d in RUNTIME_DIR.iterdir() if d.is_dir()}
    t0 = time.time()
    with log.open("w") as fh:
        p = subprocess.run([str(PY), str(cat / "agents/digitalmate/prepare.py"), "--source", str(SRC)],
                           cwd=cat, env=env, stdout=fh, stderr=subprocess.STDOUT)
    if p.returncode != 0:
        # a half-built runtime is exactly the 1-3G of garbage that fills the disk next night
        for name in {d.name for d in RUNTIME_DIR.iterdir() if d.is_dir()} - before:
            if not (RUNTIME_DIR / name / ".digitalmate-runtime-ready").is_file():
                if _remove_runtime(RUNTIME_DIR / name):
                    say("removed incomplete runtime", name)
        raise RuntimeError(f"prepare.py exit {p.returncode}; see {log}")
    say(f"runtime prepared in {time.time() - t0:.0f}s")

    fit = run([str(NULLIUS), "standard", "fit", "gaia"], env=env, check=False, quiet=True)
    if "digitalmate" not in (fit.stdout or ""):
        raise RuntimeError("standard fit gaia does not offer digitalmate: " + (fit.stdout or "")[-800:])


# ---------------------------------------------------------------- run

def run_gaia(target: str, cfg: dict, cat: Path, limit: str, units: str = "",
             suffix: str = "") -> tuple[Path, int, float]:
    env = auth_env()
    env["NULLIUS_CATALOGUE"] = str(cat)
    name = f"{target}{suffix}-{datetime.now():%Y%m%d-%H%M}"
    job = JOBS / target / name
    job.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(NULLIUS), "standard", "run", "gaia", "digitalmate",
           "--dataset", DATASET, "--model", MODEL, "--provider", "custom",
           "--backend", "container", "-j", CONCURRENCY,
           "--timeout", f"agent={AGENT_TIMEOUT}",
           "--jobs", str(JOBS / target), "--name", name]
    if units:
        cmd += ["--units", units]
    if limit:
        cmd += ["--limit", str(limit)]
    say(f"run {name} on {DATASET} at -j {CONCURRENCY}")
    LOGS.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with (LOGS / f"{target}-nullius.log").open("w") as fh:
        code = subprocess.call(cmd, stdout=fh, stderr=subprocess.STDOUT, env=env)
    seconds = time.time() - t0
    say(f"run finished, exit {code} in {seconds:.0f}s")
    return job, code, seconds


def result_counts(job: Path) -> dict:
    paths = glob.glob(str(job / "*/result.json"))
    passed = errors = 0
    types, seconds = {}, []
    for p in paths:
        d = json.load(open(p))
        reward = (d.get("verifier_result") or {}).get("rewards", {}).get("reward")
        exc = (d.get("exception_info") or {}).get("exception_type")
        passed += reward == 1.0
        errors += bool(exc) and reward != 1.0
        if exc:
            types[exc] = types.get(exc, 0) + 1
        execution = d.get("agent_execution") or {}
        try:
            seconds.append((datetime.fromisoformat(execution["finished_at"])
                            - datetime.fromisoformat(execution["started_at"])).total_seconds())
        except Exception:
            pass
    return {"results": len(paths), "pass": passed, "error": errors, "types": types,
            "max_seconds": round(max(seconds)) if seconds else None}


def canary(target: str, cfg: dict, cat: Path, suffix: str = "") -> tuple[bool, dict, Path]:
    """Two tasks before the real run: a product that cannot answer at all fails them both in
    seconds, and the night is skipped instead of spending hours on 165 identical failures."""
    job, _, _ = run_gaia(target, cfg, cat, limit="2", suffix=suffix + "-canary")
    counts = result_counts(job)
    broken = (counts["results"] == 2 and counts["pass"] == 0 and counts["error"] == 2
              and (counts["max_seconds"] or 9999) <= 90)
    return (not broken), counts, job


# ---------------------------------------------------------------- dashboard

class NoBoardAccess(RuntimeError):
    """The board repo is unreachable with this token. Not a run failure."""


def gh(path: str, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"https://api.github.com/repos/{DASH['repo']}{path}", data=data, method=method,
        headers={"Authorization": f"Bearer {token()}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            payload = r.read()
            return json.loads(payload) if payload else {}
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise NoBoardAccess(f"{method} /repos/{DASH['repo']}{path}: HTTP {e.code}") from e
        raise


def get_file(path: str) -> tuple[str, str] | None:
    try:
        d = gh(f"/contents/{path}?ref={DASH['branch']}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    return base64.b64decode(d["content"]).decode(), d["sha"]


def put_file(path: str, text: str, message: str) -> None:
    for attempt in range(4):
        existing = get_file(path)
        body = {"message": message, "branch": DASH["branch"],
                "content": base64.b64encode(text.encode()).decode()}
        if existing:
            body["sha"] = existing[1]
        try:
            gh(f"/contents/{path}", "PUT", body)
            return
        except urllib.error.HTTPError as e:
            if e.code in (409, 422) and attempt < 3:
                time.sleep(2 + attempt * 3)
                continue
            raise


def verify_contracts(target: str, cat: Path, sha: str) -> None:
    """Name the broken interface before a run, instead of letting the canary fail opaquely."""
    report = contracts.Report()
    if target == "main":
        contracts.check_v31_worktree(worktree(target), report)
        contracts.check_v31_adapter(cat, report)
    else:
        contracts.check_worktree(worktree(target), report)
        contracts.check_override(HOME / "adapter" / target, report)
        contracts.check_catalogue(cat, sha, report)
        contracts.check_env(report)
        contracts.check_nullius(report)
    say("contracts:", report.checked, "checked,", len(report.failures), "broken")
    if not report.ok:
        raise RuntimeError("interface contract broken: " + "; ".join(report.failures[:8]))


def disambiguate_id(run_id: str, smoke: bool) -> str:
    """Two runs on the same day (cron + manual) must not overwrite each other's board entry."""
    if smoke:
        return run_id
    try:
        current = get_file(f"{DASH['dir']}/runs.json")
    except urllib.error.HTTPError as e:
        # 401/403: this token cannot read the board repo (a personal install, or a PAT
        # without access). The board is optional; the run is not. See publish_no_board().
        raise NoBoardAccess(f"cannot read {DASH['repo']}: HTTP {e.code}") from e
    if not current:
        return run_id
    try:
        doc = json.loads(current[0])
    except Exception:
        return run_id
    if not any(r.get("id") == run_id for r in doc.get("runs", [])):
        return run_id
    candidate = f"{run_id}-{datetime.now():%H%M}"
    say("board: id", run_id, "already used today; publishing as", candidate)
    return candidate


def publish(entry: dict, run_file: Path) -> None:
    base = f"{DASH['dir']}/{entry['file']}"
    put_file(base, run_file.read_text(), f"bench(gaia-165): {entry['id']} {entry['raw']}")
    say("pushed", base)

    runs_path = f"{DASH['dir']}/runs.json"
    for attempt in range(4):
        current = get_file(runs_path)
        if not current:
            doc = {"runs": []}
        else:
            doc = json.loads(current[0])
        runs = [r for r in doc.get("runs", []) if r.get("id") != entry["id"]]
        doc["runs"] = [entry] + runs
        # the file's own shape: indent=1, no trailing newline, so the diff stays at the entry
        text = json.dumps(doc, ensure_ascii=False, indent=1)
        try:
            put_file(runs_path, text, f"bench(gaia-165): add {entry['id']}")
            say("updated", runs_path, f"({len(doc['runs'])} runs)")
            break
        except urllib.error.HTTPError as e:
            if attempt < 3:
                time.sleep(2 + attempt * 3)
                continue
            raise

    try:
        gh(f"/actions/workflows/{DASH['workflow']}/dispatches", "POST",
           {"ref": DASH["workflow_ref"]})
        say("triggered Deploy to GitHub Pages")
    except Exception as e:
        say("warning: could not dispatch the Pages deploy:", e)


# ---------------------------------------------------------------- housekeeping

def _remove_runtime(d: Path) -> bool:
    """Delete one runtime dir unless an install/run still holds its lock."""
    lock = Path(str(d) + ".lock")
    try:
        fh = open(lock, "a")
    except Exception:
        return False
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    shutil.rmtree(d, ignore_errors=True)
    lock.unlink(missing_ok=True)
    fh.close()
    return True


def _runtimes_in_use() -> set[Path]:
    """Runtime dirs a running container mounts: another job may be using them right now."""
    try:
        ids = subprocess.run(["docker", "ps", "-q"], capture_output=True, text=True,
                             timeout=20).stdout.split()
        if not ids:
            return set()
        out = subprocess.run(["docker", "inspect", "--format",
                              "{{range .Mounts}}{{.Source}}\n{{end}}"] + ids,
                             capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return set()
    return {Path(line).resolve()
            for line in out.splitlines()
            if "/standard/agents/" in line and line.strip()}


def prune_runtimes(keep: int = KEEP_RUNTIMES) -> None:
    """Keep the newest KEEP_RUNTIMES complete runtimes; always drop failed installs.

    A failed install has no .digitalmate-runtime-ready marker and can be several GB;
    the 12h "may still be in use" grace only applies to complete runtimes.
    """
    dirs = sorted((d for d in RUNTIME_DIR.iterdir() if d.is_dir()),
                  key=lambda d: d.stat().st_mtime, reverse=True)
    in_use = _runtimes_in_use()
    marked = [d for d in dirs if (d / ".digitalmate-runtime-ready").is_file()]
    unmarked = [d for d in dirs if not (d / ".digitalmate-runtime-ready").is_file()]
    removed = 0
    for d in unmarked:
        removed += _remove_runtime(d)
    for d in marked[keep:]:
        if time.time() - d.stat().st_mtime < 12 * 3600:
            continue
        if d.resolve() in in_use:
            say("keep runtime in use by a running container:", d.name)
            continue
        removed += _remove_runtime(d)
    if removed:
        say(f"pruned {removed} agent runtime(s)")


def prune_archives(state_dir: Path) -> None:
    cutoff = time.time() - int(os.environ.get("DM_ARCHIVE_KEEP_DAYS", "3")) * 86400
    for path in state_dir.glob("archive-*"):
        if path.is_dir() and path.stat().st_mtime < cutoff:
            shutil.rmtree(path, ignore_errors=True)


def free_gb(path: str = "/") -> float:
    return shutil.disk_usage(path).free / 1e9


def ensure_disk(target: str) -> tuple[bool, str]:
    """A run installs a ~3.2G runtime; below the floor, clean what is safe and re-check."""
    have = free_gb()
    if have >= DISK_MIN_GB:
        return True, f"{have:.1f}G free"
    say(f"disk low: {have:.1f}G free (< {DISK_MIN_GB}G); pruning")
    prune_runtimes()
    for name in ("main", "release"):
        prune_jobs(name)
    have = free_gb()
    if have < DISK_MIN_GB:
        # still short: keep only the newest complete runtime (a re-install is minutes)
        prune_runtimes(keep=1)
        have = free_gb()
    if have >= DISK_MIN_GB:
        say(f"disk after pruning: {have:.1f}G free")
        return True, f"{have:.1f}G free after pruning"
    return False, f"only {have:.1f}G free, need {DISK_MIN_GB}G for the runtime install"


def prune_jobs(target: str) -> None:
    cutoff = time.time() - KEEP_DAYS * 86400
    root = JOBS / target
    if not root.is_dir():
        return
    for d in root.iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)


def pyarrow_python() -> str | None:
    pattern = str(paths.UPSTREAMS.parent / "drivers/gaia/*/.venv/bin/python")
    for p in sorted(glob.glob(pattern)):
        try:
            if subprocess.run([p, "-c", "import pyarrow"], capture_output=True).returncode == 0:
                return p
        except Exception:
            continue
    return None


def feishu_text(text: str) -> None:
    env_file = FEISHU_ENV
    if not env_file.exists():
        return
    cred = {}
    for line in env_file.read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            cred[k.strip()] = v.strip()

    def post(url, payload, tok=None):
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    try:
        tok = post("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                   {"app_id": cred.get("FEISHU_APP_ID"), "app_secret": cred.get("FEISHU_APP_SECRET")}
                   )["tenant_access_token"]
        post("https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
             {"receive_id": cred.get("FEISHU_CHAT_ID"), "msg_type": "text",
              "content": json.dumps({"text": text}, ensure_ascii=False)}, tok)
    except Exception as e:
        say("warning: feishu alert failed:", e)


# ---------------------------------------------------------------- evidence archive

def previous_product_rate(state_dir: Path, current_name: str) -> float | None:
    """The last posted run's product rate for this target, for the regression draft."""
    best = None
    for path in sorted(state_dir.glob("20*.json")):
        if path.name >= current_name:
            continue
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        if data.get("smoke") or (data.get("counts") or {}).get("results") != 165:
            continue
        product = (data.get("board") or {}).get("product")
        if product is not None:
            best = product
    return best


def failing_units(job: Path | None) -> list[str]:
    if not job or not job.is_dir():
        return []
    out = []
    for result in sorted(job.glob("*/result.json")):
        try:
            data = json.loads(result.read_text())
        except Exception:
            continue
        if (data.get("exception_info") or {}).get("exception_type"):
            out.append(result.parent.name.split("__")[0])
    return out


def repro_readme(target: str, ref: str, sha: str, image: str, model: str) -> str:
    return f"""# Repro: DigitalMate {ref} + nullius patch on GAIA ({target})

Everything here is pinned to the run recorded in the manifest.

1. Source: openJiuwen-ai/DigitalMate `{sha}` (the branch head with the 5-commit nullius
   integration series in `run-identity.json`; the adapter files are copied beside this README).
2. Image: `{image}` (a digest when the manifest has one; the product itself is a venv built
   from the source commit, not an image).
3. Command (from the repository root of the benchmark):

   ```bash
   NULLIUS_CATALOGUE=<catalogue> {NULLIUS} standard run gaia digitalmate \
     --dataset gaia-validation --model {model} --provider custom --backend container \
     -j 4 --timeout agent=1800 --jobs <jobs> --name <job>
   ```

4. Environment: `DIGITALMATE_PAGE_READ_PROXY=1`, `DIGITALMATE_FREE_SEARCH_KEENABLE=0`
   (the trial container has no direct route out; page reads must use the operator proxy, and
   Keenable's public endpoint is unreachable without an API key).
5. One task: `--units failing-units.txt` (ids listed there failed on the agent this run).
6. Judgment: `verifier/score.json` holds reward and reason; PASS is reward 1.0.
"""


def attach_evidence(run_id: str, block: dict) -> bool:
    """Put the public bundle link into runs.json for this run, then redeploy.

    The evidence archive is built after the board is published (uploading takes minutes),
    so the link is attached by a second small data commit instead of delaying the result.
    """
    path = f"{DASH['dir']}/runs.json"
    for attempt in range(4):
        current = get_file(path)
        if not current:
            return False
        doc = json.loads(current[0])
        hit = False
        for run in doc.get("runs", []):
            if run.get("id") == run_id:
                run["evidence"] = block
                hit = True
        if not hit:
            say("evidence: run", run_id, "not in runs.json yet")
            return False
        text = json.dumps(doc, ensure_ascii=False, indent=1)
        try:
            put_file(path, text, f"bench(gaia-165): attach evidence bundle to {run_id}")
            break
        except urllib.error.HTTPError:
            if attempt < 3:
                time.sleep(2 + attempt * 3)
                continue
            return False
    try:
        gh(f"/actions/workflows/{DASH['workflow']}/dispatches", "POST",
           {"ref": DASH["workflow_ref"]})
        say("evidence: attached to", run_id, "and redeployed")
    except Exception as error:
        say("evidence: attached, redeploy dispatch failed:", error)
    return True


def publish_bundle(args, state: dict, result: dict) -> None:
    """Pack the run as a slim public zip (GitHub release asset) and link it on the board."""
    run_dir = result.get("dir") or (state.get("archive") or {}).get("dir")
    if not run_dir:
        return
    started = state.get("started") or datetime.now().isoformat(timespec="seconds")
    stamp = datetime.fromisoformat(started).strftime("%Y%m%d-%H%M")
    tag = f"bench-evidence-{stamp}"
    counts = state.get("counts") or {}
    notes = (f"DigitalMate `{state.get('sha')}` · {state.get('ref')} · GAIA validation 165 · "
             f"{state.get('model')} · -j {state.get('concurrency')}.\n"
             f"Raw {counts.get('pass')}/{counts.get('results')}. Full bundle: every archived object, "
             f"including `repro/inputs.tar.gz` (task attachments + WorkSwarm/Bee trajectories).")
    proc = subprocess.run([PY, str(HOME / "bundle.py"), "--run-dir", run_dir,
                           "--tag", tag, "--title", f"GAIA evidence {stamp} ({args.target})",
                           "--notes", notes], capture_output=True, text=True, timeout=3600)
    try:
        bundle = json.loads(proc.stdout or "{}")
    except Exception:
        bundle = {}
    if proc.returncode != 0 or not bundle.get("verified"):
        say("evidence bundle failed:", (proc.stderr or proc.stdout or "")[-300:])
        return
    block = {"format": "zip", "bundle_url": bundle["bundle_url"],
             "bundle_bytes": bundle["size_bytes"], "bundle_sha256": bundle["sha256"],
             "archive_run_id": bundle["archive_run_id"],
             "contents": "完整证据包：summary、logs、逐题 reports、repro，含 repro/inputs.tar.gz（任务附件与 Bee 轨迹）"}
    state.setdefault("archive", {})["bundle"] = block
    if not (args.limit or args.units):
        published_id = (state.get("board") or {}).get("id") or f"dm-{args.target}-{datetime.now():%Y%m%d}"
        attach_evidence(published_id, block)
    say("evidence bundle:", bundle["bundle_url"], bundle["size_bytes"], "bytes")


def prune_releases(keep: int = 14) -> None:
    """Keep the newest `keep` bench-evidence releases; a full bundle is ~0.5 GB each."""
    try:
        doc = gh("/releases?per_page=100")
    except Exception as error:
        say("release prune: cannot list releases:", error)
        return
    # Only nightly's own stamped bundles (bench-evidence-YYYYMMDD-HHMM) are pruned; the
    # curated historical tags (date-only, competitor) are left alone.
    auto = re.compile(r"^bench-evidence-\d{8}-\d{4}$")
    bench = [r for r in doc if isinstance(r, dict) and auto.match(str(r.get("tag_name", "")))]
    bench.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    for release in bench[keep:]:
        try:
            gh(f"/releases/{release['id']}", "DELETE")
            tag = release["tag_name"]
            try:
                gh(f"/git/refs/tags/{tag}", "DELETE")
            except Exception:
                pass
            say("release prune: removed", tag)
        except Exception as error:
            say("release prune failed:", release.get("tag_name"), error)


def finish_archive(args, cfg, state: dict, arc: dict, state_dir: Path) -> None:
    """Collect, manifest and (for real runs) upload this run's evidence."""
    status = state.get("status", "failed")
    counts = state.get("counts") or {}
    results, errors, passed = counts.get("results", 0), counts.get("error", 0), counts.get("pass", 0)
    if status in ("blocked", "broken"):
        test_status = "blocked"
    elif status in ("ran", "ran-with-error") and results:
        test_status = "passed" if state.get("exit") == 0 else "failed"
    else:
        test_status = "failed"

    job_path = state.get("job") or (state.get("canary") or {}).get("job")
    job = Path(job_path) if job_path else None
    board = state.get("board") or {}
    judged = results - errors
    rate = round(passed / judged, 4) if judged else None
    previous = previous_product_rate(state_dir, Path(state.get("state_file", "")).name or "")
    image_ref = (json.loads((job / "config.json").read_text()).get("standard", {}).get("image")
                 if job and (job / "config.json").is_file() else None)
    image_key = evidence.prefix_for(arc["run_id"], arc["attempt"]) + "/manifest.json"
    issues_dir = Path(arc["dir"]) / "issues"
    image = evidence.image_identity(image_ref) if image_ref else {}
    image_label = image.get("registry_reference") or image.get("tag") or image_ref

    meta = {
        "target": args.target, "ref": cfg["ref"], "sha": state.get("sha") or "",
        "model": MODEL, "date": date.today().isoformat(), "rate": rate,
        "previous_rate": previous, "pass": passed, "judged": judged,
        "run_id": arc["run_id"], "job_name": job.name if job else None,
        "catalogue": state.get("catalogue", ""), "product_env": product_env(),
        "image": image_label, "issues_dir": str(issues_dir),
        "obs": {"bucket": evidence.BUCKET, "manifest_key": image_key},
        "reproduction_status": "not_verified", "command": state.get("command", ""),
    }
    try:
        draft_index = issue_drafts.drafts(job, meta)
        if args.create_issues and draft_index.get("issues"):
            created = issue_drafts.create(issues_dir / "index.json", token())
            say("issues created:", json.dumps(created, ensure_ascii=False))
    except Exception as error:
        say("warning: issue drafts failed:", error)

    ctx = {
        "run_id": arc["run_id"], "run_dir": arc["dir"], "attempt": arc["attempt"],
        "target": args.target, "ref": cfg["ref"], "sha": state.get("sha") or "",
        "job": str(job) if job else None, "job_name": job.name if job else None,
        "catalogue": state.get("catalogue", ""), "image_ref": image_ref,
        "board_file": str(state_dir / (f"dm-{args.target}-{datetime.now():%Y%m%d}"
                                       + ("-smoke" if (args.limit or args.units) else "") + ".json")),
        "model": MODEL, "concurrency": CONCURRENCY, "product_env": product_env(),
        "test_status": test_status, "reproduction_status": "not_verified",
        "window": board.get("window"), "counts": counts, "date": date.today().isoformat(),
        "timeout": AGENT_TIMEOUT, "aggregate": evidence.aggregate(job),
        "issue_count": len(json.loads((issues_dir / "index.json").read_text()).get("issues", []))
        if (issues_dir / "index.json").is_file() else 0,
        "failing_units": failing_units(job), "issues_dir": str(issues_dir),
        "patch_series": str(PATCHES / f"{args.target}.mbox"),
        "command": state.get("command", ""),
        "repro_readme": repro_readme(args.target, cfg["ref"], state.get("sha") or "",
                                     image_label or "未记录", MODEL),
        "summary": {k: v for k, v in state.items() if k not in ("archive",)},
    }
    upload = not (args.limit or args.units or args.no_upload)
    result = evidence.archive_run(ctx, do_upload=upload)
    state["archive"].update(result)
    say("archive:", result.get("status"), result.get("objects"), "objects",
        result.get("bytes"), "bytes", "->", result.get("manifest"))
    missing = result.get("missing") or []
    no_credentials = any("缺少 OBS 凭据" in str(item) for item in missing)
    if no_credentials:
        say(f"archive: local evidence only (no OBS credentials in {ENV_FILE})")
    prune_archives(state_dir)
    if result.get("status") == "failed" and upload and not no_credentials:
        feishu_text(f"DigitalMate 夜间 GAIA（{args.target}）证据归档失败：{result.get('missing')}")
    # The public evidence bundle is tied to the board entry: targets that stay off the
    # board (on_board=False) get neither. The private OBS mirror still runs.
    if upload and (cfg.get("on_board", True) or args.force_publish):
        try:
            publish_bundle(args, state, result)
            prune_releases()
        except Exception as error:
            say("evidence bundle step failed:", error)
            feishu_text(f"DigitalMate 夜间 GAIA（{args.target}）证据包发布失败：{error}")


def attach_run_report(out: Path, state_dir: Path, entry: dict, target: str,
                      smoke: bool) -> dict | None:
    """Write the release board's three-line report into the run JSON and its runs.json entry.

    Only full release runs have a 165-task denominator and a pass@3 baseline; a report
    failure must never cost the run its board entry, so errors are logged and swallowed.
    """
    if smoke or target != "release":
        return None
    try:
        rep = runreport.build_report(out, state_dir, target)
    except Exception as error:
        say("warning: run report failed:", error)
        return None
    if not rep:
        return None
    try:
        current = json.loads(out.read_text(encoding="utf-8"))
        current["report"] = rep
        out.write_text(json.dumps(current, ensure_ascii=False, indent=1), encoding="utf-8")
        entry["report"] = {k: rep[k] for k in ("lines", "tone", "generated")}
        (state_dir / (out.name + ".entry.json")).write_text(
            json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
        say("report:", " ｜ ".join(rep["lines"]))
    except Exception as error:
        say("warning: run report write failed:", error)
        return None
    return rep


def execute_attempt(args, cfg: dict, state: dict, state_dir: Path, sha: str,
                    attempt: str, fallback: dict | None = None) -> int:
    """Prepare, run and publish one attempt at a resolved commit.

    Failures another (known-good) commit may avoid raise Retryable; main decides whether to
    fall back. Everything else keeps the old behaviour.
    """
    target = args.target
    state["attempt"] = attempt
    state.pop("reason", None)
    try:
        cat = prepare_catalogue(target, cfg, sha)
    except RuntimeError as e:
        raise Retryable("prepare-catalogue", f"{type(e).__name__}: {e}") from e
    state["catalogue"] = str(cat)
    try:
        verify_contracts(target, cat, sha)
    except RuntimeError as e:
        raise Retryable("contracts", f"{type(e).__name__}: {e}") from e
    prepare_runtime(target, cat)

    suffix = "-fallback" if attempt == "fallback" else ""
    if not (args.no_canary or args.limit or args.units):
        healthy, canary_counts, canary_job = canary(target, cfg, cat, suffix=suffix)
        state["canary"] = {**canary_counts, "job": str(canary_job)}
        say("canary:", canary_counts)
        if not healthy:
            raise Retryable("canary", ("the product fails its first two tasks in seconds "
                                       f"({canary_counts['types']}); skipped the full run"))

    state["command"] = (f"NULLIUS_CATALOGUE={cat} {NULLIUS} standard run gaia digitalmate "
                        f"--dataset {DATASET} --model {MODEL} --provider custom --backend container "
                        f"-j {CONCURRENCY} --timeout agent={AGENT_TIMEOUT} --jobs {JOBS / target}")
    job, code, seconds = run_gaia(target, cfg, cat, args.limit, args.units, suffix=suffix)
    counts = result_counts(job)
    state.update(job=str(job), exit=code, seconds=round(seconds, 1), counts=counts)
    say("results:", counts)
    if counts["results"] == 0:
        raise Retryable("no-results", "no result.json in the job")
    # A run where nearly every task dies on the agent is an integration failure, not a score:
    # keep it off the board (the past release runs errored on 16% of tasks, not 90%).
    if counts["pass"] == 0 and counts["error"] >= 0.9 * counts["results"]:
        raise Retryable("mostly-error", (f"{counts['error']}/{counts['results']} tasks failed "
                                         "on the agent; not published to the dashboard"))

    board_py = pyarrow_python()
    if not board_py:
        raise RuntimeError("no python with pyarrow found under the GAIA driver")
    smoke = bool(args.limit or args.units)
    base_id = (f"dm-{target}-{datetime.now():%Y%m%d}"
               + ("-smoke" if smoke else "")
               + ("-fallback" if attempt == "fallback" else ""))
    try:
        run_id = disambiguate_id(base_id, smoke)
    except NoBoardAccess as e:
        say("board: no access (", e, "); keeping the plain id")
        run_id = base_id
    out = state_dir / f"{run_id}.json"
    if should_record_last_good(attempt, smoke, counts):
        record_last_good(target, state_dir, sha, counts, run_id, seconds)

    reason_cn = FALLBACK_REASONS.get((fallback or {}).get("trigger", ""),
                                     (fallback or {}).get("reason", ""))
    # A second run on the same day must be distinguishable in the run picker, not just by
    # the commit column: keep the start time and the short sha in its label.
    if fallback:
        label = (f"{datetime.now():%Y-%m-%d} · {cfg['title']} @ {sha[:8]}"
                 f"（fallback：{reason_cn}）")
    elif run_id == base_id:
        label = f"{datetime.now():%Y-%m-%d} · {cfg['title']}（自动夜间）"
    else:
        label = f"{datetime.now():%Y-%m-%d %H:%M} · {cfg['title']} @ {sha[:8]}"
    penv = product_env()
    search = (f"页面读取经运营方代理（PAGE_READ_PROXY={penv['DIGITALMATE_PAGE_READ_PROXY']}）· "
              f"Keenable={'开' if penv['DIGITALMATE_FREE_SEARCH_KEENABLE'] == '1' else '关'}")
    note = f"自动夜间 · {CONCURRENCY} 并发 · 单题 1800s · {MODEL} · {search}"
    if fallback:
        note = fallback_note(fallback.get("baseline") or {}, reason_cn) + note
    backend = (f"Nullius standard（本机 Docker，每题独立容器 + relay）· {CONCURRENCY} 并发 · "
               f"单题上限 1800s（适配器 1800s）· {MODEL} · {search}")
    classification = (f"{cfg['ref']} + Nullius 补丁串（适配器 + project workspace 绑定）· 自动夜间。"
                      f"{search}。"
                      "PASS=reward 1.0；ERROR=未跑完（回合超时 / 产品异常）；FAIL=答错或未交格式。"
                      "agent.search/v1 的证明沿用 c0591ca。")
    if fallback:
        base = fallback.get("baseline") or {}
        classification += (f" 本轮为 fallback：head 端{reason_cn}，改用 "
                           f"{base.get('date', '?')} 的成功版本 {str(base.get('sha', ''))[:12]}。")
    board = run([board_py, str(HOME / "board.py"), "--job", str(job), "--out", str(out),
                 "--run-id", run_id, "--label", label, "--target", target, "--sha", sha,
                 "--client", f"digitalmate {cfg['ref']} + nullius patch ({sha[:12]})",
                 "--backend", backend, "--note", note,
                 "--classification-note", classification], quiet=True)
    built = json.loads(board.stdout.strip().splitlines()[-1])

    # The release board carries a three-line report above the KPIs: this run's numbers,
    # the task-level move against the previous run, and whether that move is inside the
    # spread measured by the pass@3 series.  Smoke/units runs have no comparable 165-task
    # denominator, so they never produce one.
    attach_run_report(out, state_dir, built["entry"], target, smoke)

    state["board"] = built["entry"]
    say("board:", built["raw"], built["product"], built["buckets"])

    if (args.dry_run or args.no_publish
            or (not cfg.get("on_board", True) and not args.force_publish)):
        say("publish skipped" + (" (dry run)" if args.dry_run
                                  else " (--no-publish)" if args.no_publish
                                  else " (main is off the board until the Bee report chain works)"))
    else:
        try:
            publish(built["entry"], out)
            state["published"] = True
        except NoBoardAccess as e:
            # A board the token cannot reach is a degraded install, not a broken run: the
            # numbers are on disk either way, and a nightly that fails over a dashboard
            # nobody granted access to would be silent for the wrong reason.
            say("publish skipped (no board access):", e)
            state["published"] = False
            state["publish_skipped"] = str(e)

    state["status"] = "ran" if code == 0 else "ran-with-error"
    prune_jobs(target)
    return 0 if code == 0 else 1


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=sorted(TARGETS), required=True)
    ap.add_argument("--limit", default="", help="smoke runs: only this many tasks")
    ap.add_argument("--units", default="", help="only the unit ids this file lists")
    ap.add_argument("--no-canary", action="store_true", help="skip the 2-task health check")
    ap.add_argument("--no-publish", action="store_true")
    ap.add_argument("--force-publish", action="store_true",
                    help="publish to the board even for a target that is off it by default (main)")
    ap.add_argument("--no-archive", action="store_true", help="do not build/upload evidence")
    ap.add_argument("--no-upload", action="store_true", help="build evidence, skip the OBS upload")
    ap.add_argument("--create-issues", action="store_true",
                    help="also create the drafted issues on GitHub (off by default)")
    ap.add_argument("--dry-run", action="store_true", help="build the board file, do not publish")
    ap.add_argument("--no-fallback", action="store_true",
                    help="do not retry the last known-good commit when head fails")
    ap.add_argument("--fallback-to-last-good", action="store_true",
                    help="skip head and run the last known-good commit (ops/verification)")
    args = ap.parse_args()

    load_env_file()
    cfg = TARGETS[args.target]
    today = date.today().isoformat()
    if cfg["start_after"] and today < cfg["start_after"]:
        say(f"{args.target}: starts {cfg['start_after']}, nothing to do today ({today})")
        return 0

    state_dir = STATE / args.target
    state_dir.mkdir(parents=True, exist_ok=True)
    smoke = bool(args.limit or args.units)
    state = {"target": args.target, "ref": cfg["ref"], "date": today, "model": MODEL,
             "concurrency": CONCURRENCY, "smoke": smoke,
             "started": datetime.now().isoformat(timespec="seconds")}
    state_file = state_dir / f"{datetime.now():%Y%m%d-%H%M}.json"
    state["state_file"] = state_file.name
    arc = None
    if not args.no_archive:
        arc = evidence.new_archive_run(state_dir)
        state["archive"] = arc

    baseline = read_last_good(state_dir)
    disabled = bool(args.no_fallback) or os.environ.get("DM_FALLBACK", "1") == "0"
    state["attempts"] = []
    state["fallback"] = {
        "enabled": not disabled,
        "baseline": ({k: baseline.get(k) for k in ("sha", "date", "counts")}
                     if baseline else None)}
    (state_dir / "latest.json").write_text(json.dumps(state, ensure_ascii=False, indent=1))

    try:
        ok, why = preflight()
        state["preflight"] = why
        say("model preflight:", why)
        if not ok:
            state["status"] = "blocked"
            state["reason"] = why
            return 3

        prune_runtimes()
        disk_ok, disk_why = ensure_disk(args.target)
        state["disk"] = disk_why
        if not disk_ok:
            state["status"] = "blocked"
            state["reason"] = "disk: " + disk_why
            say("BLOCKED:", state["reason"])
            feishu_text(f"DigitalMate 夜间 GAIA（{args.target}）磁盘不足，已跳过：{disk_why}")
            return 3

        if args.fallback_to_last_good:
            if not baseline:
                state["status"] = "blocked"
                state["reason"] = f"no last-good baseline for {args.target}"
                say("BLOCKED:", state["reason"])
                feishu_text(f"DigitalMate 夜间 GAIA（{args.target}）{state['reason']}")
                return 3
            sha, why = prepare_last_good_source(args.target, cfg, baseline)
            if not sha:
                state["status"] = "blocked"
                state["reason"] = why
                say("BLOCKED:", why)
                feishu_text(f"DigitalMate 夜间 GAIA（{args.target}）{why}")
                return 3
            fallback = {"trigger": "manual", "reason": "--fallback-to-last-good",
                        "baseline": baseline, "from_sha": None, "to_sha": sha}
            state["fallback"] = {**fallback, "used": True}
            state["sha"] = sha
            if arc:
                arc["attempt"] = 2
            note_attempt(state, "last-good", sha, "running")
            try:
                code = execute_attempt(args, cfg, state, state_dir, sha, "fallback", fallback)
            except Retryable as error:
                update_attempt(state, "retryable", error.reason)
                return finish_failure(args, state, error.kind, error.reason, "manual fallback")
            update_attempt(state, state["status"])
            return code

        head_sha, reason = build_source(args.target, cfg)
        retry_kind = retry_reason = ""
        if not head_sha:
            retry_kind, retry_reason = "patch-conflict", reason
            note_attempt(state, "head", None, "blocked", reason)
        else:
            state["sha"] = head_sha
            note_attempt(state, "head", head_sha, "running")
            try:
                code = execute_attempt(args, cfg, state, state_dir, head_sha, "head")
                update_attempt(state, state["status"])
                return code
            except Retryable as error:
                retry_kind, retry_reason = error.kind, error.reason
                update_attempt(state, "retryable", error.reason)
                say(f"attempt head retryable: {error.kind}: {error.reason}")

        allowed, why = should_fallback(retry_kind, smoke=smoke, disabled=disabled,
                                       baseline=baseline, cfg=cfg)
        if not allowed:
            return finish_failure(args, state, retry_kind, retry_reason, why)
        sha, why = prepare_last_good_source(args.target, cfg, baseline)
        if not sha:
            return finish_failure(args, state, retry_kind, retry_reason, why)
        disk_ok, disk_why = ensure_disk(args.target)
        state["disk"] = disk_why
        if not disk_ok:
            return finish_failure(args, state, retry_kind, retry_reason, "disk: " + disk_why)

        fallback = {"trigger": retry_kind, "reason": retry_reason, "baseline": baseline,
                    "from_sha": head_sha, "to_sha": sha}
        state["fallback"] = {**fallback, "used": True}
        state["sha"] = sha
        if arc:
            arc["attempt"] = 2
        reason_cn = FALLBACK_REASONS.get(retry_kind, retry_kind)
        say(f"fallback: {reason_cn} -> last-good {sha} ({baseline.get('date')})")
        feishu_text(f"DigitalMate 夜间 GAIA（{args.target}）head 失败（{reason_cn}），"
                    f"正在回退到 {baseline.get('date')} 的 {str(sha)[:12]} 重跑。")
        note_attempt(state, "last-good", sha, "running")
        try:
            code = execute_attempt(args, cfg, state, state_dir, sha, "fallback", fallback)
        except Retryable as error:
            update_attempt(state, "retryable", error.reason)
            return finish_failure(args, state, error.kind, error.reason, "fallback also failed")
        update_attempt(state, state["status"])
        return code
    except Exception as e:
        state["status"] = "failed"
        state["reason"] = f"{type(e).__name__}: {e}"
        say("FAILED:", state["reason"])
        feishu_text(f"DigitalMate 夜间 GAIA（{args.target}）失败：{state['reason']}")
        return 1
    finally:
        if arc:
            try:
                finish_archive(args, cfg, state, arc, state_dir)
            except Exception as error:
                state.setdefault("archive", {}).update(
                    status="failed", error=f"{type(error).__name__}: {error}")
                say("warning: archive failed:", error)
        state["finished"] = datetime.now().isoformat(timespec="seconds")
        state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1))
        (state_dir / "latest.json").write_text(json.dumps(state, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    raise SystemExit(main())
