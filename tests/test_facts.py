"""Offline tests for the custom facts.

Each test feeds recorded output through `process()`, so the parsing is verified
without touching a server.
"""

import unittest
from unittest import mock

import facts
import surface


class Listeners(unittest.TestCase):
    SAMPLE = [
        "tcp   LISTEN 0      4096   0.0.0.0:22         0.0.0.0:*",
        "tcp   LISTEN 0      4096   [::]:22            [::]:*",
        "tcp   LISTEN 0      4096   *:80               *:*",
        "tcp   LISTEN 0      128    127.0.0.1:2019     0.0.0.0:*",
        "udp   UNCONN 0      0      0.0.0.0:7700       0.0.0.0:*",
        "udp   UNCONN 0      0      [::]:546           [::]:*",
        "udp   UNCONN 0      0      127.0.0.1:631      0.0.0.0:*",
    ]

    def test_normalizes_ipv4_ipv6_wildcard_and_both_protocols(self):
        rows = facts.Listeners().process(self.SAMPLE)
        got = {(r["protocol"], r["address"], r["port"]) for r in rows}
        self.assertEqual(got, {
            ("tcp", "0.0.0.0", 22),
            ("tcp", "::", 22),
            ("tcp", "*", 80),
            ("tcp", "127.0.0.1", 2019),
            ("udp", "0.0.0.0", 7700),
            ("udp", "::", 546),
            ("udp", "127.0.0.1", 631),
        })
        self.assertEqual([r["port"] for r in rows], sorted(r["port"] for r in rows))
        self.assertTrue(all(set(r) == {"protocol", "address", "port"} for r in rows))

    def test_single_protocol_line_without_netid_is_tcp(self):
        rows = facts.Listeners().process(["LISTEN 0 128 127.0.0.1:3000 0.0.0.0:*"])
        self.assertEqual(rows, [{"protocol": "tcp", "address": "127.0.0.1", "port": 3000}])


class Sshd(unittest.TestCase):
    SAMPLE = [
        "port 22",
        "permitrootlogin without-password",
        "passwordauthentication no",
        "pubkeyauthentication yes",
        "x11forwarding yes",
    ]

    def test_reads_the_effective_configuration(self):
        got = facts.SshdEffective().process(self.SAMPLE)
        self.assertEqual(got["source"], "sshd -T")
        self.assertEqual(got["passwordauthentication"], "no")
        self.assertEqual(got["permitrootlogin"], "without-password")
        self.assertEqual(got["port"], "22")

    def test_refuses_to_invent_an_answer_when_denied(self):
        self.assertEqual(facts.SshdEffective().process([]), {"source": "unavailable"})

    def test_parses_the_declared_config_instead(self):
        declared = facts.SshdConfigDeclared().process(
            ["PermitRootLogin prohibit-password", "PasswordAuthentication no", "Include /etc/ssh/sshd_config.d/*.conf"]
        )
        self.assertEqual(declared["source"], "sshd_config")
        self.assertEqual(declared["passwordauthentication"], "no")


class Firewall(unittest.TestCase):
    def test_inactive(self):
        got = facts.FirewallState().process(["__HAS_UFW__", "Status: inactive", "__UNIT__inactive"])
        self.assertEqual(got["backend"], "ufw")
        self.assertFalse(got["active"])
        self.assertTrue(got["readable"])
        self.assertEqual(got["rules"], 0)
        self.assertIsNone(got["default_incoming_policy"])
        self.assertEqual(got["incoming_allow"], [])

    def test_active_with_rules(self):
        got = facts.FirewallState().process(
            [
                "__HAS_UFW__",
                "Status: active",
                "Logging: on (low)",
                "Default: deny (incoming), allow (outgoing), disabled (routed)",
                "New profiles: skip",
                "To                         Action      From",
                "--                         ------      ----",
                "22/tcp                     ALLOW IN    Anywhere",
                "80/tcp                     ALLOW IN    Anywhere",
                "443/tcp                    ALLOW IN    Anywhere",
                "22/tcp (v6)                ALLOW IN    Anywhere (v6)",
                "80/tcp (v6)                ALLOW IN    Anywhere (v6)",
                "443/tcp (v6)               ALLOW IN    Anywhere (v6)",
            ]
        )
        self.assertTrue(got["active"])
        self.assertTrue(got["readable"])
        self.assertEqual(got["default_incoming"], "deny (incoming)")
        self.assertEqual(got["default_incoming_policy"], "deny")
        self.assertEqual(got["rules"], 6)
        self.assertEqual(got["incoming_allow"], [
            {"protocol": "tcp", "port": 22, "source": "Anywhere"},
            {"protocol": "tcp", "port": 80, "source": "Anywhere"},
            {"protocol": "tcp", "port": 443, "source": "Anywhere"},
        ])

    def test_only_incoming_allow_is_an_admission(self):
        got = facts.FirewallState().process(
            [
                "__HAS_UFW__",
                "Status: active",
                "Default: deny (incoming), allow (outgoing), disabled (routed)",
                "22/tcp                     ALLOW IN    Anywhere",
                "3306/tcp                   ALLOW OUT   Anywhere",
                "8080/tcp                   DENY IN     Anywhere",
                "8443/tcp                   LIMIT IN    Anywhere",
                "443/tcp (v6)               ALLOW IN    Anywhere (v6)",
            ]
        )
        self.assertEqual(got["rules"], 5)
        self.assertEqual(got["incoming_allow"], [
            {"protocol": "tcp", "port": 22, "source": "Anywhere"},
            {"protocol": "tcp", "port": 443, "source": "Anywhere"},
            {"protocol": "tcp", "port": 8443, "source": "Anywhere"},
        ])

    def test_default_allow_is_distinguishable_from_default_deny(self):
        got = facts.FirewallState().process(
            [
                "__HAS_UFW__",
                "Status: active",
                "Default: allow (incoming), deny (outgoing), disabled (routed)",
            ]
        )
        self.assertEqual(got["default_incoming"], "allow (incoming)")
        self.assertEqual(got["default_incoming_policy"], "allow")

    def test_profile_rule_records_no_port(self):
        got = facts.FirewallState().process(
            [
                "__HAS_UFW__",
                "Status: active",
                "Default: deny (incoming), allow (outgoing), disabled (routed)",
                "Nginx Full                 ALLOW IN    Anywhere",
            ]
        )
        self.assertEqual(
            got["incoming_allow"], [{"protocol": "any", "port": None, "source": "Anywhere"}]
        )

    def test_a_rule_records_the_source_it_admits_from(self):
        """A scoped rule and an open one print the same `To`: the source is the difference."""
        got = facts.FirewallState().process(
            [
                "__HAS_UFW__",
                "Status: active",
                "Default: deny (incoming), allow (outgoing), disabled (routed)",
                "22/tcp                     ALLOW IN    Anywhere",
                "445/tcp                    ALLOW IN    10.20.30.0/24",
            ]
        )
        self.assertEqual(got["incoming_allow"], [
            {"protocol": "tcp", "port": 22, "source": "Anywhere"},
            {"protocol": "tcp", "port": 445, "source": "10.20.30.0/24"},
        ])

    def test_the_v6_half_of_a_rule_normalizes_to_the_same_source(self):
        # `443/tcp (v6) ... Anywhere (v6)` is one rule with the v4 half, not a
        # second admission from a source nothing can compare against.
        got = facts.FirewallState().process(
            [
                "__HAS_UFW__",
                "Status: active",
                "Default: deny (incoming), allow (outgoing), disabled (routed)",
                "443/tcp                    ALLOW IN    Anywhere",
                "443/tcp (v6)               ALLOW IN    Anywhere (v6)",
            ]
        )
        self.assertEqual(
            got["incoming_allow"], [{"protocol": "tcp", "port": 443, "source": "Anywhere"}]
        )

    def test_a_rule_with_no_readable_source_records_none(self):
        # Not recorded is not `Anywhere`: the reader must be able to tell the
        # two apart, so the fact invents neither.
        got = facts.FirewallState().process(
            [
                "__HAS_UFW__",
                "Status: active",
                "Default: deny (incoming), allow (outgoing), disabled (routed)",
                "445/tcp                    ALLOW IN",
            ]
        )
        self.assertEqual(
            got["incoming_allow"], [{"protocol": "tcp", "port": 445, "source": None}]
        )

    def test_absent_binary(self):
        got = facts.FirewallState().process(["__NO_UFW__"])
        self.assertEqual(got["backend"], "none")
        self.assertFalse(got["readable"])
        self.assertEqual(got["incoming_allow"], [])

    def test_installed_but_unreadable_is_not_reported_as_absent(self):
        """A denied probe must not look like 'there is no firewall here'."""
        got = facts.FirewallState().process(
            ["__HAS_UFW__", "ERROR: You need to be root to run this script", "__UNIT__inactive"]
        )
        self.assertEqual(got["backend"], "ufw")
        self.assertFalse(got["readable"])
        self.assertFalse(got["active"])

    def test_unreadable_and_not_running_systemd_unit(self):
        got = facts.FirewallState().process(["__HAS_UFW__", "ERROR: You need to be root to run this script"])
        self.assertIsNone(got["active"])


class Upgradable(unittest.TestCase):
    def test_parses_names(self):
        got = facts.UpgradablePackages().process(
            ["Listing...", "caddy/stable 2.11.9 amd64 [upgradable from: 2.11.4]", "tzdata/stable 2026f all [upgradable from: 2026c]"]
        )
        self.assertEqual(got, ["caddy", "tzdata"])


class BackupStatus(unittest.TestCase):
    DOCUMENT = (
        '{"target": "staging.example",\n'
        ' "last_attempt": "2026-11-05T03:12:04+00:00",\n'
        ' "last_success": "2026-11-05T03:12:41+00:00",\n'
        ' "result": "ok",\n'
        ' "snapshot_id": "1a2b3c4d",\n'
        ' "bytes_added": 123456,\n'
        ' "snapshot_count": 12,\n'
        ' "drill": {"last_attempt": "2026-11-01T04:00:00+00:00",\n'
        '           "last_pass": "2026-11-01T04:00:52+00:00",\n'
        '           "last_result": "ok",\n'
        '           "snapshot_id": "1a2b3c4d"}}'
    )

    def test_parses_a_full_document(self):
        got = facts.BackupStatus().process(self.DOCUMENT.splitlines())
        self.assertTrue(got["present"])
        self.assertEqual(got["result"], "ok")
        self.assertEqual(got["snapshot_id"], "1a2b3c4d")
        self.assertEqual(got["snapshot_count"], 12)
        self.assertEqual(got["drill"]["last_result"], "ok")

    def test_absent_file_is_not_an_error(self):
        self.assertEqual(facts.BackupStatus().process([]), {"present": False})

    def test_malformed_json_falls_back(self):
        self.assertEqual(
            facts.BackupStatus().process(["{not json at all"]), {"present": False}
        )

    def test_non_object_json_falls_back(self):
        self.assertEqual(facts.BackupStatus().process(["[]"]), {"present": False})


class BackupScope(unittest.TestCase):
    """The rendered scope: what the runner was given, not what was declared."""

    DOCUMENT = (
        '{\n'
        '  "archive": [],\n'
        '  "captures": [\n'
        '    {"deployment": "fleet", "exclude": ["/etc/mtab"], "kind": "files",\n'
        '     "path": "/etc", "stop": null},\n'
        '    {"deployment": "fleet", "exclude": [], "kind": "quiesced",\n'
        '     "path": "/srv/tools/books-rag/data/rag_storage",\n'
        '     "stop": "compose:/srv/tools/books-rag"}\n'
        '  ],\n'
        '  "retention": {"keep_daily": 14},\n'
        '  "target": "home.example"\n'
        '}'
    )

    def test_reads_the_captures_the_runner_was_given(self):
        got = facts.BackupScope().process(self.DOCUMENT.splitlines())
        self.assertTrue(got["read"])
        self.assertIsNone(got["error"])
        self.assertEqual(got["path"], facts.SCOPE_FILE)
        self.assertEqual(got["captures"], [
            {"path": "/etc", "kind": "files", "stop": None},
            {"path": "/srv/tools/books-rag/data/rag_storage", "kind": "quiesced",
             "stop": "compose:/srv/tools/books-rag"},
        ])
        self.assertEqual(got["archives"], [])

    def test_the_archive_list_is_read_as_its_own_kind(self):
        document = ('{"captures": [], "archive": [{"deployment": "fleet",\n'
                    ' "exclude": [], "kind": "archive", "path": "/srv/old", "stop": null}]}')
        got = facts.BackupScope().process([document])
        self.assertTrue(got["read"])
        self.assertEqual(got["archives"],
                         [{"path": "/srv/old", "kind": "archive", "stop": None}])

    def test_an_empty_scope_is_read_rather_than_absent(self):
        # A guest declares no captures and is told so; that is not the same fact
        # as a file that could not be read.
        got = facts.BackupScope().process(['{"captures": [], "archive": []}'])
        self.assertTrue(got["read"])
        self.assertEqual(got["captures"], [])

    def test_an_absent_or_unreadable_file_is_unread_not_empty(self):
        got = facts.BackupScope().process([])
        self.assertFalse(got["read"])
        self.assertIn("absent or unreadable", got["error"])
        self.assertEqual(got["captures"], [])

    def test_malformed_json_is_an_error_not_an_exception(self):
        got = facts.BackupScope().process(["{not json at all"])
        self.assertFalse(got["read"])
        self.assertIn("not valid JSON", got["error"])

    def test_non_object_json_is_an_error(self):
        got = facts.BackupScope().process(["[]"])
        self.assertFalse(got["read"])
        self.assertIn("not a JSON object", got["error"])

    def test_a_document_without_a_captures_list_is_not_a_scope(self):
        got = facts.BackupScope().process(['{"target": "staging.example"}'])
        self.assertFalse(got["read"])
        self.assertIn("captures", got["error"])

    def test_default_is_the_unread_case(self):
        self.assertFalse(facts.BackupScope().default()["read"])


class SecurityStatus(unittest.TestCase):
    """The security watch's record, read the same way the backup one is."""

    DOCUMENT = (
        '{"target": "staging.example",\n'
        ' "last_attempt": "2026-11-11T03:12:04+00:00",\n'
        ' "last_success": "2026-11-11T03:12:41+00:00",\n'
        ' "result": "ok",\n'
        ' "images": "not watched",\n'
        ' "counts": {"fixed": 2, "unfixed": 7, "needs_review": 1},\n'
        ' "scheduled": {"last_attempt": "2026-11-11T03:12:04+00:00",\n'
        '               "last_result": "ok"}}'
    )

    def test_parses_a_full_document(self):
        got = facts.SecurityStatus().process(self.DOCUMENT.splitlines())
        self.assertTrue(got["present"])
        self.assertEqual(got["result"], "ok")
        self.assertEqual(got["images"], "not watched")
        self.assertEqual(got["counts"]["fixed"], 2)
        self.assertEqual(got["scheduled"]["last_result"], "ok")

    def test_absent_file_is_not_an_error(self):
        self.assertEqual(facts.SecurityStatus().process([]), {"present": False})

    def test_malformed_json_falls_back(self):
        self.assertEqual(
            facts.SecurityStatus().process(["{not json at all"]), {"present": False}
        )

    def test_non_object_json_falls_back(self):
        self.assertEqual(facts.SecurityStatus().process(["[]"]), {"present": False})

    def test_the_advisory_rows_are_counted_not_copied(self):
        """The baseline must not carry every CVE: 3529 rows once made it 865 KB."""
        document = (
            '{"result": "ok", "counts": {"unfixed": 3529},'
            ' "findings": [{"id": "CVE-1"}, {"id": "CVE-2"}]}'
        )
        got = facts.SecurityStatus().process([document])
        self.assertNotIn("findings", got)
        self.assertEqual(got["finding_count"], 2)
        self.assertEqual(got["counts"]["unfixed"], 3529)


class ImagewatchStatus(unittest.TestCase):
    """The imagewatch's record, read the same way the security one is."""

    DOCUMENT = (
        '{"target": "staging.example",\n'
        ' "last_attempt": "2026-11-11T03:12:04+00:00",\n'
        ' "last_success": "2026-11-11T03:12:41+00:00",\n'
        ' "result": "ok",\n'
        ' "trivy_version": "v0.77.0",\n'
        ' "counts": {"fixed": 1, "needs_review": 2, "actionable": 1},\n'
        ' "scheduled": {"last_attempt": "2026-11-11T03:12:04+00:00",\n'
        '               "last_result": "ok"}}'
    )

    def test_parses_a_full_document(self):
        got = facts.ImagewatchStatus().process(self.DOCUMENT.splitlines())
        self.assertTrue(got["present"])
        self.assertEqual(got["result"], "ok")
        self.assertEqual(got["trivy_version"], "v0.77.0")
        self.assertEqual(got["counts"]["fixed"], 1)
        self.assertEqual(got["scheduled"]["last_result"], "ok")

    def test_absent_file_is_not_an_error(self):
        self.assertEqual(facts.ImagewatchStatus().process([]), {"present": False})

    def test_malformed_json_falls_back(self):
        self.assertEqual(
            facts.ImagewatchStatus().process(["{not json at all"]), {"present": False}
        )

    def test_non_object_json_falls_back(self):
        self.assertEqual(facts.ImagewatchStatus().process(["[]"]), {"present": False})

    def test_the_finding_rows_are_counted_not_copied(self):
        document = (
            '{"result": "ok", "counts": {"fixed": 3},'
            ' "findings": [{"id": "CVE-1"}, {"id": "CVE-2"}, {"id": "CVE-3"}]}'
        )
        got = facts.ImagewatchStatus().process([document])
        self.assertNotIn("findings", got)
        self.assertEqual(got["finding_count"], 3)


class GitMirrorStatus(unittest.TestCase):
    """The mirror's record, read exactly like the backup and security ones."""

    DOCUMENT = (
        '{"target": "staging.example",\n'
        ' "last_attempt": "2026-11-13T04:30:02+00:00",\n'
        ' "last_success": "2026-11-13T04:30:06+00:00",\n'
        ' "result": "ok",\n'
        ' "error": null,\n'
        ' "repos": {"targets": "skipped", "dzc-harvest": "ok"},\n'
        ' "counts": {"ok": 1, "failed": 0, "skipped": 1},\n'
        ' "scheduled": {"last_attempt": "2026-11-13T04:30:02+00:00",\n'
        '               "last_result": "ok"}}'
    )

    def test_parses_a_full_document(self):
        got = facts.GitMirrorStatus().process(self.DOCUMENT.splitlines())
        self.assertTrue(got["present"])
        self.assertEqual(got["result"], "ok")
        self.assertEqual(got["repos"]["targets"], "skipped")
        self.assertEqual(got["counts"]["failed"], 0)
        self.assertEqual(got["scheduled"]["last_result"], "ok")

    def test_absent_file_is_not_an_error(self):
        self.assertEqual(facts.GitMirrorStatus().process([]), {"present": False})

    def test_malformed_json_falls_back(self):
        self.assertEqual(
            facts.GitMirrorStatus().process(["{not json at all"]), {"present": False}
        )

    def test_non_object_json_falls_back(self):
        self.assertEqual(facts.GitMirrorStatus().process(["[]"]), {"present": False})


class Etckeeper(unittest.TestCase):
    def test_full_sample_with_timer(self):
        got = facts.EtckeeperState().process(
            [
                "__HAS_ETCKEEPER__",
                "__REPO__",
                "__COMMIT__2026-11-07 09:30:00 +0000",
                "__AUTOCOMMIT_TIMER__",
            ]
        )
        self.assertTrue(got["installed"])
        self.assertTrue(got["repo"])
        self.assertEqual(got["last_commit"], "2026-11-07 09:30:00 +0000")
        self.assertEqual(got["autocommit"], "timer")

    def test_absent_binary_is_the_default(self):
        self.assertEqual(
            facts.EtckeeperState().process(["__NO_ETCKEEPER__"]),
            {"installed": False, "repo": False},
        )

    def test_default_describes_the_absent_case(self):
        self.assertEqual(
            facts.EtckeeperState().default(),
            {"installed": False, "repo": False},
        )


class EnvFileModes(unittest.TestCase):
    def paths(self):
        """The declared paths, read the same way the fact reads them."""
        return facts.declared_env_paths()

    def test_the_union_covers_both_declarations(self):
        paths = self.paths()
        for files in surface.ENV_FILES.values():
            for entry in files:
                self.assertIn(entry["path"], paths)
        for files in surface.HOST_ENV_FILES.values():
            for entry in files:
                self.assertIn(entry["path"], paths)

    def test_the_union_is_deduplicated(self):
        # The customer's two deployments name the same .env; the union states
        # it once because it is one file.
        self.assertEqual(len(self.paths()), len(set(self.paths())))

    def test_the_command_stats_every_declared_path_and_tolerates_absence(self):
        command = facts.EnvFileModes.command
        for path in self.paths():
            self.assertIn(path, command)
        # `stat` exits non-zero when any operand is missing; the trailing
        # `true` keeps one absent path from blanking the whole probe.
        self.assertTrue(command.endswith("2>/dev/null; true'") or command == "true")

    def test_parses_a_mode_line(self):
        got = facts.EnvFileModes().process(["/etc/fleet-monitor/push.env 400"])
        self.assertEqual(got, {"/etc/fleet-monitor/push.env": "400"})

    def test_a_path_with_a_space_still_pairs_with_its_mode(self):
        got = facts.EnvFileModes().process(["/srv/my secret.env 644"])
        self.assertEqual(got, {"/srv/my secret.env": "644"})

    def test_lines_that_are_not_path_mode_pairs_are_ignored(self):
        self.assertEqual(facts.EnvFileModes().process(["not-a-pair", "x mode extra", ""]), {})

    def test_an_absent_path_prints_nothing(self):
        self.assertEqual(facts.EnvFileModes().process([]), {})

    def test_default_is_the_unobserved_case(self):
        self.assertEqual(facts.EnvFileModes().default(), {})


class UnitStates(unittest.TestCase):
    def units(self):
        """The declared units, read the same way the fact reads them."""
        return sorted({
            deployment["unit"]
            for deployment in surface.DEPLOYMENTS.values()
            if deployment.get("unit")
        })

    def test_maps_each_declared_unit_to_its_line(self):
        units = self.units()
        got = facts.UnitStates().process(["active" for _ in units])
        self.assertEqual(got, {unit: "active" for unit in units})

    def test_a_missing_line_is_unknown_not_an_error(self):
        got = facts.UnitStates().process([])
        self.assertEqual(got, {unit: "unknown" for unit in self.units()})

    def test_default_is_the_unobserved_case(self):
        self.assertEqual(facts.UnitStates().default(), {})


if __name__ == "__main__":
    unittest.main()


class ParseSize(unittest.TestCase):
    def test_iec_and_si_units_are_honoured_not_assumed(self):
        self.assertEqual(facts.parse_size("251.5MiB"), 263716864)
        self.assertEqual(facts.parse_size("5.15GB"), 5_150_000_000)
        self.assertEqual(facts.parse_size("484K"), 495616)
        self.assertEqual(facts.parse_size("0B"), 0)

    def test_unparseable_is_none_never_zero(self):
        self.assertIsNone(facts.parse_size(""))
        self.assertIsNone(facts.parse_size("--"))
        self.assertIsNone(facts.parse_size("N/A"))
        self.assertIsNone(facts.parse_size("12 parsecs"))


class DockerContainers(unittest.TestCase):
    SAMPLE = [
        "anythingllm|mintplexlabs/anythingllm:1.20.0|running|18.7MB (virtual 3.96GB)|0.0.0.0:3001->3001/tcp",
        "oldzen|ghcr.io/sheshbabu/zen/zen:2.0.0|running|12.3kB (virtual 102MB)|8080:8080/tcp",
        "books-rag|ghcr.io/hkuds/lightrag:v1.5.6|exited|47.8MB (virtual 3.82GB)|",
    ]

    def test_name_image_state_writable_and_ports(self):
        rows = facts.DockerContainers().process(self.SAMPLE)
        self.assertEqual(rows, [
            {"name": "anythingllm",
             "image": "mintplexlabs/anythingllm:1.20.0",
             "state": "running",
             "writable": 18_700_000,
             "ports": "0.0.0.0:3001->3001/tcp"},
            {"name": "oldzen",
             "image": "ghcr.io/sheshbabu/zen/zen:2.0.0",
             "state": "running",
             "writable": 12_300,
             "ports": "8080:8080/tcp"},
            {"name": "books-rag",
             "image": "ghcr.io/hkuds/lightrag:v1.5.6",
             "state": "exited",
             "writable": 47_800_000,
             "ports": ""},
        ])

    def test_a_stopped_stack_is_a_row_not_an_absence(self):
        rows = facts.DockerContainers().process(self.SAMPLE)
        self.assertIn("exited", [row["state"] for row in rows])

    def test_nothing_deployed_is_an_empty_list_not_a_parse_failure(self):
        self.assertEqual(facts.DockerContainers().process([]), [])

    def test_a_line_with_no_name_is_skipped(self):
        self.assertEqual(
            facts.DockerContainers().process(["|image:1|running|0B (virtual 1MB)|"]), [])


class DockerImages(unittest.TestCase):
    SAMPLE = [
        "mintplexlabs/anythingllm:1.20.0|5.15GB",
        "ghcr.io/hkuds/lightrag:v1.5.6|4.92GB",
    ]

    def test_reference_and_size(self):
        self.assertEqual(facts.DockerImages().process(self.SAMPLE), [
            {"reference": "mintplexlabs/anythingllm:1.20.0", "size": 5_150_000_000},
            {"reference": "ghcr.io/hkuds/lightrag:v1.5.6", "size": 4_920_000_000},
        ])

    def test_no_images_is_an_empty_list(self):
        self.assertEqual(facts.DockerImages().process([]), [])


class StackDirs(unittest.TestCase):
    SAMPLE = [
        "42610688\t/srv/tools/anythingllm/",
        "713797632\t/srv/tools/books-rag/",
        "5828608\t/srv/tools/oldzen/",
    ]

    def test_keyed_by_the_directory_name_not_the_path(self):
        self.assertEqual(facts.StackDirs().process(self.SAMPLE), {
            "anythingllm": 42_610_688,
            "books-rag": 713_797_632,
            "oldzen": 5_828_608,
        })

    def test_unmatched_glob_is_absent_not_zero(self):
        self.assertEqual(facts.StackDirs().process([]), {})
        self.assertEqual(facts.StackDirs().process(["/srv/tools/*/: No such file"]), {})


class DockerMemory(unittest.TestCase):
    SAMPLE = [
        "anythingllm|251.5MiB / 7.66GiB",
        "oldzen|9.6MiB / 7.66GiB",
    ]

    def test_used_side_of_the_sample_is_parsed_to_bytes(self):
        self.assertEqual(facts.DockerMemory().process(self.SAMPLE), {
            "anythingllm": 263716864,
            "oldzen": 10066329,
        })

    def test_an_unparsed_usage_is_none_not_zero(self):
        samples = facts.DockerMemory().process(["oldzen|--"])
        self.assertEqual(samples, {"oldzen": None})

    def test_no_sample_is_an_empty_map(self):
        self.assertEqual(facts.DockerMemory().process([]), {})


class DockerSummary(unittest.TestCase):
    """The collector's merge of the docker facts onto their rows."""

    def fake(self, *samples):
        """Answer the ps/stat probes; `samples` are (name, memusage) pairs."""
        listing = "oldzen|ghcr.io/sheshbabu/zen/zen:2.0.0|running|12.3kB (virtual 102MB)|8080:8080/tcp"

        def answer(target, command, timeout=40):
            if "docker ps" in command:
                return (listing + "\n", "sudo")
            return ("".join(f"{n}|{u}\n" for n, u in samples), "sudo")

        return answer

    def test_memory_is_attached_to_the_row_it_names(self):
        import observe

        with mock.patch.object(observe, "privileged_then_plain",
                               self.fake(("oldzen", "9.6MiB / 7.66GiB"))):
            rows = observe.docker_summary("home.example")

        self.assertEqual(rows, [{
            "name": "oldzen",
            "image": "ghcr.io/sheshbabu/zen/zen:2.0.0",
            "state": "running",
            "writable": 12300,
            "ports": "8080:8080/tcp",
            "memory": 10066329,
        }])

    def test_a_container_with_no_sample_reads_unknown_not_zero(self):
        import observe

        with mock.patch.object(observe, "privileged_then_plain", self.fake()):
            rows = observe.docker_summary("home.example")

        self.assertIsNone(rows[0]["memory"])

    def test_a_stopped_container_holds_nothing_now_not_a_zero(self):
        import observe

        listing = "books-rag|ghcr.io/hkuds/lightrag:v1.5.6|exited|47.8MB (virtual 3.82GB)|"

        def answer(target, command, timeout=40):
            if "docker ps" in command:
                return (listing + "\n", "sudo")
            return ("books-rag|0B / 7.66GiB\n", "sudo")

        with mock.patch.object(observe, "privileged_then_plain", answer):
            rows = observe.docker_summary("home.example")

        self.assertEqual(rows[0]["state"], "exited")
        self.assertIsNone(rows[0]["memory"])


class DockerAccess(unittest.TestCase):
    def test_the_three_states_are_distinguishable(self):
        self.assertEqual(facts.DockerAccess().process(["__DOCKER_READ__"]), "read")
        self.assertEqual(facts.DockerAccess().process(["__DOCKER_DENIED__"]), "denied")
        self.assertEqual(facts.DockerAccess().process(["__NO_DOCKER__"]), "absent")

    def test_an_answer_it_does_not_recognize_is_unknown_not_an_empty_fleet(self):
        self.assertEqual(facts.DockerAccess().process([]), "unknown")
        self.assertEqual(facts.DockerAccess().process(["sudo: a password is required"]),
                         "unknown")
