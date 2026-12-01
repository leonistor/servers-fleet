# Route C — the containers

Task 1.2 of `openspec/changes/tools-dashboard/`. Route C is a self-hosted
dashboard **container** on `home.example` (Debian 13, x86_64) — `Homepage`,
`Glance`, `Dashy` or `Homarr` — rendering a LAN "tools dashboard" from a config
file the fleet would generate from `surface.py`. Design D-2 states the hinge:
with a ~40-line generator the config is a projection of the declaration; without
one it is a second source of truth that lies the first time a permit changes.

This file records what each candidate is and can do, judged against
`docs/research/stacks/CHECKLIST.md`. It is evidence only — **no recommendation**;
the pick is task 2.2, a numbered decision in `docs/BRIEF.md`. Research 2026-11-23;
nothing is installed and no route is picked.

The bar the panel must clear is design **D-3**: one row per tool; **disagreements
first** (an `unrendered` capture, an undeclared listener, an offline container is
the reason the page exists, ranked above `ok`); nothing asserted that is not
observed; read-only.

## The matrix

| | Homepage | Glance | Dashy | Homarr |
|---|---|---|---|---|
| Licence | GPL-3.0 | AGPL-3.0 | MIT | Apache-2.0 |
| Language | JavaScript/Next | Go | Vue | TypeScript/Next |
| Latest release | v2.8.0 (2026-11-11) | v0.8.8 (2026-11-07) | 4.10.0 (2026-11-22) | v2.14.0 (2026-11-20) |
| amd64 image | `ghcr.io/gethomepage/homepage` | `glanceapp/glance` | `lissy93/dashy` | `ghcr.io/homarr-labs/homarr` |
| amd64 layer size | ~84 MB | ~10 MB | ~126 MB | ~209 MB |
| Config source | YAML files | YAML file (+`$include`) | YAML file | **database + UI** |
| Reads a generated file | **yes** | **yes** | **yes** | **no** |
| Container status, no extra service | yes (docker socket) | yes (docker socket) | **no** | yes (docker socket) |
| Arbitrary JSON, no code | yes (`customapi`) | **code** (Go template) | yes (`api-response`) | **code** (Custom Widget JSX) |
| Uptime probe, no history | yes (siteMonitor/ping) | yes (monitor) | yes (statusCheck/ping) | via integration only |
| Stateful | no (files) | no (file) | no (file) | **yes** (SQLite/Postgres + Redis) |
| Disagreement ≠ down | **no** | **no** | **no** | **no** |

All four pass the binary gates that this route can test at desk level — licence
acceptable, amd64 image published, and (except Homarr's database, which the fleet
already captures as `sqlite`) no state that the backup runner cannot take. The
column that decides this route is the seventh: **reads a generated file**.

## Homepage

`gethomepage.dev`; repo `github.com/gethomepage/homepage`.

**Licence and health.** GPL-3.0. 33,783 stars, 2,179 forks, **1 open issue**,
last push 2026-11-23; latest release **v2.8.0 (2026-11-11)**, with v2.4.0–v2.8.0
shipping through Sep–Nov 2026 — roughly monthly and actively maintained
`[verified: GitHub API, 2026-11-23]`.

**amd64 image.** `ghcr.io/gethomepage/homepage:latest`, an OCI index with
`linux/amd64` and `linux/arm64`; version tags (`v2.8.0`…) are published beside
`latest` and `nightly`. amd64 layer total at v2.8.0 ≈ **84 MB**
`[verified: ghcr registry manifest, 2026-11-23]`.

**What it shows with no custom code** `[verified: gethomepage.dev/configs, 2026-11-23]`:

- **Links / bookmarks** — groups, nested groups, icons, descriptions, link
  targets (`services.yaml`, `bookmarks.yaml`).
- **Container status and stats** — a service with `server:`/`container:` shows
  the container's state; clicking the status expands CPU, memory and network
  (`docker.yaml` + `/var/run/docker.sock`, or a socket-proxy; `showStats` per
  service).
- **Uptime / reachability** — `siteMonitor` (HTTP HEAD, falling back to GET;
  shows status and response time) and `ping` (ICMP). Both are per-item status
  indicators, **with no history**.
- **Arbitrary JSON** — the `customapi` widget fetches an endpoint and maps
  response fields via `mappings` (`field`, `label`, `format` of
  `text/number/percent/bytes/duration/date/relativeDate/size`), plus `remap`,
  `scale`, `prefix`, `suffix`, a `dynamic-list` mode for arrays, and a
  `refreshInterval`. This is the same shape Dashy copies.
- **Per-item field colouring** — the `highlight` block on a **native** widget
  tints a field `danger`/`warn`/`good` by numeric or string rules (regex,
  `equals`, `includes`…). **The `customapi` widget does not support highlighting
  in any display mode** — a deliberate documentation note.

**Reads a generated file?** Yes, and this is Homepage's most direct fit. All
config lives under `/app/config` as YAML (`services.yaml`, `widgets.yaml`,
`bookmarks.yaml`, `docker.yaml`, `settings.yaml`), each read server-side; the
docs' instruction after a change is to **refresh the page**, not restart the
container `[verified: docs/configs/settings.md and src/utils/config/config.js
@v2.8.0, 2026-11-23]`. A generator that writes those files is the documented
mechanism, not a workaround.

**How it renders a disagreement.** It cannot make one. Homepage has a status dot
(up/down/response time) and, only on native widget fields, `danger`/`warn`/`good`
tinting; there is no computed verdict and no severity ranking. A capture
"declared but not rendered" is not something Homepage derives — the generator
would have to bake the words into a service name or description and there is no
per-row colour rule for a plain service. The one conditional-colouring path is
excluded exactly where arbitrary data lands, because `customapi` cannot be
highlighted. **Homepage can display a disagreement as text, never as a state
distinct from "down".**

**Stateful?** No database. Runtime state is the `/app/config` files (plus an
optional icons directory). Capturable as `files`.

> Listed as `homepage` at https://selfh.st/apps/homepage — **GPL-3.0**, JavaScript,
> SSO `yes`, "Customizable homepage with service integrations", tag **Dashboard**,
> no proprietary counterparts `[reported: selfh.st, 2026-11-23]`.

## Glance

`github.com/glanceapp/glance`; the site is the repository (no separate docs host).

**Licence and health.** AGPL-3.0. 38,350 stars, 1,531 forks, **325 open issues**,
last push 2026-11-07; latest release **v0.8.8 (2026-11-07)**. The cadence is
slower and more irregular than the others — v0.8.4 (2025-06-10), v0.8.5
(2026-05-30), v0.8.6 (2026-09-03), v0.8.7 (2026-10-15), v0.8.8 (2026-11-07) —
`[verified: GitHub API, 2026-11-23]`.

**amd64 image.** `glanceapp/glance:latest`, an OCI index with `linux/amd64`,
`linux/arm64` and `linux/arm/v7`; version tags are also published per platform
(`v0.8.8-amd64`…). amd64 size ≈ **10 MB**, the smallest here
`[verified: Docker Hub tag API, 2026-11-23]`.

**What it shows with no custom code** `[verified: glance docs/configuration.md
@v0.8.8, 2026-11-23]`:

- **Links / bookmarks** — a `bookmarks` widget.
- **Container status** — the `docker-containers` widget (needs
  `/var/run/docker.sock` or a proxied socket); per-container `glance.*` labels or
  a `containers:` block in `glance.yml`; parent/child grouping where **a down
  child propagates its state up to the parent**; `running-only`, `category`
  filters.
- **Uptime / reachability** — the `monitor` widget: a `GET` per site, `200` = OK,
  response time in ms, error text on hover, `alt-status-codes` for non-200
  successes. No history.
- **Host and arbitrary data** — a `server-stats` widget (host CPU/memory/disk/
  network) and a `custom-api` widget for any JSON endpoint.

**Reads a generated file?** Yes, and better than the others: `glance.yml` supports
an `$include` directive that can point at **relative or absolute paths**, is
allowed anywhere in the config, and **changes to included files trigger an
automatic reload** — so the fleet's generator can own exactly one included file
and leave the rest hand-written `[verified: docs/configuration.md @v0.8.8]`.

**How it renders a disagreement.** It cannot make one, and where custom data is
concerned the logic is pushed into template code. The `monitor` shows OK/ERROR;
`docker-containers` shows running/down and propagates child-down. The `custom-api`
widget renders a **Go HTML template** — the docs warn it "requires some basic
knowledge of programming, HTML, CSS, the Go template language" — so any
conditional emphasis (e.g. a `color-negative` class when a capture is unrendered)
is template code the generator would have to emit, not a first-class severity.
There is no ranking and no notion of contradiction. **Glance can express a
disagreement only by writing markup that computes it.**

**Stateful?** No database. State is the config file; caches are in memory and
"cleared on reload" `[verified: docs/configuration.md]`. Capturable as `files`.

> Listed as `glance` at https://selfh.st/apps/glance — **AGPL-3.0**, Go, SSO `no`,
> "Self-hosted dashboard for centralizing feeds", tags **Dashboard** and **Feed
> Reader**, and the directory files it as a replacement for Inoreader and Feedly
> — which is why a feeds-CDN framing sits oddly on a LAN tools page
> `[reported: selfh.st, 2026-11-23]`.

## Dashy

`dashy.to`; repo `github.com/lissy93/dashy`.

**Licence and health.** MIT. 27,055 stars, 1,968 forks, **15 open issues**, last
push 2026-11-22; latest release **4.10.0 (2026-11-22)**, releases 4.6.0–4.10.0
through Aug–Nov 2026 — monthly `[verified: GitHub API, 2026-11-23]`.

**amd64 image.** `lissy93/dashy` on Docker Hub, an OCI index with `linux/amd64`
and `linux/arm64`. Size ≈ **126 MB** — the docs' "recompile on config change"
model carries a Node/bundler toolchain in the image
`[verified: Docker Hub API and registry manifest, 2026-11-23]`.

**What it shows with no custom code** `[verified: dashy.to/docs, 2026-11-23]`:

- **Links / sections / items** — the core of `conf.yml`; multi-page dashboards via
  `pages[].path` (a local file **or a full URL**).
- **Uptime / reachability** — `statusCheck` (HTTP `GET` via Dashy's own
  `/status-check` endpoint; response time, code, error) and `pingCheck` (ICMP),
  global or per item, with colour-blind shape indicators.
- **Arbitrary JSON** — the `api-response` widget, explicitly "broadly compatible
  with Homepage's `customapi`", mapping response fields with the same format list;
  plus `data-feed`, `iframe`, `html-embed` and `prometheus-data` widgets.
- **Host resource widgets** — CPU/memory/disk/network widgets (from Dashy's own
  server or an external Glances).

**Reads a generated file?** Yes. `conf.yml` is a YAML file in `/user-data`,
mounted as a volume. The docs note that "after modifying your config, the app
needs to be recompiled, by running `yarn build` — this happens automatically if
you're using Docker", so a regenerated file is picked up by the container's
watcher without a manual restart `[verified: dashy.to/docs/configuring]`.

**How it renders a disagreement.** It cannot make one. The status indicator is a
per-item green/yellow/red/grey dot (or shape) for reachability; `api-response`
maps fields to formatted values with **no conditional colouring**, and a plain item
accepts only a fixed `color`. So a disagreement can appear as text or a colour the
generator hard-codes, but there is no engine that maps a value to a severity and
no ranking. **Dashy can display a disagreement as text, never as a state distinct
from "down".**

**Two gaps for this fleet.** Dashy has **no native Docker/container-status
widget** — its only container-aware widgets reach through Proxmox or Glances, so
"which stack is running" would need another service the other three do not
`[verified: dashy.to/docs/widgets]`. And a config change triggers a **rebuild**,
heavier than the other three's reload.

**Stateful?** No database. Config file plus browser `localStorage` (for UI
options and smart-sort counts). Capturable as `files`.

> Listed as `dashy` at https://selfh.st/apps/dashy — **MIT**, Vue, SSO `yes`,
> "Dashboard with status-checking and widgets", tag **Dashboard**, no proprietary
> counterparts `[reported: selfh.st, 2026-11-23]`.

## Homarr

`homarr.dev`; repo `github.com/homarr-labs/homarr`.

**Licence and health.** Apache-2.0. 5,426 stars, 371 forks, **119 open issues**,
last push 2026-11-23; latest release **v2.14.0 (2026-11-20)**, with a rapid v2.11
→ v2.14 cadence through Nov 2026 `[verified: GitHub API, 2026-11-23]`. The v2
rewrite is recent and metropolitan in scope (Assistant, MCP server, Workshop), so
the surface is the largest of the four.

**amd64 image.** `ghcr.io/homarr-labs/homarr:latest`, an OCI index with
`linux/amd64` and `linux/arm64`. amd64 layer total at v2.14.0 ≈ **209 MB**, by far
the largest `[verified: ghcr registry manifest, 2026-11-23]`.

**What it shows with no custom code** `[verified: homarr.dev/docs, 2026-11-23]`:

- **Links / boards** — apps and bookmarks on drag-and-drop boards.
- **Container status and stats** — a **Docker stats** widget (state, CPU, memory,
  per host), from a mounted socket or TCP endpoint; **admin-only**, and it carries
  **start / stop / restart / remove actions** and a log viewer.
- **Host resources** — System Resources and System Health widgets, but these need
  an **agent-integration** (Glances, Dash., OpenMediaVault, TrueNAS, Synology), not
  the Docker host alone.
- **Uptime** — no native probe; uptime/health comes through an integration
  (Uptime Kuma, gatus, Beszel, healthchecks…).
- **Arbitrary JSON** — the "Custom API" widget is a saved **Custom Widget
  definition with safe JSX** (API sources, queries, a JSX template). The docs call
  authoring one "Custom Widgets"; it is code, not mapping config.

**Reads a generated file?** No. Homarr has no YAML/JSON config file: boards live in
a **database**, edited through the UI by drag-and-drop
`[verified: homarr.dev/docs/management/boards, /docs/getting-started/installation/docker]`.
The closest thing to a file input is importing a **Custom Widget v2 JSON
definition** (which contains JSX) per widget, or a whole-database backup ZIP — not
a generated file that replaces configuration. A `surface.py` generator cannot
drive Homarr's layout the way it can the other three.

**How it renders a disagreement.** It cannot make one natively; the only place it
could exist is inside a Custom Widget's JSX (code). Threshold colours exist on
resource gauges (CPU/memory), which is closer to a severity than the others, but
still not a contradiction between two sources.

**Needs a database or stateful component?** Yes: **SQLite by default**
(`/appdata/db/db.sqlite`, set by `DB_URL`) or **PostgreSQL** (`DB_DRIVER`), plus a
**Redis** instance that "is running within the installation" by default
`[verified: homarr.dev/docs/advanced/environment-variables]`. A
`SECRET_ENCRYPTION_KEY` (64-hex) is mandatory or the container exits; it must be
kept unchanged across upgrades. Backups are a database export/restore ZIP through
the UI (Postgres needs native tools); **stopping the service before copying
`/appdata` is documented** `[verified: homarr.dev/docs/management/backup]`.

**Read-only?** No — the Docker widget can stop, restart and remove containers.
That is exactly the control path design D-3 #4 forbids on this panel.

> Listed as `homarr` at https://selfh.st/apps/homarr — **Apache-2.0**,
> TypeScript, SSO `yes`, "Customizable home page with integration support for
> Docker containers", tags **Dashboard** and ***arr**, no proprietary counterparts
> `[reported: selfh.st, 2026-11-23]`.

## The disagreement question, across all four

Design D-3 #2 is the reason the panel exists: an `unrendered` capture or an
undeclared listener is not grey text, it is the first thing on the page, ranked
above `ok` the way the console's health word ranks `contradicted`. **None of the
four containers has a first-class disagreement state.** Every one of them can show
a service as up/down (a status dot or a container state), and several can tint a
value, but none derives a verdict by comparing two sources:

- Homepage's conditional colouring (`danger`/`warn`/`good`) applies to native
  widget fields only and is **explicitly disabled on `customapi`**, the widget any
  generated arbitrary data would use.
- Glance and Homarr push the logic into a template (Go HTML / safe JSX) — code,
  which the route's premise says a generator should not have to write.
- Dashy has no conditional colouring at all beyond a fixed item `color` and the
  reachability dot.

So on all four, the generator can only encode a disagreement as **text** (e.g. a
row whose name reads "`staging` — capture declared, not rendered"), and on Homepage
and Glance it can additionally tint it if it routes the value through a supported
widget. "Disagreements first" — the ordering itself — is not available in any of
them and would have to be produced by the generator ordering its own rows. This is
a real bar the containers do not clear natively, and it should weigh in the pick.

## Not established

- Idle RAM and disk-at-rest per container: a **trial fact** per the CHECKLIST §2a.
  Only image sizes are desk-measurable, and only those are recorded here.
- Homepage's exact reload path is documented as a page refresh rather than a
  restart, and its config reader is server-side; a definitive "no process restart,
  ever" was not confirmed against a running container.
- Whether Homepage's `highlight` can be reached from a `customapi` value by any
  indirection — the docs say it cannot, and that is taken at face value.
- Homarr's bundled Redis: the docs say it "is running within the installation" by
  default but do not spell out the sidecar/process; the requirement itself (a
  running Redis) is documented.

## Sources

- GitHub API (repository and release metadata) for `gethomepage/homepage`,
  `glanceapp/glance`, `lissy93/dashy`, `homarr-labs/homarr`, read 2026-11-23.
- Registry manifests: `ghcr.io` (Homepage, Homarr) and Docker Hub (Glance, Dashy),
  read 2026-11-23; sizes are amd64 layer totals (Homepage, Homarr) or published
  full size (Glance, Dashy).
- Homepage docs: `gethomepage.dev/configs/services`, `/configs/docker`,
  `/widgets/services/customapi`, `/configs/settings`, and
  `src/utils/config/config.js` at tag `v2.8.0`.
- Glance docs: `docs/configuration.md` at tag `v0.8.8` (`$include`, monitor,
  docker-containers, custom-api).
- Dashy docs: `dashy.to/docs/configuring`, `/docs/status-indicators`,
  `/docs/widgets` (API Response and the absence of a Docker widget).
- Homarr docs: `homarr.dev/docs/getting-started/installation/docker`,
  `/docs/management/boards`, `/docs/management/backup`,
  `/docs/management/custom-widgets`, `/docs/widgets/docker-containers`,
  `/docs/widgets/system-resources`, `/docs/advanced/environment-variables`.
- selfh.st directory (`r2.selfh.st/directory/software.json` and
  `selfh.st/apps/<slug>`) for the quoted entries, fetched 2026-11-23.
