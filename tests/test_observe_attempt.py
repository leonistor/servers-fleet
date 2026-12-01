"""Tests for what an observation records about itself.

What is being tested is the difference between "the target changed" and "we could not look
at it": a failed attempt is written beside the last good body, never over it, and a
document from a newer writer is refused rather than overwritten. Every test supplies its
own collector and its own directory, so nothing here reaches a host.
"""

import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import observe

TARGET = "dev.example.com"

BODY = {
    "target": TARGET,
    "collected_at": "2026-11-14T10:00:00+00:00",
    "os": "Debian GNU/Linux 13 (trixie)",
    "kernel": "6.12.116",
    "listeners": [],
    "served_hosts": [],
    "upgradable": [],
}


def run(directory: pathlib.Path, document: dict, error: str | None) -> int:
    """Run the observer with a stub collector against one target."""
    return observe.main(
        ["observe.py", TARGET],
        collect_target=lambda name, target: (dict(document), error),
        snapshot_dir=directory,
    )


class Success(unittest.TestCase):
    def test_a_successful_collection_stamps_the_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            self.assertEqual(run(directory, BODY, None), 0)
            document = json.loads((directory / f"{TARGET}.json").read_text())

        self.assertEqual(document["schema_version"], observe.SCHEMA_VERSION)
        self.assertEqual(document["collected_at"], BODY["collected_at"])
        self.assertTrue(document["last_attempt"]["ok"])
        self.assertIsNone(document["last_attempt"]["error"])

    def test_two_collections_of_one_body_differ_only_in_the_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            run(directory, BODY, None)
            first = json.loads((directory / f"{TARGET}.json").read_text())
            run(directory, BODY, None)
            second = json.loads((directory / f"{TARGET}.json").read_text())

        first.pop("last_attempt")
        second.pop("last_attempt")
        self.assertEqual(first, second)


class Failure(unittest.TestCase):
    def seed(self, directory: pathlib.Path, extra: dict | None = None) -> pathlib.Path:
        path = directory / f"{TARGET}.json"
        path.write_text(json.dumps({**BODY, "schema_version": 1,
                                    "last_attempt": {"at": BODY["collected_at"],
                                                     "ok": True, "error": None},
                                    **(extra or {})}, indent=2))
        return path

    def test_a_failed_attempt_keeps_the_last_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            self.seed(directory)
            status = run(directory, {}, "ssh: connect to host dev port 22: timed out")
            document = json.loads((directory / f"{TARGET}.json").read_text())

        self.assertEqual(status, 1)
        self.assertEqual(document["collected_at"], BODY["collected_at"])
        self.assertEqual(document["os"], BODY["os"])
        self.assertEqual(document["listeners"], BODY["listeners"])
        self.assertFalse(document["last_attempt"]["ok"])
        self.assertIn("timed out", document["last_attempt"]["error"])

    def test_a_first_failure_writes_no_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            status = run(directory, {}, "ssh: no route to host")
            document = json.loads((directory / f"{TARGET}.json").read_text())

        self.assertEqual(status, 1)
        self.assertIsNone(document["collected_at"])
        self.assertNotIn("os", document)
        self.assertNotIn("listeners", document)
        self.assertFalse(document["last_attempt"]["ok"])

    def test_a_target_that_answers_without_an_os_is_not_a_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            status = run(directory, {"target": TARGET, "os": ""}, None)
            document = json.loads((directory / f"{TARGET}.json").read_text())

        self.assertEqual(status, 1)
        self.assertIn("no OS", document["last_attempt"]["error"])

    def test_an_older_document_is_upgraded_on_the_next_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            path = directory / f"{TARGET}.json"
            path.write_text(json.dumps(BODY, indent=2))
            run(directory, {}, "ssh: timed out")
            document = json.loads(path.read_text())

        self.assertEqual(document["schema_version"], observe.SCHEMA_VERSION)
        self.assertEqual(document["os"], BODY["os"])


class VersionRefusal(unittest.TestCase):
    def test_a_newer_document_is_refused_and_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            path = directory / f"{TARGET}.json"
            newer = json.dumps({**BODY, "schema_version": 99})
            path.write_text(newer)

            with mock.patch("sys.stderr"):
                status = run(directory, BODY, None)

            self.assertEqual(status, 1)
            self.assertEqual(path.read_text(), newer)


class TransportFailures(unittest.TestCase):
    def completed(self, returncode: int, stderr: str = "") -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(args=[], returncode=returncode,
                                           stdout="", stderr=stderr)

    def test_ssh_exit_255_is_a_transport_failure(self):
        observe._reset_attempt()
        with mock.patch.object(observe.subprocess, "run",
                               return_value=self.completed(255, "ssh: connect timed out")):
            self.assertEqual(observe.ssh(TARGET, "true"), "")
        self.assertIn("timed out", observe._attempt_error)

    def test_a_command_that_exits_one_is_an_answer_not_a_failure(self):
        observe._reset_attempt()
        with mock.patch.object(observe.subprocess, "run", return_value=self.completed(1)):
            self.assertEqual(observe.ssh(TARGET, "test -f /nope"), "")
        self.assertIsNone(observe._attempt_error)

    def test_a_timeout_is_recorded(self):
        observe._reset_attempt()
        with mock.patch.object(observe.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(cmd="ssh", timeout=40)):
            observe.ssh(TARGET, "true")
        self.assertIn("timed out", observe._attempt_error)


if __name__ == "__main__":
    unittest.main()