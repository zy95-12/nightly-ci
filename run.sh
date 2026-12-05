#!/bin/bash
# One nightly GAIA run for one target. Cron calls it with main or release.
#   run.sh main|release [extra nightly.py args]
set -uo pipefail
TARGET=${1:?usage: run.sh main|release}
shift

# Nothing pythonic is guaranteed on PATH at cron time, so bootstrap writes the paths out
# once and every entry point sources that file instead of hardcoding them.
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# A host that predates DM_CRON_ROOT keeps the variables that reproduce its layout in
# .dm-env, beside this script. Cron does not read anyone's profile, so read it here.
[ -r "$DIR/.dm-env" ] && . "$DIR/.dm-env"
PATHFILE=${DM_CRON_PATHS:-$DIR/paths.env}
[ -r "$PATHFILE" ] || { echo "run.sh: $PATHFILE missing; run bootstrap.sh" >&2; exit 1; }
. "$PATHFILE"

mkdir -p "$LOGS" "$STATE/$TARGET"

# one run per target at a time; a stale lock from a killed run must not block forever
exec 9>"$DIR/$TARGET.lock"
if ! flock -n 9; then
  echo "$(date '+%F %T') $TARGET: another run holds the lock; skipping" >> "$LOGS/$TARGET.log"
  exit 0
fi

echo "$(date '+%F %T') $TARGET: start" >> "$LOGS/$TARGET.log"
"$PY" "$DIR/nightly.py" --target "$TARGET" "$@" >> "$LOGS/$TARGET.log" 2>&1
rc=$?
echo "$(date '+%F %T') $TARGET: end rc=$rc" >> "$LOGS/$TARGET.log"
exit "$rc"
