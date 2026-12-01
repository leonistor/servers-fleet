"""The contract's words are the fleet's words.

`openspec/specs/**` is the contract: the requirements and scenarios every change is
measured against. `stacks-contract` (2026-11-23) reworded it to the fleet's
vocabulary — target / stack / app / instrument, with "server", "machine", "box" and
"tool" kept as English or as technical vocabulary (`docs/BRIEF.md` D46-D49) — and
left 53 lines where a retired word stays on purpose: fourteen frozen scenario names
the archive will not let a delta rename, kept English, software roles, hostnames, and
the path `/srv/tools`. Those lines are `ALLOWED` below, each with the reason it is
there, and each traced to the archived design's D-2 or D-3.

A hit outside `ALLOWED` is a word that reached the contract unnoticed, and the fix is
the fleet's noun.

Two things make this more than a grep. The allow-list matches **text, not line
numbers**: entries are searched in each file's whitespace-normalised text, so editing
around a permitted line never breaks the check and renumbering never does. And an
entry that matches nothing is a failure — a check whose allow-list has drifted out of
step reads as coverage while covering nothing. `test_the_check_bites` exercises both
directions on a temporary copy.
"""

import pathlib
import re
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
SPECS = REPO / "openspec" / "specs"

# `boxes?` would match "boxe"/"boxes" and never "box" — the bug that hid eleven hits
# from the briefs that produced `stacks-contract`. Bare `box` gets its own alternative.
RETIRED = re.compile(r"\b(tools?|servers?|machines?|boxes|box)\b", re.IGNORECASE)
WHITESPACE = re.compile(r"\s+")

# Every phrase below permits one reason's worth of retired word. A new line here is a
# decision; a hit with no entry is a defect. Ordered by the reason, not by the file.
ALLOWED = [
    # Frozen scenario names: the archive matches a MODIFIED block by scenario name, so a
    # delta cannot rename one (stacks-contract design D-3).
    ("Scenario: A box has an exposed listener and a healthy backup", "frozen scenario name (D-3)"),
    ("Scenario: A box nobody decided about", "frozen scenario name (D-3)"),
    ("Scenario: A box stops talking", "frozen scenario name (D-3)"),
    ("Scenario: A box that runs no pusher", "frozen scenario name (D-3)"),
    ("Scenario: A home box has no firewall", "frozen scenario name (D-3)"),
    ("Scenario: A node is not a machine", "frozen scenario name (D-3)"),
    ("Scenario: A scratch box claims the role", "frozen scenario name (D-3)"),
    ("Scenario: The box reboots", "frozen scenario name (D-3)"),
    ("Scenario: The box was asleep", "frozen scenario name (D-3)"),
    ("Scenario: The customer box reboots", "frozen scenario name (D-3)"),
    ("Scenario: The operator's machine is lost", "frozen scenario name (D-3)"),
    ("Scenario: The scope of a box with no deployments", "frozen scenario name (D-3)"),
    ("Scenario: The server is observed", "frozen scenario name (D-3)"),
    ("Scenario: The server's scope is rendered", "frozen scenario name (D-3)"),
    # Kept English (stacks-contract design D-2): the words survive as English.
    ("a clone from a machine that does not have the operator's copy", "English: any computer (D-2)"),
    ("a lost operator machine", "English: the operator's Mac (D-2)"),
    ("a path on a machine", "English: a filesystem path, not a fleet noun (D-2)"),
    ("another machine on the LAN", "English: any LAN device; 'target' would narrow it (D-2)"),
    ("booted as a working machine", "English: the test-bed base image is not a target (D-2)"),
    ("commits exist on the lost machine", "English: the operator's Mac (D-2)"),
    ("machine-readable", "English: a data format, not a machine (D-2)"),
    ("off-box", "English idiom: not on that machine (D-2)"),
    ("the operator's machine", "English: the operator's Mac is not a fleet target (D-2)"),
    # Software roles and identifiers.
    ("# git-server Specification", "capability name, an identifier"),
    ("# server-inventory Specification", "capability name the owner kept (D-1)"),
    ("A clone from the server", "the git-server role's shorthand"),
    ("SSH-only server", "software role"),
    ("git server", "software role"),
    ("git-server", "software role, naming its own capability"),
    ("recoverable from the server", "the git-server role's shorthand"),
    ("storefront.example.com", "hostname literal"),
    ("the operator's own machine", "English: the operator's Mac (D-2)"),
    ("to the server", "the git-server role's shorthand"),
    # A path on a target, kept on purpose (stacks-sweep D-2).
    ("/srv/tools", "the target's directory keeps its former name (D-2)"),
    # The guard's own requirement names the words it forbids, and its scenario shows one.
    ("`tool(s)`, `server(s)`, `machine(s)`, `box(es)`", "the guard listing what it forbids"),
    ("uses `server` as the fleet's noun for a machine", "the guard's example of a violation"),
]


def _normalise(raw: str) -> tuple[str, list[int]]:
    """The text with every whitespace run collapsed, and each index's raw offset.

    Collapsing is what lets an allowed phrase span a line break — a phrase broken
    across two lines is the same phrase — while the offset list keeps line numbers
    reportable.
    """
    text: list[str] = []
    offsets: list[int] = []
    index = 0
    while index < len(raw):
        if raw[index].isspace():
            end = index
            while end < len(raw) and raw[end].isspace():
                end += 1
            text.append(" ")
            offsets.append(index)
            index = end
        else:
            text.append(raw[index])
            offsets.append(index)
            index += 1
    return "".join(text), offsets


def check(specs_dir: pathlib.Path, allowed: list[tuple[str, str]]) -> list[str]:
    """Every unrecorded retired noun in the corpus, and every stale allow-list entry."""
    problems: list[str] = []
    matched: set[str] = set()
    for path in sorted(specs_dir.rglob("*.md")):
        raw = path.read_text()
        text, offsets = _normalise(raw)
        spans: list[tuple[int, int]] = []
        for phrase, _reason in allowed:
            for found in re.finditer(re.escape(phrase), text, re.IGNORECASE):
                spans.append((found.start(), found.end()))
                matched.add(phrase)
        for hit in RETIRED.finditer(text):
            if any(start <= hit.start() and hit.end() <= end for start, end in spans):
                continue
            line = raw.count("\n", 0, offsets[hit.start()]) + 1
            where = path.relative_to(specs_dir).as_posix()
            problems.append(f"{where}:{line}: {hit.group(0)}")
    for phrase, _reason in allowed:
        if phrase not in matched:
            problems.append(f"stale allow-list entry, matches nothing: {phrase!r}")
    return problems


class VocabularyTest(unittest.TestCase):
    def test_every_allow_list_entry_says_why(self):
        for phrase, reason in ALLOWED:
            self.assertTrue(reason.strip(), f"no reason given for {phrase!r}")

    def test_the_contract_has_no_unrecorded_retired_noun(self):
        problems = check(SPECS, ALLOWED)
        self.assertEqual(
            [],
            problems,
            "the contract uses a retired word the allow-list does not permit — write the "
            "fleet's noun, or add the phrase to ALLOWED with its reason:\n  "
            + "\n  ".join(problems),
        )

    def test_the_check_bites(self):
        """A hit with no entry fails, and an entry with no hit fails too."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "spec.md").write_text("The system SHALL serve from a box.\n")
            self.assertIn("spec.md:1: box", check(root, ALLOWED))

            (root / "spec.md").write_text("The system SHALL serve from a target.\n")
            stale = check(root, ALLOWED)
            self.assertTrue(stale, "a corpus with none of the phrases must report them stale")
            self.assertTrue(all("stale allow-list entry" in p for p in stale))

    def test_an_allowed_phrase_across_a_line_break_is_matched(self):
        """`booted as a working machine` is split by the source's line wrapping."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "spec.md").write_text("It MUST NOT be booted as a working\nmachine.\n")
            allowed = [("booted as a working machine", "test")]
            self.assertEqual([], [p for p in check(root, allowed) if "stale" not in p])


if __name__ == "__main__":
    unittest.main()
