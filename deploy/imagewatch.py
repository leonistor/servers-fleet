"""Install the weekly imagewatch scan on one target.

Scope guard: this file never writes a secret. The push token is the monitor
pusher's `/etc/fleet-monitor/push.env`, `0400 root`, placed by hand; the run
stops before touching anything if it is absent, empty or readable by anyone
else. The runbook is `docs/runbooks/imagewatch.md`.

What it installs: the pinned Trivy release tarball in `/usr/local/bin`, the
runner at `/usr/local/bin/fleet-imagewatch`,
`/etc/fleet-imagewatch/scope.json` rendered from `surface.py`, and one unit
pair — `fleet-imagewatch.service` on a weekly timer. No listener: the watch
reads registries and posts outward only. Report-only: nothing is upgraded here,
because the fix path for a vulnerable image is a reviewed stack change.
"""

import io
import json

from pyinfra import host
from pyinfra.operations import apt, files, server, systemd

import drift
import monitor_config
import surface

CONFIG_DIR = "/etc/fleet-imagewatch"
SCOPE_FILE = CONFIG_DIR + "/scope.json"
STATE_DIR = "/var/lib/fleet-imagewatch"
RUNNER = "/usr/local/bin/fleet-imagewatch"
UNITS_DIR = "/etc/systemd/system"
RUNBOOK = "docs/runbooks/imagewatch.md"

# The push token is the monitor pusher's, because it is the same secret for the
# same prober. Named here so the guard and the runbook agree.
PUSH_ENV = "/etc/fleet-monitor/push.env"


def scope_for(target: str) -> dict:
    """The complete watch scope for one target, ready to render as JSON."""
    return {
        "target": target,
        "images": surface.imagewatch_scope(target)["images"],
        "imagewatch_url": (
            f"{surface_scope_base()}/api/v1/endpoints/"
            f"{monitor_config.push_key(target, 'imagewatch')}/external"
        ),
        "limits": {"max_age_days": drift.DEFAULT_MAX_SECURITY_AGE_DAYS},
    }


def surface_scope_base(routes=None) -> str:
    """The prober's public base, read from the route that serves `/health`.

    Derived rather than typed: the day the prober moves, the push URL moves with
    it. Mirrors `deploy/security.py::prober_base_url` (importing that module
    would run its pyinfra operations); both read the same `surface.ROUTES`.
    """
    routes = surface.ROUTES if routes is None else routes
    for route in routes:
        if any(handle.get("path") == "/health" for handle in route.get("paths") or []):
            return f"https://{route['host']}"
    raise SystemExit("no route declares /health; the prober is not declared")


def trivy_version() -> str:
    """The pinned scanner release; the declaration owns the pin."""
    return surface.IMAGEWATCH["trivy_version"]


def plan_summary(target: str, scope: dict) -> str:
    """What a person approving this plan needs, in the order they ask it."""
    risk = surface.risk_of(target)
    images = ", ".join(entry["name"] for entry in scope["images"]) or "none declared on this target"
    return "\n".join(
        [
            f"imagewatch plan for {target} (risk {risk})",
            f"  installs       trivy {trivy_version()} (release tarball), "
            "/usr/local/bin/fleet-imagewatch, "
            "/etc/fleet-imagewatch/scope.json, fleet-imagewatch.service + .timer",
            "  schedule       weekly, Tuesday 07:15 local (±5 min); Persistent=true",
            f"  scans          {images}",
            f"  pushes         {scope['imagewatch_url']}",
            f"  staleness      {scope['limits']['max_age_days']} days, the same limit drift.py uses",
            f"  token          {PUSH_ENV}, 0400 root; the run refuses if absent or looser",
            "  db             refreshed weekly by the runner, skipped java index; cache not captured",
            "  listens        nothing — the watch only posts outward",
            "  changes        nothing on the target; no upgrade, no restart",
            "  untouched      the prober config, Caddyfile, firewall, other targets",
            f"  runbook        {RUNBOOK}",
        ]
    )


print(plan_summary(host.name, scope_for(host.name)))

# The secret check comes first: if the operator has not placed the push token,
# this stops before a binary is installed or a file is touched.
server.shell(
    name="Verify the push token is present and root-only",
    commands=[
        f"""
if [ ! -s {PUSH_ENV} ]; then
    echo "fleet-imagewatch: {PUSH_ENV} is missing; place it by hand, mode 0400 owned by root:" >&2
    echo "fleet-imagewatch:   install -m 0400 -o root -g root /path/to/local/push.env {PUSH_ENV}" >&2
    exit 1
fi
mode=$(stat -c '%a' {PUSH_ENV})
if [ "$mode" != "400" ]; then
    echo "fleet-imagewatch: {PUSH_ENV} is mode $mode, not 400" >&2
    exit 1
fi
"""
    ],
    _sudo=True,
)

apt.packages(
    name="Install curl for the scanner download",
    packages=["curl"],
    present=True,
    _sudo=True,
)

# The scanner binary, pinned by the declaration: the installed version is
# checked first so a re-run is a no-op, and the tarball's checksum is verified
# against the release's checksums file before anything is extracted.
server.shell(
    name="Install the pinned Trivy release",
    commands=[
        f"""
set -e
version="{trivy_version()}"
if command -v trivy >/dev/null 2>&1; then
    installed=$(trivy version 2>/dev/null | sed -n 's/^Version: //p' | head -1)
    if [ "$installed" = "${{version#v}}" ]; then
        echo "fleet-imagewatch: trivy $installed already installed"
        exit 0
    fi
fi
arch=$(uname -m)
case "$arch" in
    x86_64) asset="Linux-64bit" ;;
    aarch64|arm64) asset="Linux-ARM64" ;;
    *) echo "fleet-imagewatch: unsupported architecture $arch" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
base="https://github.com/aquasecurity/trivy/releases/download/$version"
file="trivy_${{version#v}}_$asset.tar.gz"
curl -fsSL -o "$tmp/$file" "$base/$file"
curl -fsSL -o "$tmp/checksums.txt" "$base/trivy_${{version#v}}_checksums.txt"
(cd "$tmp" && grep "$file" checksums.txt > sum.txt && sha256sum -c sum.txt)
tar -xzf "$tmp/$file" -C "$tmp" trivy
install -m 0755 -o root -g root "$tmp/trivy" /usr/local/bin/trivy
"""
    ],
    _sudo=True,
)

files.directory(
    name="Create the imagewatch configuration directory",
    path=CONFIG_DIR,
    user="root",
    group="root",
    mode="700",
    _sudo=True,
)

files.directory(
    name="Create the imagewatch state directory",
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
    name="Install the imagewatch runner",
    src="deploy/scripts/fleet_imagewatch.py",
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


_unit("fleet-imagewatch.service")
_unit("fleet-imagewatch.timer")

systemd.daemon_reload(
    name="Reload systemd only when a unit changed",
    _sudo=True,
    _if=lambda: any(unit.did_change() for unit in units),
)

systemd.service(
    name="Enable and start fleet-imagewatch.timer",
    service="fleet-imagewatch.timer",
    running=True,
    enabled=True,
    _sudo=True,
)

# The plan's proof, run on the target: the timer is enabled, the scope parses, and a
# dry run prints the plan without refreshing a database or posting a heartbeat.
server.shell(
    name="Verify the timer, the scope and the dry run",
    commands=[
        f"""
state=$(systemctl is-enabled fleet-imagewatch.timer)
if [ "$state" != "enabled" ]; then
    echo "fleet-imagewatch: fleet-imagewatch.timer is $state, not enabled" >&2
    exit 1
fi
if ! python3 -c "import json; json.load(open('{SCOPE_FILE}'))"; then
    echo "fleet-imagewatch: {SCOPE_FILE} does not parse" >&2
    exit 1
fi
/usr/local/bin/fleet-imagewatch run --dry-run
"""
    ],
    _sudo=True,
)
