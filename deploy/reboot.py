"""Reboot one target, and refuse when nothing asks for it.

Why: a kernel that is installed but not running is a patched kernel the target is
not using, and M7's whole point is to close that gap. The upgrade leaves it
pending by design — `deploy/upgrade_now.py` never reboots — so the reboot is its
own planned, separately approved act. Keeping it apart means the customer's
approval for "upgrade" does not carry the reboot with it.

**A reboot is not reversible.** It also cannot be planned away: the host stops
answering for as long as the firmware, the boot loader and the services take.
`pyinfra` waits for the host to answer again and the operation fails if it does
not, which is the only thing here that can be observed from the controller.

What it requires first, read-only: `/var/run/reboot-required` is present, or a
kernel newer than `uname -r` is installed in `/boot`. A run where neither holds
fails *before* the reboot, so a stale instruction cannot restart a healthy target
for no reason.

The verification after the host answers is not this file's job and cannot be: it
differs per target. It is written down once, in `docs/runbooks/upgrades.md`
under "After a reboot", and each target's task names the signals to check there.
"""

from pyinfra import host
from pyinfra.operations import server

import surface

#: Seconds to wait after the command before the host is expected to go down.
#: Long enough for the reply to reach the controller, short enough not to pad a
#: maintenance window.
REBOOT_DELAY = 5

#: How long pyinfra waits for the host to answer again. Generous: a kernel boot
#: on the customer target includes service startup, and a timeout there is a false
#: alarm about a target that is merely slow.
REBOOT_TIMEOUT = 600

PREFLIGHT = "\n".join(
    [
        "set -eu",
        'running="$(uname -r)"',
        'newest="$(ls /boot/vmlinuz-* 2>/dev/null | sed \'s|.*/vmlinuz-||\' | sort -V | tail -1)"',
        "if [ -f /var/run/reboot-required ]; then",
        '    echo "reboot: /var/run/reboot-required is present"',
        "    cat /var/run/reboot-required.pkgs 2>/dev/null || true",
        "    exit 0",
        "fi",
        'if [ -n "$newest" ] && [ "$newest" != "$running" ] &&',
        '   [ "$(printf \'%s\\n%s\\n\' "$running" "$newest" | sort -V | tail -1)" = "$newest" ]; then',
        '    echo "reboot: $newest is installed and newer than the running $running"',
        "    exit 0",
        "fi",
        'echo "reboot: nothing requires a reboot on $(hostname) — running $running,'
        ' newest installed ${newest:-none}, no /var/run/reboot-required" >&2',
        "exit 1",
    ]
) + "\n"


def plan_summary() -> str:
    return (
        f"reboot plan for {host.name} (risk {surface.risk_of(host.name)})\n"
        "  requires       /var/run/reboot-required, or a kernel newer than the\n"
        "                 running one installed in /boot — otherwise the run fails\n"
        "                 before the reboot and nothing is restarted\n"
        f"  runs           one reboot; pyinfra waits up to {REBOOT_TIMEOUT}s for the\n"
        "                 host to answer and fails if it does not\n"
        "  cannot undo    a reboot is irreversible, and the host is unreachable for\n"
        "                 the length of its boot; every service on it goes with it\n"
        "  verifies       per target, after the host answers: docs/runbooks/upgrades.md\n"
        "                 under \"After a reboot\"\n"
        "  leaves alone   every file, every package, every unit, other targets"
    )


print(plan_summary())

# Read-only, and first: a reboot that nothing asked for is a self-inflicted
# outage, so the refusal has to happen before `server.reboot` is reached.
server.shell(
    name="Refuse a reboot nothing requires (read-only)",
    commands=[PREFLIGHT],
)

server.reboot(
    name="Reboot the target (irreversible)",
    delay=REBOOT_DELAY,
    reboot_timeout=REBOOT_TIMEOUT,
    _sudo=True,
)
