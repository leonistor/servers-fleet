"""Tests for the rendered Caddyfile.

Offline and pure, like the rest of the suite: every test reads `surface.ROUTES`
and the text `caddyfile.render()` produces. The two syntax tests shell out to
`caddy` and skip when it is not installed, so the suite still runs on a target
without it.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

import caddyfile
import surface


def _routes(target):
    return [route for route in surface.ROUTES if route["target"] == target]


def _rendered_hosts(text):
    """Every host a rendered Caddyfile declares, in block order.

    Parsed rather than searched: `shop.example.org` is a substring of `www.shop.example.org`, so a
    naive `count()` would report the customer target's three names twice.
    """
    hosts = []
    for line in text.splitlines():
        if line.endswith(" {") and not line.startswith("\t"):
            hosts.extend(host.strip() for host in line[:-2].split(","))
    return hosts


class Rendering(unittest.TestCase):
    def test_every_declared_route_appears_exactly_once(self):
        for target in surface.TARGETS:
            declared = sorted(route["host"] for route in _routes(target))
            self.assertEqual(sorted(_rendered_hosts(caddyfile.render(target))), declared)

    def test_a_target_renders_only_its_own_hosts(self):
        for target in surface.TARGETS:
            text = caddyfile.render(target)
            for other in surface.TARGETS:
                if other == target:
                    continue
                for route in _routes(other):
                    self.assertNotIn(route["host"], text)

    def test_hosts_sharing_a_deployment_and_upstream_share_one_block(self):
        # The customer target's three h-ct names are one site with one certificate.
        groups = caddyfile.groups("storefront.example.com")
        shop = [g for g in groups if g["deployment"] == "storefront-app"]
        self.assertEqual(len(shop), 1)
        self.assertEqual(
            shop[0]["hosts"], ["shop.example.org", "www.shop.example.org", "shop.example.com"]
        )
        self.assertEqual(shop[0]["upstream"], {"kind": "port", "value": 4321})

        groups = caddyfile.groups("apps.example.com")
        site = [g for g in groups if g["deployment"] == "apps-site"]
        self.assertEqual(len(site), 1)
        self.assertEqual(
            site[0]["hosts"], ["example.net", "www.example.net", "apps.example.com"]
        )

    def test_a_shared_deployment_on_two_upstreams_stays_two_blocks(self):
        routes = [
            {"host": "a.example", "target": "t", "deployment": "d",
             "upstream": {"kind": "port", "value": 8000}},
            {"host": "b.example", "target": "t", "deployment": "d",
             "upstream": {"kind": "port", "value": 8001}},
        ]
        groups = caddyfile.groups("t", routes)
        self.assertEqual([g["hosts"] for g in groups], [["a.example"], ["b.example"]])

    def test_each_upstream_kind_renders_its_directives(self):
        routes = [
            {"host": "port.example", "target": "t", "deployment": "p",
             "upstream": {"kind": "port", "value": 8080}},
            {"host": "file.example", "target": "t", "deployment": "f",
             "upstream": {"kind": "file", "value": "/srv/site"}},
            {"host": "container.example", "target": "t", "deployment": "c",
             "upstream": {"kind": "container", "value": "app:9000"}},
        ]
        text = caddyfile.render("t", routes)
        self.assertIn("port.example {\n\treverse_proxy localhost:8080\n}", text)
        self.assertIn("file.example {\n\troot * /srv/site\n\tfile_server\n}", text)
        self.assertIn("container.example {\n\treverse_proxy app:9000\n}", text)

    def test_a_target_with_no_routes_renders_the_global_block_alone(self):
        text = caddyfile.render("staging.example")
        self.assertIn(caddyfile.ADMIN_LISTEN, text)
        self.assertNotIn("reverse_proxy", text)
        self.assertNotIn("file_server", text)
        self.assertEqual(caddyfile.groups("staging.example"), [])

    def test_dev_serves_un_pe_from_its_declared_document_root(self):
        # The M5 lab mouse: dev's site block, rendered and not hand-written. The
        # whole-host upstream keeps its document root, now as the bare fallback.
        # `dev` carries one other deployment (`proposal-site`), so the group is selected by
        # name rather than by being the only one.
        groups = caddyfile.groups("dev.example.com")
        unpe = [group for group in groups if group["deployment"] == "demo-site"]
        self.assertEqual(len(unpe), 1)
        self.assertEqual(unpe[0]["hosts"], ["dev.example.com"])
        self.assertEqual(unpe[0]["upstream"], {"kind": "file", "value": "/var/web/demo-site"})
        text = caddyfile.render("dev.example.com")
        self.assertIn("handle {\n\t\troot * /var/web/demo-site\n\t\tfile_server\n\t}", text)

    def test_the_global_block_comes_before_any_site(self):
        # Caddy rejects a global options block that is not first.
        for target in surface.TARGETS:
            text = caddyfile.render(target)
            self.assertTrue(text.startswith(caddyfile.HEADER + "\n{\n"))

    def test_render_is_stable_and_ends_with_one_newline(self):
        for target in surface.TARGETS:
            first = caddyfile.render(target)
            self.assertEqual(first, caddyfile.render(target))
            self.assertTrue(first.endswith("}\n"))
            self.assertFalse(first.endswith("\n\n"))


class PathRendering(unittest.TestCase):
    """A route with `paths` renders handles; a route without one does not."""

    def _dev_route(self):
        return next(r for r in surface.ROUTES if r["host"] == "dev.example.com")

    def test_dev_handles_every_declared_path_and_keeps_the_fallback(self):
        route = self._dev_route()
        self.assertTrue(route["paths"])
        text = caddyfile.render("dev.example.com")
        for handle in route["paths"]:
            self.assertIn(f"handle {handle['path']} {{", text)
        # `/` still serves demo-site: the whole-host upstream is the bare handle.
        self.assertIn("handle {\n\t\troot * /var/web/demo-site\n\t\tfile_server\n\t}", text)

    def test_the_health_handle_names_the_declared_address(self):
        address = surface.TARGETS["apps.example.com"]["address"]
        text = caddyfile.render("dev.example.com")
        health = text[text.index("handle /health {"):]
        self.assertIn(f"remote_ip {address}", health)
        self.assertIn("reverse_proxy @from_apps_example_com localhost:8080", health)

    def test_an_allowlist_path_proxies_before_it_refuses(self):
        # Caddy sorts `respond` before `reverse_proxy`; the refusal must not
        # swallow the allowed requests, so the directives are pinned in `route`.
        text = caddyfile.render("dev.example.com")
        allowed = text[text.index("handle /health {"):text.index("handle {\n\t\troot")]
        self.assertIn("\t\troute {", allowed)
        address = surface.TARGETS["apps.example.com"]["address"]
        self.assertIn(f"remote_ip {address}", allowed)
        self.assertIn("reverse_proxy @from_apps_example_com localhost:8080", allowed)
        self.assertLess(allowed.index("reverse_proxy"), allowed.index("respond"))

    def test_a_route_without_paths_renders_byte_identically_to_before(self):
        routes = [{"host": "plain.example", "target": "plain", "deployment": "d",
                   "upstream": {"kind": "port", "value": 8080}}]
        expected = (
            caddyfile.HEADER + "\n"
            "{\n\tadmin " + caddyfile.ADMIN_LISTEN + "\n}\n\n"
            "plain.example {\n\treverse_proxy localhost:8080\n}\n"
        )
        self.assertEqual(caddyfile.render("plain", routes), expected)
        self.assertNotIn("handle", expected)
        # the customer target must not be quietly wrapped in handles either
        self.assertNotIn("handle", caddyfile.render("storefront.example.com"))

    def test_allow_from_without_an_address_is_refused(self):
        targets = dict(surface.TARGETS)
        targets["no-address.example"] = {"risk": "scratch"}
        routes = [{"host": "h.example", "target": "t", "deployment": "d",
                   "upstream": {"kind": "file", "value": "/srv/web"},
                   "paths": [{"path": "/health",
                              "upstream": {"kind": "port", "value": 8080},
                              "allow_from": ["no-address.example"]}]}]
        with self.assertRaises(ValueError) as caught:
            caddyfile.render("t", routes, targets=targets)
        self.assertIn("no-address.example", str(caught.exception))
        self.assertIn("no address", str(caught.exception))


class RealDeclaration(unittest.TestCase):
    def test_the_files_route_is_one_proxy_and_no_listing(self):
        text = caddyfile.render("apps.example.com")
        files = text[text.index("files.example.net {"):]
        files = files[:files.index("\n}\n") + 3]
        self.assertIn("reverse_proxy localhost:8090", files)
        self.assertNotIn("browse", files)
        self.assertNotIn("/upload", files)


@unittest.skipUnless(shutil.which("caddy"), "caddy is not installed")
class Syntax(unittest.TestCase):
    """The render must be a Caddyfile Caddy accepts, not merely a string."""

    def _caddy(self, *args, stdin=None):
        return subprocess.run(
            ["caddy", *args], input=stdin, capture_output=True, text=True
        )

    def test_every_target_adapts(self):
        for target in surface.TARGETS:
            result = self._caddy(
                "adapt", "--config", "-", "--adapter", "caddyfile",
                stdin=caddyfile.render(target),
            )
            self.assertEqual(result.returncode, 0, f"{target}: {result.stderr}")

    def test_the_render_is_already_formatted(self):
        for target in surface.TARGETS:
            result = self._caddy("fmt", "-", stdin=caddyfile.render(target))
            self.assertEqual(result.stdout, caddyfile.render(target), target)

    def test_the_dev_render_validates(self):
        # The wildcard push path is a `handle` path matcher, not `path_regexp`;
        # this proves Caddy 2 accepts the rendered shape as a whole.
        with tempfile.NamedTemporaryFile("w", suffix=".caddyfile", delete=False) as fh:
            fh.write(caddyfile.render("dev.example.com"))
            path = fh.name
        try:
            result = self._caddy("validate", "--config", path, "--adapter", "caddyfile")
            self.assertEqual(result.returncode, 0, result.stderr)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
