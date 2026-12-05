#!/bin/bash
set -uo pipefail
set -a; . /root/dm-cron/env; set +a
cd /root/dm-cron
exec /usr/bin/python3 archive.py \
  --job /root/dm-nightly/jobs/release/release-20261128-0405 \
  --run-dir /root/dm-cron/state/release/archive-20261128-040001 \
  --target release --ref release_v0.1.13 \
  --sha 6aba256b7d342ceb59884f0f772ef1976bf8bc74 \
  --catalogue /root/dmcat-release \
  --board-file /root/dm-cron/state/release/dm-release-20261128.json \
  --patch-series /root/dm-cron/patches/release.mbox \
  --window "2026-11-28 04:05 → 2026-11-28 06:18 (Asia/Shanghai)" \
  --command "NULLIUS_CATALOGUE=/root/dmcat-release /root/nullius/.venv/bin/nullius standard run gaia digitalmate --dataset gaia-validation --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 --jobs /root/dm-nightly/jobs/release" \
  --summary-file /root/dm-cron/state/release/archive-20261128-040001/evidence/reports/summary.json \
  --source bench
