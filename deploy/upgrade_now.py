"""One full `apt` upgrade on one target, and nothing else.

Why: every target has been left alone long enough to accumulate a kernel
backlog — `apps` was running a 41-week-old kernel with 19 installed images
pending, the customer target 436 days with `6.12.41` against `6.12.116` installed.
The standing policy (`deploy/upgrade_policy.py`) only ever installs security
updates *after* this file has brought the target to a known state, so the two are
deliberately separate: this one is a one-off with its own approval, and a re-run
of the policy can never start an upgrade.

What it does, in one shell script so no step can run out of order: take a fleet
lock on `/run/fleet-upgrade.lock`, refuse a half-configured package, refresh the
index, and `dist-upgrade` with `--force-confold`. `apt full-upgrade` and
`apt-get dist-upgrade` are the same operation; the latter is written because it
is what Debian documents.

What it leaves alone: no `autoremove`, no `autoclean` (`AGENTS.md` forbids the
first on the customer target, and the disks are at 3–25%), no reboot (that is
`deploy/reboot.py`, separately planned and separately approved), and no service
restart of its own — where `needrestart` is installed its own hooks restart what
a patched library needs, and on `apps` and `dev` it is not installed until
after their reboots.

**Neither the upgrade nor a later reboot can be undone.** The recovery path is
the M8 rebuild plus the backup, not a downgrade; the plan says so because the
operator discovers it afterwards otherwise.

`Dpkg::Lock::Timeout=300` means a run that meets `apt-daily` waits rather than
interleaves, and a run that still cannot proceed fails so it can be re-run
deliberately.
"""

import json
import pathlib

from pyinfra import host
from pyinfra.operations import server

import surface

SNAPSHOT_DIR = pathlib.Path(__file__).parent.parent / "snapshots"

LOCK = "/run/fleet-upgrade.lock"

#: Seconds to wait for the fleet lock before giving up. Long enough to clear a
#: stray run, short enough that a stuck one is visible rather than queued behind.
LOCK_WAIT = 60


def plan_summary() -> str:
    """Name the risk class, what the last observation saw, and what cannot be undone.

    The change set is read from `snapshots/<target>.json` rather than guessed:
    the upgrade refreshes the index first, so what is listed here is what was
    true when the target was last observed, with that age stated. A plan that
    printed a package list without its age would be claiming a freshness it does
    not have.
    """
    risk = surface.risk_of(host.name)
    path = SNAPSHOT_DIR / f"{host.name}.json"
    try:
        observed = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        observed = None

    if observed is None:
        seen = (
            f"no usable observation at {path.name} — run `uv run python observe.py "
            f"{host.name}` first; the list is enumerated at apply time instead"
        )
    else:
        packages = observed.get("upgradable") or []
        listed = ", ".join(packages) if packages else "none at the last observation"
        seen = (
            f"{len(packages)} package(s) at {observed.get('collected_at', 'an unknown time')}"
            f": {listed}"
        )

    return (
        f"one-off upgrade plan for {host.name} (risk {risk})\n"
        f"  observed       {seen}\n"
        "  runs           apt-get update, then apt-get dist-upgrade --force-confold\n"
        "                 (the index refresh means the atomic change set is known\n"
        "                 only once it runs; this list may be older or smaller)\n"
        "  leaves alone   no autoremove, no autoclean, no reboot, no service restart\n"
        "                 of this file's own, other targets\n"
        "  cannot undo    the upgrade is irreversible, and so is the reboot that\n"
        "                 follows it in deploy/reboot.py; recovery is the M8 rebuild\n"
        "                 plus the backup, not a downgrade\n"
        f"  lock           {LOCK}, {LOCK_WAIT}s, refuses rather than interleaves"
    )


print(plan_summary())

# One string, not a list: `server.shell` joins a list with `&&`, which turns an
# `if … then … fi` into nonsense. The same reason `upgrade_policy.check_command()`
# returns a single script.
UPGRADE_SCRIPT = "\n".join(
    [
        "set -eu",
        f"exec 9>{LOCK}",
        f"if ! flock -w {LOCK_WAIT} 9; then",
        f'    echo "upgrade: another run holds {LOCK}; nothing was changed" >&2',
        "    exit 1",
        "fi",
        # A half-applied upgrade found here is fixed first: continuing would leave
        # dpkg in a worse state than it started, and `--force-confold` cannot
        # repair a package that was never configured.
        'if [ -n "$(dpkg --audit)" ]; then',
        '    echo "upgrade: dpkg --audit reports a half-configured package:" >&2',
        "    dpkg --audit >&2",
        "    exit 1",
        "fi",
        "export DEBIAN_FRONTEND=noninteractive",
        "apt-get update",
        "apt-get dist-upgrade -y -o Dpkg::Options::=--force-confold -o Dpkg::Lock::Timeout=300",
    ]
) + "\n"

server.shell(
    name="Refresh the index and dist-upgrade (irreversible)",
    commands=[UPGRADE_SCRIPT],
    _sudo=True,
)
