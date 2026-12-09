"""Tests for the onboarding command: what it writes, what it refuses, what it reports.

The command writes into this repository, so every test points `onboard.REPO` at a
throwaway directory and stubs the two subprocess steps (validation and the dry
plan). What is being tested is the decision layer: the refusals that stop a bad
declaration, the write-once contract for scaffolds, the starter written when a
project has no manifest, and the copies `check` reports.
"""

import pathlib
import tempfile
import unittest
from unittest import mock

import onboard
import onboard_manifest
import surface

MANIFEST = """
[project]
slug = "sweet-shop"
name = "Sweet Shop"
description = "a small shop's public catalogue"

[build]
command = "bun run ci"
artifact = "dist"
"""


def make_project(tmp: str, manifest: str | None = MANIFEST) -> pathlib.Path:
    root = pathlib.Path(tmp) / "project"
    (root / "dist").mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        (root / onboard_manifest.MANIFEST_NAME).write_text(manifest)
    return root


def fleet(tmp: str) -> pathlib.Path:
    root = pathlib.Path(tmp) / "fleet"
    (root / "declarations").mkdir(parents=True)
    (root / "deploy").mkdir()
    (root / "docs" / "runbooks").mkdir(parents=True)
    return root


class PlanBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = make_project(self.tmp.name)
        self.repo = fleet(self.tmp.name)
        for name, value in (
            ("REPO", self.repo),
            ("_validate", lambda: []),
            ("_plan", lambda *args: None),
        ):
            patcher = mock.patch.object(onboard, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def plan_ok(self, target: str = "dev.example.com",
                host: str = "shop.dev.example.com", force: bool = False) -> int:
        return onboard.plan(self.project, target, host, force=force)


class Plan(PlanBase):
    def test_a_plan_writes_the_declaration_scaffolds_and_skill(self):
        self.assertEqual(self.plan_ok(), 0)
        self.assertTrue((self.repo / "declarations" / "sweet-shop.py").is_file())
        self.assertTrue((self.repo / "deploy" / "sweet-shop.py").is_file())
        self.assertTrue((self.repo / "docs" / "runbooks" / "sweet-shop.md").is_file())
        skill = self.project / ".agents" / "skills" / "fleet-deploy" / "SKILL.md"
        self.assertTrue(skill.is_file())
        self.assertIn("bun run ci", skill.read_text())

    def test_a_missing_manifest_writes_a_starter_and_stops(self):
        (self.project / onboard_manifest.MANIFEST_NAME).unlink()
        self.assertEqual(onboard.plan(self.project, None, None, force=False), 0)
        starter = (self.project / onboard_manifest.MANIFEST_NAME).read_text()
        self.assertIn("[build]", starter)
        self.assertIn('slug = "project"', starter)
        self.assertFalse((self.repo / "declarations" / "sweet-shop.py").exists())

    def test_an_onboarded_project_is_re_renderable(self):
        self.plan_ok()
        first = (self.repo / "declarations" / "sweet-shop.py").read_text()
        self.plan_ok()
        self.assertEqual(first, (self.repo / "declarations" / "sweet-shop.py").read_text())

    def test_a_changed_scaffold_is_refused_without_force(self):
        self.plan_ok()
        deploy = self.repo / "deploy" / "sweet-shop.py"
        deploy.write_text("# hand-edited\n")
        with self.assertRaises(onboard.OnboardError) as caught:
            self.plan_ok()
        self.assertIn("--force", str(caught.exception))
        self.assertEqual(deploy.read_text(), "# hand-edited\n")

    def test_a_changed_scaffold_is_replaced_with_force(self):
        self.plan_ok()
        deploy = self.repo / "deploy" / "sweet-shop.py"
        deploy.write_text("# hand-edited\n")
        self.plan_ok(force=True)
        self.assertNotEqual(deploy.read_text(), "# hand-edited\n")

    def test_keep_scaffolds_writes_the_declaration_and_skill_only(self):
        deploy = self.repo / "deploy" / "sweet-shop.py"
        runbook = self.repo / "docs" / "runbooks" / "sweet-shop.md"
        deploy.parent.mkdir(parents=True, exist_ok=True)
        runbook.parent.mkdir(parents=True, exist_ok=True)
        deploy.write_text("# the operator's file\n")
        runbook.write_text("# the operator's runbook\n")
        self.assertEqual(
            onboard.plan(self.project, "dev.example.com", "shop.dev.example.com",
                         force=False, keep_scaffolds=True),
            0,
        )
        self.assertEqual(deploy.read_text(), "# the operator's file\n")
        self.assertEqual(runbook.read_text(), "# the operator's runbook\n")
        self.assertTrue((self.repo / "declarations" / "sweet-shop.py").is_file())
        self.assertTrue((self.project / ".agents/skills/fleet-deploy/SKILL.md").is_file())

    def test_an_unchanged_scaffold_is_left_alone(self):
        self.plan_ok()
        deploy = self.repo / "deploy" / "sweet-shop.py"
        before = deploy.read_text()
        self.plan_ok()
        self.assertEqual(deploy.read_text(), before)


class Refusals(PlanBase):
    def test_a_manifest_with_no_description_is_refused_before_writing(self):
        missing = MANIFEST.replace('description = "a small shop\'s public catalogue"\n', "")
        for manifest in (missing, MANIFEST.replace(
                'description = "a small shop\'s public catalogue"', 'description = ""')):
            with self.subTest(manifest=manifest):
                (self.project / onboard_manifest.MANIFEST_NAME).write_text(manifest)
                with self.assertRaises(onboard_manifest.ManifestError) as caught:
                    self.plan_ok()
                self.assertIn("project.description", str(caught.exception))
                self.assertFalse((self.repo / "declarations" / "sweet-shop.py").exists())

    def test_a_target_the_declaration_does_not_know_is_refused(self):
        with self.assertRaises(onboard.OnboardError) as caught:
            self.plan_ok(target="nowhere.example")
        self.assertIn("unknown target", str(caught.exception))

    def test_a_host_already_routed_is_refused(self):
        taken = surface.ROUTES[0]["host"]
        with self.assertRaises(onboard.OnboardError) as caught:
            self.plan_ok(host=taken)
        self.assertIn("already routed", str(caught.exception))

    def test_a_slug_colliding_with_a_hand_written_deployment_is_refused(self):
        root = pathlib.Path(self.tmp.name) / "other"
        (root / "dist").mkdir(parents=True)
        (root / onboard_manifest.MANIFEST_NAME).write_text(
            MANIFEST.replace('slug = "sweet-shop"', 'slug = "storefront-app"')
        )
        with self.assertRaises(onboard.OnboardError) as caught:
            onboard.plan(root, "storefront.example.com", "shop.example.test", force=False)
        self.assertIn("hand-written", str(caught.exception))

    def test_a_database_on_a_box_that_may_not_have_one_is_refused(self):
        root = pathlib.Path(self.tmp.name) / "db"
        (root / "dist").mkdir(parents=True)
        (root / onboard_manifest.MANIFEST_NAME).write_text(
            MANIFEST + '\n[database]\nengine = "sqlite"\n'
        )
        with self.assertRaises(onboard.OnboardError) as caught:
            onboard.plan(root, "dev.example.com", "db.example.test", force=False)
        self.assertIn("D16", str(caught.exception))

    def test_adopting_a_hand_written_deployment_is_allowed_and_collides_until_deleted(self):
        root = pathlib.Path(self.tmp.name) / "adopt"
        (root / "dist").mkdir(parents=True)
        (root / onboard_manifest.MANIFEST_NAME).write_text(
            MANIFEST.replace('slug = "sweet-shop"', 'slug = "storefront-app"')
        )
        # The declaration is written; validation reports the collision it creates.
        with mock.patch.object(onboard, "_validate", lambda: ["collision: storefront-app"]):
            with mock.patch("sys.stderr"):
                status = onboard.plan(root, "storefront.example.com", "shop.example.test",
                                      force=True, keep_scaffolds=True, adopt=True)
        self.assertEqual(status, 1)
        self.assertTrue((self.repo / "declarations" / "storefront-app.py").is_file())

    def test_a_missing_target_or_host_is_refused(self):
        with self.assertRaises(onboard.OnboardError) as caught:
            onboard.plan(self.project, None, None, force=False)
        self.assertIn("--target and --host", str(caught.exception))


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "project"
        self.root.mkdir()
        (self.root / onboard_manifest.MANIFEST_NAME).write_text(MANIFEST)
        (self.root / "dist").mkdir()

    def test_a_clean_project_reports_nothing(self):
        self.assertEqual(onboard.check(self.root), 0)

    def test_a_unit_a_proxy_block_and_a_runbook_section_are_reported(self):
        (self.root / "deploy").mkdir()
        (self.root / "deploy" / "shop.service").write_text("[Unit]\n")
        (self.root / "deploy" / "nginx-shop.conf").write_text("server_name shop;\n")
        (self.root / "README.md").write_text("# Shop\n\n## Deploy\n\nscp it\n")

        with mock.patch("sys.stdout") as out:
            status = onboard.check(self.root)

        self.assertEqual(status, 1)
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertIn("shop.service", printed)
        self.assertIn("nginx-shop.conf", printed)
        self.assertIn("deploy steps", printed)
        self.assertIn("will drift", printed)

    def test_a_pointer_section_is_not_a_finding(self):
        (self.root / "README.md").write_text(
            "# Shop\n\n## Deploy\n\nServed from a release tree; see the fleet's "
            "`docs/runbooks/sweet-shop.md`.\n"
        )
        self.assertEqual(onboard.check(self.root), 0)

    def test_node_modules_and_git_are_not_searched(self):
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "x.service").write_text("[Unit]\n")
        self.assertEqual(onboard.check(self.root), 0)


class Main(unittest.TestCase):
    def test_a_refusal_returns_two_with_the_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp)
            with mock.patch.object(onboard, "REPO", fleet(tmp)), \
                 mock.patch("sys.stderr") as err:
                status = onboard.main(["plan", str(root), "--target", "nowhere",
                                       "--host", "shop.example.test"])
        self.assertEqual(status, 2)
        printed = "".join(call.args[0] for call in err.write.call_args_list)
        self.assertIn("unknown target", printed)


if __name__ == "__main__":
    unittest.main()