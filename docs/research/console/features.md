# Features

## The five asked for

| # | Feature | Data already available | Real work |
|---|---|---|---|
| F1 | Diagram of VPSes + local target as nodes | `TARGETS`, `ROUTES`, `DEPLOYMENTS` | layout and edges: target → route → deployment; "customer vs internal vs scratch" must be visually unambiguous |
| F2 | Click a node → target info | the whole snapshot | a detail layout that does not become a JSON dump; declared-vs-observed side by side |
| F3 | Basic monitoring info/status | gatus statuses + `backup` block + drift | one status vocabulary across three sources, with the meaning of each |
| F4 | Events: backups, alerts, future actions | `task_event`, gatus history, `openspec` tasks | **landed 2026-11-23** as `openspec/changes/console-event-log/`: `var/console.db` holds transitions (`drift.appeared`/`cleared`, `target.unreachable`/`reachable`, `backup.failed`/`recovered`, `check.failed`/`recovered`) with the task store mirrored read-only, served by `GET /api/events` with a coverage block and `GET /api/schedule`; the dashboard's Logs view draws it |
| F5 | Agent integration | `skill/SKILL.md` contract | one API, an MCP projection, and a write path that keeps the audit (`./agent-integration.md`) |

## Essential additions I would argue for

**1. Drift as the node's colour, not uptime.**
`drift.py` already answers "declared but not deployed", "exposed", "stale",
"unbacked". A green node that is 50 hours behind on backups is worse than a red
one, and no product on the market knows the difference. The node's health should
be: drift findings first, heartbeat second, ping third.

**2. Freshness on every panel.**
Each figure must carry its `collected_at`. Today's committed snapshots are 48
hours old; a console that silently renders them as "now" teaches the operator to
trust stale data. A per-panel age and a global "data as of …" is the cheapest
honesty this project can buy.

**3. Backups as a dead-man's switch, shown.**
Per node: last successful capture, last scheduled window, last repository check,
last drill, next expected window. The existing design already treats *absence* as
the signal (D10/M6) — the console must show the absence, not the last success.

**4. Planned vs actual, per node.**
Declared deployment vs observed unit; declared route vs `served_hosts`; declared
capture path vs observed paths; pending reboot; N upgradable packages. That is
exactly `drift.py` plus the snapshot, and it is the screen that answers "is this
target what the repository says it is".

**5. An action runner that plans first.**
`tasks.py run -- pyinfra … --dry --json` is already the primitive. The console
should offer *plan* for every node and only *execute* from a reviewed plan, with
the risk table from `skill/SKILL.md` enforced: `staging.example` free, internal targets
canary-first, the customer target requires approval **in words**. If the console
cannot enforce that, it should not offer writes at all.

**6. One event log, two readers.**
The same feed the operator sees in the browser should be what an agent reads over
MCP. Otherwise "what did it do last night" has two answers.

**7. Certificate and DNS states, because they expire.**
gatus already asserts a 168-hour certificate lifetime per hostname, and DNS is
manual by policy (D7). The console should surface "cert expires in N days" and,
for manual steps, the runbook link rather than a button that cannot work.

**8. Deep links to everything.**
`#/node/dev.example.com`, `#/event/abc123`. A pointer an agent and a human can
both follow is worth more than a prettier chart.

**9. Keyboard-first navigation.**
Four nodes and a feed; `j/k` and `/` cost little and are the difference between a
dashboard you check and one you avoid.

## Deliberately out of scope

- **Time-series metrics and history charts** — nothing in this repo consumes
  history, and gatus's memory store is not one. Revisit only if a decision needs
  it.
- **Alerting UI** — gatus owns alerts; a second place to configure thresholds is a
  second truth.
- **A public status page** — deferred by D10, and the prober's UI stays private.
- **Editing the declaration from the browser** — `surface.py` is reviewed in git;
  a form that edits it would bypass review and drift's baseline.
- **Multi-user auth / RBAC** — one operator, four targets.
- **A TUI as first-class** — the wishlist item is mostly satisfied by
  `tasks_view.py` today; the web console is the new surface. If a TUI returns, it
  should read the same API rather than grow its own queries.

## Thing to resist

The temptation is a generic "infra dashboard" with plugins, providers and a
config language. This fleet's whole thesis is that the declaration is small,
reviewed and boring. A console that becomes a second declaration has failed, no
matter how good the diagram looks.
