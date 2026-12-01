# LokalBoards

## Verdict

**trial** (2026-11-11). MIT, a health endpoint, and a real export that includes the
database; but it brings **MySQL** — an engine the fleet does not run anywhere — and
it has no upgrade documentation, so the trial is about the upgrade and the capture,
not about whether it works.

State: **evaluated**, personal (D43). The next artefact would be a trial's measurements, and the trial is about the upgrade and the capture.

## What it is

Self-hosted team Kanban: boards → areas → cards, Markdown checklists, comments,
attachments, reminders, per-board roles. Ships a REST API and an **MCP server** for
agent access, imports Trello / Wekan / Nextcloud Deck.

- Licence: **MIT** `[verified: GitHub API license.spdx_id]`.
- Repo `florian-strasser/LokalBoards`, created 2025-12-20; **1 contributor**, 0 open
  issues, 19 stars, 23 releases; latest **v0.41.1** (2026-10-29), roughly monthly
  `[verified: GitHub API, 2026-11-11]`.
- No hosted tier: self-hosted only, with a one-time paid setup service
  `[verified: lokalboards.com]`.

## Gates

| Gate | Result | Evidence |
|---|---|---|
| G1 licence | **pass** | MIT `[verified: repo]` |
| G2 amd64 | pass, not separately verified | Docker image `florianstrasser/lokalboards` (~297 MB); architecture list not checked `[reported: Docker Hub]` |
| G3 capturable state | **pass, with a real cost** | **MySQL 8**, bundled inside the image at `/var/lib/mysql` or external; uploads at `/app/public/uploads`. The fleet's `sqlite` kind does not apply — the capture is `quiesced` (stop the stack, copy the data dir) or a dump-to-files job the runner does not have `[verified: docs]` |
| G4 exposure | **pass** | the NixOS module binds `127.0.0.1` and the docs say to put a TLS proxy in front; the docker example publishes `3000:3000`, so the host mapping must be pinned to `127.0.0.1` `[verified: docs]` |
| G5 single-operator upgrade | **pass, with risk** | migrations apply on every start; **no upgrade page exists** (`/docs/updating/` → 404) and examples use `latest` — pin and read the changelog `[verified: docs, changelog]` |
| G6 export | **pass** | instance export is a zip of `boards/*.json` + `attachments/` + `database.sql`, restorable with `mysql < database.sql`; per-board JSON and CSV too `[verified: docs/users]` |

## Fit

Boards with areas and cards, not a personal to-do list. If "my tasks" means a
Kanban of projects, this is closer to it than tiko; if it means a flat list, both
are heavy. The MCP server is a genuine differentiator for an agent-operated fleet
`[verified: docs]`.

## Deploy

- `docker-compose.yml` (bundled MySQL) or `docker-compose.external-db.yml`; Node 22
  runtime, MySQL 8+, container port 3000, healthcheck baked in
  `[verified: docs]`.
- Target: **`apps`** — D16 (own database) and D20 (docker). MySQL would be the
  first MySQL instance on the fleet.
- Secrets that matter: the bundled MySQL password is **generated at first start and
  stored beside the data** — the backup therefore carries a live credential, which
  is a fact to declare, not to discover `[verified: docs]`.

## Update

Migrations run on start, and the health endpoint reports `503 starting` while they
do. No upgrade documentation exists, and the examples do not pin a tag; the fleet
would pin an exact release and treat a failed upgrade as a restore from the
`quiesced` capture.

## Backup and restore

- State: the MySQL data directory (or the external database), `/app/public/uploads`,
  and the env file with the admin credentials and session secret.
- Capture `quiesced` on `compose:/srv/lokalboards`, plus `files` for
  uploads. A dump-to-files hook would be cheaper per run, but the runner has no
  such step today and adding one is itself a change.
- Restore is documented only in the export sense (`database.sql`), not as a
  procedure against the data directory. Not drilled.

## Declaration sketch

```python
DEPLOYMENTS["lokalboards"] = {
    "target": "apps.example.com", "shape": "container",
    "exposure": "internal", "supervision": "compose:/srv/lokalboards",
}
ROUTES += [{"host": "boards.example.net", "target": "apps.example.com",
            "deployment": "lokalboards", "upstream": {"kind": "port", "value": 3000}}]
DATA["lokalboards"] = {"persists_state": True,
                       "paths": ["/srv/lokalboards/data",
                                 "/srv/lokalboards/uploads"]}
BACKUP["lokalboards"] = {"captures": [
    {"path": "/srv/lokalboards/data", "kind": "quiesced",
     "stop": "compose:/srv/lokalboards"},
    {"path": "/srv/lokalboards/uploads", "kind": "files"},
]}
```

## Operability

- Health: **`/api/health`**, unauthenticated, baked into the image healthcheck and
  usable by the pusher `[verified: docs/health-check]`.
- Auth: email/password with a first admin from `NUXT_ADMIN_EMAIL` /
  `NUXT_ADMIN_PASSWORD`; per-board roles; scoped API keys; agents flagged as bots.
  SSO is mentioned but has no documentation page — **not established**
  `[verified: docs]`.
- Secrets: MySQL password, admin password, session secret — env file by path/mode.
- `drift.py`: one deployment, one route, one `quiesced` capture.

## Security

Measured 2026-11-11 `[verified: GitHub advisories API, repository files]`:

| Fact | Value |
|---|---|
| Published advisories | **none yet**; `SECURITY.md` names a private advisory channel and says advisories are opened in the repo feed when a fix ships |
| Report channel | `SECURITY.md`, GitHub `security/advisories/new` plus `info@lokalboards.com`; responsible-disclosure credit, no bounty |
| Auth defaults | first admin password **generated on first start and kept beside the data** — it therefore rides inside the captured data directory, like the bundled MySQL password. No fixed default credentials; OIDC/SAML optional |
| Image provenance | `docker.io/florianstrasser/lokalboards`, multi-arch amd64/arm64, unsigned |
| Egress | none found; Nuxt telemetry explicitly disabled |

With one maintainer, the private report channel is a person rather than a process —
worth knowing before relying on the response time.

## Risks

- **Single maintainer**, ~11 months old, 19 stars.
- **A second database engine** on a fleet that runs none; MySQL backup and upgrade
  knowledge would be new operational surface.
- The bundled MySQL password rides inside the captured data — declare it, and keep
  the capture encrypted at rest (restic already encrypts).
- The MCP server is an agent-facing surface; it needs the same token discipline the
  fleet applies elsewhere.

## Alternatives

**Not listed on `selfh.st`** — no entry matches `lokal`. The kanban neighbours it does list are
**WeKan**, **Kanboard**, **Planka**, **4ga Boards**, **Nextcloud Deck** and **Fizzy**
`[reported: selfh.st directory, 2026-11-20]`.

`Kanboard` and `Planka` are the two that would be compared first if this item became a priority:
both are established, both bring a database, and both are the shape the item asks for. They were
not evaluated, because the item names `tiko` and `lokalboards` and says "backlog, not a
priority" — evaluating a third and fourth candidate for it would be work the operator has not
asked for.

## Open questions

1. Is `linux/amd64` published? (manifest inspect before a trial.)
2. Does an upgrade that fails mid-migration leave a startable database?
3. Idle RAM with bundled MySQL on `apps`.

## Sources

- `github.com/florian-strasser/LokalBoards` (API metadata, release v0.41.1), read
  2026-11-11.
- `lokalboards.com`, `lokalboards.com/docs/{,boards,users,health-check}`,
  `lokalboards.com/changelog`.
