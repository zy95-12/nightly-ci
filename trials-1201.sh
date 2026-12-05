#!/bin/bash
# Two more GAIA trials on the same patched sha as the 12-01 run (faf8d8347), for pass@3 / pass^3.
# Serial on purpose: -j 4 solo matches the first trial's conditions.
# One-off: 2026-12-01. Kept as a record of how the pass@3 trials were launched.
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# A host that predates DM_CRON_ROOT keeps its layout in .dm-env, beside this script.
[ -r "$DIR/.dm-env" ] && . "$DIR/.dm-env"
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "trials-1201.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

export NULLIUS_CATALOGUE=$CATALOGUE_RELEASE
LOG=$LOGS/trials-1201.log
mkdir -p "$LOGS"
for n in 2 3; do
  echo "[$(date '+%F %T')] trial$n start" >> "$LOG"
  "$NULLIUS" standard run gaia digitalmate --dataset gaia-validation \
    --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 \
    --jobs "$JOBS/release" --name "release-20261201-trial$n" >> "$LOG" 2>&1
  echo "[$(date '+%F %T')] trial$n end rc=$?" >> "$LOG"
done
echo "[$(date '+%F %T')] all trials done" >> "$LOG"
