"""Tests for the per-target backup capture scope.

Offline and pure: each test reads the declaration and the flattened scope for
one target. No ssh, no pyinfra, no credentials.
"""

import json
import unittest
from unittest import mock

import backup_scope
import surface


class Scope_shape(unittest.TestCase):
    def test_every_target_has_the_documented_shape(self):
        holder = surface.durable_copy_target()
        for target in surface.TARGETS:
            scope = backup_scope.scope_for(target)

            expected = {"target", "repository", "retention", "captures", "archive"}
            if target == holder:
                expected.add("second_copy")
            self.assertEqual(set(scope), expected)
            self.assertEqual(scope["target"], target)
            self.assertEqual(
                set(scope["repository"]),
                {"url", "password_file", "credentials_file"},
            )
            self.assertEqual(scope["retention"], dict(backup_scope.RETENTION))

            for entry in scope["captures"] + scope["archive"]:
                self.assertEqual(
                    set(entry),
                    {"deployment", "path", "kind", "stop", "exclude"},
                )
                self.assertEqual(entry["exclude"], sorted(entry["exclude"]))
                self.assertIn(entry["kind"], surface.BACKUP_KINDS)

    def test_rendered_scope_round_trips_through_json(self):
        for target in surface.TARGETS:
            scope = backup_scope.scope_for(target)
            rendered = json.dumps(scope, sort_keys=True)
            self.assertEqual(json.loads(rendered), scope)

    def test_entries_are_sorted_for_a_stable_rendered_file(self):
        for target in surface.TARGETS:
            scope = backup_scope.scope_for(target)
            for key in ("captures", "archive"):
                order = [(entry["deployment"], entry["path"]) for entry in scope[key]]
                self.assertEqual(order, sorted(order), f"{target} {key}")

    def test_archive_holds_everything_the_pre_retirement_pass_takes(self):
        """`archive` is what `run --pre-retirement` captures, not a kind.

        An `archive`-kind capture is taken only by that pass; a deployment whose
        stance is `required` contributes all of its captures, because its data is
        archived whole. A deployment with no stance contributes nothing.
        """
        for target in surface.TARGETS:
            scope = backup_scope.scope_for(target)
            required = {
                name for name, spec in surface.BACKUP.items()
                if spec.get("pre_retirement") == "required"
            }
            for entry in scope["archive"]:
                self.assertTrue(
                    entry["kind"] == "archive" or entry["deployment"] in required,
                    f"{entry['deployment']} is in {target}'s archive without a stance",
                )
            for name in required:
                if surface.DEPLOYMENTS[name]["target"] != target:
                    continue
                self.assertIn(
                    name,
                    {entry["deployment"] for entry in scope["archive"]},
                    f"{name} is required but nothing of it is archived on {target}",
                )
            self.assertTrue(
                all(entry["kind"] != "archive" for entry in scope["captures"])
            )


class FleetArchive(unittest.TestCase):
    def test_an_archive_that_names_a_target_lives_only_there(self):
        """A fleet archive is taken on one target, never on all four."""
        capture = {"path": "/srv/only-here.db", "kind": "archive",
                   "target": "storefront.example.com"}
        with mock.patch.object(surface, "FLEET_CAPTURES",
                               list(surface.FLEET_CAPTURES) + [capture]):
            storefront = {e["path"] for e in backup_scope.scope_for("storefront.example.com")["archive"]}
            apps = {e["path"] for e in backup_scope.scope_for("apps.example.com")["archive"]}
        self.assertIn("/srv/only-here.db", storefront)
        self.assertNotIn("/srv/only-here.db", apps)

    def test_a_fleet_archive_is_never_scheduled(self):
        for target in surface.TARGETS:
            scope = backup_scope.scope_for(target)
            self.assertTrue(all(entry["kind"] != "archive" for entry in scope["captures"]))


class BookCorpus(unittest.TestCase):
    """The shelf originals are the copy the fleet must not lose; prepared is derived."""

    def setUp(self):
        self.captures = backup_scope.scope_for("home.example")["captures"]

    def test_the_originals_are_a_scheduled_files_capture(self):
        entries = [e for e in self.captures if e["path"] == "/srv/data/books"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["kind"], "files")
        self.assertEqual(entries[0]["deployment"], "fleet")

    def test_converted_markdown_is_excluded_and_nothing_else_is(self):
        entry = next(e for e in self.captures if e["path"] == "/srv/data/books")
        self.assertEqual(entry["exclude"], ["/srv/data/books/prepared"])


class CustomerTarget(unittest.TestCase):
    """storefront.example.com: the live database recurs, dead stacks are archived."""

    def setUp(self):
        self.scope = backup_scope.scope_for("storefront.example.com")
        self.captures = self.scope["captures"]
        self.archive = self.scope["archive"]

    @staticmethod
    def paths(entries):
        return [entry["path"] for entry in entries]

    def test_shop_db_is_a_scheduled_sqlite_capture(self):
        databases = [entry for entry in self.captures if entry["path"].endswith("/storefront.db")]
        self.assertEqual(len(databases), 1)
        self.assertEqual(databases[0]["kind"], "sqlite")
        self.assertEqual(databases[0]["deployment"], "storefront-app")

    def test_shared_store_is_captured_once_under_its_owner(self):
        themed = [e for e in self.captures if e["deployment"] == "storefront-app"]
        admin = [e for e in self.captures if e["deployment"] == "storefront-admin"]
        self.assertTrue(themed)
        self.assertEqual(admin, [], "storefront-admin must not repeat storefront-app's paths")

        themed_paths = self.paths(themed)
        self.assertEqual(len(themed_paths), len(set(themed_paths)))
        self.assertIn("/srv/storefront-app/db/storefront.db", themed_paths)

    def test_shared_env_file_appears_exactly_once(self):
        env = [e for e in self.captures if e["path"] == "/srv/storefront-app/.env"]
        self.assertEqual(len(env), 1)
        self.assertEqual(env[0]["deployment"], "env")
        self.assertEqual(env[0]["kind"], "files")

    def test_fleet_capture_is_present(self):
        fleet = [e for e in self.captures if e["deployment"] == "fleet"]
        self.assertEqual(self.paths(fleet), ["/etc"])


class InternalTargets(unittest.TestCase):
    """apps.example.com: state is split around a live writer, not stopped."""

    def setUp(self):
        self.scope = backup_scope.scope_for("apps.example.com")
        self.paths = [entry["path"] for entry in self.scope["captures"]]

    def test_recurring_paths_are_present(self):
        self.assertIn("/etc", self.paths)
        # The file root is transfer content, not state; the app's database is. The
        # admin secret is captured on its own account through `ENV_FILES`.
        self.assertNotIn("/var/web/files", self.paths)
        self.assertIn("/srv/filebrowser/data/filebrowser.db", self.paths)
        self.assertIn("/srv/filebrowser/admin.env", self.paths)

    def test_nothing_of_the_retired_stack_is_captured(self):
        self.assertFalse([p for p in self.paths if p.startswith("/srv/reminder-app")])
        # The retired stack's own env is gone, but the host still declares secrets
        # for the services that never retired — the pusher and the watchdog. Those
        # ride into the scope as `env` captures, so the assertion is about paths,
        # not about the presence of the deployment label.
        self.assertFalse([p for p in self.paths if p.startswith("/srv/reminder-app") and "env" in p])
        # A secret on this target is captured only when it is declared: by a deployment's
        # `ENV_FILES` (the board's two) or by the target's own `HOST_ENV_FILES` (the
        # pusher and the watchdog). The retired stack's env is in neither.
        declared = {entry["path"]
                    for name, files in surface.ENV_FILES.items()
                    if surface.DEPLOYMENTS[name]["target"] == "apps.example.com"
                    for entry in files}
        declared |= {entry["path"]
                     for entry in surface.HOST_ENV_FILES.get("apps.example.com", [])}
        for entry in self.scope["captures"]:
            if entry["deployment"] == "env":
                self.assertIn(entry["path"], declared)


class EmptyTarget(unittest.TestCase):
    def test_dev_captures_etc_and_its_declared_deployment(self):
        # `dev` is no longer a host with nothing but `/etc`: `proposal-site` and `zeno` each
        # persist a release tree there, and `zeno` also declares the state directory
        # its orders live in. Its three declared host secrets are captured too,
        # because `HOST_ENV_FILES` is part of the scope — a key that a rebuilt target
        # must not have to be retyped.
        scope = backup_scope.scope_for("dev.example.com")
        self.assertEqual(
            [e["path"] for e in scope["captures"]],
            [
                "/etc/fleet-monitor/push.env",
                "/etc/gatus/alerts.env",
                "/etc/gatus/tokens.env",
                "/etc",
            ],
        )
        self.assertEqual(scope["archive"], [])


class SecondCopyScope(unittest.TestCase):
    """The durable copy holder's scope: a local repository, no credential of its own.

    The copy is a durability tier, not the mirror's cache, so its destination is
    declared beside the fleet's repository rather than in a deploy file — and only
    the holder carries it (design.md D-1). It authenticates with the fleet's one
    project-scoped key, so the section names no credential path (D-2, amended).
    """

    def setUp(self):
        self.holder = surface.durable_copy_target()
        self.assertIsNotNone(self.holder, "the fleet declares no durable copy holder")

    def test_the_holder_names_only_the_local_repository(self):
        section = backup_scope.scope_for(self.holder)["second_copy"]

        # The destination is the whole section: the password and the key are the
        # top-level ones every target already carries.
        self.assertEqual(set(section), {"repository"})
        self.assertEqual(section["repository"], backup_scope.SECOND_COPY["directory"])
        self.assertTrue(section["repository"].startswith("/"))

    def test_the_copy_reuses_the_primary_retention(self):
        scope = backup_scope.scope_for(self.holder)

        self.assertEqual(scope["retention"], backup_scope.RETENTION)
        # The numbers live once: the copy prunes with the top-level policy rather
        # than a second copy of the constants that could drift (design.md D-7).
        self.assertNotIn("retention", scope["second_copy"])

    def test_no_other_target_carries_the_copy(self):
        for target in surface.TARGETS:
            if target == self.holder:
                continue
            self.assertNotIn("second_copy", backup_scope.scope_for(target), target)

    def test_a_guest_carries_no_copy(self):
        self.assertNotIn("second_copy", backup_scope.scope_for("vm-1"))

    def test_the_holder_is_a_declared_target_whose_scope_renders(self):
        scope = backup_scope.scope_for(self.holder)

        surface.validate()
        self.assertEqual(scope["target"], self.holder)
        self.assertEqual(json.loads(json.dumps(scope, sort_keys=True)), scope)

    def test_the_holder_captures_nothing_of_its_own(self):
        """Its `/etc` is rendered from this repository, so a capture is a copy of a copy.

        The declarations it carries are not captures and must stay: the monitor
        reads `HOST_ENV_FILES` to decide which targets can authenticate a pusher,
        and drift reads the same entries for each file's mode. What the renderer
        must not do is turn either into a capture — reading the scope back from the
        box is how `drift.py` decides whether a declared capture was ever handed to
        the runner, so a scope that promises four and a box that was given one is a
        contradiction the fleet then reports (2026-11-23, `vault-example-scope-drift`).
        """
        scope = backup_scope.scope_for(self.holder)

        self.assertEqual(scope["captures"], [])
        self.assertEqual(scope["archive"], [])


class Schedule(unittest.TestCase):
    def test_hours_are_distinct_and_follow_target_order(self):
        self.assertEqual(
            [backup_scope.hour_for(target) for target in surface.TARGETS],
            [1 + 2 * index for index in range(len(surface.TARGETS))],
        )

    def test_hour_is_deterministic(self):
        for target in surface.TARGETS:
            self.assertEqual(
                backup_scope.hour_for(target),
                backup_scope.hour_for(target),
            )

    def test_hour_names_a_morning_hour(self):
        # Two-hour steps from 01:00, which puts the sixth target at 11:00 — the last
        # slot before noon. A seventh target fails this test on purpose: the formula
        # has to be reconsidered before a target is scheduled at 13:00. The durable copy
        # holder carries no captures (design.md D-4), so its hour is declared by the
        # formula and no capture timer uses it.
        for target in surface.TARGETS:
            self.assertLess(backup_scope.hour_for(target), 12)


if __name__ == "__main__":
    unittest.main()


class TestBedScopes(unittest.TestCase):
    """A guest gets a scope that declares nothing, and an hour nobody shares."""

    def test_a_guest_scope_carries_no_captures(self):
        scope = backup_scope.scope_for("vm-1")

        self.assertEqual(scope["target"], "vm-1")
        self.assertEqual(scope["captures"], [])
        self.assertEqual(scope["archive"], [])

    def test_a_guest_scope_still_carries_the_repository_and_retention(self):
        scope = backup_scope.scope_for("vm-1")

        self.assertEqual(scope["repository"]["url"], backup_scope.REPOSITORY)
        self.assertEqual(scope["retention"], backup_scope.RETENTION)

    def test_a_guest_hour_falls_after_every_declared_target(self):
        declared = max(backup_scope.hour_for(name) for name in surface.TARGETS)

        self.assertGreater(backup_scope.hour_for("vm-1"), declared)

    def test_a_name_that_is_neither_is_still_refused(self):
        for name in ("typo.example", "server.example"):
            with self.assertRaises(ValueError, msg=name):
                backup_scope.scope_for(name)
            with self.assertRaises(ValueError, msg=name):
                backup_scope.hour_for(name)

    def test_a_declared_target_is_unchanged(self):
        scope = backup_scope.scope_for("staging.example")

        self.assertTrue(scope["captures"])
        self.assertEqual(scope["target"], "staging.example")
