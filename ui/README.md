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

## Keys

`j` / `k` next and previous node · `enter` open detail · `esc` close · `?` legend.
Deep link: `#/node/<target>`.

## Layout of the code

- `src/data.ts` — fetch with mock fallback; content-type checked (dev targets answer HTML with 200).
- `src/graph.ts` — topology from `nodes[]` and `edges[]`; dagre layout, rank-stable.
- `src/components/` — canvas and node cards, detail drawer, status strip, banner, legend.
- `src/format.ts` — the health and risk vocabulary and the age/UTC formatting.
- `src/types.ts` — the payload shapes, as the API serves them.
