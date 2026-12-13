#!/bin/bash
# Install the VAL desk photo helper as a launchd agent: one pass now, then every 60 seconds.
# Run it once the engine is live and mac/config.json holds the engine's URL.
#
#   ./install.sh                check this Mac (face rails, token, engine), then install or reinstall
#   ./install.sh --skip-check   install without the live check
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="com.georgegeddes.valdesk.photos"
SRC="$HERE/$LABEL.plist"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

plutil -lint "$SRC" >/dev/null
PY="$(/usr/libexec/PlistBuddy -c 'Print :ProgramArguments:0' "$SRC")"
SCRIPT="$(/usr/libexec/PlistBuddy -c 'Print :ProgramArguments:1' "$SRC")"
LOGS="$(dirname "$(/usr/libexec/PlistBuddy -c 'Print :StandardOutPath' "$SRC")")"

if [ ! -x "$PY" ]; then
  echo "The plist's Python is missing: $PY (the quote bot's venv, which has OpenCV and the face model)." >&2
  exit 1
fi
if [ ! -f "$SCRIPT" ]; then
  echo "The plist's script is missing: $SCRIPT" >&2
  exit 1
fi
if [ ! -f "$HERE/config.json" ]; then
  echo "Write $HERE/config.json first, for example:" >&2
  echo '  {"engine_url": "https://val-desk-....run.app"}' >&2
  exit 1
fi

if [ "${1:-}" != "--skip-check" ]; then
  echo "Checking this Mac: face rails, ingest token, engine..."
  if ! "$PY" "$SCRIPT" --check; then
    echo "Not installed. Fix the line marked FAILED above, then run this again." >&2
    exit 1
  fi
fi

mkdir -p "$LOGS" "$HOME/Library/LaunchAgents"
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
cp "$SRC" "$DEST"
chmod 644 "$DEST"
launchctl enable "$DOMAIN/$LABEL"

err=""
for attempt in 1 2 3; do
  if err="$(launchctl bootstrap "$DOMAIN" "$DEST" 2>&1)"; then
    echo "Installed $LABEL: it runs now, then every 60 seconds."
    echo "Log:    $LOGS/helper.log"
    echo "Status: $LOGS/status.json"
    exit 0
  fi
  sleep 2   # a bootout just before can still be finishing
done
echo "launchctl bootstrap failed: $err" >&2
exit 1
