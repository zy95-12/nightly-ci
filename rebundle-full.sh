#!/bin/bash
# Replace every benchmark release asset with the full bundle (task attachments + trajectories).
# One-off: 2026-11-28, re-uploading the back catalogue. Kept because it also documents how
# bundle.py was invoked for each of those runs; not on any schedule.
set -uo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# A host that predates DM_CRON_ROOT keeps its layout in .dm-env, beside this script.
[ -r "$DIR/.dm-env" ] && . "$DIR/.dm-env"
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "rebundle-full.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

cd "$DIR"
LOG=$LOGS/bundles-full.log
mkdir -p "$LOGS"
b() { echo "=== $1"; "$BASE_PY" bundle.py --run-dir "$2" --tag "$1" --title "$3" --notes "$4" 2>&1 | tee -a "$LOG"; }
b bench-evidence-20261127 "$STATE/release/archive-20261127-040002" "GAIA evidence 2026-11-27 (release_v0.1.13 + nullius patch, full)" "DigitalMate 07a89f2a1bde, GAIA 165, deepseek-flash, -j 4. Raw 101/165 (61.2%). Full bundle incl. repro/inputs.tar.gz (attachments + trajectories)."
b bench-evidence-20261126 "$STATE/release/archive-20261126-221006" "GAIA evidence 2026-11-26 (manual comparison run, full)" "DigitalMate ed14816204bd, GAIA 165, deepseek-flash, -j 4. Raw 100/165 (60.6%). Full bundle incl. repro/inputs.tar.gz."
b bench-evidence-20261125 "$STATE/release/archive-20261125-115524" "GAIA evidence 2026-11-25 (full)" "DigitalMate a6d80d79cd26, GAIA 165, deepseek-v4.1-flash-1017, -j 4. Raw 92/165. Full bundle incl. repro/inputs.tar.gz."
b bench-evidence-20261124 "$STATE/release/archive-20261128-092722" "GAIA evidence 2026-11-24 (metadata only)" "DigitalMate a6d80d79cd26, GAIA 165. Raw 92/165, product 65.2%. Trial-level evidence was pruned before archiving; identity + counts + dashboard payload only."
b bench-evidence-20261120 "$STATE/nightly/archive-20261128-092722" "GAIA evidence 2026-11-20 (legacy nightly, full)" "Legacy dm-nightly pipeline, digitalmate@hive-workspace-pr699, DeepSeek-V4.1-Flash-1017, GAIA 165. Raw 62/165."
b bench-evidence-20261127-jiuwenswarm "$STATE/jiuwen/archive-20261128-092352" "GAIA evidence 2026-11-27 (jiuwenswarm 0.2.8, full)" "jiuwenswarm@0.2.8, GAIA 165, deepseek-flash, -j 4. Raw 123/165, product 123/159. Full bundle incl. repro/inputs.tar.gz (ACP transcripts are per-trial under reports/)."
echo DONE >> "$LOG"
