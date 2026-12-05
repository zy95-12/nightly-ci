#!/bin/bash
# Two more GAIA trials on the 12-02 patched head (67b2996), to complete pass@3 with the 04:00 run.
set -uo pipefail
export NULLIUS_CATALOGUE=/root/dmcat-release
LOG=/root/dm-cron/log/trials-1202.log
NULLIUS=/root/nullius/.venv/bin/nullius
for n in 2 3; do
  echo "[$(date '+%F %T')] trial$n start" >> "$LOG"
  "$NULLIUS" standard run gaia digitalmate --dataset gaia-validation \
    --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 \
    --jobs /root/dm-nightly/jobs/release --name "release-20261202-trial$n" >> "$LOG" 2>&1
  echo "[$(date '+%F %T')] trial$n end rc=$?" >> "$LOG"
done
echo "[$(date '+%F %T')] all trials done" >> "$LOG"
