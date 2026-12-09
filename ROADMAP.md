roadmap_through: 2026-12-08-filebrowser-quantum

# Roadmap

Intent only: what is next, what is waiting, what is refused. What *exists* is generated into
[`STATUS.md`](STATUS.md) from the specs and the archive; behaviour is the specs' business, and neither
file restates it. Research verdicts stay in `docs/research/`; decisions in `docs/BRIEF.md`.

`uv run python status.py` fails while `roadmap_through` above is not the newest archive's folder name.
When you archive a change, copy that name here in the same commit — that is the seal.

## Next

- **The fleet's first unattended-patch reboot, and the cadence after it.** Since 2026-12-01 a
  point release installs itself (D15), so a new kernel arrives on the timer and a pending reboot
  is the normal state between reboots rather than the aftermath of a hand-run upgrade. What it
  needs: a plan that names the reboot order, a canary on a disposable target, and the owner's
  words for the customer target. Source: `openspec/changes/archive/2026-12-01-widen-unattended-origins/`.
- **Kernel and header cleanup.** Old kernel images on `apps` and `vault.example`, and the
  `linux-headers-amd64` meta on targets that build no module. No longer correctness — a header
  set is a count, not a page, since kernel build inputs stopped being actionable — so this is
  disk and honest numbers. Source:
  `openspec/changes/archive/2026-12-01-security-watch-kernel-signal/`.

- **The merged app's visual pass.** The console and the dashboard are one app (D53), so the
  iteration that was to happen on `/dashboard/` belongs to `#/` — and it stays the owner's call,
  with the Agentation MCP parked since 2026-12-01 until it resumes. The states it exists to judge
  — a live disagreement, an overdue job, an incomplete cost — no longer need a live failure to be
  seen: `docs/design/merge/make-data.py` names each insertion and the merge's mock draws them.
  `dashboard-annotation-pass` was archived as superseded on 2026-12-04 for exactly this reroute.
  Source: `openspec/changes/archive/2026-12-04-dashboard-annotation-pass/`,
  `docs/research/dashboard/`.
- **Console features from Kelso — an explore starting point.** Not a change yet: the Kelso round's
  eight takes, to be sifted in explore mode into what is one change, what is separate, and what the
  read-only console refuses on principle. The material, in value order: a `{subject, problem, fix}`
  feed over drift, prober and backup findings; **questions as data** (an approval or a missing value
  as an object — target, risk class, plan reference, files written — that both the console and an
  agent render); a job row that says `detached` when a task outlives the observer, beside the
  `interrupted` `tasks.py` already records; an attention count in the chrome; persistent memory, CPU
  and disk gauges once `facts.py` collects the two missing facts; per-verb JSON parity; a route's
  exposure as a row; and a derived per-target identity mark that stays out of the health and risk
  palette. Source: `docs/research/console/kelso.md` § *The concrete takes*.
- **The console's written direction — an explore starting point.** Kelso keeps a visual direction
  every page follows literally; ours is spread between a `styles.css` header, `Help` and habit.
  Explore whether the console should have one written file of its own: the density and type rules
  worth porting (short rows, mono for data, folded cards with a summary line, counts in the chrome)
  and the encodings that must stay ours — health as a word first, risk as a frame, the diagram as
  the centrepiece — while refusing Kelso's light card skin, its charts, and anything that makes the
  console a second control path. Shares its trigger with the merged app's visual pass above: that
  pass judges states, this decides the rules it judges against. Source:
  `docs/research/console/kelso.md` § *What to be careful of*.
- **Open-source release prep** — the docs half is settled: docmd over an authored `docs/public/`,
  a standard-library deny-list guard, GitHub Pages, and the first CI workflow carrying the
  existing suite. The split itself is the work, because `docs/` is internal. Source:
  `docs/BRIEF.md` D33, `docs/research/devdocs/`.

## Waiting on a measurement or a call

- **DNS hosting move** to Cloudflare + octoDNS, DNS-only, `shop.example.org` staying at Romarg —
  researched 2026-11-10, deferred to late December after the renewals by the owner's call
  2026-11-13. Source: `docs/research/dns/`.
- **A delegated subtree under `dev.example.com`, served by the fleet** — deferred
  2026-12-08 by the owner's call: it will be approached together with the move to a
  professional domain hosting provider, not as a separate registrar practice. The mechanism
  is already drafted in `dev-subdomain-delegation` (Knot on `dev`, a zone derived from
  `surface.ROUTES`, `53/tcp`+`udp` admitted only there); the change waits for that move.
  Source: conversation 2026-12-08, `docs/runbooks/dns.md`.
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

- **Browser-based setup and administration, driven by the agent.** Some steps have no API worth
  scripting and are handed over as clicks — the object store's console, a GitHub App form, a
  registrar. `https://playwriter.dev/` or a similar agent-driven browser would let the agent do
  them and prove the result instead of describing it. Nothing evaluated; the trigger is the next
  setup step a browser would unblock. Source: `docs/runbooks/board.md` § *The two steps that needed
  a person* (2026-12-04).
- **A changelog from the commit log** via the changelog skill.
- **A security risk analysis** of the fleet as it now stands.
- **Self-hosted personal stacks** — a bookmarks manager, `znserver`, whiteboards, a personal task
  app: consolidated 2026-11-11, nothing picked, no target assigned. Source:
  `docs/briefs/stacks-candidates.md`.
