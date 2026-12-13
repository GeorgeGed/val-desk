#!/bin/bash
# Stop the VAL desk photo helper and remove its launchd agent.
# The logs (mac/logs) and the photo cache (mac/cache) stay; delete them by hand if you want.
set -uo pipefail

LABEL="com.georgegeddes.valdesk.photos"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
  if launchctl bootout "$DOMAIN/$LABEL"; then
    echo "Stopped $LABEL."
  else
    echo "launchctl bootout $DOMAIN/$LABEL failed." >&2
  fi
else
  echo "$LABEL was not loaded."
fi

if [ -f "$DEST" ]; then
  rm -f "$DEST"
  echo "Removed $DEST."
fi
