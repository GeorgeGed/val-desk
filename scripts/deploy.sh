#!/bin/bash
# Deploy the val-desk engine to Cloud Run and (re)create the 2-minute tick job.
# Secrets come from Secret Manager at runtime; nothing secret is printed.
set -euo pipefail
P=valbot-desk; R=europe-west2; SVC=val-desk
SA=val-desk-run@valbot-desk.iam.gserviceaccount.com
cd "$(dirname "$0")/../engine"

gcloud run deploy "$SVC" --source . --region "$R" --project "$P" \
  --service-account "$SA" --allow-unauthenticated \
  --set-secrets=PATH_TOKEN=val-desk-mcp-path:latest,INGEST_TOKEN=val-desk-ingest-token:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest,TWITTERAPI_KEY=twitterapi-io-key:latest,FLICKR_KEY=flickr-api-key:latest \
  --set-env-vars=BUCKET=valbot-desk-board,GOOGLE_CLOUD_PROJECT=valbot-desk \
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
