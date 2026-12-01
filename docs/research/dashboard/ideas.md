# Ideas collected for the tools dashboard

The good ideas from the research, written down so they survive the session that found
them. This is not a spec and not a plan: it is the backlog of things worth stealing,
each with where it came from and what it would cost. Route B won (D45, `docs/BRIEF.md`),
so the "in scope" column means "in scope for the Route B build".

Statuses: **adopt** (do it in the build), **consider** (decide when the screen is drawn),
**reject** (named so it is not re-argued).

## From 1Panel — the field list and the affordances

1Panel is GPL-3.0, and its model — its own firewall, its own app store, its own
package management — is the opposite of a declared surface. The features are still the
best list of what a fleet operator expects to see. Source: `route-b-and-references.md`
§ 1Panel.

| Idea | What it means here | Status | Cost |
|---|---|---|---|
| **Hover-detail on host facts** | CPU model, cores, load, memory, uptime, disk type beside the headline number | adopt | 3 cheap facts in `observe.py` (memory, CPU model/cores, uptime) |
| **Disk as used/total with type and filesystem** | The 60 GB budget reads as "38.2 of 60 GB"; name the mount and fs | adopt | fields already observed, one join |
| **Row-level "update exists" badge** | Declared image tag vs running image tag, as a badge on the row — the declared-vs-observed concept as an affordance | adopt | needs the declared tag in the projection; `docker ps` gives the observed one |
| **Per-container CPU and memory on the row** | Not in a drawer — on the row, so a runaway stack is visible at a glance | adopt | `docker stats --no-stream` (~2.0 s, needs root); one point sample, so label it as such |
| **Detail drawer on click** | Inspect/stats/logs precedent; the drawer is where the long tail goes | consider | drawer + route or panel state |
| **Audit taxonomy** (operations, logins, port rules) | The categories are the drift findings; the *log lake* is not | consider | taxonomy only; D22 forbids the lake |
| **Batch start/stop/upgrade buttons** | Buttons that change state | reject | D-3.4: read-only |
| **App store / one-click install** | A second declaration outside git | reject | the surface is declared in `surface.py` |
| **Its own firewall / WAF** | A hardening layer on a `local` box | reject | D37: honesty, not defence |

## From h6082 — architecture lessons

`manihindrich/h6082` is GPL-3.0-or-later, a single-file stdlib Python server with a
markdown data model. It is a reference, not a dependency. Source:
`route-b-and-references.md` § h6082.

| Idea | What it means here | Status | Cost |
|---|---|---|---|
| **Hardened container as the default** | `read_only`, `cap_drop: ALL`, `no-new-privileges`, `mem_limit`, `pids_limit`, tmpfs for writable paths, pinned digest | adopt | a compose skeleton the next stack copies |
| **Update-safe split: app in the image, content in a volume** | An update replaces the app and nothing the operator owns | adopt | image + bind mount discipline |
| **Read-only as a first-class mode, not a fork** | One build, a flag that refuses writes | consider | the panel is read-only by construction; relevant only if a write path appears |
| **Thin server, pure projection** | Keep the projection pure and the transport thin — the repo already does this (`console_data` / `console_server`) | adopt | already the pattern; keep it |
| **SSE for "a snapshot was committed"** | Refresh the page when new data lands instead of polling | consider | one endpoint; only if polling proves noisy |
| **Strict CSP with per-response nonces** | No inline script from data | consider | server-side header work |
| **A markdown/Toml config as the data model** | Grep-able, diff-able, no database | reject for this build | the data is the declaration, not a config file |

## Diagram layer — three candidates beyond XYFlow

The diagram layer is a separate decision from the panel (D45 leaves it open). Source:
`route-a-console.md` § 5–7.

| Candidate | Licence | What it buys | Status |
|---|---|---|---|
| **XYFlow** (in use) | MIT | React-native, 39k stars; edge geometry hand-rolled | keep |
| **Flowinger** | MIT | React Flow API-compatible import swap, 3× smaller bundle, undo/export as free entry points; pre-1.0, one author | consider — spike only |
| **maxGraph** | Apache-2.0 | Built-in hierarchical layout and orthogonal edge routing — would absorb `graph.ts` and dagre; no React binding, imperative DOM beside React 19 | consider — only if the hand-rolled edges become the pain |
| **VisuallyJs** | **Commercial**, per seat | Technically the best fit (React node components + built-in layouts/routing) | reject — seat licence, watermarked evaluation build, private registry |

## From the fleet's own findings

| Idea | What it means here | Status | Source |
|---|---|---|---|
| **Disagreements first** | Order by contradicted → silent → degraded → ok; the disagreement is the reason the page exists | adopt | D-3.2 |
| **"Never told" vs "told nothing"** | An absent observation is its own state, not a zero | adopt | D-3.3 |
| **Per-stack disk is assembled, not `du`'d** | bind dir + image size + writable layer; a raw `du` of the data root double-counts overlay mounts | adopt | `measure-disk-memory.md` |
| **The dormant stack must be drawn** | `docker ps` omits an exited container; `books-rag` would vanish from a naive page | adopt | `route-b-and-references.md` |
| **A point sample is labelled as one** | `docker stats --no-stream` is a moment; CPU reads 0.00% on a fresh sample | adopt | `measure-disk-memory.md` |
| **`data-root` does not hold the images** | Docker 29's containerd store keeps layers in `/var/lib/containerd`; the declared `data-root` holds metadata only | separate finding | `measure-disk-memory.md` — a change of its own, not this build |

## Not to be forgotten

- The panel's bar is D-3, not a mock's beauty: ordering, empty states, and the
  disagreement emphasis are the deliverable.
- Route B serves from the console's FastAPI on the Mac — no new listener, no
  `LAN_SERVICES` permit, no reverse proxy on `home`.
- The child app's name is deliberately not recorded (D45).
