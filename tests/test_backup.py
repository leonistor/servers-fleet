"""Backup declaration tests: one planted fault per rule, each rejected once.

The fixtures are built per test and passed to `validate_backup` directly, so the
real declaration is never mutated in place. Nothing here touches the filesystem
or the network: the validator judges the declaration, not the targets.
"""

import unittest

import surface

TARGET = "dev.example.com"
OTHER_TARGET = "apps.example.com"


def fixture():
    """A minimal declaration that satisfies every backup rule."""
    deployments = {
        "app": {"target": TARGET, "shape": "process", "exposure": "internal",
                "supervision": "none"},
        "shared": {"target": TARGET, "shape": "process", "exposure": "internal",
                   "supervision": "none"},
        "elsewhere": {"target": OTHER_TARGET, "shape": "static",
                      "exposure": "internal", "supervision": "n/a"},
        "idle": {"target": TARGET, "shape": "static", "exposure": "internal",
                 "supervision": "n/a"},
    }
    data = {
        "app": {"persists_state": True, "paths": ["/srv/app"]},
        "shared": {"persists_state": True, "paths": ["/srv/shared"]},
        "elsewhere": {"persists_state": False, "paths": []},
        "idle": {"persists_state": False, "paths": []},
    }
    dispositions = {name: {"decision": "keep"} for name in deployments}
    backup = {
        "app": {"captures": [{"path": "/srv/app/data.db", "kind": "sqlite"}]},
        "shared": {"captures": [{"path": "/srv/shared/data.db", "kind": "sqlite"}]},
    }
    fleet = [{"path": "/etc", "kind": "files", "exclude": ["/etc/mtab"]}]
    return deployments, data, dispositions, backup, fleet


class BackupRules(unittest.TestCase):
    def setUp(self):
        (self.deployments, self.data, self.dispositions,
         self.backup, self.fleet) = fixture()

    def check(self, **overrides):
        surface.validate_backup(
            deployments=overrides.get("deployments", self.deployments),
            data=overrides.get("data", self.data),
            dispositions=overrides.get("dispositions", self.dispositions),
            backup=overrides.get("backup", self.backup),
            fleet=overrides.get("fleet", self.fleet),
        )

    def share(self, shared="shared"):
        """Turn `app` into a share of `shared`, which must cover app's data."""
        self.data["shared"]["paths"].append("/srv/app")
        self.backup["shared"]["captures"].append({"path": "/srv/app/data.db", "kind": "sqlite"})
        self.backup["app"] = {"shared_with": shared}

    def test_a_valid_fixture_passes(self):
        self.check()

    def test_rejects_an_owned_data_root_without_a_capture(self):
        self.data["app"]["paths"].append("/srv/app/config")
        with self.assertRaisesRegex(surface.InventoryError, "/srv/app/config"):
            self.check()

    def test_owned_captures_cover_each_data_root(self):
        self.data["app"]["paths"].append("/srv/app/config")
        self.backup["app"]["captures"].append(
            {"path": "/srv/app/config/settings.json", "kind": "files"}
        )
        self.check()

    def test_a_share_that_covers_the_data_passes(self):
        self.share()
        self.check()

    def test_a_skip_with_a_reason_passes(self):
        self.backup["app"]["pre_retirement"] = "skip"
        self.backup["app"]["reason"] = "already exported"
        self.check()

    # 1. A capture for something that is not a deployment.
    def test_rejects_a_capture_for_an_unknown_deployment(self):
        self.backup["ghost"] = {"captures": [{"path": "/srv/ghost/data.db", "kind": "sqlite"}]}
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("ghost", str(caught.exception))

    # 2. A persisting deployment with no capture method at all.
    def test_rejects_a_persisting_deployment_with_no_capture(self):
        del self.backup["app"]
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("app", str(caught.exception))
        self.assertIn("no capture", str(caught.exception))

    # 3. A share that does not resolve to a capture on the same target.
    def test_rejects_a_share_of_an_unknown_deployment(self):
        self.backup["app"] = {"shared_with": "ghost"}
        with self.assertRaises(surface.InventoryError):
            self.check()

    def test_rejects_a_share_across_targets(self):
        self.backup["app"] = {"shared_with": "elsewhere"}
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("elsewhere", str(caught.exception))

    def test_rejects_a_share_of_a_deployment_that_itself_shares(self):
        self.share()
        self.backup["shared"] = {"shared_with": "app"}
        with self.assertRaises(surface.InventoryError):
            self.check()

    def test_rejects_a_share_that_does_not_cover_the_data(self):
        self.backup["app"] = {"shared_with": "shared"}
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("/srv/app", str(caught.exception))

    def test_a_shared_prefix_does_not_cover_the_data_root(self):
        self.data["shared"]["paths"].extend(["/srv/app", "/srv/app-old"])
        self.backup["shared"]["captures"] = [
            {"path": "/srv/app-old/data.db", "kind": "sqlite"}
        ]
        self.backup["app"] = {"shared_with": "shared"}
        with self.assertRaisesRegex(surface.InventoryError, "/srv/app"):
            self.check()

    # 4. Two capture methods for one deployment.
    def test_rejects_a_share_that_also_declares_captures(self):
        self.share()
        self.backup["app"]["captures"] = [{"path": "/srv/app/data.db", "kind": "sqlite"}]
        with self.assertRaises(surface.InventoryError):
            self.check()

    # 5. A capture path that is relative or outside the declared data.
    def test_rejects_a_relative_capture_path(self):
        self.backup["app"]["captures"] = [{"path": "srv/app/data.db", "kind": "sqlite"}]
        with self.assertRaises(surface.InventoryError):
            self.check()

    def test_rejects_a_capture_outside_the_declared_data(self):
        self.backup["app"]["captures"] = [{"path": "/opt/app/data.db", "kind": "sqlite"}]
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("/opt/app/data.db", str(caught.exception))

    # 6. A kind the job does not implement.
    def test_rejects_an_unknown_kind(self):
        self.backup["app"]["captures"] = [{"path": "/srv/app/data.db", "kind": "tarball"}]
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("tarball", str(caught.exception))

    # 7. A directory declared as a live SQLite database.
    def test_rejects_sqlite_on_a_directory(self):
        self.backup["app"]["captures"] = [{"path": "/srv/app/db", "kind": "sqlite"}]
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("/srv/app/db", str(caught.exception))

    # 8. A quiesced capture that names nothing to stop.
    def test_rejects_quiesced_without_a_stop_target(self):
        self.backup["app"]["captures"] = [{"path": "/srv/app/state", "kind": "quiesced"}]
        with self.assertRaises(surface.InventoryError):
            self.check()

    # 9. An exclude that is a relative path rather than an absolute path or a glob.
    def test_rejects_a_relative_exclude_path(self):
        self.backup["app"]["captures"] = [{"path": "/srv/app", "kind": "files",
                                           "exclude": ["data/data.db"]}]
        with self.assertRaises(surface.InventoryError):
            self.check()

    def test_accepts_a_bare_glob_exclude(self):
        self.backup["app"]["captures"] = [{"path": "/srv/app", "kind": "files",
                                           "exclude": ["*.db", "*.db-wal"]}]
        self.check()

    # 10. An archive outside the pre-retirement path.
    def test_rejects_an_archive_without_a_required_stance(self):
        self.backup["app"]["captures"] = [{"path": "/srv/app/state", "kind": "archive"}]
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("archive", str(caught.exception))

    def test_an_archive_is_allowed_when_the_archive_pass_is_required(self):
        self.backup["app"]["captures"] = [{"path": "/srv/app/state", "kind": "archive"}]
        self.backup["app"]["pre_retirement"] = "required"
        self.check()

    # 11. A retiring deployment whose data would quietly have no stance.
    def test_rejects_a_retiring_deployment_with_no_stance(self):
        self.dispositions["app"] = {"decision": "retire", "reason": "test"}
        with self.assertRaises(surface.InventoryError) as caught:
            self.check()
        self.assertIn("pre_retirement", str(caught.exception))

    def test_a_retiring_deployment_with_a_stance_passes(self):
        self.dispositions["app"] = {"decision": "retire", "reason": "test"}
        self.backup["app"]["pre_retirement"] = "required"
        self.check()

    # 12. A skip that does not say why.
    def test_rejects_a_skip_without_a_reason(self):
        self.backup["app"]["pre_retirement"] = "skip"
        with self.assertRaises(surface.InventoryError):
            self.check()

    # 13. Fleet captures are held to the same vocabulary.
    def test_rejects_a_relative_fleet_path(self):
        self.fleet = [{"path": "etc", "kind": "files"}]
        with self.assertRaises(surface.InventoryError):
            self.check()

    def test_rejects_an_unknown_fleet_kind(self):
        self.fleet = [{"path": "/etc", "kind": "dump"}]
        with self.assertRaises(surface.InventoryError):
            self.check()


class RealDeclaration(unittest.TestCase):
    def test_the_real_inventory_validates(self):
        surface.validate()

    def test_every_persisting_deployment_is_captured(self):
        for name, entry in surface.DATA.items():
            if not entry["persists_state"]:
                continue
            declared = surface.BACKUP.get(name, {})
            self.assertTrue(
                declared.get("captures") or declared.get("shared_with"),
                f"{name} persists state but nothing captures it",
            )

    def test_the_admin_shares_the_web_apps_store(self):
        self.assertEqual(surface.BACKUP["storefront-admin"], {"shared_with": "storefront-app"})



if __name__ == "__main__":
    unittest.main()
