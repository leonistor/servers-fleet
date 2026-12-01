# Verdict and open decisions

2026-11-12. Research only — nothing installed, nothing exposed, no declaration
changed.

## Decided (Inbox, 2026-11-12)

| Question | Answer |
|---|---|
| Backend in the first slice | **FastAPI (`uv`) + the SPA** |
| Slice one contents | **Topology + node detail + status + freshness** (read-only) |
| Agent surface | **API now, stdio MCP projection next phase** |
| Where it runs | **Workstation first**, `127.0.0.1`; `dev` as a later deployment change |

The change authored from this: `openspec/changes/archive/2026-11-12-fleet-console/`.

## Where the candidates land

| Candidate | Result |
|---|---|
| **tiko** as the console host | reject — no typed objects, tracker-only cards, no event ingestion; good MCP/REST, wrong product. At most a diagram layer (`./tiko.md`) |
| **Flet + Mermaid** | reject — Mermaid yields a picture, not clickable nodes; Flet's web target is a server-driven Flutter canvas. `mermaidx` is useful only as a server-side renderer (`./flet-mermaid.md`) |
| **Streamlit / Panel** | reject — rerun-the-script model, no graph story |
| **NetBox / Grafana / Komodo as console** | reject — each wants to own the inventory, and docker is banned on two of four targets |
| **Static SPA, Vite + React + React Flow** | keep — best topology UX, no runtime, no new listener |
| **FastAPI (uv) + that SPA** | keep — adds freshness, the event log, and the API both the SPA and MCP project onto |
| **NiceGUI** | keep as the all-Python fallback; same shape, weaker graph |
| **Beszel** | not a console; a cheap history/alert complement only if gatus's memory store is too forgetful |

## What the research changed versus the earlier round

1. **Age was not the problem; shape was.** tiko is genuinely good at agent-driven
   canvas editing — an MCP server, scoped write keys, idempotent element ids. It
   still cannot hold a typed target object or ingest an event.
2. **The Mermaid idea is a rendering idea, not an interaction idea.** Every route
   to Mermaid in a Python UI ends at an image. `securityLevel: loose` plus
   `bindFunctions()` is the only path to clicks, and it needs the injected SVG to
   be live DOM — which Flet's web target does not give you.
3. **Agent integration is the discriminating requirement, not the diagram.** MCP
   is specified around stacks, schemas, `isError`, and scope-varying `tools/list`;
   shipping targets (`mcp-grafana`, `kubernetes-mcp-server`) all keep the HTTP API
   canonical and project MCP onto it. A static JSON bundle can serve read tools but
   cannot carry guarded writes or audit.
4. **Nothing off the shelf is agent-first for four bespoke targets.** The pattern in
   2025–2026 is product-specific MCP servers. Ours would be the product.
5. **The fleet already has four of the five features' data**, including a drift
   engine and a task store — so the build is a projection plus one event log, not
   a monitoring stack.

## The architecture that falls out

- **Frontend:** Vite + React + React Flow, built on the workstation (D16 — `dev` is
  not a build target) and served by Caddy or by the app process.
- **One projection layer:** `fleet.json`-shaped data from `surface.py`, `snapshots/`,
  `drift.py`, `openspec/changes/`, plus gatus statuses and the backup block.
  Today's snapshots are 48 h old, which is the argument for a service rather than
  a build step.
- **One new store:** a unified event log (backup, alert, drift transition, task,
  plan). `tasks.db` becomes one writer, not the whole log.
- **Agent surface:** the same API, projected as a stdio MCP server inside this
  repository; reads open, writes annotated `destructiveHint` and refused on the
  customer target without an approval record (`./agent-integration.md`).
- **Exposure, if it is hosted:** a `paths` handle on `dev.example.com` pointing at
  a loopback port — the mechanism already used for gatus's two handles. Note the
  renderer cannot express `basic_auth` (`caddyfile.py` says so and refuses to
  guess), so auth has to live in the app, reading a hash from a declared env file.
  No new DNS record either way, because the hostname already resolves.

## The four decisions that shape the change

**D-a — where it runs.** A local app on the workstation (`127.0.0.1`, reads the
repo directly, reaches the targets over the SSH relationship that already exists) or
a service on `dev` (always on, reachable anywhere, needs app auth and a path
handle). The first is no exposure at all; the second is the only one that works
when the laptop is asleep.

**D-b — static or service.** Static SPA plus a generated JSON file (cheapest, stale
between runs, no actions, no event log) versus a small FastAPI service (freshness,
event log, action runner, MCP for free).

**D-c — slice one.** Diagram + node detail + status only; or also the event feed;
or also plan-first actions. The event log is the only new store, so it is the real
cost boundary.

**D-d — agent integration now or later.** Recommended now, because it is the same
API and it is the reason to build a service at all — but it can be a phase-2
deliverable without changing the shape.

## Recommendation

**A service, not a static bundle; hosted wherever D-a lands; slice one =
topology + node detail + status + freshness, phase two = event log + plan-first
actions, phase three = MCP.** The graph is a weekend; the event log and the write
path are the work, and they are also the parts no ready-made product will do the
way this repository requires.

## What would change the answer

- If the console must be readable on a phone while the Mac is asleep, D-a is
  settled for `dev` and app auth becomes mandatory in slice one.
- If a second operator ever appears, auth and per-caller audit move from "later"
  to "before writes".
- If gatus's memory store proves inadequate, Beszel earns a dossier — but as a
  complement, never as the console.
