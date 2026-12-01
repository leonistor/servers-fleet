# ExcaliDash

## Verdict

**reject — gate G7** (2026-11-11, revised the day the *watchable* gate was adopted).
It still has the best capture story of the whiteboard options — SQLite on a volume,
the kind the fleet already captures — but it documents **no private report channel
and publishes no advisories**, so an advisory could never reach the fleet. Re-entry
condition: a `SECURITY.md` with a private channel, and an advisory published in the
repository feed when the first fix ships.

State: **evaluated**, personal (D43). Rejected at a gate, so the dossier is finished rather than pending.

## What it is

A self-hosted workspace around the Excalidraw editor — persistent scenes,
collections, collaboration, version history and share links — not a whiteboard
implementation of its own. "An independent project, not an official Excalidraw
product" `[reported: README]`.

- Licence: **LGPL-3.0**; repo `github.com/ZimengXiong/ExcaliDash`, created
  2025-11-22, 1777 stars, 192 forks, **90 open issues**, last push 2026-10-29;
  latest release **v0.6.7** (2026-10-29) `[verified: GitHub API, 2026-11-11]`.
- A downstream distribution exists (`Click-Hype/NooviCrew-Excalidash`, AGPL-3.0)
  and a Helm chart; the upstream is not archived.

## Gates

| Gate | Result | Evidence |
|---|---|---|
| G1 licence | **pass** | LGPL-3.0 `[verified: repo]` |
| G2 amd64 | pass, not separately verified | published frontend/backend images; architecture list not checked `[reported: docs, Helm chart]` |
| G3 capturable state | **pass, best in class** | default **SQLite** on the `backend-data` volume; Postgres also supported. The fleet's `sqlite` capture applies as-is |
| G4 exposure | **pass** | reverse proxy documented; must forward WebSocket `/socket.io/` and set `TRUST_PROXY`; the docker example publishes `3000:3000`, so the host mapping has to be `127.0.0.1:3000` |
| G5 single-operator upgrade | **pass, with risk** | `docker compose pull && up -d`; migrations are not documented as automatic, and upstream is BETA with a standing "back up regularly" caution |
| G6 export | **pass** | `.excalidraw` import/export per scene |

## Fit

Directly on the item if the whiteboard is Excalidraw-shaped work. Two containers
(nginx frontend, Node backend) and one SQLite file — the smallest deployment in
this folder.

## Deploy

- `docker-compose.prod.yml`; ports 80/8080/6767 in the examples, container 3000
  behind the proxy `[reported: docs/deploy/docker.md]`.
- SQLite by default on the `backend-data` volume; Postgres optional.
- Target: **`apps`** — D20, docker is installed there and nowhere else but the
  customer target. With SQLite and no database server, `dev` would otherwise be
  plausible under D16, but D20 decides it.

## Update

`compose pull` plus `up -d`, pinned to a release tag. The migration behaviour on a
version jump is **not established**; a restore from the capture is the fallback,
which is why the SQLite capture matters here.

## Backup and restore

- State: the `backend-data` volume (SQLite database) and the uploads the scenes
  reference; env file with the session secret.
- Upstream has scheduled SQLite backups of its own
  (`BACKUP_SCHEDULE`, `BACKUP_DIR`, `BACKUP_RETENTION_DAYS`) `[reported: docs]`,
  but the fleet should take the real one: a `sqlite` capture of the volume's
  database file, which is the capture kind M2 already performs everywhere.
- Restore: stop the stack, put the database file back, start. Not drilled.

## Declaration sketch

```python
DEPLOYMENTS["excalidash"] = {
    "target": "apps.example.com", "shape": "container",
    "exposure": "internal", "supervision": "compose:/srv/excalidash",
}
ROUTES += [{"host": "whiteboard.example.net", "target": "apps.example.com",
            "deployment": "excalidash", "upstream": {"kind": "port", "value": 3000}}]
DATA["excalidash"] = {"persists_state": True, "paths": ["/srv/excalidash/data"]}
BACKUP["excalidash"] = {"captures": [
    {"path": "/srv/excalidash/data/database.sqlite", "kind": "sqlite"},
    {"path": "/srv/excalidash/data/uploads", "kind": "files"},
]}
```

The SQLite path is the sketch's assumption — the volume layout has to be confirmed
against a real start before it is declared.

## Operability

- Health: container healthcheck not documented; the pusher would assert the
  proxied route.
- Auth: `AUTH_MODE` = `local`, `hybrid`, `oidc_enforced` or `disabled`
  `[reported: docs]` — `disabled` must never be reachable through the proxy.
- Secrets: session secret and OIDC client secret in an env file, by path/mode.
- `drift.py`: one deployment, one route, one `sqlite` capture.

## Security

Measured 2026-11-11 `[verified: GitHub advisories API, repository files]`:

| Fact | Value |
|---|---|
| Published advisories | **none** — the repo feed exists and is empty; no NVD entries |
| Report channel | **none documented** — no `SECURITY.md`, no private reporting; a public issue is the only path |
| Auth defaults | `AUTH_MODE=local` by default; `disabled` is a documented danger ("do not expose publicly"); first-run admin uses a one-time setup code that expires in 15 minutes; no fixed default credentials |
| Image provenance | `docker.io/zimengxiong/excalidash-{backend,frontend}`, multi-arch amd64/arm64; no signing workflow |
| Egress | update check **on by default** (`UPDATE_CHECK_OUTBOUND=true`, GitHub releases) — turn it off at install |

Gate G7 is now adopted, so this candidate is rejected on it — the capture story is
good and that is precisely why the gap is worth recording: a project this close to
fitting was one `SECURITY.md` away from a trial.

## Risks

- **The earlier attempt failed and nobody wrote down why.** Establish that before
  a trial, or the second attempt repeats it.
- BETA label, 90 open issues, one release since 2026-10-29 at the time of
  checking.
- LGPL-3.0 is fine to run; it matters only if the fleet would distribute changes.

## Alternatives

Listed as `excalidash` at https://selfh.st/apps/excalidash — **LGPL-3.0**, TypeScript, SSO `yes`
`[reported: selfh.st, 2026-11-20]`, which agrees with the licence gate below. It replaces
Lucidchart, Microsoft Visio, Miro and Mural by the directory's reckoning, and its self-hosted
siblings are **Excalidraw**, **draw.io** and **pad.ws**.

That list is why the rejection is worth reading twice: this is the best-looking capture story
among the whiteboards and the sibling it wraps is the most widely used one. It was rejected on
**G7** — no private report channel and no published advisories — and no nicer alternative on that
list repairs a feed that does not exist.

## Open questions

1. Why did the 2026-11-03 attempt fail? (Recorded as "failed attempt for
   whiteboard", no cause.)
2. Does an upgrade run migrations automatically?
3. Idle RAM of the two containers.

## Sources

- `github.com/ZimengXiong/ExcaliDash` (API metadata, release v0.6.7), read
  2026-11-11.
- `excalidash.xyz`, `docs/guide/storage-backups.md`, `docs/deploy/docker.md`,
  `docs/guide/authentication.md`.
