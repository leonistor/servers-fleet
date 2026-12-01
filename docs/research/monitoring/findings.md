# Findings

A review of `docs/BRIEF.md` decision 10 — *"monitoring is two stacks,
deliberately on different providers (`gatus` on `dev`, `beszel` hub on
`apps`)"* — against the fleet as it actually is. The owner's objection was
that two stacks feels heavy; the finding is worse than heavy: one of the two
carries every alarm and the other cannot be deployed on the target that matters
without breaking the firewall contract.

Nothing below is deployed. This is the case for the M6 change, not a description
of the fleet.

## Why the current decision does not survive

1. **The cross-provider rationale is empty.** Gatus on `dev` carries R1-R3 and R5.
   If `dev` dies, alarms for the customer target die with it. Beszel on `apps`
   alerts on host metrics, has no status page, and cannot see whether `shop.example.org`
   loads. "Two providers" as configured buys no second alarm path.
2. **The second stack cannot be deployed where monitoring matters.** A Beszel agent
   on `storefront.example.com` is either useless (loopback, unreachable by the hub)
   or a firewall violation (public port). See `candidates.md`.
3. **It pays for a capability nothing asks for.** Historical CPU charts are not in
   R1-R6, not in the backlog, and not an input to any decision this repo makes.
   `snapshots/` plus `drift.py` answer "what should this target look like"; nothing
   asks "what was memory doing last Tuesday".

## Recommendation

**One stack on `dev`, one pusher per target, and the watcher question left open.**

- **Gatus on `dev`**, rendered from `surface.py` by a new pure module
  (`monitor_config.py`, modelled on `caddyfile.py`): one endpoint per
  `surface.ROUTES` host with `[STATUS] == 200` and `[CERTIFICATE_EXPIRATION] >
  168h`, plus one external endpoint per backup target. Status page at
  `status.dev.example.com` — see the hostname question in `README.md`. `web.address:
  127.0.0.1` because the default is `0.0.0.0` (verified in `config/web/web.go`);
  the loopback rule is not negotiable. SQLite storage: the memory store empties on
  restart and a heartbeat then false-fires.
- **A freshness pusher on each target** (`fleet-monitor`: one script, one timer,
  installed by the same deploy file as the backup runner). It reads `status.json`,
  applies `drift.py`'s own rule — imported, not re-implemented — and POSTs
  `success=false` with the finding text the moment a run has failed, not a day
  later. The same script carries R4: `df`, `reboot-required`, pending security
  updates, and `systemctl is-active` on a declared unit list.
- **Delivery: Telegram**, native in gatus, push to the phone, no relay to build.
  *(Superseded 2026-11-08: the channel is email through `mail-provider.app`, which
  gatus reaches with a templated `custom` webhook. The Telegram reasoning is kept
  as the 2026-11-07 record; see "Third round".)*
  Email needs an SMTP relay that does not exist; ntfy.sh makes a topic name the
  only secret; self-hosted ntfy is a second service on `dev`. Channel choice is
  still the owner's.

### Three alarm semantics

The whole reason for the shape is that the three cases are different signals:

| Case | Detector | Latency |
|---|---|---|
| run failed | pusher posts `success=false` with drift's finding text | < 1 min after the run |
| target down / timer never fired | gatus heartbeat on push absence, `failure-threshold: 1` | one to two heartbeat intervals |
| gatus or `dev` dead | **not covered yet** — see below | — |

### The heartbeat is the fallback, not the mechanism

Measured on `staging.example` against a real build (below): with a 30 s interval the
watchdog fired `success=false` 48 s after the last push — detection lands between
one and two tick intervals, and the alert additionally waits on
`alerts[].failure-threshold`, which defaults to **3**. For a nightly backup the
arithmetic is: the interval must exceed 24 h or it races the run, so a missed
window alerts between **2 h and 28 h** after it, expected around 14 h. The pusher
alerts in **under an hour**, and carries the reason. The heartbeat stays, but as
the target-down detector it actually is.

### Watch the watcher — open

The owner rejected an external provider on 2026-11-08, so the hosted dead-man is
out. Nothing in-fleet currently survives `dev` going down, and the two candidates
each carry a caveat worth stating before M6 picks one:

- a timer on `apps` probing gatus `/health` and posting to Telegram directly:
  two independent senders, one credential, no external dependency — but it shares
  the fleet's blast radius with the thing it watches, and it cannot distinguish
  "gatus is down" from "the network between `apps` and `dev` is down";
- accepting the gap until there is a second site: honest, and consistent with
  "no external provider yet", but it means the alarm path has a silent single
  point that must be written down in the change rather than glossed.

Whichever is chosen, M6's acceptance test is a real end-to-end alert: plant a
failing push and confirm the message arrives, not that a config validated.

### Install story, verified rather than assumed

Gatus publishes no binaries, so the artifact is built from a pinned tag on the Mac
and uploaded by the deploy file, which asserts its sha256:

```
git clone --depth 1 --branch v5.38.0 https://github.com/TwiN/gatus
cd gatus && GOOS=linux GOARCH=amd64 CGO_ENABLED=0 \
  go build -trimpath -ldflags "-s -w" -o gatus-amd64 .
```

The result is a 34 MB statically linked ELF x86-64 (`modernc.org/sqlite`, so no
CGO). Run on `staging.example` (Debian 13.7) with a test config on 2026-11-07:
`/health` → `{"status":"UP"}`; a probe of `https://dev.example.com` passed both
`[STATUS] == 200` and `[CERTIFICATE_EXPIRATION] > 48h`; a
`POST /api/v1/endpoints/backup_nightly-backup/external?success=false` returned
200 and recorded `errors: ["restic failed"]`; with no further pushes the heartbeat
fired `success=false` 48 s later. Test artifacts were removed and the port is
closed.

The cost is honest: an upgrade is a rebuild on the Mac plus a checksum change in
the deploy file, and the repo carries a build recipe it cannot test offline. The
build is reproducible from the tag, and the tag is in the deploy file — the trade
for not putting Docker on `dev` and not adding a fourth dashboard.

## What the M6 change would contain

| File | Role |
|---|---|
| `monitor_config.py` | pure renderer: `surface.ROUTES` + backup targets → gatus YAML. No host, no secret |
| `tests/test_monitor_config.py` | every `ROUTES` host renders, and nothing undeclared does (mirrors `test_caddyfile.py`) |
| `deploy/monitor.py` | installs gatus (artifact + sha256), the rendered config, the unit, and `fleet-monitor`; verifies key files by mode only, exactly like `deploy/backup.py` |
| `deploy/scripts/fleet_monitor.py` | the pusher; imports `drift` for the staleness rule and reads `status.json` |
| `deploy/templates/fleet-monitor.{service,timer}.j2` | hourly; `Persistent=true` |
| `docs/runbooks/monitoring-keys.md` | BotFather, chat id, push tokens — the operator steps |

Deploy order follows risk class: renderer + tests → gatus on `dev` → pusher on
`staging` (scratch; plant a stale `status.json` and a failed run, watch both alerts
arrive) → `apps` → **customer target last, behind explicit approval** — pusher
only, no listener.

Secrets stay out of the repo by the existing mechanism: `ENV_FILES` gains
`/etc/gatus/alerts.env` and `/etc/fleet-monitor/push.env`, path and mode only; the
rendered YAML references `${TELEGRAM_BOT_TOKEN}` / `${TELEGRAM_CHAT_ID}`; the
deploy file refuses to run when a file is missing or not `0400 root`.

## Residual risks

- **Single maintainer.** 270 open issues, one primary maintainer, a release cadence
  of ~4-6 months. This is the trigger that should move the fleet to the
  Prometheus stack; nothing else about that stack has changed.
- **Single vantage.** Every probe runs from `dev`. A routing problem between
  cloud-b and cloud-a reports as an outage the customer does not see, and a
  customer-side outage that `dev` can reach through a cache is missed. At this size
  that is accepted, and named in the change's design doc.
- **The status page leaks existence, not secrets.** No credentials render into it,
  but endpoint names and backup cadence do.
- **Build artifact hygiene.** Nothing in the repo tests that a rebuilt binary
  behaves the same; the mitigation is the sha256 pin plus the smoke run in the
  runbook.

## Second round, 2026-11-08 — roles, priority, and six more candidates

The owner re-framed the fleet (see `README.md`) and supplied six more candidates
(`candidates.md`). The re-framing changes the *sequence* and usefully names where
the watchdog lives. It does not change the architecture or the stack gates.

### The sentence that keeps these documents coherent

**R1 decides which stack is bought; the owner's priority decides which slice ships
first.** R1 is the hardest requirement on the list — nothing else in the fleet
turns an absence into a message — so it stays a *selection gate* even though it
ships last. Re-weighting toward uptime polish because "backups are third" would
pick a stack that cannot do the dead-man, and re-litigate everything at slice 3.
Most of the six new candidates are uptime dashboards; the dead-man gate is what
rejects them, and it should keep rejecting them.

### Delivery, in three slices

| # | Slice | Touches customer-target state? | Closes | Knowingly leaves open |
|---|---|---|---|---|
| 1 | Alert channel; prober on `dev` for all 11 `ROUTES` with `[STATUS] == 200` + certificate-expiry; **weekly positive digest**; **watchdog timer on `apps`**; UI stays loopback (no public page) | **no** | customer downtime and TLS expiry, including a broken-but-reachable site; watcher-of-the-watcher | backup failure silent; customer disk fill invisible; single vantage |
| 2 | `fleet-monitor` pusher on `staging` → `apps` → **customer target (approved)** | yes, one approval | disk, units, pending reboot, backup failure *as it happens* | — |
| 3 | Dead-man exactness; exact cron schedules if they ever matter | no new | a target whose timer never fired at all | — |

Two properties make slice 1 worth shipping first: it probes only already-public
routes, so it needs no deploy and no approval on the customer target, and it is the
first slice that makes the *paying* site's outage visible to a phone. The
residual risk it carries — a silent backup failure and an invisible `df` — is
bounded by putting slice 2 in the same milestone rather than the next one.

### The topology, and what each role is actually for

Designating `dev` shepherd adds **no monitoring capability by itself**: "DO
watches cloud-a" was already true of any prober on `dev`. What the framing buys
is a rule for where the second sender lives.

- **The watchdog lives on a sheep** (`apps`), never on the refuge: a timer
  that probes the prober's `/health` *and* `shop.example.org`, and posts to the channel
  directly. Two independent senders, one credential, provider-diverse from the
  watcher, about twenty lines. Its known blindness — "gatus is down" and "the
  network between `apps` and `dev` is down" are indistinguishable — belongs in
  the alert text, not in correlation logic. Two alarms and a human is the right
  amount of machinery at this size.
- **The refuge is not an alarm path.** `staging` sleeps, sits behind home NAT on
  home power, and is declared disposable; a watchdog there is a false-alarm
  generator and a shared-fate node. Its one monitoring role is a **success
  heartbeat from the mirror timer** (interval > 24 h) so the prober can say "the
  refuge woke, mirrored, and is alive" without noise. Everything else `staging` does
  is restores.
- The owner's earlier rejection of healthchecks.io is consistent with this: what
  was refused is external *detection and decision*, not external *delivery* —
  Telegram was always outside the fleet. Keep that distinction when the subject
  comes back.

### D10 should be revised inside M6, not contradicted by it

For a second stack to pay for itself it would have to add all three of: an alarm
path that survives `dev`'s death, a second vantage, and config-as-code. None of
the researched candidates does — Beszel fails two of three, and the new six fail
at least one gate each. The watchdog script delivers the first two at ~zero cost.

"Provider-diverse" as D10 writes it buys nothing once you notice where the
shared fate actually is: not the provider, but the Telegram bot on one phone.
Two stacks on two providers whose alarms land in the same notification tray is
diversity theatre. **Revise D10 to: one prober on `dev`, one homegrown pusher per
target, one watchdog on `apps`, one channel.**

### The gates the six candidates are judged by

1. **Runs on `dev` Docker-free** (D20) and is not a build host (D16), with no
   database of its own → a static binary with release artifacts, or a Debian
   package. This is what rejects OneUptime, Checkmate, Peekaping and Tianji
   outright, and it is where gatus is weakest (no release assets, so a pinned
   build).
2. **Config renderable from `surface.py`** (the `caddyfile.py` pattern) → rejects
   UI/DB-state stacks, which is most agent dashboards, Nezha included.
3. **Agentless, with push/heartbeat** → required both for the dead-man and for
   the customer target.

An inbound port on the customer target is **never acceptable** — the firewall
contract is the repo's one non-negotiable, and the shelter change just finished
closing exactly that. A third-party agent would get a soft no there too; a
stdlib pusher reviewed line-by-line is the only thing that belongs on that target,
and it needs approval anyway.

### Risk the first round understated: spoofable push targets

Gatus push endpoints are unauthenticated and their names appear on the public
status page, so anyone can POST a false success (muting a real alarm) or spam
failures. Acceptable at this size, but it belongs in the change's risk table as
**"spoofable push targets"**, not as "leaks existence". Mitigation, if wanted
later: a shared secret in a per-endpoint query string, which the pusher already
has a place to read.

**Corrected 2026-11-08 (verified at v5.38.0 in `config/endpoint/external_endpoint.go`):**
the push endpoint requires a **per-endpoint bearer token** in the `Authorization`
header, so it cannot be spoofed without the token, and with the status page no
longer published the endpoint names appear nowhere public either. The risk above
is retired; the token becomes another `0400 root` secret the pusher reads.

### Durability: prove the refuge, then one second off-site copy, then stop

The fleet already satisfies 3-2-1 (live cloud-a, s3-compatible nl-ams, LAN cache).
The real residual threats are s3-compatible *account-level* loss (billing or ban —
bucket versioning does not help), simultaneous loss of `staging`, and losing the
repository password. In order:

1. **The M8 rebuild drill, with a "mirror-only" scenario** — restore the
   customer's database from `staging`'s local mirror without touching s3-compatible.
   That plus the password in the manager plus the deploy repo *is* "everything
   needed to restore the fleet after total cloud loss"; it is a documentation and
   proof gap, not a storage gap. Zero new infrastructure, highest value.
2. **One independent off-site `restic copy`**, using the mechanism that already
   exists (`fleet-mirror.timer` runs `restic copy`). Target **DO Spaces, not a
   cloud-a Storage Box**: a cloud-a account failure would take the live data and
   the second copy together, and provider diversity is the whole point of a
   second copy. The Storage Box is cheaper and isolates per target with
   sub-accounts (`providers.md`) — it is the right answer for a *third* copy,
   not this one. Run it from `staging`, which already holds the repository password
   and the pattern; its sleep only delays a tier whose staleness tolerance is
   days.
3. **Deliberately not now:** object-lock/immutability ceremony (scoped key plus
   30-day versioning already covers the compromised-target threat), a second
   encryption layer, an offline USB disk in a drawer. Revisit only after a real
   s3-compatible incident.

One D5 tension to write down: the owner's DO automatic backups on `dev` are a
provider image, which D5 excluded. Fine as restore-speed convenience for the
shepherd — but it captures the env files (the channel credential) into DO's
image store, and it is not a durability tier: `dev` holds no unique data.

### Triggers to revisit

| Trigger | Response |
|---|---|
| chosen stack unmaintained > 12 months, or an unpatched CVE | the documented Prometheus runner-up |
| a second paying customer, or any numeric SLA | independent third-party measurement + per-customer pages; the hosted-service rejection is revisited here |
| fleet past ~8-10 targets, or a real second site | Prometheus class; a second site also solves watch-the-watcher natively |
| an alert missed and traced to single vantage or to Telegram | second channel; the watchdog grows into a prober |
| an actual silent backup failure | pull slice 3 forward; self-hosted Healthchecks if cron-exact schedules start to matter |
| `staging` becomes always-on hardware | promote it to a genuine second watchdog |
| metric history becomes an input to an action | node-exporter/Beszel class, as its own milestone |
| provider-API blindness shows up in an incident | read-only provider facts into `observe.py` at most — monitoring must not grow a control path (the DNS-manual precedent) |

### Corrections owed to earlier documents

1. **`surface.py` is wrong about the customer target.** `storefront-app`/`storefront-admin`
   still declare `supervision: "none"` with the "does not survive a reboot" note,
   while `deploy/shelter.py` installed and enabled the unit and M3 was archived
   verified-live. R3, the pusher's unit list, and any restore all read the
   declaration, so this should be fixed **before** M6.
2. **`requirements.md` R2 said "~14 public hostnames"**; `surface.ROUTES` declares
   11. Corrected in place — the renderer test will mirror whatever number the
   document claims.
3. **D10's rationale is empty as written**; M6 must revise it rather than ship
   beside a contradicting brief.

### The owner's answers, 2026-11-08

| Question | Answer | What it overrides |
|---|---|---|
| Stack | **Nezha** | gate 2 (config as a file) and the push half of gate 3 — accepted deliberately |
| Channel | **Email via `mail-provider.app`** (active subscription, REST + MCP), delivered to `ops@example.com` | the Telegram recommendation; no second channel |
| Slices | the three proposed, unchanged | — |
| "Backup of backups" | **nothing new yet** | the DO Spaces copy is deferred; the mirror-only drill stays the next durability step (M8) |

Consequences, stated rather than glossed:

1. **R1 is now delivered by the pusher, not by the stack.** Nezha has no push
   endpoint, so a failed run is caught by `fleet-monitor` sending its own email,
   and a *missing* run (the timer never fired) by an expectation check on
   `apps` that compares `status.json` age against `drift.py`'s rule and alerts
   itself. Both are ~20 lines of the stdlib script that was already in the plan;
   the stack stops being the safety net for the one requirement that decides the
   architecture. That is acceptable, but it must be written in the change as
   "the dead-man is homegrown", not implied to be a product feature.
2. **Configuration becomes an apply, not a render.** Nezha keeps monitors in
   SQLite, so `monitor_config.py` cannot emit a file the service reads. The
   honest shape is an idempotent applier against Nezha's API (endpoints listed in
   the Nezha research), with a UI step allowed only where the API does not reach.
   The cost is real: drift in the dashboard is invisible to `git diff`.
3. **The customer target gets no agent.** The agent's gRPC is outbound, so the
   firewall would permit it — but the review rule and the soft no for third-party
   daemons on the paying target stand. Its uptime comes from `dev` probing the
   already-public routes; its disk, unit, reboot and backup signals come from the
   stdlib pusher. Agents go on `dev`, `apps` and `staging` only.
4. **Email makes one silent-failure mode possible that the stack list cannot
   close: a delivery outage looks exactly like a healthy fleet.** Telegram had the
   same class of risk, but it was somebody else's proven channel; a subscription
   email API is a younger one. The cheap mitigation is a **positive heartbeat** —
   a weekly digest ("4 targets, N monitors, last backup 6 h ago") from the same
   script — so that "no message" is never the only signal. Recommend it as part
   of slice 1 rather than a later addition.
5. **The credential changes rank.** The `mail-provider` key is now the most valuable
   secret on `dev`: not because it can mute alarms (it cannot) but because it can
   spam the operator's inbox and provide cover for a real alert. It belongs in a
   `0400 root` env file declared by path and mode, exactly like the rest, and it
   should be a send-only key if the provider scopes them.
6. **D10's revision now reads:** one Nezha dashboard on `dev`, agents on the three
   targets that may carry them, one stdlib pusher per target, one expectation/watchdog
   timer on `apps`, one channel (email). Still one stack.

**Superseded the same day.** A second round of answers made the missing
status-code assertion decisive: the owner chose to **reconsider the stack**, to
**keep the prober private and skip the public status page for now**, to put **no
agent on the customer target**, and to send alerts from `example.net`. Nezha is
withdrawn and the ranking is being redone — see "Third round" below.

### What the Nezha research adds (`nezha.md`)

Nine findings that change the design, not the choice:

1. **R2's semantics are weaker than the analysis assumed.** The HTTP monitor is a
   reachability probe: there is **no documented status-code or body assertion**,
   so a Caddy `502` on the customer's site reads as *up*. Either slice 1 tests
   this empirically and accepts it, or the pusher carries a `200`-assertion for
   the four customer hostnames. This is the most consequential thing here.
2. **R4 splits by stack, cleanly.** The agent reports CPU, memory, swap, disk
   *with a percentage*, network, load, connections, processes, temperatures. It
   reports **no failed units, no reboot-required, no pending updates** — so the
   pusher owns those three regardless of agents, and disk comes free where an
   agent runs.
3. **Without an agent there is no Nezha offline detection either.** Box-down is
   an `offline` rule over agent reports (green within 30 s, `unknown` after 6 s).
   On the customer target that role falls to `dev`'s route probes: adequate for "the
   site is gone", blind to "the target is up, the unit is dead" — though unit death
   takes both routed hostnames down, so it shows up as a route failure anyway.
4. **A monitor is silent until someone enables it.** "Enable Failure
   Notification" is **off by default** on every service monitor; the applier must
   set it explicitly or the eleven monitors are decorative.
5. **The public page and the locked-down dashboard are the same switch.** Nezha
   has no separate status page: the guest view of the admin frontend *is* the
   page, per-item hiding is the redaction, and `force_auth` turns it into a login
   wall. Publishing a status page therefore publishes an admin login on `dev` — a
   decision, on a surface that already has a CVE.
6. **The dashboard is state, and state needs a capture.** Monitors, rules and
   channels live in `data/sqlite.db`, and a plain copy of the running directory is
   explicitly unsafe. `surface.py` needs a `sqlite` capture for it (plus the
   config file as `files`), which also makes "what is monitored" answerable from
   the repository's own backup rather than only from the UI.
7. **Config-as-code is an applier with holes.** `/api/v1` with a PAT can
   reconcile monitors, alert rules and notification methods; settings are a
   full-object `PATCH` (not a merge) and some are file-only, and first-admin plus
   PAT issuance stay manual. The honest promise is "reconciled by a script, with
   two UI steps at bootstrap", not "rendered from `surface.py`".
8. **Two defaults are security defects for this fleet**, not preferences:
   `disable_command_execute: false` (a root shell reachable from the dashboard)
   and auto-update on. Both must be flipped by the deploy file, and MCP
   (`server.exec`, `fs.*`) stays disabled.
9. **The email path fits, through the same generic webhook as Slack.** No SMTP is
   built in; the official email example is itself an HTTP API (SendCloud), so a
   notification method pointing at `mail-provider.app/api/v1/send` with an
   `Authorization` header is the intended shape, not a workaround.

Two smaller facts for the runbook: **CVE-2026-47124** (an authenticated non-admin
could read all telemetry; fixed in the v2.6 line) is on record for the dashboard,
and upstream support is Chinese-first with bilingual docs — a support cost, not a
blocker.

## Third round, 2026-11-08 — the stack, after the assertion gate

### The four answers that reopened it

| Q | Answer | Effect |
|---|---|---|
| status-code assertion | **reconsider the stack** | Nezha withdrawn; `[STATUS]` becomes a hard gate |
| public status page | **keep the prober private, skip the page for now** | R5 deferred; no status hostname, no DNS step |
| agent on the customer target | **no agent** | host signals there are pusher-only, as already planned |
| alert sender | **`example.net`** | one DNS runbook step at the registrar |

### The pick: gatus, verified rather than assumed

1. **The assertion is native and its syntax is confirmed** at v5.38.0:
   `[STATUS] == 200`, `[BODY] == pat(*<h1>…</h1>*)` (there is **no `contains`**
   operator — the parser accepts only `== != < > <= >=`), and
   `[CERTIFICATE_EXPIRATION] > 168h`. A Caddy `502` fails the first. This is the
   gate that removed Nezha and it is the requirement the milestone exists for.
2. **The channel needs no relay.** The `custom` provider takes an arbitrary
   method, **arbitrary headers** (so `Authorization: Bearer …`) and a body
   template with `[ALERT_DESCRIPTION]`, `[ENDPOINT_NAME]`, `[ENDPOINT_URL]`,
   `[RESULT_ERRORS]`, `[RESULT_CONDITIONS]` and `[ALERT_TRIGGERED_OR_RESOLVED]` —
   enough to POST mail-provider' exact `{from,to,subject,text}`. The Prometheus path
   cannot: Alertmanager's `webhook_configs` body is `json.Encode` of its own v4
   schema with **no templating**, and `email_configs` is SMTP-only, so that
   design needs a fourth daemon whose only job is translating one JSON shape into
   another.
3. **R1 is a product feature, not a homegrown approximation.** Push endpoints with
   `heartbeat.interval` (default **off**, minimum 10 s) alert on absence through
   the alert's `failure-threshold`; detection was measured at 48 s on `staging.example`
   on 2026-11-07.
4. **The remaining costs are the ones already accepted**: one daemon, one YAML
   renderable from `surface.py`, no Docker; the price is a pinned build because
   the release has no assets (`go 1.26.3`, `modernc.org/sqlite` so
   `CGO_ENABLED=0` yields a static binary).

Prometheus stays the documented runner-up and improved on paper — R5's absence
and node-exporter's deletion were two of its three objections — but it is three
daemons and six config files where this is one, plus the relay, and the burst
protection it buys (`group_wait` / `group_interval` / `repeat_interval`) is
damping that gatus approximates with `failure-threshold: 3`,
`success-threshold: 2` and `minimum-reminder-interval` (0 = off, minimum 5 m;
**no grouping**). At eleven endpoints that stays far under mail-provider' 100/hour.

### What the verification changed in the existing record

- `[BODY] == pat(*…*)`, not `[BODY] contains …` — the earlier note was wrong.
- Push endpoints are **authenticated** (per-endpoint bearer token), retiring the
  "spoofable push targets" risk from the first round: the token becomes one more
  `0400 root` secret the pusher reads.
- **Heartbeat is off by default**; without `heartbeat.interval` a push endpoint
  alerts only on explicit failures — the dead-man is a setting, not a default.
- **Storage must be `sqlite`.** The default memory store empties on restart, and
  an external endpoint then reads as absent → the heartbeat false-fires. This is
  the same reason it mattered before, now with a restart-specific failure.
- **The web UI cannot be turned off** — the listener always starts. `web.address:
  127.0.0.1` plus routing nothing to it is the only way to keep it private.
- **There is no `--config` flag in v5.38.0.** The configuration path comes from
  `GATUS_CONFIG_PATH` (a directory there is merged). Found by running the pinned
  binary on `staging`: `--config …` is ignored and the process panics with
  "configuration file not found". The deploy template carries the env var, not a
  flag.
- The Prometheus relay is confirmed, not suspected (see 2 above), and the timer
  question for the pusher has an answer: `AccuracySec` defaults to **1 min**, so
  a 60 s timer needs `AccuracySec=1s` or it drifts by up to a minute.
- **A route may answer 404 and be healthy** (added 2026-11-09, from the live
  deploy): `files.example.net` is a file dump with no index, so an unconditional
  `[STATUS] == 200` would have paged every six hours forever. The declaration now
  carries `expect_status` per route (default `== 200`, `< 500` for that one), and
  the watchdog's independent probe honours it too.

### The design gap the re-rank exposed: loopback versus the things that must reach it

A loopback-bound gatus is unreachable by exactly the two things that keep it
honest: the `apps` watchdog (which probes `/health`) and the pushers on
`apps`, `staging` and the customer target (which POST to the push endpoints). The
shape that does not need a new hostname, a DNS record or a public page:

| Path on `dev.example.com` | Who reaches it | Gate |
|---|---|---|
| `GET /health` | the `apps` watchdog | Caddy `remote_ip` allowlist, `apps`'s fixed cloud-a address |
| `POST /api/v1/endpoints/*/external` | all four pushers, incl. `staging` behind dynamic home NAT | the per-endpoint bearer token; no allowlist is possible |
| everything else | nobody | not routed |

That is one new declaration concept, and it is real: `caddyfile.py` renders
per-hostname routes today, so path-level handles inside an existing host have to
be added to it and to `surface.py` (a `paths` entry on a route). It is smaller
than the status-page route it replaces, and it keeps the exposure rule intact —
nothing new listens, only the sanctioned proxy is public.

### Slice 1, restated

1. **The channel first**: verify `example.net` for sending (SPF, DKIM ×2, DMARC,
   MTA-STS, TLS-RPT — a registrar runbook step), store the key `0400 root`, send
   one real email to prove it, and land the **weekly digest** so silence is never
   the only signal.
2. **Renderer and tests**: `monitor_config.py` from `surface.ROUTES` →
   gatus YAML, with the `paths` addition; tests mirror `test_caddyfile.py`.
3. **gatus on `dev`**: pinned build + sha256, sqlite storage, loopback bind,
   `custom` alert to mail-provider, unit owned by the deploy file.
4. **The two path handles** through Caddy, and the `apps` watchdog probing
   `/health` *and* `shop.example.org`.
5. **Eleven monitors** with status/cert rules and **push endpoints** for the
   three pushers — then slice 2 becomes the pusher itself, unchanged.

### Acceptance test for slice 1 (the 502 case, real)

On `staging.example` with the pinned binary and a rendered test config, point one
endpoint at a Caddy route whose upstream port has nothing listening — a real
`502`:

1. within two intervals the endpoint is DOWN with a reason naming the status
   assertion, and **one email is in the inbox** (not merely a `202` from the send
   API — mail-provider queues, delivery is the claim);
2. a healthy endpoint beside it produces no email;
3. thirty minutes of sustained failure produces **no additional** email — this is
   also the re-fire behaviour the burst analysis leans on;
4. the test output records that the `502` is a complete HTTP response, i.e. the
   exact input a reachability-only monitor calls *up*. That sentence is the proof
   the new hard gate is met.

Then on `dev` after deploy: plant one failing push through the exposed path,
confirm the inbox, remove the artifact.

### D10, revised (the text the change should carry)

> Monitoring is **one prober on `dev`** (gatus, rendered from `surface.py`), **no
> agents anywhere**, a stdlib **pusher per target**, a **watchdog timer on
> `apps`**, and **one channel** (email). Two stacks on two providers bought
> nothing but two notification paths to the same phone; the second sender is a
> script, not a product. The public status page is **deferred**; the prober's UI
> stays on loopback and only two paths are routed to it.

### Still owed before the change is written

- **`surface.py`'s supervision lie** for `storefront-app`/`storefront-admin` (declares
  `"none"`, unit is installed and enabled). R3, the pusher's unit list and any
  restore read that declaration, so it is step 0 of the change, not a nit.
- **`BRIEF.md`'s `dev` role line** says "the public status page"; it now needs
  the deferral recorded beside it, or the brief contradicts the fleet twice.

## Sources

Upstream facts come from: the gatus README, `config/config.go`, `config/web/web.go`,
`watchdog/external_endpoint.go` and `api/api.go` at tag v5.38.0 (fetched
2026-11-07); the v5.38.0 release metadata (`assets: []`); the Debian ITP thread
for #1106537; beszel's README and
`/guide/{network-monitors,heartbeat,systemd,healthchecks}`; uptime-kuma's README
at `master`; healthchecks' v5.0.3 release and pricing page; and `apt-cache policy`
on `dev.example.com` for the Debian 13 package list. Every fleet fact is marked
with the command that produced it in `README.md`.

The 2026-11-08 additions come from: `docs/research/monitoring/{nezha,mail-provider}.md`
and `docs/research/providers.md` — upstream docs (`nezha.wiki/en_US` incl. the
services and notifications pages, both repos, the v2.6.1 release metadata,
`nezhahq/scripts`), `mail-provider.app`'s API docs / pricing / terms / OpenAPI, and
the cloud-b and cloud-a API references — each cited inline in those files.
