"""Read-only terminal view over the task store and the saved observations.

The operator already has a terminal open, so the view is a command, not a
service: it opens the store read-only, prints, and exits. There is no write path
and no listener on any host (BRIEF D25).

    uv run python tasks_view.py            # recent tasks + the drift summary
    uv run python tasks_view.py <task-id>   # one task, with its targets and events

The store logic lives in `tasks.py`; this module only renders what is already
there, which is why the tests cover the queries and not the table layout.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
import sys

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

import drift
import tasks

SNAPSHOT_DIR = pathlib.Path(__file__).resolve().parent / "snapshots"

STATUS_STYLE = {
    "finished": "green",
    "running": "cyan",
    "interrupted": "yellow",
    "failed": "red",
}


def open_read_only(path: pathlib.Path | str | None = None) -> sqlite3.Connection:
    """Open the store without the ability to change it.

    `mode=ro` is the point: the view cannot create the schema, write a WAL, or
    leave a byte different, so a test can assert the file is unchanged.
    """
    path = tasks.db_path() if path is None else pathlib.Path(path)
    if not path.exists():
        raise SystemExit(f"no task store at {path} - run a task first")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def render_tasks(conn: sqlite3.Connection, console: Console, limit: int = 20) -> None:
    """The recent tasks, newest first."""
    rows = tasks.list_tasks(conn, limit=limit)
    if not rows:
        console.print("[dim]no tasks recorded yet[/dim]")
        return

    table = Table(title="tasks", title_justify="left", expand=False)
    for column in ("id", "started", "status", "mode", "summary"):
        table.add_column(column, overflow="fold")
    for row in rows:
        table.add_row(
            escape(row["id"]),
            escape(row["started"]),
            f"[{STATUS_STYLE.get(row['status'], 'white')}]{escape(row['status'])}[/]",
            escape(row["mode"]),
            escape(row["summary"] or ""),
        )
    console.print(table)


def render_task(conn: sqlite3.Connection, task_id: str, console: Console) -> bool:
    """One task with its targets and events. False when it does not exist."""
    shown = tasks.show_task(conn, task_id)
    if shown is None:
        console.print(f"[red]no such task:[/red] {escape(task_id)}")
        return False

    task = shown["task"]
    style = STATUS_STYLE.get(task["status"], "white")
    console.print(Panel(
        "\n".join([
            f"[{style}]{escape(task['status'])}[/]  mode {escape(task['mode'])}  "
            f"exit {task['exit_status']}",
            f"[dim]command[/dim]  {escape(task['command'])}",
            f"[dim]started[/dim]  {escape(task['started'])}",
            f"[dim]finished[/dim] {escape(task['finished'] or '-')}",
            f"[dim]summary[/dim]  {escape(task['summary'] or '-')}",
        ]),
        title=escape(task["id"]),
        title_align="left",
    ))

    if shown["targets"]:
        targets = Table(title="targets", title_justify="left", expand=False)
        for column in ("target", "result", "changes"):
            targets.add_column(column)
        for target in shown["targets"]:
            targets.add_row(
                escape(target["target"]),
                escape(target["result"]),
                str(target["changes"]),
            )
        console.print(targets)

    events = Table(title="events", title_justify="left", expand=False)
    for column in ("#", "event", "detail"):
        events.add_column(column, overflow="fold")
    for event in shown["events"]:
        events.add_row(
            str(event["sequence"]),
            escape(event["kind"]),
            escape(event["detail"] or ""),
        )
    console.print(events)
    return True


def drift_summary(snapshots: pathlib.Path | None = None) -> list[tuple[str, str, int]]:
    """One row per saved observation: its target, when it was taken, its findings."""
    directory = SNAPSHOT_DIR if snapshots is None else pathlib.Path(snapshots)
    rows = []
    for path in sorted(directory.glob("*.json")):
        snapshot = json.loads(path.read_text())
        findings = drift.compare(snapshot)
        rows.append((snapshot["target"], snapshot["collected_at"], len(findings)))
    return rows


def render_drift(console: Console, snapshots: pathlib.Path | None = None) -> None:
    """The declaration against the committed snapshots, as `drift.py` sees it."""
    rows = drift_summary(snapshots)
    if not rows:
        console.print("[dim]no snapshots - run observe.py first[/dim]")
        return

    table = Table(title="drift", title_justify="left", expand=False)
    for column in ("target", "collected", "findings"):
        table.add_column(column)
    for target, collected, count in rows:
        colour = "green" if count == 0 else "yellow"
        table.add_row(escape(target), escape(collected), f"[{colour}]{count}[/]")
    console.print(table)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("task_id", nargs="?", help="show one task instead of the list")
    parser.add_argument("--limit", type=int, default=20, help="how many tasks to list")
    parser.add_argument("--db", help="task store (defaults to var/tasks.db)")
    parser.add_argument("--snapshots", help="snapshot directory (defaults to ./snapshots)")
    arguments = parser.parse_args(argv)

    console = Console()
    conn = open_read_only(arguments.db)

    if arguments.task_id:
        return 0 if render_task(conn, arguments.task_id, console) else 1
    render_tasks(conn, console, limit=arguments.limit)
    console.print()
    render_drift(console, arguments.snapshots)
    return 0


if __name__ == "__main__":
    sys.exit(main())
