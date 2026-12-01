"""Contract tests for the etckeeper fact's probe, and the autocommit branches.

The fact's `command` is the one string `observe.py` ships to every target, so its
contract matters on its own: unprivileged and strictly read-only, because
`observe.py` is allowed to assign nothing but reads. The parse branches here
cover the autocommit outcomes the full-sample test in `test_facts.py` does not
exercise.
"""

import unittest

import facts


class EtckeeperProbeContract(unittest.TestCase):
    def test_probe_is_unprivileged(self):
        self.assertFalse(facts.EtckeeperState.needs_root)

    def test_probe_contains_only_reads(self):
        command = facts.EtckeeperState.command
        for probe in (
            "command -v etckeeper",
            "-d /etc/.git",
            "git -C /etc log -1",
            "systemctl is-active etckeeper.timer",
            "-f /etc/cron.daily/etckeeper",
        ):
            self.assertIn(probe, command)
        # A write redirection with a space in front of the target, an install,
        # or an enable/commit would make the observation change state.
        for write in ("> ", "apt ", "etckeeper commit", "systemctl enable", "mkdir"):
            self.assertNotIn(write, command, f"{write!r} must not appear in a read-only probe")

    def test_probe_speaks_in_markers(self):
        command = facts.EtckeeperState.command
        for marker in (
            "__HAS_ETCKEEPER__",
            "__NO_ETCKEEPER__",
            "__REPO__",
            "__COMMIT__",
            "__AUTOCOMMIT_TIMER__",
            "__AUTOCOMMIT_CRON__",
            "__AUTOCOMMIT_NONE__",
        ):
            self.assertIn(marker, command)


class EtckeeperAutocommit(unittest.TestCase):
    def test_cron_daily_when_timer_is_inactive(self):
        got = facts.EtckeeperState().process(
            ["__HAS_ETCKEEPER__", "__REPO__", "__AUTOCOMMIT_CRON__"]
        )
        self.assertEqual(got["autocommit"], "cron.daily")

    def test_none_when_neither_timer_nor_cron(self):
        got = facts.EtckeeperState().process(
            ["__HAS_ETCKEEPER__", "__AUTOCOMMIT_NONE__"]
        )
        self.assertEqual(got["autocommit"], "none")

    def test_timer_wins_over_cron_daily(self):
        got = facts.EtckeeperState().process(
            ["__HAS_ETCKEEPER__", "__AUTOCOMMIT_CRON__", "__AUTOCOMMIT_TIMER__"]
        )
        self.assertEqual(got["autocommit"], "timer")

    def test_installed_but_truncated_probe_does_not_invent_a_mechanism(self):
        got = facts.EtckeeperState().process(["__HAS_ETCKEEPER__", "__REPO__"])
        self.assertTrue(got["installed"])
        self.assertIsNone(got["last_commit"])
        self.assertEqual(got["autocommit"], "unknown")


if __name__ == "__main__":
    unittest.main()
