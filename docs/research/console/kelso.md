# Kelso — features and interface, read as inspiration

Read 2026-12-05 from `nepthar/kelso` `main`: `README.md`, `docs/manifest.md`,
`docs/volumes.md`, `docs/install.md`, `docs/roadmap.md`, and the `kelso-ui`
bundle's `README.md` and `visual-direction.md`. **Not installed, not run.**
Claims below are `[verified: file, main 2026-12-05]` unless marked.
Repository metadata `[verified: GitHub API, 2026-12-05]`: created 2026-07-23,
Apache-2.0, Python, 5 stars, 0 forks, 0 open issues, latest tag `v1.0.1`,
pushed 2026-12-03.

Not a candidate for install, and not a comparable product: Kelso is a
**single-machine self-hosting platform**, where ours is a **fleet console over a
declaration that already exists in git**. What it is good for is the same thing
Nixopus was: a precise description of an adjacent product's feature list and,
here, of an unusually opinionated admin interface.

## What it is

Apps are bundles — a `manifest.toml` (plus files, or one `.klso.md`) that says
what containers to run, what storage kinds they need, what the operator must
fill in, and what may be reached. Kelso generates the compose project from the
manifest and the operator's one-time system layout. `kelsod` is the daemon:
starts apps at boot, runs cron, records metrics, serves an admin socket. The
CLI (`kelso load/start/stop/update/backup/restore/net/...`) and the web UI are
both clients of that socket `[verified: README.md, install.md]`.

Three design choices worth naming before the comparison:

- **The manifest is the runtime.** There is no declared-vs-observed gap to
  show, because the declaration *generates* the unit. Drift, as this
  repository defines it, is not a category Kelso has.
- **The escape hatch is announced, not refused.** `[run.<unit>.compose]` takes
  any docker option; keys Kelso does not model are shown on the app's access
  card as `DANGER`/caution items, at load and in the UI
  `[verified: manifest.md § Free-form docker options]`.
- **The UI is the control plane.** It is as privileged as `kelsod`: it opens
  the admin socket and can run every verb. One password, a signed cookie, a
  CSP with no inline anything, fixed-window rate limits, an Origin check
  `[verified: kelso-ui/README.md]`.

## The interface, concretely

Server-rendered Jinja, no client framework and no build step; one script per
behaviour `[verified: kelso-ui/README.md]`. Sidebar sections **Manage** (Apps,
Repos, Routes, Volumes, Backups, Cron) and **Host** (Overview, Activity, Logs,
Shell, Cleanup, Settings); the sidebar foot carries running/attention counts
and CPU/Mem/Disk bars; every page is header bar + cards
`[verified: visual-direction.md § Page frame]`.

The parts that are genuinely better than most dashboards:

- **Names for states, not colours.** A status is a 7px square and one or two
  lowercase words. `ok`, `ink` (attention), `warning`, `danger`, `ink-3`
  (stopped), with the rule that attention-yellow is a *fill* and never text
  `[verified: visual-direction.md § Status]`. Their five words map almost
  one-to-one onto our `ok / degraded / contradicted / silent` — evidence that
  we named the same axis, not a reason to rename ours.
- **"Needs attention" is a number in the chrome**, on the Apps row and the
  sidebar foot, not something you find by opening a page.
- **Density as a rule, not a taste.** 13px UI text, 12px mono data, 23px
  buttons, 3px corners, 3px row padding, tabular numerals, no shadows, no
  gradients, no pure white `[verified: visual-direction.md § Type/Sizes]`.
- **The job dialog.** Start/Stop/a command runs in a dialog with one state bar
  (status, note, elapsed), output folded while running and *opened on failure*,
  Close becoming primary when it ends
  `[verified: visual-direction.md § Jobs]`.
- **A host identity mark.** Three OKLCH stripes derived from the instance id,
  the only decoration and the only colour without a status meaning, so hosts
  are told apart in a screenshot `[verified: visual-direction.md § Racing
  stripes]`.
- **Folded cards** for rarely-read sections, with a one-line summary in the
  title strip (`4 volumes, 119.5 MB`, `1 of 1 running`) and "do not show a card
  only to say it is empty" `[verified: visual-direction.md § Single app]`.

## Against our five

| Our feature | Their equivalent | Take |
|---|---|---|
| **F1** diagram of VPSes + local target | none — one host, a sidebar and per-app pages | **Their absence validates our centrepiece.** The one idea worth taking is the **identity mark**: a deterministic per-target motif, so a node is recognisable across screenshots. It must not reuse our health or risk colour channel — a small stripe/notch in the node chrome instead of a hue. |
| **F2** click a node → target info | **Overview** (Host): CPU, memory, disks as time-series tracks, plus persistent bars in the sidebar foot | **Take the persistence, not the charts.** Three thin gauges that answer "is this box full" from every screen. Memory and CPU are still the two facts `observe.py` does not collect (`features.md`, `nixopus.md`); this is the second product that puts them first. |
| **F3** monitoring status | container healthchecks read from docker; a yellow count for "needs attention"; `kelsod reachable` square beside the version | **Take the two placements**: attention count in the chrome, and *reachability of the data source itself* shown separately from the data. Our `StatusStrip` already does the second for the prober; the first is cheap and missing. |
| **F4** event feed (backups, alerts, planned actions) | **Activity** page: each run with output and exit code; cron run history; `detached` after 5 minutes; planned `kelso problems --json` = one `{subject, problem, fix}` feed | **Take the triple and the job row.** `{subject, problem, fix}` is our drift finding plus a remediation link, and `detached` is a distinct state we do not have: `tasks.py` records `interrupted` when the job ended, but a job that keeps running after the console stopped watching is neither a success nor a failure. |
| **F5** agent integration | docs written for agents and printed by a verb (`kelso agent-help write-app`); `--json` on query verbs; structured `ConfigRequest` JSON on exit 2; roadmap's `--plan` on state-changing verbs | **Strongest overlap in the whole document.** Our plan-then-execute is their `--plan`; our gap is **questions as data** — a refusal that needs a human should emit an object (target, risk class, plan, what it writes, what is missing), not prose. Their exit-2 `ConfigRequest` is the same move for input. |

## Against our essentials

- **Freshness on every panel** — impossible for them and therefore absent:
  their data is live because `kelsod` is the source. Their one honesty
  affordance is the reachability square. Ours must keep `collected_at`; their
  design is a reason not to adopt "live" as an assumption anywhere.
- **Backups as a dead-man's switch** — a nightly job, `kelso backup` showing
  where they go and how the last run went, and `require_mount` refusing to
  write when the linked destination is not mounted. That last line is the one
  to copy in spirit: **a capture whose destination is absent is a refusal, not
  a warning**. Our equivalent is the object-storage push; show destination
  reachability beside the last success.
- **What a backup holds** — their best paragraph: data volumes, the bulk
  volumes you turned on, the bundle it was loaded from, config and secrets;
  restoring puts all of it back "as it was at the moment it was backed up"
  `[verified: volumes.md § What a backup holds]`. Their universal stop-copy-start
  is exactly the trade our per-capture `kind` refuses to make universal: on the
  customer target, uptime outranks a frozen copy. Ours is the stronger model;
  their *disclosure* of contents is still worth showing per target.
- **Planned vs actual** — absent by construction, and it is the screen that
  makes our console not a Kelso clone.
- **An action runner that plans first** — their plans exist as objects but are
  only exposed via the roadmap's `--plan`; the reviewed deploy file is stronger
  than a dialog. Take the job UI, not the permission model.
- **One event log, two readers** — they have the audit/activity record and an
  agent-facing JSON surface per verb, which is the same instinct applied
  per-command instead of per-feed. Our single feed is simpler; the per-verb
  `--json` parity is worth checking against the console API (see take 6).
- **Certificates and DNS** — route providers, an `admin` flag that keeps a
  route off the default provider and out of mDNS, and "published nowhere" as a
  real state `[verified: manifest.md § routes]`. Take the **exposure row**: per
  route, where it is published and whether it is admin, rather than a link to
  a proxy dashboard.
- **Deep links** — server routes, not a hash API; nothing to take beyond what
  `#/subject/<kind>/<name>` already gives.
- **Keyboard-first** — not addressed at all. Ours stays ours.

## Features they have that we deliberately do not want

| Their feature | Why not here |
|---|---|
| An app catalog / repos / one-click `kelso start` | A second declaration, installed by the UI. Our stacks backlog ends in a reviewed decision, not a button. |
| The web Shell, container shells, log viewing with retention | D22: output is streamed, never stored; a terminal in the console is a second privileged path into the target and bypasses `tasks.py`. |
| Secrets generated at load, encrypted, never returned by the API; recovery phrase | Credentials here are root-only files with an operator-held copy. **Their rule — never returned by the API or shown in the UI — is the standard to hold**, and a name/mode/rotation row is the most we should ever render. |
| The free-form compose escape hatch with DANGER cards | Our escape hatch is a reviewed deploy file; the lesson is the *display*: an undeclared effect should be a labelled caution with its line, which is what a drift finding already is. |
| Auth gateway, shared databases, sleeping apps, resource limits, webhooks, self-update | Each is a decision this repository has already made elsewhere; none belongs to the console. |
| Time-series analytics (Hour…Year tracks) | Out of scope by `features.md`. If that changes, their shared-axis "tracks plus Activity lane" is the pattern to copy, not a chart library. |

## The concrete takes

Ordered by value to us. Each names the source and the work.

1. **`{subject, problem, fix}` per finding.** One feed over drift, prober state
   and backup state: the subject, the sentence, and where to go (deploy file
   line, runbook, or "manual by policy" for DNS). Kelso's roadmap item is the
   same shape. Mostly derivation from `drift.py` output; the new part is a
   stable `fix` link per finding kind.
2. **Questions as data.** When a plan needs approval or a value is missing,
   emit an object — target, risk class, plan reference, files written, what is
   missing — and let the console and the agent both render it. This is F5's
   real gap and the one item that changes the API rather than the UI.
3. **The job row.** A task as status word + elapsed + exit code, output folded
   while running and opened on failure. If it can outlive the console's view,
   say so as `detached` instead of letting `running` rot; `interrupted` is only
   for a job that ended.
4. **Attention count in the chrome**, per target and fleet-wide, from drift
   findings, always visible — Kelso's yellow badge is the cheapest version.
5. **Persistent resource gauges** in the frame, once `facts.py` collects
   memory, CPU model/cores and uptime; three thin bars, no charts.
6. **Per-verb JSON parity.** Every figure the UI renders should have the same
   value on the API and in a `--json` verb, so an agent never scrapes prose.
   Kelso added this incrementally and called it a roadmap item; we can make it
   a rule.
7. **Exposure per route**: provider(s) it is published through, admin flag,
   loopback/LAN/internet, and "published nowhere" as a state — not a link to
   the proxy.
8. **A per-target identity mark** — deterministic, derived from the target
   name, carried in the header and the node chrome, never in the health or risk
   palette.

## What to be careful of

The interface is the *opposite* aesthetic — light, warm, Proxmox-dense, no
graph — and it is right for its job: one host, an operator clicking verbs.
Ours is a dark, read-only, diagram-first console where colour already carries
health and risk. Porting the skin would collide with both encodings; porting
the **rules** (density, status words, folded cards, chrome counts) costs
nothing and makes the console read faster.

The feature list is a checklist, not a roadmap. Kelso's thesis is that the
platform owns the host; ours is that the declaration is reviewed in git and the
console only reads. Anything on their list that makes the console a second
control path — catalog, shell, secrets, self-update — is out on principle, not
on effort.
