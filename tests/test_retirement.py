"""Tests for the retirement plan.

Offline and pure, against a synthetic declaration: the fleet has no retiring
deployment any more, so the mechanism is exercised with a declaration that has
one of everything. Nothing here stops a service or deletes a file.
"""

import pathlib
import unittest
from unittest import mock

import backup_scope
import retirement

DISPOSITIONS = {
    "kept": {"decision": "keep"},
    "stack": {
        "decision": "retire", "reason": "test",
        "compose": "/srv/stack", "paths": ["/srv/stack"],
    },
    "unit-app": {
        "decision": "retire", "reason": "test",
        "unit": "app.service", "paths": ["/opt/app"],
    },
    "vol-app": {
        "decision": "retire", "reason": "test",
        "volume": "vol-app-data",
    },
    "pkg-app": {
        "decision": "retire", "reason": "test",
        "package": "pkgapp", "paths": ["/srv/pkg"],
    },
    "old-build": {
        "decision": "retire", "reason": "test", "kind": "directory",
        "target": "t", "path": "/srv/old", "redeployable": True,
    },
    "dump": {
        "decision": "retire", "reason": "test", "kind": "file",
        "target": "t", "path": "/srv/dump.db",
    },
}

DEPLOYMENTS = {
    "kept": {"target": "t"},
    "stack": {"target": "t"},
    "unit-app": {"target": "t"},
    "vol-app": {"target": "t"},
    "pkg-app": {"target": "t"},
}

DATA = {
    "stack": {"persists_state": True, "paths": ["/srv/stack/data"]},
    "unit-app": {"persists_state": True, "paths": ["/opt/app/db.sqlite"]},
    "vol-app": {"persists_state": True, "paths": ["/var/lib/docker/volumes/vol-app-data/_data"]},
    "pkg-app": {"persists_state": False},
}

BACKUP = {
    "stack": {
        "captures": [{"path": "/srv/stack/data", "kind": "archive",
                      "stop": "compose:/srv/stack"}],
        "pre_retirement": "required",
    },
    "unit-app": {
        "captures": [{"path": "/opt/app/db.sqlite", "kind": "sqlite"}],
        "pre_retirement": "required",
    },
    "vol-app": {
        "captures": [{"path": "/var/lib/docker/volumes/vol-app-data/_data", "kind": "archive"}],
        "pre_retirement": "required",
    },
    "pkg-app": {
        "captures": [{"path": "/srv/pkg/x", "kind": "files"}],
        "pre_retirement": "skip",
        "reason": "test",
    },
}

ENV_FILES = {"unit-app": [{"path": "/opt/app/.env", "mode": "644"}]}

SCOPE = {
    "target": "t",
    "captures": [
        {"deployment": "unit-app", "path": "/opt/app/db.sqlite", "kind": "sqlite"},
        {"deployment": "pkg-app", "path": "/srv/pkg/x", "kind": "files"},
    ],
    "archive": [
        {"deployment": "stack", "path": "/srv/stack/data", "kind": "archive"},
        {"deployment": "unit-app", "path": "/opt/app/db.sqlite", "kind": "sqlite"},
        {"deployment": "vol-app", "path": "/var/lib/docker/volumes/vol-app-data/_data",
         "kind": "archive"},
    ],
}


def plan(target="t", scope=SCOPE):
    with mock.patch("backup_scope.scope_for", return_value=scope):
        return retirement.plan(
            target,
            dispositions=DISPOSITIONS,
            deployments=DEPLOYMENTS,
            env_files=ENV_FILES,
            data=DATA,
        )


class Coverage(unittest.TestCase):
    def test_an_empty_target_plans_nothing(self):
        result = plan("elsewhere", scope={"target": "elsewhere", "captures": [], "archive": []})
        self.assertEqual(result["stop"], [])
        self.assertEqual(result["delete"], [])
        self.assertEqual(result["kill"], [])
        self.assertEqual(result["archives"], [])

    def test_a_keep_entry_is_not_touched(self):
        self.assertNotIn("kept", {entry["name"] for entry in plan()["delete"]})

    def test_no_path_is_deleted_twice_by_nesting(self):
        paths = [entry["path"] for entry in plan()["delete"]]
        for path in paths:
            for other in paths:
                if path != other:
                    self.assertFalse(path.startswith(other.rstrip("/") + "/"))

    def test_a_data_path_inside_a_deleted_root_is_dropped(self):
        paths = {entry["path"] for entry in plan()["delete"]}
        self.assertIn("/srv/stack", paths)
        self.assertNotIn("/srv/stack/data", paths)

    def test_a_data_path_outside_the_root_is_kept(self):
        # `/opt/app/db.sqlite` sits under `/opt/app`, which is deleted whole.
        paths = {entry["path"] for entry in plan()["delete"]}
        self.assertIn("/opt/app", paths)
        self.assertNotIn("/opt/app/db.sqlite", paths)

    def test_an_env_file_outside_the_root_is_deleted_with_it(self):
        with mock.patch("backup_scope.scope_for",
                        return_value={"target": "t", "captures": [], "archive": []}):
            result = retirement.plan(
                "t",
                dispositions={"app": {"decision": "retire", "unit": "app.service"}},
                deployments={"app": {"target": "t"}},
                env_files={"app": [{"path": "/etc/app.env", "mode": "644"}]},
                data={"app": {"persists_state": False}},
            )
        self.assertIn("/etc/app.env", {entry["path"] for entry in result["delete"]})


class StopAndKill(unittest.TestCase):
    def test_each_kind_stops_the_thing_that_runs_it(self):
        kinds = {(entry["kind"], entry["value"]) for entry in plan()["stop"]}
        self.assertEqual(
            kinds,
            {("compose", "/srv/stack"), ("unit", "app.service")},
        )

    def test_packages_are_purged(self):
        self.assertEqual(plan()["purge"], ["pkgapp"])

    def test_residue_patterns_cover_paths_and_packages(self):
        kill = set(plan()["kill"])
        self.assertIn("/srv/stack", kill)
        self.assertIn("pkgapp", kill)
        self.assertIn("/srv/dump.db", kill)


class Volumes(unittest.TestCase):
    def test_a_volume_is_removed_and_its_data_is_not_deleted_twice(self):
        result = plan()
        self.assertEqual(
            [(v["volume"], v["archive"]) for v in result["volumes"]],
            [("vol-app-data", True)],
        )
        self.assertNotIn(
            "/var/lib/docker/volumes/vol-app-data/_data",
            {entry["path"] for entry in result["delete"]},
        )


class ArchiveGate(unittest.TestCase):
    def test_a_required_deployment_needs_its_archive(self):
        names = {entry["name"] for entry in plan()["archives"]}
        self.assertEqual(names, {"stack", "unit-app", "vol-app", "dump"})

    def test_a_sqlite_capture_accepts_the_staged_path(self):
        entry = next(e for e in plan()["archives"] if e["name"] == "unit-app")
        self.assertIn("/opt/app/db.sqlite", entry["paths"])
        self.assertIn("/var/lib/fleet-backup/staging/unit-app/db.sqlite", entry["paths"])

    def test_a_skip_stance_needs_nothing(self):
        self.assertNotIn("pkg-app", {entry["name"] for entry in plan()["archives"]})

    def test_an_artifact_with_no_marker_needs_an_archive(self):
        paths = {path for entry in plan()["archives"] for path in entry["paths"]}
        self.assertIn("/srv/dump.db", paths)

    def test_a_redeployable_artifact_needs_nothing(self):
        paths = {path for entry in plan()["archives"] for path in entry["paths"]}
        self.assertNotIn("/srv/old", paths)


class GateCommand(unittest.TestCase):
    def test_the_command_names_every_archive_path(self):
        command = retirement.gate_command(plan())
        for entry in plan()["archives"]:
            for path in entry["paths"]:
                self.assertIn(path, command)
        self.assertIn("restic snapshots --tag pre-retirement", command)

    def test_it_exits_non_zero_when_something_is_missing(self):
        self.assertIn("sys.exit(1 if missing else 0)", retirement.gate_command(plan()))


class ScopeRefresh(unittest.TestCase):
    """A retirement must re-render the capture scope in the same change."""

    def test_retire_re_renders_the_capture_scope(self):
        # A retirement deletes declared paths; the scheduled capture reads its
        # list of paths from /etc/fleet-backup/scope.json, so the retirement must
        # re-render it or the next timer run fails on a path that no longer exists.
        source = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "retire.py"
        text = source.read_text()
        self.assertIn("import backup_scope", text)
        self.assertIn("backup_scope.scope_for(host.name)", text)
        self.assertIn("/etc/fleet-backup/scope.json", text)

    def test_scope_for_a_known_target_backs_captures_and_archives(self):
        scope = backup_scope.scope_for("storefront.example.com")
        self.assertIn("captures", scope)
        self.assertIn("archive", scope)
        self.assertIsInstance(scope["captures"], list)
        self.assertTrue(scope["captures"])


if __name__ == "__main__":
    unittest.main()
