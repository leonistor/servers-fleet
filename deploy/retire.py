"""Remove a target's retired set, gated on the archives that make it safe.

The plan comes from `retirement.plan()`, which reads `surface.DISPOSITIONS`: what
stops, what is uninstalled, what volumes and paths are deleted. Nothing here is
inferred from what a target happens to be running — a retirement that the declaration
does not name does not happen, and one it names cannot be forgotten.

The first operation is the gate, and it is read-only: every path whose deletion
needs a `pre-retirement` archive is checked against the repository, and a missing
one stops the whole run before anything is stopped or deleted. A refusal costs
nothing; a deletion without its archive costs the data.

Order, because it matters: stop, uninstall, kill what survived, remove the
volume, then delete the paths. The kill comes after the purge because a unit that
was still enabled at stop time restarts its process, and `vikunja` did exactly
that on the customer target. Deleting a compose directory before its stack is down leaves containers
running with no definition, which is worse than either state.
"""

import io
import json
import shlex

from pyinfra import host
from pyinfra.operations import apt, files, server

import backup_scope
import retirement

plan = retirement.plan(host.name)

if plan["archives"]:
    server.shell(
        name="Refuse when a path's pre-retirement archive is missing",
        commands=[
            retirement.gate_command(plan)
        ],
        _sudo=True,
    )

stop_commands: list[str] = []
for item in plan["stop"]:
    value = shlex.quote(item["value"])
    if item["kind"] == "unit":
        stop_commands.append(f"systemctl disable --now {value} 2>/dev/null || true")
        # Package units live under /usr/lib and go with their package; a hand-made
        # one lives here and has to be removed or it comes back on reload.
        files.file(
            name=f"Remove the unit file for {item['value']}",
            path=f"/etc/systemd/system/{item['value']}",
            present=False,
            _sudo=True,
        )
    elif item["kind"] == "compose":
        stop_commands.append(
            f"if [ -d {value} ]; then (cd {value} && docker compose down --remove-orphans) || true; fi"
        )
    elif item["kind"] == "container":
        stop_commands.append(f"docker rm -f {value} 2>/dev/null || true")

if stop_commands:
    # Every command tolerates its target being gone, so a second run is a no-op
    # rather than a failure after the paths were already deleted.
    server.shell(
        name="Stop what the retired deployments ran",
        commands=stop_commands,
        _sudo=True,
    )

if plan["stop"]:
    server.shell(
        name="Reload systemd after the unit removals",
        commands=["systemctl daemon-reload"],
        _sudo=True,
    )

if plan["purge"]:
    # A package's unit is named after it; stopping it first means the purge is not
    # the only thing standing between a restart and a dead deployment.
    server.shell(
        name="Stop the units of the retired packages",
        commands=[
            f"systemctl disable --now {shlex.quote(package)}.service 2>/dev/null || true"
            for package in plan["purge"]
        ],
        _sudo=True,
    )

    apt.packages(
        name="Uninstall the retired packages",
        packages=plan["purge"],
        present=False,
        purge=True,
        _sudo=True,
    )

if plan["kill"]:
    # Match on the executable and working directory, never on the command line:
    # the shell running this has every pattern in its own argv, and `pkill -f`
    # killed the session that was doing the killing. A reparented child still
    # points at the path it was started from, which is what this finds.
    patterns = " ".join(shlex.quote(pattern) for pattern in plan["kill"])
    scan = (
        'for proc in /proc/[0-9]*; do pid=${proc#/proc/}; [ "$pid" = "$$" ] && continue; '
        'target=$(readlink "$proc/exe" 2>/dev/null) $(readlink "$proc/cwd" 2>/dev/null); '
        'for p in %s; do case "$target" in *"$p"*) kill -%s "$pid" 2>/dev/null; break;; esac; done; '
        'done'
    )
    server.shell(
        name="Kill what the stopped units left running",
        commands=[scan % (patterns, "TERM"), "sleep 2", scan % (patterns, "KILL")],
        _sudo=True,
    )



for volume in plan["volumes"]:
    server.shell(
        name=f"Remove the volume {volume['volume']}",
        commands=[f"docker volume rm {shlex.quote(volume['volume'])} 2>/dev/null || true"],
        _sudo=True,
    )

if plan["delete"]:
    paths = " ".join(shlex.quote(entry["path"]) for entry in plan["delete"])
    server.shell(
        name="Delete the retired paths and report what was freed",
        commands=[
            f'for p in {paths}; do if [ -e "$p" ]; then du -sh "$p"; rm -rf "$p"; fi; done',
            "df -h / | tail -1",
        ],
        _sudo=True,
    )

# A retirement deletes declared paths from this target, but the scheduled capture
# reads its list of paths from /etc/fleet-backup/scope.json. A scope still naming
# a deleted path fails the next timer run — exactly what happened on 2026-11-07,
# when `/etc/vikunja/config.yml` was retired but the scope still named it and the
# 02:21 capture failed on a path that no longer existed. Re-render the scope in
# the same change so a deleted path cannot fail the next capture.
files.put(
    name="Re-render the capture scope so a deleted path cannot fail the next capture",
    src=io.StringIO(
        json.dumps(backup_scope.scope_for(host.name), indent=2, sort_keys=True) + "\n"
    ),
    dest="/etc/fleet-backup/scope.json",
    mode="644",
    _sudo=True,
)
