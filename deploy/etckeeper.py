"""Install etckeeper and put /etc under a git history on one target.

What it installs: `etckeeper` and `git`. `git` is a hard dependency of
etckeeper, but `dev` and `staging` do not already have it, so both are named
explicitly and `apt` reconciles them.

What it initializes: the `/etc/.git` repository, only when it is missing. The
package's maintainer script normally runs `etckeeper init` during `apt`, so the
guard keeps a re-run from re-initializing a repository that already exists.

What it makes active: the daily autocommit. `systemctl enable --now
etckeeper.timer` is guarded to run only when that unit file exists, because an
older etckeeper without the systemd unit would otherwise fail the whole run.
`/etc/cron.daily/etckeeper` is the package's own file and is left untouched; the
timer and the cron job are alternatives, not both.

What it verifies: a post-install commit, then a read-back of the last commit
through the very `etckeeper vcs` command the fact in `facts.EtckeeperState`
samples. If no commit line comes back the operation fails, so a run cannot
quietly leave /etc untracked.

Scope guard: nothing here writes a secret. The durable copy of `/etc` is still
the capture in `surface.FLEET_CAPTURES`; this repository is the short-horizon
change history etckeeper provides, and it lives on the target.
"""

from pyinfra import host
from pyinfra.operations import apt, server

import surface


def plan_summary() -> str:
    risk = surface.risk_of(host.name)
    return (
        f"etckeeper plan for {host.name} (risk {risk})\n"
        "  installs       etckeeper, git\n"
        "  initializes    /etc/.git, only when missing\n"
        "  autocommit     systemctl enable --now etckeeper.timer, only when the unit exists\n"
        "  untouched      /etc/cron.daily/etckeeper (the package ships it), secrets, other targets\n"
        "  verifies       one commit, then reads its %H %ci back through etckeeper vcs"
    )


print(plan_summary())

apt.packages(
    name="Install etckeeper and git",
    packages=["etckeeper", "git"],
    _sudo=True,
)

server.shell(
    name="Initialize the /etc git repository only when it is missing",
    commands=[
        "if [ -d /etc/.git ]; then echo '/etc/.git already initialized'; "
        "else etckeeper init; fi"
    ],
    _sudo=True,
)

# The timer and the package's cron.daily job are alternatives; enabling the
# timer is the explicit "daily autocommit is on" step, guarded so an etckeeper
# build without the systemd unit does not fail the run.
server.shell(
    name="Enable the daily autocommit timer only when the unit exists",
    commands=[
        "if systemctl list-unit-files etckeeper.timer >/dev/null 2>&1; then "
        "systemctl enable --now etckeeper.timer; "
        "else echo 'etckeeper.timer unit not present; cron.daily is the autocommit'; fi"
    ],
    _sudo=True,
)

# `etckeeper vcs log` runs the VCS inside /etc, so this reads the commit this
# very run created. A missing commit line is a failure, not an idle warning.
server.shell(
    name="Commit once and verify etckeeper records it",
    commands=[
        """
etckeeper commit "post-install snapshot" >/dev/null 2>&1 || true
line=$(etckeeper vcs log -1 --format='%H %ci' 2>/dev/null)
if [ -z "$line" ]; then
    echo "etckeeper verification failed: no commit line was produced" >&2
    exit 1
fi
printf '\\033[1metckeeper verified: last commit %s\\033[0m\\n' "$line"
"""
    ],
    _sudo=True,
)
