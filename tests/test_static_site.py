"""Tests for the static-deploy derivation.

Offline and pure: no target is contacted, and the artifact cases use a temporary
directory. What is being tested is the refusal — a deploy that guesses its document
root or installs an empty tree is the failure this module exists to prevent.
"""

import pathlib
import tempfile
import unittest

import static_site


class DocumentRoot(unittest.TestCase):
    def test_the_declared_route_supplies_the_document_root(self):
        routes = [
            {"host": "site.example", "target": "t", "deployment": "site",
             "upstream": {"kind": "file", "value": "/var/web/site"}},
        ]
        self.assertEqual(static_site.document_root("t", "site", routes), "/var/web/site")

    def test_dev_serves_un_pe_from_a_file_upstream(self):
        self.assertEqual(
            static_site.document_root("dev.example.com", "demo-site"), "/var/web/demo-site"
        )

    def test_a_deployment_with_no_route_is_refused(self):
        routes = [
            {"host": "site.example", "target": "t", "deployment": "other",
             "upstream": {"kind": "file", "value": "/var/web/other"}},
        ]
        with self.assertRaises(static_site.StaticSiteError):
            static_site.document_root("t", "site", routes)

    def test_a_port_upstream_is_not_a_document_root(self):
        # storefront-app is a process behind :4321; there is nothing to install into.
        with self.assertRaises(static_site.StaticSiteError):
            static_site.document_root("storefront.example.com", "storefront-app")

    def test_two_document_roots_are_refused_rather_than_chosen(self):
        routes = [
            {"host": "a.example", "target": "t", "deployment": "site",
             "upstream": {"kind": "file", "value": "/var/web/a"}},
            {"host": "b.example", "target": "t", "deployment": "site",
             "upstream": {"kind": "file", "value": "/var/web/b"}},
        ]
        with self.assertRaises(static_site.StaticSiteError):
            static_site.document_root("t", "site", routes)


class Artifact(unittest.TestCase):
    def test_a_built_tree_is_returned(self):
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "index.html").write_text("<title>x</title>")
            self.assertEqual(static_site.artifact(tmp), pathlib.Path(tmp))

    def test_a_missing_build_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(static_site.StaticSiteError):
                static_site.artifact(pathlib.Path(tmp) / "dist")

    def test_a_directory_without_index_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "assets").mkdir()
            with self.assertRaises(static_site.StaticSiteError):
                static_site.artifact(tmp)


if __name__ == "__main__":
    unittest.main()
