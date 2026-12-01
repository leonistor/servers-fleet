# Nixopus — features, read as inspiration

Read 2026-11-15 from `FEATURES.md` on `nixopus/nixopus` master and the docs site
(`docs.nixopus.com`, API reference generated from their OpenAPI spec), plus the
repository listing. **Not installed, not run.** Every claim below is
`[verified: FEATURES.md, master 2026-11-15]` unless marked otherwise.

This is not a candidate for install. The install shape — `curl | sudo bash` as
root on a fresh dedicated VPS, its own Caddy on 80/443, its own Docker — is the
opposite of a surface declared in `surface.py` and rendered into a Caddyfile
(`../candidates.md`). What it is good for is the **feature list**: one of the most
complete public descriptions of a self-hosted fleet console, and comparing our
five features and essentials against it is cheaper than inventing the vocabulary.

## What it is

Go API (`api/`) plus a `view/` frontend, a docker-compose stack, an installer
script, AGPL-3.0-or-later, one-line install. Pre-1.0: latest tag
`v0.1.0-alpha.168` (2026-09-06), created 2025-02-21, ~1.5k stars, 19 open issues,
pushed 2026-11-15 `[verified: GitHub API, 2026-11-15]`. Hosted tier exists
(Nixopus Cloud); self-hosting claims full feature parity.

Its organising idea is that the agent — not a form — is the control plane: deploy,
add a domain, read logs, roll back, diagnose by conversation, with an
`auto-run tools` toggle for whether tool calls execute or wait for confirmation.

## Against our five (2026-11-12 shape)

| Our feature | Their equivalent | Take |
|---|---|---|
| **F1** diagram of VPSes + local target | live system dashboard, one screen, plus per-target metrics and "multi-target fleet" | **Adapt.** Their node is a *target*. Ours is a target → route → deployment, which is the thing that actually breaks. What is worth taking is that a node is clickable everywhere and the fleet is the landing screen, never a menu item. |
| **F2** click → target info | "System info card": hostname, OS, CPU model, core count, kernel, uptime; live CPU/RAM/disk/bandwidth | **Steal the field order.** `os`, `kernel`, `disk_used_percent`, `reboot_required`, `units` and the docker block are already collected; **memory, CPU model/cores and uptime are not** — three cheap new facts (`/proc/meminfo`, `/proc/cpuinfo` or `nproc`, `uptime -p`), not a redesign. |
| **F3** monitoring status | per-application HTTP/TCP checks with uptime % and response-time trend; proactive failure alerts; anomaly detection | **Partial.** gatus already asserts `[STATUS]`/`[BODY]` (`../monitoring/`); what they add is the check living on the app's own page. Take that placement, not the history charts — `features.md` keeps time series out of scope deliberately. |
| **F4** event feed | target events, deployment history, build and runtime logs, audit log, **schedule run history**, incident threads opened automatically from a failed deploy or critical check | **Steal the taxonomy, skip the threads.** Their event names are the operator's nouns: deployed, failed, recovered, changed, backed up. Their "schedule run history — see every past run with its outcome so you know if automation is working or silently failing" is D21 written by another product. |
| **F5** agent integration | MCP provider catalog (Supabase, GitHub, Linear, Sentry, Semgrep, custom), tool discovery and invocation, per-conversation model picker, auto-run toggle, repo→chat deep link, AI usage/cost per request | **Compare with `agent-integration.md`.** Ours is one API + an MCP projection + the audit. Their **auto-run toggle** is our plan-then-execute gate expressed as a preference — ours must stay per-target by risk class, which is strictly stronger. Their **@-mention context** is the right UX for "operate on exactly this node". |

## Against our essentials (`features.md`)

- **Freshness on every panel** — they show "real time" and, for metrics,
  time-range queries. No per-panel `collected_at`, because for them the data is
  always live. Our console reads committed snapshots, so ours must say when. Their
  model is a reason *not* to copy "live" as the default assumption.
- **Backups as a dead-man's switch** — they have scheduled backups, on-demand
  snapshots, a backup schedule, and "capture a backup right before a risky change
  so you always have a restore point". The last phrase is the best wording anyone
  has for what `deploy/retire.py` and the pre-retirement archive already do; it is
  worth showing as an affordance: last capture, next expected window, *capture
  now before this change*.
- **Planned vs actual** — absent. Their platform is the declaration; there is
  nothing to drift from. This is the one screen no product on the market has, and
  the reason our console is not a Nixopus clone.
- **An action runner that plans first** — their equivalent is the auto-run toggle
  and "cancel in-flight deploy". Not an approval gate; no risk classes.
- **One event log, two readers** — they have the audit log and per-object
  histories, and the agent reads them through MCP. Same instinct: the feed the
  human sees is the feed the agent reads.
- **Certificates and DNS** — auto-TLS via Caddy, DNS check endpoint, custom-domain
  verify. Ours is a manual-DNS policy (D7), so ours shows state and a runbook
  link, not a button.
- **Deep links** — repo→chat deep link is their version. Ours: `#/node/<target>`,
  `#/event/<id>`.
- **Keyboard-first** — not addressed at all. Ours stays our own.

## Features they have that we deliberately do not want

| Their feature | Why not here |
|---|---|
| Extension catalog: 20+ one-click services (Postgres, Redis, MinIO, n8n, Linkding, Beszel, Uptime Kuma, Excalidraw…) | A second declaration, installed by the console instead of reviewed in git. The stacks backlog (`../stacks/`, `docs/briefs/stacks-candidates.md`) is our version and it ends in a decision, not a button. Worth reading as *evidence of what people self-host*, not as a feature. |
| Chat-first control plane, incident threads, PR-raising agent | D3: the customer target needs approval in words, and reviewed deploy files are the only execution path. An agent that opens PRs into other repos is a different product. |
| Runtime log streaming, build logs, artifact downloads | D22: command output is streamed and never stored. The audit trail is the task record, not a log lake. |
| Slack/Discord/webhook fan-out, SMTP per org | D10: one channel, one sender. The one chosen is email through `mail-provider.app` (`../monitoring/mail-provider.md`), not a list of destinations. |
| RBAC, passkeys, step-up auth, teams, billing | One operator, four targets. The only detail worth keeping is the **API key row**: prefix, last-used, expiry — an honest way to show a credential without ever showing it. |
| Feature flags per org, self-update from the dashboard | The declaration and the deploy files ship changes; a console that updates itself is a second control path over the targets. |
| Draft/deploy-later, move app between targets, duplicate project | Deployments are declared, not assembled in a UI. |

## The three concrete takes

1. **The node detail as a fixed field list** (F2): the target name, OS and kernel,
   uptime, CPU model and cores, memory and disk with the unit, and the declared
   role. `observe.py` collects `os`, `kernel`, `disk_used_percent` and
   `reboot_required` today; **memory, CPU model/cores and uptime are three new
   facts** in `facts.py` — each a one-line command with a pure parser, the shape
   that file already holds. The rest is agreeing on order, and showing declared
   beside observed.
2. **Event names as the operator's nouns** (F4): `deploy.failed`,
   `check.recovered`, `backup.missed`, `config.changed`, `schedule.skipped` — each
   carrying an outcome, so a *missing* event is visible. Their incident threads are
   the wrong shape; their vocabulary is right.
3. **Schedule run history as a first-class panel** (F4): last run, outcome, next
   expected window, per scheduled job — the UI form of D21 ("a scheduled failure is
   not hidden by a manual success"). It is also the cheapest thing to compute:
   `status.json` plus the timer list.

## What to be careful of

Their feature list is a **checklist to read against our console**, not a roadmap
to adopt: it is a pre-1.0 product whose whole value proposition is owning the host.
Two of their ideas are already ours in a stronger form — plan-then-execute, and
"the declaration is the truth" — and one is ours alone — declared vs observed. The
rest is UX vocabulary, and vocabulary is free.