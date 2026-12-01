# Route B, and three external references

Task 1.4 of `openspec/changes/tools-dashboard/`, plus two reviews the owner named (1Panel,
`manihindrich/h6082`). Evidence tables, `[verified: …]` citations, Sources at the end. No
recommendation — that is the orchestrator's line.

## Route B — a standalone app

The route: a small Vite + React + Tailwind + shadcn + ReUI SPA that reads a
`console_data`-shaped document and is hosted on `home.example` (`design.md` D-2, D-4). The
question here is only what it takes to *serve* it and what the payload costs.

### How a new app is declared and hosted in this fleet

This repository has exactly **two hosting shapes**, and they are different kinds of thing
(D40, D42):

| Shape | Declared by | Deploy verb | Targeted at |
|---|---|---|---|
| **A deployment** (a project) | a `surface.DEPLOYMENTS` entry — `shape`, `exposure`, `supervision`, `unit`, `note`; a `surface.ROUTES` entry if public | `deploy/<file>.py` | projects on supervised boxes |
| **A tool** | `stacks/<slug>/compose.yaml` in the repo, a `surface.LAN_SERVICES` permit per published port, a `surface.FLEET_CAPTURES` entry if it holds state | `deploy/tools.py --limit home.example` | `home.example` |

`home.example` is the **tools box**: it has no `DEPLOYMENTS` entry and none is wanted — the
home runbook says a per-tool deployment entry "would make its state a capture obligation
and make this box supervised by accident (D40)". It also has **no reverse proxy today**
(runbook: "a reverse proxy | published ports are declared one at a time; the proxy becomes
cheap when a third tool lands"), so a new app is reached by a **published port plus a
`LAN_SERVICES` permit**, not by a `surface.ROUTES` entry. `ROUTES` is the Caddy reverse-proxy
surface for `edge` targets; it does not apply here.

Concretely, the mechanics of a new tool:

- **`deploy/tools.py`** walks every `stacks/<slug>/` with a `compose.yaml`, places it at
  `/srv/tools/<slug>/compose.yaml` mode 644, and runs `docker compose up -d
  --remove-orphans` (or `docker compose stop` when a `DORMANT` file sits beside it). Its own
  docstring is the rule: "A new tool is a directory and a `surface.LAN_SERVICES` permit —
  never a new deploy file." It never touches a bind mount, a volume or another stack, and it
  refuses a host without Docker or without `/srv/tools`.
- **`deploy/tools_host.py`** is the one-time host stage: it installs Docker CE from Docker's
  deb822 repository, sets `/etc/docker/daemon.json` to the `local` logging driver and
  `data-root: /srv/data/docker` (the data disk, asserted to be a real mount), creates
  `/srv/tools`, and verifies the daemon answers and reports back the declared driver and root.
- A **static** app would be a compose stack all the same — an `nginx`/`caddy` image serving
  the built bundle, one permit, a runbook. The repository's own terms: while not `operated` it
  is in the state "tools rot in" (`docs/runbooks/stacks.md` § Six states); a tool with no
  capture is "a decision to re-earn its data after a loss", which for a read-only panel is the
  right choice (nothing to capture — content is rebuilt from the repo; AGENTS.md budgets
  "content a rebuild recreates" out of captures).

There is a third, already-built shape that Route B collides with: the **console itself**.
`console_server.py` is a FastAPI app that serves the payload and the built SPA *from the
working tree* — default `127.0.0.1:8770`, run by hand (`uv run python console_server.py`), never
deployed to a target. It carries a loopback bind guard, a read-only middleware (any write
method under `/api/` answers `405`), and an `export` verb that writes `fleet.json`,
`status.json`, `nodes/<target>.json` and a copy of the built UI as one static directory. A
standalone tools app is therefore *another* instance of the thing the console already is.

### What it costs to keep alive

| Cost | Detail |
|---|---|
| A stack definition | `stacks/<slug>/compose.yaml`, pinned to a tag (never `latest`), `restart: unless-stopped` |
| A declaration | a `LAN_SERVICES` permit per port, with a `reason` naming what serves it; that reason is the only drift hook for a permit |
| A runbook | `docs/runbooks/<slug>.md`: how it is verified and how it comes back |
| A build | the SPA must be built somewhere (`cd ui && bun run build`) and the artifact shipped; the build is not captured |
| A platform to run it on | either a container on `home` (Docker, data disk, permit), or a static bundle served by something already running |
| Nobody watching | `home.example` is in `surface.NO_PUSHER` — no heartbeat, nothing pages if the box dies; no watcher notices upstream releases (`tools.md`, `home.md` § Wishlist) |

The cheapest form is a **static serve of an export**: `console_server.py export <dir>` already
produces the whole first paint plus per-node detail as files, so a bundle can be built on the
workstation and handed to a static host with no Python process at all. That bundle is stale the
moment it is written — which is why every payload carries its own `generated_at` and the
console prints the source's age.

### Can `console_data` be the payload?

**Reusable as vocabulary, not as a drop-in document.**

- `console_data.payload(snapshots=..., statuses=...)` is pure (it reads no file, opens no
  socket, asks no clock — `now` is passed in) and returns the whole first paint: `nodes`,
  `edges`, `freshness`, `declaration`, `statuses` (`console_data.py` module docstring and
  `payload`). That is the exact shape a standalone app would want to read.
- But the payload is **per target, and tools are invisible in it**. `console_data` reads
  `TARGETS`, `ROUTES`, `DEPLOYMENTS`, `DATA`, `BACKUP` and `FLEET_CAPTURES`; it never reads
  `LAN_SERVICES` or the `stacks/` directory. A tool is not a deployment (D40), so nothing in
  `nodes`/`detail` names a tool's image tag, its permit, or its lifecycle state. Reuse means
  copying the idiom — the `health` severity ladder (`ok < degraded < silent < contradicted`),
  `freshness`, `comparisons`/`drift.compare` — and writing a **new pure per-tool projection**,
  not calling an existing one.
- `console_server.py` is the reusable *transport*: it already turns `console_data` into JSON
  over HTTP with the loopback guard, the read-only refusal and the SPA fallback. A Route B
  endpoint is that file with a different projection.

### Could the panel simply read the committed `snapshots/*.json`?

**Partly — it gets the observed half and none of the declared half.**

`snapshots/home.example.json` (committed, refreshed by `observe.py`) already carries:

| In the snapshot | Field |
|---|---|
| what runs + on which port | `docker: [{name, ports}]` (from `docker ps --format '{{.Names}}|{{.Ports}}'`) |
| every listener | `listeners: [{address, port, protocol}]` |
| what the capture scope rendered | `rendered_scope.captures` (path, kind, stop) |
| capture record + age | `backup` (`last_success`, `scheduled`, `check`) |
| host disk | `disk_used_percent` (that is `/`, not per stack) |
| secret-file modes | `env_files` |

What it does **not** carry is the declaration: which tools exist at all, their **declared image
tag**, the `LAN_SERVICES` permits, the `FLEET_CAPTURES` declarations, and the lifecycle state
(`installed`/`operated`/`dormant`, the `DORMANT` file). "Declared versus observed" — the point
of the panel (`design.md` D-3.2) — cannot be drawn from the snapshot alone; it needs
`surface.py`, i.e. Python, or a generated artifact that already joined the two.

Two further traps in a snapshot-only panel:

- **`docker ps` lists only running containers.** The dormant `books-rag` is absent from
  `home.example.json`'s `docker` array entirely — a snapshot-only view would silently omit the
  parked tool, which is exactly the "visible in a file and invisible at a glance" failure the
  change exists to fix (`proposal.md` § Why).
- **A snapshot is a moment.** `observe.py` is the only writer and the console treats a
  snapshot older than 24 h as stale (`SNAPSHOT_STALE_SECONDS`); a panel that renders committed
  files as "now" teaches the operator to trust stale numbers (`console_data.py` module
  docstring; `features.md` § Freshness on every panel).

And disk/memory per stack are in neither the snapshot nor the declaration: `observe.py` records
only one host-level `disk_used_percent` (`df -P /`), and `docker_summary` asks only for names
and ports. That gap is task 1.5's.

## 1Panel — feature suggestions only

`1panel.pro` / `1Panel-dev/1Panel`. **Not an implementation** for this fleet: its install shape
(`curl | bash` as root, its own firewall/WAF, its own app store that installs services) is the
opposite of a surface declared in `surface.py`, and its whole value is owning the host — the
same objection `../console/nixopus.md` raises. Read it for **what its panels put on screen**,
then ask which of those fit a read-only tools dashboard.

| 1Panel panel | What it shows | Fit for a read-only tools dashboard |
|---|---|---|
| **Dashboard / host** | counts of websites, databases, cron jobs, applications; CPU, memory, load and disk with hover detail (CPU type, cores, logical cores; mount point, type, filesystem, used); hostname, OS, kernel, arch, local IP, uptime `[ver](https://www.ithub.directory/self-hosting-platforms/1panel)`; GPU status added in 2.5.0 | **Steal the field list and the hover-detail pattern.** The fleet collects `os`, `kernel`, `arch`, `disk_used_percent` today; memory, CPU model/cores and uptime are three cheap new facts (the same three `nixopus.md` names). Disk shown as used/total with percent is the exact shape a 60 GB budget wants. |
| **Containers list** | per container: state, **CPU % and memory %**, IP, published ports; also shows containers created outside the panel; image-update indicators; batch actions `[ver](https://deepwiki.com/1Panel-dev/1Panel/8.1-container-management)` | **Steal the columns.** Per-container CPU/mem/port/status is the row the fleet's per-tool table wants. The **image-update indicator** is the fleet's "declared tag vs running container" idea expressed as an affordance. "Shows containers it did not create" is the panel's version of declared-vs-observed — worth naming, though the fleet's version is stronger (it refuses to run, not just warns). **Leave the batch start/stop/upgrade buttons.** |
| **Container detail drawer** | inspect (full config), **stats** (memory, CPU, disk I/O, network, adjustable refresh), **logs** (last day / 4 h / 1 h / 10 min, follow, download), console `[ver](https://1panel.pro/docs/v2/user_manual/containers/container/)`; stats computed from Docker's deltas (CPU %, memory minus cache, block I/O, network RX/TX) `[ver](https://deepwiki.com/1Panel-dev/1Panel/8.1-container-management)` | **Steal the detail-drawer precedent** (click a row → everything in one panel) and the **metric set** (memory and CPU are the two the fleet lacks; disk I/O and network are nice-to-have). **Skip logs and console:** D22 keeps command output streamed and never stored, and a read-only panel has no shell. The drawer's console is *replaced* by the runbook link the fleet already has. |
| **App store / installed apps** | a store of 165+ apps installable as containers; the installed list shows versions and offers start/stop/restart/upgrade; category filters `[ver](https://www.ithub.directory/self-hosting-platforms/1panel)` | **Steal the "installed applications" row shape** — name, version, state — which is the fleet's per-tool row with its declared tag. **Skip one-click install entirely:** it is a second declaration (installed by the panel, not reviewed in git), the objection `nixopus.md` already records against its extension catalog. |
| **Logs** | operation logs (quick commands, hosts, port rules, cron executions), login logs, system logs, SSH logins, website logs `[ver](https://www.youtube.com/watch?v=kd1JTIKym30)` | **Steal the audit taxonomy, not the log lake.** "A port rule changed", "a cron job ran" are the fleet's drift findings and its `tasks.py` record; D22 forbids a stored log lake. A read-only panel shows findings, not logs. |
| **Terminals / quick commands / firewall / WAF / one-click backup** | interactive control, command aliases, firewall, tamper protection, backup | **Out.** Read-only (D-3.4: no buttons that stop, start or deploy); firewall is D37 (a `local` box owes honesty, not defence); backup is `fleet-backup.timer`. |
| **Multi-node console, iOS app, IM alerts** | Pro/Ent tier | Out of scope — one operator, and the console already owns topology. |

The one idea 1Panel proves from the *market* rather than the docs: operators expect to see
**"an update exists"** and **per-app resource usage** at the list level, not behind a click.
Both are cheap and both are read-only.

## `github.com/manihindrich/h6082` — architecture and stack reference

The URL resolves (HTTP 200) `[verified: github.com/manihindrich/h6082, 2026-11-23]`. It is a
**GitHub mirror** of the canonical repository at `code.nolog.cz/hindrich/h6082` (stated in the
repo description and README).

### What it is

A self-hosted homepage / start page / homelab dashboard **written in markdown**. Every file in
`content/pages/*.md` is a tab; `#` starts a column, `##` a framed card, `###` a subheading, and
everything else is ordinary markdown. Positioned explicitly as "a lightweight alternative to
Homepage, Homer, Dashy, Heimdall, Homarr and Flame — no database, no YAML sprawl, no JS
framework" `[verified: github.com/manihindrich/h6082 README, 2026-11-23]`. Live widgets sit
inside the markdown: HTTP/TCP **status dots** on links, **RSS/Atom** feeds, **server stats**
(CPU, RAM, temperature, disks), tickable **tasks** and **notes**. It ships a built-in web
editor with live preview, autosave, conflict detection and full version history, a trash, 32
themes in dark/light pairs, and English/Czech UI. Licence **GPL-3.0-or-later** (bundled
dependencies under their own licences: JetBrains Mono OFL, Python-Markdown BSD-3,
PyMdown MIT, Pygments BSD-2, defusedxml PSF) `[verified: …/blob/master/LICENSE + README, 2026-11-23]`.

### Stack and structure

| Layer | Fact |
|---|---|
| Server | `app/server.py` — **one Python file, 6,568 lines / ~338 KB**, on the **standard library** `http.server.ThreadingHTTPServer` |
| Dependencies | `markdown`, `pymdown-extensions`, `pygments`, `defusedxml` — no web framework, no build step for content |
| Config | `content/config.toml` parsed with stdlib `tomllib`; defaults in code, missing keys take defaults, unknown keys warn, a syntax error keeps the last good config |
| Static | `app/static/style.css`; JetBrains Mono bundled, fetched at build with **sha256 `--checksum`** |
| Content vs code | `app/defaults/` ships in the image (system pages, demo, config, media); `content/` is the user's only — "an update replaces the application and nothing else" |
| Container | `python:3.12-alpine`; `USER app`; compose runs `read_only: true`, `cap_drop: ALL`, `no-new-privileges`, `mem_limit: 256m`, `pids_limit: 64`, tmpfs `/tmp`, publishes **127.0.0.1 only** by default |
| Security | password-protected writes (HTTP Basic, constant-time compare, delay after a wrong attempt), **strict CSP with per-response nonces** (scripts in markdown never run), Host/Origin allowlist against DNS rebinding (421 otherwise), outgoing requests only to targets written in the md, feeds parsed with `defusedxml` |
| Live reload | file changes reloaded on the fly; open pages refresh over **SSE** (`/events`, bounded to 32 concurrent) |
| Modes | `H6082_READONLY=1` → every write `403`, content from the image, no volume; `H6082_DEMO=1` → read-only server, edits kept in the visitor's browser |

(All of the above `[verified: raw `app/server.py`, `Dockerfile`, `docker-compose.yml`,
`.env.example`, `app/defaults/config.toml` on master, 2026-11-23]`.)

### What its architectural choices could teach this repository

1. **Files as the single source of truth, rendered — never hand-maintained.** h6082 is the
   strongest external precedent for the fleet's own thesis: the page is a folder of markdown
   you grep, diff and keep in git; save the file and the page rebuilds. The fleet's analogue is
   rendering the panel from `surface.py` rather than maintaining a second config — the exact
   hinge `design.md` D-2 makes for Route C. h6082 renders markdown; the fleet would render the
   declaration.
2. **A thin server, interest in the renderer.** "Serve one document" here is a stdlib
   `ThreadingHTTPServer` with no framework and no asset pipeline. The fleet already has FastAPI
   in `console_server.py`, so the lesson is not "drop the framework" but "keep the server thin
   and the projection pure" — which is already the `console_data` / `console_server` split.
3. **Update-safe separation of app and data.** Built-in content lives in the image, user
   content in `content/`; an update replaces the app and touches no data. The fleet's analogue
   is generated artifacts (the Caddyfile, the backup scope, a built bundle) versus the
   declaration and the tools' state.
4. **Hardened-container defaults as a baseline.** Read-only rootfs, `cap_drop: ALL`,
   `no-new-privileges`, memory/pids limits, pinned deps and checksum-verified fonts. The
   fleet's own compose files (`stacks/oldzen`, `stacks/anythingllm`, `stacks/books-rag`) are
   noticeably lighter than this, so it is an upgrade reference for whatever Route B or C runs.
5. **Read-only as a first-class mode, not a fork.** `H6082_READONLY=1` turns the whole app
   into a page nobody can change, with the public page served from the image and no volume.
   That is a working precedent for the panel's D-3.4 "read-only" requirement being a flag on
   the same build.
6. **SSE live reload from watched files.** The page refreshes itself when a `.md` or config
   changes — a pattern for "the panel updates when a new snapshot is committed" without polling.

**Limits, stated plainly.** A 6,568-line single file is the opposite of this repository's
"small composable modules, pure functions, tested offline" style (`console_data.py` docstring);
the fleet would not copy the monolith. It is a **dashboard**, not a declaration/drift system —
it has no declared-versus-observed concept, which is the screen this fleet's console alone has
(`nixopus.md`: "the one screen no product on the market has"). And it is **GPL-3.0**: fine to
read as an architecture reference; not to be vendored without accepting copyleft.

## Sources

- `github.com/manihindrich/h6082` — README, `LICENSE`, tree; raw `app/server.py`,
  `Dockerfile`, `docker-compose.yml`, `.env.example`, `app/defaults/config.toml` —
  `[verified: 2026-11-23]`. Mirror of `code.nolog.cz/hindrich/h6082`.
- `1panel.pro` — landing page and `1panel.pro/docs/v2/` (overview, `user_manual/containers/`),
  `[verified: 2026-11-23]`.
- `github.com/1Panel-dev/1Panel` README (features, OSS/Pro/Ent tiers, GPL-3.0)
  `[verified: 2026-11-23]`; `1Panel-dev/docs` tree `[verified: 2026-11-23]`.
- `deepwiki.com/1Panel-dev/1Panel/8.1-container-management` — container stats, status
  overview, log streaming, resource limits `[verified: 2026-11-23]`.
- `ithub.directory/self-hosting-platforms/1panel` — dashboard/host capability summary
  `[verified: 2026-11-23]`.
- `youtube.com/watch?v=kd1JTIKym30` — walkthrough of the dashboard, app store, container
  list and logs panels `[verified: 2026-11-23]`.
- Repository files read for Route B: `surface.py` (`TARGETS`, `LAN_SERVICES`, `ROUTES`,
  `DEPLOYMENTS`, `FLEET_CAPTURES`), `console_data.py`, `console_server.py`, `observe.py`,
  `deploy/tools.py`, `deploy/tools_host.py`, `docs/runbooks/stacks.md`,
  `docs/runbooks/home.md`, `stacks/*/compose.yaml`, `snapshots/home.example.json`,
  `docs/research/console/features.md`, `docs/research/console/nixopus.md`,
  `openspec/changes/tools-dashboard/{proposal,design,tasks}.md` — read 2026-11-23.
