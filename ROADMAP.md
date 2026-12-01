roadmap_through: 2026-11-28-project-agent-skills

# Roadmap

Intent only: what is next, what is waiting, what is refused. What *exists* is generated into
[`STATUS.md`](STATUS.md) from the specs and the archive; behaviour is the specs' business, and neither
file restates it. Research verdicts stay in `docs/research/`; decisions in `docs/BRIEF.md`.

`uv run python status.py` fails while `roadmap_through` above is not the newest archive's folder name.
When you archive a change, copy that name here in the same commit — that is the seal.

## Next

- **The dashboard's annotation pass.** The screens are built and archived — subjects, topology and
  logs, served by the console's service under `/dashboard/`. Their visuals are iterated on the
  running page through **Agentation** (the owner's call of 2026-11-23, task 4.4 of the archived
  change, and why no wireframes were drawn). What waits on it is the honest residue: the contrasts
  that exist only in forced screenshots today — a live disagreement, an overdue job, an incomplete
  cost — have never been seen against real data. Source:
  `openspec/changes/archive/2026-11-23-fleet-dashboard/` § 4.4, `docs/research/dashboard/`.
- **Open-source release prep** — the docs half is settled: docmd over an authored `docs/public/`,
  a standard-library deny-list guard, GitHub Pages, and the first CI workflow carrying the
  existing suite. The split itself is the work, because `docs/` is internal. Source:
  `docs/BRIEF.md` D33, `docs/research/devdocs/`.

## Waiting on a measurement or a call

- **DNS hosting move** to Cloudflare + octoDNS, DNS-only, `shop.example.org` staying at Romarg —
  researched 2026-11-10, deferred to late December after the renewals by the owner's call
  2026-11-13. Source: `docs/research/dns/`.
- **Desktop shell** — deferred 2026-11-14 until the console's phase two lands; **half that trigger is
  met**: the event log landed 2026-11-23 (`archive/2026-11-23-console-event-log`, `GET /api/events`
  and `/api/schedule` with the store behind them), and the plans API has not. Tauri 2 leading,
  `--app`/PWA as the kept fallback, Electrobun the named challenger.
  Source: `docs/BRIEF.md` D34, `docs/research/desktop/`.
- **Declared assertions as a sixth drift category** — the FleetDM round's C3 is milestone-sized
  and needs its own decision before a change is opened. Source:
  `docs/research/fleetdm/findings.md` § C3.
- **`znserver`** — verdict is *adopt* for single-user notes (`docs/research/stacks/znserver.md`);
  the pick stays here until the owner chooses it against the rest of the self-hosted list.
  Source: `docs/briefs/stacks-candidates.md`.
- **`portfolio.example.org` hosting** — undecided; the project is in infancy. Source:
  `docs/BRIEF.md` § Open questions.
- **Renaming the `server-inventory` capability** — its name keeps the retired noun that retired
  `tool-stacks` (D46), and a capability path cannot move, so the rename is a retirement of 24
  requirements rather than a word. Left in place by the owner's call, 2026-11-23, with its trigger
  stated: a second capability rename, or a decision. Source:
  `openspec/changes/archive/2026-11-23-stacks-contract/` § design D-1.

## Refused

- **A git hook that deploys a project on push** — a hook would execute on a push, and every
  execution sits behind a reviewed deploy file an operator planned first (D2). Answer given
  2026-11-15 by project onboarding, which plans the change and leaves the deploy a recorded task.
  Source: `openspec/changes/archive/2026-11-15-onboard-project-deploys/` § D2.
- **A second tracker, or a second hand-written plan** — two sources of truth for one person. This
  file carries intent and `STATUS.md` carries the derived state; a stale seal is the reminder.
  Source: `openspec/changes/archive/2026-11-17-publish-project-status/design.md` § D1, § D7.

## Wishlist — on the list, nothing decided

- **Dashboard controls and authenticated users** — explicitly wishlist in D45: the dashboard is
  read-only in this phase, a click is not a reviewed deploy, and publishing it anywhere but the
  workstation is a declared change to the surface. Source: `docs/BRIEF.md` D45,
  `archive/2026-11-23-fleet-dashboard/`.

The first two carry no source but the retired plan's own backlog, readable at
`git show b4c5a22:docs/PLAN.md`.

- **A changelog from the commit log** via the changelog skill.
- **A security risk analysis** of the fleet as it now stands.
- **Self-hosted personal stacks** — a bookmarks manager, `znserver`, whiteboards, a personal task
  app: consolidated 2026-11-11, nothing picked, no target assigned. Source:
  `docs/briefs/stacks-candidates.md`.
