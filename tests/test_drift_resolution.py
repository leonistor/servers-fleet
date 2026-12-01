"""Tests for an absence being reported as one.

What is being tested: a target nobody could look at gets one finding and no invented
categories; a target lost after being seen keeps its categories *and* says it is
unreachable; every category the reporter can emit has a resolution, and the table cannot
silently fall behind the code; a snapshot from a newer writer is refused, not rendered.
"""

import ast
import io
import json
import pathlib
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from unittest import mock

import console_data
import console_server
import drift
import surface

TARGET = "dev.example.com"
DECLARED_HOSTS = [r["host"] for r in surface.ROUTES if r["target"] == TARGET]


def body(**overrides) -> dict:
    document = {
        "target": TARGET,
        "collected_at": "2026-11-14T10:00:00+00:00",
        "served_hosts": DECLARED_HOSTS,
        "listeners": [],
        "sshd": {"source": "unavailable"},
        "firewall": {"backend": "none"},
        "upgradable": [],
        "units": {},
        "env_files": {},
        "security": {"present": False},
        "git_mirror": {"present": False},
        "etckeeper": {"present": False},
        "backup": {"present": True, "last_success": "2026-11-14T03:00:00+00:00",
                   "result": "ok"},
    }
    document.update(overrides)
    return document


def categories(findings) -> list[str]:
    return [finding["category"] for finding in findings]


class Unreachable(unittest.TestCase):
    def test_a_target_never_seen_yields_exactly_one_finding(self):
        snapshot = {
            "target": TARGET,
            "collected_at": None,
            "last_attempt": {"at": "2026-11-15T09:00:00+00:00", "ok": False,
                             "error": "ssh: connect timed out"},
        }
        findings = drift.compare(snapshot)

        self.assertEqual(categories(findings), ["unreachable"])
        self.assertIn("connect timed out", findings[0]["detail"])
        self.assertIn("never", findings[0]["detail"])

    def test_a_target_seen_then_lost_keeps_its_categories(self):
        snapshot = body(
            last_attempt={"at": "2026-11-15T09:00:00+00:00", "ok": False,
                          "error": "ssh: no route to host"},
        )
        findings = drift.compare(snapshot)

        self.assertIn("unreachable", categories(findings))
        self.assertGreater(len(findings), 1)
        unreachable = next(f for f in findings if f["category"] == "unreachable")
        self.assertIn("2026-11-14T10:00:00+00:00", unreachable["detail"])

    def test_a_successful_attempt_is_not_a_finding(self):
        findings = drift.compare(body(last_attempt={"at": "x", "ok": True, "error": None}))
        self.assertNotIn("unreachable", categories(findings))


class Resolutions(unittest.TestCase):
    def test_every_category_the_code_emits_has_a_resolution(self):
        tree = ast.parse((pathlib.Path(drift.__file__)).read_text())
        emitted = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_finding":
                first = node.args[0] if node.args else None
                if isinstance(first, ast.Constant):
                    emitted.add(first.value)
        self.assertTrue(emitted, "no categories found — the scan is wrong")
        self.assertEqual(sorted(emitted - set(drift.RESOLUTIONS)), [])

    def test_a_resolution_names_a_file_or_a_verb(self):
        verbs = ("surface.py", "deploy/", "observe.py", "ssh", "BACKUP")
        for category, text in drift.RESOLUTIONS.items():
            with self.subTest(category=category):
                self.assertTrue(any(verb in text for verb in verbs), text)

    def test_every_finding_carries_its_resolution(self):
        findings = drift.compare(body(collected_at="2020-01-01T00:00:00+00:00"))
        self.assertTrue(findings)
        for finding in findings:
            self.assertEqual(finding["resolution"], drift.RESOLUTIONS[finding["category"]])

    def test_an_unknown_category_is_a_defect_not_a_silence(self):
        with self.assertRaises(drift.UnknownCategory):
            drift._finding("invented", TARGET, "detail")

    def test_the_cli_prints_the_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / f"{TARGET}.json").write_text(json.dumps(body()))
            output = io.StringIO()
            with mock.patch.object(drift, "SNAPSHOT_DIR", directory), \
                 mock.patch.object(drift, "compare", return_value=[drift._finding(
                     "stale", TARGET, "snapshot is 9 days old (limit 7)")]), \
                 redirect_stdout(output):
                status = drift.main()

        printed = output.getvalue()
        self.assertEqual(status, 1)
        self.assertIn("→", printed)
        self.assertIn(drift.RESOLUTIONS["stale"], printed)


class Subjects(unittest.TestCase):
    """A finding names the thing it is about, so the feed can tell findings apart.

    The subject is what a refresh keys on: two findings of one category on one
    target must not collapse into one, and a finding must keep its subject while
    only its age moves.
    """

    def test_two_missing_hosts_on_one_target_have_different_subjects(self):
        findings = drift.compare(body(served_hosts=[]))
        missing = [f for f in findings if f["category"] == "missing"]
        self.assertGreater(len(missing), 1, "the fixture declares only one host")
        subjects = [finding["subject"] for finding in missing]
        self.assertEqual(len(set(subjects)), len(subjects), subjects)
        for finding in missing:
            self.assertIn(finding["subject"], finding["detail"])

    def test_two_stale_records_on_one_target_have_different_subjects(self):
        # A stale snapshot and an overdue repository check are both `stale` on one
        # target; without distinct subjects the feed would see one finding.
        snapshot = body(
            collected_at="2026-11-01T00:00:00+00:00",
            backup={"present": True, "result": "ok",
                    "last_success": "2026-11-01T00:00:00+00:00",
                    "check": {"last_result": "ok", "last_pass": "2026-09-01T00:00:00+00:00"}},
        )
        findings = drift.compare(
            snapshot, now=datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
        )
        stale = [f for f in findings if f["category"] == "stale"]
        self.assertGreater(len(stale), 1, "the fixture produced only one stale finding")
        subjects = [finding["subject"] for finding in stale]
        self.assertEqual(len(set(subjects)), len(subjects), subjects)

    def test_the_same_finding_reported_twice_with_a_changed_age_keeps_its_subject(self):
        now = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
        older = drift.compare(body(collected_at="2026-11-01T00:00:00+00:00"), now=now)
        newer = drift.compare(body(collected_at="2026-11-05T00:00:00+00:00"), now=now)
        first = next(f for f in older if f["detail"].startswith("snapshot is"))
        second = next(f for f in newer if f["detail"].startswith("snapshot is"))

        self.assertNotEqual(first["detail"], second["detail"])
        self.assertEqual(first["subject"], second["subject"])

    def test_every_finding_carries_a_subject_and_a_resolution(self):
        findings = drift.compare(body(collected_at="2020-01-01T00:00:00+00:00"))
        self.assertTrue(findings)
        for finding in findings:
            self.assertTrue(finding["subject"], finding)
            self.assertEqual(finding["resolution"], drift.RESOLUTIONS[finding["category"]])


class Versions(unittest.TestCase):
    def test_a_newer_snapshot_is_refused_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / f"{TARGET}.json"
            path.write_text(json.dumps(body(schema_version=99)))
            with self.assertRaises(drift.UnknownSnapshotVersion) as caught:
                drift.load_snapshot(path)
        self.assertIn("99", str(caught.exception))

    def test_an_unversioned_snapshot_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / f"{TARGET}.json"
            path.write_text(json.dumps(body()))
            self.assertEqual(drift.load_snapshot(path)["target"], TARGET)

    def test_drift_refuses_to_answer_when_a_snapshot_is_unreadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / f"{TARGET}.json").write_text(json.dumps(body(schema_version=99)))
            with mock.patch.object(drift, "SNAPSHOT_DIR", directory), \
                 mock.patch("sys.stderr"):
                self.assertEqual(drift.main(), 2)

    def test_the_console_marks_an_unreadable_snapshot_instead_of_reading_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / f"{TARGET}.json").write_text(json.dumps(body(schema_version=99)))
            snapshots = console_server.read_snapshots(directory)

        self.assertTrue(snapshots[TARGET]["unreadable"])
        self.assertIn("99", snapshots[TARGET]["error"])
        self.assertNotIn("listeners", snapshots[TARGET])


class Console(unittest.TestCase):
    def test_freshness_carries_the_attempt_and_the_unreachable_flag(self):
        snapshot = body(last_attempt={"at": "2026-11-15T09:00:00+00:00", "ok": False,
                                      "error": "ssh: timed out"})
        payload = console_data.freshness(snapshots={TARGET: snapshot})
        entry = payload["sources"]["snapshots"]["targets"][TARGET]

        self.assertEqual(entry["last_attempt"], snapshot["last_attempt"])
        self.assertTrue(entry["unreachable"])
        self.assertFalse(entry["unreadable"])

    def test_comparisons_skip_an_unreadable_document(self):
        payload = console_data.comparisons(
            snapshots={TARGET: {"target": TARGET, "unreadable": True, "error": "newer"}}
        )
        self.assertEqual(payload, {})


if __name__ == "__main__":
    unittest.main()