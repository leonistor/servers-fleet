"""The imagewatch scope: every running service image, derived not typed.

The point of these tests is the derivation: service images come from the compose
files that already declare them, app pins from `SECURITY`, dormant stacks
contribute nothing, and a ref without a tag refuses validation. Tests with
synthetic maps prove the rules; tests against the repository prove the two agree.
"""

import unittest

import surface

TARGETS = {"alpha": {}, "beta": {}}
DEPLOYMENTS = {"one": {"target": "alpha", "stack": "one"}}


def stacks(**overrides):
    base = {
        "one": {
            "dormant": False,
            "services": [
                {"name": "app", "image": "ghcr.io/a/one:1.2.3"},
                {"name": "db", "image": "postgres:16-alpine"},
            ],
        }
    }
    base.update(overrides)
    return base


def scope(stacks_map, security=None, target="alpha"):
    return surface.imagewatch_scope(
        target,
        stacks=stacks_map,
        security={} if security is None else security,
        deployments=DEPLOYMENTS,
        targets=TARGETS,
    )


class ImagewatchScope(unittest.TestCase):
    def test_every_service_image_is_listed(self):
        images = scope(stacks())["images"]
        self.assertEqual(
            images,
            [
                {"name": "one/app", "ref": "ghcr.io/a/one:1.2.3"},
                {"name": "one/db", "ref": "postgres:16-alpine"},
            ],
        )

    def test_a_dormant_stack_contributes_nothing(self):
        maps = stacks(one={"dormant": True, "services": [{"name": "app"}]})
        self.assertEqual(scope(maps)["images"], [])

    def test_a_stack_on_another_target_is_excluded(self):
        self.assertEqual(scope(stacks(), target="beta")["images"], [])

    def test_a_docker_verified_app_pin_is_listed(self):
        security = {
            "tool": {
                "target": "alpha",
                "verify": {"kind": "docker", "image": "ghcr.io/a/tool:4.5.6"},
            }
        }
        images = scope(stacks(), security=security)["images"]
        self.assertIn({"name": "tool", "ref": "ghcr.io/a/tool:4.5.6"}, images)

    def test_a_duplicate_ref_is_scanned_once(self):
        security = {
            "one-app": {
                "target": "alpha",
                "verify": {"kind": "docker", "image": "ghcr.io/a/one:1.2.3"},
            }
        }
        images = scope(stacks(), security=security)["images"]
        refs = [item["ref"] for item in images]
        self.assertEqual(len(refs), len(set(refs)))

    def test_a_non_docker_verify_is_ignored(self):
        security = {
            "tool": {"target": "alpha", "verify": {"kind": "binary", "path": "/usr/bin/x"}}
        }
        self.assertEqual(scope(stacks(), security=security)["images"], scope(stacks())["images"])

    def test_an_unknown_target_is_refused(self):
        with self.assertRaisesRegex(surface.InventoryError, "unknown target"):
            scope(stacks(), target="ghost")

    def test_the_repository_scope_names_the_running_refs(self):
        images = surface.imagewatch_scope("apps.example.com")["images"]
        refs = [item["ref"] for item in images]
        self.assertTrue(
            any(r.startswith("ghcr.io/leonistor/grimoire:1.4.0-lex.2@sha256:") for r in refs)
        )
        self.assertIn("ghcr.io/usekaneo/kaneo:2.50.0", refs)
        self.assertIn("postgres:16-alpine", refs)
        self.assertEqual(len(refs), len(set(refs)))


class ValidateImagewatch(unittest.TestCase):
    def validate(self, stacks_map, security=None):
        surface.validate_imagewatch(
            stacks=stacks_map,
            security={} if security is None else security,
            deployments=DEPLOYMENTS,
            targets=TARGETS,
        )

    def test_a_minimal_scope_validates(self):
        self.validate(stacks())

    def test_an_untagged_ref_is_refused(self):
        maps = stacks(
            one={
                "dormant": False,
                "services": [{"name": "app", "image": "ghcr.io/a/one"}],
            }
        )
        with self.assertRaisesRegex(surface.InventoryError, "one/app"):
            self.validate(maps)

    def test_a_latest_pin_is_refused(self):
        maps = stacks(
            one={
                "dormant": False,
                "services": [{"name": "app", "image": "ghcr.io/a/one:latest"}],
            }
        )
        with self.assertRaisesRegex(surface.InventoryError, "latest"):
            self.validate(maps)

    def test_a_tag_before_a_digest_is_fine(self):
        maps = stacks(
            one={
                "dormant": False,
                "services": [
                    {"name": "app", "image": "ghcr.io/a/one:1.2.3@sha256:abc"}
                ],
            }
        )
        self.validate(maps)

    def test_the_repository_declaration_validates(self):
        surface.validate_imagewatch()
        surface.validate()


if __name__ == "__main__":
    unittest.main()
