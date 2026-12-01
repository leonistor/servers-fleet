"""Runner tests: the parts of `fleet-backup` that can be checked without restic.

The runner runs on a target, so it is loaded by path rather than imported as a
module. Everything exercised here is pure: argument construction, staging
names, credential parsing and the status merge that keeps a failed run from
erasing the last success.
"""

import contextlib
import importlib.util
import io
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

RUNNER = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "scripts" / "fleet_backup.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("fleet_backup", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_runner()


def entry(path, kind="files", deployment="d", **extra):
    return {"deployment": deployment, "path": path, "kind": kind,
            "stop": extra.get("stop"), "exclude": extra.get("exclude", [])}


def completed(args, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args, returncode, stdout, stderr)


def backup_ok(snapshot_id="abc12345"):
    """A restic backup that reports the summary line the runner looks for."""
    line = json.dumps({"message_type": "summary", "snapshot_id": snapshot_id, "data_added": 1})
    return completed(["backup"], 0, line + "\n")


def restic_router(*, backup=None, snapshots="[]", forget=None):
    """A stand-in for `run_restic`, dispatching on the restic verb.

    `forget` may be an exception to raise instead of a result, which is how a
    timeout or launch failure is simulated without spawning restic.
    """
    def run(env, args, **_kwargs):
        verb = args[0]
        if verb == "backup":
            return backup
        if verb == "snapshots":
            return completed(args, 0, snapshots)
        if verb == "forget":
            if isinstance(forget, BaseException):
                raise forget
            return forget
        raise AssertionError(f"unexpected restic call: {args}")
    return run


class StagingNames(unittest.TestCase):
    def test_keeps_deployment_and_basename(self):
        staged = runner.staged_path(entry("/srv/reminder-app/bff/pb_data/data.db", "sqlite", "reminder-app-api"))
        self.assertEqual(staged.name, "data.db")
        self.assertEqual(staged.parent.name, "reminder-app-api")

    def test_two_stores_with_one_basename_do_not_collide(self):
        first = runner.staged_path(entry("/a/storefront.db", "sqlite", "storefront-app"))
        second = runner.staged_path(entry("/b/storefront.db", "sqlite", "other"))
        self.assertNotEqual(first, second)


class ResticArguments(unittest.TestCase):
    def test_one_snapshot_with_host_and_tag(self):
        args = runner.restic_backup_args(["/etc"], [], "staging.example", "fleet-backup")
        self.assertEqual(args[:2], ["backup", "--json"])
        self.assertIn("--host", args)
        self.assertEqual(args[args.index("--host") + 1], "staging.example")
        self.assertEqual(args[args.index("--tag") + 1], "fleet-backup")
        self.assertEqual(args[-1], "/etc")

    def test_excludes_are_passed_and_paths_stay_last(self):
        args = runner.restic_backup_args(["/srv/pb"], ["/srv/pb/data.db"], "h", "fleet-backup")
        self.assertEqual(args[args.index("--exclude") + 1], "/srv/pb/data.db")
        self.assertEqual(args[-1], "/srv/pb")

    def test_excludes_are_a_deduplicated_union(self):
        entries = [
            entry("/srv/pb", exclude=["/srv/pb/data.db", "/srv/pb/data.db-wal"]),
            entry("/srv/pb", exclude=["/srv/pb/data.db"]),
            entry("/etc"),
        ]
        self.assertEqual(runner.excludes_for(entries), ["/srv/pb/data.db", "/srv/pb/data.db-wal"])

    def test_stops_are_deduplicated_in_first_seen_order(self):
        entries = [
            entry("/zen/data", "quiesced", stop="docker:zen"),
            entry("/zen/images", "quiesced", stop="docker:zen"),
            entry("/affine", "archive", stop="compose:/srv/affine"),
        ]
        self.assertEqual(runner.stop_tokens(entries), ["docker:zen", "compose:/srv/affine"])

    def test_retention_is_a_stated_policy_scoped_to_this_target(self):
        scope = {"target": "dev.example.com",
                 "retention": {"keep_daily": 14, "keep_weekly": 8, "keep_monthly": 12}}
        args = runner.forget_args(scope)
        self.assertIn("--prune", args)
        self.assertEqual(args[args.index("--keep-daily") + 1], "14")
        self.assertEqual(args[args.index("--group-by") + 1], "host")
        # Without --host, a run on dev would apply retention to every host in the
        # shared repository, including the customer's snapshots.
        self.assertEqual(args[args.index("--host") + 1], "dev.example.com")


class Summary(unittest.TestCase):
    def test_takes_the_summary_line_only(self):
        stdout = "\n".join([
            json.dumps({"message_type": "status", "action": "scan"}),
            json.dumps({"message_type": "summary", "snapshot_id": "abc", "data_added": 42}),
        ])
        summary = runner.summary_of(stdout)
        self.assertEqual(summary["snapshot_id"], "abc")
        self.assertEqual(summary["data_added"], 42)

    def test_no_summary_is_empty(self):
        self.assertEqual(runner.summary_of('{"message_type": "status"}'), {})
        self.assertEqual(runner.summary_of("not json"), {})


class Credentials(unittest.TestCase):
    def write(self, text):
        handle = tempfile.NamedTemporaryFile("w", suffix=".credentials", delete=False)
        handle.write(text)
        handle.close()
        self.addCleanup(pathlib.Path(handle.name).unlink)
        return pathlib.Path(handle.name)

    def test_reads_two_lines_and_ignores_comments(self):
        path = self.write("# scoped to fleet-backups\n"
                          "AWS_ACCESS_KEY_ID=SCWACCESS\nAWS_SECRET_ACCESS_KEY=SECRET\n")
        values = runner.parse_credentials(path)
        self.assertEqual(values["AWS_ACCESS_KEY_ID"], "SCWACCESS")

    def test_missing_key_is_a_named_failure(self):
        path = self.write("AWS_ACCESS_KEY_ID=SCWACCESS\n")
        with self.assertRaises(SystemExit) as caught:
            runner.parse_credentials(path)
        self.assertIn("AWS_SECRET_ACCESS_KEY", str(caught.exception.code))

    def test_absent_file_names_the_runbook(self):
        with self.assertRaises(SystemExit) as caught:
            runner.parse_credentials(pathlib.Path("/nonexistent/credentials"))
        self.assertIn("backup-credentials.md", str(caught.exception.code))


class StatusMerge(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = pathlib.Path(self.directory.name) / "status.json"

    def test_failure_keeps_the_last_success(self):
        runner.write_status({"last_success": "2026-11-04T03:20:00+00:00", "result": "ok"}, self.path)
        runner.write_status({"last_attempt": "2026-11-05T03:20:00+00:00", "result": "failed"}, self.path)
        document = runner.read_status(self.path)
        self.assertEqual(document["result"], "failed")
        self.assertEqual(document["last_success"], "2026-11-04T03:20:00+00:00")

    def test_corrupt_status_file_reads_as_empty(self):
        self.path.write_text("{not json")
        self.assertEqual(runner.read_status(self.path), {})


class ScheduledStatus(unittest.TestCase):
    """The `scheduled` sub-object records the timer's own health, separately from
    the top-level result a manual run overwrites."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = pathlib.Path(self.directory.name) / "status.json"

    def test_success_records_ok_and_last_pass(self):
        runner.write_scheduled({
            "last_attempt": "2026-11-07T02:21:00+00:00",
            "last_result": "ok",
            "last_pass": "2026-11-07T02:22:00+00:00",
        }, self.path)
        scheduled = runner.read_status(self.path)["scheduled"]
        self.assertEqual(scheduled["last_result"], "ok")
        self.assertEqual(scheduled["last_pass"], "2026-11-07T02:22:00+00:00")

    def test_failure_preserves_a_previous_last_pass(self):
        runner.write_scheduled({
            "last_attempt": "2026-11-06T02:21:00+00:00",
            "last_result": "ok",
            "last_pass": "2026-11-06T02:22:00+00:00",
        }, self.path)
        runner.write_scheduled({
            "last_attempt": "2026-11-07T02:21:00+00:00",
            "last_result": "failed",
            "error": "restic backup failed",
        }, self.path)
        scheduled = runner.read_status(self.path)["scheduled"]
        self.assertEqual(scheduled["last_result"], "failed")
        # The good copy stays named, or a failed run would read as "never".
        self.assertEqual(scheduled["last_pass"], "2026-11-06T02:22:00+00:00")

    def test_a_manual_write_status_does_not_touch_scheduled(self):
        runner.write_status({"last_attempt": "x", "result": "failed"}, self.path)
        self.assertNotIn("scheduled", runner.read_status(self.path))


class ScheduledFlag(unittest.TestCase):
    """`--scheduled` threads through `main` so only the timer records health."""

    SCOPE = {
        "target": "test",
        "repository": {"url": "s3:https://example.test/bucket",
                       "password_file": "/etc/fleet-backup/password",
                       "credentials_file": "/etc/fleet-backup/credentials"},
        "retention": {"keep_daily": 14, "keep_weekly": 8, "keep_monthly": 12},
        "captures": [],
        "archive": [],
    }

    def thread(self, argv):
        captured = {}

        def fake_cmd_run(scope, env, *, archive, prune, dry_run, scheduled=False):
            captured["scheduled"] = scheduled
            return 0

        with mock.patch.object(runner, "load_scope", return_value=self.SCOPE), \
             mock.patch.object(runner, "cmd_run", side_effect=fake_cmd_run):
            code = runner.main(argv)
        self.assertEqual(code, 0)
        return captured

    def test_the_scheduled_flag_exists_and_threads_through(self):
        self.assertIs(self.thread(["run", "--scheduled", "--dry-run"])["scheduled"], True)

    def test_a_manual_run_is_not_scheduled(self):
        self.assertIs(self.thread(["run", "--dry-run"])["scheduled"], False)


class DryRun(unittest.TestCase):
    """The plan a human reviews before a run must name every capture and touch nothing."""

    def test_prints_captures_and_commands_without_side_effects(self):
        scope = {
            "target": "staging.example",
            "repository": {"url": "s3:https://example.test/bucket/fleet",
                           "password_file": "/etc/fleet-backup/password",
                           "credentials_file": "/etc/fleet-backup/credentials"},
            "retention": {"keep_daily": 14, "keep_weekly": 8, "keep_monthly": 12},
            "captures": [
                entry("/srv/storefront-app/db/storefront.db", "sqlite", "storefront-app"),
                entry("/etc", exclude=["/etc/mtab"]),
            ],
            "archive": [],
        }
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = runner.cmd_run(scope, {}, archive=False, prune=True, dry_run=True)
        printed = buffer.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("capture sqlite", printed)
        self.assertIn("capture files", printed)
        self.assertIn("restic backup", printed)
        self.assertIn("--exclude /etc/mtab", printed)
        self.assertIn("restic forget", printed)
        self.assertNotIn("stopping", printed)

    def test_empty_scope_is_a_no_op(self):
        scope = {"target": "dev.example.com", "captures": [], "archive": []}
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = runner.cmd_run(scope, {}, archive=False, prune=True, dry_run=True)
        self.assertEqual(code, 0)
        self.assertIn("nothing to capture", buffer.getvalue())


class RestoredSnapshot(unittest.TestCase):
    def test_reads_the_id_restic_reports(self):
        output = ("repository 1234abcd opened\n"
                  "restoring snapshot d0e1f2a3 of [/etc] at 2026-11-06 04:05:57 by root@host\n")
        self.assertEqual(runner.restored_snapshot_id(output), "d0e1f2a3")

    def test_absent_or_malformed_line_is_none(self):
        self.assertIsNone(runner.restored_snapshot_id(""))
        self.assertIsNone(runner.restored_snapshot_id("restoring snapshot not-a-hex of [...]"))


class DrillSelection(unittest.TestCase):
    def test_finds_the_customer_database(self):
        scope = {"captures": [
            entry("/var/web/files"),
            entry("/srv/storefront-app/db/storefront.db", "sqlite", "storefront-app"),
        ]}
        self.assertEqual(runner.drill_entry(scope)["path"], "/srv/storefront-app/db/storefront.db")

    def test_target_without_it_returns_none(self):
        scope = {"captures": [entry("/etc")]}
        self.assertIsNone(runner.drill_entry(scope))


class StatusBound(unittest.TestCase):
    """Drives a `cmd_*` with its status file bound to a temp path.

    `write_status`/`write_scheduled` capture `STATUS_FILE` as a default argument
    when the module loads, so a test cannot redirect them by patching the
    constant. It binds the path explicitly instead, exercising the real merge.
    """

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.data = pathlib.Path(self.directory.name) / "data"
        self.data.mkdir()
        self.status = pathlib.Path(self.directory.name) / "status.json"
        write_status = runner.write_status
        write_scheduled = runner.write_scheduled
        write_second_copy = runner.write_second_copy
        # `write_scheduled` calls `write_status(patch, path)` positionally, so the
        # stand-in forwards a caller path when given and falls back to self.status.
        for patcher in (
            mock.patch.object(runner, "write_status",
                              side_effect=lambda patch, *a, **k:
                              write_status(patch, *(a or (self.status,)), **k)),
            mock.patch.object(runner, "write_scheduled",
                              side_effect=lambda patch, *a, **k:
                              write_scheduled(patch, *(a or (self.status,)), **k)),
            mock.patch.object(runner, "write_second_copy",
                              side_effect=lambda patch, *a, **k:
                              write_second_copy(patch, *(a or (self.status,)), **k)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def scope(self, *stops):
        if stops:
            captures = [entry(str(self.data), "files", "d", stop=stop) for stop in stops]
        else:
            captures = [entry(str(self.data), "files", "d")]
        return {
            "target": "staging.example",
            "repository": {"url": "s3:https://example.test/bucket/fleet",
                           "password_file": "/etc/fleet-backup/password",
                           "credentials_file": "/etc/fleet-backup/credentials"},
            "retention": {"keep_daily": 14, "keep_weekly": 8, "keep_monthly": 12},
            "captures": captures,
            "archive": [],
        }


class QuiescedStop(StatusBound):
    """A quiesced capture must not copy data unless the writer actually stopped,
    and must restart every writer it did stop."""

    def test_a_failed_stop_copies_nothing_and_records_a_failure(self):
        scope = self.scope("docker:writer")
        with mock.patch.object(runner, "stop_unit",
                               side_effect=runner.fail("cannot stop docker:writer: denied")), \
             mock.patch.object(runner, "start_unit") as start, \
             mock.patch.object(runner, "run_restic") as backup, \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                runner.cmd_run(scope, {}, archive=False, prune=False, dry_run=False)
        # The path is not copied, and a writer that never stopped is not started.
        backup.assert_not_called()
        start.assert_not_called()
        document = runner.read_status(self.status)
        self.assertEqual(document["result"], "failed")
        self.assertIn("cannot stop", document["error"])

    def test_a_later_stop_failure_still_restarts_earlier_writers(self):
        scope = self.scope("docker:first", "docker:second")

        def stop(token):
            if token == "docker:second":
                raise runner.fail("cannot stop docker:second: denied")

        with mock.patch.object(runner, "stop_unit", side_effect=stop), \
             mock.patch.object(runner, "start_unit") as start, \
             mock.patch.object(runner, "run_restic") as backup, \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                runner.cmd_run(scope, {}, archive=False, prune=False, dry_run=False)
        backup.assert_not_called()
        # Exactly the writer that stopped is restarted, and only once.
        start.assert_called_once_with("docker:first")
        self.assertEqual(runner.read_status(self.status)["result"], "failed")

    def test_a_capture_failure_still_restarts_a_stopped_writer(self):
        scope = self.scope("docker:writer")
        router = restic_router(backup=completed(["backup"], 1, "", "boom"))
        with mock.patch.object(runner, "stop_unit"), \
             mock.patch.object(runner, "start_unit") as start, \
             mock.patch.object(runner, "run_restic", side_effect=router), \
             contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                runner.cmd_run(scope, {}, archive=False, prune=False, dry_run=False)
        start.assert_called_once_with("docker:writer")
        self.assertEqual(runner.read_status(self.status)["result"], "failed")


class RetentionExceptions(StatusBound):
    """A retention that times out or never launches cannot leave the run "ok"."""

    def test_retention_timeout_keeps_the_capture_but_not_the_success(self):
        scope = self.scope()
        router = restic_router(backup=backup_ok(),
                               forget=subprocess.TimeoutExpired("restic forget", 3600))
        with mock.patch.object(runner, "run_restic", side_effect=router), \
             contextlib.redirect_stderr(io.StringIO()):
            code = runner.cmd_run(scope, {}, archive=False, prune=True, dry_run=False, scheduled=True)
        document = runner.read_status(self.status)
        self.assertEqual(code, 1)
        self.assertEqual(document["result"], "retention_failed")
        # The capture succeeded: its timestamp and snapshot id survive the merge.
        self.assertIsNotNone(document.get("last_success"))
        self.assertEqual(document.get("snapshot_id"), "abc12345")
        self.assertIn("timed out", document["error"].lower())
        # The scheduled run is not successful, though its last pass stays named.
        self.assertEqual(document["scheduled"]["last_result"], "retention_failed")
        self.assertIsNotNone(document["scheduled"].get("last_pass"))

    def test_retention_launch_error_is_a_retention_failure(self):
        scope = self.scope()
        router = restic_router(backup=backup_ok(), forget=FileNotFoundError("restic not found"))
        with mock.patch.object(runner, "run_restic", side_effect=router), \
             contextlib.redirect_stderr(io.StringIO()):
            code = runner.cmd_run(scope, {}, archive=False, prune=True, dry_run=False)
        document = runner.read_status(self.status)
        self.assertEqual(code, 1)
        self.assertEqual(document["result"], "retention_failed")
        self.assertIn("restic not found", document["error"])


class CheckExceptions(StatusBound):
    """A check that times out or never launches is recorded as a failed check."""

    def test_check_timeout_is_recorded(self):
        with mock.patch.object(runner, "run_restic",
                               side_effect=subprocess.TimeoutExpired("restic check", 7200)), \
             contextlib.redirect_stderr(io.StringIO()):
            code = runner.cmd_check({}, {})
        self.assertEqual(code, 1)
        check = runner.read_status(self.status)["check"]
        self.assertEqual(check["last_result"], "failed")
        self.assertIn("timed out", check["error"].lower())

    def test_check_launch_error_is_recorded(self):
        with mock.patch.object(runner, "run_restic",
                               side_effect=FileNotFoundError("restic not found")), \
             contextlib.redirect_stderr(io.StringIO()):
            code = runner.cmd_check({}, {})
        self.assertEqual(code, 1)
        check = runner.read_status(self.status)["check"]
        self.assertEqual(check["last_result"], "failed")
        self.assertIn("restic not found", check["error"])


class MirrorExceptions(StatusBound):
    """A mirror command failure is recorded as a mirror failure, not a capture."""

    def test_mirror_timeout_is_recorded(self):
        scope = self.scope()
        with mock.patch.object(runner, "MIRROR_DIR", pathlib.Path(self.directory.name) / "mirror"), \
             mock.patch.object(runner.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("restic copy", 7200)):
            with self.assertRaises(SystemExit):
                runner.cmd_mirror(scope, {"RESTIC_PASSWORD_FILE": "/etc/fleet-backup/password"})
        mirror = runner.read_status(self.status)["mirror"]
        self.assertEqual(mirror["last_result"], "failed")
        self.assertIn("timed out", mirror["error"].lower())

    def test_mirror_launch_error_is_recorded(self):
        scope = self.scope()
        with mock.patch.object(runner, "MIRROR_DIR", pathlib.Path(self.directory.name) / "mirror"), \
             mock.patch.object(runner.subprocess, "run",
                               side_effect=FileNotFoundError("restic not found")):
            with self.assertRaises(SystemExit):
                runner.cmd_mirror(scope, {"RESTIC_PASSWORD_FILE": "/etc/fleet-backup/password"})
        mirror = runner.read_status(self.status)["mirror"]
        self.assertEqual(mirror["last_result"], "failed")
        self.assertIn("restic not found", mirror["error"])


class SecondCopy(StatusBound):
    """The durable copy verb: copy, then prune, recorded under `second_copy`."""

    def copy_scope(self):
        scope = self.scope()
        scope["second_copy"] = {"repository": str(self.data / "restic")}
        return scope

    def test_the_environment_reads_the_fleet_key_and_writes_to_the_local_directory(self):
        scope = self.copy_scope()
        with mock.patch.object(
            runner, "parse_credentials",
            return_value={"AWS_ACCESS_KEY_ID": "K", "AWS_SECRET_ACCESS_KEY": "S"},
        ) as parse:
            env = runner.second_copy_env(scope)

        # The holder holds the fleet's one key, so the copy reads the same file
        # every capture does — no second credential file exists.
        self.assertEqual(
            runner.CREDENTIALS_FILE, pathlib.Path("/etc/fleet-backup/credentials")
        )
        parse.assert_called_once_with()
        self.assertEqual(env["RESTIC_REPOSITORY"], str(self.data / "restic"))
        self.assertEqual(env["RESTIC_PASSWORD_FILE"], "/etc/fleet-backup/password")
        self.assertEqual(env["AWS_ACCESS_KEY_ID"], "K")

    def router(self, *, existing=True, copy_returncode=0, forget_returncode=0,
               check_returncode=0, snapshots=()):
        """A stand-in for `subprocess.run`, dispatching on the restic verb."""
        state = {"repository": existing}
        calls = []

        def run(args, **_kwargs):
            calls.append(args)
            if "copy" in args:
                return completed(args, copy_returncode, "",
                                 "" if copy_returncode == 0 else "copy failed")
            if "forget" in args:
                return completed(args, forget_returncode, "",
                                 "" if forget_returncode == 0 else "prune failed")
            if "check" in args:
                return completed(args, check_returncode, "",
                                 "" if check_returncode == 0 else "pack is corrupt")
            if "snapshots" in args:
                if not state["repository"]:
                    return completed(args, 1, "", "repository does not exist")
                return completed(
                    args, 0, json.dumps([{"short_id": str(n)} for n in snapshots])
                )
            if "init" in args:
                state["repository"] = True
                return completed(args, 0)
            raise AssertionError(f"unexpected call: {args}")

        return run, calls

    def test_a_run_copies_then_prunes_and_records_its_own_health(self):
        router, calls = self.router(snapshots=(1, 2))
        with mock.patch.object(runner.subprocess, "run", side_effect=router), \
             contextlib.redirect_stdout(io.StringIO()):
            code = runner.cmd_second_copy(self.copy_scope(), {})

        self.assertEqual(code, 0)
        record = runner.read_status(self.status)["second_copy"]
        self.assertEqual(record["last_result"], "ok")
        self.assertIsNotNone(record["last_pass"])
        self.assertEqual(record["snapshots"], 2)
        self.assertIsNotNone(record["checked_at"])
        self.assertIsNone(record["error"])

        copied = next(call for call in calls if "copy" in call)
        self.assertEqual(
            copied[copied.index("--from-repo") + 1],
            self.scope()["repository"]["url"],
        )
        # The copy holds every target's snapshots, so the policy is the fleet's:
        # no `--host`, and the pre-retirement tag is kept out of retention.
        forgotten = next(call for call in calls if "forget" in call)
        self.assertNotIn("--host", forgotten)
        self.assertEqual(
            forgotten[forgotten.index("--keep-tag") + 1], runner.PRE_RETIREMENT_TAG
        )
        # The copy is checked, not assumed: a sample of its packs is read back.
        checked = next(call for call in calls if "check" in call)
        self.assertIn(runner.CHECK_SUBSET, checked)

    def test_a_failed_check_is_recorded_and_keeps_the_last_pass(self):
        runner.write_second_copy({"last_attempt": "t1", "last_result": "ok",
                                  "last_pass": "t1", "snapshots": 9}, self.status)
        router, _ = self.router(check_returncode=1)
        with mock.patch.object(runner.subprocess, "run", side_effect=router), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                runner.cmd_second_copy(self.copy_scope(), {})

        record = runner.read_status(self.status)["second_copy"]
        self.assertEqual(record["last_result"], "failed")
        self.assertIn("check failed", record["error"])
        # The snapshots are still there; only the run is a failure.
        self.assertEqual(record["last_pass"], "t1")

    def test_an_absent_local_repository_is_initialised_first(self):
        router, calls = self.router(existing=False, snapshots=(1,))
        with mock.patch.object(runner.subprocess, "run", side_effect=router), \
             contextlib.redirect_stdout(io.StringIO()):
            code = runner.cmd_second_copy(self.copy_scope(), {})

        self.assertEqual(code, 0)
        self.assertTrue(any("init" in call for call in calls))
        self.assertEqual(runner.read_status(self.status)["second_copy"]["snapshots"], 1)

    def test_a_failed_copy_is_recorded_and_keeps_the_last_pass(self):
        runner.write_second_copy({"last_attempt": "t1", "last_result": "ok",
                                  "last_pass": "t1", "snapshots": 9}, self.status)
        router, _calls = self.router(copy_returncode=1)
        with mock.patch.object(runner.subprocess, "run", side_effect=router), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                runner.cmd_second_copy(self.copy_scope(), {})

        record = runner.read_status(self.status)["second_copy"]
        self.assertEqual(record["last_result"], "failed")
        self.assertIn("copy failed", record["error"])
        # A failure in this run must not read as "the copy has never run".
        self.assertEqual(record["last_pass"], "t1")
        self.assertEqual(record["snapshots"], 9)

    def test_a_failed_prune_is_a_failed_run_and_keeps_the_count_it_measured(self):
        runner.write_second_copy({"last_attempt": "t1", "last_result": "ok",
                                  "last_pass": "t1", "snapshots": 9}, self.status)
        router, _calls = self.router(forget_returncode=1, snapshots=(1, 2, 3))
        with mock.patch.object(runner.subprocess, "run", side_effect=router), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                runner.cmd_second_copy(self.copy_scope(), {})

        record = runner.read_status(self.status)["second_copy"]
        self.assertEqual(record["last_result"], "failed")
        self.assertIn("retention failed", record["error"])
        # The copy itself landed, so the count is the fresh one, not the stale one.
        self.assertEqual(record["snapshots"], 3)
        self.assertEqual(record["last_pass"], "t1")

    def test_a_timeout_is_a_copy_failure_not_a_silent_one(self):
        with mock.patch.object(runner.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("restic copy", 7200)), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                runner.cmd_second_copy(self.copy_scope(), {})

        record = runner.read_status(self.status)["second_copy"]
        self.assertEqual(record["last_result"], "failed")
        self.assertIn("timed out", record["error"].lower())


class SecondCopyDispatch(unittest.TestCase):
    """`main` hands the copy verb to its own environment and stops there."""

    SCOPE = {
        "target": "test",
        "repository": {"url": "s3:https://example.test/bucket/fleet",
                       "password_file": "/etc/fleet-backup/password",
                       "credentials_file": "/etc/fleet-backup/credentials"},
        "retention": {"keep_daily": 14, "keep_weekly": 8, "keep_monthly": 12},
        "captures": [],
        "archive": [],
        "second_copy": {"repository": "/srv/timemachine/fleet/restic"},
    }

    def test_the_copy_verb_is_dispatched_before_the_capture_path(self):
        with mock.patch.object(runner, "load_scope", return_value=self.SCOPE), \
             mock.patch.object(runner, "second_copy_env", return_value={}) as env, \
             mock.patch.object(runner, "cmd_second_copy", return_value=0) as copy, \
             mock.patch.object(runner, "restic_env") as capture_env:
            code = runner.main(["second-copy"])

        self.assertEqual(code, 0)
        capture_env.assert_not_called()
        env.assert_called_once_with(self.SCOPE)
        copy.assert_called_once_with(self.SCOPE, {})


if __name__ == "__main__":
    unittest.main()
