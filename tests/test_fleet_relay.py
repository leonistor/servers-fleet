"""The relay: the prober's body, the token, and what reaches the channel.

Everything here is offline. The channel is a stub, the prober's status API is a
callable the test supplies, and the body is the exact string `monitor_config`
renders — because the two files are two halves of one contract and a change to
either alone is a silent alert loss.
"""

import datetime
import pathlib
import sys
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import fleet_relay  # noqa: E402

import monitor_config  # noqa: E402

WHEN = datetime.datetime(2026, 12, 1, 12, 2, tzinfo=datetime.timezone.utc)

BODY = "\n".join([
    "TRIGGERED",
    "backup",
    "staging-example",
    "https://probe.example/api/v1/endpoints/staging-example_backup/external",
    "endpoint not reported inside 26h0m0s",
])


class FakeResponse:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class RecordingOpener:
    """Stands in for urllib: records the request, answers with a status."""

    def __init__(self, status=202, raises=None):
        self.status = status
        self.raises = raises
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        return FakeResponse(self.status)


def config(**overrides):
    fields = {
        "token": "relay-token",
        "channel": {"JE_KEY": "je_key", "JE_FROM": "fleet@example.org",
                    "JE_TO": "me@example.org, second@example.org"},
    }
    fields.update(overrides)
    return fleet_relay.Config(**fields)


class Parsing(unittest.TestCase):
    def test_four_fields_then_the_rest(self):
        alert = fleet_relay.parse_alert(BODY)
        self.assertFalse(alert.malformed)
        self.assertEqual(alert.state, "TRIGGERED")
        self.assertEqual(alert.name, "backup")
        self.assertEqual(alert.group, "staging-example")
        self.assertTrue(alert.url.endswith("/external"))
        self.assertEqual(alert.detail, "endpoint not reported inside 26h0m0s")

    def test_a_quote_in_the_error_does_not_break_anything(self):
        # The reason the body is line-oriented: in a JSON body this value would
        # invalidate the document and lose the alert.
        raw = BODY + ' — condition not met: body == pat("ok")'
        alert = fleet_relay.parse_alert(raw)
        self.assertFalse(alert.malformed)
        self.assertIn('"ok"', alert.detail)

    def test_a_newline_in_the_error_is_kept_as_detail(self):
        alert = fleet_relay.parse_alert(BODY + "\nsecond line of the error")
        self.assertIn("second line", alert.detail)

    def test_a_body_too_short_to_split_is_still_an_alert(self):
        alert = fleet_relay.parse_alert("TRIGGERED\nonly two")
        self.assertTrue(alert.malformed)
        self.assertEqual(alert.state, "TRIGGERED")
        # The raw body becomes the detail: nothing is dropped, and the reader can
        # see what the prober actually sent.
        self.assertIn("only two", alert.detail)

    def test_a_push_body_has_no_url_and_is_not_malformed(self):
        # The exact shape gatus sends for an external endpoint: the URL line is
        # empty because there is no address to probe.
        raw = "\n".join([
            "TRIGGERED",
            "security",
            "staging-example",
            "",
            "report: 51 fixed vulnerabilities not applied",
        ])
        alert = fleet_relay.parse_alert(raw)
        self.assertFalse(alert.malformed)
        self.assertEqual(alert.url, "")
        self.assertEqual(alert.detail, "report: 51 fixed vulnerabilities not applied")
        self.assertEqual(fleet_relay.classify(alert), fleet_relay.REPORT)

    def test_a_body_missing_the_name_or_group_is_still_malformed(self):
        alert = fleet_relay.parse_alert("TRIGGERED\n\nsafta-lan\n\nreport: 51")
        self.assertTrue(alert.malformed)

    def test_an_unknown_state_word_is_read_as_triggered(self):
        self.assertEqual(fleet_relay.parse_alert("SHOUTING\nn\ng\nu\nd").state,
                         "TRIGGERED")

    def test_crlf_is_tolerated(self):
        alert = fleet_relay.parse_alert(BODY.replace("\n", "\r\n"))
        self.assertFalse(alert.malformed)
        self.assertEqual(alert.name, "backup")


class Keys(unittest.TestCase):
    def test_the_key_follows_the_probers_own_derivation(self):
        alert = fleet_relay.parse_alert(BODY)
        self.assertEqual(fleet_relay.endpoint_key(alert),
                         monitor_config.push_key("staging.example", "backup"))

    def test_the_idempotency_key_is_stable_within_the_hour(self):
        alert = fleet_relay.parse_alert(BODY)
        first = fleet_relay.idempotency_key(alert, WHEN)
        second = fleet_relay.idempotency_key(alert, WHEN + datetime.timedelta(minutes=45))
        later = fleet_relay.idempotency_key(alert, WHEN + datetime.timedelta(hours=6))
        self.assertEqual(first, second)
        self.assertNotEqual(first, later)


class Composition(unittest.TestCase):
    def test_the_message_names_the_endpoint_and_the_error(self):
        message, subject = fleet_relay.compose(fleet_relay.parse_alert(BODY), WHEN,
                                               {"consecutive_failures": 3,
                                                "last_success": WHEN - datetime.timedelta(hours=26)})
        self.assertIn("DOWN", subject)
        self.assertIn("staging-example backup", subject)
        self.assertIn("26h", subject)
        self.assertIn("endpoint not reported", message.text)
        self.assertIn("3 in a row", message.text)
        self.assertIn("26h ago", message.text)
        self.assertIn("<!doctype html>", message.html)

    def test_without_history_it_still_renders(self):
        message, subject = fleet_relay.compose(fleet_relay.parse_alert(BODY), WHEN, None)
        self.assertNotIn("silent", subject)
        self.assertIn("staging-example backup is not answering", message.text)

    def test_a_malformed_body_is_rendered_rather_than_dropped(self):
        message, _ = fleet_relay.compose(fleet_relay.parse_alert("garbage"), WHEN, None)
        self.assertIn("could not parse", message.text)
        self.assertIn("garbage", message.text)

    def test_a_push_endpoint_is_not_sent_to_curl(self):
        # The URL of a push endpoint needs a token and a POST; fetching it tells
        # the reader nothing, so the message says what to do instead.
        message, _ = fleet_relay.compose(fleet_relay.parse_alert(BODY), WHEN, None)
        self.assertNotIn("curl ", message.text)
        self.assertIn("push endpoint", message.text)

    def test_a_route_endpoint_gets_the_curl_line(self):
        raw = "TRIGGERED\nh-ct.ro\nserver-storefront-promo\nhttps://shop.example.org\nstatus == 502"
        message, _ = fleet_relay.compose(fleet_relay.parse_alert(raw), WHEN, None)
        self.assertIn("curl -sS", message.text)


class MarkedPushes(unittest.TestCase):
    """A push says what it is: a report, a failed run, or a silence.

    The prober reports one state for all three, so the marker is the only thing
    that keeps 51 findings from being announced as a target's death — measured
    2026-12-02, when `staging-example security` was reported as "not answering" for a
    target that had answered.
    """

    def body(self, detail: str) -> str:
        # The shape gatus really sends for a push: [ENDPOINT_URL] is empty.
        return "\n".join([
            "TRIGGERED",
            "security",
            "staging-example",
            "",
            detail,
        ])

    def compose(self, detail: str):
        return fleet_relay.compose(fleet_relay.parse_alert(self.body(detail)), WHEN, None)

    def test_a_report_is_not_an_outage(self):
        message, subject = self.compose("report: 51 fixed vulnerabilities not applied")
        self.assertIn("reports findings", message.text)
        self.assertIn("REPORT", subject)
        self.assertNotIn("not answering", message.text)
        self.assertNotIn("A push endpoint has no address to fetch", message.text)

    def test_a_failed_run_says_so_and_keeps_the_shell(self):
        message, subject = self.compose("failed: debsecan could not be read")
        self.assertIn("the run failed", message.text)
        self.assertIn("FAILED", subject)
        self.assertIn("A push endpoint has no address to fetch", message.text)

    def test_an_unmarked_detail_is_a_silence(self):
        message, subject = self.compose("endpoint not reported inside 26h0m0s")
        self.assertIn("is not answering", message.text)
        self.assertIn("DOWN", subject)

    def test_only_an_exact_first_token_marks(self):
        # "reported:" is prose, not a marker: an unmarked reason must keep
        # today's meaning so the relay and the pushers can deploy in any order.
        self.assertEqual(fleet_relay.classify(fleet_relay.parse_alert(self.body("reported: fine"))),
                         fleet_relay.SILENT)
        self.assertEqual(fleet_relay.classify(fleet_relay.parse_alert(self.body("failed to read"))),
                         fleet_relay.SILENT)
        self.assertEqual(fleet_relay.classify(fleet_relay.parse_alert(self.body(""))),
                         fleet_relay.SILENT)

    def test_the_quoted_line_drops_the_marker(self):
        message, _ = self.compose("report: 51 fixed vulnerabilities not applied")
        self.assertIn("Reported: 51 fixed vulnerabilities not applied", message.text)
        self.assertNotIn("Reported: report:", message.text)


class Delivery(unittest.TestCase):
    def test_both_parts_are_posted_with_an_idempotency_key(self):
        opener = RecordingOpener()
        message, subject = fleet_relay.compose(fleet_relay.parse_alert(BODY), WHEN, None)
        sent, detail = fleet_relay.deliver(message, subject, config().channel, "k-1",
                                           opener=opener)
        self.assertTrue(sent)
        self.assertEqual(detail, "202")
        import json

        body = json.loads(opener.requests[0].data)
        self.assertEqual(body["subject"], subject)
        self.assertEqual(body["text"], message.text)
        self.assertEqual(body["html"], message.html)
        self.assertEqual(body["idempotencyKey"], "k-1")
        self.assertEqual(len(body["to"]), 2)
        self.assertNotIn("je_key", opener.requests[0].data.decode(), "the key must not travel")


class Requests(unittest.TestCase):
    """The request path, without an HTTP server around it."""

    def handle(self, raw=BODY, token="relay-token", cfg=None, opener=None, history=None):
        return fleet_relay.handle(
            cfg or config(), token, raw, when=WHEN,
            opener=opener or RecordingOpener(),
            history_reader=(lambda *args: history) if history is not None
            else (lambda *args: None),
        )

    def test_a_request_without_the_token_sends_nothing(self):
        opener = RecordingOpener()
        status, _ = self.handle(token=None, opener=opener)
        self.assertEqual(status, 401)
        self.assertEqual(opener.requests, [])

    def test_a_wrong_token_is_refused(self):
        status, _ = self.handle(token="not-it")
        self.assertEqual(status, 401)

    def test_a_good_request_is_accepted(self):
        opener = RecordingOpener(status=202)
        status, detail = self.handle(opener=opener)
        self.assertEqual((status, detail), (202, "202"))
        self.assertEqual(len(opener.requests), 1)

    def test_the_channel_refusal_is_reported_to_the_prober(self):
        status, _ = self.handle(opener=RecordingOpener(status=429))
        self.assertEqual(status, 502)

    def test_a_network_failure_is_reported_too(self):
        import urllib.error

        status, _ = self.handle(
            opener=RecordingOpener(raises=urllib.error.URLError("no route")))
        self.assertEqual(status, 502)

    def test_an_oversized_body_is_refused(self):
        status, _ = self.handle(raw="x" * (fleet_relay.BODY_LIMIT + 1))
        self.assertEqual(status, 413)

    def test_dry_run_renders_and_sends_nothing(self):
        opener = RecordingOpener()
        status, subject = self.handle(cfg=config(dry_run=True), opener=opener)
        self.assertEqual(status, 200)
        self.assertIn("DOWN", subject)
        self.assertEqual(opener.requests, [])


class Contract(unittest.TestCase):
    """The rendered gatus body and the relay's parser are one contract."""

    SAMPLE = {
        "[ENDPOINT_NAME]": "backup",
        "[ENDPOINT_GROUP]": "staging-example",
        "[ENDPOINT_URL]": "https://probe.example/api/v1/endpoints/staging-example_backup/external",
        "[RESULT_ERRORS]": 'condition not met: body == pat("ok")',
        "[ALERT_TRIGGERED_OR_RESOLVED]": "TRIGGERED",
    }

    def test_the_rendered_body_parses_into_the_fields_the_relay_expects(self):
        body = monitor_config.alert_body()
        for placeholder, value in self.SAMPLE.items():
            self.assertIn(placeholder, body)
            body = body.replace(placeholder, value)
        alert = fleet_relay.parse_alert(body)
        self.assertFalse(alert.malformed)
        self.assertEqual(alert.state, "TRIGGERED")
        self.assertEqual(alert.name, "backup")
        self.assertEqual(alert.group, "staging-example")
        self.assertEqual(alert.detail, 'condition not met: body == pat("ok")')

    def test_the_body_block_is_the_five_lines_indented_under_the_key(self):
        lines = monitor_config.render().splitlines()
        start = lines.index("    body: |")
        block = lines[start + 1:start + 6]
        self.assertEqual([line.strip() for line in block],
                         monitor_config.alert_body().splitlines())
        self.assertTrue(all(line.startswith("      ") for line in block))


if __name__ == "__main__":
    unittest.main()
