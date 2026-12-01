# The fleet console

A read-only projection of the declared fleet: the four targets as a topology, each
node's state, the prober's statuses, and the age of everything on screen. It exists
because the answers were spread across `surface.py`, `snapshots/`, `drift.py` and
the prober, and reading them meant running four commands and holding the result in
your head.

It is **not** a control plane. It starts nothing and changes nothing on a target; `tasks.py run
-- …` and the reviewed `deploy/*.py` files remain the only ways an action happens, and the customer
target still needs approval in words. It keeps **one store of its own**, locally, for the event feed
below — `var/console.db`, the only thing the console writes, and it is not a target.

## Running it

```
uv run python console_server.py                     # http://127.0.0.1:8770
uv run python console_server.py --port 8790         # a different port
uv run python console_server.py --api-only          # JSON only, no interface build
```

The interface is a build, not a source tree — build it once after a change to `ui/`:

```
cd ui && bun install && bun run build               # writes ui/dist
```

Without a build the service refuses to start rather than serving an empty page;
`--api-only` is the escape hatch for scripts and tests.

### Why it refuses a public address

`--host` defaults to `127.0.0.1`, and anything non-loopback exits 2 with the
exposure rule unless `--allow-exposed` is passed. That flag is not a convenience:
hosting the console anywhere but the workstation is a declared change to the
surface (a route handle, app-level auth because `caddyfile.py` cannot express
`basic_auth`, and a unit), not a bind address. D31 records the decision —
workstation first, `dev` later.

## Reading a node

The ring and the word come from **drift first, heartbeat second, probe third**:

| State | Read it as | Where it comes from |
|---|---|---|
| `contradicted` | the observation disagrees with the declaration | drift `undeclared`, `missing`, `exposed`, `unbacked` |
| `silent` | something that should have reported did not | a missed capture, a heartbeat past its interval or never seen, a failed probe, no snapshot |
| `degraded` | declared and observed, but with a clock on it | pending reboot, upgradable packages, disk ≥ 85 %, an actionable security finding |
| `ok` | nothing to say | — |

A green node means the declaration, the observation and the reporting all agree.
It does **not** mean "ping succeeded": a target can answer every probe and still be
`contradicted`, which is the case no off-the-shelf dashboard expresses.

**`contradicted` is not a button.** Every finding it shows is a decision:
correct the deployment, or change the declaration. `drift.py` reports and never
resolves, and the console inherits that on purpose.

### The external nodes

`internet` and `repository` are drawn so the edges mean something — routes leave
the internet, captures arrive at the repository. They are not clickable and
`/api/nodes/internet` is a 404 by design: there is nothing to observe.

## The age is on every panel, and that is the point

Each payload carries `generated_at`, and each source carries an age:

| Source | Stale after | What to do |
|---|---|---|
| `snapshots/` | 24 h | `uv run python observe.py` — the console never refreshes itself, because a button that SSHes four targets is an action |
| prober statuses | per request | the source is `fresh` or `unreadable`; a single probe older than 10 min means the prober stalled |
| backup ages | 36 h | the drift limit, imported rather than restated |

The banner is not dismissible. A console that shows a two-day-old observation as
"now" teaches you to trust stale numbers, which is the failure the 2026-11-07 audit
was about.

### The backup block

`last success` alone is a lie of omission, so the node also shows the last
scheduled window, the last repository check and the last drill, each with its age.
An absent heartbeat is rendered as "never arrived" — that is the dead-man's switch
D10 and M6 are built on.

## When a source is unreadable

| What you see | What it means | Check |
|---|---|---|
| `statuses: unreadable` with a reason | the service could not reach the prober | `ssh dev.example.com curl -s localhost:8080/api/v1/endpoints/statuses` |
| a target with no snapshot, `silent` | `snapshots/<target>.json` is missing or unparseable | `uv run python observe.py <target>` |
| `declaration.commit: null` | not a git working tree | expected from an exported bundle |
| the page shows `MOCK DATA` | `/api/fleet` was unreachable and the page fell back to the committed fixture | check that the service is running |

The console serves what it read; it never fills a gap with a default.

## The three tiers, and how to tell them apart

| The chip says | What you are looking at |
|---|---|
| `LIVE` | the service answered `/api/fleet` |
| `EXPORTED BUNDLE · generated <stamp> · <age> old` | a static copy from `export`; the banner says it does not update |
| `MOCK DATA` | the committed sample in `ui/public/mock/`, used when nothing answers |

A `DECLARATION INVALID` banner means `surface.py` failed `--validate`; the message
is the first fault, the same one the CLI prints. It is carried inside the fleet
payload, so an exported bundle says it too.

## What is in an exported bundle

```
fleet.json              the first paint, with declaration, freshness and nodes
status.json             the prober's half, for scripts
nodes/<target>.json     the detail panel's payload, one per declared target
index.html, assets/     the built interface
```

No `meta.json`: the declaration's soundness travels in `fleet.json`, so a copy cannot
be silent about a broken declaration. `status.json` is for scripts — the interface
reads statuses from `fleet.json`, and two paths to the same fact is how they start
disagreeing.

## The event store

The console was a projection of the present: it could say what is true now and nothing
about what changed. `var/console.db` is the one thing it keeps — a local, git-ignored
SQLite file (`SERVERS_CONSOLE_DB` overrides the path) with two tables: `state`, the
fingerprint of what the console last believed, and `event`, every transition since.

**What it records** is transitions, not snapshots:

| kind | when |
|---|---|
| `drift.appeared` / `drift.cleared` | a drift finding came or went, named by its subject |
| `target.unreachable` / `target.reachable` | the observation's `last_attempt` flipped |
| `backup.failed` / `backup.recovered` | the capture record flipped |
| `check.failed` / `check.recovered` | a prober endpoint's latest result flipped |
| the task store's own kinds | mirrored read-only, with the task's timestamp and `source: tasks` |

A **computed** event carries the console's clock and means the console worked the change
out; a **mirrored** one keeps the clock of the source that wrote it and names that source.
A refresh that finds the same state twice writes nothing, so the store stays small and every
row means something changed.

**What it does not record**, and will not: anything about a target it did not read (a target
whose snapshot could not be read is named in the coverage's `partial` list instead of being
read as "everything cleared"), the declaration, a capture, or a snapshot of the world. The
task store is opened read-only and never written.

**Retention is 90 days**, applied on write. The feed's `coverage` block says where it begins
(`since`), when it last refreshed, how many ticks it covers, and which sources the last tick
could not read — because an empty feed with a fresh refresh and an empty feed whose last
refresh is an hour old are different facts, and the interface draws them differently.

**The tick is the service's, not a request's.** One refresh at startup and every 60 seconds,
single worker. `GET /api/events` and `GET /api/schedule` read what the store holds; neither
triggers a refresh, so a page refresh cannot change what the fleet is.

**Deleting it** (`rm var/console.db`) loses every transition and the coverage window, and
nothing else — the next tick takes the current conditions as its first belief, so anything
already wrong re-announces itself once as `appeared`, and a thing that was already broken
cannot be seen to have cleared. The cost is precedent, not correctness.

## The exported bundle

```
uv run python console_server.py export var/fleet-console
```

Writes `fleet.json`, `status.json`, `events.json`, `schedule.json`,
`nodes/<target>.json` for every declared target
and the built interface as one directory, which `static_site.py` can install like
any other static deployment. The detail panel therefore works offline too. It is
the console minus the loopback, so it is **stale the moment it is written** — every
payload carries the `generated_at` it was served with, and the page says so. Useful
for reading from a phone or attaching to a ticket; not a monitoring surface.

One limitation worth knowing: exporting into a directory that already holds a
`nodes/<target>.json` for a target since removed from the declaration leaves that
file behind — `export` only ever writes, never deletes, because a verb that removes
files from a directory it did not create this run is a bigger decision than a
static bundle deserves. Export somewhere empty when the fleet changes shape.

## What it deliberately does not do

- No writes to a target, no action runner, no refresh button: actions stay in
  `tasks.py` and the deploy files, under the risk rules. The one local file it
  writes is its own event store.
- No metric history: nothing in this repository consumes a time series, and the
  prober's store is not one. The feed is transitions — a finding appeared, a
  capture recovered — not a series, and it does not replace one.
- No alert configuration: gatus owns that, and a second place to set thresholds is
  a second truth. The schedule panel *reads* `drift.py`'s thresholds rather than
  declaring its own, for the same reason.
- No public status page (D10), no editing of `surface.py` from the browser.

The action runner and the MCP surface are separate changes; the API already reserves
`/api/actions` so it can be added without reshaping what exists. The event feed is no
longer one of them — it landed as `console-event-log` (see "The event store" above).
