# tiko as a fleet console

## Verdict

**Reject as the console** (2026-11-12). Keep it only as a candidate *diagram
layer* if the topology ever wants manual, agent-arranged placement. It is a
board whose cards are views of an issue tracker; it has no typed objects, no
event ingestion and no inbound webhook, so four of the five features would have
to live outside it.

This supersedes the earlier `trial` verdict in `../stacks/tiko.md` only in scope:
that dossier judged it as a task board, this one as a UI host.

## What it is

An open-source infinite-canvas whiteboard whose cards are live views of
issue-tracker tasks; the tracker stays the source of truth — "tiko doesn't change
status or edit tasks" `[verified: docs.tiko.run; tiko.run]`. Latest release
**2026.11.0** (2026-11-09), roughly weekly since 2026-10-05
`[verified: docs.tiko.run/what-new/]`. Licence **AGPL-3.0-only**; releases up to
`v2026.10.6` were MIT `[verified: github.com/tiko-run/tiko]`. Stack: **React +
React Flow** canvas frontend behind nginx `:3000`, **FastAPI** on `:8000`,
**Postgres 18**, and a CRDT document over WebSocket (Yjs/pycrdt)
`[verified: docs.tiko.run/architecture/]`.

## Why it does not fit

| Feature wanted | What tiko gives |
|---|---|
| Topology nodes for targets | A board is one CRDT document of `card`/`note`/`text`/`shape`/`frame`/`arrow`/`image`/`module`/`timer` elements. There is **no typed object** — a "server" can only be a note or a shape `[verified: docs.tiko.run/api/]` |
| Click a node → target info | Clicking a card opens a **tracker-fixed** mini-card: assignee, priority, last update, link. Fields are not extensible `[verified: docs.tiko.run/adding-tasks/]` |
| Monitoring status | No metric ingestion, no webhooks; server-side polling and webhooks are listed under what is not built `[verified: docs.tiko.run/architecture/]` |
| Event feed | Only notes a human or agent posts. Cards come from Jira Cloud/DC, GitHub, CalDAV `[verified: docs.tiko.run/trackers/]` |
| Agent integration | **Genuinely good**: REST `GET/PATCH/POST /api/v1/boards…/elements`, `POST …/arrange`, idempotent client ids, rate limits 120 reads / 60 writes per person per minute, and an **MCP server at `/api/mcp`** with write keys where an agent may only edit what it added `[verified: docs.tiko.run/api/, /ai-agents/]` |

So the honest use is: a topology *picture* with arrows and notes, arranged by an
agent over the API, while status, events and detail live somewhere else. That is
two systems for one screen.

## Deployment, if it ever becomes the diagram layer

- Compose: `web` + `api` + `db` (+ optional `updater`, `backup` dumping every 2 h);
  first download ~130 MB; **≥ 1 GB RAM** (2 better), 2 GB disk; Postgres 16+
  bundled as 18 `[verified: docs.tiko.run/install/, /data-and-upgrades/]`.
- Caddy/Traefik zero-config, but **WebSocket pass-through is mandatory** or boards
  go view-only `[verified: docs.tiko.run/configuration/]`. amd64 + arm64.
- Target would be `apps.example.com` — D16 routes anything with its own database
  off `dev`, and D20 permits docker only there and on the customer target.
- Capturable as `quiesced` on `compose:/srv/tiko` (or the project's own
  dump, which captures a copy the app made, not the database) — the same finding
  as `../stacks/tiko.md`.

## Risks if adopted

- **Telemetry on by default**: daily usage ping (version, arch, tracker kinds,
  people/board ranges, no content) plus an installer event; error reports off;
  each is a single setting `[verified: docs.tiko.run/privacy/]`.
- **Auth is local username/password only** — scrypt, 30-day sessions,
  rate-limited, per-board roles; no SSO/OIDC/LDAP `[verified: docs.tiko.run/security/]`.
- Age: five weeks at the earlier dossier, still under two months. Two migrations
  inside October (SQLite→Postgres, Home/Gantt rework) `[verified: /what-new/]`.
- Zoomed out past ~20% the canvas degrades to blocks `[verified: /adding-tasks/]`,
  which is exactly the zoom level a four-node topology would sit at.

## Sources

- `docs.tiko.run/{,what-new/,api/,architecture/,adding-tasks/,trackers/,ai-agents/,install/,configuration/,data-and-upgrades/,privacy/,security/}`
- `github.com/tiko-run/tiko` (licence, releases), `tiko.run`
