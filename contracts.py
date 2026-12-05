#!/usr/bin/env python3
"""Checks the interfaces the nightly pipeline depends on, before a run starts.

The pipeline couples three things that other people change independently: the DigitalMate
release branch (its `.nullius` adapter, its Gateway RPC/event protocol, its runtime layout),
our own patch series + adapter override, and the Nullius catalogue/CLI. A silent upstream
change used to show up only as a canary that fails for an opaque reason; this file names the
broken contract instead.

    contracts.py --worktree /root/dm-cron/work/release --catalogue /root/dmcat-release \
                 --sha <patched sha> --adapter /root/dm-cron/adapter/release

Exit code 0 when every check passes; 1 with one line per broken contract otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

PRODUCT_FILES = (
    "harness/personal-agent/services/agent_bridge/src/server_engine/server.py",
    "harness/personal-agent/services/agent_bridge/src/server_engine/hive_turn_startup.py",
    "harness/personal-agent/services/agent_bridge/src/server_engine/hive_home_trial.py",
    "harness/personal-agent/services/agent_bridge/src/server_engine/hive_quick_reply.py",
)

# (file, needle, contract) — the literal strings our adapter and patches speak.
PRODUCT_NEEDLES = (
    (PRODUCT_FILES[0], '"hive.result.get"', "Gateway method hive.result.get"),
    (PRODUCT_FILES[1], "hive.beebou.reply", "reply event hive.beebou.reply"),
    (PRODUCT_FILES[1], "digitalmate_hive_reply_visible", "reply visibility event"),
    (PRODUCT_FILES[2], "hive_reply", "Home room.message returns a hive_reply receipt"),
    (PRODUCT_FILES[3], "digitalmate_hive_quick_outcome", "quick outcome event"),
)

# Our override speaks these; if we change the override, these move with it.
OVERRIDE_NEEDLES = (
    ('"digitalmate.request"', "RPC digitalmate.request"),
    ('"room.home"', "action room.home"),
    ('"room.message"', "action room.message"),
    ('"hive.result.get"', "RPC hive.result.get"),
    ('"hive.bee.stop"', "RPC hive.bee.stop"),
    ('"task_refs"', "receipt field task_refs"),
    ('"hive.beebou.reply"', "event hive.beebou.reply"),
    ('"digitalmate.task.text"', "event digitalmate.task.text"),
)

# run.py anchors: paths and process layout the catalogue/agent.json depends on.
RUN_NEEDLES = (
    ("server_engine.engine_cli", "product entry point server_engine.engine_cli"),
    ('"serve"', "engine_cli subcommand serve"),
    ("--hive-results", "engine_cli --hive-results"),
    ("--hive-turns", "engine_cli --hive-turns"),
    ("--hive-bees", "engine_cli --hive-bees"),
    ("/health/ready", "health endpoint /health/ready"),
    ("18092", "service port 18092"),
    ("dm_hive_tools.workspace", "workspace provisioning module"),
    ("--state-dir", "workspace --state-dir"),
    ("--project-dir", "workspace --project-dir"),
    (".digitalmate-runtime-ready", "runtime marker"),
    ("DIGITALMATE_WORKSWARM_COMMAND", "WorkSwarm launcher env"),
    ('for key in ("NO_PROXY", "no_proxy"):', "env forwarding anchor (prepare_catalogue patches here)"),
    ("workswarm_launcher.py", "WorkSwarm launcher script"),
)

NULLIUS_FLAGS = ("--units", "--timeout", "--backend", "--jobs", "--dataset", "--model")


@dataclass
class Report:
    ok: bool = True
    failures: list[str] = field(default_factory=list)
    checked: int = 0

    def check(self, condition: bool, contract: str) -> None:
        self.checked += 1
        if not condition:
            self.ok = False
            self.failures.append(contract)


def file_has(path: Path, needle: str) -> bool:
    try:
        return needle in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def check_worktree(worktree: Path, report: Report) -> None:
    product = worktree / "harness/personal-agent/services/agent_bridge/src/server_engine"
    for name in ("server.py", "hive_turn_startup.py", "hive_home_trial.py", "hive_quick_reply.py"):
        report.check((product / name).is_file(), f"product file {name} exists")
    for rel, needle, contract in PRODUCT_NEEDLES:
        report.check(file_has(worktree / rel, needle), contract)

    adapter = worktree / ".nullius/agents/digitalmate"
    for name in ("run.py", "gateway.py", "prepare.py"):
        report.check((adapter / name).is_file(), f"adapter {name} exists in the product repo")
    for needle, contract in RUN_NEEDLES:
        report.check(file_has(adapter / "run.py", needle), contract)


def check_override(override: Path, report: Report) -> None:
    gateway = override / "gateway.py"
    report.check(gateway.is_file(), "bench adapter override gateway.py exists")
    if not gateway.is_file():
        return
    for needle, contract in OVERRIDE_NEEDLES:
        report.check(file_has(gateway, needle), contract)
    # The 2026-12-01 semantics: a dispatching turn commits with answer=null and the text
    # arrives later. The override must not treat that as a failure.
    report.check("answer is not None" in gateway.read_text(), "override waits for a late answer")
    report.check("TARGET_STALE" in gateway.read_text(), "override tolerates stale result polls")


def check_catalogue(catalogue: Path, sha: str, report: Report) -> None:
    definition = catalogue / "agents/digitalmate/agent.json"
    report.check(definition.is_file(), "catalogue agent.json exists")
    if not definition.is_file():
        return
    data = json.loads(definition.read_text())
    report.check(data.get("schema") == "nullius.agent/v1", "agent.json schema nullius.agent/v1")
    report.check(data.get("upstream", {}).get("tested") == sha, "agent.json pinned to the patched sha")
    offers = data.get("offers") or []
    for offer in ("agent.task/v1", "agent.workspace/v1", "agent.search/v1"):
        report.check(offer in offers, f"offer {offer} declared")
    env = data.get("env") or {}
    for key in ("DIGITALMATE_PAGE_READ_PROXY", "DIGITALMATE_FREE_SEARCH_KEENABLE",
                "DIGITALMATE_WORKSWARM_TRAJECTORY_ENABLED"):
        report.check(key in env, f"catalogue env {key}")


def check_nullius(report: Report) -> None:
    nullius = "/root/nullius/.venv/bin/nullius"
    try:
        out = subprocess.run([nullius, "standard", "run", "--help"], capture_output=True,
                             text=True, timeout=60).stdout
    except Exception as error:                       # noqa: BLE001
        report.check(False, f"nullius CLI readable: {error}")
        return
    for flag in NULLIUS_FLAGS:
        report.check(flag in out, f"nullius standard run {flag}")


def check_env(report: Report) -> None:
    for key in ("OBS_AK", "OBS_SK"):
        report.check(bool(os.environ.get(key)), f"environment {key} (OBS archive)")



# ---- main (v3.1) ----

V31_PRODUCT_NEEDLES = (
    ("server/entry.py", "def main", "v3.1 entry point server/entry.py"),
    ("server/mobile_gateway/runtime.py", "/health/ready", "health endpoint /health/ready"),
    ("server/mobile_gateway/runtime.py", "mobile/v1/ws", "HM-C1 WebSocket path"),
    ("server/mobile_gateway/proxy.py", "message.send", "HM-C1 method message.send"),
    ("server/mobile_gateway/proxy.py", "reply.get", "HM-C1 method reply.get"),
    ("server/mobile_gateway/proxy.py", "message.list", "HM-C1 method message.list"),
    ("server/deploy/startup.example.toml", "workswarm_bee", "Hive harness in example config"),
    ("plugins/workswarm_bee/adapter/workswarm_launcher.py", "runpy", "WorkSwarm launcher"),
)

V31_ADAPTER_NEEDLES = (
    '"session.open"',
    '"message.send"',
    '"reply.get"',
    '"message.list"',
    '"operation.get"',
    '"/mobile/v1/ws"',
)


def check_v31_worktree(worktree: Path, report: Report) -> None:
    for rel, needle, contract in V31_PRODUCT_NEEDLES:
        report.check(file_has(worktree / rel, needle), contract)
    report.check(not (worktree / "harness").exists(),
                 "main is v3.1: no harness/ directory (the old architecture is gone)")


def check_v31_adapter(catalogue: Path, report: Report) -> None:
    adapter = catalogue / "agents/digitalmate"
    gateway = adapter / "gateway.py"
    report.check(gateway.is_file(), "v3.1 adapter gateway.py exists")
    if not gateway.is_file():
        return
    for needle in V31_ADAPTER_NEEDLES:
        report.check(file_has(gateway, needle), f"v3.1 adapter speaks {needle.strip(chr(34))}")
    runner = adapter / "run.py"
    report.check(runner.is_file(), "v3.1 adapter run.py exists")
    if runner.is_file():
        for needle in ("server.entry", "hive-bringup", "startup.example.toml",
                       "DIGITALMATE_MODEL_API_KEY", "API_BASE", "API_KEY", "health/ready"):
            report.check(file_has(runner, needle), f"v3.1 run.py has {needle}")

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--worktree", required=True, type=Path)
    ap.add_argument("--catalogue", required=True, type=Path)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--adapter", required=True, type=Path, help="bench adapter override dir")
    ap.add_argument("--v31", action="store_true", help="check the v3.1 (main) architecture instead")
    ap.add_argument("--no-nullius", action="store_true", help="skip the CLI probe")
    a = ap.parse_args()

    env_file = Path("/root/dm-cron/env")
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())

    report = Report()
    if a.v31:
        check_v31_worktree(a.worktree, report)
        check_v31_adapter(a.catalogue, report)
        check_env(report)
    else:
        check_worktree(a.worktree, report)
        check_override(a.adapter, report)
        check_catalogue(a.catalogue, a.sha, report)
        check_env(report)
        if not a.no_nullius:
            check_nullius(report)
    print(json.dumps({"ok": report.ok, "checked": report.checked,
                      "failures": report.failures}, ensure_ascii=False, indent=1))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
