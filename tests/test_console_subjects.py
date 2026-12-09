"""Subject-projection tests: one row per subject, and nothing asserted unobserved.

The projection is pure, so every case is a dict in, a dict out — a declaration,
a stack, a snapshot. The point of most of these is the difference between
"declared and not observed" and "observed and disagreeing": reading the first as
the second is the lie the dashboard exists not to tell.
"""

import json
import pathlib
import unittest

import console_data as console
import stacks_decl
import surface
from tests.test_console_data import NOW, snapshot
from tests.test_console_data import TARGETS as BASE_TARGETS

STACKS_TARGETS = {
    **BASE_TARGETS,
    # The one target hosting the stacks, so the join has somewhere to land.
    "alpha.example": {**BASE_TARGETS["alpha.example"], "stacks": True},
}

STACKS = {
    "notes": {
        "slug": "notes",
        "path": "stacks/notes/compose.yaml",
        "dormant": False,
        "purpose": "the notes app, written for a phone on the home LAN",
        "image": "ghcr.io/example/notes:1.0.0",
        "container": "notes",
        "ports": [8080],
        "volumes": ["./data:/data"],
        "unreadable": None,
    },
}

# One declared app, so the app row can be read the way a stack row is.
APPS = {
    "shop": {
        "target": "alpha.example",
        "shape": "process",
        "exposure": "internal",
        "supervision": "none",
        "purpose": "the shop's one-line purpose",
    },
}

PERMITS = {"alpha.example": [{"protocol": "tcp", "port": 8080,
                              "network": "192.0.2.0/24", "reason": "the notes app"}]}

# A stack that graduated: an app whose definition is the stack file, supervised by
# Compose and joined to the container the observation records.
GRADUATED = {
    "kanban": {
        "target": "alpha.example",
        "shape": "container",
        "exposure": "internal",
        "supervision": "compose",
        "stack": "notes",
        "purpose": "the board a partner reads",
    },
}


def stacks_snapshot(**overrides):
    base = snapshot(
        docker_read="read",
        listeners=[{"address": "0.0.0.0", "port": 22, "protocol": "tcp"},
                   {"address": "0.0.0.0", "port": 8080, "protocol": "tcp"}],
        docker=[{"name": "notes", "image": "ghcr.io/example/notes:1.0.0",
                 "state": "running", "writable": 1024, "ports": "8080:8080/tcp",
                 "memory": 2048}],
        docker_images=[{"reference": "ghcr.io/example/notes:1.0.0", "size": 5_000_000}],
        stack_dirs={"notes": 4096},
        rendered_scope={"read": True, "error": None, "path": "/etc/fleet-backup/scope.json",
                        "captures": [{"path": "/srv/tools/notes/data", "kind": "files",
                                      "stop": None}],
                        "archives": []},
    )
    base.update(overrides)
    return base


def rows(snapshots=None, stacks=None, permits=None, deployments=None, now=NOW):
    return console.subjects(
        targets=STACKS_TARGETS,
        routes=[],
        deployments={} if deployments is None else deployments,
        stacks=STACKS if stacks is None else stacks,
        lan_services=PERMITS if permits is None else permits,
        fleet_captures=[{"path": "/srv/tools/notes/data", "kind": "files",
                         "target": "alpha.example"}],
        snapshots=snapshots or {},
        now=now,
    )


def stack_row(snapshots=None, stacks=None, permits=None):
    return next(row for row in rows(snapshots, stacks, permits) if row["kind"] == "stack")


def app_row(deployments=None):
    return next(row for row in rows(deployments=APPS if deployments is None else deployments)
                if row["kind"] == "app")


class TheJoin(unittest.TestCase):
    def test_a_matching_stack_is_ok_and_carries_its_cost_parts(self):
        row = stack_row({"alpha.example": stacks_snapshot()})
        self.assertEqual(row["health"], "ok")
        self.assertEqual(row["cost"]["total_bytes"], 4096 + 5_000_000 + 1024)
        self.assertTrue(row["cost"]["complete"])
        self.assertEqual(row["memory_bytes"], 2048)

    def test_the_declared_image_beside_the_running_one(self):
        moved = stacks_snapshot(
            docker=[{"name": "notes", "image": "ghcr.io/example/notes:0.9.0",
                     "state": "running", "writable": 1024, "ports": "", "memory": 1}])
        row = stack_row({"alpha.example": moved})
        self.assertEqual(row["health"], "contradicted")
        image = next(pair for pair in row["comparisons"] if pair["field"] == "image")
        self.assertEqual((image["declared"], image["observed"], image["verdict"]),
                         ("ghcr.io/example/notes:1.0.0", "ghcr.io/example/notes:0.9.0",
                          "differs"))

    def test_a_declared_stack_the_read_did_not_list_is_absent_not_merely_unknown(self):
        row = stack_row({"alpha.example": stacks_snapshot(docker=[])})
        state = next(pair for pair in row["comparisons"] if pair["field"] == "state")
        self.assertEqual((state["observed"], state["verdict"]), ("absent", "differs"))
        self.assertEqual(row["health"], "contradicted")

    def test_a_stopped_stack_stays_a_row(self):
        row = stack_row({"alpha.example": stacks_snapshot(
            docker=[{"name": "notes", "image": "ghcr.io/example/notes:1.0.0",
                     "state": "exited", "writable": 1024, "ports": "", "memory": None}])})
        self.assertEqual(row["lifecycle"]["observed"], "exited")
        self.assertIsNone(row["memory_bytes"])
        # Its writable layer is still measured, so the total is still a total: a
        # stopped container costs disk even though it costs no memory now.
        self.assertTrue(row["cost"]["complete"])

    def test_a_dormant_stack_is_expected_to_be_stopped(self):
        stacks = {"notes": {**STACKS["notes"], "dormant": True}}
        row = stack_row({"alpha.example": stacks_snapshot(
            docker=[{"name": "notes", "image": "ghcr.io/example/notes:1.0.0",
                     "state": "exited", "writable": 1024, "ports": "", "memory": None}],
            listeners=[{"address": "0.0.0.0", "port": 22, "protocol": "tcp"}])},
            stacks=stacks)
        self.assertEqual(row["health"], "ok")
        self.assertTrue(row["lifecycle"]["dormant"])

    def test_a_dormant_stack_listening_is_the_disagreement(self):
        stacks = {"notes": {**STACKS["notes"], "dormant": True}}
        row = stack_row({"alpha.example": stacks_snapshot()}, stacks=stacks)
        self.assertEqual(row["health"], "contradicted")

    def test_a_capture_declared_and_not_rendered_is_a_disagreement(self):
        unrendered = stacks_snapshot(
            rendered_scope={"read": True, "error": None,
                            "path": "/etc/fleet-backup/scope.json",
                            "captures": [], "archives": []})
        row = stack_row({"alpha.example": unrendered})
        capture = next(pair for pair in row["comparisons"] if pair["field"].startswith("capture"))
        self.assertEqual((capture["observed"], capture["verdict"]), ("not rendered", "differs"))
        self.assertEqual(row["health"], "contradicted")

    def test_a_published_port_with_no_permit_is_a_disagreement(self):
        unpermitted = stacks_snapshot(
            listeners=[{"address": "0.0.0.0", "port": 8080, "protocol": "tcp"}])
        row = stack_row({"alpha.example": unpermitted}, permits={"alpha.example": []})
        port = next(pair for pair in row["comparisons"] if pair["field"] == "port 8080")
        self.assertEqual((port["declared"], port["verdict"]), ("no permit", "differs"))

    def test_a_loopback_published_port_needs_no_permit(self):
        # The librechat row's 3001 is the admin panel: published on the target,
        # never on the LAN, so the permit question does not apply to it.
        stacks = {"notes": {**STACKS["notes"], "ports": [3001, 8080],
                            "loopback_ports": [3001]}}
        loopback = stacks_snapshot(listeners=[
            {"address": "127.0.0.1", "port": 3001, "protocol": "tcp"},
            {"address": "0.0.0.0", "port": 8080, "protocol": "tcp"}])
        row = stack_row({"alpha.example": loopback}, stacks=stacks)
        self.assertEqual(row["health"], "ok")
        self.assertNotIn("port 3001", [pair["field"] for pair in row["comparisons"]])


class Graduation(unittest.TestCase):
    """A graduated stack is one subject: the app row, never a stack row too."""

    def test_the_stack_row_is_gone_and_the_app_row_is_there(self):
        subjects = rows({"alpha.example": stacks_snapshot()}, deployments=GRADUATED)
        self.assertEqual([row["name"] for row in subjects
                          if row["kind"] == console.STACK_KIND and row["name"] == "notes"], [])
        apps = [row for row in subjects if row["kind"] == console.APP_KIND]
        self.assertEqual([row["name"] for row in apps], ["kanban"])

    def test_the_app_row_joins_the_stack_container(self):
        row = next(row for row in rows({"alpha.example": stacks_snapshot()},
                                       deployments=GRADUATED)
                   if row["kind"] == console.APP_KIND)
        self.assertEqual(row["stack"], "notes")
        self.assertEqual(row["health"], "ok")
        self.assertEqual(row["lifecycle"]["observed"], "running")
        self.assertIn("container notes", [pair["field"] for pair in row["comparisons"]])

    def test_the_app_row_carries_the_stack_cost_parts(self):
        row = next(row for row in rows({"alpha.example": stacks_snapshot()},
                                       deployments=GRADUATED)
                   if row["kind"] == console.APP_KIND)
        self.assertEqual(row["cost"]["total_bytes"], 4096 + 5_000_000 + 1024)
        self.assertEqual(row["memory_bytes"], 2048)

    def test_a_missing_container_is_contradicted_not_ok(self):
        stopped = stacks_snapshot(docker=[], docker_read="read")
        row = next(row for row in rows({"alpha.example": stopped}, deployments=GRADUATED)
                   if row["kind"] == console.APP_KIND)
        self.assertEqual(row["health"], "contradicted")

    def test_an_unread_container_list_is_unknown(self):
        unread = stacks_snapshot(docker=[], docker_read="denied")
        row = next(row for row in rows({"alpha.example": unread}, deployments=GRADUATED)
                   if row["kind"] == console.APP_KIND)
        self.assertEqual(row["health"], "silent")


class NotObserved(unittest.TestCase):
    def test_an_unobserved_target_is_a_row_and_silent_not_missing(self):
        target = next(row for row in rows() if row["kind"] == "target")
        self.assertEqual(target["health"], "silent")

    def test_a_stack_with_no_observation_silent_and_says_why(self):
        row = stack_row({})
        self.assertEqual(row["health"], "silent")
        self.assertIn("observe.py", row["reasons"][0]["detail"])

    def test_a_snapshot_predating_the_container_read_is_silent_not_ok(self):
        stale_shape = stacks_snapshot()
        del stale_shape["docker_read"]
        row = stack_row({"alpha.example": stale_shape})
        self.assertEqual(row["health"], "silent")
        self.assertIn("predates", row["reasons"][0]["detail"])

    def test_a_refused_read_is_silent_and_is_not_an_empty_fleet(self):
        refused = stacks_snapshot(docker_read="denied", docker=[])
        row = stack_row({"alpha.example": refused})
        self.assertEqual(row["health"], "silent")
        self.assertIn("refusal", row["reasons"][0]["detail"])

    def test_a_target_that_runs_no_docker_contradicts_a_declared_stack(self):
        absent = stacks_snapshot(docker_read="absent", docker=[])
        row = stack_row({"alpha.example": absent})
        self.assertEqual(row["health"], "contradicted")
        self.assertIn("no docker", row["reasons"][0]["detail"])

    def test_an_unreadable_compose_file_is_silent_and_names_the_reason(self):
        stacks = {"notes": {**STACKS["notes"], "image": None, "unreadable":
                            "two services"}}
        row = stack_row({"alpha.example": stacks_snapshot()}, stacks=stacks)
        self.assertEqual(row["health"], "silent")
        self.assertIn("two services", row["reasons"][0]["detail"])

    def test_a_cost_missing_a_part_is_incomplete_and_not_a_smaller_total(self):
        row = stack_row({"alpha.example": stacks_snapshot(docker_images=[])})
        self.assertIsNone(row["cost"]["total_bytes"])
        self.assertFalse(row["cost"]["complete"])


class Purposes(unittest.TestCase):
    def test_a_stack_row_carries_its_declared_purpose_verbatim(self):
        self.assertEqual(stack_row()["purpose"], STACKS["notes"]["purpose"])

    def test_an_app_row_carries_its_declared_purpose_verbatim(self):
        self.assertEqual(app_row()["purpose"], APPS["shop"]["purpose"])

    def test_no_purpose_is_derived_when_a_source_omits_it(self):
        # A stack with no PURPOSE file and an app with no `purpose` both read None;
        # `note` is the technical field, never a fallback for the prose.
        stack = {"notes": {key: value for key, value in STACKS["notes"].items()
                           if key != "purpose"}}
        self.assertIsNone(stack_row(stacks=stack)["purpose"])

        app = {key: value for key, value in APPS["shop"].items() if key != "purpose"}
        app["note"] = "a technical note that is not a purpose"
        self.assertIsNone(app_row(deployments={"shop": app})["purpose"])


class TheOrderAndThePayload(unittest.TestCase):
    def test_disagreements_come_first(self):
        mixed = rows({
            "alpha.example": stacks_snapshot(
                docker=[{"name": "notes", "image": "ghcr.io/example/notes:0.1.0",
                         "state": "running", "writable": 1, "ports": "", "memory": 1}]),
            "beta.example": snapshot(),
        })
        ranks = [console.SEVERITY[row["health"]] for row in mixed
                 if row["health"] is not None]
        self.assertEqual(ranks, sorted(ranks, reverse=True))
        self.assertEqual(mixed[0]["health"], "contradicted")
        # The instruments carry no rank at all, so they follow the measured rows.
        self.assertTrue(all(row["health"] is None for row in mixed[len(ranks):]))

    def test_every_row_carries_the_same_keys(self):
        keys = {row["kind"]: frozenset(row) for row in rows({"alpha.example": stacks_snapshot()})}
        self.assertEqual(len(set(keys.values())), 1, keys)

    def test_the_payload_carries_subjects_without_moving_the_schema(self):
        payload = console.payload(snapshots={}, stacks=STACKS)
        self.assertEqual(payload["schema_version"], 1)
        self.assertTrue(any(row["kind"] == "stack" for row in payload["subjects"]))


class RealDeclaration(unittest.TestCase):
    """Against the committed declaration and snapshots, not the small ones above."""

    def real(self):
        snapshots = {}
        for path in sorted(pathlib.Path("snapshots").glob("*.json")):
            document = json.loads(path.read_text())
            snapshots[document["target"]] = document
        return console.subjects(snapshots=snapshots, stacks=stacks_decl.load(), now=NOW)

    def test_the_real_fleet_projects_every_declared_stack(self):
        self.assertEqual(surface.stacks_target(), "home.example")
        graduated = {deployment["stack"] for deployment in surface.DEPLOYMENTS.values()
                     if deployment.get("stack")}
        rows = self.real()
        slugs = {row["name"] for row in rows if row["kind"] == "stack"}
        self.assertEqual(slugs, set(stacks_decl.load()) - graduated)
        # A graduated stack is one subject, and it is the app row.
        apps = {row["name"] for row in rows if row["kind"] == "app"}
        for name, deployment in surface.DEPLOYMENTS.items():
            if deployment.get("stack"):
                with self.subTest(app=name):
                    self.assertIn(name, apps)

    def test_every_declared_target_is_a_subject(self):
        names = {row["name"] for row in self.real() if row["kind"] == "target"}
        self.assertEqual(names, set(surface.TARGETS))

    def test_every_measured_row_has_a_health_word_the_views_know(self):
        measured = [row for row in self.real() if row["health"] is not None]
        self.assertTrue(measured)
        self.assertTrue(all(row["health"] in console.SEVERITY for row in measured))

    def test_every_declared_instrument_is_a_subject(self):
        rows = {row["name"]: row for row in self.real() if row["kind"] == "instrument"}
        self.assertEqual(set(rows), set(surface.INSTRUMENTS))
        for name, row in rows.items():
            with self.subTest(instrument=name):
                # No health word it cannot earn, and no node to select when it runs
                # on the workstation.
                self.assertIsNone(row["health"])
                self.assertEqual(row["health"], None)
                self.assertEqual(row["runs_on"], surface.INSTRUMENTS[name]["runs_on"])
                self.assertEqual(row["target"], None)
                self.assertEqual(row["comparisons"], [])
                self.assertEqual(row["purpose"], surface.INSTRUMENTS[name]["purpose"])

    def test_every_real_app_and_stack_row_carries_a_purpose(self):
        subjects = [row for row in self.real()
                    if row["kind"] in (console.APP_KIND, console.STACK_KIND)]
        self.assertTrue(subjects)
        for row in subjects:
            with self.subTest(subject=row["name"]):
                self.assertTrue(row["purpose"], row["name"])

    def test_an_instrument_sorts_after_every_measured_subject(self):
        kinds = [row["kind"] for row in self.real()]
        first_instrument = kinds.index("instrument")
        self.assertTrue(all(kind == "instrument" for kind in kinds[first_instrument:]))
        self.assertTrue(any(row["health"] for row in self.real()[:first_instrument]))


if __name__ == "__main__":
    unittest.main()
