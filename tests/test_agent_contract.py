"""The agent contract in AGENTS.md must cover every requirement in the spec.

This is the check task 4.1 asks for: each requirement in
specs/agent-contract/spec.md maps to a stated section, so a spec change that
nobody wrote down fails a test instead of silently escaping the instructions.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = ROOT / "openspec/specs/agent-contract/spec.md"
AGENTS = ROOT / "AGENTS.md"


def requirement_names(path: pathlib.Path) -> list[str]:
    text = path.read_text()
    return [m.group(1).strip() for m in re.finditer(r"^### Requirement: (.+)$", text, re.M)]


def section_headings(path: pathlib.Path) -> list[str]:
    text = path.read_text()
    return [m.group(1).strip().lower() for m in re.finditer(r"^## (.+)$", text, re.M)]


class ContractCoverage(unittest.TestCase):
    def test_the_spec_has_requirements_to_cover(self):
        self.assertEqual(len(requirement_names(SPEC)), 9)

    def test_every_requirement_has_a_section_in_agents_md(self):
        headings = section_headings(AGENTS)
        missing = [name for name in requirement_names(SPEC) if name.lower() not in headings]
        self.assertEqual(missing, [], f"AGENTS.md does not state: {missing}")

    def test_agents_md_states_the_customer_gate_in_words(self):
        text = AGENTS.read_text().lower()
        self.assertIn("explicit", text)
        self.assertIn("reaction is not approval", text)

    def test_agents_md_states_the_canary_rule(self):
        self.assertIn("canary", AGENTS.read_text().lower())

    def test_agents_md_forbids_calling_a_registrar_api(self):
        self.assertIn("registrar api", AGENTS.read_text().lower())

    def test_skill_points_at_the_repository_and_the_gate(self):
        skill = (ROOT / "skill/SKILL.md").read_text()
        self.assertIn("~/work/servers-fleet", skill)
        self.assertIn("approval", skill.lower())
        self.assertIn("registrar API", skill)


if __name__ == "__main__":
    unittest.main()
