"""The rebuild order is an artifact an operator follows, so it is checked like one.

`docs/runbooks/recovery.md` lists the stages that rebuild a host from nothing. It
went four stages stale between M3 and 2026-11-13 — `shelter`, `upgrade_policy`,
`monitor_pusher` and `security` were all missing — because the prose and the
directory of deploy files were never compared by anything.

These tests compare them. A new deploy file has to be decided about: a stage of the
order, a stage the declaration selects for one target, or an entry in `EXCLUDED`
with the reason it is not a rebuild stage. That decision is cheap here and
expensive in an incident.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNBOOK = ROOT / "docs" / "runbooks" / "recovery.md"
DEPLOY = ROOT / "deploy"

#: Deploy files that are deliberately not stages of a rebuild, and why. The reason
#: is the point: an exclusion without one is a file somebody forgot.
EXCLUDED = {
    "retire": "it deletes, gated on the pre-retirement archives; a rebuild has "
              "nothing to delete yet",
    "reboot": "an operation with its own preflight, not a stage of constituting a host",
    "upgrade_now": "one-off backlog clearance (M7); a rebuilt host starts current",
    "zeno": "it publishes a build made on the operator's workstation; the release tree "
            "is captured and restored like proposal-site's, and the file refuses without it "
            "(docs/runbooks/zeno.md)",
}

#: `deploy/<name>.py`, the only way a deploy file is ever named in the runbook.
NAMED = re.compile(r"deploy/([a-z_]+)\.py")


def on_disk() -> set[str]:
    return {path.stem for path in DEPLOY.glob("*.py")}


def sections() -> tuple[str, str, str]:
    """The order's prose, its exclusion table, and the command block.

    Split because they answer different questions. The prose and the commands are
    both instructions and must agree; the table is a claim about what the order
    omits, so it must name things the instructions do not.
    """
    text = RUNBOOK.read_text()
    start = text.index("## The order, and why it is the order")
    end = text.index("\n## ", start + 1)
    order = text[start:end]
    prose, _, table = order.partition("| Deploy file |")

    host = text[text.index("## A host") :]
    fences = re.findall(r"```bash\n(.*?)```", host, re.S)
    block = next((fence for fence in fences if "deploy/etckeeper.py" in fence), "")
    return prose, table, block


class EveryDeployFileIsDecided(unittest.TestCase):
    def test_a_deploy_file_is_a_stage_or_an_exclusion(self):
        prose, table, block = sections()
        named = set(NAMED.findall(prose)) | set(NAMED.findall(table)) | set(NAMED.findall(block))
        undecided = sorted(on_disk() - named - set(EXCLUDED))
        self.assertEqual(
            undecided,
            [],
            "these deploy files are neither a stage of the rebuild order in "
            f"docs/runbooks/recovery.md nor an entry in EXCLUDED here: {undecided}",
        )

    def test_an_exclusion_still_exists_and_says_why(self):
        present = on_disk()
        for name, reason in EXCLUDED.items():
            self.assertIn(name, present, f"EXCLUDED names {name}, which no longer exists")
            self.assertTrue(reason.strip(), f"EXCLUDED[{name!r}] carries no reason")

    def test_a_stage_in_the_prose_is_in_the_commands(self):
        prose, _, block = sections()
        only_prose = sorted(set(NAMED.findall(prose)) - set(NAMED.findall(block)))
        self.assertEqual(
            only_prose,
            [],
            "named in the order but absent from the command block, so an operator "
            f"following only the commands would skip it: {only_prose}",
        )

    def test_a_stage_in_the_commands_is_in_the_prose(self):
        prose, _, block = sections()
        only_commands = sorted(set(NAMED.findall(block)) - set(NAMED.findall(prose)))
        self.assertEqual(
            only_commands,
            [],
            f"run by the commands with no stage in the order explaining it: {only_commands}",
        )

    def test_the_command_block_was_found(self):
        # A renamed heading or a changed fence would silently empty every check
        # above, because an empty set difference is a passing assertion.
        _, _, block = sections()
        self.assertIn("deploy/etckeeper.py", block)
        self.assertGreaterEqual(len(NAMED.findall(block)), 10)


if __name__ == "__main__":
    unittest.main()
