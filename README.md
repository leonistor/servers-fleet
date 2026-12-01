# A fleet control plane where the repository is the guardrail

**This is a replica.** The fleet it declares is invented — six targets, eleven hostnames,
one paying customer named `storefront` — and every observation in `snapshots/` is generated.
The real deployment this method was written for is private and is not published anywhere.
What is real is the code, the twenty specifications and the tests: clone it and it runs.

It exists because a fleet is easy to operate and hard to keep honest. A host is declared,
a route is served, a backup is scheduled — and the interesting question is never "is it up"
but "is it still what we said it was". This repository answers that question three ways: a
declaration that is the only place a fact lives, an auditor that reports every disagreement
and resolves none, and a recovery story that is a rebuild rather than a rollback.

![The fleet console: six targets, drift-first colouring, freshness on every panel, and the
route and heartbeat ledgers below](docs/images/console.png)

*Served by the console in this repository, from the fixture fleet in `snapshots/`. Nothing
in that image is a real host.*

## The three rules

1. **The repository is the guardrail.** Only a reviewed deploy file executes. There is no
   daemon that repairs the world, no webhook that deploys on push, no agent holding write
   access to a host.
2. **Approval is a mechanism, not a mood.** On the target declared `customer`, a plan is
   produced first and execution waits for explicit words. A reaction is not approval, and
   approval does not carry over to the next plan.
3. **Recovery is a rebuild.** No rollback ceremony: the declaration, the deploy files and
   the captured data are what a lost target is reconstructed from.

## What it does

| Capability | Where |
|---|---|
| **Declare the surface** — targets, routes, deployments, data, captures, secrets by name | `surface.py` |
| **Observe read-only** — files, listeners, units, packages, firewall, backup record, security advisories | `observe.py` → `snapshots/` |
| **Audit the difference** — eight drift categories, reported and never resolved | `drift.py` |
| **Render the edge** — one Caddyfile per target from the declared routes | `caddyfile.py` |
| **Render the capture scope** — what each target backs up, from the same declaration | `backup_scope.py` |
| **Probe every route** — an HTTP assertion per hostname, a pusher per target, a watchdog | `monitor_config.py` |
| **Watch the screen** — a read-only console and dashboard over the declaration and the observations | `console_server.py`, `ui/`, `dashboard/` |
| **Onboard a project** — its own `fleet.toml` becomes a declaration, a deploy scaffold and a runbook | `onboard.py` |

### The eight drift categories

The taxonomy is the most portable idea here. Each is a *finding*, never a fix:

| Category | It means |
|---|---|
| `undeclared` | a hostname is served that the declaration does not name |
| `missing` | the declaration names something the target does not show |
| `exposed` | something listens outside loopback that is not the edge, a firewall is not default-deny, or a secret file's mode moved |
| `stale` | the snapshot, the capture, the check or the drill is older than its limit |
| `unbacked` | a deployment persists state and declares no data path |
| `unrendered` | a declared capture is absent from the target's rendered scope |
| `security` | an advisory the target's own watch reports as actionable |
| `unreachable` | the target could not be observed; no other category is reported |

A console that colours a node green because a ping answered is worse than a red one: it
teaches the operator to trust a number that says nothing about whether the target is still
what the repository claims. Here drift comes first, the heartbeat second and the probe third.

## Run it in thirty seconds

```
uv sync
uv run python surface.py          # six targets, eleven hostnames, six deployments
uv run python drift.py            # exactly three findings, each one intended
uv run python console_server.py   # http://127.0.0.1:8770
```

The console's interface is a build, not a source tree:

```
cd ui && bun install && bun run build
```

`console_server.py --no-prober` is the flag this replica uses: there is no prober here, so
the payload says `not configured` rather than reporting an absent host as an alarm.

The suite:

```
uv run python -m unittest discover tests
```

## What is in the box

```
surface.py        the declared surface — the only place a fleet fact lives
observe.py        read-only observation -> snapshots/
drift.py          the eight categories above
deploy/           the deploy files a plan runs with --dry
openspec/specs/   twenty capabilities, as requirements
ui/               the console: topology, subjects, drift-first colour, freshness
dashboard/        the per-subject view: disk, memory, image tag, cost
docs/             patterns, research memos, and the runbooks an agent may not perform
```

## What it does not do

Stated because a repository that lists its gaps is more useful than one that does not:

- **No zero-downtime cutover.** A deploy restarts a unit; the route is unavailable while it
  does. A readiness-gated blue-green cutover was designed and declined: one website, and the
  restart blip costs less than a two-phase deploy.
- **No per-route traffic.** Availability is probed; latency and error rate are not measured.
- **No agent door.** The console's HTTP API is read-only and loopback-bound; an MCP
  projection is designed (`docs/research/console/agent-integration.md`) and not built.
- **No hosted demo.** This repository runs on a workstation; nothing here is deployed.

## Licence

AGPL-3.0. The replica is offered whole; the private fleet it was derived from is not
distributed.
