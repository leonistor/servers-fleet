"""The pure parts of `fleet-imagewatch`: parsing, counting, the status merge.

The runner runs on a target, so it is loaded by path rather than imported. Nothing
here touches the network, subprocesses or the real status file. The canned report is
the shape `trivy image --format json` writes: `Results[].Vulnerabilities[]` with a
`Metadata.RepoDigests` entry.
"""

import importlib.util
import pathlib
import unittest

RUNNER = (
    pathlib.Path(__file__).resolve().parent.parent / "deploy" / "scripts" / "fleet_imagewatch.py"
)


def load_runner():
    spec = importlib.util.spec_from_file_location("fleet_imagewatch", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


imagewatch = load_runner()

CANNED = {
    "SchemaVersion": 2,
    "ArtifactName": "ghcr.io/a/one:1.2.3",
    "Metadata": {
        "ImageID": "sha256:abc",
        "RepoDigests": ["ghcr.io/a/one@sha256:def"],
    },
    "Results": [
        {
            "Target": "ghcr.io/a/one:1.2.3 (debian 13.1)",
            "Vulnerabilities": [
                {
                    "VulnerabilityID": "CVE-2024-0001",
                    "PkgName": "openssl",
                    "InstalledVersion": "3.1.0",
                    "FixedVersion": "3.1.1",
                    "Severity": "HIGH",
                    "Title": "overflow",
                },
                {
                    "VulnerabilityID": "CVE-2024-0002",
                    "PkgName": "bash",
                    "InstalledVersion": "5.2",
                    "FixedVersion": "",
                    "Severity": "CRITICAL",
                    "Title": "unfixed",
                },
                {
                    "VulnerabilityID": "CVE-2024-0003",
                    "PkgName": "tzdata",
                    "InstalledVersion": "2024a",
                    "FixedVersion": "2024b",
                    "Severity": "LOW",
                    "Title": "below the watch",
                },
            ],
        }
    ],
}


class ParseTrivy(unittest.TestCase):
    def test_fixed_and_unfixed_are_separated_and_low_is_dropped(self):
        findings, resolved = imagewatch.parse_trivy(CANNED, "one/app", "ghcr.io/a/one:1.2.3")
        self.assertEqual(len(findings), 2)
        fixed, unfixed = findings
        self.assertEqual(fixed["id"], "CVE-2024-0001")
        self.assertEqual(fixed["fixed"], "3.1.1")
        self.assertEqual(fixed["severity"], "high")
        self.assertEqual(fixed["package"], "openssl")
        self.assertIsNone(unfixed["fixed"])
        self.assertEqual(unfixed["severity"], "critical")

    def test_the_resolved_digest_is_reported(self):
        _, resolved = imagewatch.parse_trivy(CANNED, "one/app", "ghcr.io/a/one:1.2.3")
        self.assertEqual(resolved, "ghcr.io/a/one@sha256:def")

    def test_a_report_without_results_is_clean_not_failed(self):
        findings, resolved = imagewatch.parse_trivy({"Results": []}, "one/app", "x:1")
        self.assertEqual(findings, [])
        self.assertIsNone(resolved)

    def test_a_non_object_report_is_a_failure(self):
        with self.assertRaises(imagewatch.SourceError):
            imagewatch.parse_trivy([], "one/app", "x:1")


class Summarise(unittest.TestCase):
    def test_only_fixable_findings_are_actionable(self):
        counts = imagewatch.summarise(
            [{"fixed": "1.2.4"}, {"fixed": None}, {"fixed": None}]
        )
        self.assertEqual(counts["fixed"], 1)
        self.assertEqual(counts["needs_review"], 2)
        self.assertEqual(counts["actionable"], 1)

    def test_a_clean_week_carries_no_digest(self):
        counts = imagewatch.summarise([])
        self.assertEqual(counts["actionable"], 0)
        self.assertEqual(imagewatch.digest_reason(counts), "")

    def test_an_actionable_week_is_marked_as_a_report(self):
        reason = imagewatch.digest_reason({"actionable": 2, "fixed": 2, "needs_review": 1})
        self.assertTrue(reason.startswith("report: "), reason)
        self.assertIn("2 fixable image findings", reason)
        self.assertTrue(imagewatch.failed_reason("x").startswith("failed:"))


class DbUpdatedAt(unittest.TestCase):
    def test_the_build_date_is_read_from_the_metadata(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "metadata.json"
            path.write_text('{"UpdatedAt": "2026-12-08T06:00:00Z"}')
            self.assertEqual(
                imagewatch.db_updated_at(path), "2026-12-08T06:00:00Z"
            )

    def test_a_missing_metadata_file_is_none_not_an_error(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(
                imagewatch.db_updated_at(pathlib.Path(directory) / "metadata.json")
            )

    def test_a_stale_database_fails_the_run(self):
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as directory:
            status = pathlib.Path(directory) / "status.json"
            metadata = pathlib.Path(directory) / "metadata.json"
            metadata.write_text('{"UpdatedAt": "2020-01-01T00:00:00Z"}')
            with mock.patch.object(imagewatch, "STATUS_FILE", status), mock.patch.object(
                imagewatch, "DB_METADATA", metadata
            ), mock.patch.object(
                imagewatch, "refresh_db", lambda: None
            ), mock.patch.object(
                imagewatch, "trivy_version", lambda: "v0.0.0"
            ), mock.patch.object(
                imagewatch, "scan_image", lambda ref: {"Results": []}
            ):
                scope = {
                    "target": "alpha",
                    "images": [{"name": "one/app", "ref": "x:1"}],
                }
                self.assertEqual(
                    imagewatch.cmd_run(scope, scheduled=False, dry_run=False), 1
                )
                document = imagewatch.read_status(status)
                self.assertEqual(document["result"], "failed")
                self.assertIn("days old", document["error"])


class DryRun(unittest.TestCase):
    def test_the_dry_run_prints_the_plan_and_touches_nothing(self):
        scope = {
            "target": "alpha",
            "images": [{"name": "one/app", "ref": "ghcr.io/a/one:1.2.3"}],
            "imagewatch_url": "https://example.invalid/push",
        }
        self.assertEqual(imagewatch.cmd_run(scope, scheduled=False, dry_run=True), 0)

    def test_an_empty_scope_skips_the_refresh(self):
        import io
        from contextlib import redirect_stdout

        buffer = io.StringIO()
        scope = {"target": "alpha", "images": []}
        with redirect_stdout(buffer):
            self.assertEqual(imagewatch.cmd_run(scope, scheduled=False, dry_run=True), 0)
        self.assertIn("skipped (no images in scope)", buffer.getvalue())


class StatusMerge(unittest.TestCase):
    def test_a_failed_run_keeps_the_last_success(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "status.json"
            imagewatch.write_status(
                {"last_success": "2026-01-01T00:00:00+00:00", "result": "ok"}, path
            )
            document = imagewatch.write_status({"result": "failed", "error": "x"}, path)
            self.assertEqual(document["last_success"], "2026-01-01T00:00:00+00:00")
            self.assertEqual(document["result"], "failed")


if __name__ == "__main__":
    unittest.main()
