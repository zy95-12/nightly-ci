#!/bin/bash
# Install dm-cron on a fresh machine and prove it works, in one command.
#
#   ./bootstrap.sh                 # install, then smoke-run release with --limit 2
#   ./bootstrap.sh --no-smoke      # install only
#   ./bootstrap.sh --root /opt/dm  # install somewhere other than ~/.dm-cron
#
# Everything it creates lives under one root; nothing outside it is touched except the
# crontab entries (and those only with --cron). Re-running is safe: each step checks for
# what it is about to create and skips work that is already done.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
HERE=$(pwd)

STEP=0
step() { STEP=$((STEP + 1)); printf '\n\033[1m[%d/8] %s\033[0m\n' "$STEP" "$*"; }
ok()   { printf '      \033[32mok\033[0m %s\n' "$*"; }
warn() { printf '      \033[33mwarn\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mbootstrap: %s\033[0m\n' "$*" >&2; exit 1; }

# --- arguments -------------------------------------------------------------
DM_ROOT=${DM_CRON_ROOT:-}
SMOKE=1
CRON=0
for arg in "$@"; do
  case "$arg" in
    --root) shift; DM_ROOT=${1:?--root needs a directory} ;;
    --root=*) DM_ROOT=${arg#--root=} ;;
    --no-smoke) SMOKE=0 ;;
    --no-cron) CRON=0 ;;
    --cron) CRON=1 ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown argument: $arg" ;;
  esac
done
export DM_CRON_ROOT=${DM_ROOT:-$HOME/.dm-cron}
mkdir -p "$DM_CRON_ROOT" || die "cannot create $DM_CRON_ROOT"
DM_CRON_ROOT=$(cd "$DM_CRON_ROOT" && pwd)
export DM_CRON_ROOT

# Repos. Private by default: this is the path that has been tested. Point the two URLs at
# wherever your copies live.
DM_REPO=${DM_REPO:-$(git -C "$HERE" remote get-url origin 2>/dev/null || echo "git@github.com:zy95-12/nightly-ci.git")}
DM_DIGITALMATE=${DM_DIGITALMATE:-git@github.com:zy95-12/DigitalMate.git}
DM_NULLIUS=${DM_NULLIUS:-git@github.com:zy95-12/nullius.git}


# --- 1. toolchain ----------------------------------------------------------
step "checking the toolchain"
for cmd in git python3 ssh; do
  command -v "$cmd" >/dev/null || die "$cmd not found; install it first"
done
python3 - <<'PY' || die "python3 must be 3.11 or newer"
import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)
PY
ok "git $(git --version | awk '{print $3}'), python3 $(python3 -c 'import platform; print(platform.python_version())')"
if command -v docker >/dev/null && docker info >/dev/null 2>&1; then
  ok "docker is running"
else
  warn "docker is not usable; the run needs it, the install does not"
fi


# --- 2. repo checkouts -----------------------------------------------------
step "laying out $DM_CRON_ROOT"
mkdir -p "$DM_CRON_ROOT"/{dm-src,dm-nightly/dm-nightly}
chmod 700 "$DM_CRON_ROOT/dm-nightly"

put_repo() {  # put_repo <url> <dir> <branch-or-empty>
  local url=$1 dir=$2 branch=${3:-}
  if [ -d "$dir/.git" ]; then
    ok "$(basename "$dir") already checked out"
    return
  fi
  if [ -e "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ]; then
    die "$dir exists and is not a git checkout; move it aside and rerun"
  fi
  printf '      cloning %s\n' "$url"
  if [ -n "$branch" ]; then
    git clone --depth 1 --branch "$branch" "$url" "$dir" || die "clone failed: $url"
  else
    git clone --depth 50 "$url" "$dir" || die "clone failed: $url"
  fi
  ok "$(basename "$dir") cloned"
}

# This checkout becomes <root>/dm-cron. Moving it beats cloning a second copy of ourselves;
# a tar copy is the fallback for the cases mv cannot cross (another filesystem, a bind mount,
# or a directory we may write into but not its parent).
install_self() {
  local dest=$DM_CRON_ROOT/dm-cron
  if [ "$HERE" = "$dest" ]; then
    ok "running from the install location"
  elif [ -d "$dest/.git" ]; then
    ok "dm-cron already at $dest (this copy at $HERE is ignored)"
  elif mv "$HERE" "$dest" 2>/dev/null; then
    ok "moved this checkout to $dest"
  else
    mkdir -p "$dest"
    ( cd "$HERE" && tar -cf - . ) | ( cd "$dest" && tar -xf - ) || die "cannot copy $HERE to $dest"
    ok "copied this checkout to $dest (the original at $HERE is left as is)"
  fi
  # From here on every path is the installed one, even in the copy case.
  HERE=$dest
}
install_self

put_repo "$DM_NULLIUS" "$DM_CRON_ROOT/nullius"
put_repo "$DM_DIGITALMATE" "$DM_CRON_ROOT/dm-src" "release_v0.1.13"


# --- 3. nullius in a venv --------------------------------------------------
step "installing nullius"
# venv puts its executables in bin/ on POSIX and Scripts/ on Windows; ask it rather than assume.
venv_bin() {  # venv_bin <venv-dir>
  local d=$1
  if [ -x "$d/bin/python" ]; then echo "$d/bin"
  elif [ -x "$d/Scripts/python.exe" ]; then echo "$d/Scripts"
  else return 1; fi
}

NULLIUS_VENV=$DM_CRON_ROOT/nullius/.venv
VENV_BIN=$(venv_bin "$NULLIUS_VENV" 2>/dev/null) || VENV_BIN=""
if [ -n "$VENV_BIN" ] && "$VENV_BIN/python" -c "import nullius" 2>/dev/null; then
  ok "already installed"
else
  [ -n "$VENV_BIN" ] || {
    python3 -m venv "$NULLIUS_VENV" || die "venv creation failed"
    VENV_BIN=$(venv_bin "$NULLIUS_VENV") || die "venv created but has no interpreter"
  }
  "$VENV_BIN/python" -m pip install -q --upgrade pip
  printf '      pip install -e (a few minutes)\n'
  ( cd "$DM_CRON_ROOT/nullius" && "$VENV_BIN/python" -m pip install -q -e . ) \
    || die "pip install -e failed"
  ok "nullius installed"
fi
VENV_PY=$VENV_BIN/python
NULLIUS_BIN=$VENV_BIN/nullius
[ -e "$NULLIUS_BIN" ] || NULLIUS_BIN=$VENV_BIN/nullius.exe
[ -e "$NULLIUS_BIN" ] || die "no nullius entry point under $VENV_BIN after install"


# --- 4. credentials --------------------------------------------------------
step "credentials"
ENV_FILE=$DM_CRON_ROOT/dm-cron/env
if [ -f "$ENV_FILE" ]; then
  ok "env already present (left alone)"
else
  sed -e 's/^OBS_AK=$/OBS_AK=/' "$HERE/.env.example" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  warn "wrote $ENV_FILE -- fill in OBS_AK/OBS_SK/OBS_BUCKET/OBS_REGION"
  warn "without them the run still works; evidence stays local-only"
fi

TOKEN_FILE=$DM_CRON_ROOT/dm-nightly/token
if [ -s "$TOKEN_FILE" ]; then
  ok "github token present"
else
  : > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
  warn "wrote an empty $TOKEN_FILE"
  warn "put a GitHub fine-grained PAT there: Contents read/write on the DigitalMate and"
  warn "dashboard repos. Without it, fetch/publish are skipped and the run stays local."
fi

SETTINGS=$HOME/.config/nullius/settings.json
if [ -f "$SETTINGS" ] && grep -q MODEL_API_KEY "$SETTINGS" 2>/dev/null; then
  ok "model gateway configured"
else
  mkdir -p "$(dirname "$SETTINGS")"
  cat > "$SETTINGS" <<'EOF'
{
  "MODEL_API_URL": "https://api.deepseek.com/v1",
  "MODEL_API_KEY": ""
}
EOF
  chmod 600 "$SETTINGS"
  warn "wrote a skeleton $SETTINGS -- put your model key in MODEL_API_KEY"
fi


# --- 5. paths for the shell entry points -----------------------------------
step "writing paths.env"
PATHS_ENV=$DM_CRON_ROOT/dm-cron/paths.env
"$VENV_PY" "$DM_CRON_ROOT/dm-cron/paths.py" env > "$PATHS_ENV" || die "paths.py env failed"
ok "$(wc -l < "$PATHS_ENV") paths in $PATHS_ENV"


# --- 6. gaia data ----------------------------------------------------------
step "GAIA dataset"
# nullius fetches this itself on first use, from a pinned revision with a sha256 per file.
# There is no cheap "download only" call, so look for what a previous run left behind.
CACHE=$(ls -d "$HOME"/.local/share/nullius/standard/upstreams/gaia/*/.gaia-cache 2>/dev/null | head -1)
if [ -n "$CACHE" ]; then
  ok "already cached ($(du -sh "$CACHE" 2>/dev/null | cut -f1))"
else
  warn "not cached yet -- the smoke run will download it (~11M, one minute)"
fi


# --- 7. crontab ------------------------------------------------------------
step "crontab"
CRON_LINES="0 0 * * * $DM_CRON_ROOT/dm-cron/run.sh main
0 4 * * * $DM_CRON_ROOT/dm-cron/run.sh release"
if [ "$CRON" = 0 ]; then
  warn "not installed (--cron adds them). The two lines are:"
  printf '%s\n' "$CRON_LINES" | sed 's/^/        /'
elif crontab -l 2>/dev/null | grep -qF "$DM_CRON_ROOT/dm-cron/run.sh"; then
  ok "already installed"
else
  { crontab -l 2>/dev/null; printf '%s\n' "$CRON_LINES"; } | crontab - || die "crontab write failed"
  ok "installed main at 00:00, release at 04:00"
fi


# --- 8. smoke --------------------------------------------------------------
step "smoke run"
# A --limit run goes through the same path as a nightly one -- fetch, patch, prepare the
# runtime, download GAIA, run 2 tasks, archive -- at 1/80 of the task count. That makes it
# the only honest check that the install works.
if [ "$SMOKE" = 0 ]; then
  warn "skipped (--no-smoke)"
  exit 0
fi
if [ ! -s "$TOKEN_FILE" ] || ! grep -q '"sk-\|MODEL_API_KEY": *"[^"]' "$SETTINGS" 2>/dev/null; then
  warn "skipped: credentials are not in place yet"
  printf '      fill in %s, %s, %s\n' "$ENV_FILE" "$TOKEN_FILE" "$SETTINGS"
  printf '      then: %s/dm-cron/run.sh release --limit 2\n' "$DM_CRON_ROOT"
  exit 0
fi

LOG=$DM_CRON_ROOT/dm-cron/log/release.log
mkdir -p "$(dirname "$LOG")"
printf '      release --limit 2 (10-20 minutes). Log: %s\n\n' "$LOG"
"$DM_CRON_ROOT/dm-cron/run.sh" release --limit 2 &
RUN_PID=$!
# Follow the log from where this run starts, not from the top of a file that may be old.
START_LINE=$(wc -l < "$LOG" 2>/dev/null || echo 0)
tail -n +"$((START_LINE + 1))" -f "$LOG" --pid=$RUN_PID 2>/dev/null &
TAIL_PID=$!
wait $RUN_PID
RC=$?
kill $TAIL_PID 2>/dev/null
wait $TAIL_PID 2>/dev/null

printf '\n'
if [ "$RC" = 0 ]; then
  ok "smoke run finished cleanly"
else
  warn "smoke run exited $RC -- see $LOG"
fi
LATEST=$DM_CRON_ROOT/dm-cron/state/release/latest.json
if [ -f "$LATEST" ]; then
  "$VENV_PY" - "$LATEST" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
print("      target :", s.get("target"), "|", s.get("ref"), "|", (s.get("sha") or "")[:12])
print("      status :", s.get("status"), s.get("reason") or "")
print("      counts :", s.get("counts") or "n/a")
print("      state  :", sys.argv[1])
PY
fi
exit "$RC"
