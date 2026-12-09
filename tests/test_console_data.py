"""Console projection tests: one state per case, and nothing lying about its age.

The projection is pure, so every case here is a dict in and a dict out — no
fixtures on disk, no clock, no network. The last two tests read the committed
snapshots to prove the module runs against the real declaration, not only against
the small ones below.
"""

import json
import pathlib
import unittest
from datetime import datetime, timedelta, timezone

import console_data as console
import drift
import surface

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
STAMP = lambda hours=1: (NOW - timedelta(hours=hours)).isoformat(timespec="seconds")  # noqa: E731

TARGETS = {
    "alpha.example": {
        "risk": "internal",
        "role": "a target that does one thing",
        "provider": "cloud-a",
        "os": "debian-13",
        "arch": "x86_64",
        "resources": "2 vCPU / 4 GB",
        "address": "203.0.113.10",
    },
    "beta.example": {
        "risk": "customer",
        "role": "the paying customer",
        "provider": "cloud-a",
        "os": "debian-13",
        "arch": "x86_64",
        "resources": "4 vCPU / 7 GB",
        "address": "203.0.113.11",
    },
}

ROUTES = [
    {"host": "a.example", "target": "alpha.example", "deployment": "app",
     "upstream": {"kind": "port", "value": 8080}},
    {"host": "b.example", "target": "beta.example", "deployment": "site",
     "upstream": {"kind": "port", "value": 4321}},
]

DEPLOYMENTS = {
    "app": {"target": "alpha.example", "shape": "process", "exposure": "public",
            "supervision": "systemd", "unit": "app.service"},
    "site": {"target": "beta.example", "shape": "process", "exposure": "public",
             "supervision": "systemd", "unit": "site.service"},
}

DATA = {"app": {"persists_state": True, "paths": ["/srv/app"]},
        "site": {"persists_state": False, "paths": []}}

BACKUP = {"app": {"captures": [{"path": "/srv/app", "kind": "files"}]}}


def snapshot(**overrides):
    base = {
        "target": "alpha.example",
        "collected_at": STAMP(1),
        "served_hosts": ["a.example"],
        "listeners": [{"address": "0.0.0.0", "port": 22, "protocol": "tcp"}],
        "firewall": {
            "backend": "ufw", "readable": True, "active": True,
            "default_incoming": "deny (incoming)",
            "default_incoming_policy": "deny",
            "incoming_allow": [{"protocol": "tcp", "port": 22},
                               {"protocol": "tcp", "port": 80},
                               {"protocol": "tcp", "port": 443}],
            "rules": 3,
        },
        "backup": {"present": True, "last_attempt": STAMP(1), "last_success": STAMP(1),
                   "result": "ok", "bytes_added": 1024,
                   "scheduled": {"last_pass": STAMP(1), "last_result": "ok"},
                   "check": {"last_pass": STAMP(1), "last_result": "ok"},
                   "drill": {"last_pass": STAMP(1), "last_result": "ok"}},
        "units": {"app.service": "active"},
        "env_files": {},
        "reboot_required": False,
        "upgradable": [],
        "disk_used_percent": 20,
        "kernel": "6.12.0",
        "os": "Debian GNU/Linux 13 (trixie)",
    }
    base.update(overrides)
    return base


def gatus_entry(name, group, results):
    return {"name": name, "group": group, "key": f"{group}_{name}", "results": results}


def result(success, hours_ago):
    return {"duration": 1, "success": success, "timestamp": STAMP(hours_ago).replace("+00:00", "Z")}


class BackupStateTest(unittest.TestCase):
    def test_a_recent_capture_is_ok(self):
        # Ages are judged at the observation, so this fixture's capture lands at 0:
        # the snapshot was collected an hour ago and the capture was in it.
        state = console.backup_state(snapshot(), NOW)
        self.assertEqual(state["state"], "ok")
        self.assertEqual(state["age_seconds"], 0)

    def test_an_old_observation_of_a_healthy_box_is_not_silent(self):
        """The observed defect: 84 h of evidence age read as a broken backup."""
        old = snapshot(collected_at=STAMP(84),
                       backup={"present": True, "last_success": STAMP(86), "result": "ok",
                               "scheduled": {"last_pass": STAMP(86), "last_result": "ok"}})
        state = console.backup_state(old, NOW)
        self.assertEqual(state["state"], "ok")
        self.assertEqual(state["scheduled_state"], "ok")
        # Two hours before collection, not 86 hours before now.
        self.assertEqual(state["age_seconds"], 2 * 3600)

    def test_a_missed_window_is_silent(self):
        stale = snapshot(backup={"present": True, "last_success": STAMP(40), "result": "ok"})
        state = console.backup_state(stale, NOW)
        self.assertEqual(state["state"], "silent")
        self.assertEqual(state["limit_hours"], drift.DEFAULT_MAX_BACKUP_AGE_HOURS)

    def test_no_record_at_all_is_unrecorded_not_ok(self):
        state = console.backup_state(snapshot(backup=None), NOW)
        self.assertEqual(state["state"], "unrecorded")

    def test_a_broken_schedule_is_reported_separately_from_a_manual_capture(self):
        mixed = snapshot(backup={"present": True, "last_success": STAMP(1), "result": "ok",
                                 "scheduled": {"last_pass": STAMP(48), "last_result": "failed"}})
        state = console.backup_state(mixed, NOW)
        # The manual capture is fine and the timer is not: two facts, both shown.
        self.assertEqual(state["state"], "ok")
        self.assertEqual(state["scheduled_state"], "silent")
        self.assertEqual(state["scheduled_age_seconds"], 47 * 3600)

    def test_a_next_window_is_derived_from_the_declared_heartbeat(self):
        state = console.backup_state(snapshot(), NOW)
        self.assertEqual(state["heartbeat_hours"], 26)

    def test_the_durable_copy_holder_is_judged_by_its_copy(self):
        """The holder captures nothing by design: its health is the copy's."""
        holder = surface.durable_copy_target()
        fresh = snapshot(target=holder, collected_at=STAMP(0), backup={
            "present": True,
            "second_copy": {"last_result": "ok", "last_pass": STAMP(2), "snapshots": 60},
        })
        state = console.backup_state(fresh, NOW)
        self.assertTrue(state["durable_copy"])
        self.assertEqual(state["state"], "ok")
        self.assertEqual(state["age_seconds"], 2 * 3600)
        self.assertEqual(state["limit_hours"], drift.DEFAULT_MAX_SECOND_COPY_AGE_HOURS)
        self.assertEqual(state["second_copy"]["snapshots"], 60)

        stale = snapshot(target=holder, collected_at=STAMP(0), backup={
            "present": True,
            "second_copy": {"last_result": "ok", "last_pass": STAMP(24 * 9), "snapshots": 60},
        })
        self.assertEqual(console.backup_state(stale, NOW)["state"], "silent")

    def test_the_limit_is_drifts_limit(self):
        for limit in (1, 12, 36):
            with self.subTest(limit=limit):
                captured = console.backup_state(snapshot(), NOW)["limit_hours"]
                self.assertEqual(captured, drift.DEFAULT_MAX_BACKUP_AGE_HOURS)


class HealthTest(unittest.TestCase):
    def test_a_clean_target_is_ok(self):
        judgement = console.health(findings=[], snapshot=snapshot(), now=NOW)
        self.assertEqual(judgement["state"], console.OK)

    def test_an_exposed_listener_outranks_a_healthy_backup(self):
        findings = [{"category": "exposed", "target": "alpha.example",
                     "detail": "udp 0.0.0.0:68 listens outside loopback"}]
        judgement = console.health(findings=findings, snapshot=snapshot(), now=NOW)
        self.assertEqual(judgement["state"], console.CONTRADICTED)
        self.assertIn("68", judgement["reasons"][0]["detail"])

    def test_an_unrendered_capture_is_contradicted(self):
        # A capture declared and never rendered is not a capture: the target was
        # never given it, so a healthy record elsewhere does not make the target
        # healthy. Same contradiction as `unbacked`, one step further along.
        detail = ("declares a quiesced capture of /srv/tools/books-rag/data/rag_storage "
                  "but the rendered scope does not contain it (a stack's state, declared "
                  "in surface.FLEET_CAPTURES); the runner was never told to capture it")
        findings = [{"category": "unrendered", "target": "alpha.example", "detail": detail}]
        judgement = console.health(findings=findings, snapshot=snapshot(), now=NOW)
        self.assertEqual(judgement["state"], console.CONTRADICTED)
        self.assertEqual(judgement["reasons"][0]["category"], "unrendered")
        self.assertIn(detail, [reason["detail"] for reason in judgement["reasons"]])

    def test_a_missed_capture_is_silent(self):
        findings = [{"category": "stale", "target": "alpha.example",
                     "detail": "last backup success is 40 h old (limit 36 h)"}]
        judgement = console.health(findings=findings, snapshot=snapshot(), now=NOW)
        self.assertEqual(judgement["state"], console.SILENT)

    def test_an_absent_heartbeat_is_silent(self):
        pushes = [{"name": "backup", "target": "alpha.example", "state": "absent",
                   "age": None, "age_seconds": None}]
        judgement = console.health(findings=[], snapshot=snapshot(), pushes=pushes, now=NOW)
        self.assertEqual(judgement["state"], console.SILENT)
        self.assertIn("has ever arrived", judgement["reasons"][0]["detail"])

    def test_pending_work_alone_is_degraded(self):
        judgement = console.health(findings=[], snapshot=snapshot(reboot_required=True,
                                                                 upgradable=["tzdata"]),
                                  now=NOW)
        self.assertEqual(judgement["state"], console.DEGRADED)
        categories = {reason["category"] for reason in judgement["reasons"]}
        self.assertEqual(categories, {"reboot", "upgrades"})

    def test_no_observation_is_silent_not_ok(self):
        judgement = console.health(findings=[], snapshot=None, now=NOW)
        self.assertEqual(judgement["state"], console.SILENT)

    def test_precedence_is_contradicted_over_silent_over_degraded(self):
        findings = [{"category": "missing", "target": "alpha.example", "detail": "unit dead"},
                    {"category": "stale", "target": "alpha.example", "detail": "old snapshot"}]
        judgement = console.health(findings=findings,
                                  snapshot=snapshot(reboot_required=True), now=NOW)
        self.assertEqual(judgement["state"], console.CONTRADICTED)


class StatusTest(unittest.TestCase):
    def test_a_never_seen_push_endpoint_is_absent_not_dropped(self):
        statuses = console.from_gatus([], routes=ROUTES, targets=TARGETS, now=NOW)
        self.assertEqual(len(statuses["pushes"]), 6)  # three per target, all absent
        self.assertTrue(all(entry["state"] == "absent" for entry in statuses["pushes"]))
        self.assertTrue(all(entry["state"] == "absent" for entry in statuses["routes"]))

    def test_a_push_inside_its_heartbeat_is_ok_and_past_it_is_stale(self):
        endpoints = [
            gatus_entry("backup", "alpha-example", [result(True, 1)]),
            gatus_entry("host", "beta-example", [result(True, 5)]),  # 3 h heartbeat
        ]
        statuses = console.from_gatus(endpoints, routes=ROUTES, targets=TARGETS, now=NOW)
        by_target = {(entry["target"], entry["name"]): entry for entry in statuses["pushes"]}
        self.assertEqual(by_target[("alpha.example", "backup")]["state"], "ok")
        self.assertEqual(by_target[("beta.example", "host")]["state"], "stale")

    def test_a_failed_probe_is_failed_and_names_the_host(self):
        endpoints = [gatus_entry("a.example", "alpha-example", [result(False, 0)])]
        statuses = console.from_gatus(endpoints, routes=ROUTES, targets=TARGETS, now=NOW)
        route = next(entry for entry in statuses["routes"] if entry["name"] == "a.example")
        self.assertEqual(route["state"], "failed")


class FreshnessTest(unittest.TestCase):
    def test_a_two_day_old_snapshot_is_stale_and_says_so(self):
        fresh = console.freshness(snapshots={"alpha.example": snapshot()},
                                  statuses={"fetched_at": STAMP(0)}, now=NOW)
        self.assertFalse(fresh["stale"])

        old = console.freshness(snapshots={"alpha.example": snapshot(collected_at=STAMP(48))},
                                statuses={"fetched_at": STAMP(0)}, now=NOW)
        self.assertTrue(old["stale"])
        self.assertTrue(old["sources"]["snapshots"]["targets"]["alpha.example"]["stale"])
        self.assertGreaterEqual(
            old["sources"]["snapshots"]["targets"]["alpha.example"]["age_seconds"], 48 * 3600)

    def test_an_unreadable_source_is_reported_not_omitted(self):
        payload = console.freshness(snapshots={"alpha.example": snapshot()},
                                    statuses=None, statuses_error="ssh: connect timed out",
                                    now=NOW)
        statuses = payload["sources"]["statuses"]
        self.assertEqual(statuses["state"], "unreadable")
        self.assertIn("timed out", statuses["error"])
        self.assertTrue(payload["stale"])

    def test_a_missing_snapshot_is_stale(self):
        payload = console.freshness(snapshots={"alpha.example": None},
                                    statuses={"fetched_at": STAMP(0)}, now=NOW)
        self.assertTrue(payload["sources"]["snapshots"]["targets"]["alpha.example"]["stale"])


class TopologyTest(unittest.TestCase):
    def test_edges_are_derived_and_repeatable(self):
        first = console.edges(targets=TARGETS, routes=ROUTES, backup=BACKUP,
                              deployments=DEPLOYMENTS)
        second = console.edges(targets=TARGETS, routes=ROUTES, backup=BACKUP,
                               deployments=DEPLOYMENTS)
        self.assertEqual(first, second)
        kinds = {(edge["from"], edge["to"], edge["kind"]) for edge in first}
        self.assertIn((console.INTERNET, "alpha.example", "routes"), kinds)
        self.assertIn(("alpha.example", console.REPOSITORY, "capture"), kinds)

    def test_every_node_carries_the_same_keys(self):
        nodes = console.nodes(targets=TARGETS, routes=ROUTES, deployments=DEPLOYMENTS,
                              data=DATA, backup=BACKUP, snapshots={}, now=NOW)
        shapes = {frozenset(node) for node in nodes}
        self.assertEqual(len(shapes), 1, "the interface should not narrow a union of node shapes")

    def test_an_external_endpoint_carries_no_health(self):
        nodes = console.nodes(targets=TARGETS, routes=ROUTES, deployments=DEPLOYMENTS,
                              data=DATA, backup=BACKUP, snapshots={}, now=NOW)
        for node in nodes:
            if node["external"]:
                self.assertIsNone(node["health"], f"{node['target']} claims a measurement")
                self.assertFalse(node["measured"])

    def test_hostnames_are_not_nodes(self):
        nodes = console.nodes(targets=TARGETS, routes=ROUTES, deployments=DEPLOYMENTS,
                              data=DATA, backup=BACKUP, snapshots={}, now=NOW)
        names = {node["target"] for node in nodes}
        self.assertEqual(names, {"alpha.example", "beta.example",
                                 console.INTERNET, console.REPOSITORY})


class DetailTest(unittest.TestCase):
    def test_a_dead_unit_is_shown_beside_its_declaration(self):
        observed = snapshot(units={"app.service": "inactive"})
        detail = console.detail("alpha.example", targets=TARGETS, routes=ROUTES,
                                deployments=DEPLOYMENTS, data=DATA, backup=BACKUP,
                                snapshots={"alpha.example": observed}, now=NOW)
        app = next(entry for entry in detail["deployments"] if entry["name"] == "app")
        self.assertEqual(app["unit"], "app.service")
        self.assertEqual(app["observed_state"], "inactive")
        self.assertEqual(app["state"], "kept")

    def test_a_secret_file_shows_the_mode_it_was_declared_with_and_observed(self):
        detail = console.detail(
            "alpha.example", targets=TARGETS, routes=ROUTES, deployments=DEPLOYMENTS,
            data=DATA, backup=BACKUP,
            snapshots={"alpha.example": snapshot(env_files={"/etc/app/app.env": "644"})},
            host_env_files={"alpha.example": [{"service": "app", "path": "/etc/app/app.env",
                                               "mode": "400"}]},
            env_files={}, fleet_captures=[], now=NOW)
        secret = detail["secrets"][0]
        self.assertEqual(secret["mode"], "400")
        self.assertEqual(secret["observed_mode"], "644")

    def test_a_details_health_is_the_same_word_the_fleet_payload_uses(self):
        observed = snapshot(listeners=[{"address": "0.0.0.0", "port": 68,
                                        "protocol": "udp"}])
        findings = {"alpha.example": [{"category": "exposed", "target": "alpha.example",
                                      "detail": "udp 0.0.0.0:68 listens outside loopback"}]}
        detail = console.detail("alpha.example", targets=TARGETS, routes=ROUTES,
                                deployments=DEPLOYMENTS, data=DATA, backup=BACKUP,
                                snapshots={"alpha.example": observed},
                                findings=findings, now=NOW)
        node = next(n for n in console.nodes(targets=TARGETS, routes=ROUTES,
                                            deployments=DEPLOYMENTS, data=DATA,
                                            backup=BACKUP,
                                            snapshots={"alpha.example": observed},
                                            findings=findings, now=NOW)
                    if n["target"] == "alpha.example")
        self.assertEqual(detail["health"], node["health"])
        self.assertEqual(detail["reasons"], node["reasons"])
        self.assertEqual(detail["health"], console.CONTRADICTED)

    def test_an_unknown_target_is_refused(self):
        with self.assertRaises(KeyError):
            console.detail("nope", targets=TARGETS, routes=ROUTES, deployments=DEPLOYMENTS)


class RealDeclarationTest(unittest.TestCase):
    """The same code against the committed declaration and snapshots."""

    SNAPSHOT_DIR = pathlib.Path(__file__).resolve().parent.parent / "snapshots"

    def snapshots(self):
        found = {}
        for path in sorted(self.SNAPSHOT_DIR.glob("*.json")):
            loaded = json.loads(path.read_text())
            found[loaded["target"]] = loaded
        self.assertTrue(found, "no committed snapshots to project")
        return found

    def test_the_payload_says_whether_the_declaration_is_sound(self):
        from unittest import mock

        import surface

        payload = console.payload(snapshots=self.snapshots(), now=NOW)
        self.assertTrue(payload["declaration"]["valid"])

        with mock.patch.object(surface, "validate",
                               side_effect=surface.InventoryError("two routes claim h")):
            broken = console.payload(snapshots=self.snapshots(), now=NOW)
        self.assertFalse(broken["declaration"]["valid"])
        self.assertIn("two routes claim", broken["declaration"]["error"])

    def test_the_payload_describes_every_declared_target(self):
        import surface

        payload = console.payload(snapshots=self.snapshots(), now=NOW)
        targets = {node["target"] for node in payload["nodes"] if not node["external"]}
        self.assertEqual(targets, set(surface.TARGETS))
        self.assertEqual(payload["schema_version"], console.SCHEMA_VERSION)
        self.assertIn("sources", payload["freshness"])

    def test_the_console_agrees_with_drift_about_every_finding(self):

        snapshots = self.snapshots()
        # The committed scope is correct, so this snapshot produces no
        # `unrendered` findings on its own; an empty scope is planted so the walk
        # below actually exercises the category and marks that target contradicted.
        snapshots["home.example"]["rendered_scope"] = {
            "read": True, "error": None,
            "path": "/etc/fleet-backup/scope.json", "captures": [], "archives": [],
        }
        payload = console.payload(snapshots=snapshots, now=NOW)
        unrendered = set()
        for node in payload["nodes"]:
            if node["external"]:
                continue
            expected = drift.compare(snapshots[node["target"]], now=NOW)
            self.assertEqual(node["findings"]["total"], len(expected))
            categories = {finding["category"] for finding in expected}
            unrendered |= categories & {"unrendered"}
            if categories & console.CONTRADICTING_CATEGORIES:
                self.assertEqual(node["health"], console.CONTRADICTED)
            elif "stale" in categories:
                self.assertEqual(node["health"], console.SILENT)
        self.assertTrue(unrendered, "the planted scope produced no unrendered finding")
        node = next(n for n in payload["nodes"] if n["target"] == "home.example")
        self.assertEqual(node["health"], console.CONTRADICTED)


class FeedTest(unittest.TestCase):
    """The feed: a window, a filter, a bound, and coverage that says what it covers."""

    def events(self):
        return [
            {"kind": "drift.appeared", "at": STAMP(3), "target": "alpha.example",
             "subject": "snapshot", "detail": "snapshot is 9 days old (limit 7)",
             "resolution": "refresh the source: observe.py <target>, or run the job the record names",
             "source": None},
            {"kind": "check.failed", "at": STAMP(1), "target": "beta.example",
             "subject": "b.example", "detail": "probe b.example failed",
             "resolution": None, "source": "gatus"},
            {"kind": "task.finished", "at": STAMP(2), "target": None, "subject": "t1",
             "detail": "done", "resolution": None, "source": "tasks"},
        ]

    def coverage(self):
        return {"since": STAMP(72), "last_refresh": STAMP(0), "refreshes": 12,
                "covers_seconds": 72 * 3600, "retention_days": 90, "partial": []}

    def test_the_feed_filters_by_target_and_kind(self):
        only_alpha = console.events_payload(self.events(), self.coverage(),
                                            target="alpha.example")
        self.assertEqual([e["kind"] for e in only_alpha["events"]], ["drift.appeared"])
        only_check = console.events_payload(self.events(), self.coverage(),
                                            kind="check.failed")
        self.assertEqual([e["target"] for e in only_check["events"]], ["beta.example"])

    def test_the_feed_is_newest_first_and_honours_a_limit(self):
        payload = console.events_payload(self.events(), self.coverage(), limit=2)
        self.assertEqual([e["source"] for e in payload["events"]], ["gatus", "tasks"])
        self.assertEqual(
            console.events_payload(self.events(), self.coverage(), limit=0)["events"], [])

    def test_a_window_selects_the_events_inside_it(self):
        since = console.events_payload(self.events(), self.coverage(), since=STAMP(1.5))
        self.assertEqual([e["kind"] for e in since["events"]], ["check.failed"])
        until = console.events_payload(self.events(), self.coverage(), until=STAMP(2.5))
        self.assertEqual([e["kind"] for e in until["events"]], ["drift.appeared"])

    def test_an_event_carries_its_resolution_only_when_it_has_one(self):
        payload = console.events_payload(self.events(), self.coverage())
        drifted = next(e for e in payload["events"] if e["kind"] == "drift.appeared")
        checked = next(e for e in payload["events"] if e["kind"] == "check.failed")
        self.assertIn("resolution", drifted)
        self.assertNotIn("resolution", checked)
        # `computed` is derived from the source, because the store keeps no column.
        self.assertTrue(drifted["computed"])
        self.assertFalse(checked["computed"])

    def test_a_task_event_names_its_run_and_a_computed_one_does_not(self):
        # `subject` cannot say which: a mirrored task event stores its task id there,
        # a computed transition stores the finding's subject. `run` is the one key a
        # reader may group rows by.
        payload = console.events_payload(self.events(), self.coverage())
        mirrored = next(e for e in payload["events"] if e["kind"] == "task.finished")
        computed = next(e for e in payload["events"] if e["kind"] == "drift.appeared")
        self.assertEqual(mirrored["run"], "t1")
        self.assertNotIn("run", computed)
        self.assertEqual(computed["subject"], "snapshot")

    def test_an_empty_feed_beside_a_fresh_refresh_differs_from_a_stale_one(self):
        fresh = console.events_payload([], {**self.coverage(), "last_refresh": STAMP(0)})
        stale = console.events_payload([], {**self.coverage(), "last_refresh": STAMP(1)})
        self.assertEqual(fresh["events"], [])
        self.assertNotEqual(fresh["coverage"]["last_refresh"],
                            stale["coverage"]["last_refresh"])


class ScheduleTest(unittest.TestCase):
    """The schedule reads drift's limits, and lists a job only where one is reported."""

    def test_a_job_past_its_limit_is_overdue_and_one_inside_it_is_not(self):
        captured = snapshot(backup={
            "present": True, "result": "ok",
            "last_attempt": STAMP(40), "last_success": STAMP(40),
            "scheduled": {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)},
            "check": {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)},
        })
        by_name = {job["name"]: job for job in
                   console.schedule_payload({"alpha.example": captured})}

        self.assertTrue(by_name["capture"]["overdue"])
        self.assertEqual(by_name["capture"]["threshold_seconds"],
                         drift.DEFAULT_MAX_BACKUP_AGE_HOURS * 3600)
        self.assertFalse(by_name["scheduled-capture"]["overdue"])
        self.assertFalse(by_name["repository-check"]["overdue"])
        self.assertEqual(by_name["repository-check"]["threshold_seconds"],
                         drift.DEFAULT_MAX_CHECK_AGE_DAYS * 86400)

    def test_a_job_is_listed_only_where_a_snapshot_reports_it(self):
        # A present block with its timer and check: the jobs drift would judge, and no
        # others — no drill, no mirror, no security, no git mirror is reported here.
        reported = snapshot(backup={
            "present": True, "result": "ok", "last_attempt": STAMP(1), "last_success": STAMP(1),
            "scheduled": {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)},
            "check": {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)}})
        self.assertEqual([job["name"] for job in
                          console.schedule_payload({"alpha.example": reported})],
                         ["capture", "scheduled-capture", "repository-check"])

    def test_an_absent_backup_record_is_only_the_capture_job(self):
        # `backup_findings` reports "no backup status on this target" and returns, so
        # the target gets the capture job and nothing else about it is judged.
        for absent in ({"present": False}, None):
            with self.subTest(backup=absent):
                document = snapshot()
                if absent is None:
                    document.pop("backup")
                else:
                    document["backup"] = absent
                jobs = console.schedule_payload({"alpha.example": document})
                self.assertEqual([job["name"] for job in jobs], ["capture"])
                self.assertTrue(jobs[0]["overdue"])
                self.assertIsNone(jobs[0]["last_success"])

    def test_an_absent_check_is_a_repository_check_job(self):
        # `_check_findings` reports "no repository check has ever recorded a pass" on
        # `not check`, so the job exists and reads overdue with no success.
        target = snapshot(backup={"present": True, "result": "ok",
                                  "last_attempt": STAMP(1), "last_success": STAMP(1)})
        job = next(job for job in console.schedule_payload({"alpha.example": target})
                   if job["name"] == "repository-check")
        self.assertTrue(job["overdue"])
        self.assertIsNone(job["last_success"])

    def test_an_absent_scheduled_record_is_not_a_job_where_drift_is_silent(self):
        # `_scheduled_findings` opens with `if not scheduled: return []` — "only targets
        # that carry the `scheduled` sub-object are checked" — so an absent or empty one
        # is not a job, and the schedule does not call late what drift does not.
        target = snapshot(backup={"present": True, "result": "ok",
                                  "last_attempt": STAMP(1), "last_success": STAMP(1)})
        self.assertNotIn("scheduled-capture",
                         [job["name"] for job in
                          console.schedule_payload({"alpha.example": target})])

    def test_a_scheduled_record_present_without_a_pass_is_overdue(self):
        target = snapshot(backup={
            "present": True, "result": "ok", "last_attempt": STAMP(1), "last_success": STAMP(1),
            "scheduled": {"last_attempt": STAMP(1), "last_result": "running"}})
        job = next(job for job in console.schedule_payload({"alpha.example": target})
                   if job["name"] == "scheduled-capture")
        self.assertTrue(job["overdue"])

    def test_an_absent_drill_is_out_of_scope_not_overdue(self):
        # `_drill_findings`: "the drill restores the customer's database, so a target
        # without one is not late" — absence is silence, so there is no job.
        target = snapshot(backup={"present": True, "result": "ok",
                                  "last_attempt": STAMP(1), "last_success": STAMP(1)})
        self.assertNotIn("restore-drill",
                         [job["name"] for job in
                          console.schedule_payload({"alpha.example": target})])

    def test_an_absent_mirror_record_on_the_mirror_target_is_still_a_job(self):
        # On the one target that declares a mirror, `_mirror_findings` reports "the
        # mirror has never recorded a refresh" on `not mirror`, so the job exists.
        mirror = "mirror.example"
        target = snapshot(target=mirror, backup={"present": True, "result": "ok",
                                                 "last_attempt": STAMP(1), "last_success": STAMP(1)})
        job = next(job for job in
                   console.schedule_payload({mirror: target}, mirror_target=mirror)
                   if job["name"] == "backup-mirror")
        self.assertTrue(job["overdue"])

    def test_the_mirror_is_read_only_on_the_target_that_declares_it(self):
        block = {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)}
        record = {"present": True, "result": "ok", "last_attempt": STAMP(1),
                  "last_success": STAMP(1), "mirror": block}

        elsewhere = console.schedule_payload({"alpha.example": snapshot(backup=record)})
        self.assertNotIn("backup-mirror", [job["name"] for job in elsewhere])

        mirror = surface.mirror_target()
        on_mirror = console.schedule_payload(
            {mirror: snapshot(target=mirror, backup=record)})
        self.assertIn("backup-mirror", [job["name"] for job in on_mirror])

    def test_an_age_past_its_limit_is_judged_at_the_observation(self):
        # The record is 39 h old at collection, and the snapshot is 40 h old now: the
        # age is the one drift would compute, not one that grew while nobody looked.
        captured = snapshot(collected_at=STAMP(40), backup={
            "present": True, "result": "ok", "last_attempt": STAMP(78), "last_success": STAMP(78)})
        job = console.schedule_payload({"alpha.example": captured})[0]
        self.assertEqual(job["age_seconds"], 38 * 3600)
        self.assertTrue(job["overdue"])

    def test_a_present_false_git_mirror_is_not_a_job_on_that_target(self):
        off = snapshot(git_mirror={"present": False})
        self.assertNotIn("git-mirror", [job["name"] for job in
                                        console.schedule_payload({"alpha.example": off})])

        on = snapshot(git_mirror={"present": True, "result": "ok",
                                  "last_attempt": STAMP(1), "last_success": STAMP(1)})
        self.assertIn("git-mirror", [job["name"] for job in
                                     console.schedule_payload({"alpha.example": on})])

    def test_a_present_false_security_watch_is_not_a_job_on_that_target(self):
        off = snapshot(security={"present": False})
        self.assertNotIn("security", [job["name"] for job in
                                      console.schedule_payload({"alpha.example": off})])

        on = snapshot(security={"present": True, "result": "ok",
                                "last_attempt": STAMP(1), "last_success": STAMP(1)})
        self.assertIn("security", [job["name"] for job in
                                   console.schedule_payload({"alpha.example": on})])

    def test_the_durable_copy_holder_captures_nothing_and_keeps_only_its_copy(self):
        holder = "holder.example"
        full = snapshot(target=holder, backup={
            "present": True, "result": "ok",
            "last_attempt": STAMP(1), "last_success": STAMP(1),
            "scheduled": {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)},
            "check": {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)},
            "drill": {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)}})
        jobs = console.schedule_payload({holder: full}, durable_copy_target=holder)

        self.assertEqual([job["name"] for job in jobs], ["second-copy"])

    def test_the_holders_copy_job_is_produced_even_when_the_record_is_absent(self):
        holder = "holder.example"
        absent = snapshot(target=holder, backup={"present": True})
        jobs = console.schedule_payload({holder: absent}, durable_copy_target=holder)

        self.assertEqual([job["name"] for job in jobs], ["second-copy"])
        self.assertIsNone(jobs[0]["last_success"])
        self.assertTrue(jobs[0]["overdue"])  # an absent copy record is a copy that never ran

        fresh = console.schedule_payload(
            {holder: snapshot(target=holder, backup={
                "present": True,
                "second_copy": {"last_attempt": STAMP(1), "last_result": "ok",
                                "last_pass": STAMP(1)}})},
            durable_copy_target=holder)
        self.assertEqual([job["name"] for job in fresh], ["second-copy"])
        self.assertFalse(fresh[0]["overdue"])

    def test_a_record_that_exists_and_is_late_is_still_overdue(self):
        late = snapshot(backup={"present": True, "result": "ok",
                                "last_attempt": STAMP(40), "last_success": STAMP(40)})
        job = next(job for job in console.schedule_payload({"alpha.example": late})
                   if job["name"] == "capture")
        self.assertTrue(job["overdue"])
        self.assertEqual(job["age_seconds"], 39 * 3600)


class FleetFeedSummaryTest(unittest.TestCase):
    def test_the_fleet_payload_carries_coverage_and_the_overdue_count_not_the_feed(self):
        coverage = {"since": STAMP(72), "last_refresh": STAMP(0), "refreshes": 5,
                    "covers_seconds": 72 * 3600, "retention_days": 90,
                    "partial": ["statuses"]}
        overdue = snapshot(backup={
            "present": True, "result": "ok", "last_attempt": STAMP(40), "last_success": STAMP(40),
            "check": {"last_attempt": STAMP(1), "last_result": "ok", "last_pass": STAMP(1)}})

        payload = console.payload(snapshots={"alpha.example": overdue},
                                  coverage=coverage, now=NOW)

        self.assertEqual(payload["schema_version"], console.SCHEMA_VERSION)
        self.assertEqual(payload["feed"]["coverage"], coverage)
        self.assertEqual(payload["feed"]["overdue"], 1)
        self.assertNotIn("events", payload["feed"])


if __name__ == "__main__":
    unittest.main()
