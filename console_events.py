"""The console's own store: what it believed, and every transition since.

The console reads four sources — the committed snapshots, the prober's statuses, the
declaration's commit and `var/tasks.db` — and projects the present. None of them keeps
the one fact a feed needs: *what the console believed last time*. A drift finding that
appeared and then cleared belongs to nobody, because a finding is computed and
discarded; a refresh that found the same state twice and a refresh that never ran look
identical from outside. This module is the smallest store that closes that gap.

It is a sibling of the task store, not an extension of it: `var/console.db`, git-ignored,
`SERVERS_CONSOLE_DB` to override, versioned, and written by the console alone. `state`
holds the fingerprint of what was last believed, so a refresh is a comparison rather
than a guess; `event` holds the transitions themselves. It is a trace, not an authority —
deleting it loses history, never correctness.

A fingerprint is built from a subject (`fingerprint`), never from a finding's prose: the
detail of a finding carries ages ("59 h old"), so a fingerprint over it would differ on
every refresh and emit an event forever.

`state` holds two kinds of row. Most rows are a subject's belief: the fingerprint of a
condition that is true now, written when it appears and removed when it clears, so a
refresh that finds the same state writes nothing. The rest are bookkeeping under the
reserved subject `BOOKKEEPING_SUBJECT` — the tick counter, the store's creation, and the
sources the last refresh could not read. They are the one thing in `state` that is not a
subject's belief, so a diff over `state` **skips that subject by name**.

`refresh` is the tick: it reads the sources once, computes what is true now, diffs it
against `state`, records only the transitions, mirrors the task store read-only, and
advances the counters. A source that cannot be read is skipped — never read as
"everything cleared" — and named in the coverage's `partial` list, so an unreadable
prober is a stated gap rather than a silent "all recovered".

Every mutator leaves its transaction open for the caller to commit, so one refresh's
diff is all-or-nothing; `connect` is the only place that commits on its own (the schema
and its version, once), and `refresh` commits once at its end.

    uv run python -c "import console_events as ce; from datetime import datetime, timezone; \
print(ce.coverage(ce.connect(), datetime.now(timezone.utc)))"
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

import drift
import monitor_config
import surface

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_DB = REPO_ROOT / "var" / "console.db"

#: How long an event survives before a prune drops it. The proposal fixes it at 90
#: days, applied on write; `coverage` reports the same number so the feed's window is
#: never implied to be wider than it is.
RETENTION_DAYS = 90

#: What this code writes into the database. `0` is a store that predates the version:
#: it is stamped when its tables are the ones this code expects, and refused when they
#: are not, because stamping an unknown layout would hide a real mismatch.
SCHEMA_VERSION = 1

EXPECTED_TABLES = ("state", "event")


class ConsoleStoreVersion(Exception):
    """The store was written by a version of this code that is not running."""


# The two tables the change's design.md fixes, columns and keys as written there:
# `state` is keyed by the subject and the kind, and `event`'s natural key is
# (kind, subject, ref), so a second refresh at the same state writes nothing.
SCHEMA = """
CREATE TABLE IF NOT EXISTS state (
    subject     TEXT,
    kind        TEXT,
    fingerprint TEXT,
    since       TEXT,
    PRIMARY KEY (subject, kind)
);

CREATE TABLE IF NOT EXISTS event (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL,
    kind        TEXT NOT NULL,
    target      TEXT,
    subject     TEXT,
    detail      TEXT,
    resolution  TEXT,
    source      TEXT,
    ref         TEXT,
    UNIQUE (kind, subject, ref)
);
"""

# The refresh bookkeeping — how many ticks have run, when the last one did, and which
# sources the last tick could not read — lives in `state` beside the findings' rows,
# because the design fixes the store to two tables and none of those is a finding's
# state nor a transition. The subject below is one no finding can carry: a finding's
# subject is a unit, a host, a path, a deployment, a record, or the `category:target`
# fallback. A diff over `state` skips it by name.
BOOKKEEPING_SUBJECT = "console"
_REFRESH_KIND = "refresh"
_CREATED_KIND = "created"
_PARTIAL_KIND = "partial"

# The classes of condition `state` tracks. A condition's row is keyed by `(subject,
# kind)`, and the kind folds in the target — `drift:dev.example.com` — because one
# subject (a unit, an endpoint named `backup`) can be true on two targets at once, and
# the design's key has no target column. The kind is also what lets a cleared or
# recovered event name the target it cleared on.
DRIFT = "drift"
REACHABILITY = "reachability"
BACKUP = "backup"
CHECK = "check"

# The two directions each condition can move in.
DRIFT_APPEARED = "drift.appeared"
DRIFT_CLEARED = "drift.cleared"
UNREACHABLE = "target.unreachable"
REACHABLE = "target.reachable"
BACKUP_FAILED = "backup.failed"
BACKUP_RECOVERED = "backup.recovered"
CHECK_FAILED = "check.failed"
CHECK_RECOVERED = "check.recovered"


def db_path() -> Path:
    """The store's location: `SERVERS_CONSOLE_DB`, else `var/console.db`."""
    override = os.environ.get("SERVERS_CONSOLE_DB")
    return Path(override).expanduser() if override else DEFAULT_DB


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        row["name"] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """Open the store, creating it and its schema when missing, and its version."""
    path = db_path() if path is None else Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row

    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        conn.close()
        raise ConsoleStoreVersion(
            f"{path} is at schema version {version}; this code writes "
            f"{SCHEMA_VERSION} and will not modify it"
        )
    existing = _tables(conn) - {"sqlite_sequence"}
    if version == 0 and existing and not set(EXPECTED_TABLES) <= existing:
        conn.close()
        raise ConsoleStoreVersion(
            f"{path} has no version and tables this code does not know "
            f"({sorted(existing)}); refusing to stamp it"
        )

    conn.executescript(SCHEMA)
    if version == 0:
        # A fresh store and a legacy one take the same path: the schema above is what
        # version 1 means, and its creation is the feed's floor until an event lands.
        conn.execute(
            "INSERT OR IGNORE INTO state (subject, kind, fingerprint, since) "
            "VALUES (?, ?, ?, ?)",
            (BOOKKEEPING_SUBJECT, _CREATED_KIND, None, _now()),
        )
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _iso(value: str | datetime) -> str:
    """A timestamp in the store's shape: second resolution, explicit offset."""
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.replace(microsecond=0).isoformat()


def _moment(value: str | datetime | None) -> datetime | None:
    """A stored timestamp as an aware datetime; a naive one is taken to be UTC.

    `None` for a value that cannot be read — the caller keeps the row rather than
    dropping history on a guess.
    """
    if isinstance(value, datetime):
        moment = value
    elif value is None:
        return None
    else:
        try:
            moment = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment


def fingerprint(kind: str, target: str, subject: str) -> str:
    """A stable identity for one thing's state, from its coordinates alone.

    Built from `(kind, target, subject)` and deliberately not from a finding's
    `detail`: the detail carries ages ("59 h old"), so a fingerprint over prose would
    differ on every refresh and emit an event forever. The digest is what a transition
    records as its `ref`, so the same state seen twice is one row.
    """
    material = "\x1f".join(str(part) for part in (kind, target, subject))
    return hashlib.sha256(material.encode()).hexdigest()


def remember(conn: sqlite3.Connection, subject: str, kind: str, fingerprint: str,
             since: str | datetime) -> None:
    """Record what the console now believes about one subject.

    `since` is kept from the first observation on an update: it is when this state
    began, not when it was last confirmed, so a refresh does not move it. A subject
    whose state has gone is removed with `forget`, not overwritten here.
    """
    conn.execute(
        "INSERT INTO state (subject, kind, fingerprint, since) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (subject, kind) DO UPDATE SET fingerprint = excluded.fingerprint",
        (subject, kind, fingerprint, _iso(since)),
    )


def forget(conn: sqlite3.Connection, subject: str, kind: str) -> None:
    """Drop the stored belief about one subject, so its return is a new transition."""
    conn.execute(
        "DELETE FROM state WHERE subject = ? AND kind = ?", (subject, kind),
    )


def record(conn: sqlite3.Connection, event: dict) -> bool:
    """Write one transition, ignoring one whose natural key is already held.

    `ref` is the natural key — a mirrored event's `task:<id>:<sequence>`, or a
    transition's fingerprint — and `INSERT OR IGNORE` leans on `UNIQUE(kind, subject,
    ref)`, so a second refresh at the same state writes nothing. `at` and `kind` are
    required; a row with a null `ref` is never a duplicate, so a caller with no natural
    key of its own must supply one. Returns whether a row was written.
    """
    cursor = conn.execute(
        "INSERT OR IGNORE INTO event "
        "(at, kind, target, subject, detail, resolution, source, ref) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (event["at"], event["kind"], event.get("target"), event.get("subject"),
         event.get("detail"), event.get("resolution"), event.get("source"),
         event.get("ref")),
    )
    return cursor.rowcount == 1


def mark_refresh(conn: sqlite3.Connection, now: str | datetime,
                 partial: list[str] | None = None) -> None:
    """Advance the tick count and the last-refresh time, in the bookkeeping row.

    A refresh that finds nothing changed still counts: this is how the feed separates
    "nothing happened" from "the console stalled". `partial` is the sources this tick
    could not read; when given it is stored for `coverage` to report, and when `None`
    the last recorded list is left as it was.
    """
    stamp = _iso(now)
    row = conn.execute(
        "SELECT fingerprint FROM state WHERE subject = ? AND kind = ?",
        (BOOKKEEPING_SUBJECT, _REFRESH_KIND),
    ).fetchone()
    count = 1
    if row is not None and row["fingerprint"]:
        try:
            count = int(row["fingerprint"]) + 1
        except ValueError:
            count = 1
    conn.execute(
        "INSERT INTO state (subject, kind, fingerprint, since) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (subject, kind) DO UPDATE SET fingerprint = excluded.fingerprint, "
        "since = excluded.since",
        (BOOKKEEPING_SUBJECT, _REFRESH_KIND, str(count), stamp),
    )
    if partial is not None:
        conn.execute(
            "INSERT INTO state (subject, kind, fingerprint, since) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (subject, kind) DO UPDATE SET fingerprint = excluded.fingerprint, "
            "since = excluded.since",
            (BOOKKEEPING_SUBJECT, _PARTIAL_KIND, json.dumps(list(partial)), stamp),
        )


def prune(conn: sqlite3.Connection, now: str | datetime,
          retention_days: int = RETENTION_DAYS) -> int:
    """Drop events older than the retention window, and return how many went.

    Strictly older: an event exactly `retention_days` old survives. An event whose
    timestamp cannot be read is kept, because nothing is dropped on a guess. `since`
    is not stored — the feed begins at the oldest surviving event — so a prune that
    removes the oldest moves the beginning forward on the next `coverage`.
    """
    cutoff = _moment(now)
    if cutoff is None:
        return 0
    cutoff -= timedelta(days=retention_days)
    doomed = [
        (row["id"],) for row in conn.execute("SELECT id, at FROM event")
        if (when := _moment(row["at"])) is not None and when < cutoff
    ]
    if doomed:
        conn.executemany("DELETE FROM event WHERE id = ?", doomed)
    return len(doomed)


def coverage(conn: sqlite3.Connection, now: str | datetime,
             retention_days: int = RETENTION_DAYS) -> dict:
    """The window the feed covers: where it begins, and how recently it was fed.

    `since` is the oldest surviving event, or the store's creation when it holds none,
    so it moves with a prune and never claims more history than the store has.
    `covers_seconds` is that distance; `refreshes` and `last_refresh` come from the
    bookkeeping row, and a store that has never been refreshed says so rather than
    refreshing on read.

    `partial` names the sources the last refresh could not read — `"snapshots"`,
    `"statuses"`, `"tasks"`, or `"snapshot:<target>"` for one target's unreadable
    document. Their transitions were skipped rather than read as cleared, so an empty
    feed beside a non-empty `partial` is a gap in the window, not silence.
    """
    moment = _moment(now) or _moment(_now())
    created = _moment(_bookkeeping_since(conn, _CREATED_KIND))
    refreshes, last_refresh = _refresh_state(conn)

    oldest = None
    for row in conn.execute("SELECT at FROM event"):
        when = _moment(row["at"])
        if when is not None and (oldest is None or when < oldest):
            oldest = when
    since = oldest or created

    return {
        "since": _iso(since) if since is not None else None,
        "last_refresh": last_refresh,
        "refreshes": refreshes,
        "covers_seconds": (
            int((moment - since).total_seconds()) if since is not None else None
        ),
        "retention_days": retention_days,
        "partial": _bookkeeping_partial(conn),
    }


def _bookkeeping_since(conn: sqlite3.Connection, kind: str) -> str | None:
    row = conn.execute(
        "SELECT since FROM state WHERE subject = ? AND kind = ?",
        (BOOKKEEPING_SUBJECT, kind),
    ).fetchone()
    return row["since"] if row is not None else None


def _bookkeeping_partial(conn: sqlite3.Connection) -> list[str]:
    """The sources the last refresh could not read, as it recorded them."""
    row = conn.execute(
        "SELECT fingerprint FROM state WHERE subject = ? AND kind = ?",
        (BOOKKEEPING_SUBJECT, _PARTIAL_KIND),
    ).fetchone()
    if row is None or not row["fingerprint"]:
        return []
    try:
        value = json.loads(row["fingerprint"])
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _refresh_state(conn: sqlite3.Connection) -> tuple[int, str | None]:
    """`(how many ticks, when the last one ran)` from the bookkeeping row."""
    row = conn.execute(
        "SELECT fingerprint, since FROM state WHERE subject = ? AND kind = ?",
        (BOOKKEEPING_SUBJECT, _REFRESH_KIND),
    ).fetchone()
    if row is None:
        return 0, None
    try:
        count = int(row["fingerprint"])
    except (TypeError, ValueError):
        count = 0
    return count, row["since"]


# --------------------------------------------------------------------------- #
# the tick
# --------------------------------------------------------------------------- #

def _read(sources, name: str, default=None):
    """Resolve one source, returning `(value, failed)`.

    The bundle is `console_server.Sources` in the service — a frozen dataclass whose
    fields are callables — or a plain mapping (a test's values); a field that is
    callable is called, anything else is taken as it stands, and an absent name yields
    `default`. `failed` is True only when reading it raised: that is the one case the
    caller must record as `partial`, because nothing else can be read from the source.
    """
    try:
        if isinstance(sources, Mapping):
            raw = sources.get(name, default)
        else:
            raw = getattr(sources, name, default)
        # A callable is a source that produces its value; a connection is a store to
        # read (and `sqlite3.Connection` is itself callable, so it must not be called).
        if callable(raw) and not isinstance(raw, sqlite3.Connection):
            return raw(), False
        return raw, False
    except Exception:  # a source that cannot be read is partial, never fatal to the tick
        return None, True


def _statuses(sources) -> tuple[list[dict] | None, str | None, bool]:
    """The prober's entries, the reason it could not be read, and whether even that failed."""
    value, failed = _read(sources, "statuses")
    if failed:
        return None, None, True
    if value is None:
        return None, None, False
    if isinstance(value, tuple) and len(value) == 2:
        entries, error = value
        return entries, error, False
    return value, None, False


def _task_events(store):
    """Every task event, with the timestamp of the task that holds it, read-only.

    `store` is a task-store connection or the path to one; the path is opened
    `mode=ro`, so the console can never write the store it only mirrors. A task event
    carries no timestamp of its own (`task_event` has no time column), so it takes the
    task's: `started` for how it began and any mid-task step, `finished` for the
    terminal `task.finished`/`failed`/`interrupted`. Columns are read positionally,
    not through a row factory, so a caller's connection need not be configured here.
    """
    opened = not isinstance(store, sqlite3.Connection)
    conn = sqlite3.connect(f"file:{Path(store)}?mode=ro", uri=True) if opened else store
    try:
        cursor = conn.execute(
            "SELECT e.task, e.sequence, e.kind, e.detail, t.started, t.finished "
            "FROM task_event e JOIN task t ON t.id = e.task "
            "ORDER BY e.task, e.sequence"
        )
        columns = [description[0] for description in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
    finally:
        if opened:
            conn.close()


def _event(state_kind: str, target, subject: str, spec: dict, at: str) -> dict:
    """One transition as it is stored.

    `ref` is the natural key: the fingerprint of the condition, which names *what*
    this is about, closed with the timestamp, which names *when*. The fingerprint
    alone names the condition and not the occurrence, so a finding that appears,
    clears and appears again would be two events under one key and the second would be
    silently ignored; the timestamp keeps both. A refresh that sees no change writes
    nothing at all, so this only ever runs on a real transition.
    """
    return {
        "at": at,
        "kind": spec["kind"],
        "target": target,
        "subject": subject,
        "detail": spec.get("detail"),
        "resolution": spec.get("resolution"),
        "source": spec.get("source"),
        "computed": spec.get("computed", True),
        "ref": f"{fingerprint(state_kind, target, subject)}:{at}",
    }


def _advance(conn: sqlite3.Connection, recorded: list[dict], *, state_kind: str,
             target, subject: str, holds: bool, at: str,
             appeared: dict, cleared: dict) -> None:
    """Diff one condition against its state row, recording a change if there is one.

    The state row's *presence* is the belief — written when the condition appears,
    removed when it clears — so `holds` with no row is an appearance, `holds` with a
    row is nothing, and not `holds` with a row is a clearing. `remember` keeps the
    row's `since`, so a refresh that finds the same state never moves it.
    """
    stored = conn.execute(
        "SELECT fingerprint FROM state WHERE subject = ? AND kind = ?",
        (subject, state_kind),
    ).fetchone()
    if holds and stored is None:
        event = _event(state_kind, target, subject, appeared, at)
        if record(conn, event):
            recorded.append(event)
        remember(conn, subject, state_kind, fingerprint(state_kind, target, subject), at)
    elif not holds and stored is not None:
        event = _event(state_kind, target, subject, cleared, at)
        if record(conn, event):
            recorded.append(event)
        forget(conn, subject, state_kind)


def _drift_transitions(conn, readable: dict, moment: datetime, at: str,
                       recorded: list[dict]) -> None:
    """`drift.appeared`/`drift.cleared` per finding, by its subject.

    The clear pass walks the drift rows rather than the findings, and judges one only
    where its target's snapshot was readable this tick: a target whose document could
    not be read is a gap, not "every finding on it cleared".
    """
    present: dict[tuple[str, str], dict] = {}
    for target, snapshot in readable.items():
        for finding in drift.compare(snapshot, now=moment):
            present[(target, finding["subject"])] = finding

    for (target, subject), finding in present.items():
        _advance(
            conn, recorded, state_kind=f"{DRIFT}:{target}", target=target, subject=subject,
            holds=True, at=at,
            appeared={"kind": DRIFT_APPEARED, "detail": finding["detail"],
                      "resolution": finding["resolution"]},
            cleared={},
        )

    for row in conn.execute("SELECT subject, kind, since FROM state").fetchall():
        if row["subject"] == BOOKKEEPING_SUBJECT:
            continue  # the one thing in `state` that is not a subject's belief
        if not row["kind"].startswith(f"{DRIFT}:"):
            continue
        target = row["kind"].split(":", 1)[1]
        if target not in readable or (target, row["subject"]) in present:
            continue
        _advance(
            conn, recorded, state_kind=row["kind"], target=target, subject=row["subject"],
            holds=False, at=at, appeared={},
            cleared={"kind": DRIFT_CLEARED,
                     "detail": f"{row['subject']} cleared "
                               f"(present since {row['since']})"},
        )


def _reachability_transitions(conn, readable: dict, at: str,
                              recorded: list[dict]) -> None:
    """`target.unreachable`/`target.reachable` from each snapshot's `last_attempt`.

    Judged only where the attempt is recorded: a snapshot that predates the field
    says nothing about reachability, so it neither appears nor clears — the same rule
    the drift report applies to an absent fact.
    """
    for target, snapshot in readable.items():
        attempt = snapshot.get("last_attempt")
        if not isinstance(attempt, dict) or attempt.get("ok") is None:
            continue
        failed = attempt.get("ok") is False
        _advance(
            conn, recorded, state_kind=f"{REACHABILITY}:{target}", target=target,
            subject=target, holds=failed, at=at,
            appeared={"kind": UNREACHABLE,
                      "detail": f"last attempt at {attempt.get('at')} failed: "
                                f"{attempt.get('error')}"},
            cleared={"kind": REACHABLE,
                     "detail": f"last attempt at {attempt.get('at')} succeeded"},
        )


def _backup_transitions(conn, readable: dict, at: str, recorded: list[dict]) -> None:
    """`backup.failed`/`backup.recovered` from each snapshot's backup result.

    Only the capture's own `result` decides it; the sub-records (check, drill, mirror)
    are `drift` findings with their own subjects, not this lifecycle.
    """
    for target, snapshot in readable.items():
        backup = snapshot.get("backup")
        if not isinstance(backup, dict):
            continue
        failed = backup.get("result") in ("failed", "retention_failed")
        _advance(
            conn, recorded, state_kind=f"{BACKUP}:{target}", target=target,
            subject=target, holds=failed, at=at,
            appeared={"kind": BACKUP_FAILED,
                      "detail": f"backup {backup.get('result')} at "
                                f"{backup.get('last_attempt') or 'an unknown time'}"},
            cleared={"kind": BACKUP_RECOVERED,
                     "detail": "backup succeeded, last at "
                               f"{backup.get('last_success') or 'an unknown time'}"},
        )


def _declared_attribution(routes, targets) -> tuple[dict, dict]:
    """The prober's two lookups, keyed the way `console_data.from_gatus` keys them.

    A route entry is matched by its declared `host` to `route["target"]`; a push entry
    by the gatus key `monitor_config.push_key` derives (`<group>_<kind>`) to the target.
    Reading the declaration here repeats `from_gatus`'s two lookups rather than the
    whole mapping, and reuses `monitor_config`'s primitives instead of restating the
    key grammar — a target is named once, by its declared key, never by a slug.
    """
    by_name = {route["host"]: route["target"] for route in routes}
    by_key: dict[str, str] = {}
    for target in targets:
        for endpoint in monitor_config.external_endpoints(
                pusher_targets=(target,), targets=targets):
            by_key[monitor_config.push_key(target, endpoint["name"])] = target
    return by_name, by_key


def _check_transitions(conn, statuses: list[dict], moment: datetime, recorded: list[dict],
                       routes=None, targets=None) -> None:
    """`check.failed`/`check.recovered` per prober endpoint, by its name.

    An endpoint is attributed to its declared target the way `console_data.from_gatus`
    attributes it — a route by its `host`, a push by its derived key — so a check event
    names a target the same way every other row does. A status that matches nothing
    declared keeps the prober's `group` as a last resort: an unattributable endpoint is
    a fact about the prober, and `partial` is reserved for a source that could not be
    read, not for a name that did not match.

    Mirrored in the sense that the event carries the prober's own timestamp and names it
    as the source, though the *transition* is the console's to compute. An endpoint the
    prober no longer reports keeps its state: silence about an endpoint is not a
    recovery, and only the fetch failing is `partial`.
    """
    routes = surface.ROUTES if routes is None else routes
    targets = surface.TARGETS if targets is None else targets
    by_name, by_key = _declared_attribution(routes, targets)

    for entry in statuses:
        name = entry.get("name")
        if not name:
            continue
        results = entry.get("results") or []
        last = results[-1] if results else None
        at = (last.get("timestamp") if last else None) or _iso(moment)
        failed = bool(last) and not last.get("success")
        declared = by_name.get(name)
        if declared is None:
            declared = by_key.get(entry.get("key"))
        target = declared if declared is not None else entry.get("group")
        _advance(
            conn, recorded, state_kind=f"{CHECK}:{target}", target=target, subject=name,
            holds=failed, at=at,
            appeared={"kind": CHECK_FAILED, "source": "gatus", "computed": False,
                      "detail": f"probe {name} failed at {last.get('timestamp') if last else at}"},
            cleared={"kind": CHECK_RECOVERED, "source": "gatus", "computed": False,
                     "detail": f"probe {name} succeeded at {last.get('timestamp') if last else at}"},
        )


def _task_transitions(conn, sources, recorded: list[dict], partial: list[str]) -> None:
    """Mirror every task event once, by its `task:<id>:<sequence>` key.

    Read-only, and de-duplicated by that key through `record`, so the same task event
    seen by a second refresh writes nothing. The task store is a source like the
    others: unreadable is `partial`, absent is nothing to mirror.
    """
    store, failed = _read(sources, "tasks")
    if failed:
        partial.append("tasks")
        return
    if store is None:
        return
    try:
        events = _task_events(store)
    except Exception:
        partial.append("tasks")
        return
    for row in events:
        kind = row["kind"]
        if kind == "task.started":
            at = row["started"]
        elif kind in ("task.finished", "task.failed", "task.interrupted"):
            at = row["finished"] or row["started"]
        else:
            at = row["started"]
        event = {
            "at": at,
            "kind": kind,
            "target": None,
            "subject": row["task"],
            "detail": row["detail"],
            "resolution": None,
            "source": "tasks",
            "computed": False,
            "ref": f"task:{row['task']}:{row['sequence']}",
        }
        if record(conn, event):
            recorded.append(event)


def refresh(sources, conn: sqlite3.Connection, now: str | datetime, *,
            routes=None, targets=None) -> dict:
    """One tick: read the sources, diff against `state`, record the transitions.

    `sources` is the injected bundle — `console_server.Sources` in the service, a
    plain mapping in a test — and each source is read once. `routes` and `targets` are
    the declaration a prober status is attributed against, defaulting to `surface.*`
    the way `console_data`'s functions default, so a test can inject its own or none.
    Returns what was recorded (`recorded`) and which sources could not be read
    (`partial`); the same partial list is stored for `coverage`, and the whole tick is
    one transaction, committed here once.
    """
    moment = _moment(now) or _moment(_now())
    at = _iso(moment)
    partial: list[str] = []
    recorded: list[dict] = []

    snapshots, failed = _read(sources, "snapshots")
    readable: dict[str, dict] = {}
    if failed:
        partial.append("snapshots")
    elif isinstance(snapshots, Mapping):
        for target, snapshot in snapshots.items():
            if not snapshot or snapshot.get("unreadable"):
                partial.append(f"snapshot:{target}")
                continue
            readable[target] = snapshot

    _drift_transitions(conn, readable, moment, at, recorded)
    _reachability_transitions(conn, readable, at, recorded)
    _backup_transitions(conn, readable, at, recorded)

    statuses, error, statuses_failed = _statuses(sources)
    if statuses_failed or error:
        partial.append("statuses")
        statuses = None
    if statuses:
        _check_transitions(conn, statuses, moment, recorded, routes=routes, targets=targets)

    _task_transitions(conn, sources, recorded, partial)

    mark_refresh(conn, moment, partial=partial)
    conn.commit()
    return {"recorded": recorded, "partial": partial}
