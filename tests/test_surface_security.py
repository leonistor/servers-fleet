"""The declaration's watch entries and the scope rendered from them."""

import unittest

import surface


class WatchEntries(unittest.TestCase):
    def test_the_declared_watch_is_valid(self):
        surface.validate_security()

    def test_an_entry_for_an_unknown_target_is_rejected(self):
        with self.assertRaises(surface.InventoryError):
            surface.validate_security(
                security={"thing": {"target": "nowhere.example", "feed": "none"}}
            )

    def test_an_unknown_feed_is_rejected(self):
        with self.assertRaises(surface.InventoryError):
            surface.validate_security(
                security={"thing": {"target": "staging.example", "feed": "rss", "version": "1.0"}}
            )

    def test_a_repo_entry_needs_owner_and_name(self):
        for repo in ("gatus", "TwiN/", "/gatus", "a/b/c"):
            with self.assertRaises(surface.InventoryError, msg=repo):
                surface.validate_security(
                    security={
                        "thing": {
                            "target": "staging.example",
                            "feed": "repo",
                            "repo": repo,
                            "version": "1.0",
                        }
                    }
                )

    def test_a_watched_entry_needs_a_version(self):
        for version in (None, "", "   ", 5):
            with self.assertRaises(surface.InventoryError, msg=repr(version)):
                surface.validate_security(
                    security={
                        "thing": {
                            "target": "staging.example",
                            "feed": "repo",
                            "repo": "TwiN/gatus",
                            "version": version,
                        }
                    }
                )

    def test_an_osv_entry_needs_a_package_and_ecosystem(self):
        with self.assertRaises(surface.InventoryError):
            surface.validate_security(
                security={
                    "thing": {
                        "target": "staging.example",
                        "feed": "osv",
                        "package": "linkding",
                        "version": "1.0",
                    }
                }
            )

    def test_a_verify_block_must_name_a_docker_image(self):
        for verify in ({"kind": "binary", "image": "x"}, {"kind": "docker"}, "docker"):
            with self.assertRaises(surface.InventoryError, msg=repr(verify)):
                surface.validate_security(
                    security={
                        "thing": {
                            "target": "staging.example",
                            "feed": "repo",
                            "repo": "TwiN/gatus",
                            "version": "1.0",
                            "verify": verify,
                        }
                    }
                )

    def test_an_nvd_keyword_must_not_be_blank(self):
        with self.assertRaises(surface.InventoryError):
            surface.validate_security(
                security={
                    "thing": {
                        "target": "staging.example",
                        "feed": "repo",
                        "repo": "TwiN/gatus",
                        "version": "1.0",
                        "nvd": "  ",
                    }
                }
            )


class Scope(unittest.TestCase):
    def test_the_scope_names_only_that_targets_entries(self):
        scope = surface.security_scope("dev.example.com")
        self.assertEqual(scope["target"], "dev.example.com")
        self.assertEqual([entry["name"] for entry in scope["watch"]], ["gatus"])
        entry = scope["watch"][0]
        self.assertEqual(entry["feed"], "repo")
        self.assertEqual(entry["repo"], "TwiN/gatus")
        self.assertEqual(entry["version"], "5.38.0")
        # The note is for the reader of the declaration, not the runner.
        self.assertNotIn("note", entry)

    def test_a_target_with_no_entries_renders_an_empty_scope(self):
        self.assertEqual(surface.security_scope("staging.example"), {"target": "staging.example", "watch": []})

    def test_an_unknown_target_is_rejected(self):
        with self.assertRaises(surface.InventoryError):
            surface.security_scope("nowhere.example")

    def test_the_scope_carries_no_note_and_no_secret(self):
        entry = surface.security_scope("dev.example.com")["watch"][0]
        self.assertLessEqual(
            set(entry),
            {"name", "feed", "repo", "package", "ecosystem", "version", "verify", "nvd"},
        )


if __name__ == "__main__":
    unittest.main()
