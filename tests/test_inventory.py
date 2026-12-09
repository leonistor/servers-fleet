"""Tests for the declared surface.

Small and behavioural: each test corresponds to a scenario in
openspec/changes/declare-target-surface/specs/server-inventory/spec.md.
"""

import unittest

import surface as inv


class RiskByName(unittest.TestCase):
    """`risk_of` is how a deploy file learns a host's class — including a guest."""

    def test_a_declared_target_answers_with_its_own_class(self):
        for name, target in inv.TARGETS.items():
            self.assertEqual(inv.risk_of(name), target["risk"], name)

    def test_a_test_bed_guest_is_scratch(self):
        for name in ("vm-1", "vm-etckeeper", "vm-staging-clone"):
            self.assertEqual(inv.risk_of(name), "scratch", name)

    def test_an_unrecognised_name_raises_rather_than_defaulting(self):
        for name in ("nope", "vmx1", "vm", "vm_1", "server.example"):
            with self.assertRaises(inv.InventoryError, msg=name):
                inv.risk_of(name)

    def test_the_error_names_the_prefix(self):
        with self.assertRaises(inv.InventoryError) as raised:
            inv.risk_of("typo.example")
        self.assertIn(inv.TEST_BED_PREFIX, str(raised.exception))

    def test_a_target_may_not_use_the_test_bed_prefix(self):
        clashing = {"vm-1": {"risk": "scratch"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_targets(clashing)

    def test_the_host_list_is_the_declared_fleet(self):
        import inventory

        self.assertEqual([name for name, _ in inventory.hosts], list(inv.TARGETS))
        self.assertFalse([name for name, _ in inventory.hosts
                          if name.startswith(inv.TEST_BED_PREFIX)])


class VirtDeclaration(unittest.TestCase):
    """The test-bed host is declared, and what a guest is built from is pinned."""

    def test_accepts_the_real_declaration(self):
        inv.validate_virt()

    def test_the_host_is_a_declared_target(self):
        with self.assertRaises(inv.InventoryError):
            inv.validate_virt(virt={"nowhere.example": dict(inv.VIRT["staging.example"])})

    def test_the_customer_box_may_not_host_the_bed(self):
        with self.assertRaises(inv.InventoryError) as raised:
            inv.validate_virt(virt={"storefront.example.com": dict(inv.VIRT["staging.example"])})
        self.assertIn("customer", str(raised.exception))

    def test_the_pool_is_absolute(self):
        bad = dict(inv.VIRT["staging.example"], pool="images")
        with self.assertRaises(inv.InventoryError):
            inv.validate_virt(virt={"staging.example": bad})

    def test_the_digest_is_a_full_sha512(self):
        for broken in ("deadbeef", inv.VIRT["staging.example"]["base_sha512"][:-1],
                       inv.VIRT["staging.example"]["base_sha512"].upper()):
            with self.assertRaises(inv.InventoryError, msg=broken[:16]):
                inv.validate_virt(virt={"staging.example": dict(inv.VIRT["staging.example"],
                                                          base_sha512=broken)})

    def test_guest_sizes_are_positive_integers(self):
        for field in ("vcpus", "memory_mib", "disk_gib"):
            bad = {"staging.example": dict(inv.VIRT["staging.example"],
                                     guest=dict(inv.VIRT["staging.example"]["guest"], **{field: 0}))}
            with self.assertRaises(inv.InventoryError, msg=field):
                inv.validate_virt(virt=bad)


class TestBedSockets(unittest.TestCase):
    """The test-bed host declares the sockets its own daemon binds, and only it."""

    def test_the_declared_host_answers_with_its_allowances(self):
        self.assertEqual(inv.virt_sockets("staging.example"),
                         {("tcp", 53), ("udp", 53), ("udp", 67)})

    def test_every_other_host_grants_nothing(self):
        for name in inv.TARGETS:
            if name == "staging.example":
                continue
            self.assertEqual(inv.virt_sockets(name), set(), name)

    def test_a_bad_socket_is_refused(self):
        for socket in ({"protocol": "icmp", "port": 53}, {"protocol": "tcp", "port": 0},
                       {"protocol": "tcp", "port": "53"}, {"protocol": "tcp"}):
            bad = {"staging.example": dict(inv.VIRT["staging.example"], allowed_sockets=[socket])}
            with self.assertRaises(inv.InventoryError, msg=str(socket)):
                inv.validate_virt(virt=bad)


class TargetValidation(unittest.TestCase):
    def test_accepts_the_real_inventory(self):
        inv.validate_targets()

    def test_rejects_a_target_without_a_risk_class(self):
        bad = {"host": {"os": "debian-13"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_targets(bad)

    def test_rejects_an_unknown_risk_class(self):
        bad = {"host": {"risk": "production"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_targets(bad)

    def test_every_declared_target_is_x86_64(self):
        for name, target in inv.TARGETS.items():
            self.assertEqual(target["arch"], "x86_64", name)

    def test_the_real_declaration_has_one_mirror(self):
        self.assertEqual(inv.mirror_target(), "staging.example")

    def test_rejects_two_targets_claiming_the_mirror(self):
        bad = {
            "a": {"risk": "scratch", "mirror": True},
            "b": {"risk": "internal", "mirror": True},
        }
        with self.assertRaises(inv.InventoryError):
            inv.validate_targets(bad)

    def test_rejects_a_mirror_flag_that_is_not_a_boolean(self):
        bad = {"a": {"risk": "scratch", "mirror": "yes"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_targets(bad)

    def test_a_fleet_without_a_mirror_is_valid(self):
        self.assertIsNone(inv.mirror_target({"a": {"risk": "scratch"}}))

    def test_the_real_declaration_has_one_stacks_host(self):
        self.assertEqual(inv.stacks_target(), "home.example")

    def test_rejects_two_targets_claiming_the_stacks_host(self):
        bad = {
            "a": {"risk": "internal", "stacks": True},
            "b": {"risk": "internal", "stacks": True},
        }
        with self.assertRaises(inv.InventoryError):
            inv.validate_targets(bad)

    def test_rejects_a_stacks_flag_that_is_not_a_boolean(self):
        with self.assertRaises(inv.InventoryError):
            inv.validate_targets({"a": {"risk": "internal", "stacks": "yes"}})

    def test_a_fleet_without_a_stacks_host_is_valid(self):
        self.assertIsNone(inv.stacks_target({"a": {"risk": "internal"}}))


if __name__ == "__main__":
    unittest.main()


class RouteValidation(unittest.TestCase):
    def test_accepts_the_real_routes(self):
        inv.validate_routes()

    def test_rejects_two_routes_claiming_one_hostname(self):
        routes = [
            {"host": "example.test", "target": "dev.example.com",
             "upstream": {"kind": "port", "value": 3000}},
            {"host": "example.test", "target": "dev.example.com",
             "upstream": {"kind": "port", "value": 3001}},
        ]
        with self.assertRaises(inv.InventoryError):
            inv.validate_routes(routes)

    def test_rejects_a_publicly_bound_upstream(self):
        routes = [{"host": "example.test", "target": "dev.example.com",
                   "upstream": {"kind": "port", "value": "0.0.0.0:3000"}}]
        with self.assertRaises(inv.InventoryError):
            inv.validate_routes(routes)

    def test_rejects_a_route_to_an_undeclared_target(self):
        routes = [{"host": "example.test", "target": "ghost.example",
                   "upstream": {"kind": "port", "value": 3000}}]
        with self.assertRaises(inv.InventoryError):
            inv.validate_routes(routes)

    def test_every_declared_upstream_is_loopback_or_a_file(self):
        for route in inv.ROUTES:
            self.assertIn(route["upstream"]["kind"], {"file", "port"})

    def test_accepts_a_route_with_path_handles(self):
        routes = [{"host": "example.test", "target": "dev.example.com",
                   "upstream": {"kind": "file", "value": "/var/web/site"},
                   "paths": [
                       {"path": "/health", "upstream": {"kind": "port", "value": 8080},
                        "allow_from": ["apps.example.com"]},
                       {"path": "/api/v1/endpoints/*/external",
                        "upstream": {"kind": "port", "value": 8080},
                        "methods": ["POST"], "credential": "gatus-push-token"},
                   ]}]
        inv.validate_routes(routes)

    def test_accepts_a_route_with_a_probe_path(self):
        routes = [{"host": "example.test", "target": "dev.example.com",
                   "upstream": {"kind": "port", "value": 3210},
                   "probe_path": "/health"}]
        inv.validate_routes(routes)

    def test_rejects_a_malformed_probe_path(self):
        for probe_path in ("health", "/health?x=1", "/health#frag", "/he alth", 42):
            with self.assertRaisesRegex(inv.InventoryError, "probe_path", msg=probe_path):
                inv.validate_routes([{
                    "host": "example.test", "target": "dev.example.com",
                    "upstream": {"kind": "port", "value": 3210},
                    "probe_path": probe_path,
                }])

    def test_rejects_an_allowlisted_file_path_handle(self):
        routes = [{"host": "example.test", "target": "dev.example.com",
                   "upstream": {"kind": "file", "value": "/var/web/site"},
                   "paths": [{"path": "/private",
                              "upstream": {"kind": "file", "value": "/srv/private"},
                              "allow_from": ["apps.example.com"]}]}]
        with self.assertRaisesRegex(inv.InventoryError, "cannot enforce the allowlist"):
            inv.validate_routes(routes)

    def test_rejects_a_duplicate_path_on_one_host(self):
        routes = [{"host": "example.test", "target": "dev.example.com",
                   "upstream": {"kind": "file", "value": "/var/web/site"},
                   "paths": [
                       {"path": "/health", "upstream": {"kind": "port", "value": 8080}},
                       {"path": "/health", "upstream": {"kind": "port", "value": 8081}},
                   ]}]
        with self.assertRaises(inv.InventoryError):
            inv.validate_routes(routes)

    def test_rejects_a_path_handle_naming_a_public_address(self):
        routes = [{"host": "example.test", "target": "dev.example.com",
                   "upstream": {"kind": "file", "value": "/var/web/site"},
                   "paths": [{"path": "/health",
                              "upstream": {"kind": "port", "value": "0.0.0.0:8080"}}]}]
        with self.assertRaises(inv.InventoryError):
            inv.validate_routes(routes)

    def test_rejects_a_write_path_with_no_credential(self):
        routes = [{"host": "example.test", "target": "dev.example.com",
                   "upstream": {"kind": "file", "value": "/var/web/site"},
                   "paths": [{"path": "/api/write",
                              "upstream": {"kind": "port", "value": 8080},
                              "methods": ["POST"]}]}]
        with self.assertRaises(inv.InventoryError):
            inv.validate_routes(routes)


class DeploymentValidation(unittest.TestCase):
    def test_accepts_the_real_deployments(self):
        inv.validate_deployments()

    def test_every_route_resolves_to_a_declared_deployment(self):
        names = {r["deployment"] for r in inv.ROUTES}
        self.assertTrue(names <= set(inv.DEPLOYMENTS), names - set(inv.DEPLOYMENTS))

    def test_rejects_a_public_deployment_with_no_route(self):
        deployments = {"ghost": {"target": "dev.example.com", "shape": "process",
                                 "exposure": "public", "supervision": "none"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_deployments(deployments=deployments, routes=[])

    def test_rejects_an_internal_deployment_that_is_publicly_routed(self):
        deployments = {"secret": {"target": "dev.example.com", "shape": "process",
                                  "exposure": "internal", "supervision": "none"}}
        routes = [{"host": "leak.test", "target": "dev.example.com",
                   "deployment": "secret", "upstream": {"kind": "port", "value": 3000}}]
        with self.assertRaises(inv.InventoryError):
            inv.validate_deployments(deployments=deployments, routes=routes)

    def test_rejects_a_route_to_an_unknown_deployment(self):
        routes = [{"host": "x.test", "target": "dev.example.com",
                   "deployment": "nope", "upstream": {"kind": "port", "value": 3000}}]
        with self.assertRaises(inv.InventoryError):
            inv.validate_deployments(routes=routes)


class ProbeExpectation(unittest.TestCase):
    def test_a_route_may_declare_a_status_expectation(self):
        routes = [{"host": "a.test", "target": "t", "deployment": "d",
                   "upstream": {"kind": "port", "value": 8080},
                   "expect_status": "< 500"}]
        inv.validate_routes(routes, {"t": {"risk": "internal"}})

    def test_the_files_route_keeps_the_default_expectation(self):
        # `/` answers the app's login page with 200; a 404 is a missing app and the
        # probe's default `== 200` is the assertion worth paging on.
        files = [r for r in inv.ROUTES if r["host"] == "files.example.net"][0]
        self.assertNotIn("expect_status", files)
        self.assertEqual(files["upstream"], {"kind": "port", "value": 8090})

    def test_a_malformed_expectation_is_refused(self):
        for bad in ("200", "== two hundred", "~ 200", "== 99", "== 600"):
            routes = [{"host": "a.test", "target": "t", "deployment": "d",
                       "upstream": {"kind": "port", "value": 8080},
                       "expect_status": bad}]
            with self.assertRaises(inv.InventoryError, msg=bad):
                inv.validate_routes(routes, {"t": {"risk": "internal"}})


class SupervisionValidation(unittest.TestCase):
    def test_the_real_inventory_validates(self):
        inv.validate()

    def test_the_customer_deployments_name_their_unit(self):
        self.assertEqual(inv.DEPLOYMENTS["storefront-app"]["supervision"], "systemd")
        self.assertEqual(inv.DEPLOYMENTS["storefront-app"]["unit"], "storefront-app.service")
        self.assertEqual(inv.DEPLOYMENTS["storefront-admin"]["supervision"], "systemd")
        self.assertEqual(inv.DEPLOYMENTS["storefront-admin"]["unit"], "storefront-app.service")

    def test_rejects_a_process_supervised_by_systemd_with_no_unit(self):
        deployments = {"svc": {"target": "dev.example.com", "shape": "process",
                               "exposure": "internal", "supervision": "systemd"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_supervision(deployments)

    def test_rejects_a_unit_without_systemd_supervision(self):
        deployments = {"svc": {"target": "dev.example.com", "shape": "process",
                               "exposure": "internal", "supervision": "none",
                               "unit": "svc.service"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_supervision(deployments)

    def test_rejects_a_process_marked_not_applicable(self):
        deployments = {"svc": {"target": "dev.example.com", "shape": "process",
                               "exposure": "internal", "supervision": "n/a"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_supervision(deployments)

    def test_accepts_a_compose_deployment_naming_its_stack(self):
        deployments = {"board": {"target": "apps.example.com", "shape": "container",
                                 "exposure": "public", "supervision": "compose",
                                 "stack": "board"}}
        inv.validate_supervision(deployments)

    def test_rejects_compose_supervision_with_no_stack(self):
        deployments = {"board": {"target": "apps.example.com", "shape": "container",
                                 "exposure": "public", "supervision": "compose"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_supervision(deployments)

    def test_rejects_a_stack_on_a_deployment_that_is_not_compose(self):
        deployments = {"board": {"target": "apps.example.com", "shape": "container",
                                 "exposure": "public", "supervision": "none",
                                 "stack": "board"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_supervision(deployments)

    def test_rejects_a_stack_on_a_shape_that_is_not_a_container(self):
        deployments = {"board": {"target": "apps.example.com", "shape": "process",
                                 "exposure": "public", "supervision": "compose",
                                 "stack": "board"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_supervision(deployments)

    def test_rejects_two_deployments_naming_one_stack(self):
        deployments = {
            "board": {"target": "apps.example.com", "shape": "container",
                      "exposure": "public", "supervision": "compose", "stack": "board"},
            "board-copy": {"target": "apps.example.com", "shape": "container",
                           "exposure": "internal", "supervision": "compose", "stack": "board"},
        }
        with self.assertRaises(inv.InventoryError):
            inv.validate_supervision(deployments)


class StackTarget(unittest.TestCase):
    """Where a stack runs, asked of the one accessor the deploy and the console read."""

    def test_a_stack_no_deployment_names_runs_on_the_default_host(self):
        self.assertEqual(inv.stack_target("anything"), "home.example")

    def test_a_graduated_stack_runs_on_its_deployment_target(self):
        deployments = {"board": {"target": "apps.example.com", "stack": "board"}}
        self.assertEqual(inv.stack_target("board", deployments=deployments),
                         "apps.example.com")

    def test_a_fleet_with_no_default_host_still_resolves_a_graduated_stack(self):
        targets = {"apps.example.com": {"risk": "internal"}}
        deployments = {"board": {"target": "apps.example.com", "stack": "board"}}
        self.assertEqual(
            inv.stack_target("board", deployments=deployments, targets=targets),
            "apps.example.com",
        )
        self.assertIsNone(inv.stack_target("other", deployments=deployments, targets=targets))


class DataValidation(unittest.TestCase):
    def test_every_deployment_has_a_data_declaration(self):
        inv.validate_data()

    def test_rejects_a_deployment_without_a_data_declaration(self):
        with self.assertRaises(inv.InventoryError):
            inv.validate_data(deployments={"ghost": {}}, data={})

    def test_rejects_a_relative_data_path(self):
        data = {n: dict(v) for n, v in inv.DATA.items()}
        data["files"] = {"persists_state": True, "paths": ["var/web/files"]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_data(data=data)

    def test_customer_data_is_declared(self):
        self.assertTrue(inv.DATA["storefront-app"]["persists_state"])
        self.assertIn("/srv/storefront-app/db", inv.DATA["storefront-app"]["paths"])


class SecretHandling(unittest.TestCase):
    def test_env_files_are_declared_by_path_only(self):
        inv.validate_env_files()

    def test_no_secret_like_assignment_appears_in_the_inventory(self):
        """A crude but real guard: the declaration must not grow a value field."""
        source = (inv.__file__ and open(inv.__file__).read()) or ""
        for marker in ("API_KEY=", "SECRET=", "TOKEN=", "PASSWORD=", "PASS="):
            self.assertNotIn(marker, source, f"{marker} appears in the inventory")

    def test_rejects_an_env_entry_that_is_a_value(self):
        env = {"files": [{"path": "/var/web/files", "mode": "644"}],
               "files2": [{"path": "API_KEY=abc123"}]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_env_files(env_files={"files": env["files2"]})

    def test_rejects_a_missing_mode(self):
        bad = {"files": [{"path": "/var/web/files/.env"}]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_env_files(env_files=bad)

    def test_rejects_a_non_octal_mode(self):
        bad = {"files": [{"path": "/var/web/files/.env", "mode": "rw-r--r--"}]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_env_files(env_files=bad)

    def test_accepts_the_real_declaration_with_its_modes(self):
        inv.validate_env_files()

    def test_secret_files_are_never_inside_a_data_path_of_the_repo(self):
        for name, files in inv.ENV_FILES.items():
            for entry in files:
                self.assertFalse(entry["path"].startswith("/Users/"), name)


class HostSecretHandling(unittest.TestCase):
    def test_accepts_the_real_host_env_files(self):
        inv.validate_host_env_files()

    def test_the_real_declaration_names_each_operational_agent(self):
        self.assertEqual(
            inv.HOST_ENV_FILES["dev.example.com"],
            [
                {"service": "gatus", "path": "/etc/gatus/alerts.env", "mode": "400"},
                {"service": "gatus", "path": "/etc/gatus/tokens.env", "mode": "400"},
                {"service": "fleet-monitor", "path": "/etc/fleet-monitor/push.env", "mode": "400"},
            ],
        )
        self.assertIn(
            {"service": "fleet-watchdog", "path": "/etc/fleet-watchdog/alerts.env", "mode": "400"},
            inv.HOST_ENV_FILES["apps.example.com"],
        )

    def test_every_target_reports_or_declares_why_not(self):
        # The fleet's rule is that no target is silent by default; the declaration
        # enforces it, and this asserts the shape of the answer rather than a count
        # so a sixth target has to make the same decision the fifth did.
        for target in inv.TARGETS:
            services = {e["service"] for e in inv.HOST_ENV_FILES.get(target, [])}
            self.assertTrue(
                "fleet-monitor" in services or target in inv.NO_PUSHER,
                f"{target} neither pushes nor declares why it does not",
            )

    def test_no_pusher_names_a_declared_target_with_a_reason(self):
        for target, reason in inv.NO_PUSHER.items():
            self.assertIn(target, inv.TARGETS)
            self.assertTrue(reason.strip())
            services = {e["service"] for e in inv.HOST_ENV_FILES.get(target, [])}
            self.assertNotIn("fleet-monitor", services)

    def test_a_silent_target_that_declares_nothing_is_a_fault(self):
        targets = {"quiet.example": {"risk": "internal"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_no_pusher(targets, {}, {})

    def test_a_silent_target_that_also_pushes_is_a_fault(self):
        targets = {"loud.example": {"risk": "internal"}}
        host_env_files = {"loud.example": [{"service": "fleet-monitor",
                                            "path": inv.PUSHER_ENV, "mode": "400"}]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_no_pusher(targets, host_env_files, {"loud.example": "it does not"})

    def test_a_pusher_exception_needs_a_reason(self):
        targets = {"quiet.example": {"risk": "internal"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_no_pusher(targets, {}, {"quiet.example": "  "})

    def test_a_pusher_exception_names_a_declared_target(self):
        with self.assertRaises(inv.InventoryError):
            inv.validate_no_pusher({"real.example": {"risk": "internal"}}, {},
                                   {"ghost.example": "gone"})

    def test_host_env_files_declare_no_values(self):
        for target, files in inv.HOST_ENV_FILES.items():
            for entry in files:
                self.assertNotIn("=", entry["path"], target)
                self.assertEqual(set(entry), {"service", "path", "mode"}, target)

    def test_rejects_an_unknown_target(self):
        bad = {"ghost.example": [{"service": "gatus", "path": "/etc/gatus/alerts.env", "mode": "400"}]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_host_env_files(host_env_files=bad)

    def test_rejects_an_entry_with_no_owning_service(self):
        bad = {"dev.example.com": [{"path": "/etc/gatus/alerts.env", "mode": "400"}]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_host_env_files(host_env_files=bad)

    def test_rejects_a_relative_path(self):
        bad = {"dev.example.com": [{"service": "gatus", "path": "gatus/alerts.env", "mode": "400"}]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_host_env_files(host_env_files=bad)

    def test_rejects_a_value_instead_of_a_path(self):
        bad = {"dev.example.com": [{"service": "gatus", "path": "ALERT_TOKEN=abc", "mode": "400"}]}
        with self.assertRaises(inv.InventoryError):
            inv.validate_host_env_files(host_env_files=bad)

    def test_rejects_a_non_octal_mode(self):
        for mode in ("rwx", "", "40x", "888", 400):
            bad = {"dev.example.com": [{"service": "gatus", "path": "/etc/gatus/alerts.env", "mode": mode}]}
            with self.assertRaises(inv.InventoryError, msg=mode):
                inv.validate_host_env_files(host_env_files=bad)

    def test_rejects_a_malformed_entry(self):
        for entry in ({}, "not-a-dict"):
            bad = {"dev.example.com": [entry]}
            with self.assertRaises(inv.InventoryError, msg=entry):
                inv.validate_host_env_files(host_env_files=bad)

    def test_rejects_an_empty_file_list(self):
        with self.assertRaises(inv.InventoryError):
            inv.validate_host_env_files(host_env_files={"dev.example.com": []})


class GitServer(unittest.TestCase):
    """The second copy: one target, one pushed repository, declared mirrors."""

    def test_the_real_declaration_is_valid(self):
        inv.validate_git()

    def test_the_copy_is_on_a_declared_non_customer_target(self):
        self.assertIn(inv.GIT["target"], inv.TARGETS)
        self.assertNotEqual(inv.TARGETS[inv.GIT["target"]]["risk"], "customer")

    def test_exactly_one_repository_has_no_origin(self):
        originless = [r for r in inv.GIT["repositories"] if r.get("origin") is None]
        self.assertEqual(len(originless), 1)
        self.assertEqual(originless[0]["name"], "targets")

    def test_rejects_a_customer_target(self):
        bad = {**inv.GIT, "target": "storefront.example.com"}
        with self.assertRaises(inv.InventoryError):
            inv.validate_git(git=bad)

    def test_rejects_two_originless_repositories(self):
        repositories = [dict(r) for r in inv.GIT["repositories"]]
        repositories.append({"name": "another", "origin": None})
        with self.assertRaises(inv.InventoryError):
            inv.validate_git(git={**inv.GIT, "repositories": repositories})

    def test_rejects_a_duplicate_name(self):
        repositories = [dict(r) for r in inv.GIT["repositories"]]
        repositories.append({"name": repositories[0]["name"], "origin": "https://example.test/x.git"})
        with self.assertRaises(inv.InventoryError):
            inv.validate_git(git={**inv.GIT, "repositories": repositories})

    def test_rejects_a_non_https_origin(self):
        repositories = [dict(r) for r in inv.GIT["repositories"]]
        repositories[1]["origin"] = "git://example.test/x.git"
        with self.assertRaises(inv.InventoryError):
            inv.validate_git(git={**inv.GIT, "repositories": repositories})

    def test_rejects_a_private_mirror_without_the_token_declaration(self):
        with self.assertRaises(inv.InventoryError):
            inv.validate_git(git={**inv.GIT, "token": "/etc/fleet-git/absent.token"})

    def test_rejects_a_relative_home(self):
        with self.assertRaises(inv.InventoryError):
            inv.validate_git(git={**inv.GIT, "home": "srv/git"})

    def test_rejects_an_originless_repository_without_a_branch(self):
        repositories = [dict(r) for r in inv.GIT["repositories"]]
        repositories[0].pop("branch")
        with self.assertRaises(inv.InventoryError):
            inv.validate_git(git={**inv.GIT, "repositories": repositories})


class Dispositions(unittest.TestCase):
    def test_every_deployment_has_a_disposition(self):
        inv.validate_dispositions()

    def test_the_customer_site_is_kept(self):
        self.assertEqual(inv.DISPOSITIONS["storefront-app"]["decision"], "keep")

    def test_retired_artifacts_name_a_path(self):
        for name, entry in inv.DISPOSITIONS.items():
            if name not in inv.DEPLOYMENTS:
                self.assertTrue(entry["path"].startswith("/"), name)

    def test_rejects_an_unknown_decision(self):
        bad = {n: dict(v) for n, v in inv.DISPOSITIONS.items()}
        bad["files"] = {"decision": "maybe"}
        with self.assertRaises(inv.InventoryError):
            inv.validate_dispositions(dispositions=bad)

class ClientSockets(unittest.TestCase):
    """A permit says why the socket cannot be loopback, or it is not a declaration."""

    def test_the_declared_permit_is_valid(self):
        inv.validate_client_sockets()

    def test_a_malformed_key_is_rejected(self):
        for bad in ({("udp",): "short"}, {("icmp", 68): "wrong protocol"},
                    {("udp", 0): "port out of range"}, {"udp/68": "not a pair"}):
            with self.subTest(bad=bad):
                with self.assertRaises(inv.InventoryError):
                    inv.validate_client_sockets(bad)

    def test_a_permit_without_a_reason_is_rejected(self):
        for reason in ("", "   ", None):
            with self.subTest(reason=reason):
                with self.assertRaises(inv.InventoryError):
                    inv.validate_client_sockets({("udp", 68): reason})


class DurableCopyRole(unittest.TestCase):
    """The durable copy is a declared role, exclusive, and never on a scratch target."""

    def test_the_real_declaration_has_one_holder(self):
        self.assertEqual(inv.durable_copy_target(), "vault.example")

    def test_a_fleet_without_a_holder_yields_nothing(self):
        self.assertIsNone(inv.durable_copy_target({"a": {"risk": "internal"}}))

    def test_two_holders_are_refused_and_both_are_named(self):
        bad = {
            "a": {"risk": "internal", "durable_copy": True},
            "b": {"risk": "internal", "durable_copy": True},
        }
        with self.assertRaises(inv.InventoryError) as caught:
            inv.validate_targets(bad)
        self.assertIn("'a'", str(caught.exception))
        self.assertIn("'b'", str(caught.exception))

    def test_a_scratch_box_may_not_hold_the_copy(self):
        bad = {"a": {"risk": "scratch", "durable_copy": True}}
        with self.assertRaises(inv.InventoryError) as caught:
            inv.validate_targets(bad)
        self.assertIn("scratch", str(caught.exception))

    def test_the_flag_must_be_a_boolean(self):
        bad = {"a": {"risk": "internal", "durable_copy": "yes"}}
        with self.assertRaises(inv.InventoryError):
            inv.validate_targets(bad)

    def test_the_holder_is_an_ordinary_member(self):
        self.assertIn("vault.example", inv.TARGETS)
        self.assertEqual(inv.TARGETS["vault.example"]["risk"], "internal")
        self.assertIn("vault.example", inv.HOST_ENV_FILES)


class LanServices(unittest.TestCase):
    """A LAN service names its target, its network and why it is not loopback."""

    def permit(self, **overrides):
        entry = {"protocol": "tcp", "port": 445, "network": "10.20.30.0/24",
                 "reason": "serves the LAN"}
        entry.update(overrides)
        return {"vault.example": [entry]}

    def test_the_declared_permit_is_valid(self):
        inv.validate_lan_services()

    def test_a_permit_for_an_undeclared_target_is_rejected(self):
        with self.assertRaises(inv.InventoryError) as caught:
            inv.validate_lan_services(services={"ghost.example": self.permit()["vault.example"]})
        self.assertIn("ghost.example", str(caught.exception))

    def test_a_malformed_port_is_rejected(self):
        for bad in ({"port": 0}, {"port": 70000}, {"port": "445"}, {"protocol": "icmp"}):
            with self.subTest(bad=bad):
                with self.assertRaises(inv.InventoryError):
                    inv.validate_lan_services(services=self.permit(**bad))

    def test_a_permit_without_a_reason_is_rejected(self):
        for reason in ("", "   ", None):
            with self.subTest(reason=reason):
                with self.assertRaises(inv.InventoryError):
                    inv.validate_lan_services(services=self.permit(reason=reason))

    def test_a_permit_without_a_network_is_rejected(self):
        for network in (None, "", "anywhere"):
            with self.subTest(network=network):
                with self.assertRaises(inv.InventoryError):
                    inv.validate_lan_services(services=self.permit(network=network))

    def test_a_fleet_wide_permit_is_rejected(self):
        with self.assertRaises(inv.InventoryError):
            inv.validate_lan_services(services=self.permit(network="0.0.0.0/0"))

    def test_the_scan_asks_by_target(self):
        self.assertEqual(
            inv.lan_services("vault.example"),
            {("tcp", 445), ("tcp", 139), ("udp", 5353), ("udp", None)},
        )
        self.assertEqual(inv.lan_services("staging.example"), set())

    def test_a_port_less_permit_is_a_wildcard_for_its_protocol(self):
        """Avahi's ephemeral socket cannot be named, so the declaration says so once."""
        services = self.permit(port=None)
        inv.validate_lan_services(services=services)
        self.assertEqual(inv.lan_services("vault.example", services), {("tcp", None)})
        with self.assertRaises(inv.InventoryError):
            inv.validate_lan_services(services=self.permit(port=False))

    def test_a_home_box_is_local_and_a_vps_is_not(self):
        self.assertTrue(inv.is_local("vault.example"))
        self.assertFalse(inv.is_local("dev.example.com"))
        self.assertFalse(inv.is_local("not-a-target"))

