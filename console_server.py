"""The console's service: read the fleet, project it, answer — and refuse to act.

`console_data` is the projection; this module is the thin act around it. It reads
the declaration, the snapshots and the prober's statuses, fetches nothing else,
and returns the same payloads to the interface and to an agent. That split is why
this file is short: everything interesting about the console's vocabulary lives
next door and is tested without a socket.

Three decisions shape the module:

    loopback    it binds `127.0.0.1` and refuses anything else unless
                `--allow-exposed` is passed. Only the reverse proxy and ssh face
                the public on a fleet target, so a new service on a public address
                is a finding, not a setting — the refusal names the rule instead
                of trusting the operator to remember it.
    read-only   no endpoint writes to a target, mutates the declaration or runs a
                deploy; the one thing the console writes is its own local store,
                `var/console.db`, which records transitions and nothing a target owns.
                A write-shaped path under `/api/` answers 405 and names `tasks.py` and
                the reviewed deploy files, because a refusal has to send the reader
                somewhere useful rather than just say "no".
    one payload the interface is served the bytes the API returns. There is no
                second query and no server-rendered page, so "the UI shows
                something the API does not" is a rendering bug by construction.

The sources are injected (`Sources`), so a test needs no snapshots on disk, no
clock and no ssh. `Sources.from_working_tree()` is the real one: it reads
`snapshots/`, asks `git` for the declaration's commit, and fetches the prober's
statuses through the SSH relationship that already exists — no new credential, no
new listener on a target.

    uv run python console_server.py                            # 127.0.0.1:8770
    uv run python console_server.py --api-only                 # no build needed
    uv run python console_server.py export var/fleet-console   # static bundle
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ipaddress
import json
import pathlib
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Callable

import uvicorn
from fastapi import FastAPI, Response
from fastapi.responses import FileResponse, JSONResponse

import console_data
import console_events
import drift
import stacks_decl
import surface
import tasks

REPO_ROOT = pathlib.Path(__file__).resolve().parent
SNAPSHOT_DIR = REPO_ROOT / "snapshots"
DEFAULT_UI_DIR = REPO_ROOT / "ui" / "dist"
#: The dashboard's build (design D-2). It is optional: the console is complete without
#: it, so a missing build is a mount that is absent rather than an error — unlike the
#: console's own interface, which is what the service exists to serve.
DEFAULT_DASHBOARD_DIR = REPO_ROOT / "dashboard" / "dist"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770

#: How often the background tick refreshes the console's store. One at startup, then
#: this often: fast enough that a finding's appearance is seen within a minute, slow
#: enough that a local read-and-diff is nothing.
DEFAULT_REFRESH_INTERVAL = 60

#: The target that already runs the prober — read from the declaration rather than
#: named here, so the target is spelled once (`surface.prober_target()`) — and the
#: loopback address it answers on.
#: The console borrows that SSH relationship rather than adding a credential or a
#: listener of its own; nothing new accepts a connection because of this file.
PROBER_TARGET = surface.prober_target()
PROBER_STATUSES_URL = "http://localhost:8080/api/v1/endpoints/statuses"
PROBER_TIMEOUT_SECONDS = 8

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

REFUSAL = (
    "the console is read-only: it writes nothing to a target, changes no declared "
    "value and runs no deploy. An action happens in tasks.py or in a reviewed deploy "
    "file under deploy/, under the risk rules in AGENTS.md — a customer target needs "
    "approval in words."
)

#: The names that mean "this target", spelled the way an operator may type them.
#: Any other address is judged by `ipaddress`, so `127.0.0.9` is loopback too.
LOOPBACK_NAMES = frozenset({"127.0.0.1", "::1", "localhost"})

EXPOSURE_RULE = (
    "only the reverse proxy and ssh face the public on a fleet target, so a service "
    "that is not the proxy binds loopback (AGENTS.md, 'Exposure is closed by a "
    "firewall and a loopback bind'). Hosting the console elsewhere is a declared "
    "change to the surface, not a flag: pass --allow-exposed only when that is the "
    "deliberate answer."
)


class BuildMissing(RuntimeError):
    """The interface build is absent: refuse to start rather than serve an empty page."""


# --------------------------------------------------------------------------- #
# what the service reads
# --------------------------------------------------------------------------- #

def _no_stacks() -> dict[str, dict]:
    """No stacks read — the default for a caller that does not deal in them.

    A test that hands in snapshots and a clock has no use for the repository's
    compose files, and reading them anyway would make the test depend on the tree.
    """
    return {}


def _no_store():
    """No console store — the default for a bundle that does not deal in the feed.

    The no-op is the default rather than the real path so an injected `Sources` in a
    test can never reach `var/console.db` by accident; `from_working_tree` wires the
    real one, and it is the one file the console writes.
    """
    return None


def _no_tasks():
    """No task store read — the default for a bundle that does not mirror tasks."""
    return None


@dataclass(frozen=True)
class Sources:
    """Everything the service reads: the inputs, injected rather than found."""

    snapshots: Callable[[], dict[str, dict]]
    statuses: Callable[[], tuple[list[dict] | None, str | None]]
    declaration_commit: Callable[[], str | None]
    ui_dir: pathlib.Path
    now: Callable[[], datetime]
    #: The dashboard's build, served under `/dashboard/` beside the console's own
    #: interface. Optional: a missing build mounts nothing.
    dashboard_dir: pathlib.Path = DEFAULT_DASHBOARD_DIR
    #: The stacks' own declarations (`stacks/<slug>/compose.yaml`, D40). They are
    #: read from the repository rather than observed, so they belong beside the
    #: declaration and not in a snapshot; a caller that does not care passes none.
    stacks: Callable[[], dict[str, dict]] = _no_stacks
    #: The console's own store, opened per read so no connection crosses a thread —
    #: a `sqlite3` connection belongs to the thread that made it, and a request runs
    #: on a worker. It is the one thing the console writes.
    events: Callable[[], sqlite3.Connection | None] = _no_store
    #: The task store to mirror read-only: a path (opened `mode=ro`) or a connection.
    #: The console reads it and never writes it.
    tasks: Callable[[], object | None] = _no_tasks
    #: Whether a prober exists to read at all. False for a replica or an export: the
    #: payload then says `not configured` rather than reporting an absent host.
    prober: bool = True

    @classmethod
    def from_working_tree(cls, ui_dir: pathlib.Path = DEFAULT_UI_DIR) -> Sources:
        return cls(
            snapshots=read_snapshots,
            statuses=fetch_prober_statuses,
            declaration_commit=read_declaration_commit,
            ui_dir=pathlib.Path(ui_dir),
            now=lambda: datetime.now(timezone.utc),
            stacks=stacks_decl.load,
            events=lambda: console_events.connect(),
            tasks=tasks.db_path,
        )


def read_snapshots(directory: pathlib.Path = SNAPSHOT_DIR) -> dict[str, dict]:
    """`{target: snapshot}` from the committed observation files.

    Keyed by the target inside the file rather than by the filename: `observe.py`
    writes both, and the file's own answer is the one that cannot disagree with it.
    A document written by a newer observer becomes a marker rather than a body: the
    console says it cannot read that target, and invents no findings about it.
    """
    found: dict[str, dict] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            snapshot = drift.load_snapshot(path)
        except drift.UnknownSnapshotVersion as refusal:
            found[path.stem] = {"target": path.stem, "unreadable": True,
                                "error": str(refusal)}
            continue
        found[snapshot["target"]] = snapshot
    return found


def read_declaration_commit(directory: pathlib.Path = REPO_ROOT) -> str | None:
    """The working tree's short commit, or `None` when git cannot say.

    A console naming the wrong revision is worse than one naming none, so an
    exported bundle or a tarball without git reports `None` and the interface says
    the revision is unknown rather than guessing at one.
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=directory, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    commit = result.stdout.strip()
    return commit or None


def fetch_prober_statuses(target: str = PROBER_TARGET,
                          url: str = PROBER_STATUSES_URL) -> tuple[list[dict] | None, str | None]:
    """The prober's statuses over the existing SSH relationship, or a short reason.

    The console holds no token and opens no port on a target: it asks the target that
    already runs the prober to `curl` its own loopback. Every failure — no ssh,
    curl's exit status, an answer that is not a list — becomes a reason, because the
    payload has to call the source unreadable rather than omit it.
    """
    command = [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", target,
        "curl", "-sf", "--max-time", str(PROBER_TIMEOUT_SECONDS), url,
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as failure:
        return None, f"ssh to {target} failed: {failure}"
    if result.returncode != 0:
        lines = (result.stderr or "").strip().splitlines()
        reason = f"ssh to {target} exited {result.returncode}"
        return None, f"{reason}: {lines[-1]}" if lines else reason
    try:
        entries = json.loads(result.stdout)
    except ValueError:
        return None, "the prober did not answer with JSON"
    if not isinstance(entries, list):
        return None, "the prober did not answer with a list of endpoints"
    return entries, None


# --------------------------------------------------------------------------- #
# the payloads, one per endpoint
# --------------------------------------------------------------------------- #

def _stamp(now: datetime) -> str:
    """The timestamp shape the fleet prints: second resolution, explicit offset."""
    return now.replace(microsecond=0).isoformat()


def fleet_payload(sources: Sources) -> dict:
    """The whole first paint: every node, every edge, every source's age."""
    now = sources.now()
    statuses, error = sources.statuses()
    return console_data.payload(
        snapshots=sources.snapshots(),
        statuses=statuses,
        statuses_error=error,
        declaration_commit=sources.declaration_commit(),
        stacks=sources.stacks(),
        coverage=read_coverage(sources),
        statuses_requested=sources.prober,
        now=now,
    )


def detail_payload(sources: Sources, target: str) -> dict:
    """One node, declaration beside observation. `KeyError` for an undeclared name."""
    now = sources.now()
    snapshots = sources.snapshots()
    statuses, _error = sources.statuses()
    body = console_data.detail(
        target,
        snapshots=snapshots,
        findings=console_data.comparisons(snapshots=snapshots, now=now),
        statuses=console_data.from_gatus(statuses, now=now) if statuses else None,
        now=now,
    )
    return {"schema_version": console_data.SCHEMA_VERSION,
            "generated_at": _stamp(now), **body}


def status_payload(sources: Sources) -> dict:
    """The prober's half of the payload, with the age of the fetch that produced it.

    An unreadable fetch keeps the source present, marked `unreadable` with its
    reason, and returns no entries: `absent` on a route means the prober has never
    seen it, which is a different fact from "we could not ask". Saying the first
    when the second is true is the lie this console exists not to tell.
    """
    now = sources.now()
    statuses, error = sources.statuses()
    normalised = (console_data.from_gatus(statuses, now=now) if statuses
                  else {"routes": [], "pushes": []})
    freshness = console_data.freshness(
        snapshots={},
        statuses={"fetched_at": _stamp(now)} if statuses else None,
        statuses_error=error,
        statuses_requested=sources.prober,
        now=now,
    )
    return {
        "schema_version": console_data.SCHEMA_VERSION,
        "generated_at": freshness["generated_at"],
        "freshness": freshness["sources"]["statuses"],
        "routes": normalised["routes"],
        "pushes": normalised["pushes"],
    }


def meta_payload(sources: Sources) -> dict:
    """What a client needs before it trusts any other answer: version, commit, limits.

    The declaration is validated here rather than assumed: a client reads this
    payload first, and "the declaration contradicts itself" is the one fact that
    makes every other answer provisional. It never raises — the metadata is what
    a caller reads *because* something looks wrong, so it has to answer with the
    fault instead of replacing it with a 500.
    """
    try:
        surface.validate()
        declaration = {"commit": sources.declaration_commit(), "valid": True, "error": None}
    except surface.InventoryError as fault:
        declaration = {"commit": sources.declaration_commit(), "valid": False,
                       "error": str(fault)}
    return {
        "schema_version": console_data.SCHEMA_VERSION,
        "generated_at": _stamp(sources.now()),
        "declaration": declaration,
        "thresholds": {
            "snapshot_seconds": console_data.SNAPSHOT_STALE_SECONDS,
            "status_seconds": console_data.STATUS_STALE_SECONDS,
            "route_result_seconds": console_data.ROUTE_RESULT_STALE_SECONDS,
        },
        "ui": {
            "built": (sources.ui_dir / "index.html").is_file(),
            "dir": str(sources.ui_dir),
        },
        "dashboard": {
            "built": (sources.dashboard_dir / "index.html").is_file(),
            "dir": str(sources.dashboard_dir),
            "mount": "/dashboard/",
        },
    }


# --------------------------------------------------------------------------- #
# the feed and the schedule
# --------------------------------------------------------------------------- #

@contextlib.contextmanager
def _store(sources: Sources):
    """The console's store for one read, closed after; `None` when none is wired.

    A connection per read, because a `sqlite3` connection belongs to the thread that
    made it and a request handler runs on a worker. Reading the store opens a local
    file and never a target, and it never refreshes — the tick does that, so a request
    says what the store holds rather than changing it.
    """
    conn = sources.events()
    try:
        yield conn
    finally:
        if conn is not None:
            conn.close()


def read_coverage(sources: Sources) -> dict | None:
    """The store's coverage, or `None` when this bundle wires no store.

    A fresh store reports its own creation and `last_refresh: null`; it is never
    refreshed on read, so "never refreshed" is a fact the first paint can carry.
    """
    with _store(sources) as conn:
        if conn is None:
            return None
        return console_events.coverage(conn, sources.now())


def read_events(sources: Sources) -> tuple[dict | None, list[dict]]:
    """`(coverage, events)`, oldest-first, read once on one connection."""
    with _store(sources) as conn:
        if conn is None:
            return None, []
        coverage = console_events.coverage(conn, sources.now())
        rows = conn.execute(
            "SELECT at, kind, target, subject, detail, resolution, source, ref "
            "FROM event ORDER BY id"
        ).fetchall()
    return coverage, [dict(row) for row in rows]


def events_payload(sources: Sources, *, since=None, until=None, target=None, kind=None,
                   limit: int = console_data.EVENT_LIMIT) -> dict:
    """The feed: the store's transitions, the window asked for, and the coverage."""
    coverage, events = read_events(sources)
    body = console_data.events_payload(events, coverage, since=since, until=until,
                                       target=target, kind=kind, limit=limit)
    return {"schema_version": console_data.SCHEMA_VERSION,
            "generated_at": _stamp(sources.now()), **body}


def schedule_payload(sources: Sources) -> dict:
    """The schedule: every job a snapshot reports, judged by `drift`'s own limit."""
    jobs = console_data.schedule_payload(sources.snapshots())
    return {"schema_version": console_data.SCHEMA_VERSION,
            "generated_at": _stamp(sources.now()),
            "jobs": jobs,
            "overdue": sum(1 for job in jobs if job["overdue"])}


# --------------------------------------------------------------------------- #
# the refresh tick
# --------------------------------------------------------------------------- #

def refresh_once(sources: Sources, *, refresh=console_events.refresh) -> bool:
    """One refresh on its own connection; `False` when no store is wired.

    The only writer of the console's store: it opens a connection, reads the sources,
    diffs the store and commits, then closes. Nothing else in the service writes, so
    the endpoints stay read-only and a request never refreshes.
    """
    conn = sources.events()
    if conn is None:
        return False
    try:
        refresh(sources, conn, sources.now())
    finally:
        conn.close()
    return True


class RefreshTick:
    """One refresh at startup, then one every `interval` seconds.

    A small object rather than a closure, so a test can drive `once()` directly, count
    the ticks and stop the loop without waiting a minute for the next one — the
    service starts it on startup and stops it on shutdown, and nothing else reaches it.
    """

    def __init__(self, sources: Sources, *, interval: float = DEFAULT_REFRESH_INTERVAL,
                 refresh=console_events.refresh):
        self.sources = sources
        self.interval = interval
        self._refresh = refresh
        self._stopped = asyncio.Event()
        self.ticks = 0

    def once(self) -> bool:
        """One synchronous refresh; `True` when a store was written to."""
        if not refresh_once(self.sources, refresh=self._refresh):
            return False
        self.ticks += 1
        return True

    @property
    def stopped(self) -> bool:
        """Whether the loop has been asked to stop — what a test asserts on exit."""
        return self._stopped.is_set()

    async def run(self) -> None:
        self.once()
        while not self._stopped.is_set():
            try:
                await asyncio.wait_for(self._stopped.wait(), timeout=self.interval)
            except asyncio.TimeoutError:
                self.once()

    async def stop(self) -> None:
        self._stopped.set()


# --------------------------------------------------------------------------- #
# the bind guard
# --------------------------------------------------------------------------- #

def is_loopback(host: str) -> bool:
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def bind_refusal(host: str, *, allow_exposed: bool) -> str | None:
    """The reason not to bind `host`, or `None` when binding it is not an exposure."""
    if allow_exposed or is_loopback(host):
        return None
    return f"refusing to bind {host}: {EXPOSURE_RULE}"


# --------------------------------------------------------------------------- #
# the app
# --------------------------------------------------------------------------- #

def create_app(sources: Sources, *, api_only: bool = False,
               refresh_interval: float = DEFAULT_REFRESH_INTERVAL) -> FastAPI:
    """The service: seven reads, one refusal, and the built interface.

    `sources` is injected rather than constructed here, so a test hands in a dict
    and a fixed clock. `api_only` skips the interface entirely; without it a
    missing build is an error, because an empty page teaches the operator that the
    fleet is empty.

    `refresh_interval` is the tick's cadence, injectable so a test can stop the loop
    without waiting a minute. The tick itself lives on `app.state.refresh_tick`, and
    runs from startup to shutdown.
    """
    index = sources.ui_dir / "index.html"
    if not api_only and not index.is_file():
        raise BuildMissing(
            f"no interface build at {index} — run `cd ui && bun run build`, or pass "
            f"--api-only to serve the API alone"
        )

    tick = RefreshTick(sources, interval=refresh_interval)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        # One refresh at startup, then every `interval`; one task, single worker. The
        # shutdown path sets the stop event and reaps the task, so a test that enters
        # the app leaves no loop behind.
        running = asyncio.create_task(tick.run())
        try:
            yield
        finally:
            await tick.stop()
            running.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running

    # No interactive docs page: the SPA is the interface, and a second HTML surface
    # that renders other people's JavaScript is a page nobody reviewed. The OpenAPI
    # document stays, because the later MCP projection reads it.
    app = FastAPI(title="fleet console", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.refresh_tick = tick

    @app.middleware("http")
    async def read_only(request, call_next):
        if request.method in WRITE_METHODS and request.url.path.startswith("/api/"):
            return JSONResponse(
                {"detail": REFUSAL, "schema_version": console_data.SCHEMA_VERSION},
                status_code=405,
            )
        return await call_next(request)

    @app.get("/api/health")
    def health() -> dict:
        # Deliberately touches no source: a probe that loads the fleet is a probe
        # that disturbs the thing it probes, and this is the one endpoint something
        # else may call on a timer.
        return {"status": "ok", "schema_version": console_data.SCHEMA_VERSION}

    @app.get("/api/meta")
    def meta() -> dict:
        return meta_payload(sources)

    @app.get("/api/fleet")
    def fleet() -> dict:
        return fleet_payload(sources)

    @app.get("/api/status")
    def status() -> dict:
        return status_payload(sources)

    @app.get("/api/events")
    def events(since: str | None = None, until: str | None = None,
               target: str | None = None, kind: str | None = None,
               limit: int = console_data.EVENT_LIMIT) -> dict:
        # A read of the store, never a refresh: the tick is what writes, and this
        # answers what the store holds even when that is nothing at all.
        return events_payload(sources, since=since, until=until, target=target,
                              kind=kind, limit=limit)

    @app.get("/api/schedule")
    def schedule() -> dict:
        return schedule_payload(sources)

    @app.get("/api/nodes/{target}")
    def node(target: str) -> Response:
        try:
            return detail_payload(sources, target)
        except KeyError:
            return JSONResponse(
                {"detail": f"unknown target {target!r}: /api/nodes serves a declared target",
                 "schema_version": console_data.SCHEMA_VERSION},
                status_code=404,
            )

    if not api_only:
        # The dashboard mounts first: FastAPI answers in registration order, and the
        # console's own catch-all below would otherwise swallow `/dashboard/…`. It is
        # mounted only when it was built — the console is complete without it — and it
        # is served from the same origin as the API it reads, so no address is declared.
        if (sources.dashboard_dir / "index.html").is_file():
            built_dashboard = sources.dashboard_dir.resolve()

            @app.get("/dashboard", include_in_schema=False)
            @app.get("/dashboard/{path:path}", include_in_schema=False)
            def dashboard_interface(path: str = "") -> Response:
                candidate = (built_dashboard / path).resolve()
                if path and candidate.is_file() and candidate.is_relative_to(built_dashboard):
                    return FileResponse(candidate)
                # A client route: the dashboard decides what it means, so the shell answers.
                return FileResponse(sources.dashboard_dir / "index.html")

        built = sources.ui_dir.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def interface(path: str) -> Response:
            # `/api/` never falls back to HTML: an unknown endpoint is a 404 a script
            # can read, not the interface answering 200 with a page.
            if path == "api" or path.startswith("api/"):
                return JSONResponse(
                    {"detail": f"no such endpoint: /{path}",
                     "schema_version": console_data.SCHEMA_VERSION},
                    status_code=404,
                )
            candidate = (built / path).resolve()
            if path and candidate.is_file() and candidate.is_relative_to(built):
                return FileResponse(candidate)
            # A client route: the SPA decides what it means, so the shell is the answer.
            return FileResponse(index)

    return app


# --------------------------------------------------------------------------- #
# the verbs
# --------------------------------------------------------------------------- #

def serve(args, *, run=uvicorn.run) -> int:
    """Guard the bind, assemble the sources, hand the app to uvicorn."""
    refusal = bind_refusal(args.host, allow_exposed=args.allow_exposed)
    if refusal:
        print(f"console_server: {refusal}", file=sys.stderr)
        return 2
    sources = Sources.from_working_tree(ui_dir=args.ui_dir)
    if args.no_prober:
        # A replica, or any instance with no prober behind it: read nothing and say
        # nothing, rather than reporting an unreachable host as an alarm.
        sources = replace(sources, prober=False, statuses=lambda: ([], None))
    try:
        app = create_app(sources, api_only=args.api_only)
    except BuildMissing as missing:
        print(f"console_server: {missing}", file=sys.stderr)
        return 2
    run(app, host=args.host, port=args.port)
    return 0


def _frozen(sources: Sources) -> Sources:
    """Read each source once, so one export describes one moment rather than six.

    A bundle is read offline, where nothing can be re-fetched: a fleet file and a
    node file that disagree about when the prober answered would be two answers to
    one question, which is the thing this API exists to prevent.

    `tasks` is frozen with the other sources; `events` is passed through, because it
    opens a connection per read and a cached connection would be closed by its first
    reader. The export refreshes the store once and nothing else writes it, so the
    feed and its coverage are the feed at export time all the same.
    """
    read: dict = {}

    def once(key, loader):
        if key not in read:
            read[key] = loader()
        return read[key]

    return Sources(
        snapshots=lambda: once("snapshots", sources.snapshots),
        statuses=lambda: once("statuses", sources.statuses),
        declaration_commit=lambda: once("commit", sources.declaration_commit),
        ui_dir=sources.ui_dir,
        now=lambda: once("now", sources.now),
        stacks=lambda: once("stacks", sources.stacks),
        events=sources.events,
        tasks=lambda: once("tasks", sources.tasks),
    )


def export(destination: pathlib.Path, sources: Sources) -> int:
    """Write the API's answers and the built interface as one static directory.

    Every read endpoint is exported, `nodes/<target>.json` included: the interface
    fetches a node's detail from `/api/nodes/{target}`, so a bundle without those
    files has a complete first paint and a dead detail panel. The feed is refreshed
    exactly once before the freeze, so `events.json` is the feed at export time and
    the coverage it carries is that moment's. The bundle is the console minus the
    loopback, so it is stale the moment it is written — which is why every payload
    carries the `generated_at` it was served with.
    """
    if not (sources.ui_dir / "index.html").is_file():
        print(f"console_server: no interface build at {sources.ui_dir} — "
              f"run `cd ui && bun run build`", file=sys.stderr)
        return 2

    frozen = _frozen(sources)
    destination.mkdir(parents=True, exist_ok=True)
    refresh_once(frozen)

    fleet = fleet_payload(frozen)
    for name, payload in {"fleet.json": fleet, "status.json": status_payload(frozen)}.items():
        (destination / name).write_text(json.dumps(payload, indent=2) + "\n")

    # The feed and the schedule beside the first paint, frozen with the coverage they
    # had at export time: a bundle read offline is not blind to what changed before it
    # was written.
    for name, payload in {"events.json": events_payload(frozen),
                          "schedule.json": schedule_payload(frozen)}.items():
        (destination / name).write_text(json.dumps(payload, indent=2) + "\n")

    nodes = destination / "nodes"
    nodes.mkdir(parents=True, exist_ok=True)
    declared = [node["target"] for node in fleet["nodes"] if not node["external"]]
    for target in declared:
        (nodes / f"{target}.json").write_text(
            json.dumps(detail_payload(frozen, target), indent=2) + "\n")

    shutil.copytree(sources.ui_dir, destination, dirs_exist_ok=True)
    print(f"exported {destination}: fleet.json, status.json, events.json, schedule.json, "
          f"nodes/ ({len(declared)}) and the interface from {sources.ui_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="console_server.py",
        description="Serve the fleet console: the declaration, the observations, drift "
                    "and the prober's statuses as JSON and as the built interface. "
                    "Read-only, and bound to loopback unless told otherwise.",
    )
    parser.add_argument("command", nargs="?", default="serve", choices=("serve", "export"),
                        help="serve the console (default), or write it as static files")
    parser.add_argument("directory", nargs="?", type=pathlib.Path,
                        help="export: where fleet.json, status.json, nodes/ and the "
                             "interface go")
    parser.add_argument("--host", default=DEFAULT_HOST,
                        help=f"bind address (default {DEFAULT_HOST}; a non-loopback one "
                             f"needs --allow-exposed)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"bind port (default {DEFAULT_PORT})")
    parser.add_argument("--ui-dir", type=pathlib.Path, default=DEFAULT_UI_DIR,
                        help=f"the built interface (default {DEFAULT_UI_DIR.relative_to(REPO_ROOT)})")
    parser.add_argument("--api-only", action="store_true",
                        help="serve the API without the interface, and without needing a build")
    parser.add_argument("--no-prober", action="store_true",
                        help="read no prober: for a replica or an export, where there is none")
    parser.add_argument("--allow-exposed", action="store_true",
                        help="bind a non-loopback address deliberately; see the exposure rule")
    return parser


def main(argv=None, *, run=uvicorn.run) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "export":
        if args.directory is None:
            print("console_server: export needs a directory to write to", file=sys.stderr)
            return 2
        return export(args.directory, Sources.from_working_tree(ui_dir=args.ui_dir))
    return serve(args, run=run)


if __name__ == "__main__":
    raise SystemExit(main())
