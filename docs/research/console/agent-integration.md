# Agent integration — what it should mean here

Researched 2026-11-12 against the MCP specification and two shipping reference
targets. The short version: the console and the agent should read **one API**, and
an MCP server is a thin projection of it, never a second implementation.

## The spec surface that matters

- Spec snapshot `2026-07-28`; **two transports** — stdio and Streamable HTTP
  (each message an HTTP POST to one MCP endpoint, replies as JSON or a
  request-scoped SSE stream). The old HTTP+SSE transport is removed
  `[verified: modelcontextprotocol.io/specification/2026-07-28/basic/transports]`.
- Auth is **optional and HTTP-only**: an OAuth 2.1 subset — bearer tokens,
  protected-resource metadata (RFC 9728), resource parameter (RFC 8707), and
  scope step-up through `WWW-Authenticate: … insufficient_scope`. Stdio servers
  should take credentials from the environment instead
  `[verified: …/basic/authorization]`.
- Tools: `tools/list` + `tools/call`, JSON Schema `inputSchema`/`outputSchema`,
  `structuredContent` plus a text mirror, and **two error classes** — protocol
  errors (JSON-RPC) versus tool-execution errors (`isError: true`, retryable by
  the model). `tools/list` **may vary by presented auth scope**
  `[verified: …/server/tools]`.
- Annotations: `readOnlyHint`, `destructiveHint`, `idempotentHint`,
  `openWorldHint` — hints, and clients must treat them as untrusted unless the
  server is trusted `[verified: …/server/tools, as used in n8n's and the
  reference filesystem server's tool definitions]`.
- Human-in-the-loop is a **SHOULD**, not a mechanism; enforcement is client-local
  plus server-side validation. The standard mechanisms are OAuth scopes, per-call
  tool-set filtering, and **elicitation** (`elicitation/create`, accept/decline/
  cancel; form mode must not carry secrets)
  `[verified: …/server/tools, …/client/elicitation]`.

## What shipping projects actually do

- **`grafana/mcp-grafana`** — official MCP over Grafana's HTTP APIs; stdio/SSE/
  streamable HTTP; opt-in tool categories (`--enabled-tools`), a `--disable-write`
  switch, per-tool RBAC mapping, Host/Origin validation, and context-window
  discipline (`get_dashboard_summary`, JSONPath property reads). Read stacks on by
  default, mutating tools gated `[verified: github.com/grafana/mcp-grafana]`.
- **`containers/kubernetes-mcp-server`** — a Go binary, not a kubectl wrapper;
  `read_only=true` and `denied_resources` as guardrails while saying plainly that
  **RBAC is the real access control**; toolsets to bound context; limit/continue
  pagination `[verified: github.com/containers/kubernetes-mcp-server]`.
- **`netboxlabs/netbox-mcp-server`** (Apache-2.0) and a community
  `MP-Tool/komodo-mcp-server` (GPL-3.0) exist. **No generic homelab-fleet MCP
  dashboard exists** — servers are product-specific
  `[verified: code search, 2026-11-12]`.

The shape they agree on: the HTTP API is canonical; MCP is a 1:1 mapping; writes
are opt-in and separately scoped.

## Principles that are documented, not invented

| Principle | Where it is written |
|---|---|
| Read-only by default, writes behind a switch and a scope | `mcp-grafana --disable-write`, `kubernetes-mcp-server read_only` |
| Dry-run as a tool, not a flag on a hidden action | Grafana's `validate_provisioning_file` returns create/update + structured validation errors |
| Structured input/output schemas | MCP `inputSchema`/`outputSchema`, `structuredContent` |
| Errors the model can self-correct from | `isError: true` versus JSON-RPC errors |
| Audit and logging of tool use | MCP logging capability; clients SHOULD log usage and validate results |
| Pagination for anything list-shaped | `kubernetes-mcp-server` limit/continue |
| Plan-then-approve for anything irreversible | MCP human-in-the-loop SHOULD + elicitation |

## For this fleet, concretely

Minimum API the console needs anyway (so the MCP server is free):

```
GET  /api/nodes                  list with risk, roles, drift summary, freshness
GET  /api/nodes/{target}         declaration + latest snapshot + findings
GET  /api/status                 gatus-derived statuses + push-heartbeat ages
GET  /api/events?since&kind      unified event log (backup, alert, drift, task, plan)
GET  /api/plans                  open OpenSpec changes and unchecked tasks
POST /api/actions/{name}         {dry_run: true} by default, idempotency key required
GET  /api/actions/{run}          the audit record (delegates to tasks.py)
```

MCP tools map 1:1 — `fleet_list_nodes`, `fleet_node`, `fleet_status`,
`fleet_events`, `fleet_plans`, `fleet_plan_action`, `fleet_run_action`,
`fleet_action_status` — with `fleet_run_action` annotated `destructiveHint: true`
and gated by a scope; on the customer target the rule that approval is **in words**
cannot be represented by a hint, so it stays a policy the target enforces (refuse
without an approvals record) rather than a client convention.

Two consequences worth stating in the change:

1. **A static SPA cannot carry this half.** It can still serve the read tools from
   files, but there is no freshness guarantee, no guarded write, no per-caller
   audit. The moment agent integration means actions, a service exists.
2. **The web console and the agent transcript should show the same events.** One
   log, two renderings — otherwise "what did it do last night" has two answers.

## What I would not build

- A public MCP endpoint. Stdio over SSH, or Streamable HTTP on loopback, matches
  the fleet's rule that a non-proxy service binds `127.0.0.1`.
- Per-agent credentials before there is a second operator.
- A write stack for anything `tasks.py` cannot already run, and never a raw shell.

## Sources

- `modelcontextprotocol.io/specification/2026-07-28/{basic/transports,basic/authorization,server/tools,client/elicitation}`
- `github.com/grafana/mcp-grafana`, `github.com/containers/kubernetes-mcp-server`,
  `github.com/netboxlabs/netbox-mcp-server`, `github.com/n8n-io/n8n` (annotation
  usage), `github.com/modelcontextprotocol/targets` (filesystem target).
- `./data.md` for the store the API would project.
