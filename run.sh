#!/bin/bash
# One nightly GAIA run for one target. Cron calls it with main or release.
#   run.sh main|release [extra nightly.py args]
set -uo pipefail
TARGET=${1:?usage: run.sh main|release}
shift
DIR=/root/dm-cron
mkdir -p "$DIR/log" "$DIR/state/$TARGET"

# one run per target at a time; a stale lock from a killed run must not block forever
exec 9>"$DIR/$TARGET.lock"
if ! flock -n 9; then
  echo "$(date '+%F %T') $TARGET: another run holds the lock; skipping" >> "$DIR/log/$TARGET.log"
  exit 0
fi

echo "$(date '+%F %T') $TARGET: start" >> "$DIR/log/$TARGET.log"
/root/nullius/.venv/bin/python "$DIR/nightly.py" --target "$TARGET" "$@" >> "$DIR/log/$TARGET.log" 2>&1
rc=$?
echo "$(date '+%F %T') $TARGET: end rc=$rc" >> "$DIR/log/$TARGET.log"
exit "$rc"
