# What the console renders — source by source

Written 2026-11-12 by reading the repository, not by designing a schema. The
point: **four of the five features already have their data**; the console is
mostly a projection plus one event store.

## 1. The declaration — `surface.py`

| Block | Contents today |
|---|---|
| `TARGETS` | 4 hosts; `risk` (customer / internal / scratch), `provider`, `os`, `arch`, `resources`, `role`, `address`, and `mirror` on one |
| `ROUTES` | 11 public hostnames → target + upstream (`port` or `file`) |
| `DEPLOYMENTS` | 6 entries; `shape` (static/process/container), `exposure` (public/internal/absent), `supervision`, `unit` for two |
| `DATA` | per deployment: `persists_state` and the paths |
| `BACKUP` | per deployment: the captures, each with a `kind` (`sqlite`/`files`/`quiesced`/`archive`) |
| `SECURITY` | per declared stack: `feed`, `version`, `verify` |

This is the only place "what should exist" is written, and it is reviewed in git.
The topology's nodes and edges are derivable from it — no hand-drawn diagram.

## 2. The observation — `snapshots/<target>.json`

Per target, refreshed by `observe.py` (read-only on the target, writes only under
`snapshots/`): `collected_at`, `disk_used_percent`, `kernel`, `os`,
`reboot_required`, `upgradable`, `units`, `listeners` (address/port/protocol),
`firewall` (backend, defaults, incoming allow-list, rule count), `sshd`,
`sshd_source`, `env_files` (path → mode only), `etckeeper`, `served_hosts`,
`docker`, `risk`, `target`, and `backup` — `last_attempt`, `last_success`,
`result`, `bytes_added`, `scheduled.{last_attempt,last_pass,last_result}`,
`check.{last_attempt,last_pass,last_result}`, `drill`, `error`.

Everything the "target info" and "monitoring status" features need is here.
Note the date hazard: the committed snapshots were collected 2026-11-10, so a
console built today would show 48-hour-old facts — a freshness field is not
decoration, it is correctness.

## 3. The judgement — `drift.py`

Five reporting categories, no resolution: **undeclared**, **missing**,
**exposed**, **stale**, **unbacked** (plus security, unit, env-file and firewall
findings). Run today it prints 14 findings — six exposed UDP listeners on
`staging`/`apps`/the customer target, eight stale backup/mirror ages.

This is the fleet's most valuable screen: a node's colour should be its *drift*,
not a ping. Nothing else in the self-hosted market knows "declared but not
deployed" or "unbacked persistent state".

## 4. Liveness — gatus on `dev`

`monitor_config.py` renders from `surface.ROUTES`: one HTTP endpoint per declared
hostname (11 today, probed over `https://<host>` with a status assertion and a
168-hour certificate-lifetime condition), plus **three external push endpoints per
target** — `backup`, `host`, `security` — each with a heartbeat interval, a
failure threshold and an alert block. gatus carries its own JSON API
(`/api/v1/endpoints/statuses`) and a memory store that empties on restart, which
the rendered config already notes.

Open question for the console: whether to read that API directly or to re-derive
status from the push timestamps the targets already hold.

## 5. Actions taken — `var/tasks.db`

`task` (id, started, finished, command, mode, status, exit_status, summary),
`task_target` (target, result, changes), `task_event` (sequence, kind, detail).
Written by `tasks.py run -- …`; read by `tasks_view.py`, a terminal view.
Live now: one store on the workstation, outside the fleet.

## 6. Planned work — `openspec/changes/`

Six open changes (`close-recovery-gaps`, `evaluate-tool-candidates`,
`git-second-copy`, `monitor-fleet`, `security-watch`, `upgrade-and-reboot`) with
`tasks.md` checkboxes and `proposal.md`. Unchecked tasks are the honest "future
actions" feed; `docs/PLAN.md` milestones are the coarse version.

## 7. The contract — `skill/SKILL.md`

56 lines: read-only verbs, the risk table, and a "never" list. A console that
offers actions must encode the same table, or it becomes a way around the rules.

## What does not exist yet

| Gap | Consequence |
|---|---|
| No single fleet document | the topology must be assembled from five sources; a renderer is required either way |
| No event log across sources | `task_event` covers operator runs only; backups, alerts and drift transitions have no shared record |
| No freshness contract | each snapshot has `collected_at`; nothing aggregates "how old is what I am looking at" |
| No read API | gatus has one; the rest of the fleet state has none |
| No write path outside a terminal | an action from a UI has no audit trail unless it goes through `tasks.py` |

The middle three are the real work, and they are why "static JSON" and "small
service" are different bets rather than different preferences.
