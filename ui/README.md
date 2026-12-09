# Fleet console — interface

React Flow topology over the console API. Read-only: it renders what `/api/*` returns and
never writes to a target.

## Run

```bash
cd ui
bun install --frozen-lockfile
bun run build        # writes dist/ (served by console_server.py)
bun run dev          # vite on 127.0.0.1:5173; /api is proxied to 127.0.0.1:8770
```

With no service running, the interface falls back to `public/mock/` and shows a **MOCK DATA**
chip. Node detail never falls back while the fleet is live, so the two are never mixed.

`public/mock/fleet.json` is generated from the committed snapshots, never typed:

```bash
uv run python ui/make-sample.py   # rewrites public/mock/fleet.json from snapshots/
```

Run it when the payload's shape or the declaration changes. It builds with no prober, so
the sample says the probe source is not configured rather than inventing probe results.

## Routes

The hash is the route.

| Hash | Screen |
|---|---|
| `#/` | Overview — the band, what needs attention, the subjects by kind |
| `#/subjects` | Subjects — the ledger, narrowed by the filters |
| `#/subject/<kind>/<name>` | One subject in full |
| `#/targets` | Targets — the graph |
| `#/target/<target>` | One target, with its drawer open |
| `#/activity` | Activity — the feed and the schedule |
| `#/help` | Help — the words, the risk classes, the ages, the keys |

Any hash the app does not recognise opens the Overview. The retired `#/node/<target>` is
rewritten to `#/target/<target>` in the same history entry.

## Keys

Two keys, and only two.

- `/` — focus the ledger's name filter, on the Subjects screen only. It does nothing on
  any other screen.
- `esc` — close an open target drawer.

Row-by-row keyboard navigation is deliberately absent: this app is read in a glance, not
kept open all day.

## Layout of the code

- `src/data.ts` — fetch with mock fallback; content-type checked (dev targets answer HTML with 200).
- `src/graph.ts` — topology from `nodes[]` and `edges[]`; dagre layout, rank-stable.
- `src/router.ts` — the hash is the route; every hash gets one.
- `src/components/` — canvas and node cards, detail drawer, status strip, banner, overview, help.
- `src/content/vocabulary.ts` — the fleet's words: nouns, risk classes, health words, ages,
  the read-only rule and the keys. The overview and the help page both render this one copy.
- `src/format.ts` — the age and UTC formatting.
- `src/types.ts` — the payload shapes, as the API serves them.
