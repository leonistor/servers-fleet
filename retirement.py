"""What one target removes when its retiring entries leave the fleet.

Pure by design, like `backup_scope.py` and `caddyfile.py`: this module reads the
declaration and returns data. It installs nothing, talks to no host, and deletes
nothing. `deploy/retire.py` executes the result, so what a target loses is
reviewable as a plan before it runs.

Two lists come out of the same declaration and they answer different questions:

- `stop`, `purge`, `volumes`, `delete` — what removal *is*, in the order it must
  happen: stop the thing, uninstall it, delete what it wrote.
- `archives` — the paths a `pre-retirement` snapshot must already cover. This is
  the gate, and it is computed separately from the deletion list on purpose: a path
  can be deleted because a deployment's stance says so (`zen`), and a path can be
  deleted only because an archive exists (`affine`). An artifact that holds nothing
  unreproducible says `redeployable`; anything else has to be covered.

A path inside another deleted path is dropped, so `/srv/reminder-app/.env` does not
produce a second `rm` after `/srv/reminder-app` is gone.
"""

from __future__ import annotations

import shlex

import backup_scope
import surface

RETIRE = "retire"

# Where the runner prepares a consistent SQLite copy before the snapshot is taken.
# A database is never read in place, so the snapshot holds the staged file, and the
# gate has to accept either path: the declared one, or the copy the runner makes.
STAGING = "/var/lib/fleet-backup/staging"


def _snapshot_paths(entry: dict) -> list[str]:
    """The paths in the repository that would hold this capture."""
    if entry["kind"] == "sqlite":
        staged = f"{STAGING}/{entry['deployment']}/{entry['path'].rsplit('/', 1)[-1]}"
        return [entry["path"], staged]
    return [entry["path"]]


def _target_of(name: str, entry: dict, deployments: dict) -> str | None:
    """The target that holds a retiring entry, deployment or artifact."""
    if name in deployments:
        return deployments[name]["target"]
    return entry.get("target")


def _nested(path: str, roots: list[str]) -> bool:
    """True when `path` sits inside one of `roots` and is not a root itself."""
    return any(
        path != root and path.startswith(root.rstrip("/") + "/") for root in roots
    )


def plan(target: str, dispositions=None, deployments=None, env_files=None, data=None) -> dict:
    """Everything one target removes, grouped by the operation that removes it."""
    dispositions = surface.DISPOSITIONS if dispositions is None else dispositions
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    env_files = surface.ENV_FILES if env_files is None else env_files
    data = surface.DATA if data is None else data

    stop: list[dict] = []
    purge: list[str] = []
    volumes: list[dict] = []
    paths: list[dict] = []

    def add_path(path, name, archive):
        paths.append({"path": path, "name": name, "archive": archive})

    for name, entry in dispositions.items():
        if entry.get("decision") != RETIRE:
            continue
        if _target_of(name, entry, deployments) != target:
            continue

        if name not in deployments:  # an artifact: one path, no unit, no package
            add_path(entry["path"], name, not entry.get("redeployable"))
            continue

        if entry.get("unit"):
            stop.append({"kind": "unit", "value": entry["unit"], "name": name})
        if entry.get("compose"):
            stop.append({"kind": "compose", "value": entry["compose"], "name": name})
        if entry.get("container"):
            stop.append({"kind": "container", "value": entry["container"], "name": name})
        if entry.get("package"):
            purge.append(entry["package"])

        stance = (surface.BACKUP.get(name) or {}).get("pre_retirement")
        persists = bool((data.get(name) or {}).get("persists_state"))
        # A declared `skip` is a decision with a reason; anything that persists and
        # says `required` must already be in the repository.
        archive = persists and stance != "skip"

        if entry.get("volume"):
            volumes.append({"volume": entry["volume"], "name": name, "archive": archive})

        for path in entry.get("paths", []):
            add_path(path, name, archive)
        # Data and environment files can sit outside the root the deployment owns;
        # the ones inside it are dropped below.
        if not entry.get("volume"):  # the volume removal takes its data with it
            for path in (data.get(name) or {}).get("paths", []):
                add_path(path, name, archive)
        for env in env_files.get(name, []):
            add_path(env["path"], name, archive)

    roots = [entry["path"] for entry in paths]
    kept: list[dict] = []
    seen: set[str] = set()
    for entry in sorted(paths, key=lambda item: len(item["path"])):
        if entry["path"] in seen or _nested(entry["path"], roots):
            continue
        seen.add(entry["path"])
        kept.append(entry)

    # A stopped unit and a purged package can leave their processes behind: bm2's
    # children were reparented to init, and inbucket kept running after its package
    # was removed. Anything still running out of a retired path, or out of a purged
    # package, is residue and has to go before the paths are deleted.
    kill = sorted({entry["path"] for entry in kept} | set(purge))

    return {
        "target": target,
        "stop": stop,
        "kill": kill,
        "purge": purge,
        "volumes": volumes,
        "delete": kept,
        "archives": required_archives(target, dispositions, deployments),
    }


def required_archives(target: str, dispositions=None, deployments=None) -> list[dict]:
    """Paths a `pre-retirement` snapshot must cover before this target loses them."""
    dispositions = surface.DISPOSITIONS if dispositions is None else dispositions
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    # `scope["archive"]` is exactly what the pre-retirement pass takes: the
    # `archive`-kind captures plus every capture of a stance-`required` deployment.
    # It is the list the gate must find in the repository, so it is read rather than
    # recomputed here.
    scope = backup_scope.scope_for(target)
    out: list[dict] = []
    seen: set[tuple] = set()
    for entry in scope["archive"]:
        paths = _snapshot_paths(entry)
        key = tuple(paths)
        if key in seen:
            continue
        seen.add(key)
        out.append({"paths": paths, "name": entry["deployment"]})
    # An artifact that holds nothing unreproducible says so; anything else is data
    # until an archive proves it is in the repository.
    for name, entry in dispositions.items():
        if entry.get("decision") != RETIRE or name in deployments:
            continue
        if entry.get("target") != target or entry.get("redeployable"):
            continue
        key = (entry["path"],)
        if key in seen:
            continue
        seen.add(key)
        out.append({"paths": [entry["path"]], "name": name})
    return out


# Reads the repository, prints what is missing, exits non-zero when anything is.
# `python3` because parsing restic's JSON in a shell would be its own bug. Each
# argument is one capture's alternatives joined by `|`, so a database satisfies the
# gate from either its declared path or the copy the runner staged.
CHECK = (
    "import json,sys;"
    "snapshots=json.load(sys.stdin);"
    "have={p for s in snapshots for p in s.get('paths',[])};"
    "groups=[g.split('|') for g in sys.argv[1:]];"
    "missing=[g for g in groups if not any(p in have for p in g)];"
    "[print('missing pre-retirement archive:', ' or '.join(g)) for g in missing];"
    "sys.exit(1 if missing else 0)"
)

GATE = """\
set -eu
set -a
. {credentials}
set +a
export RESTIC_REPOSITORY={repository}
export RESTIC_PASSWORD_FILE={password}
restic snapshots --tag pre-retirement --json | python3 -c {check} {paths}
"""


def gate_command(plan: dict) -> str:
    """The read-only command that refuses a deletion without its archive."""
    return GATE.format(
        credentials=backup_scope.CREDENTIALS_FILE,
        repository=backup_scope.REPOSITORY,
        password=backup_scope.PASSWORD_FILE,
        check=shlex.quote(CHECK),
        paths=" ".join(
            shlex.quote("|".join(entry["paths"])) for entry in plan["archives"]
        ),
    )
