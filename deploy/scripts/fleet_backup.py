#!/usr/bin/env python3
"""fleet-backup: capture the declared data into the fleet restic repository.

Installed on every target as `/usr/local/bin/fleet-backup` and driven by three
systemd units: `run` daily, `check` weekly, `drill` monthly. Everything
target-specific is in `/etc/fleet-backup/scope.json`, which is rendered from
`surface.py` by `deploy/backup.py`; this script holds no host name, no path and
no secret.

Three behaviours matter more than the rest:

  * A live SQLite store is never copied. Each one is prepared with
    `sqlite3 .backup` into the staging directory, so the write-ahead log is
    included and the captured file opens. The prepared copy is integrity-checked
    before it is uploaded, which makes a corrupt capture a failed run rather
    than a silent one.
  * A run that did not complete records no success. `status.json` keeps its
    previous `last_success` and gains `result: "failed"`, so the observation
    reports the target as `stale` instead of the timer's existence being taken
    as evidence.
  * A stopped service is always started again, and a writer that will not stop
    is never copied. Every quiesced capture is wrapped in `try/finally`, because
    a backup that leaves an application down is a worse outcome than a backup
    that did not run — and a failed stop is a failed run, not a snapshot of a
    live database.

Usage:
    fleet-backup init                # create the repository (once, on a fresh bucket)
    fleet-backup run                 # capture, then apply retention
    fleet-backup run --scheduled     # the timer's run; records scheduled health
    fleet-backup run --no-prune      # capture only
    fleet-backup run --dry-run       # print what would run, touch nothing
    fleet-backup run --pre-retirement  # one-off archives, no retention
    fleet-backup mirror              # copy the repository onto local disk (one host)
    fleet-backup second-copy         # pull the repository onto the durable copy holder
    fleet-backup check               # restic check --read-data-subset
    fleet-backup drill               # restore the customer database and verify
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone

CONFIG_DIR = pathlib.Path("/etc/fleet-backup")
SCOPE_FILE = CONFIG_DIR / "scope.json"
PASSWORD_FILE = CONFIG_DIR / "password"
CREDENTIALS_FILE = CONFIG_DIR / "credentials"

STATE_DIR = pathlib.Path("/var/lib/fleet-backup")
STATUS_FILE = STATE_DIR / "status.json"
STAGING_DIR = STATE_DIR / "staging"
CACHE_DIR = pathlib.Path("/var/cache/restic-fleet")
SCRATCH_DIR = pathlib.Path("/var/tmp/restore-drill")
# The LAN cache. A cache, not a copy: expected to be lost in a reinstall.
MIRROR_DIR = pathlib.Path("/srv/backup-mirror")

REGION = "nl-ams"
TAG = "fleet-backup"
PRE_RETIREMENT_TAG = "pre-retirement"
CHECK_SUBSET = "5%"
# Two days: a daily capture means the newest snapshot holding the drilled database
# should be hours old, and a week-old "pass" is the failure this asserts against.
MAX_DRILL_SNAPSHOT_AGE_HOURS = 48
DRILL_FILE = "storefront.db"
# Schema objects may grow between a snapshot and the drill, never shrink much:
# a migration adds a table or an index, and losing more than a handful means the
# restored file is not the database we think it is.
SCHEMA_TOLERANCE = 5


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fail(message: str) -> "SystemExit":
    """One shape for every refusal, so journalctl reads as a list of reasons."""
    return SystemExit(f"fleet-backup: {message}")


# ---------------------------------------------------------------- configuration


def load_scope(path: pathlib.Path = SCOPE_FILE) -> dict:
    """The rendered scope for this target: captures, archive, retention, repo."""
    try:
        document = json.loads(path.read_text())
    except FileNotFoundError:
        raise fail(f"{path} is missing; apply deploy/backup.py to this target") from None
    except json.JSONDecodeError as error:
        raise fail(f"{path} is not valid JSON: {error}") from None
    if not isinstance(document, dict) or "repository" not in document:
        raise fail(f"{path} does not carry a repository section")
    return document


def parse_credentials(path: pathlib.Path = CREDENTIALS_FILE) -> dict:
    """Two `KEY=value` lines, parsed without echoing either value.

    The file is root-only by contract; this function exists so the job reads one
    format and a malformed file is a named failure rather than a restic auth
    error in another process's words.
    """
    values: dict[str, str] = {}
    try:
        text = path.read_text()
    except FileNotFoundError:
        raise fail(f"{path} is missing; place the scoped key by hand (docs/runbooks/backup-credentials.md)") from None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        if value:
            values[key.strip()] = value.strip()
    missing = [name for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY") if not values.get(name)]
    if missing:
        raise fail(f"{path} does not define {', '.join(missing)}")
    return values


def restic_env(scope: dict, credentials: dict) -> dict:
    """restic's environment for this repository: key, password, cache, region."""
    env = dict(os.environ)
    env.update(credentials)
    env["AWS_DEFAULT_REGION"] = REGION
    env["RESTIC_REPOSITORY"] = scope["repository"]["url"]
    env["RESTIC_PASSWORD_FILE"] = scope["repository"]["password_file"]
    env["RESTIC_CACHE_DIR"] = str(CACHE_DIR)
    return env


def second_copy_env(scope: dict) -> dict:
    """restic's environment for the durable copy: the local repository, fleet key.

    The holder authenticates with the same project-scoped bucket key every
    capture holds, from `/etc/fleet-backup/credentials`: versioning on the bucket
    is what bounds what a key on a target can destroy, so there is no second,
    read-only credential to read (design.md D-2, amended). `RESTIC_REPOSITORY` is
    the local directory because that is the destination — the object store is
    reached through `--from-repo` on the command line.
    """
    env = restic_env(scope, parse_credentials())
    env["RESTIC_REPOSITORY"] = scope["second_copy"]["repository"]
    return env


# ------------------------------------------------------------------- restic I/O


def run_restic(env: dict, args: list[str], *, timeout: int = 3600) -> subprocess.CompletedProcess:
    """One restic invocation. `--retry-lock` is already in `args` where needed."""
    return subprocess.run(
        ["restic", *args], capture_output=True, text=True, env=env, timeout=timeout
    )


def summary_of(stdout: str) -> dict:
    """The `summary` object from `restic backup --json`, or {} if it never came.

    restic writes one JSON object per line; the summary is the last thing it
    emits on success. Parsing only that keeps bytes and ids out of a snapshot
    listing we would otherwise have to scrape.
    """
    found: dict = {}
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and record.get("message_type") == "summary":
            found = record
    return found


# --------------------------------------------------------------- capture steps


def staged_path(entry: dict) -> pathlib.Path:
    """Where a prepared SQLite copy lives before it is uploaded.

    Stable across runs, because the drill restores this path by name and the
    scope file must not change what it points at. Deployment-scoped so two
    databases with the same basename never collide.
    """
    return STAGING_DIR / entry["deployment"] / pathlib.Path(entry["path"]).name


def stop_unit(token: str) -> None:
    """Stop whatever a `quiesced` or `archive` capture names, or refuse.

    Two forms today, both docker: a single container, or a compose stack
    directory. A `systemd:` form would be six more lines and no caller — the
    service it would have stopped is `zen`, which is a container.

    Returns only on a successful stop. A non-zero stop means the writer may still
    be running, so quiescing fails closed: the caller records the failure and
    copies nothing, rather than snapshotting a live store.
    """
    if token.startswith("docker:"):
        result = subprocess.run(
            ["docker", "stop", token.split(":", 1)[1]], capture_output=True, text=True
        )
    elif token.startswith("compose:"):
        result = subprocess.run(
            ["docker", "compose", "--project-directory", token.split(":", 1)[1], "stop"],
            capture_output=True, text=True,
        )
    else:
        raise fail(f"unknown stop token {token!r}; expected docker: or compose:")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise fail(f"cannot stop {token}: {detail[:500]}")


def start_unit(token: str) -> None:
    """The exact inverse of `stop_unit`; called from a `finally` block."""
    if token.startswith("docker:"):
        subprocess.run(["docker", "start", token.split(":", 1)[1]], check=False)
    elif token.startswith("compose:"):
        subprocess.run(
            ["docker", "compose", "--project-directory", token.split(":", 1)[1], "start"],
            check=False,
        )


def prepare_sqlite(entry: dict) -> pathlib.Path:
    """A consistent copy of one live database, verified before it leaves the target.

    `.backup` reads through the database's own locking rules, so the WAL is
    included. The integrity check runs on the copy, not the original: a snapshot
    that restores to a broken file is the failure this catches.
    """
    source = pathlib.Path(entry["path"])
    if not source.is_file():
        raise fail(f"{source} is declared as a database but is not a file")
    destination = staged_path(entry)
    destination.parent.mkdir(parents=True, exist_ok=True)
    prepared = subprocess.run(
        ["sqlite3", str(source), f".backup '{str(destination)}'"],
        capture_output=True, text=True,
    )
    if prepared.returncode != 0:
        raise fail(f"sqlite3 .backup failed for {source}: {(prepared.stderr or prepared.stdout).strip()}")
    checked = subprocess.run(
        ["sqlite3", str(destination), "PRAGMA integrity_check;"],
        capture_output=True, text=True,
    )
    if checked.stdout.strip() != "ok":
        raise fail(f"captured copy of {source} fails integrity_check: {checked.stdout.strip() or checked.stderr.strip()}")
    return destination


def capture_paths(entries: list[dict]) -> list[str]:
    """Every path that goes into the snapshot, staging prepared databases first."""
    paths: list[str] = []
    for entry in entries:
        if entry["kind"] == "sqlite":
            paths.append(str(prepare_sqlite(entry)))
        else:
            source = pathlib.Path(entry["path"])
            if not source.exists():
                raise fail(f"{source} is declared in the scope but does not exist")
            paths.append(str(source))
    return paths


def restic_backup_args(paths: list[str], excludes: list[str], target: str, tag: str) -> list[str]:
    """One snapshot per run: several would break a per-day retention policy.

    `--group-by host` in `forget` counts a day by snapshot, so a run that wrote
    three snapshots would have two of them pruned the same night.
    """
    args = ["backup", "--json", "--host", target, "--tag", tag, "--retry-lock", "30m"]
    for pattern in excludes:
        args += ["--exclude", pattern]
    return args + paths


def excludes_for(entries: list[dict]) -> list[str]:
    """The union of every capture's exclude list, deduplicated and sorted."""
    patterns: set[str] = set()
    for entry in entries:
        patterns.update(entry.get("exclude") or [])
    return sorted(patterns)


def stop_tokens(entries: list[dict]) -> list[str]:
    """Units to quiesce, in first-seen order and without duplicates."""
    tokens: list[str] = []
    for entry in entries:
        token = entry.get("stop")
        if token and token not in tokens:
            tokens.append(token)
    return tokens


# --------------------------------------------------------------------- status


def read_status(path: pathlib.Path = STATUS_FILE) -> dict:
    try:
        document = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return document if isinstance(document, dict) else {}


def write_status(patch: dict, path: pathlib.Path = STATUS_FILE) -> dict:
    """Merge into the previous record and replace it atomically.

    Merging is what keeps a failure from erasing the last success: the drift
    check needs both facts, and a status file rewritten from scratch would make
    a broken job look like a job that never existed.
    """
    document = {**read_status(path), **patch}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    os.replace(temporary, path)
    return document


def write_scheduled(patch: dict, path: pathlib.Path = STATUS_FILE) -> dict:
    """Merge into the `scheduled` sub-object of the status record.

    `write_status` merges only the top level, so a patch written through it
    would replace `scheduled` wholesale and a failing run would erase
    `scheduled.last_pass`. This reads the current `scheduled` sub-object first
    and merges within it, so a failure preserves the last recorded success.
    """
    current = read_status(path).get("scheduled") or {}
    return write_status({"scheduled": {**current, **patch}}, path)


def write_second_copy(patch: dict, path: pathlib.Path = STATUS_FILE) -> dict:
    """Merge into the `second_copy` sub-object of the status record.

    Same reason as `write_scheduled`: the copy is reported on its own, so a
    failed refresh must replace `last_result` without erasing the `last_pass` and
    snapshot count that say when the copy was last known good — a failure that
    wiped them would read as a copy that never existed.
    """
    current = read_status(path).get("second_copy") or {}
    return write_status({"second_copy": {**current, **patch}}, path)


# ------------------------------------------------------------------ subcommands


def cmd_run(scope: dict, env: dict, *, archive: bool, prune: bool, dry_run: bool,
            scheduled: bool = False) -> int:
    """Capture, then apply retention unless told not to."""
    entries = scope["archive"] if archive else scope["captures"]
    if not entries:
        print(f"nothing to capture for {scope['target']}")
        return 0

    tag = PRE_RETIREMENT_TAG if archive else TAG
    stops = stop_tokens(entries)

    if dry_run:
        for entry in entries:
            print(f"capture {entry['kind']:8} {entry['path']}")
            if entry.get("stop"):
                print(f"  stop {entry['stop']} first")
        print("restic", " ".join(restic_backup_args(capture_plan(entries), excludes_for(entries), scope["target"], tag)))
        if prune and not archive:
            print("restic", " ".join(forget_args(scope)))
        return 0

    attempt = now()
    write_status({"target": scope["target"], "last_attempt": attempt, "result": "running"})

    stopped: list[str] = []
    try:
        shutil.rmtree(STAGING_DIR, ignore_errors=True)
        for token in stops:
            print(f"stopping {token}")
            # Append only after the stop succeeds: the `finally` restarts what
            # this list names, so a writer that failed to stop is never started
            # (it was never stopped) and a writer that did stop always is.
            stop_unit(token)
            stopped.append(token)

        paths = capture_paths(entries)
        result = run_restic(env, restic_backup_args(paths, excludes_for(entries), scope["target"], tag))
        if result.returncode != 0:
            raise fail(f"restic backup failed: {(result.stderr or result.stdout).strip()[:2000]}")

        summary = summary_of(result.stdout)
        if not summary.get("snapshot_id"):
            raise fail("restic backup reported no snapshot id")
    except BaseException as error:
        write_status({"last_attempt": attempt, "result": "failed", "error": str(error)[:500]})
        if scheduled:
            write_scheduled({"last_attempt": attempt, "last_result": "failed", "error": str(error)[:500]})
        raise
    finally:
        for token in reversed(stopped):
            print(f"starting {token}")
            start_unit(token)

    count = snapshot_count(env, scope["target"])
    write_status({
        "target": scope["target"],
        "last_attempt": attempt,
        "last_success": now(),
        "result": "ok",
        "snapshot_id": summary["snapshot_id"],
        "bytes_added": summary.get("data_added") or summary.get("total_bytes_processed"),
        "snapshot_count": count,
        "error": None,
    })
    if scheduled:
        write_scheduled({"last_attempt": attempt, "last_result": "ok", "last_pass": now()})

    if prune and not archive:
        try:
            retention = run_restic(env, forget_args(scope))
        except (subprocess.SubprocessError, OSError) as error:
            # A restic that never launched, or one that timed out, is a retention
            # failure like a non-zero exit: record it in the same shape.
            return record_retention_failure(scope, scheduled, str(error))
        if retention.returncode != 0:
            return record_retention_failure(
                scope, scheduled, (retention.stderr or retention.stdout).strip()
            )
        print(f"retention applied: {retention.stdout.strip()}")
    return 0


def record_retention_failure(scope: dict, scheduled: bool, detail: str) -> int:
    """The capture is safe, but the run is not a success: status must say so.

    `write_status` merges, so the capture's `last_success` and `snapshot_id`
    survive while the overall `result` becomes `retention_failed`; an unchanged
    "ok" here would have the unit fail in journald while `drift.py` reads healthy
    and the two surfaces disagree about whether anything is wrong.
    """
    write_status({
        "target": scope["target"],
        "result": "retention_failed",
        "retention_attempt": now(),
        "error": detail[:500],
    })
    if scheduled:
        write_scheduled({"last_result": "retention_failed"})
    print(f"retention failed: {detail}", file=sys.stderr)
    return 1


def capture_plan(entries: list[dict]) -> list[str]:
    """Where each entry would be read from, without preparing anything.

    The dry-run needs the same shape as the real run — prepared databases live in
    staging — but must not create the staging directory or touch a database.
    """
    plan = []
    for entry in entries:
        plan.append(str(staged_path(entry)) if entry["kind"] == "sqlite" else entry["path"])
    return plan


def forget_args(scope: dict) -> list[str]:
    """The retention policy, scoped to this target, always with `--prune`.

    `--prune` is what bounds the repository. `--host` keeps the job from deciding
    another target's history: without it, `forget` walks every host group in the
    repository and a run on `dev` silently applies retention to the customer's
    snapshots. `--group-by host` keeps one policy per target rather than one per
    captured path set, and `--retry-lock` waits out a concurrent run instead of
    failing the night.
    """
    retention = scope["retention"]
    return [
        "forget",
        "--host", scope["target"],
        "--group-by", "host",
        # Without this, the pre-retirement archives age out under the daily
        # rules like any other snapshot — and for affine, umami and meili they
        # are the only copies left once the shelter change deletes the live data.
        "--keep-tag", PRE_RETIREMENT_TAG,
        "--keep-daily", str(retention["keep_daily"]),
        "--keep-weekly", str(retention["keep_weekly"]),
        "--keep-monthly", str(retention["keep_monthly"]),
        "--prune",
        "--retry-lock", "30m",
    ]


def second_copy_forget_args(scope: dict) -> list[str]:
    """The fleet's retention applied to the local copy, always with `--prune`.

    No `--host`: the copy holds every target's snapshots, so the policy is the
    fleet's and is stated once, rather than being applied to each host group as
    its own history. `--keep-tag pre-retirement` is the same exclusion the primary
    applies (design.md D-7) — for the shielded deployments those snapshots are the
    only copies left, and the second copy is the last place they could be thinned
    out of.
    """
    retention = scope["retention"]
    return [
        "forget",
        "--group-by", "host",
        "--keep-tag", PRE_RETIREMENT_TAG,
        "--keep-daily", str(retention["keep_daily"]),
        "--keep-weekly", str(retention["keep_weekly"]),
        "--keep-monthly", str(retention["keep_monthly"]),
        "--prune",
        "--retry-lock", "30m",
    ]


def snapshot_count(env: dict, target: str) -> int | None:
    """How many snapshots this host has; the observation reads its growth."""
    result = run_restic(env, ["snapshots", "--json", "--host", target])
    if result.returncode != 0:
        return None
    try:
        listed = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return None
    return len(listed) if isinstance(listed, list) else None


def repository_snapshots(command: list[str], env: dict) -> int | None:
    """How many snapshots a repository holds, or None when it will not say.

    `snapshot_count` asks for one host's snapshots; the copy holds every target's,
    so its record reports the whole listing. `command` is the restic invocation
    prefix including `-r` and the password file.
    """
    result = subprocess.run(
        [*command, "snapshots", "--json"], capture_output=True, text=True, env=env, timeout=300
    )
    if result.returncode != 0:
        return None
    try:
        listed = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return None
    return len(listed) if isinstance(listed, list) else None


def cmd_init(scope: dict, env: dict) -> int:
    """Create the repository, once, on a bucket that has none.

    `restic init` is deliberately not idempotent, so an existing repository is
    reported as such and treated as success: the command is safe to repeat and
    says which of the two things happened.
    """
    result = run_restic(env, ["init"])
    if result.returncode == 0:
        print(f"initialised {scope['repository']['url']}")
        return 0
    output = (result.stderr or result.stdout).strip()
    if "already initialized" in output or "config file already exists" in output:
        print("repository already initialised")
        return 0
    print(f"init failed: {output[:2000]}", file=sys.stderr)
    return 1


def cmd_check(scope: dict, env: dict) -> int:
    """`restic check` with a rotating data subset: metadata alone proves little.

    The result is recorded in the status file. A repository that fails a check is
    the one failure every host shares, and journalctl is not something anything
    observes: unrecorded, it is invisible until a restore is attempted.
    """
    attempt = now()
    try:
        result = run_restic(env, ["check", f"--read-data-subset={CHECK_SUBSET}", "--retry-lock", "30m"], timeout=7200)
    except (subprocess.SubprocessError, OSError) as error:
        # A check that never launched or timed out is a failed check, not a
        # silent one; journalctl is not a surface anything observes.
        detail = str(error)
        write_status({"check": {"last_attempt": attempt, "last_result": "failed", "error": detail[:500]}})
        print(f"check failed: {detail[:2000]}", file=sys.stderr)
        return 1
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        write_status({"check": {"last_attempt": attempt, "last_result": "failed", "error": detail[:500]}})
        print(f"check failed: {detail[:2000]}", file=sys.stderr)
        return 1
    write_status({"check": {"last_attempt": attempt, "last_result": "ok", "last_pass": attempt}})
    print(result.stdout.strip() or "check ok")
    return 0


def schema_objects(path: pathlib.Path) -> int:
    """Count of schema entries, used as the restored-versus-live comparison."""
    result = subprocess.run(
        ["sqlite3", str(path), "select count(*) from sqlite_master;"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise fail(f"cannot read {path}: {(result.stderr or result.stdout).strip()}")
    return int(result.stdout.strip() or 0)


def drill_entry(scope: dict) -> dict | None:
    """The one capture the drill restores, or None on a target that has none.

    Only the customer's database is drilled: it is the store whose loss is not
    an inconvenience, and restoring it proves the password, the repository and
    the retention policy all still line up.
    """
    for entry in scope["captures"]:
        if entry["kind"] == "sqlite" and pathlib.Path(entry["path"]).name == DRILL_FILE:
            return entry
    return None


def restored_snapshot_id(output: str) -> str | None:
    """The full id `restic restore` reports having used, or None.

    restic prints `restoring snapshot <short-id> of [...]`; the status file wants
    something a later `restic snapshots <id>` can be pointed at, so the short id
    is expanded by asking the repository only when it is needed.
    """
    for line in (output or "").splitlines():
        marker = "restoring snapshot "
        if marker in line:
            candidate = line.split(marker, 1)[1].split(" ", 1)[0].strip()
            if candidate and all(character in "0123456789abcdef" for character in candidate):
                return candidate
    return None


def restored_snapshot_time(output: str) -> datetime | None:
    """The snapshot timestamp `restic restore` reports, or None.

    restic prints `restoring snapshot <id> of [...] at 2026-11-06 04:05:57 by
    root@host`; the drill compares it to now so a pass cannot come from an
    ancient snapshot.
    """
    for line in (output or "").splitlines():
        marker = " at "
        if "restoring snapshot " not in line or marker not in line:
            continue
        candidate = line.split(marker, 1)[1].strip().rsplit(" by ", 1)[0]
        try:
            moment = datetime.fromisoformat(candidate.replace(" ", "T", 1))
        except ValueError:
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment
    return None


def record_mirror_failure(attempt: str, detail: str) -> None:
    """Record a mirror failure under its own `mirror` state.

    The mirror is a cache, not a durability tier (design.md), so its failure is
    named separately from the primary backup's health rather than read as one.
    """
    write_status({"mirror": {"last_attempt": attempt, "last_result": "failed", "error": detail[:500]}})


def cmd_mirror(scope: dict, env: dict) -> int:
    """Copy the shared repository onto local disk for LAN-speed restores.

    The mirror is a cache, not a durability tier (design.md): it lives beside
    staging and a reinstall removes it. It still has to be kept current, or a
    restore on the LAN silently serves the snapshot set frozen on the day it was
    first built — which is why this runs from a timer rather than once.

    A command that never launched or timed out is recorded as a mirror failure,
    the same shape as a non-zero exit: the status file is the only surface that
    reports the mirror, and journalctl is not observed.
    """
    attempt = now()
    try:
        MIRROR_DIR.mkdir(parents=True, exist_ok=True)
        password_file = env.get("RESTIC_PASSWORD_FILE")

        # restic 0.18 speaks of a source repository, not `--repo2`: the mirror is
        # the primary repo and the object store is `--from-repo`. The deprecated
        # spelling silently drops the destination password, which fails as "empty
        # password".
        mirror = ["restic", "-r", str(MIRROR_DIR), "--password-file", password_file]
        probe = subprocess.run([*mirror, "snapshots", "--json"], capture_output=True, text=True, env=env, timeout=300)
        if probe.returncode != 0:
            created = subprocess.run([*mirror, "init"], capture_output=True, text=True, env=env, timeout=600)
            if created.returncode != 0:
                detail = (created.stderr or created.stdout).strip()
                record_mirror_failure(attempt, detail)
                raise fail(f"mirror init failed: {detail[:500]}")

        copied = subprocess.run(
            [*mirror, "copy",
             "--from-repo", scope["repository"]["url"],
             "--from-password-file", password_file,
             "--retry-lock", "30m"],
            capture_output=True, text=True, env=env, timeout=7200,
        )
        if copied.returncode != 0:
            detail = (copied.stderr or copied.stdout).strip()
            record_mirror_failure(attempt, detail)
            raise fail(f"mirror copy failed: {detail[:500]}")

        count = subprocess.run([*mirror, "snapshots", "--json"], capture_output=True, text=True, env=env, timeout=300)
        snapshots = None
        try:
            snapshots = len(json.loads(count.stdout or "[]"))
        except json.JSONDecodeError:
            pass
        write_status({"mirror": {"last_attempt": attempt, "last_result": "ok",
                                 "last_pass": attempt, "snapshots": snapshots}})
        print(f"mirror updated at {MIRROR_DIR}: {snapshots if snapshots is not None else '?'} snapshots")
        return 0
    except (subprocess.SubprocessError, OSError) as error:
        detail = str(error)
        record_mirror_failure(attempt, detail)
        raise fail(f"mirror failed: {detail[:500]}") from None


def record_second_copy_failure(attempt: str, detail: str, snapshots: int | None = None) -> None:
    """Record a copy failure under its own `second_copy` state, keeping the pass.

    The copy is the fleet's durability tier, so its failure is named separately
    from any target's capture health and from the mirror's. `write_second_copy`
    merges, so a previous `last_pass` and snapshot count survive; a count measured
    before the failing step may be supplied and replaces the older one.
    """
    patch = {"last_attempt": attempt, "last_result": "failed", "error": detail[:500]}
    if snapshots is not None:
        patch["snapshots"] = snapshots
    write_second_copy(patch)


def cmd_second_copy(scope: dict, env: dict) -> int:
    """Pull every snapshot the object store holds onto the holder's own disk.

    The durable copy is a tier of its own (design.md D-1): the object store is
    read and the local repository is the destination. That is why this verb takes
    its environment from `second_copy_env`: the fleet's one project-scoped bucket
    key and the fleet's repository password, the same pair every target captures
    with. A key on a target cannot erase the history it reads — the bucket keeps
    deleted objects for 30 days — so the copy needs no credential of its own
    (D-2, amended).

    A command that never launched or timed out is recorded as a copy failure, the
    same shape as a non-zero exit: `status.json` is the only surface that reports
    the copy, and journald is not observed.
    """
    attempt = now()
    local = pathlib.Path(scope["second_copy"]["repository"])
    password_file = scope["repository"]["password_file"]
    repository = ["restic", "-r", str(local), "--password-file", password_file]
    try:
        local.mkdir(parents=True, exist_ok=True)

        probe = subprocess.run(
            [*repository, "snapshots", "--json"], capture_output=True, text=True, env=env, timeout=300
        )
        if probe.returncode != 0:
            created = subprocess.run([*repository, "init"], capture_output=True, text=True, env=env, timeout=600)
            if created.returncode != 0:
                detail = (created.stderr or created.stdout).strip()
                record_second_copy_failure(attempt, f"init failed: {detail}")
                raise fail(f"second copy init failed: {detail[:500]}")

        # `--from-repo` makes the object store the source and the local directory
        # the destination. The repository password is the fleet's, from the
        # top-level section, because the copy must be readable with the same
        # password every restore path already has.
        copied = subprocess.run(
            [*repository, "copy",
             "--from-repo", scope["repository"]["url"],
             "--from-password-file", password_file,
             "--retry-lock", "30m"],
            capture_output=True, text=True, env=env, timeout=7200,
        )
        if copied.returncode != 0:
            detail = (copied.stderr or copied.stdout).strip()
            record_second_copy_failure(attempt, detail)
            raise fail(f"second copy failed: {detail[:500]}")

        snapshots = repository_snapshots(repository, env)
    except (subprocess.SubprocessError, OSError) as error:
        detail = str(error)
        record_second_copy_failure(attempt, detail)
        raise fail(f"second copy failed: {detail[:500]}") from None

    # Retention runs after the copy and is part of the run: a copy that keeps
    # growing without its policy applied is the failure D-7 refuses, so a failed
    # prune is recorded as a failed run while the snapshots stay where they are.
    try:
        retention = subprocess.run(
            [*repository, *second_copy_forget_args(scope)],
            capture_output=True, text=True, env=env, timeout=7200,
        )
    except (subprocess.SubprocessError, OSError) as error:
        record_second_copy_failure(attempt, f"retention failed: {error}", snapshots)
        raise fail(f"second copy retention failed: {error}") from None
    if retention.returncode != 0:
        detail = (retention.stderr or retention.stdout).strip()
        record_second_copy_failure(attempt, f"retention failed: {detail}", snapshots)
        raise fail(f"second copy retention failed: {detail[:500]}")

    # The copy is checked, not assumed: a sample of its packs is read every run,
    # which is how corruption in the copy is found before the object store is gone
    # — the array's own health is `mdmonitor`'s job, and it cannot see a bad file.
    # Read-only, so it runs after the prune and a failure is a failed run while the
    # snapshots stay where they are.
    try:
        checked = subprocess.run(
            [*repository, "check", "--read-data-subset", CHECK_SUBSET],
            capture_output=True, text=True, env=env, timeout=7200,
        )
    except (subprocess.SubprocessError, OSError) as error:
        record_second_copy_failure(attempt, f"check failed: {error}", snapshots)
        raise fail(f"second copy check failed: {error}") from None
    if checked.returncode != 0:
        detail = (checked.stderr or checked.stdout).strip()
        record_second_copy_failure(attempt, f"check failed: {detail}", snapshots)
        raise fail(f"second copy check failed: {detail[:500]}")

    write_second_copy({"last_attempt": attempt, "last_result": "ok",
                       "last_pass": now(), "snapshots": snapshots,
                       "checked_at": now(), "error": None})
    print(f"second copy updated at {local}: "
          f"{snapshots if snapshots is not None else '?'} snapshots, "
          f"{CHECK_SUBSET} of the packs read back")
    return 0


def cmd_drill(scope: dict, env: dict) -> int:
    """Restore the customer database to a scratch path, verify it, record it."""
    entry = drill_entry(scope)
    if entry is None:
        print(f"no {DRILL_FILE} on {scope['target']}; nothing to drill")
        return 0

    attempt = now()
    shutil.rmtree(SCRATCH_DIR, ignore_errors=True)
    try:
        restored = run_restic(env, [
            "restore", "latest",
            "--host", scope["target"],
            "--target", str(SCRATCH_DIR),
            "--path", str(staged_path(entry)),
            "--retry-lock", "30m",
        ])
        if restored.returncode != 0:
            raise fail(f"restore failed: {(restored.stderr or restored.stdout).strip()[:2000]}")
        # Record the snapshot the restore actually used, not whatever ran last:
        # `latest` with a `--path` filter picks the newest snapshot *containing*
        # that path, which is not necessarily the newest snapshot for the host.
        restored_id = restored_snapshot_id(restored.stdout or restored.stderr)
        # `latest --path` selects the newest snapshot *containing* that path, so a
        # capture that quietly stopped yields an ancient snapshot that still passes
        # integrity. Age is the check that catches the case this system exists for.
        restored_at = restored_snapshot_time(restored.stdout or restored.stderr)
        if restored_at is not None:
            age = datetime.now(timezone.utc) - restored_at
            if age > timedelta(hours=MAX_DRILL_SNAPSHOT_AGE_HOURS):
                raise fail(
                    f"the newest snapshot containing {DRILL_FILE} is "
                    f"{int(age.total_seconds() // 3600)} h old "
                    f"(limit {MAX_DRILL_SNAPSHOT_AGE_HOURS} h) — the capture has stopped"
                )

        restored_file = SCRATCH_DIR / staged_path(entry).relative_to("/")
        if not restored_file.is_file():
            raise fail(f"restore produced no file at {restored_file}")
        checked = subprocess.run(
            ["sqlite3", str(restored_file), "PRAGMA integrity_check;"],
            capture_output=True, text=True,
        )
        if checked.stdout.strip() != "ok":
            raise fail(f"restored database fails integrity_check: {checked.stdout.strip()}")

        got = schema_objects(restored_file)
        live = schema_objects(pathlib.Path(entry["path"]))
        if got < live - SCHEMA_TOLERANCE:
            raise fail(f"restored schema has {got} objects against {live} live; a migration may be missing")
    except BaseException as error:
        write_status({"drill": {
            "last_attempt": attempt, "last_result": "failed",
            "last_pass": read_status().get("drill", {}).get("last_pass"), "error": str(error)[:500],
        }})
        raise
    finally:
        shutil.rmtree(SCRATCH_DIR, ignore_errors=True)

    write_status({"drill": {
        "last_attempt": attempt,
        "last_result": "ok",
        "last_pass": now(),
        "snapshot_id": restored_id,
        "schema_objects": got,
    }})
    print(f"drill ok: {DRILL_FILE} restored with {got} schema objects")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="fleet-backup")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="capture into the repository")
    run.add_argument("--no-prune", action="store_true", help="capture without applying retention")
    run.add_argument("--pre-retirement", action="store_true", help="take the one-off archives only")
    run.add_argument("--dry-run", action="store_true", help="print the plan and touch nothing")
    run.add_argument("--scheduled", action="store_true",
                     help="the timer's run; record health under `scheduled`")
    sub.add_parser("init", help="create the repository on a fresh bucket")
    sub.add_parser("check", help="verify repository integrity")
    sub.add_parser("drill", help="restore the customer database and verify it")
    sub.add_parser("mirror", help="copy the repository onto local disk (one host)")
    sub.add_parser("second-copy", help="pull the repository onto the durable copy holder")

    args = parser.parse_args(argv)
    scope = load_scope()

    # The copy holds no capture units and writes only to its own disk, so it is
    # dispatched before the capture path: its own environment (the fleet key and
    # password from the top-level section) is built here, and nothing else runs.
    if args.command == "second-copy":
        return cmd_second_copy(scope, second_copy_env(scope))

    credentials = {} if (args.command == "run" and args.dry_run) else parse_credentials()
    env = restic_env(scope, credentials)

    if args.command == "run":
        return cmd_run(
            scope, env,
            archive=args.pre_retirement,
            prune=not args.no_prune,
            dry_run=args.dry_run,
            scheduled=args.scheduled,
        )
    if args.command == "init":
        return cmd_init(scope, env)
    if args.command == "mirror":
        return cmd_mirror(scope, env)
    if args.command == "check":
        return cmd_check(scope, env)
    return cmd_drill(scope, env)


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SystemExit as exit_signal:
        if isinstance(exit_signal.code, str):
            print(exit_signal.code, file=sys.stderr)
            raise SystemExit(1) from None
        raise
