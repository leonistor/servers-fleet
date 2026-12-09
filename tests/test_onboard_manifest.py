"""Tests for reading a project's `fleet.toml`.

What is being tested is what would silently produce a wrong deployment: a fleet
fact smuggled into the manifest, a shape guessed from a missing run command, an
artifact that is not there, and the paths a process deployment keeps state in.
Every test builds its own temporary project, so nothing reads this repository's
own files.
"""

import pathlib
import tempfile
import unittest

import onboard_manifest

STATIC = """
[project]
slug = "sweet-shop"
name = "Sweet Shop"
description = "a small shop's public catalogue"

[build]
command = "bun run ci"
artifact = "dist"

[verify]
path = "/"
"""

PROCESS = """
[project]
slug = "proposal-site"
name = "La Ade site"
description = "a client proposal site, served from its release tree"

[build]
command = "bun run ci"
artifact = "dist"

[run]
command = "node dist/server/entry.mjs"
port = 4321
env = ["HOST", "PORT", "NODE_ENV"]
persists_state = true
data_paths = ["/srv/proposal-site/uploads"]

[runtime]
node = "24.18.0"
bun = "1.4.4"

[verify]
path = "/"
status = 200

[database]
engine = "sqlite"
"""


def project(tmp: str, manifest: str | None = STATIC, artifact: str = "dist") -> pathlib.Path:
    """A throwaway project root with a build, and optionally a manifest."""
    root = pathlib.Path(tmp)
    (root / artifact).mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        (root / onboard_manifest.MANIFEST_NAME).write_text(manifest)
    return root


class Reading(unittest.TestCase):
    def read(self, manifest: str, artifact: str = "dist") -> onboard_manifest.Manifest:
        with tempfile.TemporaryDirectory() as tmp:
            root = project(tmp, manifest, artifact)
            return onboard_manifest.read(root / onboard_manifest.MANIFEST_NAME)

    def test_a_static_manifest_infers_the_static_shape(self):
        manifest = self.read(STATIC)
        self.assertEqual(manifest.shape, "static")
        self.assertIsNone(manifest.release_root)
        self.assertEqual(manifest.artifact.name, "dist")
        self.assertEqual(manifest.description, "a small shop's public catalogue")

    def test_a_run_command_makes_it_a_process_and_names_its_release_tree(self):
        manifest = self.read(PROCESS)
        self.assertEqual(manifest.shape, "process")
        self.assertEqual(manifest.port, 4321)
        self.assertEqual(manifest.env, ("HOST", "PORT", "NODE_ENV"))
        self.assertEqual(manifest.runtime, {"node": "24.18.0", "bun": "1.4.4"})
        self.assertEqual(manifest.release_root, "/srv/proposal-site/releases")
        self.assertEqual(manifest.database, "sqlite")

    def test_a_persisting_deployment_keeps_its_release_tree_first(self):
        manifest = self.read(PROCESS)
        self.assertEqual(
            manifest.data_paths_all,
            ("/srv/proposal-site/releases", "/srv/proposal-site/uploads"),
        )

    def test_a_non_persisting_deployment_keeps_only_what_it_named(self):
        manifest = self.read(PROCESS.replace("persists_state = true", "persists_state = false"))
        self.assertEqual(manifest.data_paths_all, ("/srv/proposal-site/uploads",))

    def test_extra_members_are_kept_in_the_order_written(self):
        manifest = self.read(
            STATIC.replace(
                'artifact = "dist"',
                'artifact = "dist"\nmembers = ["dist", "package.json", "bun.lock"]',
            )
        )
        self.assertEqual(manifest.members, ("dist", "package.json", "bun.lock"))

    def test_the_digest_follows_the_manifest_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = project(tmp, STATIC)
            path = root / onboard_manifest.MANIFEST_NAME
            first = onboard_manifest.digest(path)
            path.write_text(STATIC + "\n")
            self.assertNotEqual(first, onboard_manifest.digest(path))


class Refusals(unittest.TestCase):
    def assertRefused(self, manifest: str, fragment: str, artifact: str = "dist"):
        with tempfile.TemporaryDirectory() as tmp:
            root = project(tmp, manifest, artifact)
            with self.assertRaises(onboard_manifest.ManifestError) as caught:
                onboard_manifest.read(root / onboard_manifest.MANIFEST_NAME)
            self.assertIn(fragment, str(caught.exception))

    def test_a_fleet_fact_is_refused_and_named(self):
        for key in ("target", "host", "route", "risk", "supervision", "unit", "exposure"):
            with self.subTest(key=key):
                self.assertRefused(
                    STATIC.replace("[build]", f'{key} = "x"\n\n[build]'),
                    "belongs to the fleet",
                )

    def test_a_fleet_fact_inside_a_table_is_refused(self):
        self.assertRefused(
            STATIC.replace('artifact = "dist"', 'artifact = "dist"\nhost = "x"'),
            "belongs to the fleet",
        )

    def test_an_unknown_table_or_key_is_refused(self):
        self.assertRefused(STATIC + "\n[deploy]\nwhere = \"dev\"\n", "unknown table")
        self.assertRefused(
            STATIC.replace('artifact = "dist"', 'artifact = "dist"\nartefact = "x"'),
            "unknown key",
        )

    def test_a_missing_build_is_refused(self):
        self.assertRefused('[project]\nslug = "x"\n', "build is required")

    def test_a_missing_or_empty_description_is_refused_and_names_the_field(self):
        missing = STATIC.replace(
            'description = "a small shop\'s public catalogue"\n', ""
        )
        self.assertRefused(missing, "project.description")
        for empty in ("", "   "):
            with self.subTest(description=empty):
                self.assertRefused(
                    STATIC.replace(
                        'description = "a small shop\'s public catalogue"',
                        f'description = "{empty}"',
                    ),
                    "project.description must be a non-empty string",
                )

    def test_a_missing_artifact_directory_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = project(tmp, STATIC)
            (root / "dist").rmdir()
            with self.assertRaises(onboard_manifest.ManifestError) as caught:
                onboard_manifest.read(root / onboard_manifest.MANIFEST_NAME)
            self.assertIn("does not exist", str(caught.exception))

    def test_an_artifact_outside_the_project_is_refused(self):
        self.assertRefused(
            STATIC.replace('artifact = "dist"', 'artifact = "../"'), "leaves the project"
        )

    def test_an_invalid_slug_is_refused(self):
        for slug in ("Proposal-site", "proposal_site", "-proposal-site", "x" * 40):
            with self.subTest(slug=slug):
                self.assertRefused(
                    STATIC.replace('slug = "sweet-shop"', f'slug = "{slug}"'), "slug"
                )

    def test_a_run_command_without_a_port_is_refused(self):
        self.assertRefused(
            PROCESS.replace("port = 4321\n", ""), "run.port must be a port number"
        )

    def test_a_metadata_or_secret_variable_is_refused(self):
        self.assertRefused(
            PROCESS.replace('env = ["HOST", "PORT", "NODE_ENV"]', 'env = ["HOST", "DATABASE_URL"]'),
            "cannot render",
        )

    def test_a_members_list_must_hold_the_artifact(self):
        self.assertRefused(
            STATIC.replace('artifact = "dist"', 'artifact = "dist"\nmembers = ["package.json"]'),
            "must include the artifact",
        )


    def test_a_data_path_outside_srv_is_refused(self):
        self.assertRefused(
            PROCESS.replace('"/srv/proposal-site/uploads"', '"/opt/proposal-site"'), "under /srv"
        )

    def test_an_unknown_database_engine_is_refused(self):
        self.assertRefused(
            PROCESS.replace('engine = "sqlite"', 'engine = "mysql"'), "database.engine"
        )

    def test_malformed_toml_is_refused(self):
        self.assertRefused("[project\nslug = 1", "not valid TOML")

    def test_a_missing_manifest_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = project(tmp, None)
            with self.assertRaises(onboard_manifest.ManifestError) as caught:
                onboard_manifest.read(root / onboard_manifest.MANIFEST_NAME)
            self.assertIn("no manifest", str(caught.exception))


class Starter(unittest.TestCase):
    def test_the_starter_is_valid_toml_and_refuses_nothing_it_should_not(self):
        import tomllib

        document = tomllib.loads(onboard_manifest.starter("sweet-shop", "Sweet Shop"))
        self.assertEqual(document["project"]["slug"], "sweet-shop")
        self.assertTrue(document["project"]["description"].strip())
        self.assertEqual(document["build"]["artifact"], "dist")
        self.assertNotIn("run", document)


if __name__ == "__main__":
    unittest.main()