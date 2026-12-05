#!/bin/bash
# Archive + upload the 2026-11-27 jiuwenswarm 0.2.8 run.
# One-off replay of one archive.py invocation; kept as a record of the exact arguments.
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "upload-jiuwen-1127.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

set -a; . "$ENV_FILE"; set +a
cd "$DIR"
RUN_DIR=$(ls -d "$STATE"/jiuwen/archive-20261128-* | tail -1)
exec "$BASE_PY" archive.py \
  --job "$JOBS/jiuwen/jiuwen-gaia-1127-1113" \
  --run-dir "$RUN_DIR" \
  --target jiuwen --ref "jiuwenswarm@0.2.8" \
  --source jiuwenswarm --product jiuwenswarm \
  --window "2026-11-27 11:13 → 2026-11-27 14:46 (Asia/Shanghai)" \
  --summary-file "$RUN_DIR/summary.json" \
  --command "# exact launch line was not recorded; reconstructed from config.json
$NULLIUS standard run gaia jiuwenswarm@0.2.8 --dataset gaia-validation --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 --jobs $JOBS/jiuwen"
