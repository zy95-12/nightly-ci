#!/bin/bash
set -uo pipefail
set -a; . /root/dm-cron/env; set +a
cd /root/dm-cron
RUN_DIR=$(ls -d /root/dm-cron/state/jiuwen/archive-20261128-* | tail -1)
exec /usr/bin/python3 archive.py \
  --job /root/dm-nightly/jobs/jiuwen/jiuwen-gaia-1127-1113 \
  --run-dir "$RUN_DIR" \
  --target jiuwen --ref "jiuwenswarm@0.2.8" \
  --source jiuwenswarm --product jiuwenswarm \
  --window "2026-11-27 11:13 → 2026-11-27 14:46 (Asia/Shanghai)" \
  --summary-file "$RUN_DIR/summary.json" \
  --command "# exact launch line was not recorded; reconstructed from config.json
/root/nullius/.venv/bin/nullius standard run gaia jiuwenswarm@0.2.8 --dataset gaia-validation --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 --jobs /root/dm-nightly/jobs/jiuwen"
