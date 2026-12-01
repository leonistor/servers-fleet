# Candidates

Each verdict answers the same five questions — uptime probing, TLS expiry, host
metrics, backup dead-man, public status page — plus the cost this repository
actually pays: how a config change ships.

Hosted services (healthchecks.io, Better Stack, UptimeRobot) are excluded by the
owner's 2026-11-08 decision: no dependency on an external provider yet. They are
kept below only so the exclusion is on record.

## Gatus

v5.38.0 (2026-10-28), Apache-2.0, 181 contributors but **one primary maintainer**
and 270 open issues. Static Go binary, ~6-20 MiB RSS at this scale.

Covers: uptime HTTP/TCP/ICMP/DNS/STARTTLS/gRPC; `[CERTIFICATE_EXPIRATION]` as a
per-endpoint condition; **push endpoints with interval heartbeats**; a public
status page out of the target; 40+ alert types (telegram, ntfy, email, custom
webhook). No host metrics beyond what a pusher sends; no cron-aware schedules
(heartbeat is an interval, not `02:26`); **no way to keep some endpoints private
while others are public** (PR #1328 open); no path-based routing.

Cost: **no release binaries and no Debian package.** `assets: []` on the v5.38.0
release, Debian ITP #1106537 has not landed, so the install paths are Docker
(closed on `dev` by D20) or a build artifact from the pinned tag — see
`findings.md`, where that was done and run.

Config is one YAML file, hot-reloaded from a directory, `${VAR}` substitution,
basic auth with a bcrypt hash so no plaintext password sits in the file. It is
therefore renderable from `surface.py` the way `caddyfile.py` renders the
Caddyfile — the property this repository cares about most.

**Re-weighted 2026-11-08.** With the public status page deferred and no agent on
any target, "status page out of the target" stops counting and the private-endpoints
weakness (PR #1328) is moot while nothing is routed to the UI. What becomes
decisive is the opposite direction: gatus asserts `[STATUS] == 200` and `[BODY]`,
which is exactly the thing Nezha cannot do and the reason it was withdrawn — a
Caddy `502` is a complete HTTP response that a reachability probe calls *up*. Its
`custom` alert provider also lets the email API be reached without a relay, which
the Prometheus stack cannot do (see `findings.md`, "Third round").

## Beszel

v0.21.1 (2026-10-22), MIT, hub (PocketBase) + agent per target; the hub tarball and
per-arch agent `.deb` are published.

Covers: CPU/mem/disk/SMART/ZFS/GPU history, docker and podman container stats,
systemd service status, and network monitors (ICMP/TCP/HTTP/DNS probed from each
agent) that alert on **hourly packet loss above a threshold** — not on "the site
is down", with no response-body assertion and no TLS-expiry check. **No public
status page** (`/guide/status-pages` is a 404). Its "Heartbeat Monitoring" is the
inverse of a dead-man's switch: *Beszel* pings an external service so Beszel can be
watched. Backup freshness is not something it can observe at all.

Config lives in its UI and its database, not in a file — invisible drift, not
diffable drift.

**It cannot legally monitor the customer target.** The hub must reach each agent, so
the agent needs a reachable listener. Bound to loopback it is unreachable from the
hub; bound publicly it is an open port on the customer's target, which
`AGENTS.md` calls "a finding to close" and which `retire-shelter` has just
closed. A tunnel per target is a fourth moving part. That leaves the target whose
uptime matters unmeasured by the stack that was supposed to watch the fleet.

## Uptime Kuma

2.x: HTTP/TCP/ping/DNS/push monitors, 20 s minimum interval, 90+ notification
services, multiple public status pages, certificate info. Non-Docker install
wants Node 20 + git + pm2; monitors and settings live in its SQLite through the
UI, with no config-as-code path. On this fleet it means Docker on `apps` and a
second declaration that `surface.py` cannot see.

## Healthchecks (self-hosted)

v5.0.3 (2026-10-27): the best cron model of the lot — period + grace, cron
expressions, OnCalendar, so "nightly at 02:26" is expressible, with alerts on
missed runs. It is **dead-man only**: it cannot probe a URL and has no status page
(badges only). Cost is a Django app + database + three processes, ~420 MB with
four gunicorn workers — 20-40× gatus for one of its five jobs.

It is the option to revisit if a backup's *schedule* has to be modelled exactly
rather than inferred from an interval.

## Prometheus + Alertmanager + blackbox + node-exporter

The only complete option that installs from Debian 13 `main` with zero build or
packaging ceremony: prometheus 2.53.3, alertmanager 0.28.1, blackbox 0.26.0,
node-exporter 1.9.0, pushgateway 1.11.0. Real metric retention; `node_exporter`
covers disk/reboot/units/updates per target; `blackbox_exporter` covers HTTP and TLS
expiry; Alertmanager owns routing and inhibition.

It does not win today because: there is no Grafana in trixie, so it delivers
**no status page** (R5 unmet without a third-party apt repo); it is 4-5 daemons
and three config files where gatus is one of each; and its scrape path is not
free — with ports closed, `node_exporter` has to be reachable behind Caddy with a
`remote_ip` allowlist, which means a new "metrics" concept in `surface.py`. That
is a whole milestone, not a slice.

It is the documented runner-up: take it if the fleet grows past ~10 targets, if
metric history becomes a real requirement, or **if gatus goes unmaintained**.

## Monit, Zabbix, and the rest

`monit` 5.34.3 (apt) does process/port/file/disk predicates with email or exec
alerts: zero ceremony, no status page, no HTTP body/TLS semantics, no heartbeat.
`zabbix-agent2` needs a target and a frontend and is a category error at this
size. Netdata, VictoriaMetrics and the Grafana stack all need a third-party repo
or a container, and each is heavier than the problem.

## Second round, 2026-11-08 — six more, proposed by the owner

The owner supplied six candidates to widen the choice. Facts below were gathered
the same day from each project's docs and from GitHub metadata (release date,
commits in the last ~12 weeks, open issues, contributors). The fleet questions
are unchanged, plus two that decide most of these: **does it need Docker** (the
shepherd is deliberately Docker-free, D20, and is not a build host, D16), and
**does it need an inbound port on the monitored host** (the customer target may not
grow a listener; `AGENTS.md`).

| | Nezha | OneUptime | Checkmate | Peekaping | Tianji | Lunalytics |
|---|---|---|---|---|---|---|
| License | WTFPL | Apache-2.0 + open-core `ee/` | AGPL-3.0 | MIT | Apache-2.0 | AGPL-3.0 |
| Stack / DB | Go, SQLite (+optional TSDB) | Node, **Postgres + ClickHouse + Valkey** | Node, **MongoDB** | Go, SQLite or Postgres | Next/Node, **Postgres** | Node, SQLite/Postgres |
| Latest release | v2.6.1 · 2026-10-29 | 14.0.105 · 2026-11-07 | v3.13.1 · 2026-10-22 | 0.1.0 · 2026-10-28 | v1.34.0 · 2026-11-07 | 0.10.23 · **2026-05-05** |
| Commits, ~12 wk | ~63 | ~19 000 (incl. bots) | ~813 | ~394 | ~166 | **0** |
| Contributors | 75, org-backed | 123, company | 175, company | 24, **solo** | 16, solo-ish | 8, solo, **dormant** |
| Ships binaries / `.deb` | **yes** (dashboard + agent) | infra-agent only | Capture agent only | no | reporter only | no |
| Docker required | **no** | **yes** | **yes** | **yes** | **yes** | no (Node 22) |
| Footprint | 1 binary, ~512 MB is enough | 6 containers, **8 GB min** | 2 containers | 1 container | app + Postgres | 1 Node proc |
| Inbound port on targets | **no** (agent dials out, gRPC) | no | **yes — Capture :59232** | no | no | no |
| HTTP/TCP/ICMP/DNS probe | ✔ / ✔ / ✔ / — | ✔ | ✔ | ✔ | ✔ | ✔ |
| TLS expiry | ✔ | ✔ | ✔ | ✔ | partial | ✔ |
| Heartbeat / dead-man | **✖** | ✔ "incoming request" | **✖** | ✔ interval, **not cron-aware** | ✔ | ✔ |
| Host metrics | CPU/mem/disk/swap/procs | agent (host/K8s/docker) | via Capture (needs the port) | **✖** | reporter (CPU/mem/disk) | **✖** |
| systemd unit / pending updates | ✖ / ✖ | partial / — | ✖ | ✖ | partial | ✖ |
| Public status page | ✔ views, per-monitor hiding | ✔ public + private | ✔ | ✔ | ✔ | ✔ |
| Alert channels | webhook + Telegram/Slack/Matrix/DingTalk | SMS/on-call/Slack/Telegram-via-webhook | 12, incl. Telegram, ntfy, PagerDuty | widest, incl. ntfy/Gotify | webhook/Slack/Telegram | Apprise (~100) |
| Config as a file in git | **no** (UI/DB; REST + MCP) | env + **Terraform** | env + UI, OpenAPI | env + Terraform | env + UI | UI |
| Telemetry on by default | none found | none found | none found | **usage ping + Sentry** | **anonymous telemetry** | none found |
| Community/support | Chinese-first, thin English | international | international | international | Chinese-first | international |

### Verdicts in fleet terms

- **Nezha** — the only one that installs as plain Go binaries with SQLite and
  claims 512 MB, so it could live on the docker-free sheep of a shepherd; agents
  dial out, so the customer target gains no listener. It covers uptime, TCP, ICMP,
  TLS expiry and host metrics. It fails the later two thirds of the requirement
  set: **no heartbeat/dead-man's switch at all**, no failed-unit or pending-update
  check, and configuration lives in its SQLite, so it cannot be rendered from
  `surface.py`. Chinese-first support is a real cost for a solo operator.
- **OneUptime** — the most complete product here (probes that dial out, an
  incoming-request dead-man, host agents, on-call escalation, Terraform, public
  and private pages) and the only one with genuine escalation tiers. **It cannot
  run on this fleet**: Docker required, six containers, 8 GB minimum against a
  4 GB droplet whose Docker-freedom is a standing decision. Open-core `ee/`
  boundary on top.
- **Checkmate** — active, AGPL, twelve channels including ntfy and Telegram,
  maintenance windows and incidents. Docker + Mongo, and its host-metrics path
  is a **Capture agent polled on an inbound port (:59232)** — the exposure model
  says no, and the target that matters most gets no host metrics from it. No
  heartbeat monitor, so no backup dead-man.
- **Peekaping** — the richest monitor/probe and alert coverage on a single Go
  process, and probes dial out, so exposure is fine. Against it: **no host
  metrics at all** (so R4 is not covered), no incidents, single admin, Docker-only
  (no binary or `.deb`), 0.1.0 beta, and usage ping plus Sentry error reporting
  **on by default** — a default that has to be turned off on every target.
- **Tianji** — a capable all-in-one (uptime + target-status reporter + push
  monitor + analytics), reporter dials out, public status page, OpenAPI. Docker
  + Postgres, anonymous telemetry default-on, Chinese-first community, UI-driven
  configuration. It is the "one stack for everything" answer that costs the most
  moving parts for that breadth.
- **Lunalytics** — conceptually a neat fit (Node without Docker, JSON assertions,
  PUSH monitors, status pages, Apprise for ntfy). Disqualified by maintenance:
  **zero commits in ~12 weeks**, last release 2026-05-05, one author. That is not
  a foundation for a paying customer's alarms.

### Where the six leave the choice

None of them changes the shape `findings.md` arrived at — one prober on the
shepherd plus a pusher per target stays the only structure that satisfies both the
Docker-free droplet and the no-new-listener rule. What they add is a sharpening:

1. **Nezha** is the strongest *contrast* to gatus: better packaging (real
   binaries, no build step) and better host signals, worse on the two things
   that decide M6 — no dead-man's switch, no config-as-code.
2. **Peekaping** is the strongest alternative to gatus's *alerting*, and fails
   on host signals; a fleet that only wanted uptime could take it.
3. **OneUptime** is the answer if the fleet ever outgrows one operator and needs
   real on-call escalation — it is an 8 GB commitment, so it would be its own
   target, not a stack on the shepherd.
4. **Lunalytics** and **Tianji** are rejected on maintenance and on provider
   footprint respectively, not on features.

The six were assessed against the requirements in `requirements.md`; the
priority order the owner stated on 2026-11-08 (customer uptime, then stacks, then
backup status) reorders *delivery*, not these verdicts — see `findings.md`,
"Second round".
