"""Install the fleet monitor pusher on one target.

Scope guard: this file never writes a secret. `/etc/fleet-monitor/push.env` is
placed by the operator, mode 0400 owned by root; the verification below stops the
run *before any operation is applied* when it is absent, empty, or readable by
anyone else, and prints the placement instructions. The runbook is
`docs/runbooks/monitoring-keys.md`.

What it installs: `/etc/fleet-monitor/scope.json` rendered from `surface.py` for
this target, the runner at `/usr/local/bin/fleet-monitor`, and one unit pair —
`fleet-monitor.service` on an hourly `fleet-monitor.timer`. The pusher opens no
listener; it only posts outward, so the target's listening set is unchanged.

What it does not do: run the prober. `deploy/monitor.py` (another lane) installs
gatus on `dev.example.com`; this file gives every target a pusher, because
every target captures `/etc` and therefore has a backup record to report. The
push endpoints on the prober are named from one rule — see `push_urls` below —
and the token that authorises the push is the only secret involved, read at run
time and never rendered.
"""

import io
import json

from pyinfra import host
from pyinfra.operations import files, server, systemd

import drift
import monitor_config
import surface

CONFIG_DIR = "/etc/fleet-monitor"
SCOPE_FILE = CONFIG_DIR + "/scope.json"
PUSH_ENV = CONFIG_DIR + "/push.env"
RUNNER = "/usr/local/bin/fleet-monitor"
UNITS_DIR = "/etc/systemd/system"
RUNBOOK = "docs/runbooks/monitoring-keys.md"

# The prober's hostname, derived from the declaration's prober role rather than
# named here. gatus binds loopback on that target, and the only path routed to it
# that this file needs is the push path `/api/v1/endpoints/*/external` (the
# watchdog's `/health` is the other, and neither the pusher nor this file calls
# it).
PROBER_BASE_URL = f"https://{surface.prober_target()}"


def push_urls(target: str) -> dict:
    """The two push endpoints, with the path segment `monitor_config` owns.

    The rendered endpoints are named `backup` and `host` under group `<slug>`,
    so gatus derives the key `<slug>_backup` / `<slug>_host`
    (`config/key/key.go` at v5.38.0: `sanitize(group) + "_" + sanitize(name)`).
    `monitor_config.push_key` is the one definition of that derivation, imported
    rather than re-spelled so the pusher's URL and the prober's config cannot
    drift apart. Example, `staging.example`:
    `https://dev.example.com/api/v1/endpoints/staging-example_backup/external`.
    """
    base = f"{PROBER_BASE_URL}/api/v1/endpoints"
    return {
        "backup_url": f"{base}/{monitor_config.push_key(target, 'backup')}/external",
        "host_url": f"{base}/{monitor_config.push_key(target, 'host')}/external",
    }


def units_for(target: str, deployments: dict | None = None) -> list[str]:
    """The units a target's deployments declare, deduped and sorted.

    Derived from `surface.DEPLOYMENTS` so a second supervised deployment is
    watched the day it is declared. The customer target's two deployments share
    `storefront-app.service`, so it appears once; the other targets declare none.
    """
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    return sorted({
        deployment["unit"]
        for deployment in deployments.values()
        if deployment["target"] == target and deployment.get("unit")
    })


def scope_for(target: str) -> dict:
    """The complete monitor scope for one target, ready to render as JSON.

    The thresholds are `drift.py`'s own constants, read at render time so the
    pusher's decision moves with the drift report's rule and the target does not
    need the module installed.
    """
    urls = push_urls(target)
    return {
        "target": target,
        "backup_url": urls["backup_url"],
        "host_url": urls["host_url"],
        "thresholds": {
            "backup_hours": drift.DEFAULT_MAX_BACKUP_AGE_HOURS,
            "check_days": drift.DEFAULT_MAX_CHECK_AGE_DAYS,
            "drill_days": drift.DEFAULT_MAX_DRILL_AGE_DAYS,
            "mirror_hours": drift.DEFAULT_MAX_MIRROR_AGE_HOURS,
            "second_copy_hours": drift.DEFAULT_MAX_SECOND_COPY_AGE_HOURS,
        },
        "mirror": target == surface.mirror_target(),
        "durable_copy": target == surface.durable_copy_target(),
        "units": units_for(target),
    }


def plan_summary(target: str, scope: dict) -> str:
    """What a person approving this plan needs, in the order they ask it."""
    risk = surface.risk_of(target)
    thresholds = scope["thresholds"]
    watched = ", ".join(scope["units"]) if scope["units"] else "none"
    return "\n".join([
        f"monitor pusher plan for {target} (risk {risk})",
        "  installs       /usr/local/bin/fleet-monitor, /etc/fleet-monitor/scope.json, "
        "fleet-monitor.service + fleet-monitor.timer",
        "  schedule       hourly (AccuracySec=1s), Persistent=true",
        f"  pushes         backup -> {scope['backup_url']}",
        f"                 host   -> {scope['host_url']}",
        f"  thresholds     backup {thresholds['backup_hours']} h, check {thresholds['check_days']} d, "
        f"drill {thresholds['drill_days']} d, mirror {thresholds['mirror_hours']} h, "
        f"copy {thresholds['second_copy_hours']} h (imported from drift.py)",
        f"  units watched  {watched}",
        f"  mirror watched {'yes — this target declares the LAN mirror' if scope['mirror'] else 'no'}",
        f"  copy watched   {'yes — this target holds the durable second copy' if scope['durable_copy'] else 'no'}",
        f"  token          {PUSH_ENV}, 0400 root; the run refuses if absent or looser",
        "  listens        nothing — the pusher only posts outward",
        "  untouched      the prober config, Caddyfile, firewall, other targets",
    ])


print(plan_summary(host.name, scope_for(host.name)))

# The secret check comes first: if the operator has not placed the push token,
# this stops before a file or a unit is touched.
server.shell(
    name="Verify the push token is present and root-only",
    commands=[
        f"""
f={PUSH_ENV}
if [ ! -s "$f" ]; then
    echo "fleet-monitor: $f is missing or empty" >&2
    echo "fleet-monitor: place it by hand, never through pyinfra, with:" >&2
    echo "fleet-monitor:   install -d -m 0700 -o root -g root {CONFIG_DIR}" >&2
    echo "fleet-monitor:   install -m 0400 -o root -g root /path/to/local/push.env $f" >&2
    echo "fleet-monitor: instructions: {RUNBOOK}" >&2
    exit 1
fi
found=$(stat -c '%a %U' "$f")
if [ "$found" != "400 root" ]; then
    echo "fleet-monitor: $f must be mode 0400 owned by root, found $found" >&2
    echo "fleet-monitor: fix with: chown root:root $f && chmod 400 $f" >&2
    echo "fleet-monitor: instructions: {RUNBOOK}" >&2
    exit 1
fi
"""
    ],
    _sudo=True,
)

files.directory(
    name="Create the monitor configuration directory",
    path=CONFIG_DIR,
    user="root",
    group="root",
    mode="700",
    _sudo=True,
)

files.put(
    name="Render the monitor scope for this target",
    src=io.StringIO(json.dumps(scope_for(host.name), indent=2, sort_keys=True) + "\n"),
    dest=SCOPE_FILE,
    mode="644",
    _sudo=True,
)

files.put(
    name="Install the monitor runner",
    src="deploy/scripts/fleet_monitor.py",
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


_unit("fleet-monitor.service")
_unit("fleet-monitor.timer")

systemd.daemon_reload(
    name="Reload systemd only when a unit changed",
    _sudo=True,
    _if=lambda: any(unit.did_change() for unit in units),
)

systemd.service(
    name="Enable and start fleet-monitor.timer",
    service="fleet-monitor.timer",
    running=True,
    enabled=True,
    _sudo=True,
)

# The plan's proof, run on the target: the timer is enabled, the scope parses, and
# a dry-run push prints a decision without posting. `host --dry-run` exits 0
# whatever it decides, so a bad predicate is shown, not failed on.
server.shell(
    name="Verify the timer, the scope and the dry-run decision",
    commands=[
        f"""
state=$(systemctl is-enabled fleet-monitor.timer)
if [ "$state" != "enabled" ]; then
    echo "fleet-monitor: fleet-monitor.timer is $state, not enabled" >&2
    exit 1
fi
if ! python3 -c "import json; json.load(open('{SCOPE_FILE}'))"; then
    echo "fleet-monitor: {SCOPE_FILE} does not parse" >&2
    exit 1
fi
/usr/local/bin/fleet-monitor host --dry-run
"""
    ],
    _sudo=True,
)
