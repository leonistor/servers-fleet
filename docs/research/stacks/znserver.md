# ZenNotes server

## Verdict

**adopt** (2026-11-11) for notes as a single user — the only candidate in this
folder that clears every gate at the cheapest possible cost: one static binary, no
database, a Markdown vault, no migrations to undo. The caveat is in Fit: "share my
ideas" is not what this is built for yet.

State: **evaluated**, personal (D43). `adopt` is a research verdict, not a pick — no BRIEF decision has been made, so nothing is installed and no runbook exists.

## What it is

`ZenNotes/znserver` — a self-hosted target for the ZenNotes client (desktop and
web). The vault is a **plain directory of Markdown files**; the target keeps JSON
config beside it. No database, no index of its own.

- Licence: **MIT**, target and client alike
  `[verified: LICENSE in both repos]`.
- Server repo created 2026-09-15; latest release **v2.84.0** (2026-11-09);
  ~35 releases in eight weeks, 2–3 a week
  `[verified: GitHub API + releases, 2026-11-11]`.
- One maintainer in practice: two contributors on the target, one with 272 of 273
  commits; 1 open issue `[verified: contributors API]`.

## Gates

| Gate | Result | Evidence |
|---|---|---|
| G1 licence | **pass** | MIT `[verified: repo]` |
| G2 amd64 | **pass** | `zennotes-target-linux-amd64` binary + `SHA256SUMS`; Docker image multi-arch `linux/amd64`, `linux/arm64` `[verified: README, Hub API]` |
| G3 capturable state | **pass, best in class** | vault directory (Markdown) + `/data` (`server.json`, optional `sessions.json`), both plain files, captured as `files`. Atomic writes per note; upstream documents backup as the operator's job `[verified: README, docs]` |
| G4 exposure | **pass** | binds `127.0.0.1:7878` by default; refuses a non-loopback bind without a token; `ZENNOTES_BEHIND_TLS=1` + `ZENNOTES_TRUSTED_PROXIES` for the proxy `[verified: README]` |
| G5 single-operator upgrade | **pass, best in class** | no vault or config migrations, verbatim: "upgrading means running a newer target against the same vault and data directories, and rolling back means running the older one again" `[verified: README]` |
| G6 export | **pass** | the vault *is* the export — Markdown on disk; no export endpoint exists, and none is needed `[verified: route table read in `internal/httpserver/server.go`]` |

## Fit

Recording ideas: yes, directly — Markdown notes, folders, tasks, templates,
full-text search, an MCP surface for agents.

Sharing: **not yet.** The client README says the self-hosted path "is being brought
into parity" with the desktop app, and the security model says it is "good for
single-user self-hosting behind a private-network or reverse-proxy model — not yet
something to expose casually as a hardened public multi-user web app"
`[verified: client README, docs/explanation/security-model.md]`. If "share" means
send a link to someone outside the fleet, this candidate does not do it today.

## Deploy

- Artefacts: prebuilt static binary (linux/darwin/windows, amd64/arm64), Docker
  image `adibhanna/zennotes` (`FROM scratch`, UID 65532, port **7878**, ~50.8 MiB),
  build from source (Go 1.26+), or Nix `[verified: README, Hub API]`.
- No database, no runtime dependency. Persistent paths in Docker: `/workspace`
  (vault) and `/data` (config, sessions).
- Pinning: the README's own table says pin the exact tag in production (`2.84.0`),
  with the minor line (`2.84`) as the follow-patchs option
  `[verified: README]`.
- Target: **`dev.example.com`** would be the natural home under D16 — no
  database — but docker is not installed there and D20 makes that a decision. As a
  static binary it needs no docker at all, which makes `dev` legal and is the
  cheapest placement on the fleet. Idle RAM not established.

## Update

Replace the binary or bump the tag; run the newer target against the same vault.
Rollback is the previous tag with the same data — nothing to undo. One
compatibility note worth carrying: **2.83.1** began requiring
`Content-Type: application/json` on JSON endpoints (415 otherwise) and tightened
CORS/host/CSP `[verified: release notes]`.

## Backup and restore

- Capture: the vault directory and `/data`, both `files`. Nothing needs a stop,
  nothing is a live database. Upstream explicitly leaves backup to the operator
  and shows Borg/restic examples `[verified: docs/how-to/at-rest-encryption.md]`.
- A live copy is not *documented* as safe — the atomic per-note write makes it
  safe in practice, but the honest mark is `[inferred, not documented]`.
- Restore: lay the vault and `/data` back, start the target, provide the token.
  Not drilled on this fleet.
- The auth token (env or `ZENNOTES_AUTH_TOKEN_FILE`) is the one secret outside the
  vault; losing it costs a re-login, not data.

## Declaration sketch

```python
# Binary on dev, no docker (D20 untouched):
DEPLOYMENTS["zennotes"] = {
    "target": "dev.example.com", "shape": "process",
    "exposure": "internal", "supervision": "systemd",   # a unit, like storefront-app
}
ROUTES += [{"host": "notes.dev.example.com", "target": "dev.example.com",
            "deployment": "zennotes", "upstream": {"kind": "port", "value": 7878}}]
DATA["zennotes"] = {"persists_state": True,
                    "paths": ["/var/lib/zennotes/vault", "/var/lib/zennotes/data"]}
BACKUP["zennotes"] = {"captures": [
    {"path": "/var/lib/zennotes/vault", "kind": "files"},
    {"path": "/var/lib/zennotes/data", "kind": "files"},
]}
ENV_FILES["zennotes"] = [{"path": "/etc/zennotes/env", "mode": "600"}]
```

`dev` has no docker and the binary needs none; the unit mirrors the `storefront-app`
pattern (one unit, loopback bind, 644-free env at mode 600).

## Operability

- Health: **`GET /healthz` → `{"ok":true}`, no auth**, plus an unauthenticated
  `GET /api/version`; the image's own healthcheck runs the binary's `healthcheck`
  subcommand `[verified: README]`. Health means "answering", not "vault readable" —
  the pusher should also assert one note read.
- Auth: bearer token required on any non-loopback bind; browser gets a session
  cookie; the MCP surface has a **separate** token `[verified: README]`.
- Secrets: token and MCP token by path, mode 600, never in the repository.
- `drift.py`: one deployment, one route, two `files` captures, no new listener.

## Risks

- **Four advisories, all November 2026, all closed before the pin** `[verified:
  GitHub Security Advisories API, 2026-11-11]`:
  - `GHSA-m3q4-g4h3-wv35` — medium, 2026-11-05 — the target writes through symbolic
    links and does not mark them in listings; target **≤ 2.82.0**, patched **2.82.1**.
  - `GHSA-f33v-gwvr-3j4g` — medium, 2026-11-06 — **full vault read and write from any
    other port on the same loopback host**; target **≤ 2.83.0**, patched **2.83.1**.
  - `GHSA-896c-3jmh-p7h4` — low, 2026-11-06 — CSP `connect-src` lets an XSS
    exfiltrate to arbitrary hosts; target **≤ 2.83.0**, patched **2.83.1**.
  - `GHSA-7m22-wrp6-rr34` — medium, 2026-11-05 — desktop MCP path scopes bypassed
    through symlinks; client **2.80.0 – 2.82.0**, patched **2.83.0**, and the web
    bundle ships with each target release.
  No CVE IDs were assigned and none is withdrawn. **Pin 2.84.0**, which carries all
  four fixes, and keep the token mandatory: the loopback-port advisory is the exact
  failure the fleet's no-public-listener rule exists to prevent.
- **A 2–3 release-per-week cadence** is two upgrades a week if followed. Pin, then
  upgrade deliberately.
- **Single maintainer**, pre-1.0 product, self-hosted path "being brought into
  parity".
- **No migration from the retired `sheshbabu/zen`** — a different project under a
  similar name. The bookmark content that app held is a separate problem
  (`bookmarks-selection.md`).

## Alternatives

`selfh.st` lists it as `zennotes` (MIT, TypeScript, SSO `no`) at https://selfh.st/apps/zennotes.
Its `repository` field says `ZenNotes/zennotes` while the target repository is
`ZenNotes/znserver` — the project's own naming, not an error here. The products the directory
says it replaces: Evernote, Microsoft OneNote, Google Keep, Apple Notes, Bear, Roam Research,
Simplenote, Obsidian Sync, Craft. `[reported: selfh.st, 2026-11-20]`

Replaces-versus-competes matters: those are proprietary counterparts, so the self-hosted field
comes from the tag instead — **Memos, Joplin, AFFiNE, AppFlowy, Outline, Trilium Notes, SiYuan**.
None was evaluated further: the item asks for one person's notes in a vault he already owns, and
the alternatives in that list are either a target-first app with a database and an upgrade
surface, or an editor rather than the sync-and-serve half the item is missing.

## Open questions

1. Idle RAM of the binary on `dev` (the host has 4 GB and runs the prober).
2. Whether "share" can wait for parity, or the item needs a different stack for
   that half.
3. Do the note files carry front matter the client depends on, or is the vault
   portable to another Markdown stack without loss?

## Sources

- `github.com/ZenNotes/znserver` — README, LICENSE, route table, releases to
  v2.84.0, contributors, advisories; read 2026-11-11.
- `github.com/ZenNotes/zennotes` — README ("Current status"),
  `docs/how-to/secure-self-hosting.md`, `docs/explanation/security-model.md`,
  `docs/how-to/at-rest-encryption.md`.
- Docker Hub `adibhanna/zennotes` — tags, size, architectures.
- Research memo of 2026-11-07 (this file's predecessor).
