# Stacks dashboard — what is running, is it declared, and what does it cost

**Question.** One LAN page that answers, per stack: what is running, is it declared, how much
disk and memory it holds, when it was last captured, and which runbook owns it — with
disagreements first.

**State.** Research complete, 2026-11-23. The change is
`openspec/changes/tools-dashboard/`; nothing is built and **the route is not yet picked** —
the recommendation is in [`verdict.md`](verdict.md) and the pick is the operator's (task 2.2).

**Why it came up.** On 2026-11-20 a declared capture sat unrendered for a day, a deploy
revived a dormant stack, and a container was stopped by a decision recorded only in prose.
Each was visible in a file and invisible at a glance. `home` now runs three stacks, one
dormant, with a fourth planned.

## The three routes

| | Route | What it costs | What it risks |
|---|---|---|---|
| A | **A panel in the fleet console** (`ui/`, Vite + React 19 + XYFlow, no Tailwind, no shadcn) | the data is already in `console_data`; the UI is hand-rolled, so ReUI means adding a second design language — or writing it in the existing idiom | a panel that looks like a bolt-on |
| B | **A standalone app** (Vite + Tailwind + shadcn + ReUI) | cleanest with the component library, and the one place its primitives pay off | a second app to host, deploy and keep alive |
| C | **A container** (`Homepage`, `Glance`, `Dashy`, `Homarr`) on `home` | ~40 lines of Python to render its config from `surface.py`, plus a compose file | without the generator it becomes the second source of truth this repository keeps refusing |

Route C is the only one that is a *stack* rather than a build; route A is the only one that
needs no new hosting; route B is the only one where `reui.io` is a natural fit rather than an
intrusion.

## What the data looks like today

| Fact | Source |
|---|---|
| a stack's definition | `stacks/<slug>/compose.yaml` |
| that it may listen | `surface.LAN_SERVICES` |
| that it holds state | `surface.FLEET_CAPTURES` |
| that the capture was rendered | `/etc/fleet-backup/scope.json` → `drift.py` (`unrendered`) |
| what runs and on which port | `observe.py` → `snapshots/<target>.json` (`docker`, `listeners`) |
| capture age | `/var/lib/fleet-backup/status.json` → `drift.py` (`stale`) |
| lifecycle state | `docs/runbooks/stacks.md` § Six states, and a `DORMANT` file |
| **disk and memory per stack** | **nothing collects it** — the one real gap |

## `reui.io`, measured once

A shadcn/ui registry: 1,265 free components and 27 custom primitives under **MIT** (Data Grid
on TanStack Table, Filters, Event Calendar, Kanban, Gantt, Timeline, Stepper, Trees), 687
**Pro** blocks behind a paid licence, and a **free MCP server with a documented OpenCode
setup**. Install copies source in (`shadcn@latest add @reui/<name>`), so there is no runtime
dependency. For this panel the free tier is enough — grid, stats, timeline. `[verified:
reui.io, 2026-11-20]`

## What the research found

Tasks 1.2–1.5 are done; these files are the evidence.

| File | What it settles |
|---|---|
| [`route-a-console.md`](route-a-console.md) | the console's cost of carrying the panel, and maxGraph versus XYFlow |
| [`route-c-containers.md`](route-c-containers.md) | Homepage, Glance, Dashy and Homarr, judged against `docs/research/stacks/CHECKLIST.md` |
| [`route-b-and-references.md`](route-b-and-references.md) | the standalone app's hosting cost, 1Panel's stealable features, and `manihindrich/h6082` as an architecture reference |
| [`measure-disk-memory.md`](measure-disk-memory.md) | what `docker stats` / `du` cost on `home`, and why per-stack disk is not a plain `du` |
| [`verdict.md`](verdict.md) | **the recommendation** — Route A — and what it unlocks |

The load-bearing finding: **no container has a first-class disagreement state**, and that is
the one thing design D-3 #2 exists to show. It is what pushes the recommendation to Route A.

## What settles it next

**The pick** (task 2.2) — one numbered decision in `docs/BRIEF.md`. Then the panel's anatomy
against D-3, wireframes through `@pencil` before any `.tsx`, and a second change for the build.
