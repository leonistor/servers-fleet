"""Tests for rendering a project's generated declaration.

What is being tested is what makes the generated file reviewable: it is a pure
function of the manifest, so the same inputs are byte-identical and a diff shows
exactly what changed; it is valid Python that declares the same maps the
hand-written entries use; and a static deployment never acquires a unit or a
capture it does not have.
"""

import pathlib
import tempfile
import unittest

import onboard_manifest
import onboard_render

PROCESS = """
[project]
slug = "proposal-site"
name = "La Ade site"
description = "a client proposal site, served from its release tree"

[build]
command = "bun run ci"
artifact = "dist"
members = ["dist", "package.json", "bun.lock"]

[run]
command = "node dist/server/entry.mjs"
port = 4321
env = ["HOST", "PORT", "NODE_ENV"]
persists_state = true
data_paths = ["/srv/proposal-site/uploads"]

[verify]
path = "/"
status = 200
"""

STATIC = """
[project]
slug = "sweet-shop"
name = "Sweet Shop"
description = "a small shop's public catalogue"

[build]
command = "bun run ci"
artifact = "dist"
"""


def manifest(tmp: str, text: str) -> onboard_manifest.Manifest:
    root = pathlib.Path(tmp)
    (root / "dist").mkdir(parents=True, exist_ok=True)
    (root / onboard_manifest.MANIFEST_NAME).write_text(text)
    return onboard_manifest.read(root / onboard_manifest.MANIFEST_NAME)


def declared(text: str) -> dict:
    """Execute the rendered declaration and return its maps, the way surface.py loads it."""
    namespace: dict = {}
    exec(compile(text, "<declaration>", "exec"), namespace)  # noqa: S102 - it is our own text
    return namespace


class Process(unittest.TestCase):
    def render(self, text: str = PROCESS, target: str = "dev.example.com",
               host: str = "proposal-site.dev.example.com", digest: str = "a" * 64) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            return onboard_render.declaration(manifest(tmp, text), target, host, digest)

    def test_the_same_manifest_renders_the_same_bytes(self):
        self.assertEqual(self.render(), self.render())

    def test_one_changed_field_changes_exactly_that_line(self):
        first = self.render().splitlines()
        second = self.render(PROCESS.replace("port = 4321", "port = 4322")).splitlines()
        changed = [(a, b) for a, b in zip(first, second, strict=False) if a != b]
        self.assertEqual(len(first), len(second))
        self.assertTrue(any("4322" in b for _, b in changed))
        self.assertTrue(all("port" in a or "PORT" in a or "value" in a or "4321" in a
                            for a, _ in changed))

    def test_the_declaration_declares_every_map(self):
        maps = declared(self.render())
        self.assertEqual(maps["ROUTES"][0]["host"], "proposal-site.dev.example.com")
        self.assertEqual(maps["ROUTES"][0]["upstream"], {"kind": "port", "value": 4321})
        self.assertEqual(maps["DEPLOYMENTS"]["proposal-site"]["unit"], "proposal-site-site.service")
        self.assertEqual(maps["DEPLOYMENTS"]["proposal-site"]["shape"], "process")
        self.assertEqual(maps["DEPLOYMENTS"]["proposal-site"]["supervision"], "systemd")
        self.assertEqual(maps["DISPOSITIONS"]["proposal-site"], {"decision": "keep"})
        self.assertEqual(
            maps["DATA"]["proposal-site"]["paths"], ["/srv/proposal-site/releases", "/srv/proposal-site/uploads"]
        )
        self.assertEqual(
            [capture["path"] for capture in maps["BACKUP"]["proposal-site"]["captures"]],
            ["/srv/proposal-site/releases", "/srv/proposal-site/uploads"],
        )

    def test_the_description_is_the_purpose_and_appears_once(self):
        text = self.render()
        self.assertEqual(
            declared(text)["DEPLOYMENTS"]["proposal-site"]["purpose"],
            "a client proposal site, served from its release tree",
        )
        self.assertNotIn("note", declared(text)["DEPLOYMENTS"]["proposal-site"])
        self.assertEqual(text.count("a client proposal site, served from its release tree"), 1)

    def test_the_project_facts_carry_what_the_deploy_needs(self):
        facts = declared(self.render())["PROJECTS"]["proposal-site"]
        self.assertEqual(facts["shape"], "process")
        self.assertEqual(facts["port"], 4321)
        self.assertEqual(facts["run_command"], "node dist/server/entry.mjs")
        self.assertEqual(facts["artifact_members"], ["dist", "package.json", "bun.lock"])
        self.assertEqual(facts["verify"], {"path": "/", "status": 200})
        self.assertTrue(facts["manifest_digest"].startswith("sha256:"))

    def test_the_header_names_the_source_and_forbids_editing(self):
        text = self.render()
        self.assertIn("do not edit by hand", text)
        self.assertIn("Manifest digest: sha256:" + "a" * 64, text)
        self.assertIn("--host proposal-site.dev.example.com", text)


class Static(unittest.TestCase):
    def test_a_static_deployment_gets_a_file_route_and_no_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = onboard_render.declaration(
                manifest(tmp, STATIC), "dev.example.com", "shop.dev.example.com", "b" * 64
            )
        maps = declared(text)
        self.assertEqual(maps["ROUTES"][0]["upstream"],
                         {"kind": "file", "value": "/var/web/sweet-shop"})
        self.assertNotIn("unit", maps["DEPLOYMENTS"]["sweet-shop"])
        self.assertEqual(maps["DEPLOYMENTS"]["sweet-shop"]["supervision"], "n/a")
        self.assertEqual(maps["DEPLOYMENTS"]["sweet-shop"]["purpose"],
                         "a small shop's public catalogue")
        self.assertEqual(maps["DATA"]["sweet-shop"]["paths"], [])
        self.assertNotIn("BACKUP", maps)
        self.assertNotIn("port", maps["PROJECTS"]["sweet-shop"])


class Values(unittest.TestCase):
    def test_a_persisting_process_names_its_release_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            values = onboard_render.values_for(
                manifest(tmp, PROCESS), "dev.example.com", "proposal-site.dev.example.com"
            )
        self.assertEqual(values["release_root"], "/srv/proposal-site/releases")
        self.assertIn("persists state", values["persists_sentence"])
        self.assertEqual(values["risk"], "internal")

    def test_a_static_project_says_a_rebuild_reproduces_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            values = onboard_render.values_for(
                manifest(tmp, STATIC), "dev.example.com", "shop.dev.example.com"
            )
        self.assertIn("rebuild reproduces it", values["persists_sentence"])


class Substitution(unittest.TestCase):
    def test_a_placeholder_with_no_value_is_refused(self):
        with self.assertRaises(onboard_render.RenderError) as caught:
            onboard_render.render("x @@missing@@", {"present": "y"})
        self.assertIn("missing", str(caught.exception))

    def test_values_are_substituted_everywhere_they_appear(self):
        self.assertEqual(
            onboard_render.render("@@a@@ and @@a@@!", {"a": "b"}), "b and b!"
        )

    def test_a_dollar_and_a_brace_are_left_alone(self):
        text = 'f"{{literal}}" and $HOME stay'
        self.assertEqual(onboard_render.render(text, {}), text)


if __name__ == "__main__":
    unittest.main()