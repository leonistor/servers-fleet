# Flet + Mermaid

## Verdict

**Reject the combination** (2026-11-12). Each half is fine on its own; together
they produce a picture, not a console. Flet would give up the browser's event
loop for a server-driven WebSocket UI and then still need Mermaid's layout
re-drawn by hand to make nodes clickable.

## Flet, late 2026

- `v1.1.2`, released 2026-11-06; Apache-2.0; ~17.5k stars, ~355k downloads/month
  `[verified: github.com/flet-dev/flet/releases, pypi.org/project/flet]`.
- Python SDK builds a control tree; **Flutter renders it** on web/desktop/mobile.
  Web is a Flutter canvas, not a DOM `[verified: flet.dev]`.
- Two web models `[verified: flet.dev/docs/publish/web/]`:
  - **Dynamic** — `flet run --web` / `ft.app(...)` is FastAPI+Uvicorn; Python stays
    on the target and each browser tab is a `Session` over a per-tab WebSocket.
  - **Static** — `flet build web` ships Pyodide/WASM; Python runs in the browser.
- Behind Caddy: a plain `reverse_proxy localhost:8000` handles the `/ws` upgrade,
  but a **sub-path mount (`/fleet/`) is fragile** — `base_url`/`proxy_path`
  double service-worker paths and there are open/re-regressed bugs; use a
  hostname root `[verified: flet.dev/docs/publish/web/dynamic-website/hosting/,
  github.com/flet-dev/flet/issues/6310]`.
- Cost: a stateful Python process per viewer, every interaction a WebSocket
  round-trip, and a restart drops in-memory state
  `[verified: flet.dev/docs/publish/web/dynamic-website/hosting/]`. Fine for one
  operator on a 4 GB target; the cost is architectural, not RAM.

## Mermaid inside Flet

| Route | Reality |
|---|---|
| WebView embed | `flet-webview` lists Web support, but `load_html()` is **desktop/mobile only** — on web it takes a `url`/iframe, and real-site embedding fails as a grey rect/CSP in practice `[verified: flet-webview source, flet-dev/flet#6431]` |
| Community `flet_mermaid` | none exists in `awesome-flet`; the nearest are Dart packages (`flutter_mermaid`, `mermaid_flutter`) with no Flet wrapper `[not established: none found]` |
| Server-side SVG → `ft.Image` | works; `mermaid-cli` needs Node+Chromium (~170 MB), `mermaidx` does not (below) |
| Native Flet canvas | `Canvas` + `Stack` + `on_click` per node — clickable, but you hand-roll layout and hit-testing `[verified: flet.dev/docs/controls/canvas/]` |

The two repos the owner named are **not** embedding libraries:

- `hustcc/mcp-mermaid` (~649★, MIT) is an **MCP server for agents**: it validates
  a Mermaid source and returns base64/SVG/PNG, optionally via public
  `mermaid.ink`. Agent-side diagram generation; it renders nothing inside your
  app `[verified: github.com/hustcc/mcp-mermaid]`.
- `MohammadRaziei/mermaidx` (~82★, MIT, `pip install mermaidx`) runs real
  mermaid.js v11/v12 in embedded QuickJS/V8 with **no Node and no Chromium** and
  emits SVG/PNG/PDF/ASCII `[verified: github.com/MohammadRaziei/mermaidx,
  mohammadraziei.github.io/mermaidx]`. This is the useful one — as a
  server-side renderer, i.e. still a picture.

## The interactivity gap

Mermaid's `click` directive needs `securityLevel: 'loose'` or `antiscript`
(`strict` encodes HTML and kills clicks), and even then it binds hyperlinks or JS
callbacks that must be re-bound with `bindFunctions()` after the SVG is injected;
`antiscript` callbacks are buggy `[verified: mermaid docs/config/usage.md,
mermaid#5944]`. So every route above yields **an image with no Python callback**.
Only native Flet controls give per-node `on_click` — at which point Mermaid has
contributed nothing.

## Where Flet would still win

Pure-Python, one language, and `flet build` gives native desktop bundles if the
desktop/TUI side of the wishlist ever comes back
`[verified: flet.dev/docs/publish/]`. There is no TUI story in Flet — `flet-terminal`
embeds an xterm *inside* a GUI.

If the console must be single-language Python, **NiceGUI** is the better web
choice: FastAPI+Vue under the hood, `ui.echart` has a real graph series, and it
keeps a normal DOM and HTTP/WS model (`./stacks.md`).

## Sources

- `flet.dev/docs/publish/web/`, `/controls/webview/`, `/controls/canvas/`,
  `/docs/publish/`; `github.com/flet-dev/flet` releases, issues #6310, #6431.
- `github.com/hustcc/mcp-mermaid`; `github.com/MohammadRaziei/mermaidx`,
  `mohammadraziei.github.io/mermaidx/`.
- `github.com/mermaid-js/mermaid` `docs/config/usage.md`, issue #5944.
