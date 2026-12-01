"""Tests for the rendered gatus configuration.

Offline and pure, like the rest of the suite: every test reads `surface.ROUTES`
and the text `monitor_config.render()` produces. There is no gatus binary to
shell out to, so the render is checked structurally and — when PyYAML is present
— by actually parsing it. Without PyYAML the parse assertion is skipped with a
reason rather than a dependency being added for a test.
"""

import json
import unittest

import monitor_config
import surface


def _sections(text):
    """Split the rendered YAML into top-level sections: {key: [lines]}.

    Only `endpoints` and `external-endpoints` are read back, so a value like
    `metrics: false` falling into the previous section's lines is harmless.
    """
    sections = {}
    current = None
    for line in text.splitlines():
        if line and not line[0].isspace() and line.endswith(":"):
            current = line[:-1]
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return sections


def _entries(lines):
    """One dict per `- name:` entry, with its simple `key: value` fields."""
    entries = []
    current = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("- name:"):
            current = {"name": stripped[len("- name:"):].strip().strip('"')}
            entries.append(current)
        elif current is not None:
            for key in ("group", "url", "interval", "token"):
                prefix = key + ":"
                if stripped.startswith(prefix):
                    current[key] = stripped[len(prefix):].strip().strip('"')
    return entries


def _names(entries):
    return [entry["name"] for entry in entries]


def _slug(target):
    return target.replace(".", "-")


class Endpoints(unittest.TestCase):
    def test_every_declared_hostname_appears_exactly_once(self):
        declared = sorted(route["host"] for route in surface.ROUTES)
        rendered = sorted(_names(_entries(_sections(monitor_config.render())["endpoints"])))
        self.assertEqual(rendered, declared)
        # Once each: as many rendered names as declared hostnames.
        self.assertEqual(len(rendered), len(surface.ROUTES))

    def test_each_endpoint_is_grouped_by_its_target(self):
        targets = {route["host"]: route["target"] for route in surface.ROUTES}
        for entry in _entries(_sections(monitor_config.render())["endpoints"]):
            self.assertEqual(entry["group"], _slug(targets[entry["name"]]))
            self.assertEqual(entry["url"], f"https://{entry['name']}")

    def test_a_removed_route_disappears(self):
        deployment = "demo-site"
        upstream = {"kind": "file", "value": "/var/web/demo-site"}

        def route(host):
            return {"host": host, "target": "dev.example.com",
                    "deployment": deployment, "upstream": upstream}

        routes = [route("kept.example"), route("removed.example")]
        text = monitor_config.render(routes=routes, pusher_targets=[])
        self.assertIn("kept.example", text)
        self.assertIn("removed.example", text)

        without = [r for r in routes if r["host"] != "removed.example"]
        text = monitor_config.render(routes=without, pusher_targets=[])
        self.assertIn("kept.example", text)
        self.assertNotIn("removed.example", text)

    def test_an_unknown_target_raises(self):
        routes = [
            {"host": "nowhere.example", "target": "nowhere.example",
             "deployment": "demo-site", "upstream": {"kind": "file", "value": "/srv"}},
        ]
        with self.assertRaises(ValueError):
            monitor_config.render(routes=routes)

    def test_the_probe_asserts_status_and_certificate(self):
        text = monitor_config.render()
        self.assertIn('"[STATUS] == 200"', text)
        self.assertIn(
            f'"[CERTIFICATE_EXPIRATION] > '
            f'{monitor_config.CERTIFICATE_MIN_LIFETIME_HOURS}h"',
            text,
        )
        # The constant is the one week the module docstring names.
        self.assertEqual(monitor_config.CERTIFICATE_MIN_LIFETIME_HOURS, 168)

    def test_every_endpoint_carries_an_enabled_alert(self):
        sections = _sections(monitor_config.render())
        thresholds = {"endpoints": "3", "external-endpoints": "1"}
        for section in ("endpoints", "external-endpoints"):
            text = "\n".join(sections[section])
            entries = _entries(sections[section])
            self.assertGreater(len(entries), 0, section)
            # Exactly one alert block per endpoint, and it is never silent.
            self.assertEqual(text.count("- type: custom"), len(entries), section)
            self.assertIn("enabled: true", text)
            # A route may fail three times before paging; a missed heartbeat is
            # the backup dead-man and pages on the first absence.
            self.assertIn(f"failure-threshold: {thresholds[section]}", text)
            self.assertIn("success-threshold: 2", text)
            self.assertIn("minimum-reminder-interval: 6h", text)

    def test_every_alert_disables_recovery_notifications(self):
        sections = _sections(monitor_config.render())
        for section in ("endpoints", "external-endpoints"):
            text = "\n".join(sections[section])
            alerts = text.count("- type: custom")
            self.assertGreater(alerts, 0, section)
            # One `send-on-resolved: false` per alert: a recovery must stay
            # silent. A sustained failure still pages through `failure-threshold`.
            self.assertEqual(
                text.count("send-on-resolved: false"), alerts, section
            )


class StatusExpectation(unittest.TestCase):
    def test_a_declared_expectation_reaches_the_condition(self):
        by_name = {e["name"]: e for e in monitor_config.endpoints()}
        self.assertEqual(by_name["files.example.net"]["conditions"][0], "[STATUS] < 500")
        self.assertEqual(by_name["shop.example.org"]["conditions"][0], "[STATUS] == 200")


class PushEndpoints(unittest.TestCase):
    def test_every_pushing_target_renders_three_external_endpoints_each(self):
        entries = _entries(_sections(monitor_config.render())["external-endpoints"])
        pushers = [
            target for target in surface.TARGETS
            if any(entry["path"] == surface.PUSHER_ENV
                   for entry in surface.HOST_ENV_FILES.get(target, []))
        ]
        # A target that declares no pusher credential gets no endpoint: three silent
        # heartbeats would page about a target never told to speak (D40).
        self.assertEqual(len(pushers), len(surface.TARGETS) - len(surface.NO_PUSHER))
        self.assertEqual(len(entries), 3 * len(pushers))

        by_key = {(entry["group"], entry["name"]): entry for entry in entries}
        text = monitor_config.render()
        for target in pushers:
            slug = _slug(target)
            token = "${GATUS_TOKEN_" + slug.upper().replace("-", "_") + "}"
            backup = by_key[(slug, "backup")]
            host = by_key[(slug, "host")]
            security = by_key[(slug, "security")]
            self.assertEqual(backup["interval"], "26h")
            self.assertEqual(host["interval"], "3h")
            # The security watch is weekly, so its absence limit must clear a
            # cycle; it matches the drift staleness rule.
            self.assertEqual(security["interval"], "192h")
            # The interval sits under `heartbeat:`; the token is a reference,
            # never a value, and is the same for a target's three endpoints.
            self.assertIn(
                f"  - name: backup\n"
                f"    group: {slug}\n"
                f"    token: {token}\n"
                f"    heartbeat:\n"
                f"      interval: 26h\n",
                text,
            )
            self.assertIn(
                f"  - name: host\n"
                f"    group: {slug}\n"
                f"    token: {token}\n"
                f"    heartbeat:\n"
                f"      interval: 3h\n",
                text,
            )
            self.assertIn(
                f"  - name: security\n"
                f"    group: {slug}\n"
                f"    token: {token}\n"
                f"    heartbeat:\n"
                f"      interval: 192h\n",
                text,
            )
            self.assertEqual(backup["token"], token)

        # A missed heartbeat is the backup dead-man: the first absence pages.
        self.assertIn(
            "    alerts:\n      - type: custom\n        enabled: true\n"
            "        failure-threshold: 1\n",
            text,
        )

    def test_external_endpoints_follow_the_declared_pusher_credentials(self):
        targets = {"first.example": {}, "second.example": {}}
        host_env_files = {
            "first.example": [{"service": "fleet-monitor", "path": surface.PUSHER_ENV,
                               "mode": "400"}],
        }

        def groups(entries):
            return {entry["group"] for entry in entries}

        self.assertEqual(
            groups(monitor_config.external_endpoints(targets=targets,
                                                     host_env_files=host_env_files)),
            {"first-example"},
        )
        del host_env_files["first.example"]
        self.assertEqual(
            monitor_config.external_endpoints(targets=targets, host_env_files=host_env_files),
            [],
        )
        # An explicit list still wins, which is what a test of a synthetic fleet
        # and the console's per-target read both need.
        remaining = monitor_config.external_endpoints(
            ("second.example",), targets=targets, host_env_files=host_env_files,
        )
        self.assertEqual(groups(remaining), {"second-example"})
        self.assertEqual({entry["name"] for entry in remaining}, {"backup", "host", "security"})

    def test_the_push_key_matches_gatus_group_and_name_rules(self):
        # config/key/key.go: sanitize(group) + "_" + sanitize(name), lowercased.
        self.assertEqual(
            monitor_config.push_key("staging.example", "backup"), "staging-example_backup"
        )
        self.assertEqual(
            monitor_config.push_key("storefront.example.com", "host"),
            "storefront-example-com_host",
        )
        with self.assertRaises(ValueError):
            monitor_config.push_key("staging.example", "digest")


class Secrets(unittest.TestCase):
    def test_no_literal_token_or_api_key_is_rendered(self):
        text = monitor_config.render()
        self.assertNotIn("je_", text)
        self.assertNotIn("je_", monitor_config.alert_body())
        self.assertIn("token: ${", text)
        self.assertIn("${GATUS_TOKEN_", text)
        self.assertIn("Authorization: Bearer ${JE_KEY}", text)
        self.assertIn("${JE_FROM}", text)
        self.assertIn("${JE_TO}", text)


class AlertBody(unittest.TestCase):
    # A quote-free sample: gatus substitutes placeholders verbatim, so a value
    # carrying a quote is the one input that would break the JSON. That is
    # recorded in `monitor_config.alert_body`, not pretended away here.
    SAMPLE = {
        "[ENDPOINT_NAME]": "shop.example.org",
        "[ENDPOINT_GROUP]": "storefront-example-com",
        "[ENDPOINT_URL]": "https://shop.example.org",
        "[RESULT_ERRORS]": "status assertion failed: expected 200, got 502",
        "[ALERT_TRIGGERED_OR_RESOLVED]": "TRIGGERED",
    }

    def test_placeholder_substitution_yields_valid_json(self):
        body = monitor_config.alert_body()
        self.assertNotIn("\n", body, "the body must stay one line")
        for placeholder, value in self.SAMPLE.items():
            self.assertIn(placeholder, body)
            body = body.replace(placeholder, value)
        for placeholder in self.SAMPLE:
            self.assertNotIn(placeholder, body, f"{placeholder} was not substituted")

        parsed = json.loads(body)  # raises if a substitution broke the JSON
        self.assertEqual(parsed["from"], "${JE_FROM}")
        self.assertEqual(parsed["to"], ["${JE_TO}"])
        self.assertIn("shop.example.org", parsed["subject"])
        self.assertIn("502", parsed["text"])

    def test_the_tested_body_is_the_rendered_body(self):
        # The body has no single quotes, so render embeds it verbatim.
        self.assertIn(
            "body: '" + monitor_config.alert_body() + "'",
            monitor_config.render(),
        )


class Yaml(unittest.TestCase):
    def test_the_output_is_yaml(self):
        text = monitor_config.render()
        self._assert_minimal_shape(text)
        try:
            import yaml
        except ImportError:
            self.skipTest(
                "PyYAML is not installed; only the minimal shape of the YAML was "
                "checked, because no dependency is added for a test"
            )
        data = yaml.safe_load(text)
        self.assertEqual(data["web"]["address"], "127.0.0.1")
        self.assertEqual(data["web"]["port"], 8080)
        self.assertEqual(data["storage"]["type"], "sqlite")
        self.assertEqual(data["storage"]["path"], "/var/lib/gatus/data.db")
        self.assertFalse(data["metrics"])
        self.assertEqual(len(data["endpoints"]), len(surface.ROUTES))
        self.assertEqual(
            len(data["external-endpoints"]), 2 * len(surface.TARGETS)
        )
        for endpoint in data["endpoints"] + data["external-endpoints"]:
            for alert in endpoint["alerts"]:
                self.assertIs(alert["send-on-resolved"], False)

    def _assert_minimal_shape(self, text):
        for line in text.splitlines():
            self.assertNotIn("\t", line, "YAML indentation must use spaces")
            if not line or line.lstrip().startswith("#"):
                continue
            self.assertTrue(
                line[0].isspace() or ":" in line,
                f"line is neither a mapping entry nor an indented value: {line!r}",
            )
        top_level = {
            line[:-1] for line in text.splitlines()
            if line and not line[0].isspace() and line.endswith(":")
        }
        self.assertTrue(
            {"web", "storage", "alerting", "endpoints", "external-endpoints"}
            <= top_level
        )


if __name__ == "__main__":
    unittest.main()
