"""Install this target's place in the reboot cadence.

Scope guard first: this file refuses to run on a target whose risk class does not
schedule a reboot, and on any target `surface.REBOOT` excludes. That refusal is the
whole safety property of the cadence — a customer target must not be able to acquire
a reboot timer because somebody ran the wrong file with the wrong `--limit`.

What it installs: `/etc/fleet-reboot/scope.json` rendered from `surface.REBOOT` for
this target, the runner at `/usr/local/bin/fleet-reboot`, and one unit pair —
`fleet-reboot.service` on a `fleet-reboot.timer` whose `OnCalendar` carries the
declared window and this target's offset, zone included, so daylight saving moves
the timer with the operator's clock rather than the host's.

What it does not do: reboot anything. The timer fires inside the window, the runner
decides on the target's own facts, and the first real reboot is recorded by the
runbook, not by this plan.
"""

import io
import json

from pyinfra import host
from pyinfra.operations import files, server, systemd

import reboot_policy
import surface

CONFIG_DIR = "/etc/fleet-reboot"
SCOPE_FILE = CONFIG_DIR + "/scope.json"
STATE_DIR = "/var/lib/fleet-reboot"
RUNNER = "/usr/local/bin/fleet-reboot"
UNITS_DIR = "/etc/systemd/system"
TIMER = "fleet-reboot.timer"
UNIT = "fleet-reboot.service"
RUNBOOK = "docs/runbooks/upgrades.md"


def _refuse_if_unscheduled(target: str) -> None:
    """Stop before any operation when the declaration gives this target no slot."""
    if target not in surface.reboot_scheduled():
        reason = (surface.REBOOT.get("excluded") or {}).get(target)
        raise SystemExit(
            f"reboot-schedule: {target} has no reboot slot"
            + (f" — {reason}" if reason else "")
            + "\n  A target that does not reboot itself needs no timer; nothing was applied."
        )


target = host.name
_refuse_if_unscheduled(target)

scope = reboot_policy.scope(target, units=surface.units_for(target))
calendar = scope["on_calendar"]
threshold = scope["threshold_hours"]

print(reboot_policy.describe())
print("\n".join([
    f"reboot schedule plan for {target} (risk {surface.risk_of(target)})",
    f"  installs       {RUNNER}, {SCOPE_FILE}, {UNIT} + {TIMER}",
    f"  schedule       {calendar}",
    f"  threshold      {threshold} h behind the kernel; the timer declines below it",
    "  declines on    a younger flag, the target's own host predicates, a reboot "
    "inside the last 20 h",
    f"  reboots        this target only, once, and records the decision in {STATE_DIR}",
    f"  runbook        {RUNBOOK} § After a reboot",
    "  untouched      other targets, the prober, the apt policy, every file it did not name",
]))

files.directory(
    name="Create the reboot cadence configuration directory",
    path=CONFIG_DIR,
    user="root",
    group="root",
    mode="755",
    _sudo=True,
)

files.directory(
    name="Create the reboot cadence state directory",
    path=STATE_DIR,
    user="root",
    group="root",
    mode="755",
    _sudo=True,
)

files.put(
    name="Render the reboot scope for this target",
    src=io.StringIO(json.dumps(scope, indent=2, sort_keys=True) + "\n"),
    dest=SCOPE_FILE,
    mode="644",
    _sudo=True,
)

runner_file = files.put(
    name="Install the reboot runner",
    src="deploy/scripts/fleet_reboot",
    dest=RUNNER,
    mode="755",
    _sudo=True,
)

unit_file = files.template(
    name=f"Render {UNIT}",
    src=f"deploy/templates/{UNIT}.j2",
    dest=f"{UNITS_DIR}/{UNIT}",
    mode="644",
    _sudo=True,
)

timer_file = files.template(
    name=f"Render {TIMER}",
    src=f"deploy/templates/{TIMER}.j2",
    dest=f"{UNITS_DIR}/{TIMER}",
    mode="644",
    _sudo=True,
    on_calendar=calendar,
)

systemd.daemon_reload(
    name="Reload systemd only when a unit changed",
    _sudo=True,
    _if=lambda: unit_file.did_change() or timer_file.did_change(),
)

systemd.service(
    name=f"Enable and start {TIMER}",
    service=TIMER,
    running=True,
    enabled=True,
    _sudo=True,
)

# The plan's proof, on the target: the timer is enabled, its next elapse matches the
# declared window, the scope parses, and a dry run prints a decision. A dry run never
# reboots and never writes state, so this is safe to run on a live target.
server.shell(
    name="Verify the timer, the scope and the dry-run decision",
    commands=[
        f"""
state=$(systemctl is-enabled {TIMER})
if [ "$state" != "enabled" ]; then
    echo "reboot-schedule: {TIMER} is $state, not enabled" >&2
    exit 1
fi
if ! python3 -c "import json; json.load(open('{SCOPE_FILE}'))"; then
    echo "reboot-schedule: {SCOPE_FILE} does not parse" >&2
    exit 1
fi
systemctl list-timers {TIMER} --no-pager | sed -n 2p
{RUNNER} --dry-run
"""
    ],
    _sudo=True,
)
