"""Drift: what the declaration claims, against what the targets say.

Reports, never resolves. Every finding is a category and a fact; correcting any
of them is a separate, initiated change. Eight categories:

    undeclared  a hostname is served that the inventory does not declare
    missing     the inventory declares a hostname that is not served, a unit
                that the observation does not report as active, or a secret
                file the observation cannot see
    exposed     something listens outside loopback that is not the fleet edge
                service, the firewall does not enforce default-deny ingress,
                or a secret file holds a mode other than the declared one
    stale       the snapshot predates the freshness window, or the last backup
                success does too
    unbacked    a deployment persists state but declares no data path
    unrendered  a declared capture is absent from the target's rendered scope
    security    an advisory the target's watch reports as actionable
    unreachable the target could not be observed at all; no other category is reported

`stale` covers both snapshot age and backup recency. A target with no backup
record at all is a finding, not a silent pass: an unwritten status file is
exactly what a job that never ran looks like.

Run:
    python3 drift.py
"""

from __future__ import annotations

import ipaddress
import json
import pathlib
import sys
from datetime import datetime, timedelta, timezone

import backup_scope
import surface

SNAPSHOT_DIR = pathlib.Path(__file__).parent / "snapshots"

# The edge policy. The reverse proxy and ssh are the services allowed to face
# the world: ssh on TCP 22, the proxy on TCP 80 (ACME) and TCP 443, plus Caddy's
# HTTP/3 listener on UDP 443 — standard Caddy serves h1/h2 over TCP and h3 over
# UDP. A permitted listener is therefore one (protocol, port) pair.
EDGE_LISTENERS = {("tcp", 22), ("tcp", 80), ("tcp", 443), ("udp", 443)}

# A firewall admission is judged on port and protocol separately: the declared
# edge rules admit TCP only, so a UDP 443 admission is a wider allowance than
# the policy permits even though the Caddy UDP 443 *listener* is expected. An
# admission for a port outside this set is unexpected too.
EDGE_ALLOWED_PORTS = {22, 80, 443}
EDGE_ALLOWED_PROTOCOLS = {"tcp"}
DEFAULT_MAX_AGE_DAYS = 7
DEFAULT_MAX_BACKUP_AGE_HOURS = 36
# Monthly drill, so a little over a cycle before it is overdue.
DEFAULT_MAX_DRILL_AGE_DAYS = 35
# Weekly check, so a missed cycle is a week plus slack.
DEFAULT_MAX_CHECK_AGE_DAYS = 8
# The LAN mirror refreshes daily (fleet-mirror.timer, ~07:10) and is a cache, not
# a durability tier; a day plus slack — the daily capture's own limit — before a
# missed refresh is called stale.
DEFAULT_MAX_MIRROR_AGE_HOURS = 36
# The durable second copy refreshes weekly (fleet-second-copy.timer, Sunday) and is
# the durability tier, not a cache; a missed cycle plus a day — the same slack the
# daily mirror's 36 h allows — before a copy that has not run is called stale.
DEFAULT_MAX_SECOND_COPY_AGE_HOURS = 192
# The security watch runs weekly; eight days is a missed cycle plus a day.
DEFAULT_MAX_SECURITY_AGE_DAYS = 8
# The image watch runs weekly on its own day; the same missed-cycle-plus-a-day.
DEFAULT_MAX_IMAGEWATCH_AGE_DAYS = 8


# What corrects a finding, by category. A reader who has the diagnosis should not have
# to open the repository to learn the next step, and `_finding` refuses a category with
# no entry here so the table cannot fall behind the reporter.
RESOLUTIONS = {
    "undeclared": "declare it in surface.py (or retire it with deploy/retire.py)",
    "missing": "apply the deployment's deploy file in deploy/",
    "exposed": "bind it to loopback, or admit the port in surface.py",
    "stale": "refresh the source: observe.py <target>, or run the job the record names",
    "unbacked": "declare the capture in surface.BACKUP",
    "unrendered": "render it: deploy/backup.py --limit <target>",
    "security": "upgrade or replace what it names in a reviewed deploy file, or retire it with deploy/retire.py",
    "unreachable": "restore access (ssh <target>), then observe.py <target>",
}

# What a reader of `snapshots/` can understand. A newer document is refused by name
# rather than read with fields that may have changed meaning.
SNAPSHOT_SCHEMA = 1


class UnknownSnapshotVersion(Exception):
    """A snapshot written by a version this drift does not know."""


def load_snapshot(path: pathlib.Path) -> dict:
    """Read one snapshot, refusing one a newer observer wrote."""
    document = json.loads(path.read_text())
    version = document.get("schema_version", 0)
    if version > SNAPSHOT_SCHEMA:
        raise UnknownSnapshotVersion(
            f"{path.name} carries schema_version {version}; this drift reads "
            f"{SNAPSHOT_SCHEMA}"
        )
    return document


class UnknownCategory(Exception):
    """A finding category the reporter emits but the resolution table does not know."""


def _finding(category: str, target: str, detail: str, resolution: str | None = None,
             subject: str | None = None) -> dict:
    """One finding, and the thing it is about.

    `subject` names what the finding concerns — the unit, host, path, deployment or
    package — so that two findings of one category on one target stay distinct and a
    reader can follow one of them across reports. It is built from the named thing and
    never from `detail`, whose text carries ages ("59 h old") and would therefore move
    on every run. A rule that cannot name a thing falls back to `category:target`.
    """
    if category not in RESOLUTIONS and resolution is None:
        raise UnknownCategory(f"{category!r} has no resolution: add it to RESOLUTIONS")
    return {"category": category, "target": target,
            "subject": subject or f"{category}:{target}",
            "detail": detail, "resolution": resolution or RESOLUTIONS[category]}


def _age_of(timestamp: str, now: datetime) -> timedelta:
    """ISO timestamp against `now`; a naive value is taken to be UTC."""
    moment = datetime.fromisoformat(timestamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return now - moment


def _hours(age: timedelta) -> int:
    return int(age.total_seconds() // 3600)


def _same_attempt(backup: dict, scheduled: dict | None) -> bool:
    """Whether the top-level failure and the scheduled failure are one attempt.

    A failed *scheduled* run is written twice by the runner: under the top-level
    `result` and under `scheduled`, from the same attempt timestamp. The two
    records describe one incident, so the report names it once (design.md, "Emit
    one finding for one backup attempt"). A manual failure at a different time,
    or a different timer failure, is a separate condition and stays separate.
    """
    if not scheduled:
        return False
    if backup.get("result") not in ("failed", "retention_failed"):
        return False
    if scheduled.get("last_result") not in ("failed", "retention_failed"):
        return False
    attempt = backup.get("last_attempt")
    return bool(attempt) and attempt == scheduled.get("last_attempt")


def backup_findings(snapshot: dict, target: str, now: datetime,
                    max_backup_age_hours: int,
                    max_drill_age_days: int = DEFAULT_MAX_DRILL_AGE_DAYS,
                    *, is_mirror: bool = False,
                    max_mirror_age_hours: int = DEFAULT_MAX_MIRROR_AGE_HOURS,
                    is_durable_copy: bool = False,
                    max_second_copy_age_hours: int = DEFAULT_MAX_SECOND_COPY_AGE_HOURS) -> list[dict]:
    """`stale` findings for the backup record: absent, failed, old, or undrilled.

    Every line is written for the person reading `drift.py` output at 07:00: it
    says what is wrong, whether the data is still covered, and where to look.
    `stale` covers backup health rather than only snapshot age — a backup that
    did not run is the same kind of fact as an observation that was not taken.

    The check, mirror and scheduled sub-objects are reported separately: the
    `scheduled` record is the timer's own health, the `check` is the fleet-wide
    early warning, and the `mirror` — read only on the target that declares one —
    is a cache whose failure never counts as loss of the durable copy.

    `is_durable_copy` is read on the one target that declares the role
    (`surface.durable_copy_target`), and it substitutes the signal rather than
    exempting the category: the holder captures nothing on purpose (design.md
    D-4 — its `/etc` is rendered from this repository, so a capture of it would
    be a copy of a copy), which means its status file carries no `top-level`,
    `scheduled`, `check` or `drill` record to judge. On that target the copy's
    own freshness *is* its backup health, so only the second-copy findings are
    returned — and they are returned regardless, because an absent record there
    is exactly a copy that never ran, not a target that has nothing to report. On
    every other target nothing changes and a stray `second_copy` record is not
    read at all, because a record on a target that does not hold the copy is not
    evidence that one exists.
    """
    backup = snapshot.get("backup") or {}
    if is_durable_copy:
        return _second_copy_findings(
            backup.get("second_copy"), target, now, max_second_copy_age_hours,
        )
    if not backup.get("present"):
        return [_finding(
            "stale", target,
            "no backup status on this target (/var/lib/fleet-backup/status.json is absent) — "
            "nothing is backed up here yet; check `systemctl status fleet-backup.timer`",
            subject="backup",
        )]

    findings: list[dict] = []
    attempt = backup.get("last_attempt") or "an unknown time"
    last_success = backup.get("last_success")
    age = None
    if last_success:
        try:
            age = _age_of(last_success, now)
        except (TypeError, ValueError):
            findings.append(_finding(
                "stale", target, f"last backup success {last_success} is unreadable",
                subject="backup",
            ))
            last_success = None

    scheduled = backup.get("scheduled")
    # One failed attempt, one finding: when the timer's failure is also the
    # top-level failure, the `scheduled` record is the detailed source and the
    # duplicate top-level finding is suppressed (design.md decision 7).
    duplicate = _same_attempt(backup, scheduled)
    result = backup.get("result")
    if result in ("failed", "retention_failed", "running"):
        if not duplicate:
            if last_success and age is not None:
                covered = (
                    f"the good copy is {_hours(age)} h old (limit {max_backup_age_hours} h)"
                    if age <= timedelta(hours=max_backup_age_hours)
                    else f"no good copy is newer than {max_backup_age_hours} h — data at risk"
                )
            else:
                covered = "no success has ever been recorded — data at risk"
            # `what` stays None while a run is minutes old: only that finding
            # is suppressed, never the scheduled/check/drill/mirror findings
            # below, because a capture in progress is not evidence those
            # records passed either. The pusher's copy of this rule already
            # worked this way; the equivalence test pins the two together.
            what = look = None
            if result == "retention_failed":
                what = "capture succeeded but retention failed"
                look = "restic forget refused; snapshots will accumulate"
            elif result == "running":
                # A capture takes minutes; only a run that never cleared is a
                # finding, otherwise every observation taken mid-backup would
                # report staleness.
                started = None
                try:
                    started = _age_of(attempt, now)
                except (TypeError, ValueError):
                    started = None
                if started is None or started > timedelta(hours=2):
                    what = f"a run started at {attempt} has not finished"
                    look = "the target may have slept or the unit is stuck"
            else:
                what = f"last run FAILED at {attempt}"
                look = "see `journalctl -u fleet-backup -n 80`"
            if what is not None:
                findings.append(_finding(
                    "stale", target, f"{what}; {covered}. Look: {look}",
                    subject="backup",
                ))
    elif not last_success:
        findings.append(_finding(
            "stale", target, "no backup success is recorded for the target",
            subject="backup",
        ))
    elif age is not None and age > timedelta(hours=max_backup_age_hours):
        findings.append(_finding(
            "stale", target,
            f"last backup success is {_hours(age)} h old (limit {max_backup_age_hours} h)",
            subject="backup",
        ))

    findings.extend(_drill_findings(backup.get("drill"), target, now, max_drill_age_days))
    findings.extend(_check_findings(backup.get("check"), target, now))
    findings.extend(_scheduled_findings(scheduled, target, now, max_backup_age_hours))
    if is_mirror:
        findings.extend(_mirror_findings(backup.get("mirror"), target, now, max_mirror_age_hours))
    return findings


def _scheduled_findings(scheduled: dict | None, target: str, now: datetime,
                        max_backup_age_hours: int) -> list[dict]:
    """A failing or long-unrecorded *scheduled* capture is its own `stale` finding.

    The scheduled run records its health under `scheduled` because a manual
    capture — or a manual re-render plus capture, as on 2026-11-07 — overwrites
    the top-level `result` and `last_success`, leaving the timer's job looking
    healthy when its 02:21 run actually failed. Only targets that carry the
    `scheduled` sub-object are checked.
    """
    if not scheduled:
        return []
    last_result = scheduled.get("last_result")
    if last_result in ("failed", "retention_failed"):
        label = "FAILED" if last_result == "failed" else "retention failed"
        return [_finding(
            "stale", target,
            f"scheduled capture {label} at {scheduled.get('last_attempt', 'an unknown time')}: "
            f"{str(scheduled.get('error') or 'no detail recorded')[:120]}. "
            f"Last good scheduled: {scheduled.get('last_pass') or 'never'}",
            subject="scheduled-capture",
        )]
    last_pass = scheduled.get("last_pass")
    if not last_pass:
        return [_finding(
            "stale", target, "the scheduled capture has never recorded a success",
            subject="scheduled-capture",
        )]
    try:
        age = _age_of(last_pass, now)
    except (TypeError, ValueError):
        return [_finding(
            "stale", target, f"last scheduled capture pass {last_pass} is unreadable",
            subject="scheduled-capture",
        )]
    if age > timedelta(hours=max_backup_age_hours):
        return [_finding(
            "stale", target,
            f"last scheduled capture success is {_hours(age)} h old (limit {max_backup_age_hours} h)",
            subject="scheduled-capture",
        )]
    return []


def _check_findings(check: dict | None, target: str, now: datetime,
                    max_age_days: int = DEFAULT_MAX_CHECK_AGE_DAYS) -> list[dict]:
    """A failing, missing or overdue repository check is the fleet-wide early warning.

    One repository holds every host's history, so a corrupt pack is the failure
    that reaches all four at once; leaving its result only in journalctl means
    nothing observes it. A check that has never recorded a pass — the sub-object
    absent, or present with no `last_pass` — is reported rather than assumed: an
    unwritten check is exactly what a check that never ran looks like.
    """
    if not check:
        return [_finding(
            "stale", target, "no repository check has ever recorded a pass",
            subject="repository-check",
        )]
    if check.get("last_result") == "failed":
        return [_finding(
            "stale", target,
            f"repository check FAILED at {check.get('last_attempt', 'an unknown time')}: "
            f"{str(check.get('error') or 'no detail recorded')[:120]}",
            subject="repository-check",
        )]
    last_pass = check.get("last_pass")
    if not last_pass:
        return [_finding(
            "stale", target, "no repository check has ever recorded a pass",
            subject="repository-check",
        )]
    try:
        age = _age_of(last_pass, now)
    except (TypeError, ValueError):
        return [_finding(
            "stale", target, f"last check pass {last_pass} is unreadable",
            subject="repository-check",
        )]
    if age > timedelta(days=max_age_days):
        return [_finding(
            "stale", target,
            f"repository check last passed {age.days} days ago (limit {max_age_days})",
            subject="repository-check",
        )]
    return []


def _mirror_findings(mirror: dict | None, target: str, now: datetime,
                     max_age_hours: int = DEFAULT_MAX_MIRROR_AGE_HOURS) -> list[dict]:
    """A failed or stale LAN mirror refresh, reported apart from the primary copy.

    Only the target that declares a mirror (`surface.mirror_target`) is checked,
    and a finding never counts the mirror as the durable copy: the mirror is a
    cache beside staging, so object storage is unaffected (design.md). The reading
    mirrors the check's — a refresh that was never recorded, whether the record is
    absent or empty, is named rather than assumed.
    """
    if not mirror:
        return [_finding(
            "stale", target, "the mirror has never recorded a refresh",
            subject="backup-mirror",
        )]
    if mirror.get("last_result") == "failed":
        return [_finding(
            "stale", target,
            f"mirror refresh FAILED at {mirror.get('last_attempt', 'an unknown time')}: "
            f"{str(mirror.get('error') or 'no detail recorded')[:120]}. "
            f"Last good mirror: {mirror.get('last_pass') or 'never'} — the mirror is a "
            "cache; the object-storage copy is unaffected",
            subject="backup-mirror",
        )]
    last_pass = mirror.get("last_pass")
    if not last_pass:
        return [_finding(
            "stale", target, "the mirror has never recorded a refresh",
            subject="backup-mirror",
        )]
    try:
        age = _age_of(last_pass, now)
    except (TypeError, ValueError):
        return [_finding(
            "stale", target, f"last mirror refresh {last_pass} is unreadable",
            subject="backup-mirror",
        )]
    if age > timedelta(hours=max_age_hours):
        return [_finding(
            "stale", target,
            f"last mirror refresh is {_hours(age)} h old (limit {max_age_hours} h) — the LAN "
            "cache is stale; the object-storage copy is unaffected",
            subject="backup-mirror",
        )]
    return []


# What corrects a second-copy finding, on every one of its four cases: the timer
# that fires the refresh and the verb/service a person runs instead. A generic
# `stale` resolution ("run the job the record names") is not enough here — the
# copy's job is weekly and easy to miss, so the finding states both by name.
SECOND_COPY_RESOLUTION = (
    "run `fleet-backup second-copy`, or `systemctl start fleet-second-copy.service`; "
    "the timer is `fleet-second-copy.timer`"
)


def _second_copy_findings(second_copy: dict | None, target: str, now: datetime,
                          max_age_hours: int = DEFAULT_MAX_SECOND_COPY_AGE_HOURS) -> list[dict]:
    """A failed or overdue durable-copy refresh, reported in place of capture health.

    Read only on the target that declares the role (`surface.durable_copy_target`)
    and only through `backup_findings(is_durable_copy=True)`. The holder captures
    nothing by design, so this finding is not a supplement to its capture health —
    it is the whole of it, and the category is `stale` like every other missing
    refresh rather than a category of its own.

    The wording never says "mirror": the copy is the durability tier that replaces
    the object store, the mirror is a cache beside staging, and a reader who
    confused the two would go looking on the wrong target. The shape follows the
    check's — a refresh that was never recorded, whether the record is absent or
    empty, is named rather than assumed — and every finding names both the timer
    and the verb that refreshes the copy, in its detail and again in its
    resolution, because the person reading at 07:00 should not have to look up
    either (`SECOND_COPY_RESOLUTION`).
    """
    if not second_copy:
        return [_finding(
            "stale", target,
            "the durable copy has never recorded a run — check "
            "`systemctl status fleet-second-copy.timer`",
            resolution=SECOND_COPY_RESOLUTION,
            subject="second-copy",
        )]
    if second_copy.get("last_result") == "failed":
        return [_finding(
            "stale", target,
            f"second-copy refresh FAILED at {second_copy.get('last_attempt', 'an unknown time')}: "
            f"{str(second_copy.get('error') or 'no detail recorded')[:120]}. "
            f"Last good copy: {second_copy.get('last_pass') or 'never'} — run "
            "`fleet-backup second-copy` and check `systemctl status fleet-second-copy.timer`",
            resolution=SECOND_COPY_RESOLUTION,
            subject="second-copy",
        )]
    last_pass = second_copy.get("last_pass")
    if not last_pass:
        return [_finding(
            "stale", target,
            "the durable copy has never recorded a run — check "
            "`systemctl status fleet-second-copy.timer`",
            resolution=SECOND_COPY_RESOLUTION,
            subject="second-copy",
        )]
    try:
        age = _age_of(last_pass, now)
    except (TypeError, ValueError):
        return [_finding(
            "stale", target, f"last second-copy pass {last_pass} is unreadable",
            resolution=SECOND_COPY_RESOLUTION,
            subject="second-copy",
        )]
    if age > timedelta(hours=max_age_hours):
        return [_finding(
            "stale", target,
            f"last second-copy refresh is {_hours(age)} h old (limit {max_age_hours} h) — the "
            "durable copy is behind; run `fleet-backup second-copy` or check "
            "`systemctl status fleet-second-copy.timer`",
            resolution=SECOND_COPY_RESOLUTION,
            subject="second-copy",
        )]
    return []


def _drill_findings(drill: dict | None, target: str, now: datetime,
                    max_age_days: int) -> list[dict]:
    """A failed or long-unpassed restore drill is a finding of its own.

    Only targets that carry a drill record are checked: the drill restores the
    customer's database, so a target without one is not late, it is out of scope.
    """
    if not drill:
        return []
    if drill.get("last_result") == "failed":
        return [_finding(
            "stale", target,
            f"restore drill FAILED at {drill.get('last_attempt', 'an unknown time')}: "
            f"{str(drill.get('error') or 'no detail recorded')[:120]}. "
            f"Last good drill: {drill.get('last_pass') or 'never'}",
            subject="restore-drill",
        )]
    last_pass = drill.get("last_pass")
    if not last_pass:
        return [_finding(
            "stale", target, "no restore drill has ever passed on this target",
            subject="restore-drill",
        )]
    try:
        age = _age_of(last_pass, now)
    except (TypeError, ValueError):
        return [_finding(
            "stale", target, f"last drill pass {last_pass} is unreadable",
            subject="restore-drill",
        )]
    if age > timedelta(days=max_age_days):
        return [_finding(
            "stale", target,
            f"last restore drill passed {age.days} days ago (limit {max_age_days}); "
            "run `sudo fleet-backup drill`",
            subject="restore-drill",
        )]
    return []


def security_findings(snapshot: dict, target: str, now: datetime,
                      max_age_days: int = DEFAULT_MAX_SECURITY_AGE_DAYS) -> list[dict]:
    """A watch that ran and failed, or has not succeeded within its cycle.

    Absence is the heartbeat's job, not drift's: a target that has never run the
    watch has no record, and reporting that here would make every target drift during
    a staged rollout. What drift owns is a record that exists and is bad.
    """
    record = snapshot.get("security") or {}
    if not record.get("present"):
        return []
    findings: list[dict] = []
    if record.get("result") == "failed":
        error = record.get("error") or "no error recorded"
        findings.append(_finding(
            "security", target, f"the last security run failed: {error}",
            subject="security-run",
        ))
    scheduled = record.get("scheduled") or {}
    if scheduled.get("last_result") == "failed":
        findings.append(_finding(
            "security", target, "the scheduled security run failed",
            subject="security-scheduled",
        ))

    last_success = record.get("last_success")
    if not last_success:
        findings.append(_finding(
            "security", target, "the security watch records no success",
            subject="security-success",
        ))
        return findings
    try:
        when = datetime.fromisoformat(str(last_success).replace("Z", "+00:00"))
    except ValueError:
        findings.append(_finding(
            "security", target, f"unreadable last_success {last_success!r}",
            subject="security-success",
        ))
        return findings
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    age = now - when
    if age > timedelta(days=max_age_days):
        findings.append(
            _finding("security", target,
                     f"the last security success is {age.days} days old (limit {max_age_days})",
                     subject="security-success")
        )
    return findings


def imagewatch_findings(snapshot: dict, target: str, now: datetime,
                        max_age_days: int = DEFAULT_MAX_IMAGEWATCH_AGE_DAYS) -> list[dict]:
    """A scan that ran and failed, or has not succeeded within its cycle.

    The same rule as the security record: absence is the heartbeat's job, and what
    drift owns is a record that exists and is bad. The category is the security
    watch's, because this is its image half; the subjects name the imagewatch so a
    failing scan reads apart from a failing package watch.
    """
    record = snapshot.get("imagewatch") or {}
    if not record.get("present"):
        return []
    findings: list[dict] = []
    if record.get("result") == "failed":
        error = record.get("error") or "no error recorded"
        findings.append(_finding(
            "security", target, f"the last imagewatch run failed: {error}",
            subject="imagewatch-run",
        ))
    scheduled = record.get("scheduled") or {}
    if scheduled.get("last_result") == "failed":
        findings.append(_finding(
            "security", target, "the scheduled imagewatch run failed",
            subject="imagewatch-scheduled",
        ))

    last_success = record.get("last_success")
    if not last_success:
        findings.append(_finding(
            "security", target, "the imagewatch records no success",
            subject="imagewatch-success",
        ))
        return findings
    try:
        when = datetime.fromisoformat(str(last_success).replace("Z", "+00:00"))
    except ValueError:
        findings.append(_finding(
            "security", target, f"unreadable imagewatch last_success {last_success!r}",
            subject="imagewatch-success",
        ))
        return findings
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    age = now - when
    if age > timedelta(days=max_age_days):
        findings.append(
            _finding("security", target,
                     f"the last imagewatch success is {age.days} days old (limit {max_age_days})",
                     subject="imagewatch-success")
        )
    return findings


def mirror_findings(snapshot: dict, target: str, now: datetime,
                    max_age_hours: int = DEFAULT_MAX_MIRROR_AGE_HOURS) -> list[dict]:
    """The second copy's freshness: a mirror that ran and failed, or went quiet.

    The same rule as the security record: absence is the heartbeat's job, and what
    drift owns is a record that exists and is bad. A target with no record is not
    reported, so a staged rollout does not page for every target not yet applied.
    """
    record = snapshot.get("git_mirror") or {}
    if not record.get("present"):
        return []
    findings: list[dict] = []
    if record.get("result") == "failed":
        error = record.get("error") or "no error recorded"
        findings.append(_finding(
            "stale", target, f"the last git mirror run failed: {error}",
            subject="git-mirror-run",
        ))
    scheduled = record.get("scheduled") or {}
    if scheduled.get("last_result") == "failed":
        findings.append(_finding(
            "stale", target, "the scheduled git mirror run failed",
            subject="git-mirror-scheduled",
        ))

    last_success = record.get("last_success")
    if not last_success:
        findings.append(_finding(
            "stale", target, "the git mirror records no success",
            subject="git-mirror-success",
        ))
        return findings
    try:
        when = datetime.fromisoformat(str(last_success).replace("Z", "+00:00"))
    except ValueError:
        findings.append(_finding(
            "stale", target, f"unreadable git mirror last_success {last_success!r}",
            subject="git-mirror-success",
        ))
        return findings
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    age = now - when
    if age > timedelta(hours=max_age_hours):
        findings.append(
            _finding("stale", target,
                     f"the last git mirror success is {int(age.total_seconds() // 3600)} h old "
                     f"(limit {max_age_hours} h)",
                     subject="git-mirror-success")
        )
    return findings


def unit_findings(snapshot: dict, target: str, deployments: dict) -> list[dict]:
    """`missing` findings for the units a deployment declares.

    A snapshot without a `units` key predates the fact — every committed
    baseline today does — so it says nothing about supervision and reports
    nothing. Once the key is present, a declared unit the observation does not
    report as `active` is a finding: either the observation recorded no state
    for it (a unit the target does not have, or a line it did not print), or it did
    and that state is not `active`. Absence is reported as *not observed*, never
    as down, because an old snapshot is not evidence about the target. `missing` is
    the module's existing category for "the inventory declares something the
    observation cannot show", which is exactly this.
    """
    if "units" not in snapshot:
        return []
    observed = snapshot.get("units") or {}
    declared = sorted({
        deployment["unit"]
        for deployment in deployments.values()
        if deployment["target"] == target and deployment.get("unit")
    })
    findings: list[dict] = []
    for unit in declared:
        state = observed.get(unit)
        if state in (None, "", "unknown"):
            findings.append(_finding(
                "missing", target,
                f"declares unit {unit} but the observation reports no state for it",
                subject=unit,
            ))
        elif state != "active":
            findings.append(_finding(
                "missing", target, f"unit {unit} is {state}, not active",
                subject=unit,
            ))
    return findings


def _declared_env_entries(target: str, deployments=None, env_files=None,
                           host_env_files=None) -> list[tuple[str, str | None]]:
    """The secret files declared for one target, as `(path, mode)` pairs.

    `ENV_FILES` is keyed by deployment, so its paths arrive through the
    deployments that live on this target; `HOST_ENV_FILES` is keyed by target
    already. Mode may be `None` only for a hand-built declaration in a test —
    validation requires it — and a `None` mode is reported as uncomparable
    rather than compared.
    """
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    env_files = surface.ENV_FILES if env_files is None else env_files
    host_env_files = surface.HOST_ENV_FILES if host_env_files is None else host_env_files

    entries: list[tuple[str, str | None]] = []
    for name, files in env_files.items():
        if deployments.get(name, {}).get("target") == target:
            for entry in files:
                entries.append((entry["path"], entry.get("mode")))
    for entry in host_env_files.get(target, []):
        entries.append((entry["path"], entry.get("mode")))
    return entries


def env_file_findings(snapshot: dict, target: str, env_entries=None,
                      deployments=None, env_files=None, host_env_files=None) -> list[dict]:
    """`missing`/`exposed` findings for the secret files the declaration names.

    A snapshot without the `env_files` key predates the fact, so it says
    nothing — the same rule `unit_findings` applies to `units`. Once the key is
    there, a declared path the observation could not stat is `missing` (a
    rebuilt target before its secrets are placed, or a file that vanished), and a
    mode that differs from the declared one is `exposed`: the declared mode is
    the reviewed answer for a secret-bearing file, and the detail names both
    values so the reader can tell which side is wrong. No permissiveness
    arithmetic — a secret file that no longer holds its declared mode is
    posture drift whichever direction it moved.
    """
    if "env_files" not in snapshot:
        return []
    if env_entries is None:
        env_entries = _declared_env_entries(
            target, deployments, env_files, host_env_files
        )
    observed = snapshot.get("env_files") or {}
    findings: list[dict] = []
    for path, mode in env_entries:
        found = observed.get(path)
        if found is None:
            findings.append(_finding(
                "missing", target,
                f"declares secret file {path} but the observation cannot see it on the target",
                subject=path,
            ))
        elif mode is None:
            findings.append(_finding(
                "exposed", target,
                f"secret file {path} is mode {found} but the declaration names no mode to "
                "compare it with",
                subject=path,
            ))
        elif found != mode:
            findings.append(_finding(
                "exposed", target,
                f"secret file {path} is mode {found}, declared {mode} — tighten the file "
                "or correct the declaration",
                subject=path,
            ))
    return findings


def _capture_origin(entry: dict) -> str:
    """Whose declaration a capture is, in words a reader can act on.

    `fleet` means `surface.FLEET_CAPTURES`: with a `target` on the declared
    entry it is a stack's own state (D42), and without one it is the target's
    configuration. `env` is a secret file named by `surface.ENV_FILES`, which
    rides into the scope as a `files` capture. Anything else is a deployment's
    declared data. The distinction matters because a stack's state has no deploy
    file of its own — `deploy/backup.py` is the only thing that renders it.
    """
    deployment = entry.get("deployment")
    if deployment == "env":
        return "a secret file named in surface.ENV_FILES"
    if deployment == "fleet":
        if any(
            capture.get("path") == entry.get("path") and capture.get("target")
            for capture in surface.FLEET_CAPTURES
        ):
            return "a stack's state, declared in surface.FLEET_CAPTURES"
        return "declared in surface.FLEET_CAPTURES"
    if deployment:
        return f"deployment {deployment}'s declared data"
    return "declared for this target"


def _rendered_difference(entry: dict, rendered_entry: dict) -> str | None:
    """What the rendered capture says differently, as the clause of a finding.

    The kind decides how the path is copied, so a kind difference leads and the
    stop target follows only when it adds something the kind clause does not
    already say — a `quiesced` capture rendered as `files` was also never told
    which service to stop, and naming it is what tells the reader whether data
    was torn or merely copied while it was written.
    """
    declared_kind, declared_stop = entry["kind"], entry.get("stop")
    rendered_kind, rendered_stop = rendered_entry.get("kind"), rendered_entry.get("stop")
    if declared_kind != rendered_kind:
        if declared_stop and not rendered_stop:
            return (f"but the rendered scope has it as {rendered_kind}; the runner "
                    f"was never told to stop {declared_stop}")
        if declared_stop:
            return (f"but the rendered scope has it as {rendered_kind}, stopped by "
                    f"{rendered_stop} rather than {declared_stop}")
        if rendered_stop:
            return (f"but the rendered scope has it as {rendered_kind} and stops "
                    f"{rendered_stop}, which the declaration does not ask for")
        return f"but the rendered scope has it as {rendered_kind}"
    if declared_stop != rendered_stop:
        return (f"but the rendered scope's stop is {rendered_stop or 'none'}; "
                f"declared {declared_stop or 'none'}")
    return None


def rendered_scope_findings(snapshot: dict, target: str,
                            expected=None) -> list[dict]:
    """`unrendered` findings for declared captures the runner was never given.

    `/etc/fleet-backup/scope.json` is the declaration's own output, so comparing
    it against `backup_scope.scope_for()` — the same function `deploy/backup.py`
    renders — answers one question: was a declared capture ever handed to the
    runner as declared? A capture that is declared and not rendered is not backed
    up, and nothing else notices: the runner's own record is healthy, because it
    never knew the path existed.

    The kind and the stop target are compared with the path, not only the path:
    a `quiesced` capture rendered as `files` copies a live writer and still looks
    backed up, which is the quieter half of the same defect. One finding per
    declared path, naming whichever of the three differs.

    A snapshot without the `rendered_scope` key predates the observation, so it
    says nothing and reports nothing; a record that was never taken cannot be a
    failure. An unreadable scope is one finding rather than one per declared
    path: when the file cannot be read, nothing is known about any capture, and
    one finding says exactly that instead of inventing the rest.

    The reverse direction is deliberately silent (design.md D-3): a rendered
    capture the declaration no longer has is a leftover, and whether it should
    be pruned is a decision about the runner's retention first.
    """
    if "rendered_scope" not in snapshot:
        return []
    observed = snapshot.get("rendered_scope") or {}
    if not observed.get("read"):
        return [_finding(
            "unrendered", target,
            "the rendered capture scope could not be read: "
            f"{observed.get('error') or 'no reason recorded'} — nothing shows which "
            "captures this target was given",
            subject="rendered-scope",
        )]
    rendered: dict[str, dict] = {}
    for observed_entry in (observed.get("captures") or []) + (observed.get("archives") or []):
        if observed_entry.get("path"):
            rendered.setdefault(observed_entry["path"], observed_entry)
    if expected is None:
        scope = backup_scope.scope_for(target)
        expected = scope["captures"] + scope["archive"]
    findings: list[dict] = []
    reported: set[str] = set()
    for entry in expected:
        # A required deployment's captures appear in both rendered lists, so a
        # path is judged once: one declared capture, one finding.
        path = entry["path"]
        if path in reported:
            continue
        rendered_entry = rendered.get(path)
        if rendered_entry is None:
            reported.add(path)
            findings.append(_finding(
                "unrendered", target,
                f"declares a {entry['kind']} capture of {path} but the rendered "
                f"scope does not contain it ({_capture_origin(entry)}); the runner "
                "was never told to capture it",
                subject=path,
            ))
            continue
        difference = _rendered_difference(entry, rendered_entry)
        if difference is None:
            continue
        reported.add(path)
        findings.append(_finding(
            "unrendered", target,
            f"declares a {entry['kind']} capture of {path} {difference}",
            subject=path,
        ))
    return findings


def _is_loopback(address: str) -> bool:
    """Whether a listener address is bound to the local host only.

    A scoped IPv6 address carries a `%zone` suffix `ipaddress` will not parse, so
    it is stripped first; `localhost` is loopback by name. An address that is
    neither recognizably loopback nor parseable is treated as non-loopback,
    because the safe answer for an exposure check is to report it.
    """
    host = (address or "").split("%", 1)[0].strip("[]")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _listener_protocol(listener: dict) -> str:
    # Snapshots committed before the protocol field recorded TCP only, so a
    # record with no protocol is read as TCP rather than as a new exposure.
    return str(listener.get("protocol") or "tcp").lower()


def exposure_findings(snapshot: dict, target: str, allowed_sockets=None) -> list[dict]:
    """`exposed` findings for every non-loopback listener, whatever it binds.

    A listener is permitted only when it is loopback, or one of the declared
    sockets: the fleet edge (`EDGE_LISTENERS`), the test-bed and client sockets a
    host holds for itself (`surface.virt_sockets`, `surface.client_sockets`), and
    what this one target offers its own LAN (`surface.lan_services`, the
    permits from `surface.LAN_SERVICES`). The last set is declared rather than
    closed: a home target (`surface.is_local`) keeps the services it exists to
    provide, and `AGENTS.md` ("Exposure is declared per target") says so.

    A `(protocol, None)` entry is a wildcard for that protocol — the service
    binds an ephemeral port, so any port on that protocol is the declared
    listener, and the same port on another protocol is not. A wildcard bind and
    a bind to a target's own declared address are treated the same: both face
    the network.
    """
    allowed_sockets = EDGE_LISTENERS if allowed_sockets is None else allowed_sockets
    findings: list[dict] = []
    seen: set = set()
    for listener in snapshot.get("listeners") or []:
        address = listener.get("address", "")
        port = listener.get("port")
        protocol = _listener_protocol(listener)
        if _is_loopback(address):
            continue
        if (protocol, port) in allowed_sockets or (protocol, None) in allowed_sockets:
            continue
        key = (protocol, address, port)
        if key in seen:
            continue
        seen.add(key)
        findings.append(_finding(
            "exposed", target,
            f"{protocol} {address}:{port} listens outside loopback — only the proxy and ssh "
            "may face the public",
            subject=f"{protocol} {address}:{port}",
        ))
    return findings


def _default_incoming_policy(firewall: dict) -> str | None:
    """The normalized default-incoming policy, derived for an older snapshot.

    Current facts write `default_incoming_policy`; a snapshot taken before that
    field carries only the raw `default_incoming` string ("deny (incoming)"),
    whose first word is the policy.
    """
    policy = firewall.get("default_incoming_policy")
    if policy:
        return str(policy).lower()
    raw = firewall.get("default_incoming")
    if not raw:
        return None
    return str(raw).split()[0].lower()


def firewall_findings(snapshot: dict, target: str, allowed_ports=None,
                      lan_permits=(), *, expects_firewall: bool = True) -> list[dict]:
    """`exposed` findings for an unsafe or unknown observed firewall state.

    The fleet policy is an active firewall, default-incoming deny, admitting
    only the TCP edge ports (ssh, proxy). An inactive, permissive, unreadable or
    unknown firewall is not a pass. A snapshot whose observation predates the
    normalized admission set (`incoming_allow`) is reported as unknown rather
    than read as "nothing admitted": a missing field is not evidence of safety.
    A snapshot with no `firewall` key at all is unknown too — an unobserved
    firewall must not read as a working one.

    `expects_firewall` is the threat model, not the observation. A `provider:
    local` target is a trusted home target (`surface.is_local`): `AGENTS.md`
    ("Exposure is declared per target") makes its listeners declared rather than
    closed, so with `expects_firewall=False` none of the states above is a
    finding — an absent, unreadable, inactive, permissive, unknown-policy or
    legacy-admission firewall is a target that does not have one, and having none
    is not a defect there. What the target *does* admit is still judged exactly as
    below, because a firewall that is present and admits something undeclared is
    a fact about the target either way; a target with no firewall reports nothing.

    `lan_permits` are the LAN services this one target declares (`surface.
    lan_permits`). An admission whose `(protocol, port)` matches one is judged
    against the network it was declared for rather than against the edge set, so
    the declared SMB door is not reported as "outside the edge ports" — but an
    admission from anywhere other than that network is, because a permit scoped
    to the LAN is not an allowance to admit the internet. An admission the
    observation cannot place (no `source`: a legacy snapshot, or a line the fact
    could not parse) is reported too: an unrecorded source is not evidence of
    scoping, and the safe answer for an exposure check is to report it.
    """
    allowed_ports = EDGE_ALLOWED_PORTS if allowed_ports is None else allowed_ports
    # A permit with `port: None` describes an ephemeral *listener*; an admission
    # always names a port, so the wildcard is dropped here rather than keyed as
    # `(protocol, None)` where no rule could ever match it.
    lan_networks = {
        (str(permit["protocol"]).lower(), permit["port"]): permit["network"]
        for permit in lan_permits or ()
        if permit.get("port") is not None
    }
    firewall = snapshot.get("firewall")

    if not expects_firewall:
        # A trusted target is not required to have a firewall; one it happens to
        # have is read only for what it admits.
        return _admission_findings(
            (firewall or {}).get("incoming_allow") or [],
            target, allowed_ports, lan_networks,
        )

    if firewall is None:
        return [_finding(
            "exposed", target,
            "no firewall state was observed — an absent firewall fact is not evidence that "
            "ingress is denied; refresh the snapshot",
            subject="firewall",
        )]

    if not firewall.get("readable"):
        return [_finding(
            "exposed", target,
            "firewall state is unreadable — a denied probe or an absent backend is not a "
            "working firewall; nothing verifies the default-deny ingress policy",
            subject="firewall",
        )]

    active = firewall.get("active")
    if active is None:
        return [_finding(
            "exposed", target,
            "firewall state is unknown — neither active nor inactive was observed",
            subject="firewall",
        )]

    findings: list[dict] = []
    if not active:
        findings.append(_finding(
            "exposed", target,
            "firewall is inactive — nothing enforces the default-deny ingress policy",
            subject="firewall-active",
        ))

    policy = _default_incoming_policy(firewall)
    if policy is None:
        findings.append(_finding(
            "exposed", target, "firewall default-incoming policy is unknown",
            subject="firewall-policy",
        ))
    elif policy != "deny":
        findings.append(_finding(
            "exposed", target,
            f"firewall default-incoming policy is {policy}, not deny",
            subject="firewall-policy",
        ))

    if "incoming_allow" not in firewall:
        findings.append(_finding(
            "exposed", target,
            "firewall admission set is not recorded in this snapshot (legacy observation); "
            "refresh the snapshot before judging what the firewall admits",
            subject="firewall-admissions",
        ))
    else:
        findings.extend(_admission_findings(
            firewall.get("incoming_allow") or [], target, allowed_ports, lan_networks,
        ))
    return findings


def _admission_findings(records, target: str, allowed_ports, lan_networks: dict) -> list[dict]:
    """`exposed` for each admission wider than, or other than, what was declared.

    Split out so a `local` target is judged on the admissions it makes without
    the rest of `firewall_findings`'s state checks, which do not apply to a target
    that is not required to have a firewall.
    """
    findings: list[dict] = []
    for record in records:
        port = record.get("port")
        protocol = str(record.get("protocol") or "any").lower()
        network = lan_networks.get((protocol, port))
        subject = f"firewall-admission:{protocol}:{port}"
        if network is not None:
            source = record.get("source")
            if source is None:
                findings.append(_finding(
                    "exposed", target,
                    f"firewall admits {protocol} {port} for the declared LAN service "
                    f"but the observation records no source for the admission — an "
                    f"unrecorded source is not evidence it is scoped to {network}; "
                    "refresh the snapshot",
                    subject=subject,
                ))
            elif str(source).strip() != network:
                findings.append(_finding(
                    "exposed", target,
                    f"firewall admits {protocol} {port} from {source}, but the declared "
                    f"LAN service is offered to {network} only",
                    subject=subject,
                ))
        elif port is None:
            findings.append(_finding(
                "exposed", target,
                "firewall admits an unidentified application profile "
                f"({record.get('protocol') or 'any'}) — its port is unknown",
                subject=subject,
            ))
        elif port not in allowed_ports:
            findings.append(_finding(
                "exposed", target,
                f"firewall admits incoming port {port}, outside the edge set "
                f"{sorted(allowed_ports)}",
                subject=subject,
            ))
        elif protocol not in EDGE_ALLOWED_PROTOCOLS:
            findings.append(_finding(
                "exposed", target,
                f"firewall admits {protocol} on edge port {port} — the edge services "
                f"(ssh, proxy) are {sorted(EDGE_ALLOWED_PROTOCOLS)} only",
                subject=subject,
            ))
    return findings


def compare(snapshot: dict, routes=None, deployments=None, data=None,
            now=None, max_age_days: int = DEFAULT_MAX_AGE_DAYS,
            max_backup_age_hours: int = DEFAULT_MAX_BACKUP_AGE_HOURS,
            mirror_target=None,
            max_mirror_age_hours: int = DEFAULT_MAX_MIRROR_AGE_HOURS,
            durable_copy_target=None,
            max_second_copy_age_hours: int = DEFAULT_MAX_SECOND_COPY_AGE_HOURS) -> list[dict]:
    """Inventory against one snapshot.

    `mirror_target` names the one target that declares a LAN mirror and defaults
    to the declaration's answer; the mirror is reported only on that target, so a
    snapshot of any other target with a stray `mirror` record is not read as one.

    `durable_copy_target` names the one target that holds the second copy, the
    same way and for the same reason: the copy is judged only on its holder, and
    on that holder it stands in for the capture health it deliberately has none of
    (`backup_findings`).

    Record findings are judged at `collected_at`, not at `now`: a snapshot is
    evidence at the moment it was taken, and an age that grows because nobody
    re-observed is not a fact about the target. The snapshot's own age is reported
    separately, and it is the only statement drift makes about how old the evidence
    is. Liveness is the target's own job — its pusher reads the live record hourly.
    """
    routes = surface.ROUTES if routes is None else routes
    deployments = surface.DEPLOYMENTS if deployments is None else deployments
    data = surface.DATA if data is None else data
    if mirror_target is None:
        mirror_target = surface.mirror_target()
    if durable_copy_target is None:
        durable_copy_target = surface.durable_copy_target()
    now = now or datetime.now(timezone.utc)

    target = snapshot["target"]
    attempt = snapshot.get("last_attempt") or {}
    declared = {r["host"] for r in routes if r["target"] == target}
    served = set(snapshot.get("served_hosts") or [])

    findings: list[dict] = []

    # What the fleet could not see comes first, and alone when there is no body: a
    # failed observation makes every category look wrong, and "everything is missing"
    # is what a naive comparison says about a target nobody managed to look at.
    if attempt.get("ok") is False:
        seen = snapshot.get("collected_at") or "never"
        findings.append(_finding(
            "unreachable", target,
            f"last attempt at {attempt.get('at')} failed: {attempt.get('error')}; "
            f"last seen {seen}",
        ))
    if not snapshot.get("collected_at"):
        return findings

    for host in sorted(served - declared):
        findings.append(_finding(
            "undeclared", target,
            f"serves {host} but the inventory does not declare it",
            subject=host,
        ))
    for host in sorted(declared - served):
        findings.append(_finding(
            "missing", target,
            f"declares {host} but the target does not serve it",
            subject=host,
        ))

    # The edge set is the floor; a host adds its own allowances for itself only —
    # test-bed sockets on the target that hosts the bed, client sockets a host opened
    # to receive a reply, and LAN services one target offers its own network. Four
    # sets, four questions: what the fleet serves, what a disposable host must
    # hold, what a host holds as a client, and what a declared LAN-only target
    # offers the network beside it.
    findings.extend(exposure_findings(
        snapshot, target,
        allowed_sockets=(EDGE_LISTENERS | surface.virt_sockets(target)
                         | surface.client_sockets() | surface.lan_services(target))))
    findings.extend(firewall_findings(
        snapshot, target, lan_permits=surface.lan_permits(target),
        expects_firewall=not surface.is_local(target),
    ))

    # Two clocks, and each says one thing. `collected` is when these records were
    # read: every record below is judged against it, because a record cannot age
    # after it was captured — a snapshot that showed a healthy fleet three days ago
    # must not become a report that the fleet is dying. `now` is used for the one
    # question that is about the evidence itself, below.
    collected = datetime.fromisoformat(snapshot["collected_at"])
    if collected.tzinfo is None:
        collected = collected.replace(tzinfo=timezone.utc)
    age = now - collected
    if age > timedelta(days=max_age_days):
        findings.append(_finding(
            "stale", target, f"snapshot is {age.days} days old (limit {max_age_days})",
            subject="snapshot",
        ))

    findings.extend(backup_findings(
        snapshot, target, collected, max_backup_age_hours,
        is_mirror=target == mirror_target,
        max_mirror_age_hours=max_mirror_age_hours,
        is_durable_copy=target == durable_copy_target,
        max_second_copy_age_hours=max_second_copy_age_hours,
    ))

    for name, deployment in deployments.items():
        if deployment["target"] != target:
            continue
        entry = data.get(name, {})
        if entry.get("persists_state") and not entry.get("paths"):
            findings.append(_finding(
                "unbacked", target, f"{name} persists state but declares no data path",
                subject=name,
            ))

    findings.extend(rendered_scope_findings(snapshot, target))
    findings.extend(unit_findings(snapshot, target, deployments))
    findings.extend(env_file_findings(snapshot, target, deployments=deployments))
    findings.extend(security_findings(snapshot, target, collected))
    findings.extend(imagewatch_findings(snapshot, target, collected))
    findings.extend(mirror_findings(snapshot, target, collected))
    return findings


def main() -> int:
    snapshots = sorted(SNAPSHOT_DIR.glob("*.json"))
    if not snapshots:
        print("no snapshots — run observe.py first", file=sys.stderr)
        return 2

    findings: list[dict] = []
    refused = 0
    for path in snapshots:
        try:
            snapshot = load_snapshot(path)
        except UnknownSnapshotVersion as refusal:
            print(f"drift: {refusal}", file=sys.stderr)
            refused += 1
            continue
        findings.extend(compare(snapshot))
    if refused:
        # A document this code cannot read is not a clean answer about that target.
        return 2

    if not findings:
        print("no drift")
        return 0

    for finding in findings:
        print(f"{finding['category']:10} {finding['target']:22} {finding['detail']}")
        print(f"{'':10} {'':22} → {finding['resolution']}")
    print(f"\n{len(findings)} findings")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
