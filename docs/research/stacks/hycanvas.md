# HyCanvas

## Verdict

**defer** (2026-11-11). It passes every gate and is the only candidate in this
folder with a static binary, OIDC and a real data-export story — but it is
pre-1.0 with weekly releases, and it is a Canva-shaped suite (graphics, slides,
video, docs, sheets) deployed for one of those features. Revisit at 1.0, or when
the whiteboard stops being the only thing wanted.

State: **evaluated**, personal (D43). Deferred at 1.0, so this dossier is the whole artefact until that changes.

## What it is

An open-source design suite ("design freely. own everything"), whiteboards among
the editors, by HyScaler. Both models exist: hosted SaaS at `hycanvas.art` and
self-hosting from `github.com/hyscaler/HyCanvas`.

- Licence: **AGPL-3.0-only from v0.3.17**; tags up to v0.3.16 remain Elastic
  License 2.0 `[verified: repo README]`.
- Repo created 2026-06-21; 276 stars, 2 open issues; latest release **v0.3.20**
  (2026-11-06), cadence "every week or two", explicitly pre-1.0
  `[verified: GitHub API, 2026-11-11]`.

## Gates

| Gate | Result | Evidence |
|---|---|---|
| G1 licence | **pass** | AGPL-3.0-only on current tags `[verified: repo]` |
| G2 amd64 | **pass** | Linux amd64 + arm64 binary with `SHA256SUMS.txt`, and `hycanvas/hycanvas` images `[verified: docs/self-hosting.md]` |
| G3 capturable state | **pass** | PostgreSQL is the only external dependency; uploads on local disk or S3. No documented backup procedure — the fleet would declare `quiesced` on the stack `[verified: self-hosting doc; backup doc not established]` |
| G4 exposure | **pass** | `BIND_HOST=127.0.0.1`, one port (default 8005), documented Caddy/nginx/Traefik examples, WebSocket upgrades on `/realtime` `[verified: self-hosting doc]` |
| G5 single-operator upgrade | **fail at 0.x** | `compose pull && up -d` or swap the binary, migrations on boot — the mechanics are fine, but a weekly pre-1.0 cadence means every upgrade is a release-notes read, and D5 has no rollback |
| G6 export | **pass** | PNG/JPG/PDF/SVG/PPTX/MP4/GIF, plus every design as `.hyc` (open JSON) `[reported: hycanvas.com]` |

## Fit

It does whiteboards and a great deal else. For this item the extra surface is
cost, not value: a suite's auth, workspace model, AI keys and file handling all
have to be operated to get one editor.

## Deploy

- Single Go binary with the frontend embedded (no Node), or `hycanvas/hycanvas`
  (amd64/arm64), or build from source with Node 24 / Go 1.25
  `[verified: docs/self-hosting.md]`.
- **PostgreSQL required**, database must pre-exist; tables migrate on boot.
- Port 8005; optional ffmpeg for server-side video export.
- Target: **`apps`** — D16 (own database) and D20 (docker there). The binary
  option would avoid docker entirely, which makes `apps` the only home either
  way.

## Update

`docker compose pull && docker compose up -d`, or replace the binary; migrations
apply automatically on boot (`DB_AUTO_MIGRATE`, `DB_CONNECT_ATTEMPTS`)
`[verified: self-hosting doc]`. At a weekly pre-1.0 cadence the practical policy
is to pin a tag, read the release notes for the jump, and upgrade rarely.

## Backup and restore

- State: the Postgres database, the uploads directory (or the S3 bucket), and the
  env file holding `JWT_SECRET` / `AI_SECRET` — losing those invalidates sessions
  and encrypted per-workspace AI keys.
- A dedicated backup page was **not established**; `storage migrate` exists but is
  a migration, not a backup. The fleet's capture would be `quiesced` on the
  compose stack, with the restore untested.

## Declaration sketch

```python
DEPLOYMENTS["hycanvas"] = {
    "target": "apps.example.com", "shape": "container",
    "exposure": "internal", "supervision": "compose:/srv/hycanvas",
}
ROUTES += [{"host": "hycanvas.example.net", "target": "apps.example.com",
            "deployment": "hycanvas", "upstream": {"kind": "port", "value": 8005}}]
DATA["hycanvas"] = {"persists_state": True,
                    "paths": ["/srv/hycanvas/uploads"]}  # + pgdata
BACKUP["hycanvas"] = {"captures": [
    {"path": "/srv/hycanvas/uploads", "kind": "files"},
    {"path": "/var/lib/docker/volumes/hycanvas_pgdata/_data", "kind": "quiesced",
     "stop": "compose:/srv/hycanvas"},
]}
```

## Operability

- Health: no endpoint documented; the pusher would assert the proxied route.
- Auth: email+password, magic links, OIDC/SSO per method, TOTP MFA, optional
  CAPTCHA; per-workspace isolation `[verified: self-hosting doc]`.
- Secrets: `JWT_SECRET`, `AI_SECRET`, DB URL in an env file, by path and mode.
- `drift.py`: one deployment, one route, one capture — nothing new.

## Security

Measured 2026-11-11 `[verified: GitHub advisories API, repository files]`:

| Fact | Value |
|---|---|
| Published advisories | one **high**, 2026-11-05: stored SVG XSS served inline from the app origin, `< 0.3.19` → patched **0.3.19**; one **medium**, 2026-11-10: an authenticated outsider can read private-room live updates, `<= 0.3.19` → patched **0.3.20** |
| Report channel | `SECURITY.md`, GitHub private advisory plus `security@hycanvas.com`; no bounty |
| Auth defaults | first-run setup wizard creates the first account; `JWT_SECRET` is required (the API refuses to start without it); no default credentials; OIDC optional |
| Image provenance | `docker.io/hycanvas/hycanvas`, multi-arch amd64/arm64; `SHA256SUMS.txt` for binaries, unsigned; macOS binaries explicitly not notarized |
| Egress | none by default; Google Analytics only if `GOOGLE_ANALYTICS_ID` is set; AI provider calls only if configured |

The feed is actively used — two advisories in six days — which is exactly the
behaviour the *watchable* gate is meant to reward. The flip side is that a weekly
watch is short for a project disclosing at this rate; pin, and read the feed.

## Risks

- Pre-1.0 weekly releases: the upgrade story is the one thing that fails a gate,
  and it fails on cadence rather than mechanics.
- Relicensing history (Elastic → AGPL) is a signal about how the project is
  governed, not a licence problem today.
- A suite brings AI keys, S3 credentials and file handling into the target.

## Alternatives

**Not listed on `selfh.st`** — no entry matches its name, site or repository. Its nearest
siblings by tag are **Excalidraw**, **draw.io**, **pad.ws** and `excalidash`
`[reported: selfh.st directory, 2026-11-20]`.

The sibling worth naming is Excalidraw itself: it is the editor, this is a whole design suite,
which is exactly why the verdict here is `defer` rather than an install — the item asks for a
whiteboard and `hycanvas` answers with a product. `draw.io` is the mature alternative for
diagrams; it was not evaluated because the whiteboard item is not being picked in this round.

## Open questions

1. Idle RAM of the single binary with Postgres on `apps`.
2. Does the whiteboard editor work without the rest of the suite enabled?
3. Restore drill — none exists and none is documented upstream.

## Sources

- `github.com/hyscaler/HyCanvas` (API metadata, releases to v0.3.20), read
  2026-11-11.
- `docs/self-hosting.md` at `development`.
- `hycanvas.com`, `hycanvas.art`, `docs.hycanvas.com`.
