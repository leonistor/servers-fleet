# Monitoring (M6) — research folder

Started 2026-11-07, still open. Read in this order:

| File | What it holds |
|---|---|
| `requirements.md` | what M6 must deliver, with the repo evidence for each |
| `candidates.md` | the stacks tested against those requirements — nine of them, including the six added on 2026-11-08 — with the facts that decide them |
| `findings.md` | why decision 10 does not survive the fleet, the recommended shape, what was verified by running it, and the 2026-11-08 second round (roles, slices, durability) |
| `../providers.md` | what the cloud-b and cloud-a APIs actually expose — backups, snapshots, metrics, alerts, tokens, second vantage point |
| `mail-provider.md` | the chosen alert channel: send API, sender-domain requirement, limits, the one-click-mute and burst-hold risks, and the mitigations they force |
| `nezha.md` | the chosen stack at deployment grade: install layout, the two unsafe defaults, what it does and does not measure, the missing status-code assertion, the applier API, backup and upgrade |

State, 2026-11-08 (second round, same day):

- **Deployed 2026-11-09.** Slice 1 and slice 2 are live: prober on `dev`, pusher
  on all four targets, watchdog on `apps`, email proven by delivery (a planted
  failure, a prober stop, and both recoveries). `drift.py` reports no drift.
- **No external provider.** The owner rejected a hosted dead-man (healthchecks.io) on
  2026-11-08 — "I don't want to depend on an external provider yet". Every option
  here therefore has to keep the alarm path inside the fleet.
- **The fleet has named roles.** `dev` (cloud-b) is the **shepherd** and stacks
  master, restored from DO's automatic backups; the two cloud-a VPSes are the
  **sheep** to be watched; `staging.example` is the **refuge** that could restore the
  fleet after a total cloud loss. Six more candidates were proposed the same day
  and are assessed in `candidates.md`; the notes below are the owner's framing,
  kept because they change the delivery order rather than the architecture.
- **The priority order is stated**: customer uptime and basic alerts first, then
  the stacks, and backup status last. `findings.md` splits this correctly — R1
  still decides *which stack is bought*, the priority decides *which slice ships
  first* — and proposes three slices.
- **The stack is recommended, not yet confirmed: gatus.** The owner's second round
  made a status-code assertion mandatory and chose: **no public status page for
  now** (the UI stays private; R5 deferred), **no agent on the customer target**, and
  alerts from a **`example.net`** sender through `mail-provider.app`. Re-ranked
  against the Prometheus/blackbox/Alertmanager stack and a stdlib prober, gatus
  wins on the verified facts: native `[STATUS]`/`[BODY]`/certificate assertions, a
  `custom` webhook that posts mail-provider' JSON with arbitrary headers (so no
  relay), and R1's heartbeat as a product feature. Its costs are one pinned build
  and no metric history. `findings.md` "Third round" holds the reasoning, the
  acceptance test, and the path-routed exposure the loopback bind forces.
- **Decided earlier the same day, still standing:** the channel is **email via
  `mail-provider.app`** to `ops@example.com`; the three slices as proposed;
  **no new durability storage yet** (the mirror-only drill remains M8).
- **The channel is chosen but not built, and it is the weakest link.** Nothing in
  the repo can send a message yet. `mail-provider.md` records the provider: no SLA,
  no shared sender (a domain must be DNS-verified by hand), a one-click
  unsubscribe that silently suppresses the recipient, a burst hold, and
  100/hour / 1 000-month caps. Slice 1 owns those risks and the mitigations —
  above all a weekly positive digest, so silence is never the only signal.
- **The two provider APIs are researched** (`../providers.md`): the only vantage
  outside both VMs, and neither provider can carry an alarm to a phone.

## The constraints that decide it

Verified on the live fleet on 2026-11-07, not taken from documentation.

| Fact | How it was checked |
|---|---|
| `dev.example.com`: Debian 13.7, 2 vCPU / 4 GB, **3.5 GB RAM free, 3% disk used** | `ssh dev.example.com 'free -m'` |
| `dev` has **no go, no docker, no node, no gcc** — only `python3` | `command -v` for each on the target |
| `staging.example` has no go/docker/node/curl either, and sleeps; not a monitor host | same |
| `apps.example.com` has docker, node and bun | same |
| Debian 13 `main` carries the whole Prometheus stack and **no** gatus/kuma/netdata/grafana/beszel/victoriametrics | `apt-cache policy` on `dev`: prometheus 2.53.3, prometheus-alertmanager 0.28.1, prometheus-blackbox-exporter 0.26.0, prometheus-node-exporter 1.9.0, prometheus-pushgateway 1.11.0, monit 5.34.3, zabbix-agent2 7.0.22 |
| The Mac has `go 1.27.3` and cross-builds a static linux/amd64 binary | `go version`; build in `findings.md` |
| The runner already records the truth M6 must carry: `last_success`, `result`, `scheduled.last_pass`, `retention_failed` | `deploy/scripts/fleet_backup.py` |
| `drift.py` already owns the staleness rule: 36 h backup age, 8 d check, 35 d drill | `drift.py` constants |

Two constraints shape every option: `dev` stays Docker-free (D20) and is not a
build host (D16), and no service may take a public port (`AGENTS.md`: "a public
bind is a finding to close").

## Open research questions

1. **Watch the watcher without an external provider.** If gatus on `dev` dies,
   nothing reports it. In-fleet candidates: a timer on `apps` that probes
   gatus `/health` and posts to the alert channel directly (two senders, one
   credential), or accepting the gap until there is a second site. Needs a call
   on whether an alarm path can be trusted when it shares a provider with the
   thing it watches.
2. **Whether gatus's single maintainer (270 open issues, ~4-6 month releases) is
   an acceptable dependency.** The fallback is the Prometheus stack, which
   installs from `main` and needs no build artifact — but has no status page
   without Grafana and needs a metrics scrape path that does not open a port.
3. **The status page hostname.** gatus has no path routing, so the page needs
   `status.dev.example.com` and a manual DNS record, or basic auth on the
   existing name.
4. **Whether host history is wanted at all.** Dropping Beszel assumes it is not.
   If it is, that is a different milestone, not a second stack bolted onto M6.

## Findings outside M6

Recorded because M6 depends on both being true:

- `surface.py` still declares `storefront-app` as `supervision: "none"` with the
  hand-started-process note, although `deploy/shelter.py` installs and enables
  `storefront-app.service`, and M3 was archived as "verified live". The declaration
  is the machine-readable truth; it is currently wrong about the only deployment
  on the customer target.
- `snapshots/*.json` has no unit-state fact, so "is the service up" is
  unobservable by `observe.py`/`drift.py` today. M6's pusher covers it by probing
  the two listeners and `systemctl is-active`, but the observation gap remains
  for the next change that wants it offline.
