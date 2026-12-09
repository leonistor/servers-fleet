"""The console's projection: the fleet in the vocabulary the interface renders.

Pure by design, like `caddyfile.py`, `backup_scope.py` and `monitor_config.py`:
every function takes the declaration, the observations and the prober's statuses
as arguments and returns data. Nothing here reads a file, opens a socket, or asks
the clock for the time — `now` is always passed in — which is what makes the
interesting half testable with `unittest` and no fixtures on disk.

Four ideas are the whole module:

    health      one word per node, with drift first. `contradicted` (the
                observation disagrees with the declaration), `silent` (expected
                evidence is missing: no capture, no heartbeat, no successful
                probe), `degraded` (true but with a clock on it), `ok`.
    freshness   every source carries an age and whether it is stale against a
                declared threshold. A console that shows two-day-old observations
                as "now" teaches the operator to trust stale numbers.
    edges       derived from the declaration, never drawn: routes, captures and
                the mirror dependency. Hostnames live inside a node.
    absence     a declared push endpoint the prober has never seen is a fact, so
                it is rendered as `absent` rather than as a missing entry.

Two projections read the console's own store rather than a target — `events_payload`
(the feed, filtered to a window) and `schedule_payload` (every scheduled job beside
the limit `drift.py` already applies). Both take their inputs as arguments, so the
module stays pure: the caller opens the store, and nothing here does.

The thresholds are not restated where the fleet already has one: backup and
mirror ages import `drift`'s limits and `monitor_config`'s heartbeat intervals, so
the console cannot disagree with `drift.py` or the alerts about what is stale.

    import console_data
    payload = console_data.payload(snapshots={...}, statuses=[...])
"""

from __future__ import annotations

from datetime import datetime, timezone

import drift
import monitor_config
import surface

#: Bumped when a field changes meaning, so a script or the later MCP projection
#: can refuse a payload it does not understand.
SCHEMA_VERSION = 1

#: `observe.py` is the only writer of a snapshot, and a day is the interval at
#: which its facts change meaning.
SNAPSHOT_STALE_SECONDS = 24 * 3600

#: The prober's own data is fetched per request; five minutes is a fetch failure,
#: not a slow fleet.
STATUS_STALE_SECONDS = 5 * 60

#: A single probe older than this is a stalled prober rather than a slow site.
ROUTE_RESULT_STALE_SECONDS = 10 * 60

#: Pending work is `degraded`, not broken.
DEGRADED_DISK_PERCENT = 85
DEGRADED_CERTIFICATE_DAYS = 14

OK = "ok"
DEGRADED = "degraded"
SILENT = "silent"
CONTRADICTED = "contradicted"

#: Lowest first: the node's state is the highest severity it carries.
SEVERITY = {OK: 0, DEGRADED: 1, SILENT: 2, CONTRADICTED: 3}

#: Findings that mean the observation contradicts the declaration. `unrendered`
#: is `unbacked` one step further along: declared, then never rendered.
CONTRADICTING_CATEGORIES = frozenset(
    {"undeclared", "missing", "exposed", "unbacked", "unrendered"}
)

#: The two synthetic nodes the topology draws around the fleet.
INTERNET = "internet"
REPOSITORY = "repository"

PUSH_KINDS = ("backup", "host", "security")


def _now(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _parse(value: str | None) -> datetime | None:
    """An ISO timestamp, with the `Z` suffix gatus prints and naive values read as UTC."""
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return _parse_naive(parsed)


def _parse_naive(parsed: datetime) -> datetime:
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def age_seconds(value: str | None, now: datetime) -> int | None:
    parsed = _parse(value)
    if parsed is None:
        return None
    return max(0, int((now - parsed).total_seconds()))


def _age(value: str | None, now: datetime) -> str | None:
    """A compact human age: the interface prints this, so it is computed once."""
    seconds = age_seconds(value, now)
    if seconds is None:
        return None
    if seconds < 90:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 90:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h"
    return f"{hours // 24}d"


def _interval_seconds(text: str) -> int:
    """`26h`/`30m`/`45s` as seconds — the shape `monitor_config` declares."""
    unit = text[-1]
    value = int(text[:-1])
    return value * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


# --------------------------------------------------------------------------- #
# the prober's payload
# --------------------------------------------------------------------------- #

def from_gatus(endpoints, *, routes=None, targets=None, now=None) -> dict:
    """Normalise `/api/v1/endpoints/statuses` into the console's status entries.

    The bones are the *declared* endpoints, not the ones gatus returned: an
    external endpoint that has never pushed is exactly what "the backup never
    ran" looks like, and a list built from the response would silently drop it.

    Verified against the live prober (2026-11-12): an entry is
    `{name, group, key, results: [{duration, success, timestamp}]}`, keyed
    `<group>_<name>` for push endpoints.
    """
    routes = surface.ROUTES if routes is None else routes
    targets = surface.TARGETS if targets is None else targets
    now = _now(now)

    by_key = {entry.get("key"): entry for entry in (endpoints or []) if entry.get("key")}
    by_name: dict = {}
    for entry in endpoints or []:
        by_name.setdefault(entry.get("name"), entry)

    route_entries = []
    for route in routes:
        entry = by_name.get(route["host"])
        route_entries.append(_status_entry(
            entry, now,
            name=route["host"], target=route["target"], kind="route",
            stale_after=ROUTE_RESULT_STALE_SECONDS,
        ))

    push_entries = []
    for target in targets:
        for kind in PUSH_KINDS:
            published = monitor_config.external_endpoints((target,), targets)[PUSH_KINDS.index(kind)]
            entry = by_key.get(monitor_config.push_key(target, kind))
            push_entries.append(_status_entry(
                entry, now,
                name=kind, target=target, kind=f"push:{kind}",
                stale_after=_interval_seconds(published["heartbeat"]),
            ))

    return {"routes": route_entries, "pushes": push_entries}


def _status_entry(entry, now, *, name, target, kind, stale_after) -> dict:
    results = (entry or {}).get("results") or []
    last = results[-1] if results else None
    timestamp = last.get("timestamp") if last else None
    age = age_seconds(timestamp, now)
    if last is None:
        state = "absent"
    elif age is not None and age > stale_after:
        state = "stale"
    elif last.get("success"):
        state = "ok"
    else:
        state = "failed"
    return {
        "name": name,
        "target": target,
        "kind": kind,
        "state": state,
        "success": bool(last.get("success")) if last else None,
        "last_result": timestamp,
        "age_seconds": age,
        "age": _age(timestamp, now),
        "stale_after_seconds": stale_after,
    }


# --------------------------------------------------------------------------- #
# health
# --------------------------------------------------------------------------- #

def health(*, findings, snapshot=None, pushes=(), routes=(), now=None) -> dict:
    """One word, plus the reasons, with the design's precedence.

    The order is the whole judgement: a contradiction about what exists outranks
    an absence, which outranks pending work, which outranks silence about
    everything being fine.
    """
    reasons: list[dict] = []
    state = OK

    def raise_to(candidate: str, detail: str, category: str = "") -> None:
        nonlocal state
        reasons.append({"state": candidate, "detail": detail, "category": category})
        if SEVERITY[candidate] > SEVERITY[state]:
            state = candidate

    for finding in findings:
        category = finding.get("category", "")
        if category in CONTRADICTING_CATEGORIES:
            raise_to(CONTRADICTED, finding.get("detail", ""), category)

    if snapshot is None:
        raise_to(SILENT, "no observation — run observe.py for this target", "unobserved")
    else:
        for finding in findings:
            if finding.get("category") == "stale":
                raise_to(SILENT, finding.get("detail", ""), "stale")

    for push in pushes:
        if push["state"] == "absent":
            raise_to(SILENT, f"no {push['name']} heartbeat has ever arrived", "absent")
        elif push["state"] == "stale":
            raise_to(SILENT, f"no {push['name']} heartbeat for {push['age']}", "stale")
        elif push["state"] == "failed":
            raise_to(SILENT, f"the last {push['name']} report was a failure", "failed")

    for route in routes:
        if route["state"] == "failed":
            raise_to(SILENT, f"{route['name']} did not answer successfully", "probe")
        elif route["state"] == "stale":
            raise_to(SILENT, f"{route['name']} has not been probed for {route['age']}", "probe")
        elif route["state"] == "absent":
            raise_to(SILENT, f"{route['name']} has never been probed", "probe")

    if snapshot is not None:
        if snapshot.get("reboot_required"):
            raise_to(DEGRADED, "a reboot is pending", "reboot")
        upgradable = snapshot.get("upgradable") or []
        if upgradable:
            raise_to(DEGRADED, f"{len(upgradable)} package(s) upgradable", "upgrades")
        disk = snapshot.get("disk_used_percent")
        if isinstance(disk, (int, float)) and disk >= DEGRADED_DISK_PERCENT:
            raise_to(DEGRADED, f"disk {disk}% used", "disk")
        for finding in findings:
            if finding.get("category") == "security":
                raise_to(DEGRADED, finding.get("detail", ""), "security")

    return {"state": state, "reasons": reasons}


# --------------------------------------------------------------------------- #
# backup
# --------------------------------------------------------------------------- #

def backup_state(snapshot, now=None) -> dict:
    """The capture record, judged by `drift`'s own limit rather than a second one.

    Manual and scheduled recency are reported separately on purpose. A manual
    capture that succeeded an hour ago and a timer that has not fired for two days
    are two facts, and the one that matters about a schedule is the schedule —
    `drift` reports the timer, `health` combines both, and a single `state` that
    hid one behind the other would be the console lying by omission.

    Ages are measured at `collected_at`, the way `drift.py` measures them, and not
    at `now`: the record is what the target said when it was observed, and it does not
    decay into a failure as the observation ages. An 84-hour-old snapshot of a
    healthy target is old evidence, not a broken backup — the node carries the
    observation's own age beside these figures, and `freshness` flags it at 24
    hours, which is the reader's cue that the numbers are as of then.
    """
    moment = _parse((snapshot or {}).get("collected_at")) or _now(now)
    now = moment
    entry = (snapshot or {}).get("backup") or {}
    # The durable copy holder captures nothing by design (its `/etc` is rendered
    # from this repository), so its health is the copy's — the same substitution
    # `drift.backup_findings(is_durable_copy=True)` makes, read the same way.
    target = (snapshot or {}).get("target")
    holder = target is not None and target == surface.durable_copy_target()
    second_copy = entry.get("second_copy") or {}
    judged = second_copy if holder else entry
    limit = (drift.DEFAULT_MAX_SECOND_COPY_AGE_HOURS if holder
             else drift.DEFAULT_MAX_BACKUP_AGE_HOURS)
    limit_seconds = limit * 3600
    scheduled_entry = {} if holder else (entry.get("scheduled") or {})

    last = judged.get("last_pass") if holder else entry.get("last_success")
    age = age_seconds(last, now)
    if not judged:
        state = "unrecorded"
    elif age is None or age > limit_seconds:
        state = "silent"
    else:
        state = "ok"

    scheduled_last = scheduled_entry.get("last_pass")
    scheduled_age = age_seconds(scheduled_last, now)
    if not scheduled_entry:
        scheduled_state = "unrecorded"
    elif scheduled_age is None or scheduled_age > limit_seconds:
        scheduled_state = "silent"
    else:
        scheduled_state = "ok"

    return {
        "state": state,
        "last_success": last,
        "age_seconds": age,
        "age": _age(last, now),
        "limit_hours": limit,
        "scheduled_state": scheduled_state,
        "scheduled_last_pass": scheduled_last,
        "scheduled_age_seconds": scheduled_age,
        "scheduled_age": _age(scheduled_last, now),
        # How long after an attempt the next one is due, from the declaration the
        # alerting uses — the dead-man's switch needs a "next", not only a "last".
        "heartbeat_hours": _interval_seconds(monitor_config.BACKUP_HEARTBEAT) // 3600,
        "result": entry.get("result"),
        "error": entry.get("error"),
        "bytes_added": entry.get("bytes_added"),
        "scheduled": entry.get("scheduled"),
        "check": entry.get("check"),
        "drill": entry.get("drill"),
        "durable_copy": holder,
        "second_copy": second_copy if holder else None,
        "checked_at": second_copy.get("checked_at") if holder else None,
    }


# --------------------------------------------------------------------------- #
# freshness
# --------------------------------------------------------------------------- #

def freshness(*, snapshots, statuses=None, statuses_error=None, declaration_commit=None,
              statuses_requested: bool = True, now=None) -> dict:
    """Every source with an age and a stale flag, and one summary for the banner."""
    now = _now(now)
    per_target = {}
    for target, snapshot in snapshots.items():
        collected = (snapshot or {}).get("collected_at")
        age = age_seconds(collected, now)
        attempt = (snapshot or {}).get("last_attempt")
        unreadable = (snapshot or {}).get("unreadable", False)
        per_target[target] = {
            "collected_at": collected,
            "age_seconds": age,
            "age": _age(collected, now),
            "stale": age is None or age > SNAPSHOT_STALE_SECONDS,
            # What the last attempt did, and whether this reader could read the
            # document at all: a target nobody could look at is not a fresh target.
            "last_attempt": attempt,
            "unreachable": bool(attempt and attempt.get("ok") is False),
            "unreadable": unreadable,
            "error": (snapshot or {}).get("error"),
        }

    if statuses_error:
        status = {"state": "unreadable", "error": statuses_error,
                  "fetched_at": None, "age_seconds": None, "age": None}
    elif statuses is None and not statuses_requested:
        # This instance reads no prober at all — a replica, or an export — which is a
        # different fact from "asked, and could not read": neither an alarm nor a gap.
        status = {"state": "not configured", "error": None,
                  "fetched_at": None, "age_seconds": None, "age": None}
    elif statuses is None:
        status = {"state": "unreadable", "error": "not requested",
                  "fetched_at": None, "age_seconds": None, "age": None}
    else:
        fetched = statuses.get("fetched_at")
        age = age_seconds(fetched, now)
        stale = age is None or age > STATUS_STALE_SECONDS
        status = {"state": "stale" if stale else "fresh", "error": None,
                  "fetched_at": fetched, "age_seconds": age, "age": _age(fetched, now)}

    ages = [entry["age_seconds"] for entry in per_target.values() if entry["age_seconds"] is not None]
    snapshots_source = {
        "state": "stale" if any(entry["stale"] for entry in per_target.values()) else "fresh",
        "stale": any(entry["stale"] for entry in per_target.values()),
        "newest_age_seconds": min(ages) if ages else None,
        "oldest_age_seconds": max(ages) if ages else None,
        "newest_age": _age(_iso(now, min(ages)), now) if ages else None,
        "oldest_age": _age(_iso(now, max(ages)), now) if ages else None,
        "targets": per_target,
    }

    sources = {
        # A file in the working tree: it cannot be stale, but which revision it is
        # decides whether the console is describing the fleet you think it is.
        "declaration": {"state": "current", "commit": declaration_commit,
                        "age_seconds": None, "age": None, "stale": False},
        "snapshots": snapshots_source,
        "statuses": status,
    }
    stale = bool(snapshots_source["stale"]) or status["state"] != "fresh"
    return {"generated_at": _iso(now, 0), "stale": stale,
            "thresholds": {"snapshot_seconds": SNAPSHOT_STALE_SECONDS,
                           "status_seconds": STATUS_STALE_SECONDS},
            "sources": sources}


def _iso(now: datetime, age: int | None) -> str:
    """The timestamp `age` seconds before `now`, in the shape the fleet uses."""
    from datetime import timedelta

    return (now - timedelta(seconds=age or 0)).replace(microsecond=0).isoformat()


# --------------------------------------------------------------------------- #
# edges and nodes
# --------------------------------------------------------------------------- #

def edges(*, targets=None, routes=None, backup=None, deployments=None) -> list[dict]:
    """Derived relationships only: internet→target, target→repository, target→mirror."""
    targets = surface.TARGETS if targets is None else targets
    routes = surface.ROUTES if routes is None else routes
    backup = surface.BACKUP if backup is None else backup
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    mirror = surface.mirror_target(targets)

    result = []
    for target in targets:
        hosts = [route["host"] for route in routes if route["target"] == target]
        if hosts:
            result.append({
                "from": INTERNET, "to": target, "kind": "routes",
                "label": f"{len(hosts)} host{'s' if len(hosts) != 1 else ''}",
            })

    for target in targets:
        captures = _capture_count(target, deployments, backup)
        if captures:
            result.append({
                "from": target, "to": REPOSITORY, "kind": "capture",
                "label": f"{captures} capture{'s' if captures != 1 else ''}",
            })

    if mirror:
        for target in targets:
            if target != mirror:
                result.append({
                    "from": target, "to": mirror, "kind": "mirror",
                    "label": "restic copy",
                })
    return result


def _capture_count(target, deployments, backup, fleet_captures=None) -> int:
    fleet_captures = surface.FLEET_CAPTURES if fleet_captures is None else fleet_captures
    count = sum(1 for entry in fleet_captures
                if entry.get("target") in (None, target))
    for name, entry in backup.items():
        if deployments.get(name, {}).get("target") != target:
            continue
        count += len(entry.get("captures") or [])
        shared = entry.get("shared_with")
        if shared and deployments.get(shared, {}).get("target") == target:
            # Counted once, on the deployment that takes it.
            continue
    return count


def nodes(*, targets=None, routes=None, deployments=None, data=None, backup=None,
          snapshots=None, findings=None, statuses=None, now=None) -> list[dict]:
    """One entry per declared target, with health and the facts behind it."""
    targets = surface.TARGETS if targets is None else targets
    routes = surface.ROUTES if routes is None else routes
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    snapshots = snapshots or {}
    findings = findings or {}
    now = _now(now)
    mirror = surface.mirror_target(targets)

    result = []
    for name, target in targets.items():
        snapshot = snapshots.get(name)
        target_findings = findings.get(name, [])
        target_routes = [entry for entry in (statuses or {}).get("routes", [])
                         if entry["target"] == name]
        target_pushes = [entry for entry in (statuses or {}).get("pushes", [])
                         if entry["target"] == name]
        judgement = health(findings=target_findings, snapshot=snapshot,
                           pushes=target_pushes, routes=target_routes, now=now)
        capture = backup_state(snapshot, now)

        declared_names = sorted(n for n, d in deployments.items() if d["target"] == name)
        result.append({
            "target": name,
            "risk": target.get("risk"),
            "role": target.get("role"),
            "provider": target.get("provider"),
            "os": target.get("os"),
            "arch": target.get("arch"),
            "resources": target.get("resources"),
            "address": target.get("address"),
            "mirror": name == mirror,
            "external": False,
            "measured": True,
            "health": judgement["state"],
            "reasons": judgement["reasons"],
            "deployments": declared_names,
            "routes": sorted(route["host"] for route in routes if route["target"] == name),
            "backup": capture,
            "statuses": {
                "routes": [_status_summary(entry) for entry in target_routes],
                "pushes": [_status_summary(entry) for entry in target_pushes],
            },
            "observation": {
                "collected_at": (snapshot or {}).get("collected_at"),
                "age_seconds": age_seconds((snapshot or {}).get("collected_at"), now),
                "age": _age((snapshot or {}).get("collected_at"), now),
                "disk_used_percent": (snapshot or {}).get("disk_used_percent"),
                "reboot_required": (snapshot or {}).get("reboot_required"),
                "upgradable": (snapshot or {}).get("upgradable") or [],
                "kernel": (snapshot or {}).get("kernel"),
            },
            "findings": {
                "total": len(target_findings),
                "by_category": _count_by_category(target_findings),
            },
        })

    for synthetic in _externals(targets, routes, deployments, backup):
        result.append(synthetic)
    return result


def _externals(targets, routes, deployments, backup) -> list[dict]:
    """The two nodes that are not targets, so the topology is one list.

    They carry the same keys as a target, empty where the idea does not apply, so
    the interface has one node type rather than a union it has to narrow.
    """
    internets = [route["host"] for route in routes]
    captures = sum(_capture_count(name, deployments, backup) for name in targets)

    def external(name, role, resources, hosts=()):
        return {
            "target": name, "external": True, "mirror": False, "risk": "external",
            # Not a target, so not a measurement: `ok` here would be a default
            # pretending to be an observation, and "NOT MEASURED" is the truth.
            "health": None, "measured": False, "reasons": [], "provider": None,
            "role": role,
            "os": None, "arch": None, "resources": resources, "address": None,
            "deployments": [], "routes": sorted(hosts),
            "backup": None,
            "statuses": {"routes": [], "pushes": []},
            "observation": {"collected_at": None, "age_seconds": None, "age": None,
                            "disk_used_percent": None, "reboot_required": None,
                            "upgradable": [], "kernel": None},
            "findings": {"total": 0, "by_category": {}},
        }

    return [
        external(INTERNET, "every declared public hostname",
                 f"{len(internets)} hostnames", internets),
        external(REPOSITORY, "restic repository, off-box, the only copy",
                 f"{captures} captures"),
    ]


def _count_by_category(findings) -> dict:
    counts: dict = {}
    for finding in findings:
        category = finding.get("category", "unknown")
        counts[category] = counts.get(category, 0) + 1
    return counts


def _status_summary(entry: dict) -> dict:
    return {key: entry[key] for key in
            ("name", "state", "success", "last_result", "age", "age_seconds", "stale_after_seconds")}


# --------------------------------------------------------------------------- #
# node detail
# --------------------------------------------------------------------------- #

def detail(target, *, targets=None, routes=None, deployments=None, data=None,
           backup=None, snapshots=None, findings=None, statuses=None,
           env_files=None, host_env_files=None, fleet_captures=None, now=None) -> dict:
    """One node, with the declaration beside the observation.

    Where the declaration and the snapshot describe the same thing — a unit, a
    served hostname, a capture path, a secret file — they are put next to each
    other, because the contradiction is the information.
    """
    targets = surface.TARGETS if targets is None else targets
    routes = surface.ROUTES if routes is None else routes
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    backup = surface.BACKUP if backup is None else backup
    env_files = surface.ENV_FILES if env_files is None else env_files
    host_env_files = surface.HOST_ENV_FILES if host_env_files is None else host_env_files
    fleet_captures = surface.FLEET_CAPTURES if fleet_captures is None else fleet_captures
    now = _now(now)

    if target not in targets:
        raise KeyError(f"unknown target {target!r}")

    declared = targets[target]
    snapshot = (snapshots or {}).get(target)
    observed_units = (snapshot or {}).get("units") or {}
    served = (snapshot or {}).get("served_hosts") or []
    observed_env = (snapshot or {}).get("env_files") or {}

    declared_deployments = []
    declared_routes = []
    declared_captures = []
    declared_secrets = []

    for name, entry in deployments.items():
        if entry["target"] != target:
            continue
        declared_deployments.append({
            "name": name,
            "shape": entry.get("shape"),
            "exposure": entry.get("exposure"),
            "supervision": entry.get("supervision"),
            "unit": entry.get("unit"),
            "note": entry.get("note"),
            "observed_state": observed_units.get(entry.get("unit")) if entry.get("unit") else None,
            "state": _data_state(name, data),
            "captures": _deployment_captures(name, backup, deployments),
            "secret_files": env_files.get(name) or [],
        })
        for secret in env_files.get(name) or []:
            declared_secrets.append({**secret, "owner": name, "scope": "deployment"})

    for route in routes:
        if route["target"] != target:
            continue
        declared_routes.append({
            "host": route["host"],
            "upstream": route.get("upstream"),
            "paths": route.get("paths") or [],
            # Declared by construction; this is the observation's answer, named so the
            # two sides of a contradiction are not the same field.
            "observed_served": route["host"] in served,
        })

    for entry in fleet_captures:
        if entry.get("target") not in (None, target):
            continue
        declared_captures.append({
            "path": entry.get("path"), "kind": entry.get("kind"),
            "owner": entry.get("target") or "every target", "scope": "fleet",
        })

    for secret in host_env_files.get(target) or []:
        declared_secrets.append({**secret, "owner": secret.get("service"), "scope": "host"})

    for secret in declared_secrets:
        secret["observed_mode"] = observed_env.get(secret.get("path"))

    target_findings = (findings or {}).get(target, [])
    target_routes = [entry for entry in (statuses or {}).get("routes", []) if entry["target"] == target]
    target_pushes = [entry for entry in (statuses or {}).get("pushes", []) if entry["target"] == target]
    judgement = health(findings=target_findings, snapshot=snapshot,
                       pushes=target_pushes, routes=target_routes, now=now)

    return {
        "target": target,
        "declaration": {
            "risk": declared.get("risk"),
            "role": declared.get("role"),
            "provider": declared.get("provider"),
            "os": declared.get("os"),
            "arch": declared.get("arch"),
            "resources": declared.get("resources"),
            "address": declared.get("address"),
            "mirror": declared.get("mirror", False),
        },
        # The same shape as a node in `/api/fleet`: one word and the facts behind
        # it, so the two payloads cannot be read as disagreeing about the state.
        "health": judgement["state"],
        "reasons": judgement["reasons"],
        "deployments": declared_deployments,
        "routes": declared_routes,
        "captures": declared_captures,
        "secrets": declared_secrets,
        "observation": snapshot,
        "backup": backup_state(snapshot, now),
        "statuses": {
            "routes": [_status_summary(entry) for entry in target_routes],
            "pushes": [_status_summary(entry) for entry in target_pushes],
        },
        "findings": target_findings,
    }


def _data_state(name, data) -> str:
    """`kept` when a deployment persists state, `rebuilt` when it does not."""
    return "kept" if (data or {}).get(name, {}).get("persists_state") else "rebuilt"


def _deployment_captures(name, backup, deployments) -> list[dict]:
    entry = (backup or {}).get(name) or {}
    if entry.get("shared_with"):
        shared = entry["shared_with"]
        return [{"path": c.get("path"), "kind": c.get("kind"),
                 "shared_with": shared,
                 "note": f"captured once through {shared}" if shared else None}
                for c in ((backup or {}).get(shared) or {}).get("captures") or []]
    return [{"path": c.get("path"), "kind": c.get("kind"), "shared_with": None}
            for c in entry.get("captures") or []]


# --------------------------------------------------------------------------- #
# the feed and the schedule
# --------------------------------------------------------------------------- #

#: How many events the feed returns when a caller does not ask for fewer, and the
#: ceiling a caller cannot raise: a feed is read by a person, and an unbounded read
#: would pull the whole store over one socket.
EVENT_LIMIT = 200
EVENT_LIMIT_MAX = 1000


def _event_view(event: dict) -> dict:
    """One transition as the feed carries it.

    `computed` is derived, not stored twice: the store keeps `source` and no
    `computed` column (the design's schema), a mirrored event names where it came
    from, and a computed event carries the console's clock and names nothing — so the
    flag is `source is None`. `resolution` is carried only when a finding had one.

    `run` is the run a task event belongs to, and it exists because `subject` alone
    cannot say: a mirrored task event stores its task id there, while a computed
    transition stores the finding's subject — a unit, a host, a path, a deployment or
    a record. One field, two meanings, so a reader that groups rows by `subject`
    folds a unit's transition into a task's run. `run` carries the identity the
    `fleet-console` spec already requires a mirrored task event to keep, and it is
    absent on every row that is not part of a run.
    """
    view = {
        "kind": event.get("kind"),
        "at": event.get("at"),
        "target": event.get("target"),
        "subject": event.get("subject"),
        "detail": event.get("detail"),
    }
    if event.get("source") == "tasks" and event.get("subject"):
        view["run"] = event["subject"]
    if event.get("resolution"):
        view["resolution"] = event["resolution"]
    view["source"] = event.get("source")
    view["computed"] = (event["computed"] if "computed" in event
                        else event.get("source") is None)
    return view


def _within(at, lower, upper) -> bool:
    """Whether a stored timestamp falls inside the requested window.

    A timestamp that cannot be read is kept only when no window was asked for:
    placing it in a window we cannot judge it against would be a guess.
    """
    moment = _parse(at)
    if moment is None:
        return lower is None and upper is None
    if lower is not None and moment < lower:
        return False
    if upper is not None and moment > upper:
        return False
    return True


def events_payload(events, coverage, *, since=None, until=None, target=None, kind=None,
                   limit=EVENT_LIMIT) -> dict:
    """The transitions, filtered to a window, with the coverage that bounds them.

    `events` and `coverage` are read from the console's own store by the caller — this
    module opens nothing — and the filters are applied here, so the endpoint is a
    parameter list rather than a query. The feed is newest-first and bounded, because a
    reader wants the recent end of "what changed". `coverage` travels unchanged, so an
    empty feed beside a recent `last_refresh` is the fact that nothing happened, and
    beside a stale one the fact that the console stalled — never the same answer.
    """
    lower = _parse(since)
    upper = _parse(until)
    selected = [
        event for event in events
        if _within(event.get("at"), lower, upper)
        and (target is None or event.get("target") == target)
        and (kind is None or event.get("kind") == kind)
    ]
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    selected.sort(key=lambda event: _parse(event.get("at")) or epoch, reverse=True)
    bounded = max(0, min(int(limit), EVENT_LIMIT_MAX))
    return {
        "schema_version": SCHEMA_VERSION,
        "events": [_event_view(event) for event in selected[:bounded]],
        "coverage": coverage,
    }


#: Each job a snapshot's own record describes: its name, where the record lives, the
#: keys that record uses, and which drift limit judges its age. The list is the
#: `status.json` blocks a target already carries, so a job appears exactly when one is
#: reported and nothing here declares a cadence of its own.
SCHEDULE_JOBS = (
    {"name": "capture", "path": ("backup",), "attempt": "last_attempt",
     "outcome": "result", "success": "last_success", "limit": "capture"},
    {"name": "scheduled-capture", "path": ("backup", "scheduled"), "attempt": "last_attempt",
     "outcome": "last_result", "success": "last_pass", "limit": "capture"},
    {"name": "repository-check", "path": ("backup", "check"), "attempt": "last_attempt",
     "outcome": "last_result", "success": "last_pass", "limit": "check"},
    {"name": "restore-drill", "path": ("backup", "drill"), "attempt": "last_attempt",
     "outcome": "last_result", "success": "last_pass", "limit": "drill"},
    {"name": "backup-mirror", "path": ("backup", "mirror"), "attempt": "last_attempt",
     "outcome": "last_result", "success": "last_pass", "limit": "mirror"},
    {"name": "second-copy", "path": ("backup", "second_copy"), "attempt": "last_attempt",
     "outcome": "last_result", "success": "last_pass", "limit": "second-copy"},
    {"name": "security", "path": ("security",), "attempt": "last_attempt",
     "outcome": "result", "success": "last_success", "limit": "security"},
    {"name": "git-mirror", "path": ("git_mirror",), "attempt": "last_attempt",
     "outcome": "result", "success": "last_success", "limit": "git-mirror"},
)


def default_thresholds() -> dict:
    """The drift limit each job's age is judged by, in seconds, from `drift`'s constants.

    Read, never declared twice: the panel must not be able to contradict `drift.py`
    about what "overdue" means, so these are its own `DEFAULT_*` values and the test
    asserts against them rather than against a copy.
    """
    return {
        "capture": drift.DEFAULT_MAX_BACKUP_AGE_HOURS * 3600,
        "check": drift.DEFAULT_MAX_CHECK_AGE_DAYS * 86400,
        "drill": drift.DEFAULT_MAX_DRILL_AGE_DAYS * 86400,
        "mirror": drift.DEFAULT_MAX_MIRROR_AGE_HOURS * 3600,
        "second-copy": drift.DEFAULT_MAX_SECOND_COPY_AGE_HOURS * 3600,
        "security": drift.DEFAULT_MAX_SECURITY_AGE_DAYS * 86400,
        "git-mirror": drift.DEFAULT_MAX_MIRROR_AGE_HOURS * 3600,
    }


def _job_record(snapshot, descriptor, target, *, mirror_target, durable_copy_target):
    """The record a job is judged from, or `None` when the job is not on this target.

    Each job follows its own guard in `drift.py`, because drift decides per record
    whether an absent one is a finding or silence — and a schedule that reads them as
    one rule would disagree with the report about whether anything is late:

      * the durable-copy holder captures nothing by design (its `/etc` is rendered
        from this repository, so a capture of it would be a copy of a copy) and its
        status file carries no capture, timer, check or drill record. Its one job is
        the copy, returned even when absent: `drift.backup_findings` reads an absent
        copy record there as a copy that never ran, its `is_durable_copy` branch
        running before every other check;
      * `security` and `git-mirror` require `present`: `drift.security_findings` and
        `drift.mirror_findings` return nothing on `not record.get("present")` — "a
        target with no record is not reported, so a staged rollout does not page for
        every target not yet applied";
      * `capture` exists either way, and an absent top-level block is where drift
        stops: `backup_findings` reports "no backup status on this target" and returns,
        so that target gets only this job and nothing else about it is judged;
      * `repository-check` exists whenever the top-level block is present, absent
        sub-record and all: `_check_findings` reports "no repository check has ever
        recorded a pass" on `not check`;
      * the mirror is read only on the target that declares one, and an absent mirror
        record there is reported by `_mirror_findings`, so the job exists;
      * `scheduled-capture` and `restore-drill` require their sub-record: both guards
        open with `if not ...: return []`. An absent `scheduled` is silent — "only
        targets that carry the `scheduled` sub-object are checked" — and a missing
        drill is out of scope, not late ("the drill restores the customer's database,
        so a target without one is not late").
    """
    name = descriptor["name"]

    if target == durable_copy_target:
        if name != "second-copy":
            return None
        second_copy = (snapshot.get("backup") or {}).get("second_copy")
        return second_copy if isinstance(second_copy, dict) else {}
    if name == "second-copy":
        return None

    if name in ("security", "git-mirror"):
        record = snapshot.get(descriptor["path"][0])
        return record if isinstance(record, dict) and record.get("present") else None

    if name == "backup-mirror" and target != mirror_target:
        return None

    backup = snapshot.get("backup") or {}
    if name == "capture":
        # Present or not, the job exists: drift reports an absent status file as one
        # finding and returns, so the target is named rather than passed over.
        return backup
    if not backup.get("present"):
        # Where drift stopped: nothing else about this target is judged.
        return None
    if name == "repository-check":
        check = backup.get("check")
        return check if isinstance(check, dict) else {}
    if name == "backup-mirror":
        mirror = backup.get("mirror")
        return mirror if isinstance(mirror, dict) else {}
    if name == "scheduled-capture":
        scheduled = backup.get("scheduled")
        return scheduled if isinstance(scheduled, dict) and scheduled else None
    if name == "restore-drill":
        drill = backup.get("drill")
        return drill if isinstance(drill, dict) and drill else None
    return None


def _job(descriptor, target, record, moment, thresholds) -> dict:
    """One job, its outcome and age, and whether that age is past drift's own limit."""
    limit = thresholds[descriptor["limit"]]
    success = record.get(descriptor["success"])
    age = age_seconds(success, moment)
    return {
        "name": descriptor["name"],
        "target": target,
        "last_attempt": record.get(descriptor["attempt"]),
        "outcome": record.get(descriptor["outcome"]),
        "last_success": success,
        "age_seconds": age,
        "age": _age(success, moment),
        "threshold_seconds": limit,
        "overdue": age is None or age > limit,
    }


def schedule_payload(snapshots, *, thresholds=None, mirror_target=None,
                     durable_copy_target=None) -> list[dict]:
    """Every scheduled job a snapshot's own records describe, judged by drift's limit.

    Ages are measured at the snapshot's `collected_at`, the way `drift.py` measures
    them, not at a caller's clock: a record is what the target said when it was
    observed, and it does not decay into a failure as the observation ages. The
    snapshot's own age is `freshness`'s to report separately, and it is the reader's
    cue that these ages are as of then.

    A record that exists and is late is `overdue`, and so is an absent record that drift
    reports as a finding: which absence is a job and which is silence is `drift`'s own
    decision, job by job (`_job_record`), so the two cannot disagree. A job whose success
    is missing or unreadable is `overdue` for the same reason — an unwritten record where
    one is expected is what a job that never ran looks like.
    """
    thresholds = default_thresholds() if thresholds is None else thresholds
    mirror_target = surface.mirror_target() if mirror_target is None else mirror_target
    durable_copy_target = (surface.durable_copy_target() if durable_copy_target is None
                           else durable_copy_target)

    jobs: list[dict] = []
    for target, snapshot in sorted((snapshots or {}).items()):
        if not snapshot or snapshot.get("unreadable"):
            continue
        moment = _parse(snapshot.get("collected_at"))
        if moment is None:
            continue
        for descriptor in SCHEDULE_JOBS:
            record = _job_record(snapshot, descriptor, target,
                                 mirror_target=mirror_target,
                                 durable_copy_target=durable_copy_target)
            if record is not None:
                jobs.append(_job(descriptor, target, record, moment, thresholds))
    return jobs


# --------------------------------------------------------------------------- #
# the payload
# --------------------------------------------------------------------------- #

def comparisons(*, snapshots, now=None, routes=None, deployments=None, data=None,
                targets=None) -> dict:
    """`drift.compare` per observed target, so the console and `drift.py` agree."""
    routes = surface.ROUTES if routes is None else routes
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    data = surface.DATA if data is None else data
    targets = surface.TARGETS if targets is None else targets
    now = _now(now)
    return {
        name: drift.compare(snapshot, routes=routes, deployments=deployments,
                            data=data, now=now)
        for name, snapshot in snapshots.items()
        if snapshot and not snapshot.get("unreadable")
    }


def declaration_state(*, commit=None, targets=None, routes=None, deployments=None) -> dict:
    """Whether the declaration that produced this payload is itself sound.

    Carried by the fleet payload rather than only by `/api/meta`, so a client never
    has to make a second request to learn that what it is rendering came from a
    declaration that does not validate — and so an exported bundle, which has no
    target behind it, still says so.

    Only `InventoryError` is a verdict about the declaration; anything else escaping
    `surface.validate` is a fault in the declaration code and is left to raise.
    """
    try:
        surface.validate(targets=targets, routes=routes, deployments=deployments)
    except surface.InventoryError as fault:
        return {"commit": commit, "valid": False, "error": str(fault)}
    return {"commit": commit, "valid": True, "error": None}


def payload(*, snapshots, statuses=None, statuses_error=None, now=None,
            targets=None, routes=None, deployments=None, data=None, backup=None,
            declaration_commit=None, stacks=None, coverage=None, thresholds=None,
            statuses_requested=True) -> dict:
    """The whole first paint, and the same shape every other view reads.

    `coverage` is the console's own store's window, read by the caller and carried
    here as a summary — the first paint says whether the feed is being kept and how
    much of it is overdue, never the feed itself, which is its own endpoint. `None`
    means no store was read, which a payload built without one may say.
    """
    targets = surface.TARGETS if targets is None else targets
    routes = surface.ROUTES if routes is None else routes
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    backup = surface.BACKUP if backup is None else backup
    now = _now(now)

    normalised = from_gatus(statuses, routes=routes, targets=targets, now=now) if statuses else None
    findings = comparisons(snapshots=snapshots, now=now, routes=routes,
                           deployments=deployments, data=data, targets=targets)
    schedule = schedule_payload(snapshots, thresholds=thresholds)

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _iso(now, 0),
        "declaration": declaration_state(commit=declaration_commit, targets=targets,
                                        routes=routes, deployments=deployments),
        "freshness": freshness(
            snapshots=snapshots,
            statuses={"fetched_at": _iso(now, 0)} if normalised else None,
            statuses_error=statuses_error,
            declaration_commit=declaration_commit,
            statuses_requested=statuses_requested,
            now=now,
        ),
        "nodes": nodes(targets=targets, routes=routes, deployments=deployments,
                       data=data, backup=backup, snapshots=snapshots,
                       findings=findings, statuses=normalised, now=now),
        "edges": edges(targets=targets, routes=routes, backup=backup,
                       deployments=deployments),
        # Every subject in one list, disagreements first: a target, a stack, an
        # app, an instrument. Additive, so `schema_version` does not move — a
        # reader that does not know the key reads the payload it always did.
        "subjects": subjects(targets=targets, routes=routes, deployments=deployments,
                             data=data, backup=backup, snapshots=snapshots,
                             findings=findings, statuses=normalised, stacks=stacks,
                             now=now),
        # The feed's window and how much of the schedule is past its limit, summed for
        # the badge a reader sees before opening either panel — not the events.
        "feed": {
            "coverage": coverage,
            "overdue": sum(1 for job in schedule if job["overdue"]),
        },
        "statuses": normalised or {"routes": [], "pushes": []},
    }


# --------------------------------------------------------------------------- #
# subjects — every thing the fleet cares for, in one list
# --------------------------------------------------------------------------- #

#: The four kinds a subject can be (D46–D49). "Subject" is the umbrella word.
TARGET_KIND = "target"
STACK_KIND = "stack"
APP_KIND = "app"
INSTRUMENT_KIND = "instrument"

MATCH = "match"
DIFFERS = "differs"
UNKNOWN = "unknown"

#: A stack's cost adds its image, and an image is shared by every container started
#: from it — so the figure is a per-stack cost, not a fleet total, and it says so.
SHARED_IMAGE_NOTE = ("a per-stack cost, not a fleet total: an image's layers are shared "
                     "by every stack that runs it")


def _pair(field, declared, observed, *, source=None, matches=None) -> dict:
    """One declared-beside-observed pair, with the verdict the views already use.

    `unknown` is not `differs`: a side that was never observed is an absence, and
    reading it as a difference would turn "we could not look" into "it is wrong".
    `matches` is for the pairs whose two sides answer the same question in
    different words — a permit that admits a port beside the port listening — and
    must never be used to make a label equal itself.
    """
    if declared is None or observed is None:
        verdict = UNKNOWN
    elif matches if matches is not None else declared == observed:
        verdict = MATCH
    else:
        verdict = DIFFERS
    return {"field": field, "declared": declared, "observed": observed,
            "verdict": verdict, "source": source}


def _capture_pair(capture, rendered_kind, *, scope_read: bool) -> dict:
    """A declared capture beside the one the target was actually given.

    A capture declared and never rendered is a *disagreement*, not an absence:
    it was the whole reason this view exists (2026-11-20), and it must outrank a
    subject whose capture is simply not read yet.
    """
    field = f"capture {capture.get('path')}"
    declared = capture.get("kind")
    if not scope_read:
        return {"field": field, "declared": declared, "observed": None,
                "verdict": UNKNOWN, "source": "the rendered scope was not read"}
    if rendered_kind is None:
        return {"field": field, "declared": declared, "observed": "not rendered",
                "verdict": DIFFERS, "source": "the rendered scope"}
    return _pair(field, declared, rendered_kind, source="the rendered scope")


def _judge(comparisons: list[dict], *, unobserved: str | None = None,
           contradicted: str | None = None) -> dict:
    """A subject's own health word and reasons, by the fleet's one rank.

    Same precedence as a target's: a contradiction outranks an absence, which
    outranks nothing. The reasons name the pair that disagreed, because "the row
    is red" is not an answer. `contradicted` is for a disagreement that is not a
    pair of values — a stack declared on a target that runs no docker at all.
    """
    reasons: list[dict] = []
    if contradicted:
        reasons.append({"state": CONTRADICTED, "category": "declared-vs-observed",
                        "detail": contradicted})
    for comparison in comparisons:
        if comparison["verdict"] == DIFFERS:
            reasons.append({
                "state": CONTRADICTED,
                "category": "declared-vs-observed",
                "detail": (f"{comparison['field']}: declared {comparison['declared']!r}, "
                           f"observed {comparison['observed']!r}"),
            })
    if any(reason["state"] == CONTRADICTED for reason in reasons):
        return {"state": CONTRADICTED, "reasons": reasons}
    if unobserved:
        reasons.append({"state": SILENT, "category": "unobserved", "detail": unobserved})
        return {"state": SILENT, "reasons": reasons}
    return {"state": OK, "reasons": reasons}


def _stack_cost(container, image_bytes, bind_bytes) -> dict:
    """Bind directory + image + container layer, with the unknown parts named."""
    layer = container.get("writable") if container else None
    parts = (bind_bytes, image_bytes, layer)
    return {
        "bind_bytes": bind_bytes,
        "image_bytes": image_bytes,
        "layer_bytes": layer,
        "total_bytes": sum(parts) if all(isinstance(part, int) for part in parts) else None,
        "complete": all(isinstance(part, int) for part in parts),
        "note": SHARED_IMAGE_NOTE,
    }


def subjects(*, targets=None, routes=None, deployments=None, data=None, backup=None,
             snapshots=None, findings=None, statuses=None, stacks=None,
             fleet_captures=None, lan_services=None, instruments=None,
             now=None) -> list[dict]:
    """Every subject the fleet declares, with the observation beside the declaration.

    A subject is a target, a stack, an app or an instrument (D46–D49, D52). The list
    is built from the **declaration**, never from the observation: a declared stack
    whose container is stopped, or a target nobody has observed, is a row with a
    state of its own, because a view that dropped it would repeat the failure it
    exists to fix.

    Nothing here is asserted that was not read. A side that was never observed is
    `unknown` rather than `differs`, a stack whose image could not be read reports
    its cost as incomplete rather than as a smaller number, and a target whose
    docker refused the probe says so instead of showing an empty container list.

    An instrument is the one row with no health word at all: nothing in the fleet
    observes it, so it carries `health: None` the way an endpoint node does, and it
    sorts after every measured subject. A health word it cannot earn would be the
    same lie in the other direction.

    Ordered by the fleet's own health rank — disagreements first — so a consumer
    that renders the list in order inherits the ordering instead of inventing one.
    """
    targets = surface.TARGETS if targets is None else targets
    routes = surface.ROUTES if routes is None else routes
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    backup = surface.BACKUP if backup is None else backup
    fleet_captures = surface.FLEET_CAPTURES if fleet_captures is None else fleet_captures
    lan_services = surface.LAN_SERVICES if lan_services is None else lan_services
    instruments = surface.INSTRUMENTS if instruments is None else instruments
    stacks = {} if stacks is None else stacks
    snapshots = snapshots or {}
    findings = findings or {}
    now = _now(now)

    rows: list[dict] = []
    host = surface.stacks_target(targets)

    # --- targets -----------------------------------------------------------
    # Mapped from the console's own node judgement rather than judged again, so
    # the list and `/api/fleet` cannot disagree about a target's health.
    for node in nodes(targets=targets, routes=routes, deployments=deployments, data=data,
                      backup=backup, snapshots=snapshots, findings=findings,
                      statuses=statuses, now=now):
        if node["external"]:
            continue
        rows.append({
            "kind": TARGET_KIND,
            "name": node["target"],
            # A subject's own facts, uniform across kinds so a view can render any
            # row without asking what kind it is holding. Only an instrument fills
            # them in (D52).
            "runs_on": None,
            "purpose": None,
            "source": None,
            "target": node["target"],
            "health": node["health"],
            "reasons": node["reasons"],
            "comparisons": [],
            "lifecycle": None,
            "cost": None,
            "memory_bytes": None,
            "capture": node["backup"],
            "observation": node["observation"],
            "runbook": f"docs/runbooks/{surface.short_name(node['target'])}.md",
        })

    # --- stacks ------------------------------------------------------------
    # One row per `stacks/<slug>/compose.yaml` that has not graduated, joined to the
    # observation of the target that hosts it (the default stacks host, unless a
    # deployment names it — and then the app row is its one row).
    owned = {deployment.get("stack"): name for name, deployment in deployments.items()
             if deployment.get("stack")}
    if host:
        snapshot = snapshots.get(host)
        observed = {c.get("name"): c for c in (snapshot or {}).get("docker") or []}
        image_sizes = {i.get("reference"): i.get("size")
                       for i in (snapshot or {}).get("docker_images") or []}
        bind_sizes = (snapshot or {}).get("stack_dirs") or {}
        docker_read = (snapshot or {}).get("docker_read")
        scope = (snapshot or {}).get("rendered_scope") or {}
        rendered = {entry.get("path"): entry.get("kind") for entry in scope.get("captures") or []}
        listeners = {listener.get("port") for listener in (snapshot or {}).get("listeners") or []}
        permits = {permit.get("port"): permit for permit in lan_services.get(host, [])}
        silence = None
        if docker_read != "read":
            if snapshot is None:
                silence = "no observation of this target yet — run observe.py"
            elif docker_read is None:
                silence = ("this snapshot predates the container read: run observe.py to "
                           "record what the stacks host is running")
            else:
                silence = {
                    "absent": f"the stacks host runs no docker, and {host} is declared as "
                              "the target that hosts them",
                    "denied": "the container list could not be read: docker answered with a "
                              "refusal, so this target has said nothing about its stacks",
                    "unknown": "the container list could not be read: docker gave no answer "
                               "either way",
                }.get(docker_read, "the container list could not be read")

        for slug in sorted(stacks):
            if slug in owned:
                # A graduated stack is one subject, and its app row is that row.
                continue
            entry = stacks[slug]
            container = observed.get(entry.get("container") or slug)
            # A read that succeeded and did not list the container is a fact —
            # `absent`, which disagrees with a declaration that says otherwise. A
            # read that never happened leaves the side `None`, which is unknown.
            absent = container is None and docker_read == "read"
            comparisons = [
                _pair("image", entry.get("image"), (container or {}).get("image")),
                _pair("state",
                      "exited" if entry.get("dormant") else "running",
                      "absent" if absent else (container or {}).get("state")),
            ]
            for port in entry.get("ports") or []:
                if port in (entry.get("loopback_ports") or []):
                    # A loopback publish is the target's own operator tool, not a
                    # LAN service: no permit admits it, and drift already excludes
                    # loopback listeners. Asking for a permit here invents a
                    # disagreement between two sides that answer different questions.
                    continue
                permit = permits.get(port)
                admitted = permit is not None
                # The listener is the target's own answer (`ss`), so it survives a
                # docker read that was refused — but no snapshot at all means
                # nobody looked, and that side stays unknown rather than "not
                # listening", which would be an absence dressed as a difference.
                listening = None if snapshot is None else port in listeners
                # A dormant stack is *expected* to be silent, so "not listening"
                # is its match and a listener is the disagreement — a stack
                # revived by accident is exactly what the marker exists to stop.
                expected = not entry.get("dormant")
                comparisons.append(_pair(
                    f"port {port}",
                    f"admitted to {permit['network']}" if admitted else "no permit",
                    None if listening is None else ("listening" if listening else "not listening"),
                    source="surface.LAN_SERVICES" if admitted else None,
                    matches=admitted and listening == expected,
                ))
            stack_prefix = f"/srv/tools/{slug}"
            declared_captures = [capture for capture in fleet_captures
                                 if capture.get("target") == host
                                 and str(capture.get("path", "")).startswith(stack_prefix)]
            for capture in declared_captures:
                comparisons.append(_capture_pair(
                    capture, rendered.get(capture.get("path")),
                    scope_read=bool(scope.get("read"))))

            judgement = _judge(
                comparisons, unobserved=silence,
                contradicted=(f"{host} is declared as the target that hosts the stacks "
                              "but runs no docker" if docker_read == "absent" else None))
            if entry.get("unreadable"):
                judgement = _judge([], unobserved=(
                    f"the stack's own compose file could not be read: {entry['unreadable']}"))

            rows.append({
                "kind": STACK_KIND,
                "name": slug,
                "runs_on": None,
                "purpose": entry.get("purpose"),
                "source": None,
                "target": host,
                "health": judgement["state"],
                "reasons": judgement["reasons"],
                "comparisons": comparisons,
                "lifecycle": {
                    "declared": "installed",
                    "dormant": bool(entry.get("dormant")),
                    "observed": (container or {}).get("state"),
                    "source": (f"the DORMANT file beside {entry.get('path')}"
                               if entry.get("dormant") else entry.get("path")),
                },
                "cost": _stack_cost(container, image_sizes.get(entry.get("image")),
                                    bind_sizes.get(slug)),
                "memory_bytes": (container or {}).get("memory"),
                "capture": {
                    "declared": len(declared_captures),
                    "rendered": None if not scope.get("read") else all(
                        capture.get("path") in rendered for capture in declared_captures),
                    "scope_read": bool(scope.get("read")),
                    "last_success": ((snapshot or {}).get("backup") or {}).get("last_success"),
                    "age_seconds": age_seconds(((snapshot or {}).get("backup") or {}).get("last_success"), now),
                    "age": _age(((snapshot or {}).get("backup") or {}).get("last_success"), now),
                },
                "observation": {
                    "collected_at": (snapshot or {}).get("collected_at"),
                    "age_seconds": age_seconds((snapshot or {}).get("collected_at"), now),
                    "age": _age((snapshot or {}).get("collected_at"), now),
                    "docker_read": docker_read,
                },
                "runbook": f"docs/runbooks/{slug}.md",
            })

    # --- apps --------------------------------------------------------------
    # One row per `DEPLOYMENTS` entry: a project's deployed surface, judged
    # against the unit it is supervised by, the names it is served at, and the
    # captures it declares.
    for name in sorted(deployments):
        entry = deployments[name]
        target = entry.get("target")
        snapshot = snapshots.get(target)
        served = (snapshot or {}).get("served_hosts") or []
        units = (snapshot or {}).get("units") or {}
        scope = (snapshot or {}).get("rendered_scope") or {}
        rendered = {item.get("path"): item.get("kind") for item in scope.get("captures") or []}

        comparisons = []
        if entry.get("unit"):
            observed_unit = units.get(entry.get("unit"))
            comparisons.append(_pair(
                f"unit {entry['unit']}",
                "declared",
                observed_unit or "unknown",
                source="observe.py",
                matches=observed_unit == "active",
            ))
        # A compose-supervised app is one stack: its liveness is the stack's
        # container, which the observation records by name.
        stack_slug = entry.get("stack")
        container = None
        image_bytes = bind_bytes = None
        stack_silence = stack_contradicted = None
        if stack_slug:
            stack_entry = stacks.get(stack_slug) or {}
            container_name = stack_entry.get("container") or stack_slug
            docker = {c.get("name"): c for c in (snapshot or {}).get("docker") or []}
            docker_read = (snapshot or {}).get("docker_read")
            container = docker.get(container_name)
            comparisons.append(_pair(
                f"container {container_name}",
                "running",
                (container or {}).get("state") or ("absent" if docker_read == "read" else None),
                source="observe.py",
                matches=(container or {}).get("state") == "running",
            ))
            # A container app whose container list was never read has said nothing,
            # which is not the same as "nothing is wrong" — the stack row makes the
            # same distinction, for the same reason.
            if docker_read == "absent":
                stack_contradicted = (f"{target} runs no docker, and {name} is declared as a "
                                      "container app on it")
            elif docker_read != "read":
                stack_silence = {
                    None: ("this snapshot predates the container read: run observe.py to "
                           "record what this target is running"),
                    "denied": "the container list could not be read, so this app has said "
                              "nothing about its container",
                    "unknown": "the container list could not be read: docker gave no answer "
                               "either way",
                }.get(docker_read, "the container list could not be read")
            images = {item.get("reference"): item.get("size")
                      for item in (snapshot or {}).get("docker_images") or []}
            wanted = [service.get("image") for service in stack_entry.get("services") or []]
            if not wanted and stack_entry.get("image"):
                wanted = [stack_entry["image"]]
            sizes = [images.get(image) for image in wanted if image]
            image_bytes = (sum(sizes) if sizes and all(isinstance(size, int) for size in sizes)
                           else None)
            bind_bytes = ((snapshot or {}).get("stack_dirs") or {}).get(stack_slug)
        for route in sorted((route for route in routes if route.get("deployment") == name),
                            key=lambda route: route["host"]):
            served_here = route["host"] in served
            comparisons.append(_pair(
                f"served at {route['host']}",
                "declared",
                "served" if served_here else "not served",
                source="observe.py",
                matches=served_here,
            ))
        for capture in _deployment_captures(name, backup, deployments):
            comparisons.append(_capture_pair(capture, rendered.get(capture.get("path")),
                                             scope_read=bool(scope.get("read"))))

        judgement = _judge(comparisons, unobserved=(
            stack_silence or (None if snapshot else
                              f"no observation of {target} yet — run observe.py")),
            contradicted=stack_contradicted)
        rows.append({
            "kind": APP_KIND,
            "name": name,
            "runs_on": None,
            "purpose": entry.get("purpose"),
            "source": None,
            "target": target,
            "health": judgement["state"],
            "reasons": judgement["reasons"],
            "comparisons": comparisons,
            "lifecycle": {"declared": "installed",
                          "dormant": (bool((stacks.get(stack_slug) or {}).get("dormant"))
                                      if stack_slug else False),
                          "observed": ((container or {}).get("state") if stack_slug
                                       else units.get(entry.get("unit"))),
                          "source": f"surface.DEPLOYMENTS[{name!r}]"},
            "cost": (_stack_cost(container, image_bytes, bind_bytes) if stack_slug else None),
            "memory_bytes": ((container or {}).get("memory") if stack_slug else None),
            "capture": {
                "declared": len(_deployment_captures(name, backup, deployments)),
                "rendered": None if not scope.get("read") else all(
                    capture.get("path") in rendered
                    for capture in _deployment_captures(name, backup, deployments)),
                "scope_read": bool(scope.get("read")),
                "last_success": ((snapshot or {}).get("backup") or {}).get("last_success"),
                "age_seconds": age_seconds(((snapshot or {}).get("backup") or {}).get("last_success"), now),
                "age": _age(((snapshot or {}).get("backup") or {}).get("last_success"), now),
            },
            "observation": {
                "collected_at": (snapshot or {}).get("collected_at"),
                "age_seconds": age_seconds((snapshot or {}).get("collected_at"), now),
                "age": _age((snapshot or {}).get("collected_at"), now),
            },
            "runbook": f"docs/runbooks/{name}.md",
            "stack": stack_slug,
        })

    # --- instruments -------------------------------------------------------
    # The one kind nothing observes: a workstation utility has no snapshot, no
    # unit and no capture, so its row carries the declaration and no judgement
    # (D52). `target` is the declared host when an instrument lives on one, and
    # `None` on the workstation — a row with no node to select.
    for name in sorted(instruments):
        instrument = instruments[name]
        runs_on = instrument.get("runs_on")
        rows.append({
            "kind": INSTRUMENT_KIND,
            "name": name,
            "target": None if runs_on == surface.WORKSTATION else runs_on,
            "health": None,
            "reasons": [{
                "state": None,
                "category": "unobservable",
                "detail": ("nothing observes an instrument: it has no snapshot, unit "
                           "or capture, and this repository does not run it (D52)"),
            }],
            "comparisons": [],
            "lifecycle": None,
            "cost": None,
            "memory_bytes": None,
            "capture": None,
            "observation": {"collected_at": None, "age_seconds": None, "age": None},
            "runbook": None,
            "runs_on": runs_on,
            "purpose": instrument.get("purpose"),
            "source": instrument.get("source"),
        })

    # A subject with no health word sorts after every measured one: an absence
    # must never outrank a disagreement, and the tie-break stays stable.
    rows.sort(key=lambda row: (
        row["health"] is None,
        0 if row["health"] is None else -SEVERITY[row["health"]],
        row["kind"],
        row["name"],
    ))
    return rows
