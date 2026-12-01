"""Watchdog tests: the parts that can be checked without a target or a network.

The runner lives on a target, so it is loaded by path rather than imported as a
module. Everything exercised here is pure: signature dedupe, the statuses-API
parser against a fabricated payload, the digest body, the timestamp reader and the
backup-age reader. No socket is opened and no mail is sent.
"""

import importlib.util
import json
import pathlib
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

RUNNER = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "scripts" / "fleet_watchdog.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("fleet_watchdog", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_runner()

# A fixed instant so the ages in these tests are arithmetic, not clock reads.
NOW = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)


def failure(identifier):
    return {"id": identifier, "url": f"https://{identifier}", "status": 502, "error": None}


class Timestamps(unittest.TestCase):
    def test_z_and_nanoseconds_are_read(self):
        moment = runner.parse_timestamp("2026-11-08T11:00:00.123456789Z")
        self.assertEqual(moment, datetime(2026, 11, 8, 11, 0, 0, 123456, tzinfo=timezone.utc))

    def test_offset_is_read(self):
        moment = runner.parse_timestamp("2026-11-08T12:00:00+01:00")
        self.assertEqual(moment, datetime(2026, 11, 8, 11, 0, tzinfo=timezone.utc))

    def test_naive_is_treated_as_utc(self):
        moment = runner.parse_timestamp("2026-11-08T11:00:00")
        self.assertEqual(moment.tzinfo, timezone.utc)

    def test_unreadable_is_none_never_a_fabrication(self):
        self.assertIsNone(runner.parse_timestamp(""))
        self.assertIsNone(runner.parse_timestamp("not a date"))
        self.assertIsNone(runner.parse_timestamp(None))


class Signatures(unittest.TestCase):
    def test_order_does_not_change_the_signature(self):
        first = runner.signature_for([failure("route:b"), failure("prober")])
        second = runner.signature_for([failure("prober"), failure("route:b")])
        self.assertEqual(first, second)

    def test_a_new_failure_is_a_new_signature(self):
        one = runner.signature_for([failure("prober")])
        two = runner.signature_for([failure("prober"), failure("route:h")])
        self.assertNotEqual(one, two)


class Dedupe(unittest.TestCase):
    SIGNATURE = "prober|route:https://shop.example.org"

    def state(self, sent_at, signature=None, failing=True):
        return {"failing": failing, "signature": signature or self.SIGNATURE, "sent_at": sent_at}

    def test_same_signature_inside_the_window_is_silent(self):
        state = self.state("2026-11-08T11:45:00+00:00")  # 15 minutes ago
        self.assertTrue(runner.dedupe_suppressed(state, self.SIGNATURE, NOW))

    def test_same_signature_after_the_window_sends_again(self):
        state = self.state("2026-11-08T11:00:00+00:00")  # 60 minutes ago
        self.assertFalse(runner.dedupe_suppressed(state, self.SIGNATURE, NOW))

    def test_a_different_signature_is_always_a_new_event(self):
        state = self.state("2026-11-08T11:59:00+00:00")
        self.assertFalse(runner.dedupe_suppressed(state, "prober", NOW))

    def test_not_failing_is_never_suppressed(self):
        state = self.state("2026-11-08T11:59:00+00:00", failing=False)
        self.assertFalse(runner.dedupe_suppressed(state, self.SIGNATURE, NOW))

    def test_the_window_is_thirty_minutes(self):
        self.assertEqual(runner.DEDUPE_WINDOW.total_seconds(), 1800)


class FailureMessage(unittest.TestCase):
    SCOPE = {"prober": {"health_url": "https://probe.example/health"}}

    def test_names_each_failure_and_the_prober(self):
        subject, text = runner.failure_message(self.SCOPE, [failure("prober")])
        self.assertIn("1 failing", subject)
        self.assertIn("the prober", text)

    def test_states_it_cannot_tell_prober_from_network(self):
        _, text = runner.failure_message(self.SCOPE, [failure("prober")])
        # The required sentence, not optional: the reader must not assume the
        # prober is broken when the link to it might be.
        self.assertIn("cannot distinguish", text)
        self.assertIn("the network between this target", text)
        self.assertIn("probe.example", text)


class StatusParser(unittest.TestCase):
    def test_picks_the_latest_result_by_timestamp_not_by_order(self):
        payload = [
            {
                "name": "shop.example.org",
                "group": "storefront-example-com",
                "results": [
                    {"status": 200, "success": True, "timestamp": "2026-11-08T11:00:00Z"},
                    {"status": 502, "success": False, "timestamp": "2026-11-08T11:55:00Z"},
                ],
            }
        ]
        entries = runner.summarise_statuses(payload, NOW)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["last_status"], 502)
        self.assertIs(entries[0]["last_success"], False)
        # Last success was an hour before the fixed now.
        self.assertEqual(entries[0]["since_success_seconds"], 3600)

    def test_an_endpoint_with_no_results_has_no_age(self):
        entries = runner.summarise_statuses([{"name": "quiet", "results": []}], NOW)
        self.assertEqual(entries[0]["last_status"], None)
        self.assertEqual(entries[0]["since_success_seconds"], None)

    def test_a_payload_that_is_not_a_list_degrades_to_nothing(self):
        # Never invent a zero: an unexpected shape is an empty summary.
        self.assertEqual(runner.summarise_statuses({"error": "HTTP 500"}, NOW), [])
        self.assertEqual(runner.summarise_statuses("nonsense", NOW), [])

    def test_key_is_used_when_name_is_absent(self):
        entries = runner.summarise_statuses([{"key": "k1", "results": []}], NOW)
        self.assertEqual(entries[0]["name"], "k1")


class BackupAge(unittest.TestCase):
    def write(self, document):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(document, handle)
        handle.close()
        self.addCleanup(pathlib.Path(handle.name).unlink)
        return pathlib.Path(handle.name)

    def test_reads_last_success(self):
        path = self.write({"last_success": "2026-11-08T06:00:00+00:00", "result": "ok"})
        self.assertEqual(runner.backup_age_seconds(path, NOW), 6 * 3600)

    def test_falls_back_to_the_scheduled_pass(self):
        path = self.write({"scheduled": {"last_pass": "2026-11-07T12:00:00+00:00"}})
        self.assertEqual(runner.backup_age_seconds(path, NOW), 24 * 3600)

    def test_absent_file_is_none(self):
        self.assertIsNone(runner.backup_age_seconds(pathlib.Path("/nonexistent/status.json"), NOW))


class DigestBody(unittest.TestCase):
    SCOPE = {"prober": {"health_url": "https://probe.example/health"}}

    def test_reports_endpoints_routes_and_the_backup_age(self):
        statuses = [
            {"name": "shop.example.org", "last_status": 200, "last_success": True,
             "since_success_seconds": 180},
            {"name": "broken", "last_status": 502, "last_success": False,
             "since_success_seconds": 7200},
        ]
        routes = [
            {"host": "shop.example.org", "url": "https://shop.example.org", "ok": True},
            {"host": "silent.example", "url": "https://silent.example", "ok": False},
        ]
        text = runner.digest_body(self.SCOPE, statuses, routes, 1, 6 * 3600, NOW)
        self.assertIn("Weekly fleet digest", text)
        self.assertIn("shop.example.org: ok (status 200), last success 3m ago", text)
        self.assertIn("broken: DOWN (status 502)", text)
        self.assertIn("Routes probed from this target: 1/2 answered.", text)
        self.assertIn("not answering: silent.example", text)
        self.assertIn("This target's last backup: 6h ago.", text)

    def test_a_missing_backup_is_stated_not_zeroed(self):
        text = runner.digest_body(self.SCOPE, [], [], 0, None, NOW)
        self.assertIn("unknown", text)
        self.assertIn("Routes probed from this target: 0/0 answered.", text)


class Humanise(unittest.TestCase):
    def test_seconds_minutes_hours_days(self):
        self.assertEqual(runner.humanise(30), "30s")
        self.assertEqual(runner.humanise(180), "3m")
        self.assertEqual(runner.humanise(7200), "2h")
        self.assertEqual(runner.humanise(3 * 86400), "3d")

    def test_none(self):
        self.assertIsNone(runner.humanise(None))


if __name__ == "__main__":
    unittest.main()


class StatusExpectation(unittest.TestCase):
    def test_default_is_200_only(self):
        self.assertTrue(runner.status_ok(200))
        self.assertFalse(runner.status_ok(404))
        self.assertFalse(runner.status_ok(502))
        self.assertFalse(runner.status_ok(None))

    def test_a_declared_range_tolerates_404_but_not_5xx(self):
        self.assertTrue(runner.status_ok(404, "< 500"))
        self.assertTrue(runner.status_ok(200, "< 500"))
        self.assertFalse(runner.status_ok(502, "< 500"))

    def test_a_malformed_expectation_fails_closed(self):
        self.assertFalse(runner.status_ok(200, "nonsense"))


class CheckDecision(unittest.TestCase):
    """`cmd_check` end to end: who gets mailed, and what the state becomes.

    Probe and mail are patched out, so the only inputs are the failing set and the
    state file. The policy under test (spec: monitoring) is that a failure still
    emails, while a recovery clears the stored failing state and sends nothing —
    the weekly digest is the positive signal, not a "recovered" mail.
    """

    SCOPE = {"prober": {"health_url": "https://probe.example/health"}, "routes": []}

    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.state_path = pathlib.Path(handle.name) / "state.json"

    def run_check(self, failures, *, state=None, dry_run=False):
        if state is not None:
            self.state_path.write_text(json.dumps(state))
        with mock.patch.object(runner, "probe_all", return_value=failures), \
             mock.patch.object(runner, "send_email", return_value=(True, "200")) as sender:
            code = runner.cmd_check(self.SCOPE, {"JE_KEY": "k"}, dry_run=dry_run,
                                    state_path=self.state_path)
        return code, sender

    def test_failure_still_emails_and_records_the_signature(self):
        code, sender = self.run_check([failure("prober")])
        self.assertEqual(code, 0)
        sender.assert_called_once()
        written = json.loads(self.state_path.read_text())
        self.assertIs(written["failing"], True)
        self.assertEqual(written["signature"], "prober")

    def test_recovery_clears_state_without_sending_anything(self):
        code, sender = self.run_check(
            [],
            state={"failing": True, "signature": "prober",
                   "sent_at": "2026-11-08T11:00:00+00:00"},
        )
        self.assertEqual(code, 0)
        sender.assert_not_called()
        written = json.loads(self.state_path.read_text())
        self.assertIs(written["failing"], False)

    def test_already_healthy_is_silent_and_writes_nothing(self):
        # No state file at all: a healthy check with nothing to clear stays quiet
        # and leaves no file behind.
        code, sender = self.run_check([])
        self.assertEqual(code, 0)
        sender.assert_not_called()
        self.assertFalse(self.state_path.exists())

    def test_dry_run_recovery_sends_nothing_and_touches_no_state(self):
        before = {"failing": True, "signature": "prober",
                  "sent_at": "2026-11-08T11:00:00+00:00"}
        code, sender = self.run_check([], state=before, dry_run=True)
        self.assertEqual(code, 0)
        sender.assert_not_called()
        self.assertEqual(json.loads(self.state_path.read_text()), before)
