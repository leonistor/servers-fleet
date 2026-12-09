"""The reboot cadence: the declaration, the render, and the decision on a target.

Two halves, both offline. `reboot_policy` reads `surface.REBOOT` and returns text —
the scope a target receives, its `OnCalendar`, and the plan a reviewer reads. The
runner (`deploy/scripts/fleet_reboot`) is loaded by path and its `decide` is proved
against every refusal, because a timer that reboots a target for the wrong reason is
the one failure this change exists to prevent.
"""

import importlib.machinery
import importlib.util
import json
import pathlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import reboot_policy
import surface

REPO = pathlib.Path(__file__).resolve().parent.parent
RUNNER = REPO / "deploy" / "scripts" / "fleet_reboot"


def load_runner():
    # The runner is installed without a `.py` suffix, so it needs a loader named
    # explicitly rather than the extension-guessing path.
    loader = importlib.machinery.SourceFileLoader("fleet_reboot", str(RUNNER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


runner = load_runner()

NOW = datetime(2026, 12, 8, 1, 0, tzinfo=timezone.utc)


def declaration(**overrides):
    """The real declaration with one field changed, for the refusal tests."""
    copy = json.loads(json.dumps(surface.REBOOT))
    copy.update(overrides)
    return copy


class TheDeclaration(unittest.TestCase):
    def test_the_fleet_validates(self):
        surface.validate_reboot()

    def test_every_declared_target_reboots_itself_or_says_why_not(self):
        excluded = set(surface.REBOOT["excluded"])
        scheduled = set(surface.reboot_scheduled())
        self.assertEqual(excluded & scheduled, set(), "a target cannot be both")
        self.assertEqual(excluded | scheduled, set(surface.TARGETS))

    def test_the_customer_target_never_reboots_itself(self):
        self.assertIn("storefront.example.com", surface.REBOOT["excluded"])
        self.assertNotIn("storefront.example.com", surface.reboot_scheduled())

    def test_the_order_puts_the_disposable_target_first(self):
        order = surface.reboot_scheduled()
        risks = [surface.TARGETS[name]["risk"] for name in order]
        self.assertEqual(risks[0], "scratch")
        self.assertEqual(risks, sorted(risks, key=surface.REBOOT_RISK_ORDER.index))

    def test_the_order_is_stable(self):
        self.assertEqual(surface.reboot_scheduled(), surface.reboot_scheduled())

    def test_offsets_are_a_quarter_hour_apart_in_order(self):
        order = surface.reboot_scheduled()
        for index, name in enumerate(order):
            self.assertEqual(surface.reboot_slot_minutes(name),
                             index * surface.REBOOT["step_minutes"])

    def test_a_target_with_no_slot_is_refused_a_slot_lookup(self):
        with self.assertRaises(surface.InventoryError):
            surface.reboot_slot_minutes("storefront.example.com")


class Refusals(unittest.TestCase):
    def test_an_exclusion_naming_an_undeclared_target(self):
        bad = declaration(excluded={"nowhere.example": "a reason"})
        with self.assertRaises(surface.InventoryError):
            surface.validate_reboot(reboot=bad)

    def test_an_exclusion_without_a_reason(self):
        bad = declaration(excluded={"home.example": "  ",
                                    "storefront.example.com": "reason"})
        with self.assertRaises(surface.InventoryError):
            surface.validate_reboot(reboot=bad)

    def test_a_customer_target_that_is_not_excluded(self):
        bad = declaration(excluded={"home.example": "a reason"})
        with self.assertRaises(surface.InventoryError) as caught:
            surface.validate_reboot(reboot=bad)
        # The message says both what is wrong and why a customer target is special.
        self.assertIn("approval in words", str(caught.exception))

    def test_a_target_whose_risk_class_schedules_nothing(self):
        targets = dict(surface.TARGETS)
        targets["orphan.example"] = {"risk": "customer"}
        with self.assertRaises(surface.InventoryError):
            surface.validate_reboot(targets=targets, reboot=declaration())

    def test_a_weekday_that_does_not_exist(self):
        bad = declaration(window={**surface.REBOOT["window"], "weekday": "Funday"})
        with self.assertRaises(surface.InventoryError):
            surface.validate_reboot(reboot=bad)

    def test_a_window_that_ends_before_it_starts(self):
        bad = declaration(window={**surface.REBOOT["window"], "start": "05:00",
                                  "end": "03:00"})
        with self.assertRaises(surface.InventoryError):
            surface.validate_reboot(reboot=bad)

    def test_offsets_longer_than_the_window(self):
        bad = declaration(step_minutes=90)
        with self.assertRaises(surface.InventoryError):
            surface.validate_reboot(reboot=bad)

    def test_a_threshold_that_is_not_hours(self):
        for value in (0, -1, "120", 24 * 31):
            with self.assertRaises(surface.InventoryError, msg=repr(value)):
                surface.validate_reboot(reboot=declaration(threshold_hours=value))


class TheRender(unittest.TestCase):
    def test_the_calendar_carries_the_window_the_offset_and_the_zone(self):
        window = surface.REBOOT["window"]
        self.assertEqual(reboot_policy.on_calendar("staging.example"),
                         f"{window['weekday']} *-*-* {window['start']}:00 {window['zone']}")
        self.assertEqual(reboot_policy.on_calendar("vault.example"),
                         f"{window['weekday']} *-*-* 03:45:00 {window['zone']}")

    def test_the_scope_round_trips_as_json(self):
        text = reboot_policy.render_scope("dev.example.com", units=["gatus.service"])
        document = json.loads(text)
        self.assertEqual(document["target"], "dev.example.com")
        self.assertEqual(document["threshold_hours"], surface.REBOOT["threshold_hours"])
        self.assertEqual(document["units"], ["gatus.service"])
        self.assertTrue(document["on_calendar"].endswith(surface.REBOOT["window"]["zone"]))
        self.assertTrue(text.endswith("\n"))

    def test_the_plan_names_the_window_the_order_and_the_exclusions(self):
        text = reboot_policy.describe()
        self.assertIn(surface.REBOOT["window"]["start"], text)
        self.assertIn(surface.REBOOT["window"]["zone"], text)
        for name in surface.reboot_scheduled():
            self.assertIn(name, text)
        for name in surface.REBOOT["excluded"]:
            self.assertIn(name, text)

    def test_no_timer_is_rendered_for_an_unscheduled_target(self):
        with self.assertRaises(surface.InventoryError):
            reboot_policy.on_calendar("storefront.example.com")


class TheDecision(unittest.TestCase):
    THRESHOLD = 120

    def decide(self, **overrides):
        fields = {"age_hours": 130.0, "threshold_hours": self.THRESHOLD,
                  "host_ok": True, "rebooted_hours_ago": None}
        fields.update(overrides)
        return runner.decide(**fields)

    def test_an_old_flag_on_a_healthy_target_reboots(self):
        should, reason = self.decide()
        self.assertTrue(should)
        self.assertIn("rebooting", reason)

    def test_no_flag_never_reboots(self):
        should, reason = self.decide(age_hours=None)
        self.assertFalse(should)
        self.assertIn("no pending reboot", reason)

    def test_a_young_flag_waits(self):
        should, reason = self.decide(age_hours=119.0)
        self.assertFalse(should)
        self.assertIn("threshold is 120h", reason)

    def test_a_target_in_trouble_does_not_reboot(self):
        should, reason = self.decide(host_ok=False)
        self.assertFalse(should)
        self.assertIn("already reporting a problem", reason)

    def test_a_reboot_inside_the_cooldown_declines(self):
        should, reason = self.decide(rebooted_hours_ago=2.0)
        self.assertFalse(should)
        self.assertIn("cooldown", reason)

    def test_the_cooldown_ends(self):
        should, _ = self.decide(rebooted_hours_ago=21.0)
        self.assertTrue(should)


class Run(unittest.TestCase):
    """`cmd_run`: what it writes, what it never does twice, and what it never sends."""

    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root = pathlib.Path(handle.name)
        self.flag = self.root / "reboot-required"
        self.state = self.root / "state.json"
        self.scope = {"target": "staging.example", "threshold_hours": 120,
                      "flag": str(self.flag), "state_file": str(self.state),
                      "units": []}

    def age_the_flag(self, hours: float) -> None:
        self.flag.write_text("")
        moment = NOW.timestamp() - hours * 3600
        import os

        os.utime(self.flag, (moment, moment))

    def test_a_young_flag_declines_and_records_the_reason(self):
        self.age_the_flag(6)
        with mock.patch.object(runner, "now", return_value=NOW), \
             mock.patch.object(runner, "host_state", return_value=(True, "")), \
             mock.patch.object(runner.subprocess, "run") as systemctl:
            self.assertEqual(runner.cmd_run(self.scope, dry_run=False), 0)
        systemctl.assert_not_called()
        state = json.loads(self.state.read_text())
        self.assertEqual(state["last_decision"]["decision"], "declined")

    def test_a_dry_run_writes_nothing_and_reboots_nothing(self):
        self.age_the_flag(200)
        with mock.patch.object(runner, "now", return_value=NOW), \
             mock.patch.object(runner, "host_state", return_value=(True, "")), \
             mock.patch.object(runner.subprocess, "run") as systemctl:
            self.assertEqual(runner.cmd_run(self.scope, dry_run=True), 0)
        systemctl.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_an_old_flag_reboots_once_and_records_the_attempt(self):
        self.age_the_flag(200)
        with mock.patch.object(runner, "now", return_value=NOW), \
             mock.patch.object(runner, "host_state", return_value=(True, "")), \
             mock.patch.object(runner.subprocess, "run") as systemctl:
            self.assertEqual(runner.cmd_run(self.scope, dry_run=False), 0)
        systemctl.assert_called_once_with(["systemctl", "reboot"], check=False)
        state = json.loads(self.state.read_text())
        self.assertEqual(state["last_decision"]["decision"], "rebooted")
        self.assertIn("last_attempt", state)

    def test_the_second_run_inside_the_cooldown_declines(self):
        self.age_the_flag(200)
        self.state.write_text(json.dumps(
            {"last_attempt": (NOW - timedelta(hours=1)).isoformat(timespec="seconds")}))
        with mock.patch.object(runner, "now", return_value=NOW), \
             mock.patch.object(runner, "host_state", return_value=(True, "")), \
             mock.patch.object(runner.subprocess, "run") as systemctl:
            runner.cmd_run(self.scope, dry_run=False)
        systemctl.assert_not_called()

    def test_an_unhealthy_target_declines_even_with_an_old_flag(self):
        self.age_the_flag(200)
        with mock.patch.object(runner, "now", return_value=NOW), \
             mock.patch.object(runner, "host_state",
                               return_value=(False, "root filesystem 95% used")), \
             mock.patch.object(runner.subprocess, "run") as systemctl:
            runner.cmd_run(self.scope, dry_run=False)
        systemctl.assert_not_called()

    def test_the_age_is_the_flags_mtime(self):
        self.age_the_flag(48)
        age = runner.flag_age_hours(self.flag, NOW)
        self.assertAlmostEqual(age, 48, places=2)

    def test_a_missing_flag_has_no_age(self):
        self.assertIsNone(runner.flag_age_hours(self.flag, NOW))


if __name__ == "__main__":
    unittest.main()
