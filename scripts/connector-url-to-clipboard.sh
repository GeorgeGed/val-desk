#!/bin/bash
# Puts the "VAL Desk" connector URL (it contains the secret path) on the clipboard, never on screen.
set -euo pipefail
URL=$(gcloud run services describe val-desk --region europe-west2 --project valbot-desk --format='value(status.url)')
TOKEN=$(gcloud secrets versions access latest --secret=val-desk-mcp-path --project valbot-desk | tr -d '\r\n')
printf '%s/mcp/%s' "$URL" "$TOKEN" | pbcopy
unset TOKEN
echo "Connector URL copied to the clipboard."
