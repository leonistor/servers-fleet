"""Mask the daemons no target needs — the mDNS stack on `staging.example`, today.

Why: the console's first honest run reported `avahi-daemon` listening on
`udp/5353`, `58946` and `50300` on every interface of the LAN target. Nothing in this
repository uses it — `staging.example` resolves through the router's DNS, no runbook
references a `.local` name, and the daemon publishes no custom service — while the
fleet's rule is that a service which is not the proxy binds loopback. `ufw`
already admits only 22/80/443 there, so this closes the bind rather than an open
door; it is the second of the two layers the fleet promises.

What it masks: `avahi-daemon.service`, `avahi-daemon.socket` and
`cups-browsed.service`. The socket matters because avahi is socket-activated, and
masking only the service leaves systemd free to start it on the next lookup.
`cups-browsed` is masked with it because it `Requires` avahi: leaving it enabled
on a target without avahi produces a dead unit on every boot, which is a drift finding
of its own.

What it leaves alone: `cupsd` keeps its `127.0.0.1:631` bind, and the cups packages
stay installed. Removing a printing stack is a package decision with its own
rollback; this file closes listeners and nothing else.

Idempotent: `systemctl mask --now` is a no-op on an already-masked unit, and the
read-back fails the run if any of the three is not masked afterwards.
"""

from pyinfra import host
from pyinfra.operations import server

import surface

#: What is masked, and the read-back uses the same list so the two cannot drift.
UNITS = ("avahi-daemon.service", "avahi-daemon.socket", "cups-browsed.service")

#: Units this file must not touch, named so the plan says what it leaves running.
UNTOUCHED = ("cups", "cupsd on 127.0.0.1:631")


def plan_summary() -> str:
    risk = surface.risk_of(host.name)
    return (
        f"hygiene plan for {host.name} (risk {risk})\n"
        f"  masks          {', '.join(UNITS)}\n"
        f"  untouched      {', '.join(UNTOUCHED)}, the cups packages, every other target\n"
        "  changes        no route, no capture, no secret, no package removal\n"
        "  verifies       systemctl is-enabled reports 'masked' for each unit"
    )


print(plan_summary())

server.shell(
    name="Mask the mDNS stack and the browser that depends on it",
    commands=[f"systemctl mask --now {' '.join(UNITS)}"],
    # The fleet's drop-in makes sudo passwordless for `operator`; polkit would still ask
    # for an interactive prompt on a `systemctl mask` run as the user, so the unit
    # operations go through sudo like every other privileged step in deploy/.
    _sudo=True,
)

server.shell(
    name="Read back: every unit is masked",
    commands=[
        "for unit in " + " ".join(UNITS) + "; do "
        'state="$(systemctl is-enabled "$unit" 2>&1 || true)"; '
        'if [ "$state" != "masked" ]; then echo "$unit is $state, not masked" >&2; exit 1; fi; '
        "done"
    ],
    _sudo=True,
)
