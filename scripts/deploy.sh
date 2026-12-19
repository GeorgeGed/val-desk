#!/bin/bash
# Deploy the val-desk engine to Cloud Run and (re)create the 2-minute tick job.
# Secrets come from Secret Manager at runtime; nothing secret is printed.
set -euo pipefail
P=valbot-desk; R=europe-west2; SVC=val-desk
SA=val-desk-run@valbot-desk.iam.gserviceaccount.com
cd "$(dirname "$0")/../engine"

# Result and stats cards (desk/graphics.py) need Tungsten Black and Proxima Nova Extrabold. They are licensed
# fonts, never in git (.gitignore): copy them in from the card-design kit. Without them the cards are not drawn
# and the drafts keep their clean photos (the board says why).
FONTS=assets/fonts; SRC="${CARD_FONTS:-$HOME/valbot-n8n/card-design/assets/fonts}"
mkdir -p "$FONTS"
for f in "Tungsten-Black.otf" "Proxima Nova Extrabold.ttf"; do
  [ -f "$FONTS/$f" ] || cp "$SRC/$f" "$FONTS/$f" 2>/dev/null || echo "WARNING: $f not found in $SRC: no result or stats cards"
done

SECRETS=PATH_TOKEN=val-desk-mcp-path:latest,RELAY_KEY=relay-key:latest,INGEST_TOKEN=val-desk-ingest-token:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest,TWITTERAPI_KEY=twitterapi-io-key:latest,FLICKR_KEY=flickr-api-key:latest
# The Liquipedia relay's key (desk/liquipedia.py), once it is in Secret Manager; without it results run on vlr.gg alone.
if gcloud secrets describe lp-relay-key --project "$P" >/dev/null 2>&1; then
  SECRETS="$SECRETS,LP_RELAY_KEY=lp-relay-key:latest"
fi
# George's X API bearer token (news/xapi.py; twitterapi.io closed on 19 Dec 2026), once it is in Secret Manager.
# The run account needs roles/secretmanager.secretAccessor on that secret, as on the others (docs/lanes/intake.md).
if gcloud secrets describe x-api-bearer-token --project "$P" >/dev/null 2>&1; then
  SECRETS="$SECRETS,X_BEARER_TOKEN=x-api-bearer-token:latest"
fi

gcloud run deploy "$SVC" --source . --region "$R" --project "$P" \
  --service-account "$SA" --allow-unauthenticated \
  --set-secrets="$SECRETS" \
  --set-env-vars=BUCKET=valbot-desk-board,GOOGLE_CLOUD_PROJECT=valbot-desk,RELAY_URL=https://val-desk-relay.georgegeddes123.workers.dev \
  --memory=1Gi --cpu=1 --timeout=900 --concurrency=20 --max-instances=2 --quiet

URL=$(gcloud run services describe "$SVC" --region "$R" --project "$P" --format='value(status.url)')
echo "engine: $URL"

if [ "${1:-}" = "--with-scheduler" ]; then
  KEY=$(gcloud secrets versions access latest --secret=val-desk-ingest-token --project "$P" | tr -d '\r\n')
  if gcloud scheduler jobs describe val-desk-tick --location "$R" --project "$P" >/dev/null 2>&1; then
    gcloud scheduler jobs update http val-desk-tick --location "$R" --project "$P" \
      --schedule="*/2 * * * *" --time-zone="Etc/UTC" --uri="$URL/tick" --http-method=POST \
      --update-headers="X-Desk-Key=$KEY" --attempt-deadline=900s --quiet >/dev/null
  else
    gcloud scheduler jobs create http val-desk-tick --location "$R" --project "$P" \
      --schedule="*/2 * * * *" --time-zone="Etc/UTC" --uri="$URL/tick" --http-method=POST \
      --headers="X-Desk-Key=$KEY" --attempt-deadline=900s --max-retry-attempts=0 --quiet >/dev/null
  fi
  unset KEY
  echo "scheduler: val-desk-tick every 2 minutes"
fi
