"""Runner tests for `git-mirror`: the plan, checked without a host or a network.

The runner runs on the git server, so it is loaded by path. Everything here is
pure: the command it would run, the environment it would use, and the exit
status from a fabricated result. No clone, no token and no systemd.
"""

import contextlib
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest

RUNNER = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "scripts" / "git_mirror.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("git_mirror", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_runner()

ORIGIN = "https://github.com/leonistor/storefront-app.git"


class CommandPlan(unittest.TestCase):
    def test_the_pushed_copy_is_skipped(self):
        self.assertIsNone(runner.command({"name": "targets", "origin": None}, pathlib.Path("/srv/git")))

    def test_a_missing_mirror_is_cloned(self):
        with tempfile.TemporaryDirectory() as home:
            command = runner.command({"name": "storefront-app", "origin": ORIGIN}, pathlib.Path(home))
            self.assertEqual(command[:3], ["git", "clone", "--mirror"])
            self.assertEqual(command[3], ORIGIN)

    def test_an_existing_mirror_is_updated(self):
        with tempfile.TemporaryDirectory() as home:
            (pathlib.Path(home) / "storefront-app.git").mkdir()
            command = runner.command({"name": "storefront-app", "origin": ORIGIN}, pathlib.Path(home))
            self.assertEqual(command[:2], ["git", "-C"])
            self.assertEqual(command[-3:], ["remote", "update", "--prune"])

    def test_the_plan_skips_the_pushed_copy(self):
        with tempfile.TemporaryDirectory() as home:
            planned = runner.mirrors(
                [{"name": "targets", "origin": None}, {"name": "x", "origin": ORIGIN}],
                pathlib.Path(home),
            )
            self.assertEqual([entry["name"] for entry in planned], ["x"])


class Environment(unittest.TestCase):
    def test_a_private_mirror_uses_the_askpass(self):
        env = runner.git_env(True)
        self.assertEqual(env["GIT_ASKPASS"], runner.ASKPASS)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")

    def test_a_public_mirror_never_prompts_or_carries_the_askpass(self):
        env = runner.git_env(False)
        self.assertNotIn("GIT_ASKPASS", env)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")


class ExitStatus(unittest.TestCase):
    class Result:
        def __init__(self, returncode=0, stderr=""):
            self.returncode = returncode
            self.stderr = stderr

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.status = pathlib.Path(self.directory.name) / "status.json"

    def test_a_successful_plan_is_zero(self):
        planned = [{"name": "x", "command": ["true"], "private": False}]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                runner.run(planned, runner=lambda *a, **k: self.Result(), status=self.status),
                0,
            )

    def test_one_failure_is_nonzero_and_names_the_repository(self):
        planned = [
            {"name": "good", "command": ["true"], "private": False},
            {"name": "bad", "command": ["false"], "private": True},
        ]
        out, err = io.StringIO(), io.StringIO()

        def fake(command, **kwargs):
            return self.Result(0) if command[0] == "true" else self.Result(1, "fatal: denied")

        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = runner.run(planned, runner=fake, status=self.status)
        self.assertEqual(code, 1)
        self.assertIn("bad: FAILED", err.getvalue())
        self.assertIn("good: ok", out.getvalue())


class TheRecord(unittest.TestCase):
    """The run's outcome is what makes it observed; an exit status is not enough.

    `fleet-git-mirror.service` is a oneshot whose only other output is a journal
    nothing on this fleet reads, so these pin the file that drift actually sees.
    """

    class Result:
        def __init__(self, returncode=0, stderr=""):
            self.returncode = returncode
            self.stderr = stderr

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.status = pathlib.Path(directory.name) / "status.json"

    def _run(self, results, skipped=(), target="staging.example"):
        planned = [
            {"name": name, "command": [name], "private": False} for name in results
        ]

        def fake(command, **kwargs):
            return results[command[0]]

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = runner.run(
                planned, runner=fake, status=self.status, target=target, skipped=skipped
            )
        return code, json.loads(self.status.read_text())

    def test_a_successful_run_names_every_repository_and_moves_the_success(self):
        code, record = self._run(
            {"a": self.Result(0), "b": self.Result(0)}, skipped=("targets",)
        )
        self.assertEqual(code, 0)
        self.assertEqual(record["result"], "ok")
        self.assertIsNone(record["error"])
        self.assertEqual(record["target"], "staging.example")
        self.assertEqual(record["repos"], {"a": "ok", "b": "ok", "targets": "skipped"})
        self.assertEqual(record["counts"], {"ok": 2, "failed": 0, "skipped": 1})
        self.assertEqual(record["last_success"], record["last_attempt"])
        self.assertEqual(record["scheduled"]["last_result"], "ok")

    def test_a_failed_run_keeps_the_previous_success(self):
        _, first = self._run({"a": self.Result(0)})
        earlier = first["last_success"]
        self.assertIsNotNone(earlier)

        code, record = self._run({"a": self.Result(0), "b": self.Result(1, "fatal: denied")})
        self.assertEqual(code, 1)
        self.assertEqual(record["result"], "failed")
        self.assertEqual(record["repos"]["b"], "failed")
        self.assertEqual(record["repos"]["a"], "ok")
        self.assertEqual(record["last_success"], earlier)
        self.assertEqual(record["scheduled"]["last_result"], "failed")
        self.assertNotIn("last_pass", record["scheduled"])

    def test_a_partial_mirror_does_not_describe_itself_as_current(self):
        """A stale mirror must not carry a fresh success — that is the whole risk."""
        _, record = self._run({"a": self.Result(1, "fatal: denied")})
        self.assertEqual(record["result"], "failed")
        self.assertNotIn("last_success", record)

    def test_the_record_carries_no_credential_from_stderr(self):
        code, record = self._run(
            {"private-repo": self.Result(1, "fatal: https://x-access-token:ghp_SECRET@github.com/o/r")}
        )
        self.assertEqual(code, 1)
        self.assertEqual(record["error"], "private-repo: exit 1")
        self.assertNotIn("ghp_SECRET", self.status.read_text())
        self.assertNotIn("x-access-token", self.status.read_text())


if __name__ == "__main__":
    unittest.main()
