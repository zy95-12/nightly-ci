#!/bin/bash
# Two more GAIA trials on the same patched sha as the 12-01 run (faf8d8347), for pass@3 / pass^3.
# Serial on purpose: -j 4 solo matches the first trial's conditions.
set -uo pipefail
export NULLIUS_CATALOGUE=/root/dmcat-release
LOG=/root/dm-cron/log/trials-1201.log
NULLIUS=/root/nullius/.venv/bin/nullius
for n in 2 3; do
  echo "[$(date '+%F %T')] trial$n start" >> "$LOG"
  "$NULLIUS" standard run gaia digitalmate --dataset gaia-validation \
    --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 \
    --jobs /root/dm-nightly/jobs/release --name "release-20261201-trial$n" >> "$LOG" 2>&1
  echo "[$(date '+%F %T')] trial$n end rc=$?" >> "$LOG"
done
echo "[$(date '+%F %T')] all trials done" >> "$LOG"
