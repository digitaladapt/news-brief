# news-brief

Andrew's personal curated news brief: a small daily digest (~12 items) picked by an
agent from a wide net of RSS feeds, Reddit communities, and CVE bulletins, with a
web UI for reading and giving feedback that shapes future curation.

* **Site:** https://news.devgnome.com (password login; see `news-brief.env`)
* **Runs as:** systemd user service `news-brief.service` (host, user `iris`, port 9130)
  + `nb collect` via iris's crontab every 20 minutes
* **Data:** `data/news.db` (SQLite)
* **Secrets:** `news-brief.env` (chmod 600, gitignored)

## How it works

1. **Collect** (`bin/nb collect`, every 20 min): polls every enabled source — RSS/Atom
   feeds, Reddit via the public Arctic Shift API (reddit.com itself blocks this host),
   and CISA's Known Exploited Vulnerabilities JSON — into the `items` table.
2. **Curate** (Hermes cron, daily 6:10am ET, persona: Clio): reads `GET /api/candidates`,
   the taste profile (`GET /api/taste`) and new feedback (`GET /api/feedback`), picks ~12
   items, writes 1–2 sentence summaries, and publishes with `POST /api/briefs`.
   Publishing sends an ntfy ping via `~/bin/notify.sh`.
3. **Feedback**: in the web UI every item has 👍 / 👎 and "more like this" / "less like
   this" buttons, plus a free-text note box. Rows land in `feedback`; the agent folds
   unprocessed feedback into the taste profile on its next run (`PUT /api/taste`,
   `POST /api/feedback/processed`).

## API (agent)

Auth: `Authorization: Bearer <API_TOKEN>` (in `news-brief.env`).

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | liveness, item/brief counts |
| GET | `/api/stats` | per-section counts + sources currently erroring |
| POST | `/api/collect` | run the collector now |
| GET | `/api/candidates?hours=30&per_source=10&max=350` | candidate pool (titles only; add `snippets=1&links=1`) |
| GET | `/api/items?ids=1,2,3` | full snippets/links for a shortlist |
| GET | `/api/taste` / PUT `/api/taste` | read / update taste profile (`{content, note}`) |
| GET | `/api/feedback?unprocessed=1` | feedback log for the agent |
| POST | `/api/feedback/processed` | `{ids:[...]}` mark feedback folded in |
| POST | `/api/briefs` | publish a brief: `{date, intro, publish:true, items:[{item_id, section, summary, why}]}` |
| POST | `/api/briefs/<date>/publish` | publish an existing draft |
| GET | `/api/briefs/latest`, `/api/briefs/<date>`, `/api/briefs` | read briefs |
| GET/POST/PATCH | `/api/sources` | list / add / adjust sources |

## CLI

```
bin/nb seed          # load seed sources (idempotent)
bin/nb collect       # collect all enabled sources now
bin/nb stats         # per-section counts
bin/nb serve         # run web + API (what the systemd unit does)
```

## Deploy as Docker instead (optional)

`compose.yaml` + `Dockerfile` are ready for the `/opt/apps` Docker convention
(caddy `dockerhost:9130` works for both). To switch: `systemctl --user disable --now
news-brief` (frees port 9130), then `docker compose up -d`.

## Caddy / DNS

`Caddyfile` + `Domainfile` in this dir add `news.devgnome.com → dockerhost:9130`.
Run `/opt/apps/caddy/bin/update-caddy-config.sh` (needs docker) to apply. DNS record
`news.devgnome.com A 192.168.4.203` exists ("managed by zenith").
