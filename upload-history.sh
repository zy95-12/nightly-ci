#!/bin/bash
# Upload historical GAIA+DM evidence to OBS (one run per date). Sequential on purpose:
# the boto3 helper reads each object into memory and downloads it back to verify.
# One-off: 2026-11-28 back-fill. Not on any schedule.
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "upload-history.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

set -a; . "$ENV_FILE"; set +a
cd "$DIR"
LOG=$LOGS/obs-upload-history.log
mkdir -p "$LOGS"
say() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

say "=== 11-25 release-20261125-0402 ==="
"$BASE_PY" archive.py \
  --job "$JOBS/release/release-20261125-0402" \
  --run-dir "$STATE/release/archive-20261125-115524" \
  --target release --ref release_v0.1.13 \
  --sha a6d80d79cd268a343b09c4542263d4f29e9476f0 \
  --catalogue "$CATALOGUE_RELEASE" \
  --board-file "$STATE/release/dm-release-20261125.json" \
  --window "2026-11-25 04:02 → 2026-11-25 06:42 (Asia/Shanghai)" \
  --summary-file "$STATE/release/archive-20261125-115524/evidence/reports/summary.json" \
  --command "# exact launch line was not recorded; reconstructed from config.json
NULLIUS_CATALOGUE=$CATALOGUE_RELEASE $NULLIUS standard run gaia digitalmate --dataset gaia-validation --model deepseek-v4.1-flash-1017 --provider custom --backend container -j 4 --timeout agent=1800 --jobs $JOBS/release" \
  --source bench 2>&1 | tee -a "$LOG"

say "=== 11-27 release-20261127-0403 ==="
"$BASE_PY" archive.py \
  --job "$JOBS/release/release-20261127-0403" \
  --run-dir "$STATE/release/archive-20261127-040002" \
  --target release --ref release_v0.1.13 \
  --sha 07a89f2a1bde472bedc4797f709faa3ddb828798 \
  --catalogue "$CATALOGUE_RELEASE" \
  --board-file "$STATE/release/dm-release-20261127.json" \
  --window "2026-11-27 04:03 → 2026-11-27 06:50 (Asia/Shanghai)" \
  --summary-file "$STATE/release/archive-20261127-040002/evidence/reports/summary.json" \
  --command "NULLIUS_CATALOGUE=$CATALOGUE_RELEASE $NULLIUS standard run gaia digitalmate --dataset gaia-validation --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 --jobs $JOBS/release" \
  --source bench 2>&1 | tee -a "$LOG"

say "=== 11-26 release-20261126-2213 (manual comparison run) ==="
"$BASE_PY" archive.py \
  --job "$JOBS/release/release-20261126-2213" \
  --run-dir "$STATE/release/archive-20261126-221006" \
  --target release --ref release_v0.1.13 \
  --sha ed14816204bd4b78c0c083ba07620faa0866a0b5 \
  --catalogue "$CATALOGUE_RELEASE" \
  --window "2026-11-26 22:13 → 2026-11-27 00:46 (Asia/Shanghai)" \
  --summary-file "$STATE/release/archive-20261126-221006/evidence/reports/summary.json" \
  --command "NULLIUS_CATALOGUE=$CATALOGUE_RELEASE $NULLIUS standard run gaia digitalmate --dataset gaia-validation --model deepseek-flash --provider custom --backend container -j 4 --timeout agent=1800 --jobs $JOBS/release" \
  --note "board file dm-release-20261127.json was later overwritten by the 11-27 cron run, so it is not attached here; the run's own board payload is in reports/summary.json" \
  --source bench 2>&1 | tee -a "$LOG"

say "=== 11-20 nightly-2026-11-20-0200 (legacy nightly pipeline) ==="
"$BASE_PY" archive.py \
  --job "$JOBS/nightly-2026-11-20-0200" \
  --run-dir "$STATE/nightly/archive-20261128-092722" \
  --target nightly --ref "digitalmate@hive-workspace-pr699" \
  --image-ref nullius/base:ede782af55a8 \
  --window "2026-11-20 02:00 → 2026-11-20 02:57 (Asia/Shanghai)" \
  --summary-file "$STATE/nightly/archive-20261128-092722/summary.json" \
  --command "# legacy nightly pipeline (cron 02:00); the exact nullius launch line was not recorded
$ROOT/dm-nightly/nightly.sh" \
  --note "legacy dm-nightly pipeline run: no source commit in the job, model DeepSeek-V4.1-Flash-1017 (internal gateway), not comparable to the DeepSeek-official runs" \
  --source nightly 2>&1 | tee -a "$LOG"

say "=== 11-24 metadata-only (job pruned before archiving) ==="
"$BASE_PY" archive.py \
  --target release --ref release_v0.1.13 \
  --sha a6d80d79cd268a343b09c4542263d4f29e9476f0 \
  --image-ref "" --catalogue "" \
  --run-dir "$STATE/release/archive-20261128-092722" \
  --board-file "$STATE/release/dm-release-20261124.json" \
  --window "2026-11-24 19:28 → 2026-11-24 23:42 (Asia/Shanghai)" \
  --counts-json '{"results":165,"pass":92,"error":24,"types":{}}' \
  --summary-file "$STATE/release/archive-20261128-092722/summary.json" \
  --note "trial-level evidence was pruned by job retention before this archive (release-20261124-1928 no longer exists); this pack holds the run identity, counts and dashboard payload only" \
  --source bench 2>&1 | tee -a "$LOG"

say "history upload finished"
