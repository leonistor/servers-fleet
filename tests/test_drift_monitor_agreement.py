"""One table of fabricated backup records through both readers of the rule.

`drift.backup_findings` (the auditor the operator runs) and
`fleet_monitor.backup_decision` (the pusher on each target) implement the same
staleness rule. The thresholds travel by render — `deploy/monitor_pusher.py`
imports drift's constants into the target's `scope.json` — but the logic is
written twice, because the pusher runs where `drift` is not installed.

This test drives one table of records through both and asserts the verdicts
agree: drift reports findings exactly when the pusher pushes a failure.

Two divergences are intentional and are asserted as such rather than "fixed":

- an absent `scheduled` sub-object: a committed snapshot may predate the
  feature, so drift stays silent, while the pusher runs on the target and reads
  absence as "never recorded a success" (`close-fleet-safety-gaps` kept this
  distinction deliberately);
- the absent status file's wording differs, though the verdict agrees.

The mid-run row is the one that once disagreed for real: drift suppressed the
scheduled, check, drill and mirror findings while a capture was in progress,
the pusher kept evaluating them. Drift now matches the pusher, and this table
is what keeps them from drifting apart again.

The durable-copy holder is the other shape both readers must agree on: it
carries no captures by design, so on it the copy's freshness stands in for
capture health on both sides (`DurableCopyAgreement`).
"""

import importlib.util
import pathlib
import unittest
from datetime import datetime, timedelta, timezone

import drift

RUNNER_PATH = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "scripts" / "fleet_monitor.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("fleet_monitor", RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_runner()

# The same numbers the deploy file renders into the pusher's scope.json.
THRESHOLDS = {
    "backup_hours": drift.DEFAULT_MAX_BACKUP_AGE_HOURS,
    "check_days": drift.DEFAULT_MAX_CHECK_AGE_DAYS,
    "drill_days": drift.DEFAULT_MAX_DRILL_AGE_DAYS,
    "mirror_hours": drift.DEFAULT_MAX_MIRROR_AGE_HOURS,
    "second_copy_hours": drift.DEFAULT_MAX_SECOND_COPY_AGE_HOURS,
}

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)
TARGET = "staging.example"
COPY_TARGET = "vault.example"


def at(**delta):
    """An ISO timestamp `delta` away from NOW, the shape status.json carries."""
    return (NOW - timedelta(**delta)).isoformat(timespec="seconds")


def healthy(**overrides):
    record = {
        "target": TARGET,
        "last_attempt": at(hours=10),
        "last_success": at(hours=10),
        "result": "ok",
        "scheduled": {
            "last_attempt": at(hours=10),
            "last_result": "ok",
            "last_pass": at(hours=10),
        },
        "check": {"last_result": "ok", "last_pass": at(days=1)},
        "drill": {"last_result": "ok", "last_pass": at(days=2)},
    }
    record.update(overrides)
    return record


def copy_status(**second_copy):
    """The holder's status file: no captures by design, only the copy's record."""
    return {"target": COPY_TARGET, "second_copy": second_copy}


def drift_side(status, is_mirror=False, is_durable_copy=False, target=TARGET):
    """The auditor's answer: findings for the record, as `compare` would call it."""
    snapshot = {"backup": ({**status, "present": True} if status else {"present": False})}
    return drift.backup_findings(
        snapshot, target, NOW, THRESHOLDS["backup_hours"],
        max_drill_age_days=THRESHOLDS["drill_days"],
        is_mirror=is_mirror,
        max_mirror_age_hours=THRESHOLDS["mirror_hours"],
        is_durable_copy=is_durable_copy,
        max_second_copy_age_hours=THRESHOLDS["second_copy_hours"],
    )


def pusher_side(status, is_mirror=False, is_durable_copy=False):
    """The pusher's answer: `(success, reason)` for the same record."""
    return runner.backup_decision(
        status, THRESHOLDS, NOW, is_mirror=is_mirror, is_durable_copy=is_durable_copy,
    )


class Agreement(unittest.TestCase):
    """For every ordinary record, a finding on one side is a failure on the other."""

    def assert_agree(self, status, is_mirror=False, is_durable_copy=False, target=TARGET):
        findings = drift_side(status, is_mirror, is_durable_copy, target)
        success, reason = pusher_side(status, is_mirror, is_durable_copy)
        self.assertEqual(
            bool(findings), not success,
            f"drift says {len(findings)} findings while the pusher says "
            f"{'ok' if success else 'FAILED'}: {reason}",
        )
        return findings, success, reason

    def test_healthy(self):
        self.assert_agree(healthy())

    def test_absent_status_file(self):
        # The verdict agrees; the wording differs and that is accepted.
        findings, success, reason = self.assert_agree({})
        self.assertEqual(len(findings), 1)
        self.assertFalse(success)
        self.assertIn("no backup status", reason)

    def test_a_failed_run(self):
        findings, success, reason = self.assert_agree(
            healthy(result="failed", last_success=at(hours=30))
        )
        self.assertFalse(success)
        self.assertIn("last run FAILED", reason)
        self.assertIn("last run FAILED", findings[0]["detail"])

    def test_one_attempt_is_reported_once(self):
        # A failed scheduled run is written to both records from the same
        # attempt; each side names it once, from the detailed scheduled record.
        attempt = at(hours=1)
        status = healthy(
            result="failed",
            last_attempt=attempt,
            scheduled={"last_attempt": attempt, "last_result": "failed",
                       "last_pass": at(hours=30), "error": "restic refused"},
        )
        findings, success, reason = self.assert_agree(status)
        self.assertEqual(len(findings), 1)
        self.assertIn("scheduled capture FAILED", findings[0]["detail"])
        self.assertNotIn("last run FAILED", findings[0]["detail"])
        self.assertEqual(reason.count("scheduled capture FAILED"), 1)

    def test_a_retention_failure(self):
        findings, success, reason = self.assert_agree(
            healthy(result="retention_failed", last_success=at(hours=10))
        )
        self.assertFalse(success)
        self.assertIn("retention failed", reason)

    def test_a_run_in_progress_suppresses_only_its_own_finding(self):
        # The row that once disagreed: drift blanked every backup finding
        # while the capture ran; the pusher kept judging the other records.
        self.assert_agree(healthy(result="running", last_success=None, last_attempt=at(minutes=30)))

    def test_a_run_in_progress_still_reports_an_overdue_check(self):
        status = healthy(
            result="running", last_success=None, last_attempt=at(minutes=30),
            check={"last_result": "ok", "last_pass": at(days=10)},
        )
        findings, success, reason = self.assert_agree(status)
        self.assertFalse(success)
        self.assertEqual(len(findings), 1)
        self.assertIn("repository check", findings[0]["detail"])

    def test_a_run_that_never_cleared(self):
        self.assert_agree(healthy(result="running", last_success=None, last_attempt=at(hours=5)))

    def test_a_stale_success(self):
        self.assert_agree(healthy(last_success=at(hours=40)))

    def test_a_stale_scheduled_pass(self):
        self.assert_agree(healthy(scheduled={"last_result": "ok", "last_pass": at(hours=40)}))

    def test_a_failed_scheduled_run_behind_a_later_manual_success(self):
        self.assert_agree(healthy(scheduled={"last_result": "failed",
                                             "last_attempt": at(hours=30),
                                             "last_pass": at(hours=50),
                                             "error": "no space"}))

    def test_a_check_that_never_ran(self):
        self.assert_agree(healthy(check=None))

    def test_a_failed_check(self):
        self.assert_agree(healthy(check={"last_result": "failed",
                                         "last_attempt": at(days=1),
                                         "error": "pack corrupt"}))

    def test_an_overdue_drill(self):
        self.assert_agree(healthy(drill={"last_result": "ok", "last_pass": at(days=40)}))

    def test_a_failed_drill(self):
        self.assert_agree(healthy(drill={"last_result": "failed",
                                         "last_attempt": at(days=1),
                                         "error": "restore refused"}))

    def test_a_failed_mirror_on_the_mirror_target(self):
        self.assert_agree(healthy(mirror={"last_result": "failed",
                                          "last_attempt": at(hours=2),
                                          "error": "disk full"}), is_mirror=True)

    def test_a_stale_mirror_on_the_mirror_target(self):
        self.assert_agree(healthy(mirror={"last_result": "ok", "last_pass": at(hours=40)}),
                          is_mirror=True)

    def test_a_mirror_record_on_a_target_that_declares_none(self):
        self.assert_agree(healthy(mirror={"last_result": "failed",
                                          "last_attempt": at(hours=2),
                                          "error": "disk full"}), is_mirror=False)

    def test_an_unreadable_success_timestamp(self):
        self.assert_agree(healthy(last_success="yesterday-ish"))


class DurableCopyAgreement(unittest.TestCase):
    """The holder's row: its whole backup health is the copy's record.

    The holder carries no captures by design, so both readers substitute the copy
    for them — the category is not exempted, the signal is. These rows pin the two
    substitutions together, including the healthy one, which must stay silent on
    both sides: a holder that pages about captures it deliberately has none of
    would page forever.
    """

    def assert_agree(self, status):
        findings = drift_side(status, is_durable_copy=True, target=COPY_TARGET)
        success, reason = pusher_side(status, is_durable_copy=True)
        self.assertEqual(
            bool(findings), not success,
            f"drift says {len(findings)} findings while the pusher says "
            f"{'ok' if success else 'FAILED'}: {reason}",
        )
        return findings, success, reason

    def test_a_healthy_copy(self):
        findings, success, _ = self.assert_agree(
            copy_status(last_result="ok", last_attempt=at(hours=6), last_pass=at(hours=6)),
        )
        self.assertEqual(findings, [])
        self.assertTrue(success)

    def test_a_stale_copy(self):
        findings, success, reason = self.assert_agree(
            copy_status(last_result="ok", last_pass=at(hours=200)),
        )
        self.assertEqual(len(findings), 1)
        self.assertIn("last second-copy refresh is 200 h old", findings[0]["detail"])
        self.assertIn("last second-copy refresh is 200 h old", reason)
        self.assertNotIn("mirror", findings[0]["detail"].lower())

    def test_a_failed_copy(self):
        findings, success, reason = self.assert_agree(
            copy_status(last_result="failed", last_attempt=at(hours=2),
                        last_pass=at(days=9), error="restic copy refused"),
        )
        self.assertEqual(len(findings), 1)
        self.assertIn("second-copy refresh FAILED", findings[0]["detail"])
        self.assertIn("restic copy refused", reason)

    def test_a_copy_that_never_ran(self):
        findings, success, reason = self.assert_agree(copy_status())
        self.assertEqual(len(findings), 1)
        self.assertIn("never recorded a run", findings[0]["detail"])
        self.assertIn("never recorded a run", reason)


class IntentionalDivergences(unittest.TestCase):
    """The two places the sides differ on purpose, asserted so they cannot rot."""

    def test_an_absent_scheduled_record(self):
        # A committed snapshot may predate the `scheduled` feature, so drift
        # stays silent; the pusher runs on the target, where absence means the
        # timer's capture has never recorded a success.
        status = healthy(scheduled=None)
        self.assertEqual(drift_side(status), [])
        success, reason = pusher_side(status)
        self.assertFalse(success)
        self.assertIn("never recorded a success", reason)

    def test_the_absent_status_wording(self):
        findings = drift_side({})
        _, reason = pusher_side({})
        self.assertIn("check `systemctl status fleet-backup.timer`", findings[0]["detail"])
        self.assertNotIn("systemctl", reason)


if __name__ == "__main__":
    unittest.main()
