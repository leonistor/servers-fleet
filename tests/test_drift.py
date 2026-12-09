"""Drift tests: one planted discrepancy per category, each reported exactly once."""

import json
import unittest
from datetime import datetime, timedelta, timezone

import backup_scope
import drift
import surface

NOW = datetime(2026, 11, 5, 12, 0, tzinfo=timezone.utc)


def snapshot(**overrides):
    base = {
        "target": "dev.example.com",
        # Collected at NOW: record ages are judged at the collection moment, so a
        # fixture collected earlier would shave that difference off every planted age.
        "collected_at": NOW.isoformat(timespec="seconds"),
        "served_hosts": [],
        "listeners": [{"address": "0.0.0.0", "port": 22}],
        "firewall": {
            "backend": "ufw",
            "readable": True,
            "active": True,
            "default_incoming": "deny (incoming)",
            "default_incoming_policy": "deny",
            "incoming_allow": [
                {"protocol": "tcp", "port": 22},
                {"protocol": "tcp", "port": 80},
                {"protocol": "tcp", "port": 443},
            ],
            "rules": 3,
        },
        "backup": {
            "present": True,
            "last_attempt": (NOW - timedelta(hours=1)).isoformat(timespec="seconds"),
            "last_success": (NOW - timedelta(hours=1)).isoformat(timespec="seconds"),
            "result": "ok",
            "snapshot_id": "1a2b3c4d",
            "bytes_added": 123456,
            "snapshot_count": 12,
            # A current weekly check, so the base snapshot is otherwise healthy and
            # a test that removes it isolates the missing-check finding.
            "check": {"last_result": "ok",
                      "last_pass": (NOW - timedelta(days=1)).isoformat(timespec="seconds")},
        },
    }
    base.update(overrides)
    return base


ROUTES = [
    {"host": "declared.test", "target": "dev.example.com", "deployment": "d",
     "upstream": {"kind": "port", "value": 3000}},
]
DEPLOYMENTS = {"d": {"target": "dev.example.com", "shape": "process",
                     "exposure": "public", "supervision": "none"}}
DATA = {"d": {"persists_state": True, "paths": ["/srv/data"]}}

# A supervised deployment on the same target, so the unit checks have something
# to be declared against.
UNIT_DEPLOYMENTS = {"storefront-app": {"target": "dev.example.com", "shape": "process",
                                   "exposure": "public", "supervision": "systemd",
                                   "unit": "storefront-app.service"}}

# The declared durable copy holder, and the LAN network it offers SMB to. Both
# come from the declaration rather than a literal, so a re-declared host or
# network moves these tests with it.
COPY_TARGET = "vault.example"
HOLDER_ADDRESS = surface.TARGETS[COPY_TARGET]["address"]
SMB_NETWORK = surface.lan_permits(COPY_TARGET)[0]["network"]


def copy_record(**overrides):
    """One run of the second-copy verb, as the runner records it."""
    record = {
        "last_attempt": (NOW - timedelta(hours=6)).isoformat(timespec="seconds"),
        "last_pass": (NOW - timedelta(hours=6)).isoformat(timespec="seconds"),
        "last_result": "ok",
        "snapshots": 42,
    }
    record.update(overrides)
    return record


def holder_backup(**overrides):
    """The holder's status file: no capture record at all, only the copy's."""
    record = {"present": True, "second_copy": copy_record()}
    record.update(overrides)
    return record


def firewall_record(**overrides):
    record = {
        "backend": "ufw",
        "readable": True,
        "active": True,
        "default_incoming": "deny (incoming)",
        "default_incoming_policy": "deny",
        "incoming_allow": [],
        "rules": 3,
    }
    record.update(overrides)
    return record


def run(snap, data=None, routes=None, deployments=None,
        max_age_days=7, max_backup_age_hours=36, mirror_target=None,
        durable_copy_target=None):
    return drift.compare(
        snap,
        routes=ROUTES if routes is None else routes,
        deployments=DEPLOYMENTS if deployments is None else deployments,
        data=DATA if data is None else data,
        now=NOW,
        max_age_days=max_age_days,
        max_backup_age_hours=max_backup_age_hours,
        mirror_target=mirror_target,
        durable_copy_target=durable_copy_target,
    )


class CategoryTests(unittest.TestCase):
    def test_undeclared_hostname(self):
        # The declared host is served too, so only the extra one is a finding.
        found = run(snapshot(served_hosts=["declared.test", "surprise.test"]))
        self.assertEqual([f["category"] for f in found], ["undeclared"])

    def test_missing_route(self):
        found = run(snapshot(served_hosts=[]))
        self.assertEqual([f["category"] for f in found], ["missing"])

    def test_exposed_listener(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"address": "0.0.0.0", "port": 22},
                                        {"address": "0.0.0.0", "port": 7700}]))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("7700", found[0]["detail"])

    def test_a_declared_client_socket_is_not_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"address": "0.0.0.0", "port": 68,
                                         "protocol": "udp"}]))
        self.assertEqual(found, [])

    def test_the_client_permit_does_not_hide_another_port(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"address": "0.0.0.0", "port": 68,
                                         "protocol": "udp"},
                                        {"address": "0.0.0.0", "port": 67,
                                         "protocol": "udp"}]))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("67", found[0]["detail"])

    def test_the_proxy_and_ssh_are_not_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"address": "0.0.0.0", "port": 22},
                                        {"address": "0.0.0.0", "port": 80},
                                        {"address": "0.0.0.0", "port": 443},
                                        {"address": "127.0.0.1", "port": 3000}]))
        self.assertEqual(found, [])

    def test_stale_snapshot(self):
        old = (NOW - timedelta(days=9)).isoformat(timespec="seconds")
        found = run(snapshot(collected_at=old, served_hosts=["declared.test"]))
        self.assertEqual([f["category"] for f in found], ["stale"])

    def test_unbacked_state(self):
        found = run(snapshot(served_hosts=["declared.test"]),
                    data={"d": {"persists_state": True, "paths": []}})
        self.assertEqual([f["category"] for f in found], ["unbacked"])


class OneEach(unittest.TestCase):
    def test_each_category_reported_exactly_once(self):
        snap = snapshot(
            served_hosts=["undeclared.test"],
            listeners=[{"address": "0.0.0.0", "port": 22}, {"address": "0.0.0.0", "port": 9999}],
            collected_at=(NOW - timedelta(days=30)).isoformat(timespec="seconds"),
        )
        found = run(snap, data={"d": {"persists_state": True, "paths": []}})
        counts = {}
        for f in found:
            counts[f["category"]] = counts.get(f["category"], 0) + 1
        self.assertEqual(counts, {
            "undeclared": 1, "missing": 1, "exposed": 1, "stale": 1, "unbacked": 1,
        })


class ExposureAndFirewall(unittest.TestCase):
    """Non-loopback listeners and firewall state are drift, whatever they bind.

    A listener is only permitted when it is loopback or a TCP edge service; a
    bind to a target's own address, a UDP bind, and a firewall that is inactive,
    permissive, unreadable or admits an undeclared port are all `exposed`.
    """

    def firewall(self, **overrides):
        record = {
            "backend": "ufw",
            "readable": True,
            "active": True,
            "default_incoming": "deny (incoming)",
            "default_incoming_policy": "deny",
            "incoming_allow": [],
            "rules": 3,
        }
        record.update(overrides)
        return record

    def test_a_bind_to_the_targets_declared_address_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"protocol": "tcp", "address": "203.0.113.34", "port": 7700}]))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("7700", found[0]["detail"])

    def test_a_wildcard_non_edge_listener_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"protocol": "tcp", "address": "0.0.0.0", "port": 2019}]))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("2019", found[0]["detail"])

    def test_a_non_edge_udp_listener_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"protocol": "udp", "address": "0.0.0.0", "port": 5353}]))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("5353", found[0]["detail"])
        self.assertIn("udp", found[0]["detail"])

    def test_the_caddy_http3_udp_listener_is_allowed(self):
        # Standard Caddy serves h1/h2 over TCP 443 and h3 over UDP 443, so the
        # UDP 443 socket is the proxy, not an exposure.
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"protocol": "tcp", "address": "*", "port": 443},
                                        {"protocol": "udp", "address": "*", "port": 443}]))
        self.assertEqual(found, [])

    def test_loopback_services_are_allowed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"protocol": "tcp", "address": "127.0.0.53%lo", "port": 53},
                                        {"protocol": "tcp", "address": "127.0.0.1", "port": 8080},
                                        {"protocol": "tcp", "address": "::1", "port": 3000}]))
        self.assertEqual(found, [])

    def test_edge_ports_face_the_public(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"protocol": "tcp", "address": "0.0.0.0", "port": 22},
                                        {"protocol": "tcp", "address": "::", "port": 22},
                                        {"protocol": "tcp", "address": "*", "port": 80},
                                        {"protocol": "tcp", "address": "*", "port": 443}]))
        self.assertEqual(found, [])

    def test_a_legacy_listener_without_a_protocol_reads_as_tcp(self):
        # The committed baseline predates the protocol field; a wildcard bind on
        # an edge port must not suddenly read as a new UDP exposure.
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[{"address": "0.0.0.0", "port": 22},
                                        {"address": "*", "port": 443}]))
        self.assertEqual(found, [])

    def test_an_inactive_firewall_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"], firewall=self.firewall(active=False)))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("inactive", found[0]["detail"])

    def test_a_default_allow_firewall_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             firewall=self.firewall(default_incoming_policy="allow",
                                                    default_incoming="allow (incoming)")))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("default-incoming policy is allow", found[0]["detail"])

    def test_an_unreadable_firewall_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"], firewall=self.firewall(readable=False)))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("unreadable", found[0]["detail"])

    def test_an_unknown_active_state_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"], firewall=self.firewall(active=None)))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("unknown", found[0]["detail"])

    def test_an_unexpected_admitted_port_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             firewall=self.firewall(incoming_allow=[
                                 {"protocol": "tcp", "port": 22},
                                 {"protocol": "tcp", "port": 3306}])))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("3306", found[0]["detail"])

    def test_an_admission_with_no_known_port_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             firewall=self.firewall(incoming_allow=[
                                 {"protocol": "any", "port": None}])))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("profile", found[0]["detail"])

    def test_a_udp_admission_on_an_edge_port_is_exposed(self):
        # Only TCP ssh/proxy are edge services, so a UDP allowance on 443 is a
        # wider admission than the policy permits.
        found = run(snapshot(served_hosts=["declared.test"],
                             firewall=self.firewall(incoming_allow=[
                                 {"protocol": "udp", "port": 443}])))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("udp", found[0]["detail"])
        self.assertIn("443", found[0]["detail"])

    def test_an_any_protocol_admission_on_an_edge_port_is_exposed(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             firewall=self.firewall(incoming_allow=[
                                 {"protocol": "any", "port": 22}])))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("any", found[0]["detail"])

    def test_an_active_deny_firewall_admitting_only_edge_ports_is_a_pass(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             firewall=self.firewall(incoming_allow=[
                                 {"protocol": "tcp", "port": 22},
                                 {"protocol": "tcp", "port": 80},
                                 {"protocol": "tcp", "port": 443}])))
        self.assertEqual(found, [])

    def test_a_legacy_firewall_without_normalized_fields_is_reported(self):
        # An older observation carries the raw default and no admission set; it
        # is reported as unknown rather than read as "nothing admitted".
        legacy = {"backend": "ufw", "readable": True, "active": True,
                  "default_incoming": "deny (incoming)", "rules": 6}
        found = run(snapshot(served_hosts=["declared.test"], firewall=legacy))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("not recorded", found[0]["detail"])

    def test_a_snapshot_without_a_firewall_fact_is_exposed(self):
        # An observation that says nothing about the firewall is unknown, not a
        # pass: an unobserved firewall must not read as a working one.
        snap = snapshot(served_hosts=["declared.test"])
        del snap["firewall"]
        found = run(snap)
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("no firewall state was observed", found[0]["detail"])


class BackupFreshness(unittest.TestCase):
    """A backup that did not run, did not succeed, or was never drilled is `stale`."""

    def status(self, **overrides):
        record = {
            "present": True,
            "last_attempt": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "last_success": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "result": "ok",
            "check": {"last_result": "ok",
                      "last_pass": (NOW - timedelta(days=1)).isoformat(timespec="seconds")},
        }
        record.update(overrides)
        return record

    def test_no_backup_key_at_all(self):
        snap = snapshot(served_hosts=["declared.test"])
        del snap["backup"]
        found = run(snap)
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("no backup status on this target", found[0]["detail"])

    def test_status_file_absent(self):
        found = run(snapshot(served_hosts=["declared.test"], backup={"present": False}))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("nothing is backed up here yet", found[0]["detail"])

    def test_failed_run_names_the_still_good_copy(self):
        attempt = (NOW - timedelta(hours=4)).isoformat(timespec="seconds")
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(result="failed", last_attempt=attempt,
                               last_success=(NOW - timedelta(hours=28)).isoformat(timespec="seconds")),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn(attempt, found[0]["detail"])
        # The person must learn whether they are still covered, not just that a run failed.
        self.assertIn("good copy is 28 h old", found[0]["detail"])
        self.assertIn("journalctl", found[0]["detail"])

    def test_failed_run_with_no_good_copy_says_data_at_risk(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup={"present": True, "result": "failed",
                    "last_attempt": (NOW - timedelta(hours=2)).isoformat(timespec="seconds")},
        ))
        self.assertIn("data at risk", found[0]["detail"])

    def test_failed_run_whose_good_copy_is_also_old_says_data_at_risk(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(result="failed",
                               last_success=(NOW - timedelta(hours=50)).isoformat(timespec="seconds")),
        ))
        self.assertIn("data at risk", found[0]["detail"])

    def test_retention_failure_is_reported(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(result="retention_failed"),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("retention failed", found[0]["detail"])

    def test_a_run_in_progress_is_not_a_finding(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(result="running", last_success=None,
                               last_attempt=(NOW - timedelta(minutes=3)).isoformat(timespec="seconds")),
        ))
        self.assertEqual(found, [])

    def test_a_run_in_progress_still_reports_the_other_records(self):
        # Only the run's own finding is suppressed mid-backup. A capture in
        # progress is not evidence the repository check passed; the pusher's
        # copy of the rule already worked this way, and drift did not.
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(result="running", last_success=None,
                               last_attempt=(NOW - timedelta(minutes=3)).isoformat(timespec="seconds"),
                               check={"last_result": "ok",
                                      "last_pass": (NOW - timedelta(days=10)).isoformat(timespec="seconds")}),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("repository check", found[0]["detail"])

    def test_a_run_that_never_cleared_is_reported(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(result="running", last_attempt=None, last_success=None),
        ))
        self.assertIn("has not finished", found[0]["detail"])

    def test_success_older_than_the_limit(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(last_success=(NOW - timedelta(hours=40)).isoformat(timespec="seconds")),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("40 h old", found[0]["detail"])
        self.assertIn("36", found[0]["detail"])

    def test_a_failed_drill_is_reported(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(drill={"last_result": "failed",
                                      "last_attempt": "2026-11-06T04:06:25+00:00",
                                      "last_pass": "2026-10-06T04:00:00+00:00",
                                      "error": "restored database fails integrity_check"}),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("restore drill FAILED", found[0]["detail"])
        self.assertIn("integrity_check", found[0]["detail"])

    def test_a_stale_drill_is_reported(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(drill={"last_result": "ok",
                                      "last_pass": (NOW - timedelta(days=40)).isoformat(timespec="seconds")}),
        ))
        self.assertIn("last restore drill passed 40 days ago", found[0]["detail"])

    def test_a_healthy_drill_produces_nothing(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(drill={"last_result": "ok",
                                      "last_pass": (NOW - timedelta(days=3)).isoformat(timespec="seconds")}),
        ))
        self.assertEqual(found, [])

    def test_a_failed_repository_check_is_reported(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(check={"last_result": "failed",
                                      "last_attempt": "2026-11-06T04:40:00+00:00",
                                      "error": "pack 1234 is corrupt"}),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("repository check FAILED", found[0]["detail"])
        self.assertIn("corrupt", found[0]["detail"])

    def test_an_overdue_repository_check_is_reported(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(check={"last_result": "ok",
                                      "last_pass": (NOW - timedelta(days=12)).isoformat(timespec="seconds")}),
        ))
        self.assertIn("repository check last passed 12 days ago", found[0]["detail"])

    def test_a_target_without_a_drill_record_is_not_late(self):
        self.assertEqual(run(snapshot(served_hosts=["declared.test"])), [])


class ScheduledHealth(unittest.TestCase):
    """The timer's own health is read separately from the top-level result.

    A manual capture (or a manual re-render plus capture) overwrites the top-level
    `result`/`last_success`, so an honest report has to read the `scheduled`
    sub-object too. Both may fire; a failed scheduled run is still a finding even
    when the top-level `result` says `ok`.
    """

    def status(self, **overrides):
        record = {
            "present": True,
            "result": "ok",
            "last_attempt": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "last_success": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "check": {"last_result": "ok",
                      "last_pass": (NOW - timedelta(days=1)).isoformat(timespec="seconds")},
        }
        record.update(overrides)
        return record

    def test_a_failed_scheduled_capture_is_reported_even_when_top_level_is_ok(self):
        # The masking case: a later manual capture wrote `result: "ok"`, hiding the
        # timer's failed 02:21 run. The scheduled finding must still appear.
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(
                last_success=(NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
                scheduled={
                    "last_result": "failed",
                    "last_attempt": "2026-11-07T02:21:00+00:00",
                    "last_pass": "2026-11-06T02:22:00+00:00",
                    "error": "restic backup failed: /etc/vikunja/config.yml is declared but missing",
                },
            ),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("scheduled capture FAILED", found[0]["detail"])
        self.assertIn("Last good scheduled: 2026-11-06T02:22:00+00:00", found[0]["detail"])

    def test_a_clean_ok_scheduled_capture_produces_nothing(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(
                scheduled={
                    "last_result": "ok",
                    "last_attempt": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
                    "last_pass": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
                },
            ),
        ))
        self.assertEqual(found, [])

    def test_an_overdue_scheduled_success_is_stale(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(
                scheduled={
                    "last_result": "ok",
                    "last_attempt": (NOW - timedelta(hours=40)).isoformat(timespec="seconds"),
                    "last_pass": (NOW - timedelta(hours=40)).isoformat(timespec="seconds"),
                },
            ),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("last scheduled capture success is 40 h old", found[0]["detail"])

    def test_a_scheduled_capture_with_no_pass_is_reported(self):
        found = run(snapshot(
            served_hosts=["declared.test"],
            backup=self.status(
                scheduled={"last_result": "ok", "last_attempt": "2026-11-07T02:21:00+00:00"},
            ),
        ))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("has never recorded a success", found[0]["detail"])


class CheckAndMirrorFreshness(unittest.TestCase):
    """A silent check, and a failed or stale mirror, are findings of their own.

    A missing check is reported because one repository holds every target's
    history. A mirror is read only on the target that declares one, and its
    finding never reads as loss of the durable copy.
    """

    def status(self, **overrides):
        record = {
            "present": True,
            "last_attempt": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "last_success": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "result": "ok",
            "check": {"last_result": "ok",
                      "last_pass": (NOW - timedelta(days=1)).isoformat(timespec="seconds")},
        }
        record.update(overrides)
        return record

    def test_a_missing_check_record_is_reported(self):
        record = self.status()
        del record["check"]
        found = run(snapshot(served_hosts=["declared.test"], backup=record))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("no repository check has ever recorded a pass", found[0]["detail"])

    def test_a_healthy_check_produces_nothing(self):
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status()))
        self.assertEqual(found, [])

    def test_an_overdue_check_is_reported(self):
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status(
            check={"last_result": "ok",
                   "last_pass": (NOW - timedelta(days=12)).isoformat(timespec="seconds")},
        )))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("repository check last passed 12 days ago", found[0]["detail"])

    def test_a_failed_mirror_is_reported_apart_from_the_durable_copy(self):
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status(
            mirror={"last_result": "failed", "last_attempt": "2026-11-04T05:12:00+00:00",
                    "last_pass": "2026-11-03T05:12:00+00:00", "error": "restic copy failed"},
        )), mirror_target="dev.example.com")
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("mirror refresh FAILED", found[0]["detail"])
        self.assertIn("object-storage copy is unaffected", found[0]["detail"])

    def test_a_stale_mirror_is_reported(self):
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status(
            mirror={"last_result": "ok",
                    "last_pass": (NOW - timedelta(hours=40)).isoformat(timespec="seconds")},
        )), mirror_target="dev.example.com")
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("last mirror refresh is 40 h old", found[0]["detail"])
        self.assertIn("object-storage copy is unaffected", found[0]["detail"])

    def test_a_healthy_mirror_produces_nothing(self):
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status(
            mirror={"last_result": "ok",
                    "last_pass": (NOW - timedelta(hours=8)).isoformat(timespec="seconds")},
        )), mirror_target="dev.example.com")
        self.assertEqual(found, [])

    def test_a_missing_mirror_record_is_reported(self):
        # No `mirror` key at all: the refresh has never run, so it is stale.
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status()),
                    mirror_target="dev.example.com")
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("the mirror has never recorded a refresh", found[0]["detail"])

    def test_an_empty_mirror_record_is_reported(self):
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status(mirror={})),
                    mirror_target="dev.example.com")
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("the mirror has never recorded a refresh", found[0]["detail"])

    def test_a_mirror_record_on_a_target_that_declares_none_is_ignored(self):
        # Only the declared mirror target is checked: a stray record elsewhere is
        # not read as a mirror the fleet relies on.
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status(
            mirror={"last_result": "failed", "last_attempt": "2026-11-04T05:12:00+00:00"},
        )), mirror_target="mirror.example")
        self.assertEqual(found, [])


class LanServiceExposure(unittest.TestCase):
    """A declared LAN service is permitted on its own target, and nowhere else.

    The SMB and mDNS listeners are the target's real, intended exposure: permit them
    and drift is green on a healthy holder, while the identical listener on any
    other target is still an exposure. A fleet-wide 445 would be the thing this
    declaration exists to avoid; so would a fleet-wide udp wildcard.
    """

    SMB = {"protocol": "tcp", "address": HOLDER_ADDRESS, "port": 445}
    NETBIOS = {"protocol": "tcp", "address": HOLDER_ADDRESS, "port": 139}
    MDNS = {"protocol": "udp", "address": HOLDER_ADDRESS, "port": 5353}
    # avahi's per-interface socket: an ephemeral port, declared as `port: None`.
    EPHEMERAL = {"protocol": "udp", "address": HOLDER_ADDRESS, "port": 51695}

    def test_every_declared_listener_is_permitted_on_its_own_target(self):
        found = run(snapshot(target=COPY_TARGET, served_hosts=[],
                             listeners=[dict(lis) for lis in
                                        (self.SMB, self.NETBIOS, self.MDNS, self.EPHEMERAL)],
                             backup=holder_backup()))
        self.assertEqual(found, [])

    def test_the_same_listener_is_exposed_on_another_target(self):
        found = run(snapshot(served_hosts=["declared.test"],
                             listeners=[dict(self.SMB)]))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("445", found[0]["detail"])

    def test_the_other_declared_listeners_are_exposed_on_another_target(self):
        for listener in (self.NETBIOS, self.MDNS, self.EPHEMERAL):
            with self.subTest(protocol=listener["protocol"], port=listener["port"]):
                found = run(snapshot(served_hosts=["declared.test"],
                                     listeners=[dict(listener)]))
                self.assertEqual([f["category"] for f in found], ["exposed"])
                self.assertIn(str(listener["port"]), found[0]["detail"])

    def test_a_permit_on_one_target_does_not_excuse_another_port(self):
        found = run(snapshot(target=COPY_TARGET, served_hosts=[],
                             listeners=[{"protocol": "tcp", "address": "0.0.0.0", "port": 2049}],
                             backup=holder_backup()))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("2049", found[0]["detail"])

    def test_the_port_less_permit_is_a_wildcard_for_its_protocol_only(self):
        # The declared wildcard is `udp`; a TCP listener on the same port is not
        # covered by it, however unusual the port.
        found = run(snapshot(target=COPY_TARGET, served_hosts=[],
                             listeners=[{"protocol": "tcp", "address": HOLDER_ADDRESS,
                                         "port": self.EPHEMERAL["port"]}],
                             backup=holder_backup()))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn(str(self.EPHEMERAL["port"]), found[0]["detail"])


class LanServiceFirewall(unittest.TestCase):
    """An admission of a declared LAN service is judged by where it admits from.

    Matching the port to the declaration is half the check; the other half is the
    `From` column. Admitted from exactly the declared network is the reviewed
    state, admitted from anywhere else is a wider door than was declared, and an
    admission the observation cannot place is reported rather than assumed scoped.
    """

    def findings(self, *rules, target=COPY_TARGET, expects_firewall=True, firewall=None):
        snapshot_body = {
            "target": target,
            "firewall": (firewall_record(incoming_allow=list(rules))
                         if firewall is None else firewall),
        }
        return drift.firewall_findings(
            snapshot_body, target, lan_permits=surface.lan_permits(target),
            expects_firewall=expects_firewall,
        )

    def test_an_admission_from_the_declared_network_is_a_pass(self):
        self.assertEqual(
            self.findings({"protocol": "tcp", "port": 445, "source": SMB_NETWORK}), []
        )

    def test_an_admission_from_anywhere_is_exposed(self):
        found = self.findings({"protocol": "tcp", "port": 445, "source": "Anywhere"})
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("445", found[0]["detail"])
        self.assertIn("Anywhere", found[0]["detail"])
        self.assertIn(SMB_NETWORK, found[0]["detail"])

    def test_an_admission_from_a_wider_network_is_exposed(self):
        found = self.findings({"protocol": "tcp", "port": 445, "source": "0.0.0.0/0"})
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("0.0.0.0/0", found[0]["detail"])

    def test_an_admission_with_no_recorded_source_is_exposed(self):
        # A legacy snapshot, or a line the fact could not parse: the port is
        # recorded but not where from, and an unrecorded source is not evidence
        # of scoping.
        found = self.findings({"protocol": "tcp", "port": 445})
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("no source", found[0]["detail"])
        self.assertIn(SMB_NETWORK, found[0]["detail"])

    def test_the_permit_does_not_apply_to_another_target(self):
        found = self.findings(
            {"protocol": "tcp", "port": 445, "source": SMB_NETWORK},
            target="dev.example.com",
        )
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("outside the edge set", found[0]["detail"])

    def test_compare_judges_the_holders_firewall_against_its_declared_permit(self):
        scoped = firewall_record(incoming_allow=[
            {"protocol": "tcp", "port": 22, "source": "Anywhere"},
            {"protocol": "tcp", "port": 445, "source": SMB_NETWORK},
        ])
        found = run(snapshot(target=COPY_TARGET, served_hosts=[], firewall=scoped,
                             backup=holder_backup()))
        self.assertEqual(found, [])

    def test_compare_reports_the_holders_admission_from_anywhere(self):
        wide = firewall_record(incoming_allow=[
            {"protocol": "tcp", "port": 445, "source": "Anywhere"},
        ])
        found = run(snapshot(target=COPY_TARGET, served_hosts=[], firewall=wide,
                             backup=holder_backup()))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("445", found[0]["detail"])


class TrustedBoxFirewall(unittest.TestCase):
    """A local target is not required to have a firewall, so having none is not a finding.

    `surface.is_local` is the threat model (AGENTS.md, "Exposure is declared per
    target"): the target's listeners are declared, not closed, and hardening it buys
    nothing on a LAN that is already the trust boundary. An absent, unreadable,
    inactive, permissive or legacy observation is therefore all the same fact — no
    firewall here — and none of them is drift. What the target *does* admit is still
    judged by where it admits from, and a non-local target keeps every check.
    """

    def findings(self, *, expects_firewall, firewall=None, rules=(), target=COPY_TARGET):
        body = {"target": target}
        if firewall is not None:
            body["firewall"] = firewall
        elif rules:
            body["firewall"] = firewall_record(incoming_allow=list(rules))
        return drift.firewall_findings(
            body, target, lan_permits=surface.lan_permits(target),
            expects_firewall=expects_firewall,
        )

    def test_a_local_box_with_no_firewall_reports_nothing(self):
        self.assertEqual(self.findings(expects_firewall=False), [])

    def test_an_inactive_or_permissive_firewall_on_a_local_box_reports_nothing(self):
        self.assertEqual(
            self.findings(expects_firewall=False, firewall=firewall_record(
                active=False, default_incoming_policy="allow")),
            [],
        )

    def test_an_unreadable_or_legacy_firewall_on_a_local_box_reports_nothing(self):
        for firewall in ({"readable": False}, {"backend": "ufw"}, {"active": None}):
            with self.subTest(firewall=firewall):
                self.assertEqual(
                    self.findings(expects_firewall=False, firewall=firewall), [])

    def test_an_undeclared_admission_on_a_local_box_is_still_exposed(self):
        found = self.findings(
            expects_firewall=False,
            rules=[{"protocol": "tcp", "port": 2049, "source": "Anywhere"}],
        )
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("2049", found[0]["detail"])

    def test_a_declared_lan_service_admitted_from_anywhere_is_still_exposed(self):
        found = self.findings(
            expects_firewall=False,
            rules=[{"protocol": "tcp", "port": 445, "source": "Anywhere"}],
        )
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("445", found[0]["detail"])
        self.assertIn(SMB_NETWORK, found[0]["detail"])

    def test_the_same_absent_firewall_is_still_a_finding_on_an_edge_target(self):
        found = self.findings(expects_firewall=True)
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("no firewall state was observed", found[0]["detail"])

    def test_compare_does_not_report_an_absent_firewall_on_a_local_box(self):
        found = run(snapshot(target=COPY_TARGET, served_hosts=[], firewall=None,
                             backup=holder_backup()))
        self.assertEqual(found, [])

    def test_compare_still_reports_an_absent_firewall_on_an_edge_target(self):
        found = run(snapshot(served_hosts=["declared.test"], firewall=None))
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("no firewall state was observed", found[0]["detail"])


class SecondCopyFreshness(unittest.TestCase):
    """The holder's backup health is the copy's health — the signal, substituted.

    The holder carries no captures by design (design.md D-4), so a capture finding
    against it would name something it deliberately does not have. What replaces
    that signal is the copy's own freshness, and nothing else: the category stays
    `stale`, and the wording never says "mirror", because a stale copy and a stale
    cache send a reader to different targets.
    """

    def holder(self, backup=None, **overrides):
        body = snapshot(target=COPY_TARGET, served_hosts=[],
                        backup=holder_backup() if backup is None else backup,
                        **overrides)
        return run(body)

    def test_a_healthy_copy_produces_nothing(self):
        self.assertEqual(self.holder(), [])

    def test_a_stale_copy_produces_exactly_one_finding(self):
        found = self.holder(backup=holder_backup(second_copy=copy_record(
            last_pass=(NOW - timedelta(hours=200)).isoformat(timespec="seconds"))))
        self.assertEqual(len(found), 1)
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("last second-copy refresh is 200 h old", found[0]["detail"])
        self.assertIn("limit 192 h", found[0]["detail"])
        # The reader must be told which timer fires it and which verb refreshes it.
        self.assertIn("fleet-second-copy.timer", found[0]["detail"])
        self.assertIn("fleet-backup second-copy", found[0]["detail"])
        # And again in the resolution, which the reporter prints on its own line:
        # a generic `stale` row would leave the weekly job unnamed (task 4.4).
        self.assertIn("fleet-second-copy.timer", found[0]["resolution"])
        self.assertIn("fleet-backup second-copy", found[0]["resolution"])

    def test_a_copy_at_the_limit_is_not_yet_stale(self):
        found = self.holder(backup=holder_backup(second_copy=copy_record(
            last_pass=(NOW - timedelta(hours=192)).isoformat(timespec="seconds"))))
        self.assertEqual(found, [])

    def test_a_failed_copy_names_the_attempt_the_error_and_the_last_good_copy(self):
        found = self.holder(backup=holder_backup(second_copy=copy_record(
            last_result="failed",
            last_attempt=(NOW - timedelta(hours=2)).isoformat(timespec="seconds"),
            last_pass=(NOW - timedelta(days=9)).isoformat(timespec="seconds"),
            error="restic copy refused: credential is read-only",
        )))
        self.assertEqual(len(found), 1)
        self.assertEqual([f["category"] for f in found], ["stale"])
        detail = found[0]["detail"]
        self.assertIn("second-copy refresh FAILED", detail)
        self.assertIn("credential is read-only", detail)
        self.assertIn("Last good copy: " + (NOW - timedelta(days=9)).isoformat(timespec="seconds"), detail)

    def test_a_missing_copy_record_is_reported(self):
        found = self.holder(backup={"present": True})
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("the durable copy has never recorded a run", found[0]["detail"])
        self.assertIn("fleet-second-copy.timer", found[0]["detail"])

    def test_an_absent_status_file_on_the_holder_is_a_copy_that_never_ran(self):
        found = self.holder(backup={"present": False})
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("the durable copy has never recorded a run", found[0]["detail"])

    def test_an_unreadable_last_pass_is_reported(self):
        found = self.holder(backup=holder_backup(second_copy=copy_record(last_pass="yesterday")))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("unreadable", found[0]["detail"])

    def test_the_copy_finding_never_reads_as_a_mirror_finding(self):
        found = self.holder(backup=holder_backup(second_copy=copy_record(
            last_pass=(NOW - timedelta(hours=200)).isoformat(timespec="seconds"))))
        self.assertEqual(len(found), 1)
        self.assertNotIn("mirror", found[0]["detail"].lower())

    def test_the_holders_capture_records_are_not_reported(self):
        # A status file that would fail every capture check: the holder carries no
        # captures, so nothing about them is judged — the category is not exempted,
        # the signal is the copy's.
        backup = {
            "present": True,
            "result": "failed",
            "last_attempt": (NOW - timedelta(hours=3)).isoformat(timespec="seconds"),
            "last_success": None,
            "second_copy": copy_record(),
        }
        self.assertEqual(self.holder(backup=backup), [])

    def test_a_stray_second_copy_record_off_the_holder_is_ignored(self):
        # The role is what makes the record meaningful: a record on a target that
        # does not hold the copy is not evidence that a copy exists.
        found = run(snapshot(served_hosts=["declared.test"], backup={
            "present": True,
            "result": "ok",
            "last_attempt": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "last_success": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "check": {"last_result": "ok",
                      "last_pass": (NOW - timedelta(days=1)).isoformat(timespec="seconds")},
            "second_copy": {"last_result": "failed",
                            "last_attempt": (NOW - timedelta(hours=2)).isoformat(timespec="seconds")},
        }))
        self.assertEqual(found, [])

    def test_a_non_holder_still_reports_its_capture_health(self):
        found = run(snapshot(served_hosts=["declared.test"], backup={
            "present": True,
            "result": "ok",
            "last_attempt": (NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            "last_success": (NOW - timedelta(hours=40)).isoformat(timespec="seconds"),
            "check": {"last_result": "ok",
                      "last_pass": (NOW - timedelta(days=1)).isoformat(timespec="seconds")},
        }))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("last backup success is 40 h old", found[0]["detail"])


class OneAttemptOneFinding(unittest.TestCase):
    """A scheduled failure written to both records is reported once.

    The runner records a failed scheduled run under the top-level `result` and
    under `scheduled`, from the same attempt timestamp. The report names the
    incident once, from the detailed `scheduled` record (design.md); a failure at
    a different time is a distinct finding.
    """

    def status(self, **overrides):
        record = {
            "present": True,
            "result": "failed",
            "last_attempt": (NOW - timedelta(hours=30)).isoformat(timespec="seconds"),
            "last_success": (NOW - timedelta(hours=54)).isoformat(timespec="seconds"),
            "check": {"last_result": "ok",
                      "last_pass": (NOW - timedelta(days=1)).isoformat(timespec="seconds")},
        }
        record.update(overrides)
        return record

    def test_the_same_scheduled_failure_is_reported_once(self):
        attempt = (NOW - timedelta(hours=30)).isoformat(timespec="seconds")
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status(
            last_attempt=attempt,
            scheduled={"last_result": "failed", "last_attempt": attempt,
                       "last_pass": (NOW - timedelta(days=2)).isoformat(timespec="seconds"),
                       "error": "restic backup failed"},
        )))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("scheduled capture FAILED", found[0]["detail"])
        self.assertNotIn("last run FAILED", found[0]["detail"])

    def test_a_different_manual_and_scheduled_failure_are_both_reported(self):
        found = run(snapshot(served_hosts=["declared.test"], backup=self.status(
            last_attempt=(NOW - timedelta(hours=4)).isoformat(timespec="seconds"),
            scheduled={"last_result": "failed",
                       "last_attempt": (NOW - timedelta(hours=30)).isoformat(timespec="seconds"),
                       "last_pass": (NOW - timedelta(days=2)).isoformat(timespec="seconds"),
                       "error": "restic backup failed"},
        )))
        self.assertEqual(len(found), 2)
        details = " ".join(f["detail"] for f in found)
        self.assertIn("last run FAILED", details)
        self.assertIn("scheduled capture FAILED", details)


class UnitSupervision(unittest.TestCase):
    """A declared unit that is not observed `active` is `missing`, not silently fine.

    A snapshot without a `units` key predates the fact and must not be read as
    evidence about the target at all.
    """

    def test_a_failed_unit_is_named(self):
        found = run(
            snapshot(served_hosts=["declared.test"], units={"storefront-app.service": "failed"}),
            deployments=UNIT_DEPLOYMENTS,
        )
        self.assertEqual([f["category"] for f in found], ["missing"])
        self.assertIn("storefront-app.service", found[0]["detail"])
        self.assertIn("failed", found[0]["detail"])

    def test_an_active_unit_produces_nothing(self):
        found = run(
            snapshot(served_hosts=["declared.test"], units={"storefront-app.service": "active"}),
            deployments=UNIT_DEPLOYMENTS,
        )
        self.assertEqual(found, [])

    def test_a_snapshot_without_the_units_key_reports_nothing(self):
        found = run(
            snapshot(served_hosts=["declared.test"]),
            deployments=UNIT_DEPLOYMENTS,
        )
        self.assertEqual(found, [])

    def test_a_declared_unit_absent_from_the_snapshot_is_not_observed(self):
        found = run(
            snapshot(served_hosts=["declared.test"], units={"other.service": "active"}),
            deployments=UNIT_DEPLOYMENTS,
        )
        self.assertEqual([f["category"] for f in found], ["missing"])
        self.assertIn("storefront-app.service", found[0]["detail"])
        self.assertIn("no state", found[0]["detail"])


class SecretFileModes(unittest.TestCase):
    """A declared secret file the target cannot show, or holds with the wrong mode.

    A snapshot without the `env_files` key predates the fact and says nothing,
    the same rule the units follow.
    """

    ENTRIES = [("/srv/app/.env", "644"), ("/etc/fleet-monitor/push.env", "400")]

    def test_a_snapshot_without_the_key_says_nothing(self):
        self.assertEqual(drift.env_file_findings({}, "dev.example.com", self.ENTRIES), [])

    def test_every_declared_file_present_and_matching_is_clean(self):
        snap = {"env_files": {"/srv/app/.env": "644",
                              "/etc/fleet-monitor/push.env": "400"}}
        self.assertEqual(drift.env_file_findings(snap, "dev.example.com", self.ENTRIES), [])

    def test_a_declared_file_the_box_does_not_hold_is_missing(self):
        snap = {"env_files": {"/etc/fleet-monitor/push.env": "400"}}
        found = drift.env_file_findings(snap, "dev.example.com", self.ENTRIES)
        self.assertEqual([f["category"] for f in found], ["missing"])
        self.assertIn("/srv/app/.env", found[0]["detail"])

    def test_a_mode_that_differs_is_exposed_with_both_values(self):
        snap = {"env_files": {"/srv/app/.env": "644",
                              "/etc/fleet-monitor/push.env": "644"}}
        found = drift.env_file_findings(snap, "dev.example.com", self.ENTRIES)
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("mode 644", found[0]["detail"])
        self.assertIn("declared 400", found[0]["detail"])

    def test_a_path_that_belongs_to_another_box_is_not_a_finding(self):
        # The fact stats every declared path on every target, so an observation
        # can carry paths that belong elsewhere; only this target's declared
        # entries are judged.
        snap = {"env_files": {"/srv/app/.env": "644",
                              "/etc/fleet-monitor/push.env": "400",
                              "/elsewhere/only-here.env": "400"}}
        self.assertEqual(drift.env_file_findings(snap, "dev.example.com", self.ENTRIES), [])

    def test_an_entry_without_a_mode_is_reported_as_uncomparable(self):
        snap = {"env_files": {"/srv/app/.env": "644"}}
        found = drift.env_file_findings(snap, "dev.example.com",
                                        [("/srv/app/.env", None)])
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("names no mode", found[0]["detail"])

    def test_the_real_declaration_resolves_both_kinds_of_entry(self):
        customer = drift._declared_env_entries("storefront.example.com")
        self.assertIn(("/srv/storefront-app/.env", "644"), customer)
        dev = drift._declared_env_entries("dev.example.com")
        self.assertIn(("/etc/fleet-monitor/push.env", "400"), dev)

    def test_compare_is_silent_when_the_real_declaration_matches(self):
        # compare() resolves the entries from the real declaration: a
        # refreshed snapshot holding every file it declares, at the declared
        # modes, reports nothing about secret files.
        observed = {path: mode for path, mode in drift._declared_env_entries("dev.example.com")}
        snap = snapshot(served_hosts=["declared.test"], env_files=observed)
        self.assertEqual(
            drift.compare(snap, routes=ROUTES, deployments=DEPLOYMENTS, data=DATA, now=NOW),
            [],
        )

    def test_compare_reports_a_mode_change_through_the_real_declaration(self):
        observed = {path: mode for path, mode in drift._declared_env_entries("dev.example.com")}
        wrong = dict(observed)
        wrong["/etc/fleet-monitor/push.env"] = "644"
        snap = snapshot(served_hosts=["declared.test"], env_files=wrong)
        found = drift.compare(snap, routes=ROUTES, deployments=DEPLOYMENTS, data=DATA, now=NOW)
        self.assertEqual([f["category"] for f in found], ["exposed"])
        self.assertIn("declared 400", found[0]["detail"])


class UnrenderedCaptures(unittest.TestCase):
    """A declared capture the runner was never given is `unrendered`.

    The rendered scope is the declaration's own output, so a path that is
    declared and absent from it is a declaration written and never applied —
    the home defect, where a quiesced capture sat unrendered while the
    runner's own record stayed healthy, because it never knew the path existed.
    A snapshot without the observation says nothing, and an unreadable scope is
    one finding rather than one per declared path.
    """

    TARGET = "home.example"
    BOOKS = "/srv/tools/books-rag/data/rag_storage"

    def scope(self):
        return backup_scope.scope_for(self.TARGET)

    def rendered_captures(self, drop=None):
        return [
            {"path": entry["path"], "kind": entry["kind"], "stop": entry.get("stop")}
            for entry in self.scope()["captures"]
            if entry["path"] != drop
        ]

    def snapshot_with(self, rendered_scope):
        return snapshot(target=self.TARGET, served_hosts=[], rendered_scope=rendered_scope)

    @staticmethod
    def observed(captures):
        return {"read": True, "error": None,
                "path": "/etc/fleet-backup/scope.json",
                "captures": captures, "archives": []}

    def test_a_declared_capture_missing_from_the_rendered_scope_is_one_finding(self):
        declared = {entry["path"]: entry for entry in self.scope()["captures"]}
        self.assertIn(self.BOOKS, declared)  # the fixture must contain the defect

        found = [f for f in run(self.snapshot_with(
            self.observed(self.rendered_captures(drop=self.BOOKS))))
            if f["category"] == "unrendered"]

        self.assertEqual(len(found), 1)
        detail = found[0]["detail"]
        self.assertIn(self.BOOKS, detail)
        # The kind comes from the declaration, not from a hard-coded word: the books
        # store is `files` while that stack is dormant and was `quiesced` while it ran,
        # and the finding must name whichever is declared.
        self.assertIn(declared[self.BOOKS]["kind"], detail)
        self.assertIn("stack's state", detail)
        self.assertEqual(found[0]["resolution"], drift.RESOLUTIONS["unrendered"])
        self.assertIn("deploy/backup.py --limit", found[0]["resolution"])

    def test_every_declared_capture_rendered_reports_nothing(self):
        self.assertEqual(
            run(self.snapshot_with(self.observed(self.rendered_captures()))), []
        )

    def test_a_capture_rendered_as_another_kind_is_reported_once_naming_both(self):
        # The quiet defect: `files` copies a live writer, and the scope still
        # looks like it holds the capture. One finding, not one per field.
        declared = [{"deployment": "fleet", "path": "/srv/setup/x",
                     "kind": "quiesced", "stop": "compose:/srv/x"}]
        observed = [{"path": "/srv/setup/x", "kind": "files", "stop": None}]
        found = drift.rendered_scope_findings(
            {"rendered_scope": self.observed(observed)}, self.TARGET, declared)

        self.assertEqual(len(found), 1)
        self.assertEqual([f["category"] for f in found], ["unrendered"])
        detail = found[0]["detail"]
        self.assertIn("quiesced", detail)
        self.assertIn("/srv/setup/x", detail)
        self.assertIn("files", detail)
        self.assertIn("compose:/srv/x", detail)

    def test_a_capture_rendered_with_another_stop_target_is_reported(self):
        declared = [{"deployment": "fleet", "path": "/srv/app",
                     "kind": "quiesced", "stop": "compose:/srv/app"}]
        observed = [{"path": "/srv/app", "kind": "quiesced", "stop": "docker:app"}]
        found = drift.rendered_scope_findings(
            {"rendered_scope": self.observed(observed)}, self.TARGET, declared)

        self.assertEqual(len(found), 1)
        detail = found[0]["detail"]
        self.assertIn("docker:app", detail)
        self.assertIn("compose:/srv/app", detail)

    def test_a_capture_rendered_without_its_stop_is_reported(self):
        declared = [{"deployment": "fleet", "path": "/srv/app",
                     "kind": "quiesced", "stop": "compose:/srv/app"}]
        observed = [{"path": "/srv/app", "kind": "quiesced", "stop": None}]
        found = drift.rendered_scope_findings(
            {"rendered_scope": self.observed(observed)}, self.TARGET, declared)

        self.assertEqual(len(found), 1)
        self.assertIn("none", found[0]["detail"])
        self.assertIn("compose:/srv/app", found[0]["detail"])

    def test_a_path_declared_twice_is_reported_once(self):
        # `scope_for` copies a required deployment's captures into `archive`
        # too; a missing path is still one declared capture, so one finding.
        entry = {"deployment": "fleet", "path": "/srv/old", "kind": "files", "stop": None}
        found = drift.rendered_scope_findings(
            {"rendered_scope": self.observed([])}, self.TARGET, [entry, dict(entry)])
        self.assertEqual(len(found), 1)

    def test_a_snapshot_without_the_observation_reports_nothing(self):
        # An older snapshot predates the fact: a record that was never taken
        # cannot be a failure, so it must not report every declared capture.
        self.assertEqual(run(snapshot(target=self.TARGET, served_hosts=[])), [])

    def test_an_unreadable_scope_is_one_finding_not_one_per_declared_path(self):
        found = [f for f in run(self.snapshot_with(
            {"read": False, "error": "no rendered scope at /etc/fleet-backup/scope.json: "
                                    "the file is absent or unreadable",
             "path": "/etc/fleet-backup/scope.json", "captures": [], "archives": []}))
            if f["category"] == "unrendered"]

        self.assertEqual(len(found), 1)
        self.assertIn("could not be read", found[0]["detail"])
        self.assertIn("absent or unreadable", found[0]["detail"])


class RecordsAreJudgedWhenTheyWereRead(unittest.TestCase):
    """An old snapshot is old evidence, not a fresh claim that the target is broken.

    The observed defect, 2026-11-19: four targets reported "last scheduled capture
    success is 95 h old (limit 36 h)" while every target's live record showed a
    healthy capture hours earlier. The snapshots were 84 h old and the record was
    healthy when it was taken; only the evidence had aged.
    """

    def healthy(self, collected_hours_ago, success_hours_before_collection):
        collected = NOW - timedelta(hours=collected_hours_ago)
        success = collected - timedelta(hours=success_hours_before_collection)
        return snapshot(
            collected_at=collected.isoformat(timespec="seconds"),
            served_hosts=["declared.test"],
            backup={
                "present": True,
                "last_attempt": success.isoformat(timespec="seconds"),
                "last_success": success.isoformat(timespec="seconds"),
                "result": "ok",
                "snapshot_id": "1a2b3c4d",
                "snapshot_count": 12,
                "check": {"last_result": "ok",
                          "last_pass": success.isoformat(timespec="seconds")},
            },
        )

    def compare(self, record):
        return drift.compare(record, routes=ROUTES, deployments=DEPLOYMENTS,
                             data=DATA, now=NOW)

    def test_a_healthy_record_in_an_84_hour_old_snapshot_is_not_stale(self):
        self.assertEqual(self.compare(self.healthy(84, 2)), [])

    def test_a_failure_captured_then_is_still_reported_now(self):
        record = self.healthy(84, 2)
        record["backup"].update({"result": "failed", "error": "restic exited 1"})
        found = self.compare(record)
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("FAILED", found[0]["detail"])

    def test_the_evidence_itself_is_reported_once_it_is_old(self):
        found = self.compare(self.healthy(24 * 8, 2))
        self.assertEqual([f["category"] for f in found], ["stale"])
        self.assertIn("snapshot is 8 days old", found[0]["detail"])


class RealFleet(unittest.TestCase):
    def test_declared_routes_and_real_snapshots_agree_on_hostnames(self):
        """The inventory was written from measurement; snapshots must not contradict it.

        Compared as sets rather than counts: a count says a number changed, a set
        says which hostname did, which is the thing that was wrong when the retired
        routes were still declared.
        """
        for target in surface.TARGETS:
            declared = {route["host"] for route in surface.ROUTES if route["target"] == target}
            with open(f"snapshots/{target}.json") as handle:
                served = set(json.load(handle).get("served_hosts", []))
            self.assertEqual(declared, served, target)


if __name__ == "__main__":
    unittest.main()


class TestBedAllowances(unittest.TestCase):
    """A declared allowance is read for its host and for no other."""

    def test_the_guest_network_sockets_are_permitted_on_the_host_that_binds_them(self):
        listeners = [
            {"address": "10.30.40.1", "port": 53, "protocol": "tcp"},
            {"address": "10.30.40.1", "port": 53, "protocol": "udp"},
            {"address": "0.0.0.0", "port": 67, "protocol": "udp"},
        ]
        allowed = drift.EDGE_LISTENERS | surface.virt_sockets("staging.example")

        self.assertEqual(
            drift.exposure_findings({"target": "staging.example", "listeners": listeners},
                                    "staging.example", allowed_sockets=allowed),
            [],
        )

    def test_the_same_sockets_on_another_target_are_still_findings(self):
        listeners = [{"address": "10.30.40.1", "port": 53, "protocol": "tcp"}]
        allowed = drift.EDGE_LISTENERS | surface.virt_sockets("dev.example.com")

        findings = drift.exposure_findings(
            {"target": "dev.example.com", "listeners": listeners},
            "dev.example.com", allowed_sockets=allowed)

        self.assertEqual([f["category"] for f in findings], ["exposed"])

    def test_a_wildcard_dns_bind_is_not_forgiven_by_the_allowance(self):
        """The allowance is a port list, so it forgives the port wherever it binds.

        That is the honest state of the rule: what keeps the customer target out of it
        is that no other target declares these sockets, not the address check.
        """
        listeners = [{"address": "0.0.0.0", "port": 53, "protocol": "tcp"}]

        findings = drift.exposure_findings(
            {"target": "staging.example", "listeners": listeners}, "staging.example",
            allowed_sockets=drift.EDGE_LISTENERS | surface.virt_sockets("staging.example"))

        self.assertEqual(findings, [])


class SecurityRecord(unittest.TestCase):
    """The security record drift owns: a record that exists and is bad.

    Absence is the heartbeat's job; these tests pin that boundary so a staged
    rollout does not report three targets as drifted for a watch they do not run yet.
    """

    NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)

    def record(self, **fields):
        return {"present": True, **fields}

    def findings(self, **fields):
        return drift.security_findings(
            {"target": "staging.example", "security": self.record(**fields)},
            "staging.example", self.NOW,
        )

    def test_an_absent_record_is_not_drift(self):
        findings = drift.security_findings({"target": "staging.example"}, "staging.example", self.NOW)
        self.assertEqual(findings, [])

    def test_a_record_that_is_not_present_is_not_drift(self):
        snapshot = {"target": "staging.example", "security": {"present": False}}
        self.assertEqual(drift.security_findings(snapshot, "staging.example", self.NOW), [])

    def test_a_failed_run_is_a_finding_naming_the_error(self):
        findings = self.findings(
            result="failed", error="ghsa: 403 rate limited",
            last_success="2026-11-10T09:00:00+00:00",
        )
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertIn("403", findings[0]["detail"])

    def test_a_failed_scheduled_run_is_reported_beside_an_older_success(self):
        findings = self.findings(
            result="ok", last_success="2026-11-10T09:00:00+00:00",
            scheduled={"last_attempt": "2026-11-11T02:00:00+00:00", "last_result": "failed"},
        )
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertIn("scheduled", findings[0]["detail"])

    def test_a_success_older_than_the_cycle_is_stale(self):
        findings = self.findings(result="ok", last_success="2026-11-01T09:00:00+00:00")
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertIn("old", findings[0]["detail"])

    def test_a_fresh_success_is_clean(self):
        self.assertEqual(self.findings(result="ok", last_success="2026-11-10T09:00:00+00:00"), [])

    def test_a_record_without_a_success_is_reported(self):
        findings = self.findings(result="ok")
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertIn("no success", findings[0]["detail"])

    def test_an_unreadable_timestamp_is_reported_rather_than_ignored(self):
        findings = self.findings(result="ok", last_success="yesterday")
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertIn("unreadable", findings[0]["detail"])


class ImagewatchRecord(unittest.TestCase):
    """The imagewatch record drift owns: a record that exists and is bad.

    Absence is the heartbeat's job; these tests pin that boundary so a staged
    rollout does not report targets as drifted for a scan they do not run yet.
    """

    NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)

    def record(self, **fields):
        return {"present": True, **fields}

    def findings(self, **fields):
        return drift.imagewatch_findings(
            {"target": "staging.example", "imagewatch": self.record(**fields)},
            "staging.example", self.NOW,
        )

    def test_an_absent_record_is_not_drift(self):
        findings = drift.imagewatch_findings({"target": "staging.example"}, "staging.example", self.NOW)
        self.assertEqual(findings, [])

    def test_a_record_that_is_not_present_is_not_drift(self):
        snapshot = {"target": "staging.example", "imagewatch": {"present": False}}
        self.assertEqual(drift.imagewatch_findings(snapshot, "staging.example", self.NOW), [])

    def test_a_failed_run_is_a_finding_naming_the_error(self):
        findings = self.findings(
            result="failed", error="scan of x: exit 4",
            last_success="2026-11-10T09:00:00+00:00",
        )
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertEqual([f["subject"] for f in findings], ["imagewatch-run"])
        self.assertIn("exit 4", findings[0]["detail"])

    def test_a_success_older_than_the_cycle_is_stale(self):
        findings = self.findings(result="ok", last_success="2026-11-01T09:00:00+00:00")
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertIn("old", findings[0]["detail"])

    def test_a_fresh_success_is_clean(self):
        self.assertEqual(self.findings(result="ok", last_success="2026-11-10T09:00:00+00:00"), [])

    def test_a_record_without_a_success_is_reported(self):
        findings = self.findings(result="ok")
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertIn("no success", findings[0]["detail"])

    def test_an_unreadable_timestamp_is_reported_rather_than_ignored(self):
        findings = self.findings(result="ok", last_success="yesterday")
        self.assertEqual([f["category"] for f in findings], ["security"])
        self.assertIn("unreadable", findings[0]["detail"])


class MirrorRecord(unittest.TestCase):
    """The second copy's record: the same boundary as the security watch's.

    A mirror that has never run has no record, and reporting that would make every
    target drifted before its rollout reached it.
    """

    NOW = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)

    def record(self, **fields):
        return {"present": True, **fields}

    def findings(self, **fields):
        return drift.mirror_findings(
            {"target": "staging.example", "git_mirror": self.record(**fields)},
            "staging.example", self.NOW,
        )

    def test_an_absent_record_is_not_drift(self):
        self.assertEqual(drift.mirror_findings({"target": "staging.example"}, "staging.example", self.NOW), [])

    def test_a_record_that_is_not_present_is_not_drift(self):
        snapshot = {"target": "staging.example", "git_mirror": {"present": False}}
        self.assertEqual(drift.mirror_findings(snapshot, "staging.example", self.NOW), [])

    def test_a_failed_run_is_a_stale_finding_naming_the_error(self):
        findings = self.findings(
            result="failed", error="dzc-harvest: exit 128",
            last_success="2026-11-13T04:30:00+00:00",
        )
        self.assertEqual([f["category"] for f in findings], ["stale"])
        self.assertIn("exit 128", findings[0]["detail"])

    def test_a_failed_scheduled_run_is_reported_beside_an_older_success(self):
        findings = self.findings(
            result="ok", last_success="2026-11-13T04:30:00+00:00",
            scheduled={"last_attempt": "2026-11-13T04:30:00+00:00", "last_result": "failed"},
        )
        self.assertEqual([f["category"] for f in findings], ["stale"])
        self.assertIn("scheduled", findings[0]["detail"])

    def test_a_success_older_than_the_limit_is_stale(self):
        # 37 h: one missed daily window plus slack, and just past it.
        findings = self.findings(result="ok", last_success="2026-11-11T23:00:00+00:00")
        self.assertEqual([f["category"] for f in findings], ["stale"])
        self.assertIn("36 h", findings[0]["detail"])

    def test_exactly_at_the_limit_is_not_yet_stale(self):
        """The rule is `older than`, so the boundary itself is clean — a check that
        fires a minute early trains its reader to ignore it."""
        self.assertEqual(self.findings(result="ok", last_success="2026-11-12T00:00:00+00:00"), [])

    def test_a_fresh_success_is_clean(self):
        self.assertEqual(self.findings(result="ok", last_success="2026-11-13T04:30:00+00:00"), [])

    def test_a_run_that_was_just_now_is_clean(self):
        self.assertEqual(self.findings(result="ok", last_success="2026-11-13T11:00:00+00:00"), [])

    def test_a_record_without_a_success_is_reported(self):
        findings = self.findings(result="ok")
        self.assertEqual([f["category"] for f in findings], ["stale"])
        self.assertIn("no success", findings[0]["detail"])

    def test_an_unreadable_timestamp_is_reported_rather_than_ignored(self):
        findings = self.findings(result="ok", last_success="yesterday")
        self.assertEqual([f["category"] for f in findings], ["stale"])
        self.assertIn("unreadable", findings[0]["detail"])
