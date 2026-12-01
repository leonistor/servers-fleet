"""Console service tests: the API's surface is fixed, and the service refuses to act.

The service is the thin act around `console_data`, so every case here hands it the
inputs — snapshots, statuses, the declaration's commit, the clock, and the two stores
where a test needs them — and none of them starts a target, reaches a target, or opens
a socket. What is left to check is the half that is not projection: the bind guard, the
refusal of a write-shaped path, a probe that must not disturb the thing it probes, an
interface that is either present or refused rather than served empty, and the refresh
tick the service runs in the background.
"""

from __future__ import annotations

import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from fastapi.testclient import TestClient

import console_data
import console_events
import console_server
import surface

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)

#: A directory no test creates: an API-only service must not want a build at all, and
#: a test must not depend on whether this working tree happens to have a dashboard build.
NO_UI = pathlib.Path(__file__).resolve().parent / "no-such-console-build"
NO_DASHBOARD = pathlib.Path(__file__).resolve().parent / "no-such-dashboard-build"

#: The reason the prober gives when the target is unreachable — the shape a failure
#: takes, not an empty list, because nothing was asked successfully.
UNREADABLE = (None, "ssh to dev.example.com exited 255: connect timed out")


def sources(*, snapshots=None, statuses=UNREADABLE, commit="1a2b3c4", ui_dir=NO_UI,
            dashboard_dir=NO_DASHBOARD, now=NOW, events=None, tasks=None):
    """The injected inputs, with no fleet unless a test brings one.

    `events` and `tasks` are left at their no-op defaults unless a test wires them, so
    no test can reach `var/console.db` or `var/tasks.db` without saying so.
    """
    extra = {}
    if events is not None:
        extra["events"] = events
    if tasks is not None:
        extra["tasks"] = tasks
    return console_server.Sources(
        snapshots=lambda: {} if snapshots is None else snapshots,
        statuses=lambda: statuses,
        declaration_commit=lambda: commit,
        ui_dir=pathlib.Path(ui_dir),
        dashboard_dir=pathlib.Path(dashboard_dir),
        now=lambda: now,
        **extra,
    )


def store(root) -> pathlib.Path:
    """A console store inside a test's own temporary directory, never `var/`."""
    return pathlib.Path(root) / "console.db"


def client(*, api_only=True, **kwargs) -> TestClient:
    return TestClient(console_server.create_app(sources(**kwargs), api_only=api_only))


def never(*_args, **_kwargs):
    raise AssertionError("no target may be started on this path")


class BindGuardTest(unittest.TestCase):
    def test_a_public_host_is_refused_and_the_message_names_the_rule_and_the_flag(self):
        refusal = console_server.bind_refusal("0.0.0.0", allow_exposed=False)
        self.assertIsNotNone(refusal)
        self.assertIn("loopback", refusal)
        self.assertIn("--allow-exposed", refusal)

    def test_every_spelling_of_loopback_is_accepted(self):
        for host in ("127.0.0.1", "127.0.0.9", "::1", "localhost"):
            with self.subTest(host=host):
                self.assertIsNone(console_server.bind_refusal(host, allow_exposed=False))

    def test_a_public_host_is_served_once_the_exposure_is_acknowledged(self):
        self.assertIsNone(console_server.bind_refusal("0.0.0.0", allow_exposed=True))

    def test_the_guard_runs_before_anything_is_served(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = console_server.main(["--host", "0.0.0.0"], run=never)
        self.assertEqual(code, 2)
        self.assertIn("--allow-exposed", stderr.getvalue())


class StartupTest(unittest.TestCase):
    def test_a_missing_build_exits_non_zero_and_says_how_to_build_one(self):
        with tempfile.TemporaryDirectory() as empty_dir:
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = console_server.main(["--ui-dir", empty_dir], run=never)
        self.assertEqual(code, 2)
        self.assertIn("bun run build", stderr.getvalue())

    def test_api_only_starts_without_a_build_on_the_default_port(self):
        started = []
        with tempfile.TemporaryDirectory() as empty_dir:
            code = console_server.main(
                ["--api-only", "--ui-dir", empty_dir],
                run=lambda app, **options: started.append(options),
            )
        self.assertEqual(code, 0)
        self.assertEqual(started, [{"host": "127.0.0.1", "port": 8770}])


class MetaTest(unittest.TestCase):
    def test_a_faulty_declaration_is_reported_rather_than_raised(self):
        with mock.patch.object(
            surface, "validate",
            side_effect=surface.InventoryError("two routes claim the hostname 'x'"),
        ):
            response = client().get("/api/meta")
        self.assertEqual(response.status_code, 200)
        declaration = response.json()["declaration"]
        self.assertFalse(declaration["valid"])
        self.assertIn("two routes claim the hostname", declaration["error"])
        self.assertEqual(declaration["commit"], "1a2b3c4")

    def test_the_real_declaration_reports_itself_valid(self):
        declaration = client().get("/api/meta").json()["declaration"]
        self.assertTrue(declaration["valid"])
        self.assertIsNone(declaration["error"])


class ReadOnlyTest(unittest.TestCase):
    def test_a_write_shaped_api_path_names_tasks_and_the_deploy_files(self):
        read_only = client()
        for method in ("post", "put", "patch", "delete"):
            with self.subTest(method=method):
                response = getattr(read_only, method)("/api/actions")
                self.assertEqual(response.status_code, 405)
                detail = response.json()["detail"]
                self.assertIn("tasks.py", detail)
                self.assertIn("deploy/", detail)

    def test_every_read_carries_the_schema_version(self):
        read_only = client()
        for path in ("/api/meta", "/api/fleet", "/api/status", "/api/events", "/api/schedule"):
            with self.subTest(path=path):
                self.assertEqual(read_only.get(path).json()["schema_version"],
                                 console_data.SCHEMA_VERSION)


class HealthTest(unittest.TestCase):
    def test_a_probe_reads_no_fleet_data(self):
        def refuse(*_args, **_kwargs):
            raise AssertionError("a liveness probe must not read the fleet")

        app = console_server.create_app(
            console_server.Sources(snapshots=refuse, statuses=refuse,
                                   declaration_commit=refuse, ui_dir=NO_UI, now=refuse),
            api_only=True,
        )
        response = TestClient(app).get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")


class FleetTest(unittest.TestCase):
    def test_the_first_paint_names_the_declaration_and_both_externals(self):
        payload = client(snapshots=console_server.read_snapshots()).get("/api/fleet").json()
        declared = {node["target"] for node in payload["nodes"] if not node["external"]}
        externals = {node["target"] for node in payload["nodes"] if node["external"]}
        self.assertEqual(declared, set(surface.TARGETS))
        self.assertEqual(externals, {console_data.INTERNET, console_data.REPOSITORY})
        self.assertEqual(len(payload["nodes"]), len(surface.TARGETS) + 2)
        self.assertEqual(payload["schema_version"], console_data.SCHEMA_VERSION)
        self.assertIn("generated_at", payload)
        # An unreachable prober does not empty the topology; it marks its source.
        self.assertEqual(payload["freshness"]["sources"]["statuses"]["state"], "unreadable")


class NodeTest(unittest.TestCase):
    def test_an_unknown_target_is_404_and_names_itself(self):
        response = client().get("/api/nodes/nope.example")
        self.assertEqual(response.status_code, 404)
        self.assertIn("nope.example", response.json()["detail"])


class StatusTest(unittest.TestCase):
    def test_an_unreadable_prober_is_marked_unreadable_rather_than_omitted(self):
        body = client().get("/api/status").json()
        self.assertEqual(body["schema_version"], console_data.SCHEMA_VERSION)
        self.assertEqual(body["freshness"]["state"], "unreadable")
        self.assertIn("timed out", body["freshness"]["error"])
        self.assertEqual(body["routes"], [])
        self.assertEqual(body["pushes"], [])


def build(dist: pathlib.Path) -> pathlib.Path:
    """A minimal built interface: the shell, one asset, nothing else."""
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>fleet</title>")
    (dist / "assets" / "app.js").write_text("// built")
    return dist


class InterfaceTest(unittest.TestCase):
    def test_client_routes_fall_back_to_the_build_and_api_never_does(self):
        with tempfile.TemporaryDirectory() as root:
            served = client(api_only=False, ui_dir=build(pathlib.Path(root) / "dist"))

            self.assertIn("fleet", served.get("/nodes/staging.example").text)
            self.assertEqual(served.get("/assets/app.js").text, "// built")
            self.assertTrue(served.get("/api/meta").json()["ui"]["built"])

            unknown = served.get("/api/unknown")
            self.assertEqual(unknown.status_code, 404)
            self.assertIn("no such endpoint", unknown.json()["detail"])


def dashboard_build(dist: pathlib.Path) -> pathlib.Path:
    """A minimal dashboard build, titled so it cannot be mistaken for the console's shell."""
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>dashboard</title>")
    (dist / "assets" / "app.js").write_text("// dashboard built")
    return dist


class DashboardTest(unittest.TestCase):
    """The dashboard is a second app beside the console, and it is optional."""

    def test_a_built_dashboard_is_served_under_its_own_prefix(self):
        with tempfile.TemporaryDirectory() as root:
            served = client(api_only=False, ui_dir=build(pathlib.Path(root) / "dist"),
                            dashboard_dir=dashboard_build(pathlib.Path(root) / "dash"))

            self.assertIn("dashboard", served.get("/dashboard/").text)
            self.assertEqual(served.get("/dashboard/assets/app.js").text, "// dashboard built")
            # A client route is the shell, because the dashboard decides what it means.
            self.assertIn("dashboard", served.get("/dashboard/anything").text)
            self.assertTrue(served.get("/api/meta").json()["dashboard"]["built"])

    def test_an_unbuilt_dashboard_mounts_nothing_and_the_console_shell_answers(self):
        with tempfile.TemporaryDirectory() as root:
            served = client(api_only=False, ui_dir=build(pathlib.Path(root) / "dist"))

            self.assertFalse(served.get("/api/meta").json()["dashboard"]["built"])
            self.assertIn("fleet", served.get("/dashboard/").text)

    def test_the_dashboard_offers_no_way_to_change_a_subject(self):
        """Task 5.3: the read-only claim, tested against the app's own mount."""
        with tempfile.TemporaryDirectory() as root:
            served = client(api_only=False, ui_dir=build(pathlib.Path(root) / "dist"),
                            dashboard_dir=dashboard_build(pathlib.Path(root) / "dash"))

            for method in ("post", "put", "patch", "delete"):
                with self.subTest(method=method):
                    # The dashboard is static files: nothing under its prefix accepts a
                    # write, because there is no route that does.
                    refused = getattr(served, method)("/dashboard/")
                    self.assertIn(refused.status_code, (405, 404))
                    self.assertNotEqual(refused.status_code, 200)
                    # And the API's own refusal still answers the one that would matter.
                    self.assertEqual(getattr(served, method)("/api/actions").status_code, 405)

    def test_the_dashboard_never_shadows_the_api(self):
        with tempfile.TemporaryDirectory() as root:
            served = client(api_only=False, ui_dir=build(pathlib.Path(root) / "dist"),
                            dashboard_dir=dashboard_build(pathlib.Path(root) / "dash"))

            answer = served.get("/api/fleet")
            self.assertEqual(answer.status_code, 200)
            self.assertIn("nodes", answer.json())


class ExportTest(unittest.TestCase):
    def test_a_bundle_carries_a_detail_file_for_every_declared_target(self):
        with tempfile.TemporaryDirectory() as root:
            bundle = pathlib.Path(root) / "bundle"
            loaded = sources(snapshots=console_server.read_snapshots(),
                             ui_dir=build(pathlib.Path(root) / "dist"))

            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                self.assertEqual(console_server.export(bundle, loaded), 0)
            self.assertIn(f"nodes/ ({len(surface.TARGETS)})", printed.getvalue())

            written = sorted(path.name for path in (bundle / "nodes").glob("*.json"))
            self.assertEqual(written, sorted(f"{target}.json" for target in surface.TARGETS))
            for path in (bundle / "nodes").glob("*.json"):
                detail = json.loads(path.read_text())
                self.assertEqual(detail["schema_version"], console_data.SCHEMA_VERSION)
                self.assertEqual(detail["target"], path.stem)

            # The first paint and the interface the panel runs inside are still there.
            self.assertTrue((bundle / "fleet.json").is_file())
            self.assertTrue((bundle / "status.json").is_file())
            self.assertTrue((bundle / "index.html").is_file())


class EventsTest(unittest.TestCase):
    """`/api/events` reads the store; the tick, and only the tick, writes it."""

    def test_the_feed_answers_with_a_coverage_block(self):
        with tempfile.TemporaryDirectory() as root:
            path = store(root)
            loaded = sources(events=lambda: console_events.connect(path))
            with TestClient(console_server.create_app(loaded, api_only=True)) as client:
                body = client.get("/api/events").json()

        self.assertEqual(body["schema_version"], console_data.SCHEMA_VERSION)
        self.assertIsInstance(body["events"], list)
        self.assertEqual(body["coverage"]["refreshes"], 1)
        self.assertIsNotNone(body["coverage"]["last_refresh"])

    def test_a_never_refreshed_store_reports_its_own_creation(self):
        with tempfile.TemporaryDirectory() as root:
            loaded = sources(events=lambda: console_events.connect(store(root)))
            coverage = console_server.read_coverage(loaded)

        self.assertIsNone(coverage["last_refresh"])
        self.assertEqual(coverage["refreshes"], 0)
        self.assertIsNotNone(coverage["since"])

    def test_the_feed_filters_by_target_and_kind(self):
        with tempfile.TemporaryDirectory() as root:
            path = store(root)
            conn = console_events.connect(path)
            console_events.record(conn, {
                "at": NOW.isoformat(), "kind": "drift.appeared", "target": "alpha.example",
                "subject": "snapshot", "detail": "old", "resolution": "refresh it",
                "source": None, "ref": "a"})
            console_events.record(conn, {
                "at": NOW.isoformat(), "kind": "check.failed", "target": "beta.example",
                "subject": "b.example", "detail": "failed", "resolution": None,
                "source": "gatus", "ref": "b"})
            conn.commit()
            conn.close()
            loaded = sources(events=lambda: console_events.connect(path))
            with TestClient(console_server.create_app(loaded, api_only=True)) as client:
                body = client.get("/api/events", params={"target": "beta.example"}).json()

        self.assertEqual([event["kind"] for event in body["events"]], ["check.failed"])
        self.assertEqual(body["events"][0]["target"], "beta.example")


class ScheduleTest(unittest.TestCase):
    def test_the_schedule_answers_with_jobs_and_an_overdue_count(self):
        loaded = sources(snapshots=console_server.read_snapshots())
        body = TestClient(console_server.create_app(loaded, api_only=True)).get(
            "/api/schedule").json()

        self.assertEqual(body["schema_version"], console_data.SCHEMA_VERSION)
        self.assertEqual(body["overdue"],
                         sum(1 for job in body["jobs"] if job["overdue"]))
        self.assertTrue(any(job["name"] == "capture" for job in body["jobs"]))


class TickTest(unittest.TestCase):
    """The tick: one refresh at startup, then a loop, stopped on shutdown.

    A test drives it through the app's lifespan — `with TestClient(app)` starts and
    stops it — and reads `app.state.refresh_tick` for the count and the stop flag.
    """

    def test_the_tick_refreshes_once_at_startup_and_stops_on_shutdown(self):
        with tempfile.TemporaryDirectory() as root:
            loaded = sources(events=lambda: console_events.connect(store(root)))
            app = console_server.create_app(loaded, api_only=True)
            tick = app.state.refresh_tick

            self.assertEqual(tick.ticks, 0)
            with TestClient(app):
                self.assertEqual(tick.ticks, 1)
                self.assertFalse(tick.stopped)
            self.assertTrue(tick.stopped)

    def test_a_request_never_triggers_a_refresh(self):
        with tempfile.TemporaryDirectory() as root:
            path = store(root)
            loaded = sources(events=lambda: console_events.connect(path))
            app = console_server.create_app(loaded, api_only=True)
            with TestClient(app) as client:
                started = app.state.refresh_tick.ticks
                for _ in range(3):
                    self.assertEqual(client.get("/api/events").status_code, 200)
                self.assertEqual(app.state.refresh_tick.ticks, started)

            # Exactly the one startup refresh reached the store; the requests did not.
            self.assertEqual(
                console_events.coverage(console_events.connect(path), NOW)["refreshes"], 1)


class ExportFeedTest(unittest.TestCase):
    def test_the_export_carries_the_feed_with_a_frozen_coverage(self):
        with tempfile.TemporaryDirectory() as root:
            bundle = pathlib.Path(root) / "bundle"
            loaded = sources(snapshots=console_server.read_snapshots(),
                             ui_dir=build(pathlib.Path(root) / "dist"),
                             events=lambda: console_events.connect(store(root)))

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(console_server.export(bundle, loaded), 0)

            feed = json.loads((bundle / "events.json").read_text())
            self.assertEqual(feed["schema_version"], console_data.SCHEMA_VERSION)
            self.assertEqual(feed["coverage"]["refreshes"], 1)
            self.assertIsNotNone(feed["coverage"]["last_refresh"])

            # The first paint carries the same coverage summary, and the schedule is
            # written beside the feed.
            fleet = json.loads((bundle / "fleet.json").read_text())
            self.assertEqual(fleet["feed"]["coverage"]["last_refresh"],
                             feed["coverage"]["last_refresh"])
            self.assertIn("overdue", fleet["feed"])
            self.assertIsNotNone(json.loads((bundle / "schedule.json").read_text())["jobs"])


if __name__ == "__main__":
    unittest.main()
