# VAL Board (val-desk)

The 24/7 VALORANT news desk. A Cloud Run service (`val-desk`, project `valbot-desk`, region `europe-west2`) reads X and the news sites every 2 minutes. Claude judges and writes the news, the service picks photos, and the drafts go on the board. The board is a private Claude artifact that reaches the engine through the claude.ai connector "VAL Desk". Nothing here posts anywhere.

| Path | What it is |
|---|---|
| `engine/` | The Cloud Run service: MCP server, board API, news pipeline, results and stats cards. Start with `engine/README.md`. |
| `page/` | The board page. `page/dist/index.html` is the file published to the artifact. |
| `artifact/` | The first board page and its dev mock. |
| `mac/` | The Mac photo helper, run by the launchd agent `com.georgegeddes.valdesk.photos`. |
| `relay/` | `val-desk-relay`, a Cloudflare Worker that fetches from the hosts that refuse Cloud Run (Flickr's image CDN, Liquipedia, Reddit). |
| `scripts/deploy.sh` | Builds and deploys the service and its 2-minute scheduler `val-desk-tick`. The other scripts are dry runs and samplers. |
| `seed/` | Starting data: sources, roster, settings and photo uses. |
| `docs/` | The design, the board contract, and each lane's hand-off notes in `docs/lanes/`. |
| `Add Desk Keys.command` | Double-click helper that saves the Anthropic key and the board password to Secret Manager without showing them. |

Not in git:

- Secrets are kept in Secret Manager (project valbot-desk).
- The two commercial card fonts can't be committed. `scripts/deploy.sh` copies them in from `~/valbot-n8n/card-design/assets/fonts`.
- The desk's data is kept in Firestore.
