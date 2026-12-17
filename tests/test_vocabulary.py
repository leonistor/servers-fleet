"""The contract's words are the fleet's words.

The standard lives in ``vocabulary.json`` and is checked with ``vocab check`` and
``vocab table --check`` (the same commands ``scripts/vocab-guard.sh`` runs). The CLI is
pre-release, so this suite test skips when neither a ``vocab`` on PATH nor a local
``VOCAB_REPO`` checkout (default ``/Users/leo/work/vocab``) is available.
"""

import os
import pathlib
import shutil
import subprocess
import sys
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent


def _vocab_command() -> list[str] | None:
    if shutil.which("vocab"):
        return ["vocab"]
    repo = pathlib.Path(os.environ.get("VOCAB_REPO", "/Users/leo/work/vocab"))
    if (repo / "src" / "cli.ts").is_file() and shutil.which("bun"):
        return ["bun", str(repo / "src" / "cli.ts")]
    return None


class VocabularyTest(unittest.TestCase):
    def test_check_and_table(self):
        command = _vocab_command()
        if command is None:
            self.skipTest("vocab CLI not available (pre-release; set VOCAB_REPO or install vocab)")
        for args in (
            ["check", "--config", "vocabulary.json"],
            ["table", "--check", "AGENTS.md", "--config", "vocabulary.json"],
        ):
            result = subprocess.run(command + args, cwd=REPO, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_allow_entries_carry_reasons(self):
        import json

        config = json.loads((REPO / "vocabulary.json").read_text())
        for entry in config["allow"]:
            self.assertTrue(entry.get("reason", "").strip(), f"no reason given for {entry.get('phrase')!r}")


if __name__ == "__main__":
    unittest.main()
