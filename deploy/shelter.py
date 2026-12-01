"""Close an edge target's public exposure: firewall, intrusion filter, resolver.

What this installs, on a target the declaration calls `edge`:

- `ufw`, default deny inbound and allow outbound, admitting `22`, `80` and `443`.
  The rules are written before the firewall is enabled, and the enable is its own
  operation, so a failed rule write cannot be followed by an enable that locks the
  operator out of a target they reach over ssh. A target that declares a LAN service
  additionally admits that port from the declared network alone — `surface.LAN_SERVICES`
  is the source, so the rule and the drift permit cannot disagree.
- `fail2ban` with the stock `sshd` jail on the systemd backend.
- A `systemd-resolved` drop-in that turns off LLMNR, on targets where that unit
  exists. Written by content comparison, so a re-run does not restart the resolver
  for nothing.
- On the target that hosts `storefront-app`: the unit that supervises it. It is
  installed and enabled, not started — the hand-started process still holds `:4321`
  and `:3000`, so the swap is the documented one-time step in
  `docs/runbooks/storefront-app-unit.md` rather than something a re-run would repeat.

A `provider: local` target gets none of the hardening: AGENTS.md ("Exposure is
declared per target") makes a home target trusted, its listeners declared rather than
closed, and it is not given a host firewall, a masked discovery daemon, or a
port-scoped admission a later use of the target would have to unpick. Like Docker,
anything already installed there stays where it is — this file adds none of it,
and it removes nothing. `shelter.lan_rules` skips a permit whose port is `None`
for the same reason, and `drift.py` judges a local target's listeners against the
declaration instead of against a firewall.

Scope guard: this file does not delete anything and does not retire anything. It
runs before `deploy/retire.py` on every target, so the firewall exists while the
deletions happen.
"""

import io

from pyinfra import host
from pyinfra.operations import apt, files, server, systemd

import shelter
import surface

if not surface.is_local(host.name):
    apt.packages(
        name="Install the host firewall and the intrusion filter",
        packages=["ufw", "fail2ban"],
        _sudo=True,
    )

    jail = files.put(
        name="Enable the sshd jail",
        src=io.StringIO(shelter.JAIL_TEXT),
        dest=shelter.JAIL_PATH,
        mode="644",
        _sudo=True,
    )

    systemd.service(
        name="Run fail2ban",
        service="fail2ban",
        running=True,
        enabled=True,
        _sudo=True,
    )

    # The jail is a file; the daemon reads it at start, so a change needs a restart.
    systemd.service(
        name="Restart fail2ban when its jail changed",
        service="fail2ban",
        restarted=True,
        _sudo=True,
        _if=lambda: jail.did_change(),
    )

    # Rules first, enable after — in that order, and in separate operations.
    server.shell(
        name="Default deny inbound, allow outbound",
        commands=["ufw --force default deny incoming", "ufw --force default allow outgoing"],
        _sudo=True,
    )

    server.shell(
        name="Admit ssh, http and https",
        commands=[f"ufw allow {port}" for port in shelter.ADMITTED],
        _sudo=True,
    )

    # A declared LAN service is admitted from its own network only. Written before the
    # enable, like the edge rules, and derived from the declaration rather than named
    # here: a rule for a port no target declares would be an exposure the inventory
    # cannot see. An empty list on every target that offers nothing is the normal case.
    lan_permits = surface.lan_permits(host.name)
    if lan_permits:
        server.shell(
            name="Admit the declared LAN services from their own network",
            commands=shelter.lan_rules(lan_permits),
            _sudo=True,
        )

    server.shell(
        name="Enable the firewall now that ssh is admitted",
        commands=["ufw --force enable"],
        _sudo=True,
    )

    # The drop-in is inert where systemd-resolved is not installed, and correct if it
    # ever is; restarting the resolver only on a change keeps a re-run quiet.
    resolved = files.put(
        name="Turn off the LLMNR responder",
        src=io.StringIO(shelter.RESOLVED_TEXT),
        dest=shelter.RESOLVED_PATH,
        mode="644",
        _sudo=True,
    )

    server.shell(
        name="Apply the resolver change where the unit runs",
        commands=["systemctl try-restart systemd-resolved 2>/dev/null || true"],
        _sudo=True,
        _if=lambda: resolved.did_change(),
    )

# The unit belongs to the deployment, so the declaration decides which target gets
# it rather than a hostname written into this file. It is not hardening: it is how
# the customer's site runs, on whatever target the declaration names.
if surface.DEPLOYMENTS["storefront-app"]["target"] == host.name:
    files.put(
        name="Install the unit that supervises storefront-app",
        src=io.StringIO(shelter.unit_text()),
        dest=shelter.UNIT_PATH,
        mode="644",
        _sudo=True,
    )

    systemd.service(
        name="Enable storefront-app so it returns after a reboot",
        service=shelter.UNIT_NAME,
        enabled=True,
        _sudo=True,
    )
