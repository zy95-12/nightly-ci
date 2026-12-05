#!/bin/bash
# pi-bench for DigitalMate in two waves: 3 personas (-j 3), then 2 (-j 2).
# A person: 20 tasks, so the unit timeout must cover the whole persona (7200s).
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# A host that predates DM_CRON_ROOT keeps its layout in .dm-env, beside this script.
[ -r "$DIR/.dm-env" ] && . "$DIR/.dm-env"
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "pibench-waves.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

CAT=${NULLIUS_CATALOGUE:-$CATALOGUE_MCP}
MODEL=${MODEL:-deepseek-flash}
LOG=${1:-$LOGS/pibench-$(date +%Y%m%d-%H%M).log}
W1=$DIR/tests/pibench-wave1.txt
W2=$DIR/tests/pibench-wave2.txt
mkdir -p "$JOBS"
say() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
export NULLIUS_CATALOGUE=$CAT

say "pi-bench wave 1/2 (3 personas, -j 3)"
"$NULLIUS" standard run pi-bench digitalmate@hive-mcp-local \
  --dataset pi-bench --units "$W1" --model "$MODEL" --provider custom --backend container -j 3 \
  --simulator-model "$MODEL" --judge-model "$MODEL" \
  --timeout agent=7200 --timeout score=3600 \
  --jobs "$JOBS" --name "pibench-dm-w1-$(date +%m%d-%H%M)" >>"$LOG" 2>&1
rc1=$?
say "wave1 exit=$rc1"

say "pi-bench wave 2/2 (2 personas, -j 2)"
"$NULLIUS" standard run pi-bench digitalmate@hive-mcp-local \
  --dataset pi-bench --units "$W2" --model "$MODEL" --provider custom --backend container -j 2 \
  --simulator-model "$MODEL" --judge-model "$MODEL" \
  --timeout agent=7200 --timeout score=3600 \
  --jobs "$JOBS" --name "pibench-dm-w2-$(date +%m%d-%H%M)" >>"$LOG" 2>&1
rc2=$?
say "wave2 exit=$rc2"
exit 0
