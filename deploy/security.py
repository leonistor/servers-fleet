"""Install the weekly security watch on one target.

Scope guard: this file never writes a secret. The push token is the monitor
pusher's `/etc/fleet-monitor/push.env`, `0400 root`, placed by hand; the run
stops before touching a file if it is absent, empty or readable by anyone else,
and prints the placement instructions. The runbook is
`docs/runbooks/security-watch.md`.

What it installs: `debsecan` from Debian main, `/etc/fleet-security/scope.json`
rendered from `surface.py`, the runner at `/usr/local/bin/fleet-security`, and
one unit pair — `fleet-security.service` on a weekly timer. No listener: the
watch reads local state and posts outward only. Report-only: nothing is upgraded
here, because the fix path for packages is `unattended-upgrades` and for a
declared stack it is a reviewed change.
"""

import io
import json

from pyinfra import host
from pyinfra.operations import apt, files, server, systemd

import drift
import monitor_config
import surface

CONFIG_DIR = "/etc/fleet-security"
SCOPE_FILE = CONFIG_DIR + "/scope.json"
STATE_DIR = "/var/lib/fleet-security"
RUNNER = "/usr/local/bin/fleet-security"
UNITS_DIR = "/etc/systemd/system"
RUNBOOK = "docs/runbooks/security-watch.md"

# The push token is the monitor pusher's, because it is the same secret for the
# same prober. Named here so the guard and the runbook agree.
PUSH_ENV = "/etc/fleet-monitor/push.env"


def prober_base_url(routes=None) -> str:
    """The prober's public base, read from the route that serves `/health`.

    Derived rather than typed: the day the prober moves, the push URL moves with
    it. A declaration without that path is a fault, not a fallback.
    """
    routes = surface.ROUTES if routes is None else routes
    for route in routes:
        if any(handle.get("path") == "/health" for handle in route.get("paths") or []):
            return f"https://{route['host']}"
    raise SystemExit("no route declares /health; the prober is not declared")


def scope_for(target: str) -> dict:
    """The complete watch scope for one target, ready to render as JSON."""
    return {
        "target": target,
        "watch": surface.security_scope(target)["watch"],
        "security_url": (
            f"{prober_base_url()}/api/v1/endpoints/"
            f"{monitor_config.push_key(target, 'security')}/external"
        ),
        "limits": {"max_age_days": drift.DEFAULT_MAX_SECURITY_AGE_DAYS},
    }


def plan_summary(target: str, scope: dict) -> str:
    """What a person approving this plan needs, in the order they ask it."""
    risk = surface.risk_of(target)
    watched = ", ".join(entry["name"] for entry in scope["watch"]) or "none declared on this target"
    return "\n".join(
        [
            f"security watch plan for {target} (risk {risk})",
            "  installs       debsecan (Debian main), /usr/local/bin/fleet-security, "
            "/etc/fleet-security/scope.json, fleet-security.service + .timer",
            "  schedule       weekly, Persistent=true, up to 30 min randomized delay",
            f"  watches        {watched}",
            f"  pushes         {scope['security_url']}",
            f"  staleness      {scope['limits']['max_age_days']} days, the same limit drift.py uses",
            f"  token          {PUSH_ENV}, 0400 root; the run refuses if absent or looser",
            "  images         not watched — the status says so rather than implying coverage",
            "  listens        nothing — the watch only posts outward",
            "  changes        nothing on the target; no upgrade, no restart",
            "  untouched      the prober config, Caddyfile, firewall, other targets",
            f"  runbook        {RUNBOOK}",
        ]
    )


print(plan_summary(host.name, scope_for(host.name)))

# The secret check comes first: if the operator has not placed the push token,
# this stops before a package is installed or a file is touched.
server.shell(
    name="Verify the push token is present and root-only",
    commands=[
        f"""
if [ ! -s {PUSH_ENV} ]; then
    echo "fleet-security: {PUSH_ENV} is missing; place it by hand, mode 0400 owned by root:" >&2
    echo "fleet-security:   install -m 0400 -o root -g root /path/to/local/push.env {PUSH_ENV}" >&2
    exit 1
fi
mode=$(stat -c '%a' {PUSH_ENV})
if [ "$mode" != "400" ]; then
    echo "fleet-security: {PUSH_ENV} is mode $mode, not 400" >&2
    exit 1
fi
"""
    ],
    _sudo=True,
)

apt.packages(
    name="Install debsecan from Debian main",
    packages=["debsecan"],
    present=True,
    _sudo=True,
)

files.directory(
    name="Create the security configuration directory",
    path=CONFIG_DIR,
    user="root",
    group="root",
    mode="700",
    _sudo=True,
)

files.directory(
    name="Create the security state directory",
    path=STATE_DIR,
    user="root",
    group="root",
    mode="755",
    _sudo=True,
)

files.put(
    name="Render the watch scope for this target",
    src=io.StringIO(json.dumps(scope_for(host.name), indent=2, sort_keys=True) + "\n"),
    dest=SCOPE_FILE,
    mode="644",
    _sudo=True,
)

files.put(
    name="Install the security runner",
    src="deploy/scripts/fleet_security.py",
    dest=RUNNER,
    mode="755",
    _sudo=True,
)

units = []


def _unit(name, **data):
    """Render one unit from its template; reload is driven by what changed."""
    units.append(
        files.template(
            name=f"Render {name}",
            src=f"deploy/templates/{name}.j2",
            dest=f"{UNITS_DIR}/{name}",
            mode="644",
            _sudo=True,
            **data,
        )
    )


_unit("fleet-security.service")
_unit("fleet-security.timer")

systemd.daemon_reload(
    name="Reload systemd only when a unit changed",
    _sudo=True,
    _if=lambda: any(unit.did_change() for unit in units),
)

systemd.service(
    name="Enable and start fleet-security.timer",
    service="fleet-security.timer",
    running=True,
    enabled=True,
    _sudo=True,
)

# The plan's proof, run on the target: the timer is enabled, the scope parses, and a
# dry run prints the plan without reading a feed or posting a heartbeat.
server.shell(
    name="Verify the timer, the scope and the dry run",
    commands=[
        f"""
state=$(systemctl is-enabled fleet-security.timer)
if [ "$state" != "enabled" ]; then
    echo "fleet-security: fleet-security.timer is $state, not enabled" >&2
    exit 1
fi
if ! python3 -c "import json; json.load(open('{SCOPE_FILE}'))"; then
    echo "fleet-security: {SCOPE_FILE} does not parse" >&2
    exit 1
fi
/usr/local/bin/fleet-security run --dry-run
"""
    ],
    _sudo=True,
)
