"""Durable records of operator-launched fleet actions.

One invocation is one task: it is recorded before the command starts, marked when
it returns, and keeps its per-target results in the same local SQLite file. The
store is a trace, never an authority — BRIEF D22 and
`openspec/changes/fleet-task-reporting/`.

Output is streamed to the terminal and never written down. Only the plan
`pyinfra --json` prints, the per-target results read from it, and a generated
summary are stored; an accidental secret in a command's output therefore has no
second life here.

    uv run python tasks.py run -- uv run pyinfra inventory.py deploy/etckeeper.py \
        --limit staging.example --dry --json
    uv run python tasks.py list
    uv run python tasks.py show <task-id>
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import surface

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_DB = REPO_ROOT / "var" / "tasks.db"

#: What this code writes into the database. `0` is a store created before the version
#: existed: it is stamped when its tables are the ones this code expects, and refused
#: when they are not, because stamping an unknown layout would hide a real mismatch.
SCHEMA_VERSION = 1

EXPECTED_TABLES = ("task", "task_target", "task_event")


class TaskStoreVersion(Exception):
    """The store was written by a version of this code that is not running."""


#: A task's lifecycle. `finished` means the command returned, whatever its exit
#: status; `failed` means it could not be started; `interrupted` means it ended by
#: a signal. Nothing is ever recorded as finished while its result is unknown.
STATUSES = ("running", "finished", "failed", "interrupted")

SCHEMA = """
CREATE TABLE IF NOT EXISTS task (
    id          TEXT PRIMARY KEY,
    started     TEXT NOT NULL,
    finished    TEXT,
    command     TEXT NOT NULL,
    mode        TEXT NOT NULL,
    status      TEXT NOT NULL,
    exit_status INTEGER,
    summary     TEXT
);

CREATE TABLE IF NOT EXISTS task_target (
    task        TEXT NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    target      TEXT NOT NULL,
    result      TEXT NOT NULL,
    changes     INTEGER NOT NULL,
    PRIMARY KEY (task, target)
);

CREATE TABLE IF NOT EXISTS task_event (
    task        TEXT NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    sequence    INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    detail      TEXT,
    PRIMARY KEY (task, sequence)
);
"""


def db_path() -> Path:
    """The store's location: `SERVERS_TASKS_DB`, else `var/tasks.db`."""
    override = os.environ.get("SERVERS_TASKS_DB")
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
    conn.execute("PRAGMA foreign_keys = ON")

    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        conn.close()
        raise TaskStoreVersion(
            f"{path} is at schema version {version}; this code writes "
            f"{SCHEMA_VERSION} and will not modify it"
        )
    existing = _tables(conn) - {"sqlite_sequence"}
    if version == 0 and existing and not set(EXPECTED_TABLES) <= existing:
        conn.close()
        raise TaskStoreVersion(
            f"{path} has no version and tables this code does not know "
            f"({sorted(existing)}); refusing to stamp it"
        )

    conn.executescript(SCHEMA)
    if version == 0:
        # A fresh store and a legacy one take the same path: the schema above is
        # additive, and the three tables it declares are what version 1 means.
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def open_task(conn, command: list[str], mode: str) -> str:
    """Record the task before its command runs, and return its id."""
    task_id = uuid.uuid4().hex[:12]
    conn.execute(
        "INSERT INTO task (id, started, command, mode, status) VALUES (?, ?, ?, ?, ?)",
        (task_id, _now(), " ".join(command), mode, "running"),
    )
    add_event(conn, task_id, "task.started", mode)
    conn.commit()
    return task_id


def add_event(conn, task_id: str, kind: str, detail: str | None = None) -> None:
    """Append one event, keeping the sequence in the order it happened."""
    (sequence,) = conn.execute(
        "SELECT COALESCE(MAX(sequence), 0) + 1 FROM task_event WHERE task = ?", (task_id,)
    ).fetchone()
    conn.execute(
        "INSERT INTO task_event (task, sequence, kind, detail) VALUES (?, ?, ?, ?)",
        (task_id, sequence, kind, detail),
    )


def add_target(conn, task_id: str, target: str, result: str, changes: int) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO task_target (task, target, result, changes) VALUES (?, ?, ?, ?)",
        (task_id, target, result, changes),
    )


def close_task(conn, task_id: str, status: str, exit_status: int | None, summary: str) -> None:
    """Finish a task. `status` is one of `STATUSES` except `running`."""
    if status not in STATUSES or status == "running":
        raise ValueError(f"not a terminal status: {status!r}")
    conn.execute(
        "UPDATE task SET finished = ?, status = ?, exit_status = ?, summary = ? WHERE id = ?",
        (_now(), status, exit_status, summary, task_id),
    )
    add_event(conn, task_id, f"task.{status}", summary)
    conn.commit()


def parse_report(stdout: str) -> dict | None:
    """The report `pyinfra --json` printed, or None when there is none.

    The deploy files print a human summary first — `deploy/etckeeper.py` calls
    `plan_summary()` before pyinfra emits its report — so the report is the last
    line that starts with `{"plan"`, not the first. A test asserts that rule
    rather than a line number, because a deploy file may print more later.

    A report carries `plan` (what it intended) and `results` (what it did). The two
    are not interchangeable: `results` is null when pyinfra planned and then did
    not execute — which is what happens when it runs without `-y` on a pipe, since
    the confirmation prompt gets no answer. Recording the plan as an outcome is
    how a no-op run gets remembered as a successful apply.
    """
    for line in reversed(stdout.splitlines()):
        if line.startswith('{"plan"'):
            try:
                report = json.loads(line)
            except json.JSONDecodeError:
                return None
            return report if "plan" in report else None
    return None


def record_planned(conn, task_id: str, plan: list[dict]) -> list[str]:
    """Record what a dry plan *would* change, per target.

    `hosts_with_change` is intent here, which is exactly right for a dry run and
    exactly wrong for an apply — see `record_applied`.
    """
    definite: dict[str, int] = {}
    conditional: dict[str, int] = {}
    for operation in plan:
        for target in operation.get("hosts_with_change") or []:
            definite[target] = definite.get(target, 0) + 1
        for target in operation.get("hosts_with_conditional_change") or []:
            conditional[target] = conditional.get(target, 0) + 1

    for target, changes in definite.items():
        add_target(conn, task_id, target, "planned", changes)
    for target, changes in conditional.items():
        if target not in definite:
            add_target(conn, task_id, target, "planned", 0)
        add_event(conn, task_id, "target.conditional", f"{target}: {changes} operation(s)")
    conn.commit()
    return sorted(set(definite) | set(conditional))


def record_applied(conn, task_id: str, results: dict | None) -> dict[str, int]:
    """Record what an apply *did*, per target, from the operation results.

    Every target an operation touched appears in exactly one of `success`,
    `error` or `no_change` per operation, so the outcome is folded across
    operations: any error makes the target failed, otherwise any success makes it
    applied, otherwise it is unchanged. With no results at all nothing is claimed.
    """
    if not results:
        return {}
    outcomes: dict[str, str] = {}
    changes: dict[str, int] = {}
    for operation in results.get("operations") or []:
        for target in operation.get("error") or []:
            outcomes[target] = "failed"
        for target in operation.get("success") or []:
            outcomes.setdefault(target, "applied")
            changes[target] = changes.get(target, 0) + 1
        for target in operation.get("no_change") or []:
            outcomes.setdefault(target, "unchanged")

    for target, result in outcomes.items():
        add_target(conn, task_id, target, result, changes.get(target, 0))
    conn.commit()
    return dict(outcomes)


def _is_pyinfra(command: list[str]) -> bool:
    return any(Path(token).name.startswith("pyinfra") for token in command)


def classify(command: list[str]) -> str:
    """`dry`, `apply` or `none` — decided at run time and then stored."""
    if not _is_pyinfra(command):
        return "none"
    if any(token == "--dry" or token.startswith("--dry=") for token in command):
        return "dry"
    return "apply"


def _summarise(mode: str, plan: list[dict] | None, results: dict | None,
               exit_status: int) -> str:
    """A generated summary. Nothing here is copied from command output."""
    if mode == "none":
        return f"exit {exit_status}"
    if plan is None:
        return f"{mode}, no structured report; exit {exit_status}"
    operations = len(plan)
    if mode == "dry":
        targets = sorted({
            target
            for operation in plan
            for target in (operation.get("hosts_with_change") or [])
            + (operation.get("hosts_with_conditional_change") or [])
        })
        if not targets:
            return f"dry plan of {operations} operation(s); no target had a change"
        return (f"dry plan of {operations} operation(s); {len(targets)} target(s) "
                f"would change: {', '.join(targets)}")

    if results is None:
        return (f"apply of {operations} operation(s) with no operation results; "
                "nothing is claimed as applied")
    applied: set[str] = set()
    failed: set[str] = set()
    unchanged: set[str] = set()
    for operation in results.get("operations") or []:
        applied.update(operation.get("success") or [])
        failed.update(operation.get("error") or [])
        unchanged.update(operation.get("no_change") or [])
    applied -= failed
    unchanged -= applied | failed
    parts = []
    if applied:
        parts.append(f"{len(applied)} applied ({', '.join(sorted(applied))})")
    if unchanged:
        parts.append(f"{len(unchanged)} unchanged ({', '.join(sorted(unchanged))})")
    if failed:
        parts.append(f"{len(failed)} failed ({', '.join(sorted(failed))})")
    return f"apply of {operations} operation(s); " + ("; ".join(parts) if parts else "no target touched")


def _verifiable_target(command: list[str]) -> str | None:
    """The one declared target a pyinfra command names, or None.

    An interrupted fleet-wide run has no single host to ask, and asking the wrong one
    would be a fact about the wrong target; `None` becomes a recorded reason instead.
    """
    if not _is_pyinfra(command):
        return None
    values = [
        command[index + 1]
        for index, part in enumerate(command[:-1])
        if part == "--limit"
    ]
    if len(values) != 1 or "," in values[0]:
        return None
    return values[0] if values[0] in surface.TARGETS else None


def _verify_after_interrupt(conn, task_id: str, command: list[str], *,
                            enabled: bool = True, runner=None,
                            snapshot_dir: Path | str | None = None) -> None:
    """Record what the host says after an interrupted action, or why it cannot be asked.

    The outcome is one event: `observe.refreshed` with the snapshot's timestamp,
    `observe.failed` with the reason, or `observe.skipped` naming why not. The
    observation's own output is never stored (D22) — only its verdict.
    """
    if not enabled:
        add_event(conn, task_id, "observe.skipped", "verification disabled (--no-verify)")
        return
    target = _verifiable_target(command)
    if target is None:
        add_event(
            conn, task_id, "observe.skipped",
            "not a pyinfra command" if not _is_pyinfra(command)
            else "the command named no single declared target",
        )
        return

    directory = REPO_ROOT / "snapshots" if snapshot_dir is None else Path(snapshot_dir)
    execute = subprocess.run if runner is None else runner
    result = execute(
        [sys.executable, str(REPO_ROOT / "observe.py"), target],
        capture_output=True, text=True, cwd=str(REPO_ROOT),
    )
    try:
        document = json.loads((directory / f"{target}.json").read_text())
    except (OSError, ValueError):
        document = {}
    attempt = document.get("last_attempt") or {}
    if result.returncode == 0 and attempt.get("ok") is not False:
        add_event(conn, task_id, "observe.refreshed",
                  f"{target}: observed at {document.get('collected_at')}")
        return
    stderr = (result.stderr or "").strip().splitlines()
    reason = (stderr[-1] if stderr else None) or attempt.get("error") or (
        f"observe exited {result.returncode}"
    )
    add_event(conn, task_id, "observe.failed", f"{target}: {reason}")


def run(command: list[str], *, path: Path | str | None = None, stream=None,
        verify: bool = True) -> int:
    """Run one fleet command in the foreground and record it. Returns its status.

    Output is streamed as it arrives and kept only in memory, for the plan parse.
    """
    stream = sys.stdout if stream is None else stream
    conn = connect(path)
    mode = classify(command)
    task_id = open_task(conn, command, mode)
    lines: list[str] = []

    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as error:
        close_task(conn, task_id, "failed", None, f"could not start: {error.strerror or error}")
        conn.close()
        return 127

    try:
        for line in process.stdout:
            stream.write(line)
            stream.flush()
            lines.append(line)
        exit_status = process.wait()
    except KeyboardInterrupt:
        process.terminate()
        exit_status = process.wait()
        close_task(conn, task_id, "interrupted", exit_status, "interrupted by the operator")
        _verify_after_interrupt(conn, task_id, command, enabled=verify)
        conn.close()
        return 130

    if exit_status < 0:
        close_task(conn, task_id, "interrupted", exit_status, f"ended by signal {-exit_status}")
        _verify_after_interrupt(conn, task_id, command, enabled=verify)
        conn.close()
        return 128 - exit_status

    report = parse_report("".join(lines))
    plan = (report or {}).get("plan")
    results = (report or {}).get("results")
    summary = _summarise(mode, plan, results, exit_status)

    if plan is not None:
        add_event(conn, task_id, "plan.parsed", f"{len(plan)} operation(s)")
        if mode == "dry":
            record_planned(conn, task_id, plan)
        elif mode == "apply":
            if results is None:
                # pyinfra planned and then did not execute, which is what a missing
                # `-y` looks like on a pipe. Say so rather than record the plan as
                # an outcome.
                add_event(conn, task_id, "apply.no-results",
                          "no operation results; nothing is claimed as applied")
                stream.write(
                    "note: pyinfra reported no results — pass -y when stdin is not "
                    "a terminal\n"
                )
                stream.flush()
            else:
                record_applied(conn, task_id, results)

    close_task(conn, task_id, "finished", exit_status, summary)
    conn.close()
    return exit_status


def list_tasks(conn, *, target: str | None = None, status: str | None = None,
               limit: int = 20) -> list[sqlite3.Row]:
    """Recent tasks first, optionally narrowed by target or outcome."""
    query = "SELECT * FROM task"
    clauses, params = [], []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if target:
        clauses.append("id IN (SELECT task FROM task_target WHERE target = ?)")
        params.append(target)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY started DESC, id DESC LIMIT ?"
    params.append(limit)
    return list(conn.execute(query, params))


def show_task(conn, task_id: str) -> dict | None:
    """One task with its targets and events, or None when it does not exist."""
    row = conn.execute("SELECT * FROM task WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        return None
    return {
        "task": dict(row),
        "targets": [dict(r) for r in conn.execute(
            "SELECT target, result, changes FROM task_target WHERE task = ? ORDER BY target",
            (task_id,),
        )],
        "events": [dict(r) for r in conn.execute(
            "SELECT sequence, kind, detail FROM task_event WHERE task = ? ORDER BY sequence",
            (task_id,),
        )],
    }


def _print_tasks(rows) -> None:
    if not rows:
        print("no tasks")
        return
    width = max(len(row["id"]) for row in rows)
    for row in rows:
        print(
            f"{row['id']:<{width}}  {row['started']}  {row['status']:<11} "
            f"{row['mode']:<5}  {row['summary'] or ''}"
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subparsers = parser.add_subparsers(dest="verbs", required=True)

    run_parser = subparsers.add_parser("run", help="run a fleet command and record it")
    run_parser.add_argument(
        "--no-verify", action="store_true",
        help="after an interruption, do not collect the target's observation",
    )
    run_parser.add_argument("command", nargs=argparse.REMAINDER)

    list_parser = subparsers.add_parser("list", help="recent tasks")
    list_parser.add_argument("--target")
    list_parser.add_argument("--status", choices=STATUSES)
    list_parser.add_argument("--limit", type=int, default=20)

    show_parser = subparsers.add_parser("show", help="one task with its targets")
    show_parser.add_argument("task_id")

    arguments = parser.parse_args(argv)

    if arguments.verbs == "run":
        command = arguments.command
        if command and command[0] == "--":
            command = command[1:]
        if not command:
            parser.error("run needs a command after --")
        return run(command, verify=not arguments.no_verify)

    conn = connect()
    if arguments.verbs == "list":
        _print_tasks(list_tasks(conn, target=arguments.target, status=arguments.status,
                                limit=arguments.limit))
        return 0

    shown = show_task(conn, arguments.task_id)
    if shown is None:
        print(f"no such task: {arguments.task_id}", file=sys.stderr)
        return 1
    task = shown["task"]
    print(f"{task['id']}  {task['status']}  {task['mode']}  exit {task['exit_status']}")
    print(f"  started   {task['started']}")
    print(f"  finished  {task['finished'] or '-'}")
    print(f"  command   {task['command']}")
    print(f"  summary   {task['summary'] or '-'}")
    for target in shown["targets"]:
        print(f"  target    {target['target']:<24} {target['result']:<8} "
              f"{target['changes']} change(s)")
    for event in shown["events"]:
        detail = f"  {event['detail']}" if event["detail"] else ""
        print(f"  event     {event['sequence']}. {event['kind']}{detail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
