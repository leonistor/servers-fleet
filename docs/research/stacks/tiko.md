# tiko

## Verdict

**trial** (2026-11-11). It is the closest fit to "tasks", it is AGPL-3.0, and it
documents the upgrade, backup and restore paths to a degree none of the other
candidates do. The reason this is not `adopt` is age: the repository is five weeks
old, so a trial has to be a long one, and the pick stays the operator's.

State: **evaluated**, personal (D43). The next artefact would be a trial's measurements; it has not run.

## What it is

An open-source canvas where tasks from an external tracker (Jira Cloud, Jira
Data Center, GitHub Issues; Linear and Plane planned) appear as live cards that
refresh every 30 s. The tracker stays the source of truth; tiko is the board.

- Licence: **AGPL-3.0-only**, with releases up to `v2026.10.6` still available
  under MIT `[verified: GitHub API license.spdx_id; README]`.
- Repository: `github.com/tiko-run/tiko`, created **2026-10-05**, 34 stars, 11 open
  issues, one release train `[verified: GitHub API, 2026-11-11]`.
- Hosting: self-hosted today; "tiko Cloud" is announced, not launched
  `[verified: tiko.run, docs.tiko.run/install]`.
- Desktop-only, English-only `[verified: docs.tiko.run]`.

## Gates

| Gate | Result | Evidence |
|---|---|---|
| G1 licence | **pass** | AGPL-3.0-only `[verified: repo]` |
| G2 amd64 | pass, not separately verified | release compose pulls published images; the architecture list was not checked `[reported: docs.tiko.run/install]` |
| G3 capturable state | **pass, with a cost** | boards and pictures live in **Postgres 18** in a `db` container; stickers in `data/stickers/`. Capturable as `quiesced` (stop the compose stack) or by the project's own dump, which writes to `data/backups/` `[verified: docs.tiko.run/data-and-upgrades]` |
| G4 exposure | **pass** | documented reverse-proxy deployment; web container on `:3000`, API `:8000` and `db` unpublished in the release compose `[verified: docs.tiko.run/configuration]` |
| G5 single-operator upgrade | **pass** | one-click updater that dumps the database first, or re-pull and `compose up`; `TAG` pins the version `[verified: docs.tiko.run/data-and-upgrades]` |
| G6 export | **pass** | per-board `.tiko` zip (manifest, board, tasks, planning, files); instance-level is the Postgres dump `[verified: docs.tiko.run/moving-boards]` |

## Fit

It answers the item as written — a task board — but with one assumption the list
does not make: tasks come **from an external tracker**, not from tiko itself. If
the tasks are one operator's own, GitHub Issues can be the source, which the fleet already
has. If they are not in a tracker, tiko is the wrong shape and this verdict
should be revisited before a trial is scheduled.

## Deploy

- Artefact: release `compose.release.yml` with images for `api`, `web`, `db` and an
  optional `updater`; installer is `curl … tiko.run/install.sh | sh`. No standalone
  binary documented `[verified: docs.tiko.run/install]`.
- Runtime: Docker, three containers, **≥ 1 GB RAM** (2 better); Postgres 18
  bundled on the `pgdata` volume, or an external `DATABASE_URL`
  `[verified: docs.tiko.run/install]`.
- Target: **`apps.example.com`** — D16 routes anything with its own database off
  `dev`, and D20 permits docker only there and on the customer target. Idle
  footprint was not measured `[not established]`.
- Pinning: `TAG` in the compose file; the fleet would pin an exact release, never
  `latest`.

## Update

Upgrades are the strongest part of the candidate: an in-app updater dumps the
database to `data/backups/pre-update-<version>.dump` (keeping three) before it
pulls, and the documented manual path is the same two commands. A failed upgrade
is therefore a restore of that dump plus the previous `TAG`, not a rebuild.
Auto-migration from the legacy SQLite layout is handled since 2026-10-25
`[verified: docs.tiko.run/data-and-upgrades]`.

## Backup and restore

- State: the `pgdata` volume (boards, users, sessions, snapshots, pictures),
  `data/stickers/`, `data/backups/`, and the environment file holding the tracker
  token encryption key.
- Capture: the project's own 2-hourly dump to `data/backups/` (12 auto + 14 daily)
  captured as `files` is the cheap path, but it captures a copy the app made, not
  the database — the fleet's own capture should be `quiesced` on
  `compose:/srv/tiko`, stopping the stack for the copy.
- Restore is documented step by step: stop `api web`, copy the dump in,
  `DROP SCHEMA public CASCADE`, `pg_restore`, `up -d`
  `[verified: docs.tiko.run/data-and-upgrades]`. Not drilled on this fleet.

## Declaration sketch

```python
DEPLOYMENTS["tiko"] = {
    "target": "apps.example.com", "shape": "container",
    "exposure": "internal", "supervision": "compose:/srv/tiko",
}
ROUTES += [{"host": "tiko.example.net", "target": "apps.example.com",
            "deployment": "tiko", "upstream": {"kind": "port", "value": 3000}}]
DATA["tiko"] = {"persists_state": True,
                "paths": ["/srv/tiko/data"]}   # + the pgdata volume
BACKUP["tiko"] = {"captures": [
    {"path": "/srv/tiko/data", "kind": "files"},
    {"path": "/var/lib/docker/volumes/tiko_pgdata/_data", "kind": "quiesced",
     "stop": "compose:/srv/tiko"},
]}
```

Passes `--validate` on paper: one target, internal exposure, a capture kind the
runner already performs, no new public listener.

## Operability

- Health: docs do not name a health endpoint; the pusher would assert `GET /` on
  the proxied route and one `/api/v1/` unauthenticated check `[verified: no
  endpoint documented]`.
- Auth: username/password, scrypt, sessions as token hashes, 30-day sign-in;
  per-user API keys; sign-in rate-limited. No SSO/OIDC
  `[verified: docs.tiko.run/security]`.
- Secrets: tracker token encryption key and `DATABASE_URL` in an env file, by path
  and mode in `ENV_FILES`, never in the repository.
- `drift.py`: a new deployment and route; nothing new to teach it as long as the
  capture is declared.

## Security

Measured 2026-11-11 `[verified: GitHub advisories API, repository files]`:

| Fact | Value |
|---|---|
| Published advisories | **none yet**; `SECURITY.md` commits to publishing them when fixes ship, with an SLA (acknowledge in 3 working days, updates weekly) |
| Report channel | `SECURITY.md`, GitHub private vulnerability reporting plus `security@tiko.run` |
| Auth defaults | first admin named `admin` with a **generated** password (`TIKO_PASSWORD`, else written to a password file and printed in logs) — record and rotate it before exposure; `SECURITY.md` says not to expose it without auth in front |
| Image provenance | `ghcr.io/tiko-run/tiko-<service>`, multi-arch amd64/arm64, unsigned |
| Egress | **on by default**: daily usage statistics posted to `t.tiko.run` and a GitHub release update check; Sentry error reporting off by default. All three toggleable |

Two operational facts follow: the telemetry default is turned off at install, and
the generated admin password lands in a log — both are declarations, not
afterthoughts. Container layer CVEs are not covered by any watch proposed here.

## Risks

- **Five weeks old.** One release train, one author's cadence, no track record;
  a trial should last long enough to see one breaking release handled.
- **AGPL-3.0** — fine to run, relevant only if the fleet ever exposes a modified
  fork.
- **A second Postgres.** The fleet has none today; this is one instance for one
  stack, which is exactly the case the deferred "one postgres for all stacks"
  question exists for.
- The board is a *view* of an external tracker: tasks vanish from tiko if the
  tracker goes away.

## Alternatives

**Not listed on `selfh.st`** — no entry matches `tiko`. The task and project-management
neighbourhood the directory does list is **Plane**, **OpenProject**, **Leantime**, **Planka**,
**Vikunja**, **Fizzy**, **Kaneo**, **Nextcloud Deck**, **tududi**, **Worklenz**
`[reported: selfh.st directory, 2026-11-20]`.

Only `lokalboards` was evaluated beside it, because the item names those two and the memo's job
is to compare them. The larger siblings (Plane, OpenProject) are team stacks with a database and
a migration story each; they would fit the same "backlog, not a priority" slot with more to
operate, and none of them was measured.

## Open questions

1. Is amd64 published for all three images? (Verify with a manifest inspect before
   the trial.)
2. Idle RAM of the three containers on `apps`.
3. Restore time from the fleet's `quiesced` capture, not the app's own dump.

## Sources

- `github.com/tiko-run/tiko`, API metadata and release `v2026.11.0`
  (2026-11-09), read 2026-11-11.
- `docs.tiko.run/{install,configuration,data-and-upgrades,security,architecture,moving-boards}`.
- `tiko.run` product page.
