#!/bin/bash
# Archive + upload the 2026-11-28 04:05 release run.
# One-off replay of one archive.py invocation; kept as a record of the exact arguments.
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "upload-dm-1128.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

set -a; . "$ENV_FILE"; set +a
cd "$DIR"
exec "$BASE_PY" archive.py \
  --job "$JOBS/release/release-20261128-0405" \
  --run-dir "$STATE/release/archive-20261128-040001" \
  --target release --ref release_v0.1.13 \
  --sha 6aba256b7d342ceb59884f0f772ef1976bf8bc74 \
  --catalogue "$CATALOGUE_RELEASE" \
  --board-file "$STATE/release/dm-release-20261128.json" \
  --patch-series "$PATCHES/release.mbox" \
  --window "2026-11-28 04:05 → 2026-11-28 06:18 (Asia/Shanghai)" \
  --command "NULLIUS_CATALOGUE=$CATALOGUE_RELEASE $NULLIUS standard run gaia digitalmate --dataset gaia-validation --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 --jobs $JOBS/release" \
  --summary-file "$STATE/release/archive-20261128-040001/evidence/reports/summary.json" \
  --source bench
