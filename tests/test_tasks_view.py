"""View tests: the store is read-only, and the renderings say what they claim.

The view is rendering over `tasks.py`'s queries, so these tests assert the two
properties a rendering can break: that opening it changes nothing, and that it
shows the recorded facts rather than its own summary of them.
"""

import io
import json
import os
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from rich.console import Console

import drift
import tasks
import tasks_view

PLAN = {
    "plan": [
        {
            "name": "Install etckeeper and git",
            "hosts_with_change": ["vm-1"],
            "hosts_with_conditional_change": [],
        }
    ]
}


class ViewTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)
        self.db = self.dir / "tasks.db"
        self.console_file = io.StringIO()
        self.console = Console(file=self.console_file, width=120, force_terminal=False)

    def record_a_task(self) -> str:
        script = self.dir / "pyinfra"
        script.write_text(f"#!/bin/sh\ncat <<'OUT'\nsummary\n{json.dumps(PLAN)}\nOUT\n")
        script.chmod(0o755)
        tasks.run([str(script), "--dry", "--json"], path=self.db, stream=io.StringIO())
        conn = tasks.connect(self.db)
        return tasks.list_tasks(conn)[0]["id"]

    def output(self) -> str:
        return self.console_file.getvalue()


class ReadOnly(ViewTestCase):
    def test_rendering_leaves_the_store_byte_identical(self):
        task_id = self.record_a_task()
        before = self.db.read_bytes()

        conn = tasks_view.open_read_only(self.db)
        tasks_view.render_tasks(conn, self.console)
        tasks_view.render_task(conn, task_id, self.console)

        self.assertEqual(self.db.read_bytes(), before)

    def test_a_missing_store_is_reported_not_created(self):
        missing = self.dir / "nothing.db"

        with self.assertRaises(SystemExit) as raised:
            tasks_view.open_read_only(missing)

        self.assertIn("no task store", str(raised.exception))
        self.assertFalse(missing.exists())

    def test_the_store_is_opened_read_only(self):
        self.record_a_task()
        conn = tasks_view.open_read_only(self.db)

        with self.assertRaises(sqlite3.OperationalError):
            conn.execute("INSERT INTO task (id, started, command, mode, status) "
                         "VALUES ('x', 'now', 'cmd', 'none', 'finished')")


class Rendering(ViewTestCase):
    def test_the_list_shows_each_recorded_task(self):
        task_id = self.record_a_task()

        tasks_view.render_tasks(tasks_view.open_read_only(self.db), self.console)

        text = self.output()
        self.assertIn(task_id, text)
        self.assertIn("finished", text)
        self.assertIn("dry", text)

    def test_detail_shows_the_targets_and_the_events(self):
        task_id = self.record_a_task()

        self.assertTrue(tasks_view.render_task(
            tasks_view.open_read_only(self.db), task_id, self.console))

        text = self.output()
        self.assertIn("vm-1", text)
        self.assertIn("planned", text)
        self.assertIn("task.started", text)
        self.assertIn("plan.parsed", text)

    def test_an_unknown_task_is_not_an_error_page(self):
        self.record_a_task()

        shown = tasks_view.render_task(
            tasks_view.open_read_only(self.db), "nope", self.console)

        self.assertFalse(shown)
        self.assertIn("no such task", self.output())

    def test_the_drift_summary_counts_what_drift_reports(self):
        snapshots = self.dir / "snapshots"
        snapshots.mkdir()
        (snapshots / "vm-1.json").write_text(json.dumps({
            "target": "vm-1", "collected_at": "2026-11-10T00:00:00+00:00",
        }))

        with mock.patch.object(tasks_view.drift, "compare", return_value=[
            {"category": "missing", "target": "vm-1", "detail": "a"},
            {"category": "stale", "target": "vm-1", "detail": "b"},
        ]):
            tasks_view.render_drift(self.console, snapshots)

        self.assertIn("vm-1", self.output())
        self.assertIn("2", self.output())

    def test_the_summary_is_drift_pys_own_answer(self):
        """Not a second implementation: every row is one call to drift.compare."""
        snapshots = self.dir / "snapshots"
        snapshots.mkdir()
        snapshot = {"target": "vm-1", "collected_at": "2026-11-10T00:00:00+00:00"}
        (snapshots / "vm-1.json").write_text(json.dumps(snapshot))

        rows = tasks_view.drift_summary(snapshots)

        self.assertEqual(rows, [("vm-1", "2026-11-10T00:00:00+00:00",
                                 len(drift.compare(snapshot)))])


class CommandLine(ViewTestCase):
    def test_the_command_shows_the_list_and_the_drift_table(self):
        self.record_a_task()
        snapshots = self.dir / "snapshots"
        snapshots.mkdir()

        with mock.patch("sys.stdout", io.StringIO()) as stdout:
            code = tasks_view.main(["--db", str(self.db), "--snapshots", str(snapshots)])

        self.assertEqual(code, 0)
        self.assertIn("tasks", stdout.getvalue())

    def test_an_unknown_task_exits_nonzero(self):
        self.record_a_task()

        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(tasks_view.main(["--db", str(self.db), "missing"]), 1)

    def test_the_store_location_follows_tasks_db_path(self):
        self.record_a_task()

        with mock.patch.dict(os.environ, {"SERVERS_TASKS_DB": str(self.db)}):
            tasks_view.render_tasks(tasks_view.open_read_only(), self.console)

        self.assertIn("finished", self.output())


if __name__ == "__main__":
    unittest.main()
