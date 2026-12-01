# Verdict — the route for the tools dashboard

Task 2.1 of `openspec/changes/tools-dashboard/`. The evidence is in
[`route-a-console.md`](route-a-console.md), [`route-c-containers.md`](route-c-containers.md),
[`route-b-and-references.md`](route-b-and-references.md) and
[`measure-disk-memory.md`](measure-disk-memory.md). The pick is the owner's (task 2.2), not
this file's.

## Recommendation: **Route A — a tools panel inside the fleet console, in the console's existing idiom (no Tailwind, no shadcn)**

> **Revised after the owner's four answers (2026-11-23).** The owner leans Route B and has
> answered each objection in the table below. Three of the four objections are withdrawn; the
> one that survives is **where B runs and how it reaches the data**, not whether B is viable.
> Read this section as the first pass, then "The owner's four answers" for what changed.

### Why

1. **Design D-3 #2 is the reason the panel exists, and Route A is the only route that clears
   it without inventing a rendering engine.** "Disagreements first" is a *computed verdict* in
   the console — `console_data.health()` ranks `contradicted > silent > degraded > ok` once,
   and the ring, the node card and the banner all reuse it. **No container has a first-class
   disagreement state** (`route-c-containers.md` § The disagreement question): Homepage's
   conditional colouring is disabled on exactly the widget arbitrary data would use; Glance
   and Homarr push the logic into Go-template / JSX code; Dashy has no conditional colouring.
   On Route C the generator could only bake a disagreement into *text*, and the ordering would
   be the generator's own severity engine hidden in a config file.
2. **Cheapest plumbing, and no new hosting.** The payload, the three delivery tiers, the
   freshness vocabulary and the declared-vs-observed table idiom already exist
   (`route-a-console.md` §2). The panel is ≈ **270–400 lines across 5 files, no new
   dependency** — versus a second app or a container plus a generator.
3. **Route B's cost is a second app that nothing watches.** `home.example` is in
   `surface.NO_PUSHER`, has no reverse proxy and no prober, so an app there dies silently
   (`route-b-and-references.md` § What it costs to keep alive). A read-only page does not
   justify that.
4. **Route C's cost is a second source of truth, or the generator *is* the app.** The hinge is
   the ~40-line generator; without it Homepage/Glance/Dashy drift from `surface.py` within a
   month, and **Homarr cannot be driven from a generated file at all** (database + UI).
5. **Every route needs the same new observation first.** None can show "declared tag vs
   running", per-stack disk, or memory: `observe.py`'s `docker` fact reads `Names|Ports` only
   (`route-a-console.md` §3, `measure-disk-memory.md`). The route decides only where the
   projection is **drawn**; the data work is identical.

### The trade, named

Route A puts the panel in an app that deliberately has **one design language**: the UI stays
hand-rolled CSS and ReUI's primitives are unused. That is the price of not adding Tailwind +
shadcn as a second language (`route-a-console.md` §4). If the fleet ever wants a
component-library UI, Route B is the clean start — but it is a second app to host, deploy and
keep alive for a page that only reads.

### Rejected

- **Route C — the containers.** Cheap to stand up and a real *tool*, but it cannot rank a
  disagreement above `ok` (D-3 #2), Homarr fails the generated-file test outright, and without
  the generator it is the second source of truth this repository keeps refusing. The four are
  still worth keeping as a **feature reference** — the same lesson `route-b-and-references.md`
  §1Panel records: per-app resource usage, an "an update exists" indicator at the row level, a
  click-to-detail drawer.
- **Route B — the standalone app.** Cleanest with Tailwind + shadcn + ReUI, but a second app on
  a box with no pusher, no proxy and no prober, for a read-only page.

## The prerequisite this names

Extend `observe.py`'s `docker` fact — memory per container, and the declared-tag-vs-running
fact — and add per-stack disk, before or with the panel. D-3 row 1 needs them, no route
supplies them, and `measure-disk-memory.md` shows per-stack disk is not a plain `du`: the
image layers are in `/var/lib/containerd`, not the declared `data-root`.

## One decision this leaves open, and does not make

**The console's diagram layer.** Route A reuses the console, which draws with XYFlow. Two
alternatives were researched (`route-a-console.md` §5–6), and they trade differently:

| | Licence | React binding | Layout + edge routing built in | Bundle |
|---|---|---|---|---|
| XYFlow (in use) | MIT | native | no — adds `@dagrejs/dagre`, edge geometry hand-rolled | ~56 kB gz |
| Flowinger | MIT | native (React Flow's own API) | no — still feeds `x`/`y` from dagre | ~21–39 kB gz |
| maxGraph | Apache-2.0 | **none** | **yes** | ~166 kB gz |
| VisuallyJs | **Commercial**, per seat | native | **yes** | not measured |

maxGraph would absorb `graph.ts` and dagre, but it is imperative DOM beside React 19 (a
StrictMode hazard) and rewrites `nodes.tsx`. VisuallyJs is technically the best fit — React node
components *and* built-in layout and routing — but it is **commercial**: a paid per-seat licence,
a watermarked public build, a private registry and licensee credential in the build, and a
six-month-old 1.2.x product. **Keep XYFlow unless a spike shows otherwise.** This is a separate
question from the tools panel and is not part of this change — but if the owner is willing to pay
for the diagram layer, VisuallyJs is the one to trial; and **Flowinger** is the lowest-effort
experiment (it keeps React Flow's API, so the swap is a change of import) against the
least-proven dependency (two months old, 0 stars, one author) — the one to try in a spike if
bundle size ever becomes the reason, not to adopt on current evidence.

## Route A versus Route B, in one place

The owner ruled out Route C, so the pick is between these two. They are the **same data work**
either way; they differ in four things:

| | **Route A — a panel in the console** | **Route B — a standalone app** |
|---|---|---|
| Where it lives | the existing `ui/` app, one more view beside the topology | a **second** Vite + React app — served by the console's FastAPI, or on `home.example` as a tool (compose + permit) |
| What it is built with | the console's hand-rolled CSS idiom — no component library | Tailwind + shadcn + ReUI from the first commit |
| Where the data comes from | the console's own process: `console_data.payload()` over `/api/fleet` / `/api/nodes/*` — live, with the bundle/mock tiers | the same **standard endpoints** (`/api/health`, `/api/meta`, `/api/fleet`, `/api/status`, `/api/nodes/{target}`) — or a static export if B runs on its own copy |
| New hosting | **none** | **none** if served by the console's FastAPI; a compose stack + `LAN_SERVICES` permit if on `home` |
| "Disagreements first" (D-3 #2) | free: reuse `console_data.health()`'s computed rank | must be re-implemented or copied |
| UI ergonomics | bespoke: ~270–400 lines of hand-rolled components and CSS | a data grid, stats and timeline come off the shelf |
| Design languages in the fleet's UIs | **one** | **two** |

**In one sentence:** A is *one app with two views and nothing new to host*, sharing the console's
data, health ranking and CSS; B is *a second app with a nicer component-library UI*, reading the
same standard endpoints. Served by the console's FastAPI, B adds no hosting at all — it is a
second app in the code, not in the fleet. A wins on coherence; B wins on UI ergonomics and on
being the open-source child app's first form.

## The owner's four answers, and what they change

The owner read the table above and answered each row's objection. Three are withdrawn; one is
the real question. Recorded here so the next reader does not re-argue them.

1. **"Maturity" — withdrawn as an objection, with a correction.** The owner's app is itself young
   and agentic-developed, so Flowinger's youth is the same kind of bet. The correction: **XYFlow
   is MIT and free** — the "commercial" part is an optional Pro subscription for extra examples
   and support plus a visible attribution request that is a suggestion, not a licence condition.
   There is no commercial show-stopper. If the owner would rather not deal with the vendor's
   upsell at all, **Flowinger** is a genuine MIT swap (same API, ~21–39 kB gz, no runtime deps,
   two months old, 0 stars) — a deliberate risk, not a defect. The diagram layer stays a separate
   decision; it does not choose the route.
2. **"Its own JSON" — withdrawn.** B does not need bespoke JSON. It consumes the console's
   **standard endpoints** — `/api/health`, `/api/meta`, `/api/fleet`, `/api/status`,
   `/api/nodes/{target}` — in line with the repo's verbs. What that sharpens is the network
   question: those endpoints are served by the console's FastAPI on the Mac, so B must reach
   them (see the hosting options below).
3. **"A copy that ages" — withdrawn as an objection; recorded as a deliberate trade.** The owner
   says the copy ages alongside the app, under control. That is true when B and the app are
   released together. The future open-source product — a child of this app — would ship as a
   docker-compose deployment; the fleet's own copy is the same build, so the ageing is bounded
   by the release cadence, not by a forgotten export. The owner has not named it and has asked
   that no name be recorded.
4. **"Re-implemented" — accepted as a feature.** B means custom components tailored to the app,
   with mobile responsiveness later. That is the point of B, not a cost to argue away.

**What survives:** B is viable and cheap *if* it does not need a second box to watch. The only
open question is hosting and the network path to the console's endpoints. Three options:

| Hosting | What it costs | What it buys |
|---|---|---|
| **B served by the console's FastAPI on the Mac** | nothing new to host; the app is a separate Vite build, served as static files by the server that already runs | no network path, no second box, no `LAN_SERVICES` permit; B is "a second app" in the code, not in the fleet |
| **B on `home` via compose, consuming the console API over LAN** | a compose stack, a permit, a runbook, and the console bound to the LAN (D31 says dev hosting is a later change) | B lives on the tools host; the console must be up for B to work |
| **B on `home` with its own copy of the data** | a feed (pull from the Mac or push to `home`) and the copy ages | B is independent of the console at runtime; the child-app compose path |

The first is the cheapest and the one that removes the "second app nothing watches" objection
entirely. The second and third are the child-app path — right when B becomes a product, not for a
read-only page the fleet runs today.

## What the pick unlocks

Task 2.2 records the pick in `docs/BRIEF.md`. If **A**: the panel's anatomy against D-3 (the
row, the ordering, the empty and unobserved states, the disagreement emphasis); wireframes
through `@pencil` before any `.tsx`; then a second change for the implementation, sized to
Route A. If **B**: the same anatomy, plus the hosting choice above — and the implementation
change is sized to a standalone app, with the child-app compose deployment as a later change, not
this one.

**The pick, 2026-11-23:** the owner chose **B**, served by the console's FastAPI on the Mac —
recorded as D45 in `docs/BRIEF.md`. The recommendation above was A; the owner's reasons are in D45.

## Sources

- `route-a-console.md`, `route-c-containers.md`, `route-b-and-references.md`,
  `measure-disk-memory.md` (this folder).
- `openspec/changes/tools-dashboard/design.md` (D-1…D-5) and `tasks.md`;
  `docs/research/stacks/CHECKLIST.md`.
