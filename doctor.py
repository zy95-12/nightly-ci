#!/usr/bin/env python3
"""Check an install before trusting it with a night.

    doctor.py            # human-readable, exit 1 if anything required is broken
    doctor.py --json     # the same checks as one JSON object

Every check answers a question a person would ask after bootstrap: can I read the two
repos, is there a model to talk to, is there disk, does nullius think it can run GAIA at
all. Nothing here writes anything except the two throwaway objects under the state dir.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import paths

OK, WARN, FAIL = "ok", "warn", "fail"


def check(name: str, level: str, detail: str) -> dict:
    return {"check": name, "level": level, "detail": detail}


def sh(cmd: list[str], cwd: str | None = None, timeout: int = 60):
    try:
        p = subprocess.run(cmd, cwd=cwd, timeout=timeout, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return p.returncode, (p.stdout or "").strip()
    except FileNotFoundError:
        return 127, f"{cmd[0]} not found"
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"


# --- the checks ------------------------------------------------------------

def check_repo(name: str, path) -> dict:
    if not (path / ".git").exists():
        return check(name, FAIL, f"no git checkout at {path}")
    rc, out = sh(["git", "-C", str(path), "rev-parse", "--abbrev-ref", "HEAD"])
    if rc != 0:
        return check(name, FAIL, f"{path} is not a usable repo: {out[:160]}")
    rc, head = sh(["git", "-C", str(path), "log", "-1", "--format=%h %s"])
    return check(name, OK, f"{out} @ {head[:100]}")


def check_remotes() -> dict:
    """The nightly fetches from origin with the token; a missing remote fails at 00:00."""
    rc, out = sh(["git", "-C", str(paths.SRC), "remote", "get-url", "origin"])
    if rc != 0:
        return check("remote origin", FAIL, "dm-src has no origin")
    return check("remote origin", OK, out)


def check_token() -> dict:
    try:
        text = paths.TOKEN_FILE.read_text().strip()
    except FileNotFoundError:
        return check("github token", FAIL, f"{paths.TOKEN_FILE} missing")
    if not text:
        return check("github token", FAIL, f"{paths.TOKEN_FILE} is empty (fetch and publish will be skipped)")
    if len(text) < 20:
        return check("github token", WARN, f"{paths.TOKEN_FILE} looks too short to be a PAT")
    return check("github token", OK, f"{len(text)} chars in {paths.TOKEN_FILE}")


def check_docker() -> dict:
    if not shutil.which("docker"):
        return check("docker", FAIL, "docker not on PATH; runs need it")
    rc, out = sh(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=30)
    if rc != 0:
        return check("docker", FAIL, "docker is installed but not reachable: " + out[:160])
    return check("docker", OK, f"server {out}")


def check_disk(need_gb: float) -> dict:
    target = paths.ROOT
    probe = target if target.exists() else target.parent
    try:
        free = shutil.disk_usage(probe).free / 2**30
    except OSError as e:
        return check("disk", FAIL, f"cannot stat {probe}: {e}")
    level = OK if free >= need_gb * 2 else (WARN if free >= need_gb else FAIL)
    return check("disk", level, f"{free:.1f}G free at {probe}, one run wants ~{need_gb:.0f}G")


def check_model() -> dict:
    """Read the settings and do one 1-token call: an exhausted key answers 402, not silence."""
    try:
        values = json.loads(paths.SETTINGS.read_text())
    except FileNotFoundError:
        # A host whose root is not $HOME keeps its settings elsewhere; name the variable
        # rather than claiming the file is missing.
        hint = "" if paths.SETTINGS == Path.home() / ".config/nullius/settings.json" else \
               f"; set NULLIUS_SETTINGS if it is at the usual place"
        return check("model gateway", FAIL, f"{paths.SETTINGS} missing{hint}")
    except json.JSONDecodeError as e:
        return check("model gateway", FAIL, f"{paths.SETTINGS} is not JSON: {e}")
    base, key = values.get("MODEL_API_URL", ""), values.get("MODEL_API_KEY", "")
    if not base or not key:
        return check("model gateway", FAIL, f"{paths.SETTINGS} has no MODEL_API_URL / MODEL_API_KEY")

    import urllib.error
    import urllib.request
    body = json.dumps({"model": os.environ.get("DM_MODEL", "deepseek-flash"),
                       "messages": [{"role": "user", "content": "hi"}],
                       "max_tokens": 1}).encode()
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            served = (json.load(r) or {}).get("model")
        return check("model gateway", OK, f"{base} served {served}")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode()).get("error", {}).get("message", "")[:160]
        except Exception:
            pass
        return check("model gateway", FAIL, f"HTTP {e.code} from {base}: {detail}")
    except Exception as e:
        return check("model gateway", FAIL, f"{type(e).__name__} calling {base}: {e}")


def check_nullius() -> dict:
    if not paths.PY.exists():
        return check("nullius", FAIL, f"no interpreter at {paths.PY}; run bootstrap.sh")
    rc, out = sh([str(paths.PY), "-c",
                  "import nullius, importlib.metadata as m; print(m.version('nullius-eval'))"])
    if rc != 0:
        return check("nullius", FAIL, f"nullius not importable: {out[:200]}")
    if not paths.NULLIUS.exists():
        return check("nullius", FAIL, f"package {out} but no {paths.NULLIUS} entry point")
    return check("nullius", OK, f"nullius-eval {out}")


def check_fit() -> dict:
    """`standard fit gaia` is what the nightly uses to refuse a target before spending the night."""
    if not paths.NULLIUS.exists():
        return check("nullius fit gaia", FAIL, "no nullius entry point")
    env = dict(os.environ, NULLIUS_CATALOGUE=str(paths.catalogue("release")))
    try:
        p = subprocess.run([str(paths.NULLIUS), "standard", "fit", "gaia"], env=env, timeout=180,
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired:
        return check("nullius fit gaia", WARN, "took longer than 180s")
    out = p.stdout or ""
    if p.returncode != 0:
        return check("nullius fit gaia", FAIL, f"exit {p.returncode}: {out[-200:]}")
    if "digitalmate" in out:
        return check("nullius fit gaia", OK, "digitalmate is offered")
    # Expected before the first run: prepare_catalogue() writes the catalogue the fit reads.
    return check("nullius fit gaia", WARN,
                 "digitalmate not offered yet; the release catalogue is built on the first run")


def check_gaia() -> dict:
    # The upstreams root follows NULLIUS_HOME; a host that pins it (or an older nullius
    # that wrote somewhere else) still has its cache found through the same variable.
    found = sorted(paths.UPSTREAMS.glob("gaia/*/.gaia-cache"))
    if found:
        newest = max(found, key=lambda d: d.stat().st_mtime)
        size = sum(f.stat().st_size for f in newest.rglob("*") if f.is_file()) / 2**20
        return check("GAIA data", OK, f"{size:.0f}M cached at {newest}")
    return check("GAIA data", WARN, "not downloaded yet; the first run fetches ~11M")


def check_paths_file() -> dict:
    """The shell entry points source this instead of hardcoding paths."""
    f = paths.HOME / "paths.env"
    if not f.exists():
        return check("paths.env", FAIL, f"{f} missing; run bootstrap.sh")
    text = f.read_text()
    if f"HOME={shlex_first(text, 'HOME')}" and str(paths.HOME) not in text:
        return check("paths.env", WARN, f"{f} does not mention {paths.HOME}; stale?")
    return check("paths.env", OK, f"{len(text.splitlines())} variables in {f}")


def shlex_first(text: str, name: str) -> str:  # tiny helper so check_paths_file stays readable
    for line in text.splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip("'\"")
    return ""


def check_obs() -> dict:
    """Optional: without credentials the evidence stays local (archive.py says so plainly)."""
    ak = os.environ.get("OBS_AK", "").strip()
    sk = os.environ.get("OBS_SK", "").strip()
    bucket = os.environ.get("OBS_BUCKET", "").strip()
    creds = os.environ.get("OBS_CREDS_FILE", "").strip()
    if (ak and sk) or (creds and os.path.exists(creds)):
        return check("OBS archive", OK, f"credentials present (bucket {bucket or 'default'})")
    return check("OBS archive", WARN, "no OBS credentials; evidence will stay local-only")


def check_board() -> dict:
    """Optional: publishing needs write access to the dashboard repo, not everyone has it."""
    try:
        token = paths.TOKEN_FILE.read_text().strip()
    except FileNotFoundError:
        return check("dashboard repo", WARN, "no token; publish will be skipped")
    if not token:
        return check("dashboard repo", WARN, "no token; publish will be skipped")

    import urllib.error
    import urllib.request
    repo = os.environ.get("DASH_REPO", "agent-ci-infra/dashboard")
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            perms = (json.load(r) or {}).get("permissions") or {}
    except urllib.error.HTTPError as e:
        return check("dashboard repo", WARN, f"{repo}: HTTP {e.code}; publish will be skipped")
    except Exception as e:
        return check("dashboard repo", WARN, f"{type(e).__name__}: {e}")
    if perms.get("push"):
        return check("dashboard repo", OK, f"{repo} is writable")
    return check("dashboard repo", WARN, f"{repo} is read-only for this token; publish will be skipped")


CHECKS = [
    check_nullius,
    check_paths_file,
    check_token,
    check_model,
    check_obs,
    check_board,
    check_docker,
    lambda: check_disk(float(os.environ.get("DM_DISK_MIN_GB", "5"))),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true", help="one JSON object instead of a report")
    ap.add_argument("--offline", action="store_true", help="skip the model call and `fit gaia`")
    a = ap.parse_args()

    results = [
        check_repo("repo nullius", paths.NULLIUS_SRC),
        check_repo("repo DigitalMate", paths.SRC),
        check_remotes(),
    ]
    for fn in CHECKS:
        results.append(fn())
    if not a.offline:
        results.insert(4, check_fit())
    results.append(check_gaia())

    if a.json:
        print(json.dumps({"root": str(paths.ROOT), "checks": results}, ensure_ascii=False, indent=1))
    else:
        mark = {OK: "  ok  ", WARN: " warn ", FAIL: " FAIL "}
        print(f"dm-cron at {paths.ROOT}\n")
        for r in results:
            print(f"[{mark[r['level']]}] {r['check']:<20} {r['detail']}")
        bad = [r for r in results if r["level"] == FAIL]
        warned = [r for r in results if r["level"] == WARN]
        print()
        if bad:
            print(f"{len(bad)} check(s) failed; a nightly run would not work.")
        elif warned:
            print(f"{len(warned)} warning(s); a run may work but will be degraded.")
        else:
            print("everything checks out.")
    return 1 if any(r["level"] == FAIL for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
