RELAY_URL: https://val-desk-relay.georgegeddes123.workers.dev

    GET https://val-desk-relay.georgegeddes123.workers.dev/fetch?url=<urlencoded https URL>
    header x-relay-key: <secret relay-key in Secret Manager, project valbot-desk>

Live since 14 Dec 2026 01:44 UTC (Worker `val-desk-relay`, George's Cloudflare account). Hosts: `*.staticflickr.com`,
`www.reddit.com`, `old.reddit.com`, `liquipedia.net`. Engine client: `engine/news/relay.py` (`relay_on()`, `relay_get()`).
First probes through it (14 Dec, 01:45 UTC): live.staticflickr.com 200 (1.2 MB photo, 4.3 s cold, 0.24-0.28 s
cached); liquipedia.net/valorant/api.php 200; www.reddit.com/r/<sub>/new.json 403 (Reddit's "blocked by network
security" page, so Reddit refuses Cloudflare's addresses too); old.reddit.com/r/<sub>/new/.rss 200 but text/html.

# Photos lane, round 2 (branch lane/photos2)

Work in progress: this file is completed at the end of the lane.
