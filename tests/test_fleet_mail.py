"""The shape every fleet message is rendered from.

Pure and offline: `fleet_mail` reads no clock but the moment it is handed, opens no
socket and names no target. What is tested here is the contract the monitoring spec
states — both parts carrying the same facts, every value escaped, no image or
external stylesheet, and the module importable on a target that has only the
standard library.
"""

import ast
import datetime
import pathlib
import re
import sys
import unittest

MODULE = (pathlib.Path(__file__).resolve().parent.parent
          / "deploy" / "scripts" / "fleet_mail.py")
sys.path.insert(0, str(MODULE.parent))

import fleet_mail  # noqa: E402

WHEN = datetime.datetime(2026, 12, 1, 12, 2, tzinfo=datetime.timezone.utc)


def sample(**overrides):
    """One alert, the way the relay and the watchdog both build one."""
    fields = {
        "severity": "down",
        "eyebrow": "Alert · triggered",
        "headline": "staging.example backup has not reported in 26 hours",
        "summary": "The nightly capture was last seen Mon 30 Nov, 08:12.",
        "blocks": [
            fleet_mail.facts([("Target", "staging.example · scratch"),
                              ("Check", "backup heartbeat · expected every 26h")]),
            fleet_mail.commands(["ssh staging.example 'systemctl list-timers \"fleet-*\"'"],
                                note="A target that answers ssh but never pushes is "
                                     "usually a stopped timer."),
        ],
        "footer": ["Repeats at most every 6 hours while down. Recovery is silent."],
        "when": WHEN,
        "source": "fleet-watchdog on the second sender",
    }
    fields.update(overrides)
    return fleet_mail.render(**fields)


class BothParts(unittest.TestCase):
    def test_one_message_carries_text_and_html(self):
        message = sample()
        self.assertTrue(message.text.strip())
        self.assertTrue(message.html.startswith("<!doctype html>"))
        self.assertEqual(message.subject, "staging.example backup has not reported in 26 hours")

    def test_the_facts_are_the_same_in_both_parts(self):
        message = sample()
        for fact in ("staging.example · scratch", "backup heartbeat · expected every 26h",
                     "list-timers", "Repeats at most every 6 hours", "fleet-watchdog on"):
            self.assertIn(fact, message.text)
            self.assertIn(_unescape(fact), _plain(message.html))

    def test_a_subject_can_be_stated_separately(self):
        message = sample(subject="DOWN · staging.example backup")
        self.assertEqual(message.subject, "DOWN · staging.example backup")

    def test_the_preheader_is_a_sentence(self):
        message = sample(preheader="One of twelve checks is down.")
        self.assertIn("One of twelve checks is down.", _plain(message.html))


def _plain(html):
    """The HTML with its tags removed, for asserting that prose reached the reader."""
    return re.sub(r"<[^>]+>", "", html)


def _unescape(text):
    import html as h

    return h.unescape(text)


class Escaping(unittest.TestCase):
    """A value is text on the way into HTML, whatever it contains."""

    HOSTILE = '<script>alert("x")</script> & <b>bold</b>'

    def test_a_hostile_summary_cannot_close_a_tag(self):
        message = sample(summary=self.HOSTILE, preheader=self.HOSTILE)
        self.assertNotIn("<script", message.html)
        self.assertNotIn("<b>bold</b>", message.html)
        self.assertIn("&lt;script&gt;", message.html)

    def test_a_hostile_fact_and_command_are_escaped(self):
        message = sample(blocks=[
            fleet_mail.facts([("Error", self.HOSTILE)]),
            fleet_mail.commands([self.HOSTILE]),
        ])
        self.assertNotIn("<b>bold</b>", message.html)
        self.assertEqual(message.html.count("&lt;script&gt;"), 2)

    def test_the_attention_note_is_what_the_reader_sees(self):
        message = sample(blocks=[fleet_mail.attention([
            {"title": "staging-example security", "note": "reported a failure 1h ago",
             "detail": "237 fixed vulnerabilities not applied", "severity": "warn"}])])
        self.assertIn("reported a failure 1h ago", message.html)
        self.assertIn("reported a failure 1h ago", message.text)

    def test_a_hostile_attention_item_is_escaped(self):
        message = sample(blocks=[fleet_mail.attention([
            {"title": self.HOSTILE, "note": self.HOSTILE, "detail": self.HOSTILE,
             "severity": "down"}])])
        self.assertNotIn("<b>bold</b>", message.html)

    def test_a_hostile_table_cell_is_escaped(self):
        message = sample(blocks=[fleet_mail.table(["A"], [[self.HOSTILE]])])
        self.assertNotIn("<b>bold</b>", message.html)

    def test_the_text_part_keeps_the_value_verbatim(self):
        # The text part is not HTML, so it should show what was reported rather
        # than an escaped rendering of it — a reader debugging an error needs the
        # error, not `&lt;`.
        message = sample(summary=self.HOSTILE)
        self.assertIn(self.HOSTILE, message.text)


class Budget(unittest.TestCase):
    def test_no_image_no_webfont_no_external_stylesheet(self):
        html = sample().html
        self.assertNotIn("<img", html)
        self.assertNotIn("@import", html)
        self.assertNotIn("fonts.googleapis", html)
        self.assertNotIn("<link", html)

    def test_an_alert_stays_far_inside_the_clipping_size(self):
        # The channel clips around 102 KB and an operational alert is worth ~5 KB;
        # the ceiling here is a regression guard, not a target.
        self.assertLess(len(sample().html.encode("utf-8")), 12_000)

    def test_the_layout_is_a_table_with_inline_styles(self):
        html = sample().html
        self.assertIn('<table role="presentation"', html)
        self.assertIn("width:600px", html)
        self.assertNotIn("<style", html)


class Severity(unittest.TestCase):
    def test_each_severity_renders_with_its_own_accent(self):
        for severity in fleet_mail.SEVERITIES:
            accent = fleet_mail.ACCENT[severity]
            html = sample(severity=severity).html
            # The 3 px accent bar and the eyebrow are the two places severity is
            # spent; everything else stays neutral so three severities cannot look
            # like three different emails.
            self.assertIn(f"height:3px;background:{accent['bar']}", html, severity)
            self.assertIn(f"text-transform:uppercase;color:{accent['text']}", html, severity)

    def test_an_unknown_severity_is_refused(self):
        with self.assertRaises(ValueError):
            sample(severity="loud")

    def test_an_unknown_block_kind_is_refused(self):
        with self.assertRaises(ValueError):
            sample(blocks=[{"kind": "hologram"}])


class Clock(unittest.TestCase):
    def test_the_operator_clock_is_named_not_implied(self):
        rendered = fleet_mail.operator_time(WHEN)
        self.assertIn("1 Dec 2026", rendered)
        self.assertIn("14:02", rendered)
        self.assertTrue(rendered.endswith(("EET", "EEST", "UTC+2", "UTC+3")))

    def test_dates_have_a_short_form_for_subjects(self):
        self.assertRegex(fleet_mail.operator_short_date(WHEN), r"^\d{1,2} [A-Z][a-z]{2}$")

    def test_a_stamp_is_a_machine_fact_in_the_readers_clock(self):
        self.assertRegex(fleet_mail.operator_stamp(WHEN), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2} ")

    def test_a_naive_moment_is_read_as_utc(self):
        naive = datetime.datetime(2026, 12, 1, 12, 2)
        self.assertEqual(fleet_mail.operator_time(naive), fleet_mail.operator_time(WHEN))

    def test_ages(self):
        self.assertEqual(fleet_mail.humanise(30), "30s")
        self.assertEqual(fleet_mail.humanise(180), "3m")
        self.assertEqual(fleet_mail.humanise(3600), "1h")
        self.assertEqual(fleet_mail.humanise(86400), "24h")
        self.assertEqual(fleet_mail.humanise(3 * 86400), "3d")
        self.assertIsNone(fleet_mail.humanise(None))


class StandardLibraryOnly(unittest.TestCase):
    """The module is installed on a target: a third-party import cannot travel."""

    ALLOWED = set(sys.stdlib_module_names) | {"fleet_mail"}

    def test_every_import_resolves_to_the_standard_library(self):
        tree = ast.parse(MODULE.read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertEqual(imported - self.ALLOWED, set(),
                         "fleet_mail must import the standard library only")


if __name__ == "__main__":
    unittest.main()
