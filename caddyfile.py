"""The per-target Caddyfile, derived from `surface.ROUTES`.

Pure by design, like `backup_scope.py`: this module reads the declaration and
returns text. It installs nothing, talks to no host, writes no file, and holds no
secret. `deploy/caddy.py` renders the result to `/etc/caddy/Caddyfile`, so what a
target serves is reviewable as a file diff before it runs.

Grouping is the whole point: hosts that name the same deployment *and* the same
upstream are one site block, which is what the hand-written files already do —
`shop.example.org`, `www.shop.example.org` and `shop.example.com` share `:4321`, and
`example.net`, `www.example.net` and `apps.example.com` share a document root.
Splitting them would mint separate certificates and separate site blocks for what
is one site.

A route MAY also carry `paths`, which splits one hostname by path: each handle
names an upstream and, optionally, an `allow_from` allowlist or the `methods` it
accepts. Caddy refuses a `handle` beside a sibling directive in the same site, so
a route with `paths` renders *everything* in its site block inside `handle`
blocks, the last being a bare `handle { ... }` fallback that carries the
whole-host upstream, so `/` still serves the site. A route without `paths`
renders exactly as before.

The allowlist handle pins directive order with `route`: Caddy sorts sibling
directives by its own table, which orders `respond` before `reverse_proxy`, so a
plain `respond "forbidden" 403` written after a `reverse_proxy` would answer
every request on the path — the allowed ones included. Inside `route`, the proxy
runs first and only for its `remote_ip` matcher, and the refusal catches the
rest. A mid-string `*` in a `handle` path matcher is Caddy's single-path-segment
wildcard — it matches `abc` and `abc-def` but neither an empty segment nor one
spanning `/` — which is exactly the endpoint-key segment the push path needs, so
no `path_regexp` is required. Both choices are verified against Caddy 2.11.9.

What this module cannot express, and deliberately does not guess: per-site
behaviour the declaration has no word for — a SPA fallback, `encode`, a cache
header, or `basic_auth`. `admin.reminder-app.me` carries a bcrypt hash, which is a
credential and never belongs in this repository. A target whose live file holds
such directives therefore renders narrower than it serves, which is why
`deploy/caddy.py` still refuses to apply where routes are declared; the
directives in question belong to the reminder-app stack, which `retire-shelter`
deletes. See `docs/caddyfile-rendering.md`.
"""

from __future__ import annotations

import surface

# Fleet policy, not a route: the admin endpoint stays on IPv4 loopback only, so
# it is never reachable off-box even when an address is added.
ADMIN_LISTEN = "127.0.0.1:2019"

HEADER = "# Managed by pyinfra from surface.ROUTES in surface.py — do not edit by hand."


def groups(target: str, routes=None) -> list[dict]:
    """Routes for one target, folded into one entry per (deployment, upstream).

    Declaration order is preserved: a stable render is what makes the file
    diffable and the idempotent apply real. A route's `paths` travel with its
    group; a group with none renders as a whole-host site, exactly as before.
    """
    routes = surface.ROUTES if routes is None else routes
    order: list[dict] = []
    seen: dict[tuple, dict] = {}
    for route in routes:
        if route["target"] != target:
            continue
        upstream = route["upstream"]
        key = (route["deployment"], upstream["kind"], upstream["value"])
        if key not in seen:
            seen[key] = {
                "deployment": route["deployment"],
                "upstream": {"kind": upstream["kind"], "value": upstream["value"]},
                "hosts": [],
                "paths": [],
            }
            order.append(seen[key])
        seen[key]["hosts"].append(route["host"])
        seen[key]["paths"].extend(route.get("paths", []))
    return order


def _upstream_lines(upstream: dict) -> list[str]:
    """The directives one site block carries, by upstream kind."""
    kind, value = upstream["kind"], upstream["value"]
    if kind == "port":
        return [f"reverse_proxy localhost:{value}"]
    if kind == "file":
        return [f"root * {value}", "file_server"]
    if kind == "container":
        # A container upstream names its published endpoint; validation already
        # refuses anything that is not loopback. No route uses this today.
        return [f"reverse_proxy {value}"]
    raise ValueError(f"unknown upstream kind {kind!r}")


def _address(name: str, targets: dict) -> str:
    """The declared address an `allow_from` name resolves to.

    An allowlist is expressed as addresses, so a name with none cannot be
    admitted. Validation refuses that declaration, but the renderer refuses it
    too rather than guessing an address that is not there.
    """
    entry = targets.get(name)
    address = entry.get("address") if isinstance(entry, dict) else None
    if not address:
        raise ValueError(f"allow_from target {name!r} declares no address")
    return address


def _handle_lines(handle: dict, targets: dict) -> list[str]:
    """One `paths` entry as a `handle` block, one tab in from the site header."""
    lines = [f"\thandle {handle['path']} {{"]
    allow_from = handle.get("allow_from")
    if allow_from:
        addresses = [_address(name, targets) for name in allow_from]
        matcher = "@from_" + "_".join(name.replace(".", "_") for name in allow_from)
        # `route` pins the order Caddy would otherwise re-sort: proxy the allowed
        # addresses, refuse the rest on this path.
        lines.append("\t\troute {")
        lines.append(f"\t\t\t{matcher} remote_ip {' '.join(addresses)}")
        for directive in _upstream_lines(handle["upstream"]):
            if directive.startswith("reverse_proxy"):
                directive = f"reverse_proxy {matcher}" + directive[len("reverse_proxy"):]
            lines.append("\t\t\t" + directive)
        lines.append('\t\t\trespond "forbidden" 403')
        lines.append("\t\t}")
    else:
        # A handle with `methods` alone is left to the proxy: the upstream
        # enforces its own credential, and the render says nothing that would
        # suggest the proxy authenticates.
        lines.extend("\t\t" + line for line in _upstream_lines(handle["upstream"]))
    lines.append("\t}")
    return lines


def render(target: str, routes=None, targets=None) -> str:
    """The complete Caddyfile for one target, ending in a newline."""
    targets = surface.TARGETS if targets is None else targets
    lines = [HEADER, "{", f"\tadmin {ADMIN_LISTEN}", "}", ""]
    for group in groups(target, routes):
        lines.append(", ".join(group["hosts"]) + " {")
        if group["paths"]:
            for handle in group["paths"]:
                lines.extend(_handle_lines(handle, targets))
            # The whole-host upstream is the fallback: `/` still serves the site.
            lines.append("\thandle {")
            lines.extend(
                "\t\t" + line
                for line in _upstream_lines(group["upstream"])
            )
            lines.append("\t}")
        else:
            lines.extend(
                "\t" + line
                for line in _upstream_lines(group["upstream"])
            )
        lines.extend(["}", ""])
    return "\n".join(lines)
