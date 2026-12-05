#!/bin/bash
set -uo pipefail
set -a; . /root/dm-cron/env; set +a
cd /root/dm-cron
exec /usr/bin/python3 archive.py \
  --job /root/dm-nightly/jobs/release/release-20261126-2213 \
  --run-dir /root/dm-cron/state/release/archive-20261126-221006 \
  --target release --ref release_v0.1.13 \
  --sha ed14816204bd4b78c0c083ba07620faa0866a0b5 \
  --catalogue /root/dmcat-release \
  --board-file /root/dm-cron/state/release/dm-release-20261127.json \
  --patch-series /root/dm-cron/patches/release.mbox \
  --window "2026-11-26 22:13 → 2026-11-27 00:46 (Asia/Shanghai)" \
  --command "NULLIUS_CATALOGUE=/root/dmcat-release /root/nullius/.venv/bin/nullius standard run gaia digitalmate --dataset gaia-validation --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 --jobs /root/dm-nightly/jobs/release" \
  --summary-file /root/dm-cron/state/release/archive-20261126-221006/evidence/reports/summary.json \
  --source bench
