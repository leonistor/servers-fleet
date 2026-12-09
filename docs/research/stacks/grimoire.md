# Grimoire

## Verdict

**pass — evaluated 2026-12-07 on a measured trial, personal (D43).**
Recommendation: keep as a stack on `home.example`. The gate work is clean and the trial
answered the two questions a dossier can only guess at — capture behaviour on a real
library, and what its AI does to a curated taxonomy. It does not carry a recommendation
to publish beyond the LAN: it has no authentication of its own and says so.

State: **evaluated**, personal (D43). The decision that would make it *picked* is not made.

## What it is

A local-first bookmark manager: a React frontend plus a Bun/Hono daemon, SQLite with
FTS5 and `sqlite-vec`, single-user and loopback-first. It saves URLs, extracts readable
content, enriches with an optional LLM (summary, tags, a *type* category), embeds for
semantic search, and exposes REST, an MCP server and a browser bookmarklet.

- Licence **MIT**; repo `github.com/goniszewski/grimoire`, created 2023-06-22,
  **2,908 stars**, 94 forks, 4 open issues, last push **2026-12-02**;
  latest release **v1.4.0** (2026-11-18) `[verified: GitHub API, 2026-12-06]`.
- 1.x is a **complete rewrite**; the SvelteKit v0.5 app is preserved on `legacy/v0.x`,
  and the v0.5→1.x data layout is not drop-in. The `littleimp` name survives in the
  database file, config path and env vars `[verified: repository, README]`.

## Gates

| Gate | Result | Evidence |
|---|---|---|
| G1 licence | **pass** | MIT `[verified: repo]` |
| G2 amd64 | **pass** | `goniszewski/grimoire:1.4.0` publishes `linux/amd64` and `linux/arm64` `[verified: Docker Hub tags API]` |
| G3 capturable state | **pass** | one SQLite file `<data>/littleimp.db` (WAL) plus `<data>/media-cache/` and `<data>/config/`; `sqlite` + `files` capture kinds apply unchanged. Upstream also ships a backup/verify/restore CLI `[verified: repository; observed on the trial]` |
| G4 exposure | **pass on the LAN, blocked for public** | binds `127.0.0.1` by default and documents public exposure as unsupported; general REST is tokenless. Fits D41 on a home target. A public name would need auth in front, which `caddyfile.py` cannot render today `[verified: SECURITY.md, docker-deployment.md]` |
| G5 single-operator upgrade | **pass, with a caveat** | pinned tag, migrations on start; the v0.5→1.x jump is explicitly not a drop-in, and 1.x itself is recent. A restore is the rollback `[verified: docs/migration.md]` |
| G6 export | **pass** | JSON/CSV export, Netscape import with folder/tag remapping, plus the backup CLI `[verified: api-contract, docs/03-using-grimoire.md]` |
| G7 watchable | **pass, thin** | `SECURITY.md` with a private channel (maintainer contact; GitHub private reporting where enabled); **0 published advisories** `[verified: repo + advisories API, 2026-12-06]`. Thinner than linkding's history |
| G8 fits the budget | **pass** | peak **111 MB RAM**, disk **708 MB at 1,841 bookmarks**; home's stack budget is 8 GB / 60 GB `[verified: trial, docker stats + du]` |

## Trial

Run undeclared on `home.example`: `/srv/tools/grimoire`, image `1.4.0`, published only to
`127.0.0.1:3210`, no permit, no route, no capture. Healthy ~6 s after start.

| Measurement | Value |
|---|---|
| Import | **1,841 bookmarks** from 1,952 source occurrences (104 duplicates collapsed) |
| Import result | 1,811 created + 30 smoke-run duplicates skipped; 0 invalid, 0 private |
| Pipeline | **1,766 indexed**, 75 stuck at `saved` (403/429/bot-blocked, the preflight's *unknown* set) |
| Categories | 59 seeded; **1,841/1,841 matched the classifier path**, 0 uncategorised |
| Taxonomy safety | with `ai.provider = none` at ingest: **no type roots created**, category and tag assignments preserved |
| Tags | 27 seeded; 1,359 links carried a facet tag, 482 untagged; 63 distinct after a 30-link AI pass added out-of-vocabulary tags |
| Throughput | one worker, one job at a time: ~11 s/bookmark on first ingest, ~3.5 s on reprocess |
| Disk per unit | 0.38 MB/bookmark (db 437 MB incl. `raw_html`, media-cache 263 MB) |
| Image | 553 MB |
| Enrichment model | `openai/gpt-5-nano` **fails**: the daemon caps completion at 512 tokens, which its reasoning consumes, returning empty content. `anthropic/claude-haiku-5.5` answers in that budget; ~$0.00012/bookmark at trial input lengths |
| Reprocess | all 1,841 queued, drained in ~40 min; **1,821 `ai_enrich done`**, 24/25 sampled bookmarks carry a summary, categories and tags preserved |
| Content-less links | 74 bookmarks never fetched (bot-blocked); **archived** by decision 2026-12-07, kept as links |

Two behaviours matter for operation, both measured rather than read:

- **The AI overwrites the taxonomy.** Enrichment writes one of nine *type* categories
  (`Article`, `Tool`, `Documentation`…) as a **root** category and replaces the bookmark's
  tags, unless `replace_ai_fields` is false. A plain import with a provider configured
  destroys a curated tree. The import must run with the provider off; a later
  `POST /bookmarks/reprocess {"mode":"all"}` adds summaries while preserving category,
  tags and description, because that flag defaults to false.
- **The queue is one job at a time** (500 ms poll, one worker). The 1,841-link import took
  hours; a full reprocess is the same order. This is the stack's operating cost, not a bug.

## Deploy

Published → `apps.example.com` by D58, as the deployment `grimoire` naming
`stacks/grimoire/`. The earlier LAN shape (a `LAN_SERVICES` permit and `FLEET_CAPTURES` on
`home.example`) was withdrawn when the fork made the app its own authentication boundary: a
personal but *published* app graduates, and the edge target already has supervision, a
prober and a pusher.

`stacks/grimoire/compose.yaml` is the definition: loopback `127.0.0.1:3210`, the bind mount
`./data:/data`, and the environment that binds WebAuthn to the public origin
(`PUBLIC_ORIGIN`, `CORS_ORIGINS`, `AUTH_REQUIRED`). `surface.DEPLOYMENTS["grimoire"]` names
`stack: grimoire`, `surface.DATA` declares `/srv/tools/grimoire/data`, and
`surface.BACKUP` captures the database with `sqlite` and `media-cache` as `files` — neither
needs a stop. The data directory is owned by uid `999` (the image's `littleimp` user)
before the first start. The route `bookmarks.example.net` → `3210` declares
`probe_path: /health`; the app answers `401` on `/` without a browser session.

## Update

The compose pins the fork's release tag and its index digest; migrations run on start, so a
snapshot precedes a bump and a failed migration is a restore, never a re-tag. The fork's
`docker-publish.yml` publishes `ghcr.io/leonistor/grimoire` and creates a GitHub Release for
each `v*` tag, which `surface.UPDATES["grimoire"]` watches through the weekly digest. A pin
bump is two deploys: `deploy/stacks.py` for the stack, then `deploy/watchdog.py` so the
digest compares the new pin.

## Backup and restore

- State: `<data>/littleimp.db` (SQLite, WAL — the `sqlite` capture uses `.backup`, never a
  copy of the live file), `<data>/media-cache/`, and `<data>/config/` (settings). The
  passkey and the session-signing key live in the database, so a restore is self-contained.
- Restore: stop the stack, put the database and media back, `chown` the data directory to
  uid `999`, start, `GET /health`.
- Not drilled. Upstream's `grimoire backup verify` is the independent check to use in the
  drill.

## Auth and sharing

Single-user by design, and the fork is the boundary: a passkey issues a signed 30-day
session cookie, and an integration token is the machine credential. A `full` token covers
REST, MCP, the extension and capture; a `capture` token only `POST /capture`. The general
REST API is no longer tokenless — every route except `/health`, the auth endpoints and the
login shell requires a session or a token. The route is a plain `reverse_proxy`; Caddy gains
no authentication concept.

## Open questions

1. **AI tags pollute the vocabulary.** The enrichment prompt asks for 3–7 free tags and
   there is no vocabulary setting; the trial took 27 curated tags to 1,091 in one pass.
   A fork is the answer, and the **94 forks were scanned**: none has tag or vocabulary
   work. `bbossa/grimoire` is the only maintained fork — CVE patches, a Trivy workflow and
   an upstream catch-up procedure, three provider branches elsewhere (`litellm`,
   `cheaperinference`, requesty) — so it is a model for keeping a fork alive, not a base.
   The design to port is in `~/work/al-yo-bo`: tags with an `active ⇄ deprecated`
   lifecycle, a classifier that may only choose from active vocabulary and never creates
   it, and immutable classification evidence beside the applied tags.
2. **Full AI coverage: measured.** 1,821 enrichments over the library, ~24/25 sampled
   summaries; the per-call estimate (~$0.00012) puts the pass at roughly $0.22.
3. **G7 has no history**: no advisory has ever been published, so "watchable" rests on the
   channel existing.
4. **Public exposure** is settled by D58: the fork carries a passkey and a scoped
   integration token, so the app is the authentication boundary and `caddyfile.py` gains no
   concept. The source-verified G4 row above describes upstream `v1.4.0`, not the fork.
