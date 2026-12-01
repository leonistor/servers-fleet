"""The status artefact is a report, so these test the report: the verdict (state, action,
staleness), the shipped list, the summary slice, the heading contract, and the rendered
document. No subprocess and no OpenSpec binary: the renderer is pure by design, and the two
tests that exercise the command replace the only function that reads the tree."""

from __future__ import annotations

import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

import status


def facts(**overrides) -> status.Facts:
    """A tree with one spec and one archive, so a test says only what it is about."""
    base = dict(
        capabilities=(status.Capability(id="one", summary="Does a thing.", requirements=2),),
        shipped=(
            status.Shipped(
                archive="2026-11-16-landed",
                name="landed",
                date=date(2026, 11, 16),
                tasks_done=3,
                tasks_total=3,
                summary="Why.",
            ),
        ),
        in_flight=(),
        valid_specs=1,
        newest_archive="2026-11-16-landed",
    )
    base.update(overrides)
    return status.Facts(**base)


class TheSeal(unittest.TestCase):
    def test_staleness_is_reported_while_a_change_is_in_flight(self):
        """Display priority and enforcement are separate questions: an open change must not
        hide an unreviewed roadmap (design D2)."""
        verdict = status.derive_state(
            in_flight=(status.InFlight(name="open-change", artifacts=(), next_step="—"),),
            roadmap="roadmap_through: 2026-11-16-older\n",
            newest_archive="2026-11-17-newer",
        )

        self.assertEqual(verdict.state, status.IN_FLIGHT)
        self.assertTrue(verdict.stale)
        self.assertIn("2026-11-17-newer", verdict.action)
        self.assertIn("open-change", verdict.action)

    def test_a_second_archive_on_the_same_day_is_stale(self):
        """A date cannot tell two archives apart on one day; a folder name can (design D3)."""
        verdict = status.derive_state(
            in_flight=(),
            roadmap="roadmap_through: 2026-11-16-first\n\n## Next\n\n- `x`\n",
            newest_archive="2026-11-16-second",
        )

        self.assertEqual(verdict.state, status.ROADMAP_STALE)
        self.assertTrue(verdict.stale)

    def test_a_missing_roadmap_through_line_is_stale_with_the_name_to_copy(self):
        verdict = status.derive_state(
            in_flight=(), roadmap="## Next\n\n- `x`\n", newest_archive="2026-11-17-newest"
        )

        self.assertEqual(verdict.state, status.ROADMAP_STALE)
        self.assertTrue(verdict.stale)
        self.assertIn("2026-11-17-newest", verdict.action)

    def test_an_absent_roadmap_is_stale_rather_than_fatal(self):
        verdict = status.derive_state(in_flight=(), roadmap="", newest_archive="2026-11-17-newest")

        self.assertEqual(verdict.state, status.ROADMAP_STALE)
        self.assertIn("2026-11-17-newest", verdict.action)

    def test_the_state_follows_the_roadmaps_sections_once_the_seal_is_current(self):
        current = "roadmap_through: 2026-11-17-newest\n\n"

        for body, expected in (
            ("## Next\n\n", status.NOTHING_ACTIVE),
            ("## Next\n\n- `x`\n", status.READY_TO_OPEN),
            ("## Refused\n\n- a shell\n", status.AWAITING_OWNER),
            ("## Waiting on a measurement\n\n- a drill\n", status.AWAITING_OWNER),
        ):
            with self.subTest(expected=expected):
                verdict = status.derive_state(
                    in_flight=(), roadmap=current + body, newest_archive="2026-11-17-newest"
                )
                self.assertEqual(verdict.state, expected)
                self.assertFalse(verdict.stale)

    def test_a_qualified_heading_still_reaches_its_state(self):
        """A curator may qualify a heading; the state it feeds must not go unreachable (D5)."""
        roadmap = "## Waiting on a measurement or a call\n\n- a drill\n\n## Next\n"

        self.assertEqual(
            status.section_bullets(roadmap, status.WAITING_HEADING), ["a drill"]
        )
        self.assertEqual(status.section_bullets(roadmap, status.NEXT_HEADING), [])

    def test_every_heading_the_code_consults_prefixes_one_in_the_real_roadmap(self):
        """A renamed heading silently disabled a state in the reference implementation. This
        fails at the gate when `ROADMAP.md` is renamed out from under the constants (D5)."""
        headings = [
            line.strip()[3:]
            for line in status.ROADMAP_PATH.read_text(encoding="utf-8").splitlines()
            if line.startswith("## ")
        ]

        for consulted in (status.NEXT_HEADING, status.WAITING_HEADING, status.REFUSED_HEADING):
            self.assertTrue(
                any(heading.startswith(consulted) for heading in headings),
                f"no ROADMAP.md heading starts with {consulted!r}; that state is unreachable",
            )


class TheFacts(unittest.TestCase):
    def test_newest_is_the_last_modified_archive_not_the_highest_name(self):
        """Folder names order only by day, so a later edit to an older archive wins (D3)."""
        changes = [
            {
                "name": "2026-11-15-earlier",
                "archived": True,
                "completedTasks": 1,
                "totalTasks": 1,
                "lastModified": "2026-11-16T09:00:00.000Z",
            },
            {
                "name": "2026-11-10-older",
                "archived": True,
                "completedTasks": 1,
                "totalTasks": 1,
                "lastModified": "2026-11-17T09:00:00.000Z",
            },
            {
                "name": "draft-change",
                "archived": False,
                "completedTasks": 0,
                "totalTasks": 4,
                "lastModified": "2026-11-18T09:00:00.000Z",
            },
        ]

        self.assertEqual(status.newest_archive_name(changes), "2026-11-10-older")

    def test_shipped_lines_are_newest_first_and_drop_the_date_prefix(self):
        proposal = (
            "# Proposal\n\n## Why\n\nAlpha has no status file.\nNobody wrote one.\n\n"
            "## What Changes\n\n- x\n"
        )
        changes = [
            {"name": "2026-11-13-older", "archived": True, "completedTasks": 2, "totalTasks": 2},
            {"name": "2026-11-16-newer", "archived": True, "completedTasks": 3, "totalTasks": 3},
            {
                "name": "not-archived",
                "archived": False,
                "completedTasks": 0,
                "totalTasks": 4,
            },
        ]

        shipped = status.build_shipped(
            changes, {"2026-11-16-newer": status.parse_section(proposal, "Why")}
        )

        self.assertEqual([item.name for item in shipped], ["newer", "older"])
        self.assertEqual(shipped[0].archive, "2026-11-16-newer")
        self.assertEqual(shipped[0].summary, "Alpha has no status file.")
        self.assertEqual(shipped[1].summary, "")

    def test_a_folder_without_a_date_prefix_is_not_shipped(self):
        changes = [{"name": "kept-somewhere", "archived": True, "completedTasks": 1, "totalTasks": 1}]

        self.assertEqual(status.build_shipped(changes, {}), ())

    def test_parse_section_caps_at_a_word_boundary_and_survives_a_missing_section(self):
        self.assertEqual(status.parse_section("# Proposal\n\n## What Changes\n\n- x\n", "Why"), "")

        long = "# Proposal\n\n## Why\n\n" + "word " * 80 + "\n"
        summary = status.parse_section(long, "Why")
        self.assertLessEqual(len(summary), status.SUMMARY_LIMIT + 1)
        self.assertTrue(summary.endswith("…"))
        self.assertFalse(summary[:-1].endswith("wor"))

    def test_a_non_ascii_summary_survives_the_read(self):
        """Prose in this repository is not ASCII; the slice must not depend on the locale."""
        summary = status.parse_section(
            "## Why\n\nThe fleet proves ünïcode — “quoted”. A second sentence.\n", "Why"
        )

        self.assertEqual(summary, "The fleet proves ünïcode — “quoted”.")


class TheReport(unittest.TestCase):
    def test_the_rendered_report_names_the_state_and_counts_what_exists(self):
        verdict = status.Verdict(
            state=status.NOTHING_ACTIVE, action="Nothing is queued.", stale=False
        )

        report = status.render_status(facts(), verdict, datetime(2026, 11, 17, 10, 30))

        self.assertIn("**State: `nothing-active`**", report)
        self.assertIn("2 requirements", report)
        self.assertIn("| `one` | Does a thing. | 2 |", report)
        self.assertIn("1 of 1 specs valid", report)
        self.assertIn("Generated 2026-11-17 10:30", report)
        self.assertIn("do not edit", report)
        self.assertIn("`AGENTS.md`", report)

    def test_a_failed_validate_is_reported_rather_than_deleting_the_report(self):
        verdict = status.Verdict(
            state=status.NOTHING_ACTIVE, action="Nothing is queued.", stale=False
        )

        report = status.render_status(facts(valid_specs=None), verdict, datetime(2026, 11, 17))

        self.assertIn("could not run", report)

    def test_an_unchanged_document_is_not_rewritten(self):
        """The archive step commits the regenerated file, so a run that changes no content must
        leave it alone — otherwise the seal dirties the tree one command later (D6)."""
        first = "body\nGenerated 2026-11-17 10:30\n"
        second = "body\nGenerated 2026-11-17 11:45\n"

        self.assertEqual(status._without_timestamp(first), status._without_timestamp(second))
        self.assertNotEqual(status._without_timestamp(first), status._without_timestamp("other\n"))

    def test_a_pipe_in_prose_does_not_break_the_table(self):
        verdict = status.Verdict(state=status.NOTHING_ACTIVE, action="x | y", stale=False)

        report = status.render_status(
            facts(capabilities=(status.Capability("one", "a | b", 1),)),
            verdict,
            datetime(2026, 11, 17),
        )

        self.assertIn("a \\| b", report)


class TheCommand(unittest.TestCase):
    def run_main(self, tree: status.Facts, roadmap: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as directory:
            roadmap_path = pathlib.Path(directory, "ROADMAP.md")
            roadmap_path.write_text(roadmap, encoding="utf-8")
            status_path = pathlib.Path(directory, "STATUS.md")
            output = io.StringIO()
            with (
                mock.patch.object(status, "gather", return_value=tree),
                mock.patch.object(status, "ROADMAP_PATH", roadmap_path),
                mock.patch.object(status, "STATUS_PATH", status_path),
                contextlib.redirect_stdout(output),
            ):
                code = status.main()
                return code, status_path.read_text(encoding="utf-8")

    def test_a_stale_roadmap_exits_one_and_still_writes_the_report(self):
        code, report = self.run_main(facts(), "roadmap_through: 2026-11-16-older\n")

        self.assertEqual(code, 1)
        self.assertIn("newest archive is `2026-11-16-landed`", report)

    def test_a_current_roadmap_exits_zero(self):
        code, _ = self.run_main(facts(), "roadmap_through: 2026-11-16-landed\n")

        self.assertEqual(code, 0)

    def test_a_missing_cli_is_one_line_and_exit_two(self):
        with (
            mock.patch.object(status.subprocess, "run", side_effect=FileNotFoundError("openspec")),
            contextlib.redirect_stderr(io.StringIO()) as error,
        ):
            code = status.main()

        self.assertEqual(code, 2)
        self.assertIn("not on PATH", error.getvalue())
        self.assertNotIn("Traceback", error.getvalue())

    def test_a_hung_cli_is_exit_two_and_names_the_call(self):
        timeout = status.subprocess.TimeoutExpired(cmd="openspec", timeout=60)
        with (
            mock.patch.object(status.subprocess, "run", side_effect=timeout),
            contextlib.redirect_stderr(io.StringIO()) as error,
        ):
            code = status.main()

        self.assertEqual(code, 2)
        self.assertIn("took longer than", error.getvalue())

    def test_a_non_json_answer_is_exit_two_unless_it_is_the_lenient_call(self):
        done = mock.Mock(returncode=0, stdout="not json", stderr="")
        with (
            mock.patch.object(status.subprocess, "run", return_value=done),
            contextlib.redirect_stderr(io.StringIO()) as error,
        ):
            code = status.main()

        self.assertEqual(code, 2)
        self.assertIn("did not answer with JSON", error.getvalue())

        with mock.patch.object(status.subprocess, "run", return_value=done):
            self.assertIsNone(status._openspec("validate", "--all", lenient=True))

    def test_a_failed_call_in_lenient_mode_is_not_an_exception(self):
        done = mock.Mock(returncode=1, stdout=json.dumps({"items": []}), stderr="invalid")
        with mock.patch.object(status.subprocess, "run", return_value=done):
            self.assertEqual(status._openspec("validate", "--all", lenient=True), {"items": []})


if __name__ == "__main__":
    unittest.main()
