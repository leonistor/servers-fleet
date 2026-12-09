"""Install the fleet watchdog on the second sender.

Scope guard: this file never writes a secret. `/etc/fleet-watchdog/alerts.env` is
placed by the operator, mode 0400 owned by root; the verification below stops the
run *before any operation is applied* when it is missing, empty, or readable by
anyone else, and prints the placement instructions. The runbook is
`docs/runbooks/monitoring-keys.md`.

The watchdog lives on a sheep, never on the refuge and never on the prober:
`staging.example` sleeps and is disposable, so a watchdog there is a false-alarm
generator, and a watchdog on the prober would share the prober's fate. Its host is
the target the prober's health path admits through `allow_from` — declared, not
typed here, so moving the watchdog is a `surface.py` edit.

What it installs: `/etc/fleet-watchdog/scope.json` rendered from `surface.py` for
this target, the runner at `/usr/local/bin/fleet-watchdog`, and the check and
digest units. This file targets one host only and refuses to run on any other,
because `apps` is the declared second sender and running it twice would double
every alarm.

Run with `--limit <the second sender>`: the target guard refuses every other
host at parse time, so a fleet-wide invocation stops instead of skipping.
"""

import io
import json

from pyinfra import host
from pyinfra.operations import files, server, systemd

import surface

CONFIG_DIR = "/etc/fleet-watchdog"
STATE_DIR = "/var/lib/fleet-watchdog"
SCOPE_FILE = CONFIG_DIR + "/scope.json"
ALERTS_FILE = CONFIG_DIR + "/alerts.env"
STATE_FILE = STATE_DIR + "/state.json"
UNITS_DIR = "/etc/systemd/system"
RUNNER = "/usr/local/bin/fleet-watchdog"

# The message shape, installed beside the runner: the alert and the digest render
# from one module, and the same file is installed on the prober for the relay.
MODULE_DIR = "/usr/local/lib/fleet-mail"
MODULE = MODULE_DIR + "/fleet_mail.py"
RUNBOOK = "docs/runbooks/monitoring-keys.md"

# The two path handles the prober route declares. Named here because the scope
# turns them into the watchdog's URLs; the deploy refuses if the declaration stops
# carrying them rather than probing a path that no longer exists.
HEALTH_PATH = "/health"
STATUSES_PATH = "/api/v1/endpoints/statuses"

CHECK_TIMER = "fleet-watchdog-check.timer"
TIMERS = ("fleet-watchdog-check.timer", "fleet-watchdog-digest.timer")


def _fail(reason: str) -> "SystemExit":
    return SystemExit(f"watchdog: {reason}")


def prober_route(routes=None) -> dict:
    """The route that carries the prober's `/health` handle — its public host.

    Not "the one route with path handles": the drop at `files.example.net` carries
    one too, and counting them stopped identifying the prober when the drop added
    its own. The health handle is the prober's own — the watchdog probes it, and
    its `allow_from` names the second sender.
    """
    routes = surface.ROUTES if routes is None else routes
    with_health = [
        route for route in routes
        if any(handle.get("path") == "/health" for handle in route.get("paths") or [])
    ]
    if len(with_health) != 1:
        raise _fail(
            f"expected exactly one route carrying the prober's /health; "
            f"found {len(with_health)}"
        )
    return with_health[0]


def sender_target(routes=None) -> str:
    """The second sender: the target admitted to the prober's health path.

    The `allow_from` on the health handle *is* the watchdog's identity, so this is
    the declaration naming the sender rather than a second literal in a deploy
    file. Ambiguity is refused, never resolved by guessing which target sends.
    """
    route = prober_route(routes)
    names: list[str] = []
    for handle in route.get("paths", []):
        for name in handle.get("allow_from") or []:
            if name not in names:
                names.append(name)
    if len(names) != 1:
        raise _fail(
            f"expected exactly one target admitted to the prober's paths; found {sorted(names)}"
        )
    return names[0]


def customer_target(targets=None) -> str:
    """The one target whose risk class is `customer`, by class not by name."""
    targets = surface.TARGETS if targets is None else targets
    names = [name for name, spec in targets.items() if spec.get("risk") == "customer"]
    if len(names) != 1:
        raise _fail(f"expected exactly one customer target; found {sorted(names)}")
    return names[0]


def watchdog_scope(routes=None) -> dict:
    """The scope for the watchdog, derived from `surface.ROUTES`.

    `routes` is every declared host on the fleet with the URL the watchdog requests
    — the watchdog's independent second vantage over the same names the prober
    probes. A route that declares an unauthenticated `probe_path` is requested
    there, so a protected root is not read as a dead app.
    `customer_hosts` is the subset whose deployment sits on the customer target, so a
    routing problem can be told apart from a dead site. Both come from the
    declaration; neither is typed here.
    """
    routes = surface.ROUTES if routes is None else routes
    route = prober_route(routes)
    prober_host = route["host"]
    paths = {handle["path"] for handle in route.get("paths", [])}
    if HEALTH_PATH not in paths:
        raise _fail(f"the prober route has no {HEALTH_PATH} handle")
    if STATUSES_PATH not in paths:
        raise _fail(f"the prober route has no {STATUSES_PATH} handle")

    customer = customer_target()
    return {
        "prober": {
            "health_url": f"https://{prober_host}{HEALTH_PATH}",
            "statuses_url": f"https://{prober_host}{STATUSES_PATH}",
        },
        "routes": [
            {"host": r["host"],
             "url": f"https://{r['host']}{r.get('probe_path') or ''}",
             "expect_status": r.get("expect_status", "== 200")}
            for r in routes
        ],
        "customer_hosts": sorted(r["host"] for r in routes if r["target"] == customer),
        "pins": surface.update_pins(),
        "state_file": STATE_FILE,
    }


# Runs before any operation, including under --dry. A wrong target means no
# operation is applied anywhere.
SECOND_SENDER = sender_target()
if host.name != SECOND_SENDER:
    raise _fail(
        f"this file runs only on the fleet's second sender ({SECOND_SENDER}); "
        f"{host.name} is not it — running it twice would double every alarm"
    )


def plan_summary(target: str, scope: dict) -> str:
    """What a person reviewing this plan needs, in the order they ask it."""
    return "\n".join([
        f"watchdog plan for {target} (the second sender)",
        f"  prober         {scope['prober']['health_url']} and {scope['prober']['statuses_url']}",
        f"  probes         {len(scope['routes'])} routes every 5 minutes, independently of the prober",
        f"  customer hosts {', '.join(scope['customer_hosts'])}",
        f"  pins           {len(scope['pins'])} watched for a newer release, in the weekly digest",
        "  mails          directly via the declared channel; never through the prober",
        "  digest         weekly, sent even when healthy (the positive signal)",
        "  not checked    by --dry: alerts.env exists and is 0400 root (checked at apply)",
        "  untouched      services, Caddyfile, firewall, other targets",
    ])


print(plan_summary(host.name, watchdog_scope()))

# The secret check comes first: if the operator has not placed alerts.env, this
# stops before a file or a unit is touched.
server.shell(
    name="Verify the alert credential is present and root-only",
    commands=[f"""
if [ ! -s {ALERTS_FILE} ]; then
    echo "fleet-watchdog: {ALERTS_FILE} is missing or empty" >&2
    echo "fleet-watchdog: place it by hand, never through pyinfra, with:" >&2
    echo "fleet-watchdog:   install -d -m 0700 -o root -g root {CONFIG_DIR}" >&2
    echo "fleet-watchdog:   install -m 0400 -o root -g root /path/to/local/file {ALERTS_FILE}" >&2
    echo "fleet-watchdog: instructions: {RUNBOOK}" >&2
    exit 1
fi
found=$(stat -c '%a %U' {ALERTS_FILE})
if [ "$found" != "400 root" ]; then
    echo "fleet-watchdog: {ALERTS_FILE} must be mode 0400 owned by root, found $found" >&2
    echo "fleet-watchdog: fix with: chown root:root {ALERTS_FILE} && chmod 400 {ALERTS_FILE}" >&2
    echo "fleet-watchdog: instructions: {RUNBOOK}" >&2
    exit 1
fi
"""
    ],
    _sudo=True,
)

files.directory(
    name="Create the watchdog configuration directory",
    path=CONFIG_DIR,
    user="root",
    group="root",
    mode="700",
    _sudo=True,
)

files.directory(
    name="Create the watchdog state directory",
    path=STATE_DIR,
    user="root",
    group="root",
    mode="755",
    _sudo=True,
)

files.put(
    name="Render the watchdog scope for this target",
    src=io.StringIO(json.dumps(watchdog_scope(), indent=2, sort_keys=True) + "\n"),
    dest=SCOPE_FILE,
    mode="644",
    _sudo=True,
)

files.directory(
    name="Create the fleet-mail module directory",
    path=MODULE_DIR,
    user="root",
    group="root",
    mode="755",
    _sudo=True,
)

module_file = files.put(
    name="Install the fleet-mail module the runner renders from",
    src="deploy/scripts/fleet_mail.py",
    dest=MODULE,
    mode="644",
    _sudo=True,
)

files.put(
    name="Install the watchdog runner",
    src="deploy/scripts/fleet_watchdog.py",
    dest=RUNNER,
    mode="755",
    _sudo=True,
)

units = []


def _unit(name):
    """Render one unit from its template; reload is driven by what changed."""
    units.append(
        files.template(
            name=f"Render {name}",
            src=f"deploy/templates/{name}.j2",
            dest=f"{UNITS_DIR}/{name}",
            mode="644",
            _sudo=True,
        )
    )


_unit("fleet-watchdog-check.service")
_unit("fleet-watchdog-check.timer")
_unit("fleet-watchdog-digest.service")
_unit("fleet-watchdog-digest.timer")

systemd.daemon_reload(
    name="Reload systemd only when a unit changed",
    _sudo=True,
    _if=lambda: any(unit.did_change() for unit in units),
)

for timer in TIMERS:
    systemd.service(
        name=f"Enable and start {timer}",
        service=timer,
        running=True,
        enabled=True,
        _sudo=True,
    )

# Post-apply verification: the check timer is enabled, the scope parses, and the
# runner prints a decision for a dry check. A dry check probes the network and
# touches no state; it does not need alerts.env. The prober may still be down at
# this point, which is fine — a decision is what is asserted, not a healthy fleet.
server.shell(
    name="Verify the installed watchdog",
    commands=[
        f"systemctl is-enabled {CHECK_TIMER}",
        f"python3 -c 'import json; json.load(open(\"{SCOPE_FILE}\"))'",
        f"{RUNNER} check --dry-run",
    ],
    _sudo=True,
)
