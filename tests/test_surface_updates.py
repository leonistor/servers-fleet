"""The update watch's declaration: every stack is named, and every pin has an owner.

The source of a pin is the point of these tests: a stack's version comes from the
compose file that already declares it, an app pin's from `SECURITY`. A test with
synthetic maps proves the rules without depending on the real stacks, and one test
against the repository proves the two agree.
"""

import unittest

import stacks_decl
import surface

STACKS = {"one": {"image": "ghcr.io/a/one:1.2.3"}}


class ValidateUpdates(unittest.TestCase):
    def test_a_minimal_declaration_validates(self):
        surface.validate_updates(
            updates={"one": {"repo": "a/one"}}, security={}, stacks=STACKS
        )

    def test_every_stack_must_be_named(self):
        with self.assertRaisesRegex(surface.InventoryError, "two"):
            surface.validate_updates(
                updates={"one": {"repo": "a/one"}},
                security={},
                stacks={**STACKS, "two": {"image": "ghcr.io/a/two:2.0.0"}},
            )

    def test_an_entry_that_names_no_stack_is_refused(self):
        with self.assertRaisesRegex(surface.InventoryError, "names no stack"):
            surface.validate_updates(
                updates={"one": {"repo": "a/one"}, "ghost": {"repo": "a/ghost"}},
                security={},
                stacks=STACKS,
            )

    def test_a_repo_must_be_owner_and_name(self):
        for repo in ("one", "a/", "/one", "a/b/c", "https://github.com/a/one"):
            with self.assertRaises(surface.InventoryError, msg=repo):
                surface.validate_updates(
                    updates={"one": {"repo": repo}}, security={}, stacks=STACKS
                )

    def test_no_feed_needs_a_reason(self):
        with self.assertRaisesRegex(surface.InventoryError, "needs a reason"):
            surface.validate_updates(
                updates={"one": {"repo": None}}, security={}, stacks=STACKS
            )

    def test_a_stack_image_must_carry_a_comparable_tag(self):
        for image in ("ghcr.io/a/one", "ghcr.io/a/one:latest", "ghcr.io/a/one@sha256:abc"):
            with self.assertRaises(surface.InventoryError, msg=image):
                surface.validate_updates(
                    updates={"one": {"repo": "a/one"}},
                    security={},
                    stacks={"one": {"image": image}},
                )

    def test_a_tag_before_a_digest_is_comparable(self):
        # The fleet pins bytes with a digest and a version with the tag; both live
        # in one reference, and the watch compares the tag.
        image = "ghcr.io/a/one:1.4.0-lex.1@sha256:abc"
        self.assertEqual(surface.image_tag(image), "1.4.0-lex.1")
        surface.validate_updates(
            updates={"one": {"repo": "a/one"}},
            security={},
            stacks={"one": {"image": image}},
        )
        self.assertIsNone(surface.image_tag("ghcr.io/a/one@sha256:abc"))

    def test_an_app_pin_needs_its_security_version(self):
        with self.assertRaisesRegex(surface.InventoryError, "SECURITY version"):
            surface.validate_updates(
                updates={"tool": {"repo": "a/tool", "version_from": "security"}},
                security={"tool": {"version": ""}},
                stacks={},
            )

    def test_version_from_must_be_the_security_source(self):
        with self.assertRaisesRegex(surface.InventoryError, "version_from"):
            surface.validate_updates(
                updates={"one": {"repo": "a/one", "version_from": "compose"}},
                security={},
                stacks=STACKS,
            )

    def test_a_stack_has_one_update_source_not_two(self):
        # `board` is the stack and `kaneo` its SECURITY entry; the stack is watched
        # through its compose pin, and a SECURITY-sourced stack entry is a second copy.
        with self.assertRaisesRegex(surface.InventoryError, "one version has one source"):
            surface.validate_updates(
                updates={"one": {"repo": "a/one", "version_from": "security"}},
                security={"one": {"version": "1.2.3"}},
                stacks=STACKS,
            )

    def test_the_repository_declaration_validates(self):
        surface.validate_updates()


class Pins(unittest.TestCase):
    def test_each_pin_comes_from_the_declaration_that_owns_it(self):
        pins = surface.update_pins()
        by_name = {pin["name"]: pin for pin in pins}
        self.assertEqual(by_name["board"]["pin"], "2.50.0")
        self.assertEqual(by_name["books-rag"]["pin"], "v1.5.6")
        self.assertEqual(by_name["grimoire"]["pin"], "1.4.0-lex.2")
        self.assertEqual(
            by_name["librechat"]["pin"],
            "d4e85d2205c78413ee27d631d7e3b7313556f21d",
        )
        self.assertEqual(by_name["gatus"]["pin"], surface.SECURITY["gatus"]["version"])
        self.assertEqual(
            by_name["filebrowser-quantum"]["pin"],
            surface.SECURITY["filebrowser-quantum"]["version"],
        )

    def test_kaneo_has_one_update_source_not_two(self):
        # `board` is the stack; `kaneo` is its SECURITY entry for the vulnerability
        # check. Only the stack appears in the update watch.
        names = {pin["name"] for pin in surface.update_pins()}
        self.assertIn("board", names)
        self.assertNotIn("kaneo", names)

    def test_every_real_stack_is_watched(self):
        self.assertLessEqual(set(stacks_decl.load()), set(surface.UPDATES))

    def test_a_missing_pin_refuses_the_scope(self):
        with self.assertRaisesRegex(surface.InventoryError, "no pin"):
            surface.update_pins(
                updates={"one": {"repo": "a/one"}},
                security={},
                stacks={"one": {"image": None}},
            )


if __name__ == "__main__":
    unittest.main()
