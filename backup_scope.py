"""The per-target backup capture scope, derived from `surface.py`.

Pure by design: this module reads the declaration and returns JSON-serialisable
data. It installs nothing, talks to no host, writes no file, and holds no
secret. `deploy/backup.py` renders the result to `/etc/fleet-backup/scope.json`
so the capture set for a target is reviewable as a file diff before it runs.

`surface.py` owns the declaration (`BACKUP`, `BACKUP_KINDS`, `FLEET_CAPTURES`,
`ENV_FILES`); this module only flattens it for one target. A deployment that
shares another's store (`shared_with`) is resolved to that store's captures, so
the shared paths are captured once, under the deployment that owns them.
"""

from __future__ import annotations

import surface

# One repository for the whole fleet, written by push over HTTPS. See
# openspec/changes/data-backup/design.md — no target accepts an inbound
# connection, so the object store is the only reachable destination.
REPOSITORY = "s3:https://s3.nl-ams.scw.cloud/fleet-backups/fleet"

PASSWORD_FILE = "/etc/fleet-backup/password"
CREDENTIALS_FILE = "/etc/fleet-backup/credentials"

# The durable copy: a local restic repository on the holder's own array, pulled
# from `REPOSITORY` by the holder itself. It is a durability tier, not the LAN
# mirror's cache — see openspec/changes/vault-example-second-copy/design.md D-1.
# It authenticates with the fleet's one project-scoped bucket key, the same key
# every capture writes with: versioning on the bucket is what bounds what a key
# on a target can destroy, so a second, read-only application would be ceremony
# rather than a guarantee (D-2, amended).
SECOND_COPY = {
    "directory": "/srv/timemachine/fleet/restic",
    "units": ("fleet-second-copy.service", "fleet-second-copy.timer"),
}

# Stated policy, applied by the scheduled job on every target. See design.md —
# the customer target's scheduled prune is the one sanctioned exception.
RETENTION = {"keep_daily": 14, "keep_weekly": 8, "keep_monthly": 12}

# The one kind that is never scheduled: it is taken by the pre-retirement run.
ARCHIVE_KIND = "archive"


def _capture(deployment: str, capture: dict) -> dict:
    """Flatten one declared capture into the stable entry shape."""
    kind = capture["kind"]
    if kind not in surface.BACKUP_KINDS:
        raise ValueError(
            f"capture {capture['path']!r} for {deployment!r} has unknown kind {kind!r}; "
            f"expected one of {sorted(surface.BACKUP_KINDS)}"
        )
    return {
        "deployment": deployment,
        "path": capture["path"],
        "kind": kind,
        "stop": capture.get("stop"),
        "exclude": sorted(capture.get("exclude", [])),
    }


def _owner(name: str) -> str:
    """The deployment that actually declares captures for this one.

    Single step, because `validate_backup` already refuses a `shared_with` that
    points at another `shared_with` — a chain would be a second store owner and
    nothing in the fleet has one. Recursion here would be dead code.
    """
    if name not in surface.BACKUP:
        raise ValueError(f"deployment {name!r} has no BACKUP declaration")
    return surface.BACKUP[name].get("shared_with", name)


def _deployment_captures(target: str) -> list[dict]:
    """Captures declared by the deployments that live on `target`.

    A deployment that shares another's store contributes no entry of its own;
    the owner's captures appear once, labelled with the owner's name.
    """
    entries: list[dict] = []
    emitted: set[str] = set()

    for name in surface.BACKUP:
        if surface.DEPLOYMENTS[name]["target"] != target:
            continue

        owner = _owner(name)
        if owner in emitted:
            continue

        owner_target = surface.DEPLOYMENTS[owner]["target"]
        if owner_target != target:
            raise ValueError(
                f"deployment {name!r} on {target!r} shares with {owner!r} on "
                f"{owner_target!r}; a share cannot cross targets"
            )

        spec = surface.BACKUP[owner]
        if "captures" not in spec:
            raise ValueError(f"deployment {name!r} shares with {owner!r}, which declares no captures")

        emitted.add(owner)
        for capture in spec["captures"]:
            entries.append(_capture(owner, capture))

    return entries


def _fleet_captures(target: str) -> list[dict]:
    """What a target carries but no deployment owns, labelled `fleet`.

    A capture that names a `target` lives on that target only — the August Payload
    dump is on the customer target, and asking every other target to archive a path it
    does not have would fail their pre-retirement run.
    """
    return [
        _capture("fleet", capture)
        for capture in surface.FLEET_CAPTURES
        if capture.get("target") in (None, target)
    ]


def _env_captures(target: str) -> list[dict]:
    """Secret-bearing files named by `ENV_FILES` and `HOST_ENV_FILES`, once per path.

    The customer's `storefront-app` and `storefront-admin` both name the same `.env`; it
    must be captured once, because it is one file.

    `HOST_ENV_FILES` is read too, and that is why this function exists rather than
    only reading `ENV_FILES`: a stack's environment carries the API keys and the
    signing secrets, so a target that is rebuilt from this repository needs them back.
    Before this, a host-declared file was drift-checked for its mode and then left
    out of the scope — the declaration said "captured" and the runner never heard
    of it, which is exactly the gap `drift.py` reports as `unrendered` for any other
    capture. Restic encrypts, so the secret is not exposed by being captured; the
    repository password remains the boundary.
    """
    entries: list[dict] = []
    seen: set[str] = set()

    for deployment, files in surface.ENV_FILES.items():
        if surface.DEPLOYMENTS[deployment]["target"] != target:
            continue
        for entry in files:
            path = entry["path"]
            if path in seen:
                continue
            seen.add(path)
            entries.append({
                "deployment": "env",
                "path": path,
                "kind": "files",
                "stop": None,
                "exclude": [],
            })

    for entry in surface.HOST_ENV_FILES.get(target, []):
        path = entry["path"]
        if path in seen:
            continue
        seen.add(path)
        entries.append({
            "deployment": "env",
            "path": path,
            "kind": "files",
            "stop": None,
            "exclude": [],
        })

    return entries


def _split(entries: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split by kind: `archive` is taken only by the pre-retirement run."""
    captures, archive = [], []
    for entry in entries:
        (archive if entry["kind"] == ARCHIVE_KIND else captures).append(entry)
    return captures, archive


def _sorted(entries: list[dict]) -> list[dict]:
    """Stable across runs and across targets, so the rendered diff means something."""
    return sorted(entries, key=lambda entry: (entry["deployment"], entry["path"]))


def scope_for(target: str) -> dict:
    """The complete capture scope for one target, ready to render as JSON.

    A test-bed guest is a target, so it gets a scope — one that declares no
    captures, because a guest is destroyed after the run and its data is the base
    image. That is what lets a rebuild drill exercise the backup stage on a fresh
    target without pretending the guest holds data worth capturing. Any other
    undeclared name is still refused: this is not a general escape from the
    declaration.

    The declared durable copy holder gains a `second_copy` section — its local
    repository — because it is the one target whose job reads the fleet's
    repository instead of writing to it. The copy authenticates with the fleet's
    one project-scoped key, the same one every capture holds, so the section names
    no credential path of its own: `repository.password_file` is the one the copy
    reads. Retention is not repeated there: the copy is pruned with the same
    `retention` object as every other target, so the two policies cannot drift
    apart.
    """
    guest = target.startswith(surface.TEST_BED_PREFIX)
    if target not in surface.TARGETS and not guest:
        raise ValueError(f"unknown target {target!r}; expected one of {list(surface.TARGETS)}")
    if guest and target not in surface.TARGETS:
        return {
            "target": target,
            "repository": {
                "url": REPOSITORY,
                "password_file": PASSWORD_FILE,
                "credentials_file": CREDENTIALS_FILE,
            },
            "retention": dict(RETENTION),
            "captures": [],
            "archive": [],
        }

    entries = _deployment_captures(target) + _fleet_captures(target) + _env_captures(target)
    captures, archive = _split(entries)

    if target == surface.durable_copy_target():
        # The holder captures nothing on purpose (design D-4 of
        # `vault-example-second-copy`): its `/etc` is rendered from this repository, so
        # a capture of it would be a copy of a copy, and the copy it does hold is the
        # fleet's repository read back, not this box's files. Rendering captures for
        # it was a defect, not a policy — `drift.py` read the declaration's own output
        # and reported three `unrendered` secret files on a target that was never
        # meant to capture any (`vault-example-scope-drift`, 2026-11-23). The
        # `second_copy` section below is the whole of its job.
        captures, archive = [], []

    # A deployment whose stance is `required` is archived whole, not only by its
    # `archive`-kind captures. `reminder-app-api` and `reminder-app-answer` declare sqlite
    # and files captures and no `archive` kind, so a pass that took only the
    # archive kind captured nothing for them — which is exactly the gap the
    # retirement gate found on 2026-11-06.
    required = {
        name for name, spec in surface.BACKUP.items()
        if spec.get("pre_retirement") == "required"
    }
    already = {(entry["deployment"], entry["path"]) for entry in archive}
    for entry in captures:
        if entry["deployment"] in required and (entry["deployment"], entry["path"]) not in already:
            archive.append(entry)

    scope = {
        "target": target,
        "repository": {
            "url": REPOSITORY,
            "password_file": PASSWORD_FILE,
            "credentials_file": CREDENTIALS_FILE,
        },
        "retention": dict(RETENTION),
        "captures": _sorted(captures),
        "archive": _sorted(archive),
    }
    if target == surface.durable_copy_target():
        # `repository` here is the local directory the copy lives in, not the
        # dict shape the top-level key uses: this is the destination, not a URL.
        # The credential is not repeated either: the copy holds the fleet's one
        # key, and the password file is the one the top-level section names.
        scope["second_copy"] = {"repository": SECOND_COPY["directory"]}
    return scope


def hour_for(target: str) -> int:
    """A distinct early-morning hour per target, so no two targets push at once.

    `TARGETS` insertion order decides: the customer target first at 01:00, then
    03:00, 05:00, 07:00, 09:00. Two-hour steps from 01:00 rather than from 02:00,
    because the fleet reached five members and a fifth step from 02:00 would land at
    12:00 — noon is not an early-morning hour, and a schedule whose own test says so
    is a schedule nobody trusts. Fixed rather than random so the repository's push
    pattern is predictable enough to reason about.
    """
    if target in surface.TARGETS:
        return 1 + 2 * list(surface.TARGETS).index(target)
    if target.startswith(surface.TEST_BED_PREFIX):
        # After the last real target, in the same steps: a guest must never share a
        # declared target's hour, and returning index 0 would give it the customer's.
        return 1 + 2 * len(surface.TARGETS)
    raise ValueError(f"unknown target {target!r}; expected one of {list(surface.TARGETS)}")
