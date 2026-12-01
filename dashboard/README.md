# Fleet dashboard

The console's second React app (design D-2). It is built by Vite and served as static files
by `console_server.py` from this bundle's `dist/`, beside `ui/dist`. Read-only: it renders
what `/api/*` returns and never writes to a target.

## Run

```bash
cd dashboard
bun install --frozen-lockfile
bun run dev           # vite on 127.0.0.1:5173; /api is proxied to 127.0.0.1:8770
bun run build         # writes dist/
bun run typecheck     # tsc --noEmit
```

In dev, `/api` goes to the console service on loopback, exactly as `ui/vite.config.ts` does,
so one service is the only backend. With the service down the proxy answers `502` and the
screen shows the fetch error — there is no sample to fall back to and none is shipped.

## Preview

`var/dashboard-preview/` is gitignored and holds screenshots of the running app against the
live service:

- `subject-sheet.png` — the shell with a subject's sheet open
- `subject-grid.png` — the subject grid
- `logs-view.png` — the logs view: the feed, its coverage, and the schedule
- `logs-empty-fresh.png` — the feed with nothing in the window and a fresh refresh (a fact)
- `logs-gap.png` — **forced**: a store whose last refresh is old and could not read two sources,
  and a job past its threshold. The live service keeps its store fresh, so the gap states cannot
  be produced on demand; the payload was stubbed in the browser to photograph them
- `topology-view.png` — the topology: every subject, and what the fleet copies where
- `topology-sheet-open.png` — the topology with a subject's sheet open, and the graph framed
  clear of it

## The shell

`src/App.tsx` is the shell: a **classic sidebar on the left**, the view in the middle, and a
**detail sheet on the right**.

```
src/
  App.tsx                         the shell: the routes, the views, the sheet
  route.ts                        the hash routes (see below)
  subjects.ts                     the payload contract and the vocabulary
  events.ts                       the feed and the schedule: the contract and the words
  fleet.ts                        the console's nodes and edges: the contract
  components/
    FilterChip.tsx                the one filter chip both views use
    shell/AppShell.tsx            the sidebar and the inset
    subjects/SubjectGrid.tsx      the grid
    subjects/cells.tsx            the cells
    subjects/SubjectSheet.tsx     one subject, in full
    subjects/SubjectFilters.tsx   the kind filter and the name filter
    logs/LogsView.tsx             the feed, its coverage and the schedule beside it
    logs/CoverageBand.tsx         what the store can answer, and what it cannot
    logs/EventFeed.tsx            one line of the feed
    logs/SchedulePanel.tsx        the jobs and their thresholds
    topology/TopologyView.tsx     the graph
    topology/TopologyCanvas.tsx   the canvas: the cards, the edges, the framing
    topology/graph.ts             the model: the layout and the edge geometry
    topology/nodes.tsx            the cards
    topology/TopologyLegend.tsx   the key to the picture
```

**The sidebar** is navigation and nothing else: `Subjects` is the grid, `Topology` is the graph
and `Logs` is the feed. All three are real.

**The sheet** shows one subject in full: every comparison with both sides and its verdict, the
lifecycle and the source that named it, the cost parts and the memory figure labelled a point
sample, the capture record, the observation, the reasons, and the runbook path the subject owns.
It inherits the grid's vocabulary exactly — a differing pair gets the same solid contra rule and
tinted band, an unknown pair the same dashed silent rule and muted *not observed* — so the
sheet is the grid's answer, not a second drawing. The grid may clip; the sheet must not: the
sheet's table gives every value a column wide enough to hold it whole.

**It is still a view.** No control anywhere stops, starts, deploys, upgrades or captures
anything. The sidebar entries navigate, the sheet opens and closes, and the filters narrow what
is on the page. Nothing else.

### The routes

The console's own idiom: `ui/src/App.tsx` uses `#/node/<target>`, so the dashboard uses a hash
route of the same shape, and a subject can be linked.

| Address | What it shows |
|---|---|
| `#/subjects` (or no hash) | the subject list |
| `#/topology` | the topology |
| `#/logs` | the event feed and the schedule |
| `#/subject/<kind>/<name>` | that subject's sheet, open over the view you are in |

Every navigation is a history entry, so **the back button closes the sheet** — the console
keeps its drawer open with `replaceState`, which was the wrong trade for a page whose sheet is
meant to be dismissed. Closing the sheet by its own button pops the entry it pushed, so the
history does not grow a second time. A deep link to a subject the payload does not hold opens
the sheet and says so (`No subject at this address`) rather than silently showing nothing.

A subject's address does not name the view it is opened over: the sheet is an overlay and the
reader stays where they were, so clicking a node in the topology keeps the graph on screen and
opens the sheet on top of it. A link pasted from elsewhere lands on the subject list, which is
the default view.

## The subject view

`src/App.tsx` renders the **subject view**: one row per subject the fleet declares — a target,
a stack, an app or an instrument — with the declaration beside the observation (design D-3).
`src/subjects.ts` reads the `subjects` key of `GET /api/fleet` and holds the vocabulary;
`src/components/subjects/` holds the cells, the filter, the grid and the sheet.

**The order is the fleet's.** `console_data.subjects()` already sorts the rows by the
fleet's own health rank (`contradicted > silent > degraded > ok`, then kind, then name).
The dashboard never re-sorts: every column is unsortable, no sorting state is held, and the
rows are handed to the grid in the order they arrived. The kind filter and the name filter
narrow that order; they do not rearrange it.

**Declared beside observed.** Every row's *declared beside observed* cell lists the pairs the
projection can answer on both sides — the image tag declared against the tag running, the
state against the container's, a port against the permit that admits it and the listener that
answers, a capture declared against the capture rendered. Each pair is drawn as
`field  declared → observed  verdict`, and a pair whose verdict is `differs` is the emphasis:
a solid rule and a tinted band in the fleet's disagreement colour, the observed side in that
colour, and the word `DIFFERS`. A pair whose verdict is `unknown` is **not** the same thing
and is drawn differently: a dashed rule in the fleet's absence colour, the observed side in
muted italics reading *not observed*, and the word `UNKNOWN`. The pair's source
(`observe.py`, `the rendered scope`, `surface.LAN_SERVICES`) is printed where it matters —
on a pair that disagrees or could not be looked at.

**The clipped cell, resolved.** The grid's pair cell used to truncate a long value and say
nothing about it. It does not any more: **the values are allowed to wrap**, so a declared
image tag is whole, and the field name wraps at its own spaces (`served at` /
`files.example.net`). Nothing is hidden behind an ellipsis. The sheet is still the place where
a long value gets the most room — it has a column for it — but the grid no longer lies about
what it cut. The one value that is still elided in the grid is a lifecycle's `source:` path
(it is a summary column, and the sheet prints it in full); it carries the full value as its
hover title.

**The states that must never be confused.**

| State | How it reads | Where |
|---|---|---|
| empty — the declaration holds nothing | `nothing declared` | a subject with no pairs and no captures |
| unobserved — nobody looked | `not observed` | a subject with no observation, an unknown pair's observed side |
| dormant — declared, stopped | a dashed `DORMANT` chip, with the marker's source named | a parked stack, still a row |

A target has no lifecycle state, and says so (`no lifecycle state`); that is a fact about the
kind, not a collection that failed, so it does not read *not observed*. A target's captures
are the fleet's own record of that target's data, and are read as such; a subject's captures
are how many it declares and whether the target was given them.

**Cost.** A stack's disk is a per-stack cost, not a fleet total, and the parts are visible:
the bind directory, the image and the container's writable layer. When `cost.complete` is
false the row says `incomplete` and shows the parts it has with the missing one marked *not
measured* — never a smaller total. A memory figure is labelled **point sample**: it is one
moment of `docker stats --no-stream`, not an average.

**It is a view.** There is no control that stops, starts, deploys, upgrades or captures
anything, and no button that suggests one. The only controls are the kind filter, the name
filter, the sidebar and the sheet — all of which change what is on the page and nothing in the
fleet.

### The three payload states

They never read alike, and all three are on the screen's own terms:

| State | What the screen says |
|---|---|
| the fetch failed | `Could not read /api/fleet — …` |
| the payload has no `subjects` key | `subjects not in this payload` |
| the payload's `subjects` is empty | `No subjects declared — the declaration holds no target, stack, app or instrument.` |

A payload row the reader cannot make sense of is counted and reported, never dropped in
silence.

## The logs view

`#/logs` reads two endpoints and shows them side by side: the feed from `GET /api/events` and
the schedule from `GET /api/schedule`. `src/events.ts` holds the contract and the words;
`src/components/logs/` holds the view.

**The feed** is newest first, one line per event: its kind, when it happened (the stamp and the
age), its target and subject, its detail, and its **resolution** where it has one. A resolution
answers "what clears this", so it is printed on its own line in the `ok` colour — never folded
away behind a disclosure the reader has to guess at.

**Computed and mirrored read differently.** A **computed** line is a transition the console
worked out: it carries the console's clock, and it is drawn as a chip, because it is the
console's own judgement. A **mirrored** line was kept by a source that has its own history: it
keeps that source's clock, and the source (`tasks`, `gatus`) is named beside it. The view says
the rule once, above the feed, and the header counts both kinds.

**Coverage is part of the answer, not a footnote.** It sits in a band at the top of the feed, and
three different facts live there and never read alike:

| State | What the band says |
|---|---|
| `coverage` is `null` — the store has never been wired | *"The event store has never been wired. There is no feed to read — this is not an empty one."* |
| the feed is empty and the last refresh is **fresh** | `QUIET` in the `ok` colour: *"nothing has happened since …, and the store refreshed … ago. This is a fact, not a silence."* |
| the feed is empty and the last refresh is **stale** | `GAP` in the `silent` colour: *"the feed is empty because the store last refreshed … ago … Nobody has looked, so this says nothing about the fleet."* |

"Fresh" means the last refresh is within five minutes (`REFRESH_FRESH_SECONDS` in
`src/events.ts`); the service refreshes its store every minute, so five minutes is five missed
ticks. A feed that is **not** empty but is stale says so too — `BEHIND`, in the `silent` colour —
because the feed may be missing what has happened since.

**`partial` is a gap, not silence.** When the last refresh could not read a source, the band
names it where the reader is looking at the feed: *"the last refresh could not read statuses,
snapshots. The feed has a hole where those sources' events would be; what is here is what could
be read."* Not a tooltip, not a footnote.

**The schedule panel** is the fleet's own cadences, with the thresholds the service reads from
`drift.DEFAULT_*` — so the panel cannot contradict `drift.py`. Per job: its name, its target, its
last attempt and its age, its outcome, and its threshold. A job past its threshold is a
disagreement and is drawn the way a differing pair is drawn in the subjects grid: the same solid
contra rule and contra band. A job inside its threshold is drawn plainly. The panel's own header
number is the count of overdue jobs.

**Read-only, and honestly so.** There is no control that clears, dismisses, prunes or refreshes
anything, and no button that suggests one. The feed is read; the tick that fills the store is the
service's. The view re-reads the endpoints every minute — a read, not a tick, and not a write.

**The filters are the service's.** The target, the kind and the window are applied by the
service (`since`, `target`, `kind`, `limit`), not by the view: the store keeps 90 days and the
service's `limit` is the authority on what the feed can hold. The view asks for the window it
wants to show.

## The topology view

`#/topology` draws the fleet's shape: every declared subject, where it lives, and what the
fleet copies where. `src/fleet.ts` reads the console's `nodes` and `edges`; `src/components/
topology/graph.ts` lays them out and draws the edges.

**Every subject is drawn, and nothing is invented.** The payload's `nodes` cover only the
targets and the two externals, so the stacks, apps and instruments come from `subjects`, and the
edge that ties one to its target is **the subject's own `target`** — a value the declaration
already holds. The four families of edge are:

| Family | From | To | Drawn as |
|---|---|---|---|
| `routes` | the internet | a target | solid, `--edge-routes` |
| `capture` | a target | the repository | dashed `7 5`, `--edge-capture` |
| `mirror` | a target | the mirror | dotted `2 4`, teal, with the words *cache, not a copy* |
| `runs-on` | a subject | its target | a dotted **curve**, `--edge-runs-on` |

The first three are the payload's own edges and keep their kinds. The fourth is new, and it is
distinguishable from all three by its shape as much as by its stroke: the other three are
orthogonal, and a dozen orthogonal elbows in the same gap would draw one bus and read as a
chain — which is right for *one* relationship (the capture bus into the repository, the mirror's
trunk) and wrong for a dozen separate ones. The mirror keeps the console's rule and the
console's words: a cache, not a copy, printed on the edge.

**Health is a word first.** A target's card carries `node.health` — the console's own judgement,
so the two payloads cannot disagree about a target in the picture — and a stack or app's card
carries its subject's health. The word is printed with the same rule the grid uses, and the
card's left border repeats it: a silent target is dashed violet, an ok subject a hairline
green. The legend carries the four words and the four edge families, as a strip under the canvas
rather than a panel over it — a legend that covers a card is a legend that hides the thing it
names.

**The layout is deterministic.** Dagre lays the graph out over the payload's own order, so the
same declaration draws the same picture and a change in the drawing means a change in the
fleet. The console's rule is kept where it applies: a mirror is a cache of the repository, not a
stage before it, so the mirror's capture edge is drawn but left out of the ranking and the
mirror sits beside the repository instead of one column past it. A capture whose source shares
the repository's column loops around it, because there is no side to come in from.

**The edges are ours, not the renderer's.** They are hand-computed SVG in flow coordinates,
drawn in a `ViewportPortal` above the cards — the renderer draws the cards and the pan and the
zoom, and the relationships are this app's. That is the console's arrangement (design D-5), and
it is why the renderer cannot route them.

**The canvas refits when the sheet opens.** The console refits when its drawer opens, because
the drawer takes width from the canvas. The dashboard's sheet is an overlay: the canvas keeps
its size and the sheet covers its right, so the same need is met by framing the graph into what
is still visible — the viewport shifts and zooms out, and the graph stays whole beside the
sheet instead of half of it sitting underneath. The framing uses the layout's own bounds, so it
does not depend on the renderer having measured anything.

**Read-only.** Pan and zoom, and nothing else: the nodes cannot be dragged, connected, selected
or deleted, and no control anywhere stops, starts, deploys or captures anything. Clicking a
node opens the subject sheet — the same sheet, the same route, no second detail panel. The two
externals (`internet` and `repository`) are not subjects, so they are not clickable: there is no
sheet to open for them.

## The fleet's tokens

The health and risk colours are this fleet's own information design (design D-4), not a
shadcn palette. `src/index.css` names them once, in `:root`, and maps them into the Tailwind
theme as `--color-contra`, `--color-silent`, `--color-degraded`, `--color-ok` and
`--color-mirror`; the console keeps the same five in `ui/src/styles.css`. The surface is the
console's too (dark, dense, one operator reading it daily), expressed through the shadcn
tokens so the base components and the grid agree.

Health is a word first. The colour repeats the word, and so does the rule's shape — solid for
a disagreement, dashed for an absence — the way the console draws it. The `data-verdict`
attributes that carry that rule live in the **utilities** layer, not the components one: a
utility that touches the same border (`divide-*` sets `border-color` on every side) would
otherwise paint the rule over, and a rule that is not the fleet's colour is not a rule.

## Component base: shadcn/ui and ReUI

`bunx --bun shadcn@latest add @reui/data-grid -y` installed ReUI's data grid (a shadcn
registry, copied in — no runtime dependency of its own) and the shadcn components it needs.
The registry is registered in `components.json` as `@reui` → `https://reui.io/r/{style}/{name}.json`.

`bunx --bun shadcn@latest add sheet -y` and `… add sidebar -y` installed the sheet and the
sidebar block (`src/components/ui/sheet.tsx`, `src/components/ui/sidebar.tsx`,
`src/components/ui/tooltip.tsx`, `src/hooks/use-mobile.ts`).

**The sidebar block works here, with one setting.** `Sidebar` is rendered with
`collapsible="none"`, which is the branch that draws a plain in-flow column of
`--sidebar-width` — a classic fixed sidebar, no rail, no off-canvas, no mobile sheet. The
collapsible modes and the cookie were not wanted: the dashboard has no mobile story yet (D45
defers it) and the sidebar does not change shape while it is open. It still needs the
`SidebarProvider` around it, because `Sidebar` reads the provider's context for the width.

**The sheet needed one class to be wide enough.** The registry's own width is
`data-[side=right]:sm:max-w-sm`, and a plain `sm:max-w-[48rem]` loses to it: the data-variant
is the more specific selector, so the sheet stayed 24rem wide and the values wrapped into
fragments. The fix is to match the modifier exactly — `data-[side=right]:sm:max-w-[48rem]` —
so the two rules have the same specificity and the later one wins.

The grid is TanStack Table v9. Two things about it are worth knowing:

- **v9 asks every table to declare its features.** `dataGridFeatures` is the ready-made
  bundle; `useTable({ features: dataGridFeatures, columns, data })` is the call. The v9
  paginated row model always slices, so a grid that renders every row asks for
  `manualPagination: true` — which is what the subject grid does, because the page shows
  every subject.
- **Three vendored files needed a one-line change to typecheck here.** This project's
  `tsconfig.json` sets `noUnusedLocals` and `noUnusedParameters`, and the registry's files
  declare a few bindings they never read (`data-grid-table.tsx`: `rowId`, `table`, and the
  `TData` of `DataGridTableHeader` and `DataGridTable`; `data-grid-table-dnd.tsx`: the
  `TData` of `DataGridTableDnd`). The changes remove the unused binding and nothing else —
  no behaviour, no rendered output. They are the only edits to registry files, and they exist
  because the gate is `tsc --noEmit` over `src`.

The rest of the screen's vocabulary — the health words, the verdicts, the absence wording,
the byte and age formats — is hand-rolled in `src/subjects.ts` and `src/components/subjects/`,
because no registry supplies the fleet's information design.

### The graph renderer: Flowinger, and which door

`flowinger@2.1.0` is the picked renderer (design D-5), and `@dagrejs/dagre@^3.1.3` is the layout
the console already uses. There is no second graph library and no second layout library.

**`FlowingerCore` with six features, not `ReactFlow`.** `ReactFlow` is the everything-on export:
it carries dragging, connecting, deleting, selection, a selection box, editing and the rest,
none of which a read-only graph can reach. `FlowingerCore` takes the features it is given, and
this canvas is given `edgePathsFeature`, `eventsFeature`, `panKeyFeature`, `zoomKeyFeature`,
`a11yFeature` and `smoothFeature` — the pan, the zoom, the cards and the accessibility, and
nothing that could change a node. Measured on this app (one chunk, gzipped):

| Build | raw | gz |
|---|---|---|
| the dashboard without the graph | 556,448 | **166,274** |
| with `FlowingerCore` + the six features | 678,508 | **206,843** |
| with `ReactFlow` (everything on) | 720,326 | **219,710** |

So the graph costs about **40 kB gzipped** through the smaller door and about **53 kB** through
the everything-on one — the difference between the two doors is roughly 13 kB in an app this
size, and 2.5 kB of it is the five features beyond the bare core. The smaller door is the one
that can be honest about what the canvas does: a feature the graph cannot use is code the
reader downloads for nothing.

Three things the spike found, kept here (design D-5):

- **`ReactFlow` takes no generic type argument; its `Node` does.** The node components are
  typed `NodeProps<Node<TopologyNodeData>>`.
- **`useReactFlow` must be called inside the canvas.** The refit is a child of the canvas, the
  console's `Refit` pattern, because the hook reads the flow's context and throws above it.
- **The renderer draws the cards; the edges are ours.** They are hand-computed SVG in a
  `ViewportPortal`, in flow coordinates, above the cards.

## Dev-only guard

`agentation` (design D-6) is mounted for the build → run → annotate → edit loop and **must
never ship**. The guard is a build-time one, and it is the same rule as `ui/public/mock`:

- `vite.config.ts` sets `copyPublicDir: false`, so no `public/` sample ships; and
- `src/main.tsx` imports `./devtools` **only inside `if (import.meta.env.DEV)`**. Vite replaces
  `import.meta.env.DEV` with `false` for a production build, so Rollup drops the dynamic import
  and the whole `devtools` module — every string in it — from `dist/`.

There is no `<Agentation />` in the app tree; it is mounted into its own element by
`src/devtools.tsx`, which is imported only from that branch. The guard itself was not touched.

Verify after a build — both must find nothing:

```bash
cd dashboard && bun run build && grep -rin agentation dist; echo "exit=$?"   # exit=1
```

`src/devtools.tsx` is the only file that imports `agentation`, and no built asset references it.

## Install shape (shadcn init, 2026-11-23)

Confirmed against shadcn CLI `4.23.0`, not the archived research. `shadcn@latest init -b radix`
(the preset prompt has no flag short of `-p`/`--preset`; `Nova` was accepted) produced:

- `components.json`: `style: "radix-nova"`, `tailwind.config: ""` (empty for v4),
  `tailwind.css: "src/index.css"`, `baseColor: "neutral"`, `cssVariables: true`,
  `iconLibrary: "lucide"`, `rsc: false`, `rtl: false`, `menuColor: "default"`,
  `menuAccent: "subtle"`, and the usual `@/…` aliases.
- CSS entry `src/index.css`: `@import "tailwindcss";` then `tw-animate-css`,
  **`shadcn/tailwind.css`** (a file inside the `shadcn` package), and
  `@fontsource-variable/geist`, plus `@custom-variant dark`, `@theme inline`, and `:root`/`.dark`
  OKLCH tokens.
- Dependencies it added: `radix-ui` (the unified package, not `@radix-ui/react-*`),
  `lucide-react`, `class-variance-authority`, `cn`, `tw-animate-css`,
  `@fontsource-variable/geist`, and **`shadcn` itself as a runtime dependency** (because the CSS
  imports `shadcn/tailwind.css`). `src/lib/utils.ts` is `export { cn } from "cn"` — the `cn`
  package, not a hand-written `clsx` + `tailwind-merge`.
- `src/components/ui/button.tsx` is created by `init`; `card` was added with `shadcn add card`;
  `sheet`, `sidebar` and `tooltip` came with the shell, and `use-mobile` with the sidebar.

The Geist font and the `radix-nova` preset are the CLI's defaults, kept as the verified base.
The dashboard's own surface and the fleet's five hues replace the preset's light `:root` in
`src/index.css`, and `src/main.tsx` puts the `dark` class on `<html>` so the base components'
dark variants apply — the app has no light mode, and the operator reads it daily.
