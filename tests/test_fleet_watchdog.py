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
from datetime import datetime, timedelta, timezone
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


class AlertMessage(unittest.TestCase):
    SCOPE = {"prober": {"health_url": "https://probe.example/health"}, "routes": []}

    def render(self, failures):
        return runner.alert_message(self.SCOPE, failures, NOW)

    def test_names_each_failure_and_the_prober(self):
        message = self.render([failure("prober")])
        self.assertIn("1 check failing", message.subject)
        self.assertIn("the prober", message.text)
        self.assertIn("https://prober", message.text)

    def test_states_it_cannot_tell_prober_from_network(self):
        message = self.render([failure("prober")])
        # The required sentence, not optional: the reader must not assume the
        # prober is broken when the link to it might be.
        self.assertIn("cannot distinguish", message.text)
        self.assertIn("the network between this target", message.text)
        self.assertIn("probe.example", message.text)

    def test_both_parts_carry_the_failure(self):
        message = self.render([failure("route:a")])
        self.assertIn("<!doctype html>", message.html)
        self.assertIn("https://route:a", message.html)
        self.assertIn("status 502", message.html)

    def test_the_footer_says_this_is_the_second_sender(self):
        self.assertIn("second sender", self.render([failure("prober")]).text)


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


class DigestMessage(unittest.TestCase):
    SCOPE = {"prober": {"health_url": "https://probe.example/health"}}

    STATUSES = [
        {"name": "backup", "group": "staging-example", "last_success": True,
         "since_success_seconds": 6 * 3600},
        {"name": "host", "group": "staging-example", "last_success": True,
         "since_success_seconds": 3600},
        {"name": "security", "group": "staging-example", "last_success": True,
         "since_success_seconds": 72 * 3600},
        {"name": "backup", "group": "apps-example-com", "last_success": False,
         "since_success_seconds": 30 * 3600},
    ]

    HEALTHY = [{"name": kind, "group": "staging-example", "last_success": True,
                "since_success_seconds": 3600 * (index + 1)}
               for index, kind in enumerate(("backup", "host", "security"))]

    def render(self, statuses=None, routes=None, counts=None, backup=6 * 3600):
        routes = routes if routes is not None else [
            {"host": "shop.example.org", "url": "https://shop.example.org", "ok": True, "status": 200},
        ]
        answered = sum(1 for route in routes if route["ok"])
        return runner.digest_message(
            self.SCOPE, self.STATUSES if statuses is None else statuses, routes,
            answered, backup, counts, NOW)

    def test_a_healthy_week_says_so_and_names_the_targets(self):
        message = self.render(statuses=self.HEALTHY,
                              counts={"readable": True, "sent": 0, "suppressed": 0})
        self.assertIn("everything healthy", message.subject)
        self.assertIn("Everything is healthy", message.text)
        self.assertIn("staging-example", message.text)
        self.assertIn("Routes probed from this target: 1/1 answered.", message.text)
        self.assertIn("0 sent", message.text)

    def test_a_failing_push_endpoint_is_attention_not_a_zero(self):
        message = self.render(counts={"readable": True, "sent": 2, "suppressed": 6})
        self.assertIn("need attention", message.subject)
        self.assertIn("apps-example-com backup", message.text)
        # A push endpoint that reported a failure said so; that is not the same as
        # a target that stopped talking, and the digest must not use one word for both.
        self.assertIn("failing", message.text)
        self.assertNotIn("| DOWN", message.text)

    def test_the_pushers_own_words_are_the_detail(self):
        # "security is failing" sends the reader to a dashboard; the pusher's text
        # sends them to the command that fixes it.
        statuses = [{"name": "security", "group": "staging-example", "last_success": False,
                     "since_success_seconds": 15 * 86400, "last_seen_seconds": 1800,
                     "errors": ["237 fixed vulnerabilities not applied, 0 advisories covering them"]}]
        message = self.render(statuses=statuses, counts={"readable": True, "sent": 0,
                                                        "suppressed": 0})
        self.assertIn("reported a failure 30m ago", message.text)
        self.assertIn("237 fixed vulnerabilities not applied", message.text)

    def test_more_than_one_error_says_how_many_more(self):
        statuses = [{"name": "host", "group": "staging-example", "last_success": False,
                     "last_seen_seconds": 60, "errors": ["disk 91% full", "reboot 174h pending"]}]
        message = self.render(statuses=statuses)
        self.assertIn("disk 91% full (+1 more)", message.text)

    def test_a_failing_route_is_named_with_its_status(self):
        routes = [{"host": "silent.example", "url": "https://silent.example",
                   "ok": False, "status": 502}]
        message = self.render(routes=routes)
        self.assertIn("silent.example", message.text)
        self.assertIn("Last probe: 502.", message.text)
        self.assertIn("Not answering: silent.example.", message.text)

    def test_the_week_counts_are_named(self):
        message = self.render(counts={"readable": True, "sent": 2, "suppressed": 6})
        self.assertIn("2 sent, 6 suppressed as duplicates", message.text)

    def test_an_unreadable_record_is_unknown_never_zero(self):
        message = self.render(counts={"readable": False, "sent": 0, "suppressed": 0})
        self.assertIn("unknown", message.text)
        self.assertNotIn("0 sent", message.text)

    def test_a_missing_backup_is_stated_not_zeroed(self):
        message = self.render(backup=None)
        self.assertIn("unknown", message.text)

    def test_the_footer_carries_the_deadline(self):
        message = self.render()
        self.assertIn("If no digest arrives by Monday evening", message.text)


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


class Counters(unittest.TestCase):
    """What the digest can say about the channel: sends, suppressions, and honesty.

    The record lives in the same `state.json` the dedupe uses, because that file is
    already written on every check and a second store would be a second thing to
    keep consistent.
    """

    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.path = pathlib.Path(handle.name) / "state.json"

    def test_a_send_is_recorded_with_its_kind(self):
        state = {}
        runner.record_send(state, "alert", "DOWN · a route", NOW)
        self.assertEqual(state["sent"][0]["kind"], "alert")
        self.assertEqual(state["sent"][0]["subject"], "DOWN · a route")
        self.assertEqual(state["sent"][0]["at"], NOW.isoformat(timespec="seconds"))

    def test_the_record_is_trimmed_so_the_file_cannot_grow_without_bound(self):
        state = {}
        for index in range(runner.COUNTER_LIMIT + 25):
            runner.record_send(state, "alert", f"alert {index}", NOW)
        self.assertEqual(len(state["sent"]), runner.COUNTER_LIMIT)
        self.assertEqual(state["sent"][-1]["subject"], f"alert {runner.COUNTER_LIMIT + 24}")

    def test_suppressions_are_counted_separately(self):
        state = {}
        runner.record_suppression(state, NOW)
        self.assertEqual(len(state["suppressed"]), 1)
        self.assertEqual(state.get("sent", []), [])

    def test_counts_since_the_previous_digest(self):
        state = {"last_digest_at": (NOW - timedelta(hours=24)).isoformat(timespec="seconds")}
        state["sent"] = [
            {"at": (NOW - timedelta(hours=30)).isoformat(timespec="seconds"), "kind": "alert"},
            {"at": (NOW - timedelta(hours=2)).isoformat(timespec="seconds"), "kind": "alert"},
            {"at": (NOW - timedelta(hours=1)).isoformat(timespec="seconds"), "kind": "digest"},
        ]
        state["suppressed"] = [
            {"at": (NOW - timedelta(hours=20)).isoformat(timespec="seconds")},
            {"at": (NOW - timedelta(hours=3)).isoformat(timespec="seconds")},
        ]
        self.path.write_text(json.dumps(state))
        counts = runner.channel_counts(self.path, NOW)
        self.assertTrue(counts["readable"])
        # One alert inside the window (the digest's own send is not an alert), and
        # both suppressions happened after the previous digest.
        self.assertEqual(counts["sent"], 1)
        self.assertEqual(counts["suppressed"], 2)

    def test_a_missing_or_broken_record_is_unknown_not_zero(self):
        self.assertFalse(runner.channel_counts(self.path, NOW)["readable"])
        self.path.write_text("{not json")
        self.assertFalse(runner.channel_counts(self.path, NOW)["readable"])
        self.path.write_text("[]")
        self.assertFalse(runner.channel_counts(self.path, NOW)["readable"])

    def test_an_empty_record_is_a_real_zero(self):
        self.path.write_text("{}")
        counts = runner.channel_counts(self.path, NOW)
        self.assertTrue(counts["readable"])
        self.assertEqual((counts["sent"], counts["suppressed"]), (0, 0))


class Versions(unittest.TestCase):
    """Tag comparison: `v` is decoration, numbers are numbers, pre-releases are out."""

    def test_v_prefix_and_trailing_zero_are_the_same_version(self):
        self.assertEqual(runner.normalise("v1.20.0"), runner.normalise("1.20"))

    def test_numeric_segments_compare_numerically(self):
        self.assertGreater(runner.normalise("v1.5.10"), runner.normalise("v1.5.9"))

    def test_a_prerelease_has_no_place_in_a_stable_ordering(self):
        for tag in ("v1.5.9rc1", "v1.0.0-beta.1", "v1.0.0-alpha", "v1.0.0-rc.2"):
            self.assertIsNone(runner.normalise(tag), tag)

    def test_another_artifacts_release_is_not_this_pins_upstream(self):
        # Kaneo publishes `mobile-v0.3.2` beside `v2.50.0`; comparing the mobile app
        # against the server pin would report a permanent, false "behind".
        self.assertIsNone(runner.normalise("mobile-v0.3.2"))

    def test_a_tag_with_no_number_is_uncomparable(self):
        for tag in ("latest", "main", "", None):
            self.assertIsNone(runner.normalise(tag), repr(tag))


class StableRelease(unittest.TestCase):
    def test_the_newest_stable_is_chosen_by_version_not_page_order(self):
        payload = [
            {"tag_name": "v2.49.0", "prerelease": False, "draft": False, "html_url": "u49"},
            {"tag_name": "v2.50.0", "prerelease": False, "draft": False, "html_url": "u50"},
            {"tag_name": "v2.48.0", "prerelease": False, "draft": False, "html_url": "u48"},
        ]
        self.assertEqual(runner.stable_release(payload),
                         {"tag": "v2.50.0", "url": "u50", "error": None})

    def test_prereleases_are_skipped_by_the_flag_and_by_the_tag(self):
        payload = [
            {"tag_name": "v1.5.10rc1", "prerelease": False, "draft": False, "html_url": "u10"},
            {"tag_name": "v1.5.9", "prerelease": False, "draft": False, "html_url": "u9"},
            {"tag_name": "v1.5.8", "prerelease": True, "draft": False, "html_url": "u8"},
        ]
        self.assertEqual(runner.stable_release(payload),
                         {"tag": "v1.5.9", "url": "u9", "error": None})

    def test_an_api_error_passes_through(self):
        self.assertEqual(runner.stable_release({"error": "HTTP 403"}),
                         {"tag": None, "url": None, "error": "HTTP 403"})

    def test_no_stable_release_says_so(self):
        payload = [{"tag_name": "v1.0.0rc1", "prerelease": False, "draft": False}]
        self.assertEqual(runner.stable_release(payload),
                         {"tag": None, "url": None, "error": "no stable release"})


class PinResults(unittest.TestCase):
    def test_a_current_pin(self):
        result = runner.pin_result(
            {"name": "one", "repo": "a/one", "pin": "1.20.0"},
            {"tag": "v1.20.0", "url": "u", "error": None})
        self.assertEqual(result["status"], "current")

    def test_a_newer_release_is_behind_and_keeps_its_url(self):
        result = runner.pin_result(
            {"name": "one", "repo": "a/one", "pin": "1.20.0"},
            {"tag": "v1.21.0", "url": "https://example/release", "error": None})
        self.assertEqual((result["status"], result["latest"], result["url"]),
                         ("behind", "v1.21.0", "https://example/release"))

    def test_an_older_release_is_not_a_reason_to_downgrade(self):
        result = runner.pin_result(
            {"name": "one", "repo": "a/one", "pin": "2.0.0"},
            {"tag": "v1.9.9", "url": "u", "error": None})
        self.assertEqual(result["status"], "current")

    def test_a_failed_fetch_is_unchecked_with_the_reason(self):
        result = runner.pin_result(
            {"name": "one", "repo": "a/one", "pin": "1.0.0"},
            {"tag": None, "url": None, "error": "HTTP 403"})
        self.assertEqual((result["status"], result["latest"]), ("unchecked", None))
        self.assertIn("HTTP 403", result["reason"])

    def test_a_no_feed_entry_is_unchecked_once_with_its_reason(self):
        fetched = []

        def fetch(repo):
            fetched.append(repo)
            raise AssertionError("a no-feed entry must not be fetched")

        results = runner.fetch_pins(
            [{"name": "one", "repo": None, "pin": "1.0.0", "reason": "no releases"}],
            fetch=fetch)
        self.assertEqual(fetched, [])
        self.assertEqual(results[0]["status"], "unchecked")
        self.assertEqual(results[0]["reason"], "no releases")

    def test_an_uncomparable_pin_is_unchecked_never_behind(self):
        result = runner.pin_result(
            {"name": "one", "repo": "a/one", "pin": "latest"},
            {"tag": "v1.0.0", "url": "u", "error": None})
        self.assertEqual(result["status"], "unchecked")
        self.assertIn("cannot be compared", result["reason"])


class DigestPins(unittest.TestCase):
    """The *Stack pins* block: informational, and never a page."""

    def message(self, pins):
        return runner.digest_message(
            {"prober": {"health_url": "https://probe.example/health"}},
            [],
            [{"host": "h.example", "url": "https://h.example", "ok": True, "status": 200}],
            1, 6 * 3600, {"readable": True, "sent": 0, "suppressed": 0}, NOW, pins)

    @staticmethod
    def pin(name, pin, status, latest=None, url=None, reason=None):
        result = {"name": name, "pin": pin, "status": status,
                  "latest": latest, "url": url}
        if reason:
            result["reason"] = reason
        return result

    def test_all_current_is_one_paragraph_and_no_table(self):
        message = self.message([
            self.pin("one", "1.0.0", "current", "v1.0.0"),
            self.pin("two", "2.0.0", "current", "v2.0.0"),
        ])
        self.assertIn("Stack pins: 2 current.", message.text)
        self.assertNotIn("Name | Pin | Latest", message.text)

    def test_a_behind_pin_is_a_table_and_does_not_change_the_severity(self):
        message = self.message([
            self.pin("one", "1.0.0", "current", "v1.0.0"),
            self.pin("two", "2.0.0", "behind", "v2.1.0", "https://example/two"),
        ])
        self.assertIn("Stack pins: 1 current, 1 behind.", message.text)
        self.assertIn("two | 2.0.0 | v2.1.0 — https://example/two", message.text)
        self.assertIn("everything healthy", message.subject)

    def test_unchecked_carries_the_reason(self):
        message = self.message([
            self.pin("one", "1.0.0", "unchecked", reason="HTTP 403"),
        ])
        self.assertIn("Stack pins: 0 current, 1 unchecked.", message.text)
        self.assertIn("unchecked — HTTP 403", message.text)

    def test_a_scope_that_predates_the_watch_says_nothing(self):
        self.assertNotIn("Stack pins", self.message([]).text)


class DigestCommand(unittest.TestCase):
    """`cmd_digest`: both parts sent, the send recorded, and the window moved."""

    SCOPE = {"prober": {"health_url": "https://probe.example/health",
                        "statuses_url": "https://probe.example/api/v1/endpoints/statuses"},
             "routes": []}

    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.state_path = pathlib.Path(handle.name) / "state.json"

    def run_digest(self, *, dry_run=False):
        with mock.patch.object(runner, "fetch_statuses", return_value=[]), \
             mock.patch.object(runner, "probe_routes", return_value=[]), \
             mock.patch.object(runner, "backup_age_seconds", return_value=6 * 3600), \
             mock.patch.object(runner, "send_email", return_value=(True, "202")) as sender:
            code = runner.cmd_digest(self.SCOPE, {"JE_KEY": "k"}, dry_run=dry_run,
                                     json_output=False, state_path=self.state_path)
        return code, sender

    def test_the_digest_is_sent_even_when_everything_is_healthy(self):
        code, sender = self.run_digest()
        self.assertEqual(code, 0)
        sender.assert_called_once()
        message = sender.call_args[0][1]
        self.assertIn("Everything is healthy", message.text)
        self.assertIn("<!doctype html>", message.html)

    def test_the_send_moves_the_window_and_is_recorded(self):
        self.run_digest()
        state = json.loads(self.state_path.read_text())
        self.assertIn("last_digest_at", state)
        self.assertEqual(state["sent"][-1]["kind"], "digest")

    def test_a_dry_run_records_nothing(self):
        code, sender = self.run_digest(dry_run=True)
        self.assertEqual(code, 0)
        self.assertFalse(self.state_path.exists())


class Sending(unittest.TestCase):
    """One request carries both parts, and the credential never appears in it."""

    ALERTS = {"JE_KEY": "je_secret_value", "JE_FROM": "fleet@example.org",
              "JE_TO": "one@example.org, two@example.org"}

    def send(self):
        message = runner.alert_message(
            {"prober": {"health_url": "https://probe.example/health"}, "routes": []},
            [failure("prober")], NOW)
        response = mock.MagicMock()
        response.status = 202
        response.__enter__ = lambda itself: itself
        response.__exit__ = lambda itself, *exc: False
        with mock.patch.object(runner.urllib.request, "urlopen",
                               return_value=response) as opener:
            sent, detail = runner.send_email(self.ALERTS, message, dry_run=False)
        return sent, detail, opener

    def test_both_parts_travel_in_one_body(self):
        sent, detail, opener = self.send()
        self.assertTrue(sent)
        self.assertEqual(detail, "202")
        body = json.loads(opener.call_args[0][0].data)
        self.assertIn("text", body)
        self.assertIn("html", body)
        self.assertIn("<!doctype html>", body["html"])
        self.assertTrue(body["subject"].startswith("[fleet] "))
        self.assertEqual(len(body["to"]), 2)

    def test_the_key_is_sent_as_a_header_and_nowhere_in_the_body(self):
        _, _, opener = self.send()
        request = opener.call_args[0][0]
        self.assertEqual(request.get_header("Authorization"), "Bearer je_secret_value")
        self.assertNotIn("je_secret_value", request.data.decode())

    def test_a_dry_run_opens_no_socket(self):
        message = runner.alert_message(
            {"prober": {"health_url": "https://probe.example/health"}, "routes": []},
            [failure("prober")], NOW)
        with mock.patch.object(runner.urllib.request, "urlopen") as opener:
            sent, detail = runner.send_email(None, message, dry_run=True)
        self.assertTrue(sent)
        self.assertEqual(detail, "dry-run")
        opener.assert_not_called()
