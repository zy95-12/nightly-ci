"""Where dm-cron and everything it drives live on this machine.

One variable decides the layout: ``DM_CRON_ROOT`` (default ``~/.dm-cron``). The nightly
host predates this and keeps its directories sprinkled under ``/root``; setting
``DM_CRON_ROOT=/root`` there reproduces the old layout exactly, which is why the paths
below are spelled as subdirectories rather than as the old absolutes.

Every other module imports its paths from here. A path that is written inline anywhere
else is a path that will be missed when someone installs this somewhere new.
"""
from __future__ import annotations

import os
import shlex
from pathlib import Path


def _root() -> Path:
    return Path(os.environ.get("DM_CRON_ROOT", "~/.dm-cron")).expanduser().resolve()


ROOT = _root()

# Cron and this repo's shell entry points do not run python, so ``paths.env()`` -- defined
# at the bottom -- prints what they need. Keeping the layout in one file is worth one
# extra subprocess at the top of a script that runs once a night.

# --- this repository -------------------------------------------------------
HOME = ROOT / "dm-cron"                 # the checkout itself
WORK = HOME / "work"                    # per-target git worktrees of the product
PATCHES = HOME / "patches"
STATE = HOME / "state"
LOGS = HOME / "log"
ENV_FILE = HOME / "env"                 # credentials; never committed
CATALOGUE_DIR = HOME / "catalogue"      # generated per-target catalogues
ADAPTER_DIR = HOME / "adapter"          # bench-maintained adapter overrides

# --- the product and the framework it runs under ---------------------------
SRC = ROOT / "dm-src"                   # DigitalMate checkout (worktree parent)
NULLIUS_SRC = ROOT / "nullius"          # nullius checkout
VENV = NULLIUS_SRC / ".venv" / "bin"     # see _venv_bin(): Scripts/ on Windows
NULLIUS = VENV / "nullius"
PY = VENV / "python"


def _venv_bin(venv: Path) -> Path | None:
    """venv puts its executables in bin/ on POSIX and Scripts/ on Windows."""
    for name, interpreter in (("bin", "python"), ("Scripts", "python.exe")):
        if (venv / name / interpreter).exists():
            return venv / name
    return None


_actual = _venv_bin(NULLIUS_SRC / ".venv")
if _actual is not None and _actual.name != VENV.name:
    VENV = _actual
    NULLIUS = VENV / ("nullius.exe" if os.name == "nt" else "nullius")
    PY = VENV / ("python.exe" if os.name == "nt" else "python")

BASE_PY = os.environ.get("DM_BASE_PYTHON", "/usr/bin/python3")
BUNDLED_AGENT = NULLIUS_SRC / "app/nullius/catalogue/agents/digitalmate/agent.json"

# --- run products and operator state ---------------------------------------
JOBS = ROOT / "dm-nightly/jobs"         # job output; the largest directory by far
TOKEN_FILE = ROOT / "dm-nightly/token"  # GitHub token read by auth_env()
TOOLS = ROOT / "dm-tools"               # operator-side odds and ends (feishu.env)
FEISHU_ENV = TOOLS / "feishu.env"

# Everything below belongs to nullius and follows its own convention; it is spelled here
# so that a second copy of nullius (an A/B run) can be pointed elsewhere with NULLIUS_HOME.
NULLIUS_HOME = Path(os.environ.get("NULLIUS_HOME", "~/.local/share/nullius")).expanduser()
SETTINGS = Path(os.environ.get("NULLIUS_SETTINGS",
                               "~/.config/nullius/settings.json")).expanduser()
RUNTIME_DIR = NULLIUS_HOME / "standard/agents/digitalmate"
UPSTREAMS = NULLIUS_HOME / "standard/upstreams"


def catalogue(target: str) -> Path:
    """Where this target's catalogue is generated.

    ``DM_CATALOGUE_MAIN`` / ``DM_CATALOGUE_RELEASE`` name it outright. The nightly host
    predates the default layout -- its catalogues sit at ``/root/dmcat-<target>``, beside
    dm-cron rather than inside it -- so those two variables are what keep that host
    working after an upgrade.
    """
    named = os.environ.get(f"DM_CATALOGUE_{target.upper()}")
    return Path(named).expanduser() if named else CATALOGUE_DIR / target


# --- for the shell entry points --------------------------------------------
# Names must match the variables the .sh scripts use. Add a row here before reaching
# for an absolute path in bash.
SHELL_VARS = {
    # Deliberately not HOME: this file is sourced into a live shell, and HOME decides
    # ~/.config and ~/.local for every process started after it -- nullius's settings and
    # its GAIA cache among them. A second copy of nullius at /root/nullius would then read
    # /root/dm-cron/.config and find neither. DM_HOME is what the scripts get.
    "DM_HOME": HOME,
    "WORK": WORK,
    "STATE": STATE,
    "LOGS": LOGS,
    "ENV_FILE": ENV_FILE,
    "SRC": SRC,
    "NULLIUS_SRC": NULLIUS_SRC,
    "VENV": VENV,
    "NULLIUS": NULLIUS,
    "PY": PY,
    "BASE_PY": BASE_PY,
    "JOBS": JOBS,
    "TOKEN_FILE": TOKEN_FILE,
    "FEISHU_ENV": FEISHU_ENV,
    "CATALOGUE_MAIN": catalogue("main"),
    "CATALOGUE_RELEASE": catalogue("release"),
    "CATALOGUE_MCP": catalogue("mcp"),
}


def env() -> str:
    """Every path as ``NAME='value'`` lines, for ``eval "$(python paths.py env)"``."""
    return "".join(f"{name}={shlex.quote(str(value))}\n" for name, value in SHELL_VARS.items())


if __name__ == "__main__":
    import sys

    if sys.argv[1:2] != ["env"]:
        raise SystemExit("usage: paths.py env")
    sys.stdout.write(env())

