#!/bin/bash
# Serial bench series on the latest release build: wait for GAIA, then pi-bench, then past-bench.
# GAIA is started separately (run.sh release); this script only serializes what comes after it.
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# A host that predates DM_CRON_ROOT keeps its layout in .dm-env, beside this script.
[ -r "$DIR/.dm-env" ] && . "$DIR/.dm-env"
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "series.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

CAT=$CATALOGUE_MCP
MODEL=${MODEL:-deepseek-flash}
STAMP=$(date +%Y%m%d-%H%M)
LOG=$LOGS/series-$STAMP.log
STATE_OUT=$STATE/series/$STAMP.json
mkdir -p "$JOBS" "$STATE/series"

say() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

lock_free() {
  "$PY" - "$DIR/release.lock" <<'PY'
import fcntl, sys
fh = open(sys.argv[1], "a")
try:
    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(1)
sys.exit(0)
PY
}

say "series start; waiting for the GAIA run to finish"
while ! lock_free; do sleep 30; done
say "GAIA finished; starting pi-bench (two waves: 3 then 2 personas)"

export NULLIUS_CATALOGUE=$CAT
say "pi-bench: two waves (3 then 2 personas)"
"$DIR/pibench-waves.sh" "$LOG"
rc_pi=$?
say "pi-bench waves exit=$rc_pi"

PAST_NAME="pastbench-$STAMP"
say "starting past-bench (26 families, -j 4)"
"$NULLIUS" standard run past-bench digitalmate@hive-mcp-local \
  --dataset past-bench --model "$MODEL" --provider custom --backend container -j 4 \
  --judge-model "$MODEL" --timeout agent=3600 --timeout score=2400 \
  --jobs "$JOBS" --name "$PAST_NAME" >>"$LOG" 2>&1
rc_past=$?
say "past-bench exit=$rc_past job=$JOBS/$PAST_NAME"

printf '{"stamp":"%s","catalogue":"%s","model":"%s","pi":{"rc":%d,"job":"%s"},"past":{"rc":%d,"job":"%s"},"finished":"%s"}\n' \
  "$STAMP" "$CAT" "$MODEL" "$rc_pi" "two-waves" "$rc_past" "$PAST_NAME" "$(date '+%F %T')" > "$STATE_OUT"
say "series done pi=$rc_pi past=$rc_past state=$STATE_OUT"
exit 0
