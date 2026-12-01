"""Task store tests: lifecycle, the no-output rule, and per-target results.

Everything here runs against a temporary database and a temporary `pyinfra`
script, so nothing touches `var/tasks.db` or a host.
"""

import io
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import tasks

PLAN = {
    "plan": [
        {
            "op_hash": "b4857423b75019d49a1b20198d3fd60f17500f44",
            "name": "Install etckeeper and git",
            "names": ["Install etckeeper and git"],
            "args": [],
            "hosts_with_change": ["vm-1"],
            "hosts_with_conditional_change": [],
        },
        {
            "op_hash": "910ebb145bc840b39c47ef99d523fd604bbdd98f",
            "name": "Commit once and verify",
            "names": ["Commit once and verify"],
            "args": [],
            "hosts_with_change": ["vm-1"],
            "hosts_with_conditional_change": ["vm-2"],
        },
    ]
}


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)
        self.db = self.dir / "tasks.db"
        self.stream = io.StringIO()

    def run_command(self, command, path=None):
        return tasks.run(command, path=path or self.db, stream=self.stream)

    def fake_pyinfra(self, body: str) -> pathlib.Path:
        """A `pyinfra` that prints `body`, so classification sees the real name."""
        script = self.dir / "pyinfra"
        script.write_text(f"#!/bin/sh\ncat <<'PYINFRA_OUT'\n{body}\nPYINFRA_OUT\n")
        script.chmod(0o755)
        return script


class Lifecycle(StoreTestCase):
    def test_a_completed_command_is_recorded(self):
        self.assertEqual(self.run_command([sys.executable, "-c", "print('hello')"]), 0)

        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        self.assertEqual(task["status"], "finished")
        self.assertEqual(task["exit_status"], 0)
        self.assertIsNotNone(task["finished"])
        self.assertIn("hello", self.stream.getvalue())

    def test_a_nonzero_exit_is_finished_not_failed(self):
        code = self.run_command([sys.executable, "-c", "raise SystemExit(3)"])

        self.assertEqual(code, 3)
        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        self.assertEqual(task["status"], "finished")
        self.assertEqual(task["exit_status"], 3)

    def test_a_command_that_cannot_start_is_failed(self):
        self.assertEqual(self.run_command([str(self.dir / "not-a-binary")]), 127)

        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        self.assertEqual(task["status"], "failed")
        self.assertIn("could not start", task["summary"])

    def test_a_signalled_command_is_interrupted(self):
        code = self.run_command([
            sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
        ])

        self.assertEqual(code, 143)
        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        self.assertEqual(task["status"], "interrupted")


class NoOutputIsStored(StoreTestCase):
    def test_streamed_output_never_reaches_the_database(self):
        # The sentinel is deliberately *not* on the command line: argv is
        # recorded verbatim, so a value that must not persist has to reach the
        # command through a file, exactly as a secret does.
        secret = self.dir / "payload.txt"
        sentinel = "SENTINEL-8f3a2c-should-not-persist"
        secret.write_text(sentinel)

        self.run_command([
            sys.executable, "-c", f"print(open({str(secret)!r}).read())",
        ])

        self.assertIn(sentinel, self.stream.getvalue())
        self.assertFalse(
            sentinel.encode() in self.db.read_bytes(),
            "the command's output reached the database",
        )


class PlanParsing(StoreTestCase):
    def test_the_json_is_the_last_plan_line_not_the_first(self):
        summary = 'etckeeper plan for staging.example (risk scratch)\n  installs  etckeeper, git'
        first = json.dumps({"plan": [{"name": "earlier", "hosts_with_change": []}]})
        second = json.dumps(PLAN)

        report = tasks.parse_report(f"{summary}\n{first}\nmore text\n{second}\n")

        self.assertEqual([operation["name"] for operation in report["plan"]],
                         ["Install etckeeper and git", "Commit once and verify"])

    def test_no_report_means_no_report(self):
        self.assertIsNone(tasks.parse_report("etckeeper plan for staging.example\n  installs  etckeeper"))

    def test_a_dry_plan_records_planned_targets(self):
        script = self.fake_pyinfra("a summary\n" + json.dumps(PLAN))

        self.assertEqual(self.run_command([str(script), "--dry", "--json"]), 0)

        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        self.assertEqual(task["mode"], "dry")
        shown = tasks.show_task(conn, task["id"])
        self.assertEqual(
            [(t["target"], t["result"], t["changes"]) for t in shown["targets"]],
            [("vm-1", "planned", 2), ("vm-2", "planned", 0)],
        )
        self.assertIn("target.conditional", [e["kind"] for e in shown["events"]])
        self.assertIn("would change", task["summary"])

    def test_an_apply_records_what_the_results_say(self):
        results = {"operations": [
            {"name": "one", "success": ["vm-1"], "error": [], "no_change": []},
            {"name": "two", "success": ["vm-1"], "error": [], "no_change": ["vm-2"]},
        ]}
        script = self.fake_pyinfra(json.dumps({"plan": PLAN["plan"], "results": results}))

        self.run_command([str(script), "--json"])

        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        self.assertEqual(task["mode"], "apply")
        self.assertEqual(
            [(t["target"], t["result"], t["changes"])
             for t in tasks.show_task(conn, task["id"])["targets"]],
            [("vm-1", "applied", 2), ("vm-2", "unchanged", 0)],
        )
        self.assertIn("applied", task["summary"])

    def test_a_failed_target_is_recorded_as_failed(self):
        results = {"operations": [
            {"name": "one", "success": [], "error": ["vm-1"], "no_change": []},
        ]}
        script = self.fake_pyinfra(json.dumps({"plan": PLAN["plan"], "results": results}))

        self.run_command([str(script), "--json"])

        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        (target,) = tasks.show_task(conn, task["id"])["targets"]
        self.assertEqual(target["result"], "failed")
        self.assertIn("failed", task["summary"])

    def test_an_apply_that_executed_nothing_claims_nothing(self):
        """The plan is intent. Without results, nothing is recorded as applied.

        This is what a pyinfra run looks like when its confirmation prompt gets no
        answer because stdin is a pipe and `-y` was forgotten.
        """
        script = self.fake_pyinfra(json.dumps({"plan": PLAN["plan"], "results": None}))

        self.run_command([str(script), "--json"])

        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        shown = tasks.show_task(conn, task["id"])
        self.assertEqual(shown["targets"], [])
        self.assertIn("apply.no-results", [e["kind"] for e in shown["events"]])
        self.assertIn("nothing is claimed", task["summary"])
        self.assertIn("pass -y", self.stream.getvalue())

    def test_a_command_without_structure_records_no_targets(self):
        self.run_command([sys.executable, "-c", "print('drift ran')"])

        conn = tasks.connect(self.db)
        (task,) = tasks.list_tasks(conn)
        self.assertEqual(task["mode"], "none")
        self.assertEqual(tasks.show_task(conn, task["id"])["targets"], [])


class Declarations(StoreTestCase):
    def test_classification_reads_the_command(self):
        self.assertEqual(tasks.classify(["uv", "run", "pyinfra", "deploy/x.py", "--dry"]), "dry")
        self.assertEqual(tasks.classify(["pyinfra", "deploy/x.py"]), "apply")
        self.assertEqual(tasks.classify([sys.executable, "drift.py"]), "none")

    def test_the_store_location_follows_the_environment(self):
        with mock.patch.dict(os.environ, {"SERVERS_TASKS_DB": str(self.dir / "elsewhere.db")}):
            self.assertEqual(tasks.db_path(), self.dir / "elsewhere.db")

    def test_there_is_no_approval_verb(self):
        for verb in ("approve", "allow", "accept"):
            with self.assertRaises(SystemExit):
                with mock.patch("sys.stderr", io.StringIO()):
                    tasks.main([verb])

    def test_tasks_filter_by_target(self):
        script = self.fake_pyinfra(json.dumps(PLAN))
        self.run_command([str(script), "--dry", "--json"])

        conn = tasks.connect(self.db)
        self.assertEqual(len(tasks.list_tasks(conn, target="vm-1")), 1)
        self.assertEqual(tasks.list_tasks(conn, target="vm-3"), [])


if __name__ == "__main__":
    unittest.main()


TARGET = "dev.example.com"


class SchemaVersion(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = pathlib.Path(self._tmp.name) / "tasks.db"

    def version(self, conn) -> int:
        return conn.execute("PRAGMA user_version").fetchone()[0]

    def test_a_new_store_is_stamped(self):
        conn = tasks.connect(self.path)
        self.assertEqual(self.version(conn), tasks.SCHEMA_VERSION)

    def test_a_store_without_a_version_keeps_its_tasks(self):
        conn = tasks.connect(self.path)
        tasks.open_task(conn, ["true"], "other")
        conn.execute("PRAGMA user_version = 0")
        conn.commit()
        conn.close()

        reopened = tasks.connect(self.path)
        self.assertEqual(self.version(reopened), tasks.SCHEMA_VERSION)
        self.assertEqual(len(tasks.list_tasks(reopened)), 1)

    def test_a_newer_store_is_refused_and_left_unwritten(self):
        conn = tasks.connect(self.path)
        conn.execute("PRAGMA user_version = 99")
        conn.commit()
        conn.close()

        with self.assertRaises(tasks.TaskStoreVersion) as caught:
            tasks.connect(self.path)
        self.assertIn("99", str(caught.exception))

        # Refused before anything was written: the version is still the newer one.
        raw = sqlite3.connect(str(self.path))
        self.addCleanup(raw.close)
        self.assertEqual(raw.execute("PRAGMA user_version").fetchone()[0], 99)

    def test_an_unversioned_foreign_database_is_refused(self):
        raw = sqlite3.connect(str(self.path))
        raw.execute("CREATE TABLE something_else (x TEXT)")
        raw.commit()
        raw.close()

        with self.assertRaises(tasks.TaskStoreVersion) as caught:
            tasks.connect(self.path)
        self.assertIn("does not know", str(caught.exception))


class VerifyAfterInterrupt(unittest.TestCase):
    """What an interrupted action records about the host, or about why it cannot ask."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)
        self.snapshots = self.dir / "snapshots"
        self.snapshots.mkdir()
        self.conn = tasks.connect(self.dir / "tasks.db")
        self.addCleanup(self.conn.close)
        self.task_id = tasks.open_task(self.conn, ["uv", "run", "pyinfra", "inventory.py"],
                                       "apply")

    def events(self) -> list[tuple[str, str]]:
        """Every event but the opening one, which `open_task` writes."""
        rows = self.conn.execute(
            "SELECT kind, detail FROM task_event WHERE task = ? ORDER BY sequence",
            (self.task_id,),
        )
        return [(row["kind"], row["detail"]) for row in rows
                if row["kind"] != "task.started"]

    def runner(self, returncode: int = 0, stderr: str = ""):
        def run(*args, **kwargs):
            return subprocess.CompletedProcess(args=[], returncode=returncode,
                                               stdout="", stderr=stderr)
        return run

    def snapshot(self, collected_at: str | None, ok: bool) -> None:
        (self.snapshots / f"{TARGET}.json").write_text(json.dumps({
            "target": TARGET,
            "collected_at": collected_at,
            "last_attempt": {"at": "2026-11-15T09:00:00+00:00", "ok": ok,
                             "error": None if ok else "ssh: timed out"},
        }))

    def command(self, limit: str = TARGET) -> list[str]:
        return ["uv", "run", "pyinfra", "inventory.py", "deploy/x.py", "--limit", limit]

    def test_a_single_target_interrupt_is_verified(self):
        self.snapshot("2026-11-15T09:00:05+00:00", True)
        tasks._verify_after_interrupt(
            self.conn, self.task_id, self.command(),
            runner=self.runner(), snapshot_dir=self.snapshots,
        )
        (event,) = self.events()
        self.assertEqual(event[0], "observe.refreshed")
        self.assertIn("2026-11-15T09:00:05+00:00", event[1])

    def test_a_failed_re_observation_is_recorded_as_failed(self):
        self.snapshot("2026-11-14T10:00:00+00:00", False)
        tasks._verify_after_interrupt(
            self.conn, self.task_id, self.command(),
            runner=self.runner(1, "dev: unreachable (ssh: timed out)"),
            snapshot_dir=self.snapshots,
        )
        (event,) = self.events()
        self.assertEqual(event[0], "observe.failed")
        self.assertIn("timed out", event[1])

    def test_a_run_with_no_single_target_cannot_be_verified(self):
        tasks._verify_after_interrupt(
            self.conn, self.task_id,
            ["uv", "run", "pyinfra", "inventory.py", "--limit", f"{TARGET},staging.example"],
            runner=self.runner(), snapshot_dir=self.snapshots,
        )
        (event,) = self.events()
        self.assertEqual(event[0], "observe.skipped")
        self.assertIn("no single declared target", event[1])

    def test_a_command_that_is_not_pyinfra_is_not_verified(self):
        tasks._verify_after_interrupt(
            self.conn, self.task_id, [sys.executable, "-c", "print(1)"],
            runner=self.runner(), snapshot_dir=self.snapshots,
        )
        self.assertEqual(self.events()[0][0], "observe.skipped")
        self.assertIn("not a pyinfra command", self.events()[0][1])

    def test_disabled_verification_records_why(self):
        tasks._verify_after_interrupt(
            self.conn, self.task_id, self.command(), enabled=False,
            runner=self.runner(), snapshot_dir=self.snapshots,
        )
        (event,) = self.events()
        self.assertEqual(event[0], "observe.skipped")
        self.assertIn("--no-verify", event[1])

    def test_the_observation_output_is_never_stored(self):
        tasks._verify_after_interrupt(
            self.conn, self.task_id, self.command(),
            runner=self.runner(0, "SECRET-TOKEN-IN-OUTPUT"),
            snapshot_dir=self.snapshots,
        )
        details = " ".join(detail for _, detail in self.events())
        self.assertNotIn("SECRET-TOKEN-IN-OUTPUT", details)

