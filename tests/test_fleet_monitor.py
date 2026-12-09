"""Runner tests for `fleet-monitor`: the decisions, checked without a host.

The runner runs on a target, so it is loaded by path rather than imported as a
module. Everything here is pure — the backup decision from a fabricated
`status.json`, the host decision from a fabricated fact map, and the URL
rendering — so no test touches the network, apt or a running systemd.
"""

import contextlib
import importlib.util
import io
import os
import pathlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

RUNNER = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "scripts" / "fleet_monitor.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("fleet_monitor", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_runner()

THRESHOLDS = {"backup_hours": 36, "check_days": 8, "drill_days": 35, "mirror_hours": 36,
              "second_copy_hours": 192}
NOW = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)


def healthy_status():
    """A record every part of drift's rule calls current."""
    return {
        "target": "staging.example",
        "last_attempt": "2026-11-08T02:21:00+00:00",
        "last_success": "2026-11-08T02:22:00+00:00",
        "result": "ok",
        "scheduled": {
            "last_attempt": "2026-11-08T02:21:00+00:00",
            "last_result": "ok",
            "last_pass": "2026-11-08T02:22:00+00:00",
        },
        "check": {"last_result": "ok", "last_pass": "2026-11-07T04:40:00+00:00"},
        "drill": {"last_result": "ok", "last_pass": "2026-10-20T04:50:00+00:00"},
    }


def decide(status, now=NOW, is_mirror=False, is_durable_copy=False):
    return runner.backup_decision(
        status, THRESHOLDS, now, is_mirror=is_mirror, is_durable_copy=is_durable_copy,
    )


class BackupDecision(unittest.TestCase):
    def test_a_current_record_is_a_success(self):
        success, reason = decide(healthy_status())
        self.assertTrue(success, reason)

    def test_an_absent_status_file_is_a_failure(self):
        success, reason = decide({})
        self.assertFalse(success)
        self.assertIn("status.json", reason)

    def test_a_failed_scheduled_run_is_a_failure_that_names_it(self):
        status = healthy_status()
        status["scheduled"] = {
            "last_attempt": "2026-11-08T02:21:00+00:00",
            "last_result": "failed",
            "last_pass": "2026-11-07T02:22:00+00:00",
            "error": "restic backup failed",
        }
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("scheduled capture FAILED", reason)
        self.assertIn("restic backup failed", reason)

    def test_a_missing_scheduled_record_is_a_failure(self):
        status = healthy_status()
        del status["scheduled"]
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("scheduled capture has never recorded a success", reason)

    def test_a_stale_scheduled_pass_is_a_failure(self):
        status = healthy_status()
        status["scheduled"] = {
            "last_attempt": "2026-11-05T02:21:00+00:00",
            "last_result": "ok",
            "last_pass": "2026-11-05T02:22:00+00:00",
        }
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("last scheduled capture success is", reason)
        self.assertIn("limit 36 h", reason)

    def test_a_failed_retention_is_a_failure(self):
        status = healthy_status()
        status["result"] = "retention_failed"
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("retention failed", reason)

    def test_a_run_in_progress_under_two_hours_is_not_reported(self):
        status = healthy_status()
        status["result"] = "running"
        status["last_attempt"] = "2026-11-08T11:30:00+00:00"
        success, _ = decide(status)
        self.assertTrue(success)

    def test_a_failed_check_is_a_failure(self):
        status = healthy_status()
        status["check"] = {"last_result": "failed", "last_attempt": "2026-11-07T04:40:00+00:00", "error": "pack corrupt"}
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("repository check FAILED", reason)

    def test_an_overdue_drill_is_a_failure(self):
        status = healthy_status()
        status["drill"] = {"last_result": "ok", "last_pass": "2026-09-01T04:50:00+00:00"}
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("restore drill", reason)


class CheckFreshness(unittest.TestCase):
    """The repository check is reported when it fails, is missing, or is overdue."""

    def test_a_missing_check_record_is_a_failure(self):
        status = healthy_status()
        del status["check"]
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("no repository check has ever recorded a pass", reason)

    def test_a_healthy_check_produces_no_reason(self):
        success, reason = decide(healthy_status())
        self.assertTrue(success, reason)

    def test_an_overdue_check_is_a_failure(self):
        status = healthy_status()
        status["check"] = {"last_result": "ok", "last_pass": "2026-10-30T04:40:00+00:00"}
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("repository check last passed", reason)
        self.assertIn("limit 8", reason)


class MirrorFreshness(unittest.TestCase):
    """Only the mirror target reports its cache; a failure never reads as the copy."""

    def mirror_status(self, **mirror):
        status = healthy_status()
        status["mirror"] = mirror
        return status

    def test_a_failed_mirror_is_a_failure_that_names_the_cache(self):
        status = self.mirror_status(last_result="failed", last_attempt="2026-11-08T07:10:00+00:00",
                                    error="restic copy failed")
        success, reason = decide(status, is_mirror=True)
        self.assertFalse(success)
        self.assertIn("mirror refresh FAILED", reason)
        self.assertIn("object-storage copy is unaffected", reason)

    def test_a_stale_mirror_is_a_failure(self):
        status = self.mirror_status(last_result="ok", last_pass="2026-11-06T07:10:00+00:00")
        success, reason = decide(status, is_mirror=True)
        self.assertFalse(success)
        self.assertIn("last mirror refresh is", reason)
        self.assertIn("limit 36 h", reason)

    def test_a_healthy_mirror_produces_no_reason(self):
        status = self.mirror_status(last_result="ok", last_pass="2026-11-08T07:10:00+00:00")
        success, reason = decide(status, is_mirror=True)
        self.assertTrue(success, reason)

    def test_a_missing_mirror_record_is_a_failure(self):
        status = healthy_status()  # no `mirror` key at all
        success, reason = decide(status, is_mirror=True)
        self.assertFalse(success)
        self.assertIn("the mirror has never recorded a refresh", reason)

    def test_an_empty_mirror_record_is_a_failure(self):
        success, reason = decide(self.mirror_status(), is_mirror=True)
        self.assertFalse(success)
        self.assertIn("the mirror has never recorded a refresh", reason)

    def test_a_stray_mirror_record_is_ignored_off_the_mirror_target(self):
        status = self.mirror_status(last_result="failed", last_attempt="2026-11-08T07:10:00+00:00")
        success, reason = decide(status)  # is_mirror defaults to False
        self.assertTrue(success, reason)


class DurableCopyFreshness(unittest.TestCase):
    """The holder reports the copy, because that is the only backup it has.

    The holder captures nothing by design, so judging it by a capture record would
    page about something it deliberately does not do. The copy's freshness is the
    substituted signal — the category is not exempted, and the wording never says
    "mirror", because the copy and the cache are different tiers.
    """

    def copy_status(self, **second_copy):
        return {"target": "vault.example", "second_copy": second_copy}

    def test_a_healthy_copy_is_a_success(self):
        success, reason = decide(
            self.copy_status(last_result="ok", last_attempt="2026-11-08T06:00:00+00:00",
                             last_pass="2026-11-08T06:00:00+00:00"),
            is_durable_copy=True,
        )
        self.assertTrue(success, reason)

    def test_a_stale_copy_is_a_failure_naming_the_limit_timer_and_verb(self):
        success, reason = decide(
            self.copy_status(last_result="ok", last_pass="2026-10-31T06:00:00+00:00"),
            is_durable_copy=True,
        )
        self.assertFalse(success)
        self.assertIn("last second-copy refresh is", reason)
        self.assertIn("limit 192 h", reason)
        self.assertIn("fleet-second-copy.timer", reason)
        self.assertIn("fleet-backup second-copy", reason)

    def test_a_failed_copy_is_a_failure_naming_the_error(self):
        success, reason = decide(
            self.copy_status(last_result="failed", last_attempt="2026-11-08T06:00:00+00:00",
                             last_pass="2026-10-30T06:00:00+00:00",
                             error="restic copy refused"),
            is_durable_copy=True,
        )
        self.assertFalse(success)
        self.assertIn("second-copy refresh FAILED", reason)
        self.assertIn("restic copy refused", reason)
        self.assertIn("Last good copy: 2026-10-30T06:00:00+00:00", reason)

    def test_a_copy_that_never_ran_is_a_failure(self):
        success, reason = decide(self.copy_status(), is_durable_copy=True)
        self.assertFalse(success)
        self.assertIn("never recorded a run", reason)

    def test_an_absent_status_file_reads_as_a_copy_that_never_ran(self):
        # On the holder an absent file means the copy has never run, not that the
        # target has nothing to report.
        success, reason = decide({}, is_durable_copy=True)
        self.assertFalse(success)
        self.assertIn("never recorded a run", reason)

    def test_capture_records_on_the_holder_are_not_judged(self):
        status = {
            "target": "vault.example",
            "result": "failed",
            "last_attempt": "2026-11-08T11:00:00+00:00",
            "second_copy": {"last_result": "ok", "last_pass": "2026-11-08T06:00:00+00:00"},
        }
        success, reason = decide(status, is_durable_copy=True)
        self.assertTrue(success, reason)

    def test_a_stray_copy_record_off_the_holder_is_ignored(self):
        status = healthy_status()
        status["second_copy"] = {"last_result": "failed", "last_attempt": "2026-11-08T06:00:00+00:00"}
        success, reason = decide(status)  # is_durable_copy defaults to False
        self.assertTrue(success, reason)


class OneAttemptOneFinding(unittest.TestCase):
    """A scheduled failure in both records is one reason; a different one stays two."""

    def test_the_same_scheduled_failure_is_reported_once(self):
        status = healthy_status()
        status["result"] = "failed"
        status["last_attempt"] = "2026-11-08T02:21:00+00:00"
        status["scheduled"] = {
            "last_attempt": "2026-11-08T02:21:00+00:00",
            "last_result": "failed",
            "last_pass": "2026-11-07T02:22:00+00:00",
            "error": "restic backup failed",
        }
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("scheduled capture FAILED", reason)
        self.assertNotIn("last run FAILED", reason)

    def test_a_different_manual_and_scheduled_failure_stay_two_reasons(self):
        status = healthy_status()
        status["result"] = "failed"
        status["last_attempt"] = "2026-11-08T11:00:00+00:00"
        status["scheduled"] = {
            "last_attempt": "2026-11-08T02:21:00+00:00",
            "last_result": "failed",
            "last_pass": "2026-11-07T02:22:00+00:00",
            "error": "restic backup failed",
        }
        success, reason = decide(status)
        self.assertFalse(success)
        self.assertIn("last run FAILED", reason)
        self.assertIn("scheduled capture FAILED", reason)


class HostDecision(unittest.TestCase):
    def base(self, **overrides):
        facts = {
            "disk_percent": 40,
            "reboot_required": False,
            "security_upgrades": 0,
            "units": {"storefront-app.service": "active"},
        }
        facts.update(overrides)
        return facts

    def test_a_healthy_host_is_a_success(self):
        success, summary = runner.host_decision(self.base())
        self.assertTrue(success)
        self.assertIn("40% used", summary)

    def test_a_full_root_filesystem_is_a_failure(self):
        success, summary = runner.host_decision(self.base(disk_percent=93))
        self.assertFalse(success)
        self.assertIn("93% used", summary)

    def test_a_pending_reboot_is_reported_but_does_not_page(self):
        # Fresh, a reboot is a chore between windows, not an incident: it travels
        # in the text and the digest. Only an aged one fails (design decision 9).
        success, summary = runner.host_decision(self.base(reboot_required=True))
        self.assertTrue(success)
        self.assertIn("reboot is required", summary)

    def test_a_fresh_pending_reboot_warns_without_paging(self):
        # 20 h is inside the week, so the run still exits 0 — and the age is in
        # the text, because the deadline is only useful if it is visible.
        success, summary = runner.host_decision(
            self.base(reboot_required=True, reboot_required_age_hours=20)
        )
        self.assertTrue(success, summary)
        self.assertIn("reboot is required", summary)
        self.assertIn("20 h", summary)

    def test_a_reboot_pending_for_over_a_week_is_a_failure(self):
        # Past 168 h the flag means a patched kernel is installed and not
        # running, which is the state the patch existed to end.
        success, summary = runner.host_decision(
            self.base(reboot_required=True, reboot_required_age_hours=200)
        )
        self.assertFalse(success)
        self.assertIn("200 h", summary)
        self.assertIn(f"limit {runner.REBOOT_MAX_HOURS} h", summary)
        self.assertIn("not running", summary)

    def test_no_pending_reboot_carries_no_age_and_no_warning(self):
        # Absent is not "0 hours": a zero would read as a reboot pending for no
        # time at all, and the reader cannot tell that from a real fresh flag.
        facts = self.base()
        self.assertNotIn("reboot_required_age_hours", facts)
        success, summary = runner.host_decision(facts)
        self.assertTrue(success, summary)
        self.assertNotIn("reboot", summary)
        self.assertNotIn("0 h", summary)

    def test_pending_security_upgrades_are_reported_but_do_not_page(self):
        success, summary = runner.host_decision(self.base(security_upgrades=3))
        self.assertTrue(success)
        self.assertIn("3 pending security upgrades", summary)

    def test_one_pending_upgrade_reads_in_the_singular(self):
        _, summary = runner.host_decision(self.base(security_upgrades=1))
        self.assertIn("1 pending security upgrade", summary)
        self.assertNotIn("upgrades", summary)

    def test_an_unreadable_upgrade_count_is_unknown_not_zero(self):
        # A probe that cannot run must not read as a clean target: apt broken on
        # the target would have meant "0 pending" forever, which is a claim
        # nothing supports. Unknown warns without paging, like a count does.
        success, summary = runner.host_decision(self.base(security_upgrades=None))
        self.assertTrue(success)
        self.assertIn("pending security upgrades unknown", summary)
        self.assertNotIn("0 pending", summary)

    def test_an_inactive_unit_is_a_failure(self):
        success, summary = runner.host_decision(self.base(units={"storefront-app.service": "failed"}))
        self.assertFalse(success)
        self.assertIn("storefront-app.service is failed", summary)

    def test_unknown_disk_and_no_units_still_succeed(self):
        success, _ = runner.host_decision({"disk_percent": None, "units": {}})
        self.assertTrue(success)


class SecurityUpgradeProbe(unittest.TestCase):
    """The apt probe reports unknown, not zero, when it cannot answer.

    A broken apt is the persistent case: a zero count would have the weekly
    digest call the target clean for as long as apt stays broken.
    """

    def probe(self, result=None, error=None):
        original = runner.subprocess.run

        def fake(*args, **kwargs):
            if error is not None:
                raise error
            return result

        runner.subprocess.run = fake
        try:
            return runner._pending_security_upgrades()
        finally:
            runner.subprocess.run = original

    def test_a_probe_that_cannot_launch_is_unknown(self):
        self.assertIsNone(self.probe(error=OSError("no apt")))

    def test_a_non_zero_apt_exit_is_unknown(self):
        self.assertIsNone(self.probe(result=type("R", (), {"returncode": 100, "stdout": ""})()))

    def test_security_lines_are_counted(self):
        # The shape a trixie security line really has: the suite/codename
        # renders lowercase ("13-security"/"stable-security"), and apt prints
        # origin and suite — the capitalized Label never appears in an Inst
        # line (verified against the security InRelease on a fleet target).
        stdout = (
            "Inst tzdata [2026c-0+deb13u1] (2026f-0+deb13u1 Debian:13-updates/stable-updates [all])\n"
            "Inst openssl [3.0.15-1] (3.0.16-1 Debian:13-security/stable-security [amd64])\n"
            "Inst libssl3 [3.0.15-1] (3.0.16-1 Debian:trixie-security/main [amd64])\n"
        )
        self.assertEqual(self.probe(result=type("R", (), {"returncode": 0, "stdout": stdout})()), 2)

    def test_no_security_lines_is_zero(self):
        stdout = "Inst tzdata [2026c-0+deb13u1] (2026f-0+deb13u1 Debian:13-updates/stable-updates [all])\n"
        self.assertEqual(self.probe(result=type("R", (), {"returncode": 0, "stdout": stdout})()), 0)


class RebootAgeProbe(unittest.TestCase):
    """The age is the flag's mtime in whole hours — and absent is None, not 0.

    The decision takes a fabricated age, so only these tests prove the collection
    half: what `collect_host` writes into `reboot_required_age_hours` on a target
    whose flag is missing, fresh and stale.
    """

    def age(self, path, moment=NOW):
        original = runner.REBOOT_REQUIRED_FILE
        runner.REBOOT_REQUIRED_FILE = path
        try:
            return runner._reboot_required_age_hours(moment)
        finally:
            runner.REBOOT_REQUIRED_FILE = original

    def test_an_absent_flag_has_no_age(self):
        with tempfile.TemporaryDirectory() as directory:
            # Never created: this is the state of a target that owes no reboot.
            self.assertIsNone(self.age(pathlib.Path(directory) / "reboot-required"))

    def test_the_age_is_the_flags_mtime_in_whole_hours(self):
        with tempfile.TemporaryDirectory() as directory:
            flag = pathlib.Path(directory) / "reboot-required"
            flag.write_text("")
            written = (NOW - timedelta(hours=20, minutes=40)).timestamp()
            os.utime(flag, (written, written))
            # Truncated, not rounded: 20 h 40 m is 20 h old, so a flag younger
            # than its limit can never read as over it.
            self.assertEqual(self.age(flag), 20)

    def test_a_future_mtime_is_fresh_rather_than_negative(self):
        # A clock stepped backwards since the write must not report -1 h, which
        # no rule reads as stale but every reader reads as a bug.
        with tempfile.TemporaryDirectory() as directory:
            flag = pathlib.Path(directory) / "reboot-required"
            flag.write_text("")
            written = (NOW + timedelta(hours=2)).timestamp()
            os.utime(flag, (written, written))
            self.assertEqual(self.age(flag), 0)


class DisplayUrl(unittest.TestCase):
    def test_drops_the_query_and_keeps_host_and_path(self):
        shown = runner.display_url(
            "https://dev.example.com/api/v1/endpoints/staging-example_backup/external?success=false"
        )
        self.assertEqual(
            shown,
            "https://dev.example.com/api/v1/endpoints/staging-example_backup/external",
        )


class DryRun(unittest.TestCase):
    def test_reports_without_loading_a_token_or_posting(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = runner._report("https://dev.example.com/api/v1/endpoints/x/external", False, "boom", dry_run=True)
        printed = buffer.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("dry-run: would POST success=false", printed)
        self.assertIn("https://dev.example.com/api/v1/endpoints/x/external", printed)
        self.assertNotIn("?", printed)


class MarkedReason(unittest.TestCase):
    """A failed run says so, so the relay does not call it a silence."""

    def test_a_failure_is_marked(self):
        self.assertEqual(runner.marked(False, "restic copy failed"),
                         "failed: restic copy failed")

    def test_a_success_is_not(self):
        self.assertEqual(runner.marked(True, "captured"), "captured")

    def test_an_empty_reason_is_left_alone(self):
        self.assertEqual(runner.marked(False, ""), "")

    def test_an_already_marked_reason_is_not_marked_twice(self):
        self.assertEqual(runner.marked(False, "failed: boom"), "failed: boom")


if __name__ == "__main__":
    unittest.main()
