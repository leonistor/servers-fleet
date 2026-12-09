"""Put the standing apt policy on one target: two packages, two drop-ins, one read.

The text, the guard and the read-back live in `upgrade_policy.py`, which is pure
and tested offline; this file only declares the five operations. Keeping them
apart is the same split as `deploy/monitor.py` and `monitor_config.py`, and it is
what lets the drop-in's bytes and the check's comparison be verified without a
host.

What it installs: `unattended-upgrades` and `needrestart`, reconciled, so a
second run plans no instalment. What it writes:
`/etc/apt/apt.conf.d/52fleet-unattended-upgrades` and
`/etc/needrestart/conf.d/60-fleet-unattended-upgrades.conf`, both 0644
root:root, neither replacing a packaged file. What it reads: the guard that
refuses a drop-in path which is not a regular file, and `check_command()`'s
read-back of `apt-config dump` at the end. Neither read needs root, and neither
writes.

What it leaves alone: `/etc/apt/apt.conf.d/20auto-upgrades`,
`50unattended-upgrades` and `99cloud-a`, every other packaged file, the reboot
(that is `deploy/reboot.py`) and package removal (nothing here runs
`autoremove`). The policy upgrades from the release archive and the security
suite, and from nothing else.
"""

import io

from pyinfra import host
from pyinfra.operations import apt, files, server

import upgrade_policy

print(upgrade_policy.plan_summary(host.name))

apt.packages(
    name="Install unattended-upgrades and needrestart",
    packages=list(upgrade_policy.PACKAGES),
    present=True,
    _sudo=True,
)

# Before the writes: a drop-in path that is a symlink or another kind of file is
# refused here rather than followed by `files.put` (see `upgrade_policy`).
server.shell(
    name="Refuse a drop-in path that is not a regular file (read-only)",
    commands=[upgrade_policy.guard_command()],
)

files.put(
    name="Write the fleet apt policy drop-in",
    src=io.StringIO(upgrade_policy.apt_dropin()),
    dest=upgrade_policy.APT_DROPIN,
    mode="644",
    user="root",
    group="root",
    _sudo=True,
)

files.put(
    name="Write the fleet needrestart drop-in",
    src=io.StringIO(upgrade_policy.needrestart_dropin()),
    dest=upgrade_policy.NEEDRESTART_DROPIN,
    mode="644",
    user="root",
    group="root",
    _sudo=True,
)

# The last operation, and the only one a converged host needs: it fails on a
# value the declaration does not state, whether that value came from this file,
# a packaged drop-in or the provider's.
server.shell(
    name="Read back the effective apt policy (read-only, writes nothing)",
    commands=[upgrade_policy.check_command()],
)
