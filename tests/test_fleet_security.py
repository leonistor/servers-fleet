"""The pure parts of `fleet-security`: parsing, version ranges, the status merge.

The runner runs on a target, so it is loaded by path rather than imported. Nothing
here touches the network, subprocesses or the real status file.
"""

import importlib.util
import json
import pathlib
import tempfile
import unittest

RUNNER = (
    pathlib.Path(__file__).resolve().parent.parent / "deploy" / "scripts" / "fleet_security.py"
)


def load_runner():
    spec = importlib.util.spec_from_file_location("fleet_security", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


security = load_runner()


class DebsecanSummary(unittest.TestCase):
    """The lines `--format summary` writes, taken from debsecan 0.4.20.1."""

    def test_fixed_and_unfixed_are_separated(self):
        findings = security.parse_debsecan(
            "CVE-2024-0001 openssl (fixed, high urgency)\n"
            "CVE-2024-0002 bash\n"
        )
        self.assertEqual(len(findings), 2)
        fixed, unfixed = findings
        self.assertTrue(fixed["fixed"])
        self.assertEqual(fixed["urgency"], "high")
        self.assertEqual(fixed["package"], "openssl")
        self.assertFalse(unfixed["fixed"])
        self.assertIsNone(unfixed["urgency"])

    def test_the_other_notes_are_kept(self):
        finding = security.parse_debsecan(
            "CVE-2024-0003 foo (remotely exploitable, low urgency)"
        )[0]
        self.assertTrue(finding["remote"])
        self.assertEqual(finding["urgency"], "low")
        self.assertFalse(finding["obsolete"])

    def test_a_blank_or_prose_line_is_not_a_finding(self):
        self.assertEqual(security.parse_debsecan(""), [])
        self.assertEqual(security.parse_debsecan("No known vulnerabilities were found on the system."), [])


class SecurityUpgrades(unittest.TestCase):
    def test_only_the_security_archive_counts(self):
        output = (
            "Listing...\n"
            "liblzma5/stable-security 5.8.1-1 amd64 [upgradable from: 5.8.1-0]\n"
            "tzdata/trixie 2026a-0+deb13u1 amd64 [upgradable from: 2025b-0]\n"
            "openssl/trixie-security 3.0.17-1~deb13u2 amd64 [upgradable from: 3.0.17-1]\n"
        )
        upgrades = security.parse_security_upgrades(output)
        self.assertEqual([u["package"] for u in upgrades], ["liblzma5", "openssl"])
        self.assertEqual(upgrades[0]["suite"], "stable-security")


class VersionRanges(unittest.TestCase):
    def test_a_single_clause(self):
        self.assertTrue(security.version_in_range("1.44.1", "<= 1.44.1"))
        self.assertFalse(security.version_in_range("1.44.2", "<= 1.44.1"))

    def test_a_pair_of_clauses_both_apply(self):
        self.assertTrue(security.version_in_range("1.5", ">= 1.0.0, < 2.0.0"))
        self.assertFalse(security.version_in_range("2.0", ">= 1.0.0, < 2.0.0"))
        self.assertFalse(security.version_in_range("0.9", ">= 1.0.0, < 2.0.0"))

    def test_an_exact_pin(self):
        self.assertTrue(security.version_in_range("0.30.0", "= 0.30.0"))
        self.assertFalse(security.version_in_range("0.30.1", "== 0.30.0"))

    def test_an_unparseable_range_is_unknown_not_safe(self):
        for spec in ("", "   ", "1.x - 2.0", "<= ", "~1.2.3"):
            self.assertIsNone(security.version_in_range("1.2.3", spec), spec)

    def test_a_range_with_a_pre_release(self):
        self.assertTrue(security.version_in_range("2.0.0-rc1", "< 2.0.0"))
        self.assertFalse(security.version_in_range("2.0.0", "< 2.0.0"))

    def test_ordering_is_numeric_not_lexical(self):
        self.assertEqual(security.version_compare("1.10", "1.9"), 1)
        self.assertEqual(security.version_compare("v1.2.3", "1.2.3"), 0)

    def test_advisory_applies_delegates_to_the_range(self):
        advisory = {"vulnerable_version_range": "<= 1.44.1"}
        self.assertTrue(security.advisory_applies(advisory, "1.44.1"))
        self.assertIsNone(security.advisory_applies({}, "1.44.1"))


class UpdateService(unittest.TestCase):
    def test_errors_and_kept_back_lines_are_kept(self):
        text = (
            "2026-11-11 06:00:00,000 INFO Starting unattended upgrades script\n"
            "2026-11-11 06:00:01,000 ERROR An error occurred\n"
            "2026-11-11 06:00:02,000 INFO Packages that are kept back: linux-image\n"
        )
        state = security.unattended_upgrades_state(text, 0.5)
        self.assertEqual(len(state["errors"]), 1)
        self.assertEqual(len(state["kept_back"]), 1)
        self.assertEqual(state["stamp_age_days"], 0.5)

    def test_a_missing_log_is_empty_not_an_error(self):
        state = security.unattended_upgrades_state("", None)
        self.assertEqual(state, {"errors": [], "kept_back": [], "stamp_age_days": None})

    def test_needrestart_exit_codes(self):
        self.assertEqual(security.parse_needrestart(0), "ok")
        self.assertEqual(security.parse_needrestart(1), "warning")
        self.assertEqual(security.parse_needrestart(2), "critical")
        self.assertEqual(security.parse_needrestart(127), "unknown")


class StatusMerge(unittest.TestCase):
    def test_a_failed_run_keeps_the_last_success(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "status.json"
            security.write_status(
                {"target": "staging.example", "result": "ok", "last_success": "2026-11-10T03:00:00+00:00"},
                path,
            )
            document = security.write_status({"result": "failed", "error": "debsecan: HTTP 404"}, path)
            self.assertEqual(document["result"], "failed")
            self.assertEqual(document["last_success"], "2026-11-10T03:00:00+00:00")
            self.assertEqual(json.loads(path.read_text())["error"], "debsecan: HTTP 404")

    def test_the_scheduled_sub_object_is_merged_not_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "status.json"
            security.write_scheduled({"last_result": "ok", "last_pass": "2026-11-10T03:00:00+00:00"}, path)
            document = security.write_scheduled({"last_result": "failed"}, path)
            self.assertEqual(document["scheduled"]["last_result"], "failed")
            self.assertEqual(document["scheduled"]["last_pass"], "2026-11-10T03:00:00+00:00")

    def test_a_record_that_does_not_exist_reads_as_empty(self):
        self.assertEqual(security.read_status(pathlib.Path("/nonexistent/status.json")), {})


class Codename(unittest.TestCase):
    def test_the_codename_is_read_from_os_release(self):
        with tempfile.NamedTemporaryFile("w", suffix=".release", delete=False) as handle:
            handle.write('PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nVERSION_CODENAME=trixie\n')
            path = pathlib.Path(handle.name)
        try:
            self.assertEqual(security.read_codename(path), "trixie")
        finally:
            path.unlink()

    def test_the_file_is_optional(self):
        self.assertIsNone(security.read_codename(pathlib.Path("/nonexistent/os-release")))


class Counts(unittest.TestCase):
    def test_the_counts_separate_fixed_unfixed_and_needs_review(self):
        findings = [
            {"kind": "package", "fixed": True},
            {"kind": "package", "fixed": True},
            {"kind": "package", "fixed": False},
            {"kind": "advisory", "applies": False},
            {"kind": "advisory", "applies": None},
        ]
        counts = security.summarise(findings, {"pending_security": [1, 2]})
        self.assertEqual(
            counts,
            {
                "fixed": 2, "unfixed": 1, "advisories": 2, "applies": 0,
                "needs_review": 1, "version_mismatch": 0, "pending_security": 2,
                "actionable": 2,
            },
        )

    def test_what_pages_is_what_a_person_could_act_on(self):
        findings = [
            {"kind": "package", "fixed": False},
            {"kind": "advisory", "applies": None},
            {"kind": "advisory", "applies": True},
            {"kind": "version-mismatch"},
        ]
        counts = security.summarise(findings, {"pending_security": []})
        self.assertEqual(counts["actionable"], 2)


class DryRun(unittest.TestCase):
    def test_a_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "status.json"
            original = security.STATUS_FILE
            security.STATUS_FILE = path
            try:
                code = security.cmd_run(
                    {"target": "staging.example", "watch": [], "images": "not watched"},
                    scheduled=False, dry_run=True,
                )
            finally:
                security.STATUS_FILE = original
            self.assertEqual(code, 0)
            self.assertFalse(path.exists())


class ThePushTokenStaysOutOfGitHub(unittest.TestCase):
    """`app_checks` must never receive the prober's token.

    Regression, 2026-11-13: `cmd_run` passed `load_token()` — the *push* token
    from `/etc/fleet-monitor/push.env` — into the advisory fetch, which sets it
    as a bearer on api.github.com. GitHub answers 401 to a bearer it does not
    know, so every `repo` entry became a failed source and the whole run failed.
    `staging` hid it because it watches nothing; `dev` found it on the canary.
    """

    def test_the_advisory_fetch_is_unauthenticated_and_the_push_still_is_not(self):
        seen = {}

        def fake_app_checks(scope, token):
            seen["advisory_token"] = token
            return {"findings": [], "sources": {}}

        def fake_post(url, token, success, reason):
            seen["push_token"] = token

        host = {
            "findings": [],
            "sources": {},
            "codename": "trixie",
            "pending_security": [],
            "update_service": {},
            "needrestart": None,
            "reboot_packages": [],
        }
        scope = {
            "target": "dev.example.com",
            "security_url": "https://example.invalid/external",
            "watch": [{"name": "gatus", "feed": "repo", "repo": "TwiN/gatus", "version": "5.38.0"}],
        }
        originals = (
            security.app_checks,
            security.host_checks,
            security.load_token,
            security.post_result,
            security.write_status,
        )
        security.app_checks = fake_app_checks
        security.host_checks = lambda scope: dict(host)
        security.load_token = lambda *args, **kwargs: "PUSH-TOKEN"
        security.post_result = fake_post
        security.write_status = lambda patch, path=None: dict(patch)
        try:
            code = security.cmd_run(scope, scheduled=False, dry_run=False)
        finally:
            (
                security.app_checks,
                security.host_checks,
                security.load_token,
                security.post_result,
                security.write_status,
            ) = originals

        self.assertEqual(code, 0)
        self.assertIsNone(seen["advisory_token"])
        self.assertEqual(seen["push_token"], "PUSH-TOKEN")


if __name__ == "__main__":
    unittest.main()
