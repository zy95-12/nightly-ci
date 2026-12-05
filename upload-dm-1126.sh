#!/bin/bash
# Archive + upload the 2026-11-26 manual comparison run.
# One-off replay of one archive.py invocation; kept as a record of the exact arguments.
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "upload-dm-1126.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

set -a; . "$ENV_FILE"; set +a
cd "$DIR"
exec "$BASE_PY" archive.py \
  --job "$JOBS/release/release-20261126-2213" \
  --run-dir "$STATE/release/archive-20261126-221006" \
  --target release --ref release_v0.1.13 \
  --sha ed14816204bd4b78c0c083ba07620faa0866a0b5 \
  --catalogue "$CATALOGUE_RELEASE" \
  --board-file "$STATE/release/dm-release-20261127.json" \
  --patch-series "$PATCHES/release.mbox" \
  --window "2026-11-26 22:13 → 2026-11-27 00:46 (Asia/Shanghai)" \
  --command "NULLIUS_CATALOGUE=$CATALOGUE_RELEASE $NULLIUS standard run gaia digitalmate --dataset gaia-validation --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 --jobs $JOBS/release" \
  --summary-file "$STATE/release/archive-20261126-221006/evidence/reports/summary.json" \
  --source bench
