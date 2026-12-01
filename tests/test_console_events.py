"""Tests for the console's own store: its version, its identity, its window.

The two rules the design calls out are here: an event is written once per natural
key, and a fingerprint is built from a subject rather than from a detail that carries
an age. The store is the one thing the console writes, so the version guard that
refuses a newer file by name is tested as carefully as the rows.

`:memory:` is used everywhere a file is not needed, so no test touches `var/`.
"""

import pathlib
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import console_events
import monitor_config
import tasks

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)


def stamp(delta: timedelta) -> str:
    """An ISO timestamp `delta` before NOW, the shape an event's `at` carries."""
    return (NOW - delta).isoformat()


def event(**overrides) -> dict:
    base = {
        "at": stamp(timedelta(hours=1)),
        "kind": "drift.appeared",
        "target": "dev.example.com",
        "subject": "proposal-site.dev.example.com",
        "detail": "declares proposal-site.dev.example.com but the target does not serve it",
        "resolution": "apply the deployment's deploy file in deploy/",
        "source": None,
        "ref": "abc123",
    }
    base.update(overrides)
    return base


class Version(unittest.TestCase):
    def test_a_new_store_is_stamped_at_version_1(self):
        conn = console_events.connect(":memory:")
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_a_new_store_has_both_tables(self):
        conn = console_events.connect(":memory:")
        names = {row["name"] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertLessEqual({"state", "event"}, names)

    def test_a_newer_store_is_refused_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "console.db"
            console_events.connect(path).close()
            conn = console_events.connect(path)
            conn.execute("PRAGMA user_version = 99")
            conn.commit()
            conn.close()
            with self.assertRaises(console_events.ConsoleStoreVersion) as caught:
                console_events.connect(path)
        self.assertIn("console.db", str(caught.exception))
        self.assertIn("99", str(caught.exception))

    def test_an_unversioned_store_with_foreign_tables_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "console.db"
            raw = sqlite3.connect(str(path))
            raw.execute("CREATE TABLE surprise (x)")
            raw.commit()
            raw.close()
            with self.assertRaises(console_events.ConsoleStoreVersion):
                console_events.connect(path)


class Identity(unittest.TestCase):
    def test_the_same_event_twice_is_one_row(self):
        conn = console_events.connect(":memory:")
        console_events.record(conn, event())
        console_events.record(conn, event(detail="a different sentence for the same event"))
        conn.commit()
        rows = conn.execute("SELECT id FROM event").fetchall()
        self.assertEqual(len(rows), 1)

    def test_a_different_ref_is_a_second_row(self):
        conn = console_events.connect(":memory:")
        console_events.record(conn, event(ref="task:1:1"))
        console_events.record(conn, event(ref="task:1:2"))
        conn.commit()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM event").fetchone()[0], 2)


class Fingerprints(unittest.TestCase):
    def test_a_changed_age_does_not_change_a_fingerprint(self):
        # The same finding reported by two runs whose detail differs only in the age:
        # the feedback loop the design warns about. The fingerprint must not move, or
        # the feed would emit an event on every refresh forever.
        first = event(detail="last backup success is 59 h old (limit 36 h)")
        second = event(detail="last backup success is 60 h old (limit 36 h)")
        self.assertNotEqual(first["detail"], second["detail"])

        self.assertEqual(
            console_events.fingerprint("drift", first["target"], first["subject"]),
            console_events.fingerprint("drift", second["target"], second["subject"]),
        )

    def test_a_different_subject_or_target_is_a_different_fingerprint(self):
        base = console_events.fingerprint("drift", "dev.example.com", "a.example")
        self.assertNotEqual(
            base, console_events.fingerprint("drift", "dev.example.com", "b.example"))
        self.assertNotEqual(
            base, console_events.fingerprint("drift", "staging.example", "a.example"))


class State(unittest.TestCase):
    def test_remember_then_forget_round_trips(self):
        conn = console_events.connect(":memory:")
        console_events.remember(conn, "backup", "drift", "fp1", stamp(timedelta(hours=3)))
        conn.commit()
        row = conn.execute(
            "SELECT fingerprint, since FROM state WHERE subject = ? AND kind = ?",
            ("backup", "drift"),
        ).fetchone()
        self.assertEqual((row["fingerprint"], row["since"]),
                         ("fp1", stamp(timedelta(hours=3))))

        console_events.forget(conn, "backup", "drift")
        conn.commit()
        self.assertIsNone(conn.execute(
            "SELECT * FROM state WHERE subject = ? AND kind = ?", ("backup", "drift")
        ).fetchone())

    def test_remember_keeps_the_first_since(self):
        conn = console_events.connect(":memory:")
        console_events.remember(conn, "backup", "drift", "fp1", stamp(timedelta(hours=3)))
        console_events.remember(conn, "backup", "drift", "fp2", stamp(timedelta(hours=1)))
        conn.commit()
        row = conn.execute(
            "SELECT fingerprint, since FROM state WHERE subject = ? AND kind = ?",
            ("backup", "drift"),
        ).fetchone()
        self.assertEqual(row["fingerprint"], "fp2")
        self.assertEqual(row["since"], stamp(timedelta(hours=3)))


class TheWindow(unittest.TestCase):
    def test_prune_drops_only_what_is_older_than_retention(self):
        conn = console_events.connect(":memory:")
        console_events.record(conn, event(at=stamp(timedelta(days=120)), ref="task:1:1"))
        console_events.record(conn, event(at=stamp(timedelta(days=10)), ref="task:1:2"))
        conn.commit()

        removed = console_events.prune(conn, NOW, retention_days=90)
        conn.commit()
        self.assertEqual(removed, 1)
        self.assertEqual([row["ref"] for row in conn.execute("SELECT ref FROM event")],
                         ["task:1:2"])

    def test_an_event_exactly_at_the_limit_survives(self):
        conn = console_events.connect(":memory:")
        console_events.record(conn, event(at=stamp(timedelta(days=90)), ref="task:1:1"))
        conn.commit()
        self.assertEqual(console_events.prune(conn, NOW, retention_days=90), 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM event").fetchone()[0], 1)

    def test_coverage_follows_the_surviving_window(self):
        conn = console_events.connect(":memory:")
        console_events.record(conn, event(at=stamp(timedelta(days=120)), ref="task:1:1"))
        console_events.record(conn, event(at=stamp(timedelta(days=10)), ref="task:1:2"))
        conn.commit()

        before = console_events.coverage(conn, NOW)
        self.assertEqual(before["since"], stamp(timedelta(days=120)))
        self.assertEqual(before["covers_seconds"], 120 * 86400)
        self.assertEqual(before["retention_days"], 90)

        console_events.prune(conn, NOW)
        conn.commit()
        after = console_events.coverage(conn, NOW)
        self.assertEqual(after["since"], stamp(timedelta(days=10)))
        self.assertEqual(after["covers_seconds"], 10 * 86400)

    def test_a_fresh_store_reports_its_creation_and_no_refresh(self):
        conn = console_events.connect(":memory:")
        created = conn.execute(
            "SELECT since FROM state WHERE subject = ? AND kind = ?",
            (console_events.BOOKKEEPING_SUBJECT, "created"),
        ).fetchone()["since"]
        window = console_events.coverage(conn, NOW)
        self.assertEqual(window["since"], created)
        self.assertIsNone(window["last_refresh"])
        self.assertEqual(window["refreshes"], 0)
        self.assertEqual(window["retention_days"], 90)

    def test_mark_refresh_advances_the_count_and_the_time(self):
        conn = console_events.connect(":memory:")
        console_events.mark_refresh(conn, stamp(timedelta(minutes=5)))
        console_events.mark_refresh(conn, stamp(timedelta(minutes=2)))
        conn.commit()
        window = console_events.coverage(conn, NOW)
        self.assertEqual(window["refreshes"], 2)
        self.assertEqual(window["last_refresh"], stamp(timedelta(minutes=2)))


def clean(**overrides) -> dict:
    """A snapshot whose every record is healthy, so only what a test changes drifts.

    Its target is synthetic and undeclared, so no route, deployment or data path
    applies: the only finding a healthy copy produces is none.
    """
    snapshot = {
        "target": "alpha.example",
        "collected_at": "2026-11-20T11:00:00+00:00",
        "served_hosts": [],
        "listeners": [],
        "firewall": {"readable": True, "active": True,
                     "default_incoming_policy": "deny", "incoming_allow": []},
        "backup": {"present": True, "result": "ok",
                   "last_success": "2026-11-20T03:00:00+00:00",
                   "scheduled": {"last_result": "ok", "last_pass": "2026-11-20T03:00:00+00:00"},
                   "check": {"last_result": "ok", "last_pass": "2026-11-20T03:00:00+00:00"}},
    }
    snapshot.update(overrides)
    return snapshot


def snapshots(snapshot: dict) -> dict:
    """The `snapshots` source, injected as the console injects it."""
    return {"snapshots": {snapshot["target"]: snapshot}}


def endpoint(success: bool, timestamp: str = "2026-11-20T11:50:00+00:00") -> dict:
    """One prober entry, in the shape `/api/v1/endpoints/statuses` answers with."""
    return {"name": "app.example", "group": "alpha-example",
            "results": [{"success": success, "timestamp": timestamp}]}


class Refresh(unittest.TestCase):
    """The tick: only a change is written, and a gap is stated rather than filled."""

    def test_a_new_finding_emits_one_appeared_event(self):
        conn = console_events.connect(":memory:")
        first = console_events.refresh(snapshots(clean()), conn, NOW)
        self.assertEqual(first["recorded"], [])

        stale = clean(collected_at="2026-10-01T00:00:00+00:00")
        second = console_events.refresh(snapshots(stale), conn, NOW)
        self.assertEqual([event["kind"] for event in second["recorded"]],
                         ["drift.appeared"])
        self.assertEqual(second["recorded"][0]["subject"], "snapshot")

    def test_two_identical_refreshes_emit_nothing_the_second_time(self):
        conn = console_events.connect(":memory:")
        console_events.refresh(snapshots(clean()), conn, NOW)
        again = console_events.refresh(snapshots(clean()), conn, NOW)

        self.assertEqual(again["recorded"], [])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM event").fetchone()[0], 0)

    def test_a_flip_of_last_attempt_emits_both_directions(self):
        conn = console_events.connect(":memory:")
        lost = clean(collected_at=None,
                     last_attempt={"at": "2026-11-20T11:00:00+00:00",
                                   "ok": False, "error": "ssh timeout"})
        back = clean(last_attempt={"at": "2026-11-20T11:30:00+00:00",
                                   "ok": True, "error": None})

        first = console_events.refresh(snapshots(lost), conn, NOW)
        second = console_events.refresh(snapshots(back), conn, NOW)

        self.assertIn("target.unreachable", [e["kind"] for e in first["recorded"]])
        self.assertIn("target.reachable", [e["kind"] for e in second["recorded"]])
        kinds = [row["kind"] for row in conn.execute(
            "SELECT kind FROM event WHERE kind LIKE 'target.%' ORDER BY id")]
        self.assertEqual(kinds, ["target.unreachable", "target.reachable"])

    def test_a_task_event_is_mirrored_once_and_not_twice(self):
        task_store = tasks.connect(":memory:")
        task_id = tasks.open_task(task_store, ["uv", "run", "pyinfra", "inventory.py"], "apply")
        tasks.close_task(task_store, task_id, "finished", 0, "done")

        conn = console_events.connect(":memory:")
        first = console_events.refresh({"tasks": task_store}, conn, NOW)
        second = console_events.refresh({"tasks": task_store}, conn, NOW)

        self.assertEqual([event["ref"] for event in first["recorded"]],
                         [f"task:{task_id}:1", f"task:{task_id}:2"])
        self.assertEqual(second["recorded"], [])
        mirrored = conn.execute(
            "SELECT COUNT(*) FROM event WHERE source = 'tasks'").fetchone()[0]
        self.assertEqual(mirrored, 2)

    def test_an_unreadable_source_emits_nothing_and_is_named_in_partial(self):
        conn = console_events.connect(":memory:")
        result = console_events.refresh(
            {"snapshots": {}, "statuses": (None, "ssh to the prober failed")}, conn, NOW)

        self.assertIn("statuses", result["partial"])
        self.assertEqual([e for e in result["recorded"] if e["kind"].startswith("check.")], [])
        self.assertIn("statuses", console_events.coverage(conn, NOW)["partial"])

    def test_an_unreadable_snapshot_is_not_read_as_everything_cleared(self):
        conn = console_events.connect(":memory:")
        console_events.refresh(snapshots(clean(collected_at="2026-10-01T00:00:00+00:00")),
                               conn, NOW)

        gone = {"snapshots": {"alpha.example": {"target": "alpha.example",
                                                 "unreadable": True, "error": "newer schema"}}}
        result = console_events.refresh(gone, conn, NOW)

        self.assertEqual(result["recorded"], [])
        self.assertIn("snapshot:alpha.example", result["partial"])

    def test_a_failed_probe_then_a_success_emits_both_check_directions(self):
        conn = console_events.connect(":memory:")
        first = console_events.refresh({"statuses": ([endpoint(False)], None)}, conn, NOW)
        second = console_events.refresh(
            {"statuses": ([endpoint(True, "2026-11-20T11:58:00+00:00")], None)}, conn, NOW)

        self.assertEqual([e["kind"] for e in first["recorded"]], ["check.failed"])
        self.assertEqual([e["kind"] for e in second["recorded"]], ["check.recovered"])
        self.assertEqual(first["recorded"][0]["source"], "gatus")

    def test_the_tick_advances_the_counters_even_with_nothing_to_record(self):
        conn = console_events.connect(":memory:")
        console_events.refresh({}, conn, NOW)
        console_events.refresh({}, conn, NOW)
        window = console_events.coverage(conn, NOW)
        self.assertEqual(window["refreshes"], 2)
        self.assertEqual(window["last_refresh"], NOW.replace(microsecond=0).isoformat())


class CheckAttribution(unittest.TestCase):
    """A `check.*` event names a target by its declared key, never by the prober's slug.

    The declaration is injected, so the assertion does not depend on the real fleet.
    """

    ROUTES = [{"host": "alpha.example", "target": "dev.example.com"}]
    TARGETS = ("dev.example.com",)

    def probe(self, **overrides) -> dict:
        base = {"name": "alpha.example", "group": "dev-example-com",
                "results": [{"success": False, "timestamp": "2026-11-20T11:50:00+00:00"}]}
        base.update(overrides)
        return base

    def refresh(self, conn, probe):
        return console_events.refresh(
            {"statuses": ([probe], None)}, conn, NOW,
            routes=self.ROUTES, targets=self.TARGETS)

    def test_a_declared_route_is_attributed_to_its_declared_target(self):
        conn = console_events.connect(":memory:")
        result = self.refresh(conn, self.probe())

        self.assertEqual([event["kind"] for event in result["recorded"]], ["check.failed"])
        self.assertEqual(result["recorded"][0]["target"], "dev.example.com")
        self.assertNotEqual(result["recorded"][0]["target"], "dev-example-com")

    def test_a_declared_push_endpoint_is_attributed_to_its_target(self):
        conn = console_events.connect(":memory:")
        probe = self.probe(name="backup",
                           key=monitor_config.push_key("dev.example.com", "backup"))
        result = self.refresh(conn, probe)

        self.assertEqual(result["recorded"][0]["kind"], "check.failed")
        self.assertEqual(result["recorded"][0]["target"], "dev.example.com")

    def test_an_unattributable_status_keeps_the_prober_group(self):
        conn = console_events.connect(":memory:")
        probe = self.probe(name="mystery.example", group="mystery-group",
                           key="mystery-group_mystery")
        result = self.refresh(conn, probe)

        self.assertEqual(result["recorded"][0]["target"], "mystery-group")


if __name__ == "__main__":
    unittest.main()
