#!/bin/bash
# Two more GAIA trials on the 12-02 patched head (67b2996), to complete pass@3 with the 04:00 run.
# One-off: 2026-12-02. Kept as a record of how the pass@3 trials were launched.
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# A host that predates DM_CRON_ROOT keeps its layout in .dm-env, beside this script.
[ -r "$DIR/.dm-env" ] && . "$DIR/.dm-env"
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "trials-1202.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

export NULLIUS_CATALOGUE=$CATALOGUE_RELEASE
LOG=$LOGS/trials-1202.log
mkdir -p "$LOGS"
for n in 2 3; do
  echo "[$(date '+%F %T')] trial$n start" >> "$LOG"
  "$NULLIUS" standard run gaia digitalmate --dataset gaia-validation \
    --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 \
    --jobs "$JOBS/release" --name "release-20261202-trial$n" >> "$LOG" 2>&1
  echo "[$(date '+%F %T')] trial$n end rc=$?" >> "$LOG"
done
echo "[$(date '+%F %T')] all trials done" >> "$LOG"
