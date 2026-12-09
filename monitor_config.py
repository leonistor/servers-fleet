"""The prober's gatus configuration, derived from `surface.ROUTES`.

Pure by design, like `caddyfile.py` and `backup_scope.py`: this module reads the
declaration and returns text. It installs nothing, talks to no host, writes no
file, and holds no secret value. `deploy/monitor.py` renders the result to the
prober's config path, so what the prober checks is reviewable as a file diff
before it runs.

Every declared route becomes one HTTP endpoint, named after its hostname and
grouped by the target that serves it. One assumption is load-bearing and is
stated rather than hidden: **a route is probed over `https://<host>`**, or
`https://<host><probe_path>` when the route declares an unauthenticated path the
app answers itself. A `file` or `port` upstream is what Caddy serves behind the
TLS terminator, so a probe of the route exercises the public TLS path — the same
path a visitor takes, certificate included. A `502` from Caddy is a complete HTTP
response, so the status assertion is what makes a broken-but-reachable site fail;
a reachability probe would call it up.

Push endpoints carry a `token` read from the environment at run time
(`${GATUS_TOKEN_<SLUG>}`), never a literal: the unit's `EnvironmentFile` supplies
it. This module must never emit a token value, and neither must its tests.

Alerts do not go to the channel from here. gatus can only substitute placeholders
into a string, so a quote inside `[RESULT_ERRORS]` would invalidate a JSON body and
a rendered layout is impossible; `fleet-relay` on the same target parses this body,
escapes the values and posts the fleet's message shape instead. The body below is
therefore **line-oriented**: four fields, then the free-text detail last, so only a
newline inside an error can shift anything, and the error is the part that loses
nothing when it does.

Confirmations against the upstream README at tag `v5.38.0`
(https://raw.githubusercontent.com/TwiN/gatus/v5.38.0/README.md): push endpoints
live under `external-endpoints:` and take `name`/`group`/`token`/`heartbeat`
with `heartbeat.interval` (default off, minimum 10s); `${VAR}` substitution in
the config file is documented; the `custom` alert provider takes `url`, `method`,
`headers` and `body`; alerts take `failure-threshold`, `success-threshold` and
`minimum-reminder-interval` (minimum 5m). All match the design's source-verified
facts.
"""

from __future__ import annotations

import surface

HEADER = "# Managed by pyinfra from surface.ROUTES in surface.py — do not edit by hand."

# A missed certificate should be a message in time to renew it by hand, because
# DNS and issuance here are manual. 168 hours is one week of runway.
CERTIFICATE_MIN_LIFETIME_HOURS = 168

# How often each route is probed. The default is also 60s; stated so the file
# says it rather than inheriting it.
PROBE_INTERVAL = "60s"

# The prober's own listener. gatus defaults `web.address` to 0.0.0.0 and cannot
# disable the listener, so the loopback bind and routing nothing to it are the
# only way to keep the UI private.
WEB_ADDRESS = "127.0.0.1"
WEB_PORT = 8080

# The memory store empties on restart, and an external endpoint whose history
# vanished reads as absent -> its heartbeat false-fires. SQLite is what makes a
# restart invisible; the history itself is not a captured data path (design.md).
STORAGE_PATH = "/var/lib/gatus/data.db"

# The credential a target declares when the pusher runs there. Read from
# `surface.HOST_ENV_FILES` rather than from a flag: the presence of the file is
# the fact that a pusher can authenticate, so a target that declares neither it nor a
# `surface.NO_PUSHER` reason renders no heartbeat endpoints at all (D40).
PUSH_ENV = surface.PUSHER_ENV

# The relay that renders alerts before the channel sees them. Loopback only: this
# socket sends mail, so the prober must not expose it, and the declaration routes
# nothing to it. The port is one constant shared with `deploy/monitor.py`, which
# renders the unit and the URL from it.
RELAY_ADDRESS = "127.0.0.1"
RELAY_PORT = 9199

# The header the relay demands, read from the prober's own environment file. gatus
# substitutes `${VAR}` from its `EnvironmentFile`, so no value is ever rendered.
RELAY_TOKEN_VAR = "FLEET_RELAY_TOKEN"

# A nightly run plus slack, so a missed window alerts within a day rather than
# three: the interval must exceed 24h or it races the run, and 26h lands the
# alert roughly 2-26h after the window rather than days later.
BACKUP_HEARTBEAT = "26h"

# The pusher runs hourly; the heartbeat is three hours so a transient miss does
# not page, while a target that has stopped talking still alerts the same day.
HOST_HEARTBEAT = "3h"

# The security watch runs weekly, so its heartbeat must exceed seven days or it
# races the run. Eight days matches the drift staleness limit: the two signals
# agree on what "stale" means.
SECURITY_HEARTBEAT = "192h"

# The per-endpoint alert every endpoint carries. "Failure notification off by
# default" is a property of other stacks, but gatus does nothing unless an alert
# is attached, so attaching one explicitly is what makes a monitor non-silent.
ALERT_TYPE = "custom"
FAILURE_THRESHOLD = 3
SUCCESS_THRESHOLD = 2
# The stack's floor is 5m, which would mean twelve emails an hour per dead
# endpoint — a 100/hour channel cap and a burst hold live on the other side of
# that. Six hours keeps a reminder useful and a storm impossible.
MINIMUM_REMINDER_INTERVAL = "6h"


def relay_url() -> str:
    """The loopback URL gatus posts an alert to."""
    return f"http://{RELAY_ADDRESS}:{RELAY_PORT}/alert"


def alert_body() -> str:
    """The alert body, placeholders intact: four fields, then the detail.

    Line-oriented rather than JSON, and that is the whole point. gatus substitutes
    `[...]` verbatim with no escaping, so in a JSON body a double quote or a
    newline inside `[RESULT_ERRORS]` invalidates the document and loses the alert;
    here only a newline shifts anything, and the field it shifts is the free-text
    one at the end, which the relay reads as "the rest of the body" and quotes in
    full. `fleet_relay.parse_alert` is the other half of this contract, and a test
    holds both sides together.
    """
    return "\n".join(
        [
            "[ALERT_TRIGGERED_OR_RESOLVED]",
            "[ENDPOINT_NAME]",
            "[ENDPOINT_GROUP]",
            "[ENDPOINT_URL]",
            "[RESULT_ERRORS]",
        ]
    )


def _group(target: str) -> str:
    """The dashboard group for a target: its name with dots folded to dashes."""
    return target.replace(".", "-")


def _token_var(target: str) -> str:
    """The environment variable name the pusher's token is read from."""
    return "GATUS_TOKEN_" + target.replace(".", "_").upper()


def push_key(target: str, kind: str) -> str:
    """The path segment gatus derives for a push endpoint: `<group>_<name>`.

    Verified in `config/key/key.go` at v5.38.0: the key is
    `sanitize(group) + "_" + sanitize(name)`, lowercased, with `/ _ . , space # + &`
    each replaced by `-` (the joining underscore survives). One definition here so
    the pusher's URL and the rendered endpoint cannot drift apart.
    """
    if kind not in ("backup", "host", "security", "imagewatch"):
        raise ValueError(f"unknown push kind {kind!r}")

    def sanitize(text: str) -> str:
        for char in "/_., #+&":
            text = text.replace(char, "-")
        return text.strip().lower()

    return f"{sanitize(_group(target))}_{sanitize(kind)}"


def endpoints(routes=None, targets=None) -> list[dict]:
    """One endpoint per declared route, in declaration order.

    A route naming a target the fleet does not declare is a fault in the
    declaration and raises rather than rendering a group nobody owns.
    """
    routes = surface.ROUTES if routes is None else routes
    targets = surface.TARGETS if targets is None else targets
    result = []
    for route in routes:
        if route["target"] not in targets:
            raise ValueError(
                f"route {route['host']!r} names unknown target {route['target']!r}"
            )
        result.append(
            {
                "name": route["host"],
                "group": _group(route["target"]),
                "url": f"https://{route['host']}{route.get('probe_path') or ''}",
                "interval": PROBE_INTERVAL,
                "conditions": [
                    f"[STATUS] {route.get('expect_status', '== 200')}",
                    f"[CERTIFICATE_EXPIRATION] > {CERTIFICATE_MIN_LIFETIME_HOURS}h",
                ],
            }
        )
    return result


def external_endpoints(pusher_targets=None, targets=None, host_env_files=None) -> list[dict]:
    """Four push endpoints per target that runs the pusher, named `backup`, `host`,
    `security` and `imagewatch`.

    The name is the kind alone because the group already names the target: the
    derived key reads `<slug>_backup`, not `<slug>_backup-<slug>`.

    A target pushes only when it declares the pusher's credential: the three kinds
    are one script (`deploy/scripts/fleet_monitor.py`) and one timer, so a target
    without `/etc/fleet-monitor/push.env` cannot post any of them. Rendering an
    endpoint for it would ask the prober to alert on silence from a target that was
    never told to speak — the false alarm a personal-stacks target would otherwise
    create from the day it is declared (D40).
    """
    targets = surface.TARGETS if targets is None else targets
    host_env_files = surface.HOST_ENV_FILES if host_env_files is None else host_env_files
    if pusher_targets is None:
        pusher_targets = tuple(
            target for target in targets
            if any(entry["path"] == PUSH_ENV for entry in host_env_files.get(target, []))
        )
    result = []
    for target in pusher_targets:
        if target not in targets:
            raise ValueError(f"pusher target {target!r} is not a declared target")
        slug = _group(target)
        token = "${" + _token_var(target) + "}"
        result.append(
            {
                "name": "backup",
                "group": slug,
                "token": token,
                "heartbeat": BACKUP_HEARTBEAT,
                "failure_threshold": 1,
            }
        )
        result.append(
            {
                "name": "host",
                "group": slug,
                "token": token,
                "heartbeat": HOST_HEARTBEAT,
                "failure_threshold": 1,
            }
        )
        result.append(
            {
                "name": "security",
                "group": slug,
                "token": token,
                "heartbeat": SECURITY_HEARTBEAT,
                "failure_threshold": 1,
            }
        )
        result.append(
            {
                "name": "imagewatch",
                "group": slug,
                "token": token,
                "heartbeat": SECURITY_HEARTBEAT,
                "failure_threshold": 1,
            }
        )
    return result


def _alert_lines(indent: str, failure_threshold: int = FAILURE_THRESHOLD) -> list[str]:
    """The one alert block every endpoint carries, at the given indentation."""
    return [
        f"{indent}- type: {ALERT_TYPE}",
        f"{indent}  enabled: true",
        f"{indent}  failure-threshold: {failure_threshold}",
        f"{indent}  success-threshold: {SUCCESS_THRESHOLD}",
        f"{indent}  minimum-reminder-interval: {MINIMUM_REMINDER_INTERVAL}",
        # Recovery is not a message: only a sustained failure pages. Stated
        # explicitly so the file says it rather than inheriting gatus's default.
        f"{indent}  send-on-resolved: false",
    ]


def render(routes=None, targets=None, pusher_targets=None, host_env_files=None) -> str:
    """The complete gatus config for the fleet, ending in a newline.

    `routes`, `targets`, `pusher_targets` and `host_env_files` default to the
    declaration and exist so a test can render a synthetic fleet without touching
    the real one.
    """
    lines = [HEADER, ""]

    lines += [
        "web:",
        f"  address: {WEB_ADDRESS}  # the default is 0.0.0.0; the prober must stay on loopback",
        f"  port: {WEB_PORT}",
        "storage:",
        "  # memory storage empties on restart, and a push endpoint then false-fires",
        "  type: sqlite",
        f"  path: {STORAGE_PATH}",
        "# nothing scrapes /metrics",
        "metrics: false",
    ]

    lines += [
        "alerting:",
        "  custom:",
        f'    url: "{relay_url()}"',
        "    method: POST",
        "    headers:",
        "      Content-Type: text/plain",
        f"      X-Fleet-Relay: ${{{RELAY_TOKEN_VAR}}}",
        # A literal block keeps the newlines the line-oriented body depends on;
        # a folded scalar would turn them into spaces and collapse the four fields.
        "    body: |",
    ]
    lines += [f"      {line}" for line in alert_body().splitlines()]

    lines.append("endpoints:")
    for endpoint in endpoints(routes, targets):
        lines += [
            f"  - name: {endpoint['name']}",
            f"    group: {endpoint['group']}",
            f'    url: "{endpoint["url"]}"',
            f"    interval: {endpoint['interval']}",
            "    conditions:",
        ]
        lines += [f'      - "{condition}"' for condition in endpoint["conditions"]]
        lines.append("    alerts:")
        lines += _alert_lines("      ")

    lines.append("external-endpoints:")
    for endpoint in external_endpoints(pusher_targets, targets, host_env_files):
        lines += [
            f"  - name: {endpoint['name']}",
            f"    group: {endpoint['group']}",
            f"    token: {endpoint['token']}",
            "    heartbeat:",
            f"      interval: {endpoint['heartbeat']}",
            "    alerts:",
        ]
        # A missed heartbeat is the backup dead-man: the first absence must page.
        # At a 26h interval a threshold of three would stay silent for three days.
        lines += _alert_lines("      ", endpoint["failure_threshold"])

    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")
