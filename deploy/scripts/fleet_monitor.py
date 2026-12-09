#!/usr/bin/env python3
"""fleet-monitor: push a target's backup and host health to the prober.

Installed on every target as `/usr/local/bin/fleet-monitor` and driven by one
systemd unit pair: `fleet-monitor.service` (oneshot, two pushes) on an hourly
timer. Everything target-specific is in `/etc/fleet-monitor/scope.json`, which
is rendered from `surface.py` by `deploy/monitor_pusher.py`; this script holds no
host name, no URL and no secret.

The push is the signal, so it is the shape gatus accepts (v5.38.0,
`api/external_endpoint.go`): a `POST` to
`/api/v1/endpoints/{key}/external?success=true|false[&error=...]` with the
endpoint's bearer token, answered `200`. A non-2xx or a network failure is the
silent case this exists to make visible, so it is a non-zero exit here even when
the decision itself was "healthy". There is no retry count and no debounce: the
first failed run posts `success=false` immediately, because the backup endpoint
carries `failure-threshold: 1` and must page on the first absence.

Three subcommands:

  * `backup` reads `/var/lib/fleet-backup/status.json` and applies the same
    staleness rule `drift.py` does — the numbers arrive in `scope.json`, rendered
    from `drift`'s own constants by the deploy file, so this runs on a target
    that does not have `drift` installed and there is no second copy of the
    thresholds. The reason text mirrors drift's findings.
  * `host` collects the four R4 predicates — root filesystem use,
    `/var/run/reboot-required` and how long it has existed, pending security
    upgrades and `systemctl is-active` over the declared unit list — and reports
    the bad ones. A reboot pending for more than a week fails the push; the rest
    of them warn.
  * `digest` is not implemented here: the weekly digest is owned by the watchdog
    on `apps.example.com`, which already holds the mail credential.

`--dry-run` prints the decision and the URL it would post to, and posts nothing.
The deploy file ends with `fleet-monitor host --dry-run` as its own verification.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

CONFIG_DIR = pathlib.Path("/etc/fleet-monitor")
SCOPE_FILE = CONFIG_DIR / "scope.json"
PUSH_ENV = CONFIG_DIR / "push.env"

# The capture record the backup runner owns; this script reads it the way the
# `BackupStatus` fact and `drift.py` do.
STATUS_FILE = pathlib.Path("/var/lib/fleet-backup/status.json")

# The token's key inside the root-only env file. The file is placed by the
# operator and is never rendered; only the value is read, and it is never
# printed.
TOKEN_KEY = "FLEET_PUSH_TOKEN"

# The push has to fail fast: an alarm path that waits is an alarm that does not
# arrive. Ten seconds is generous for one POST to the prober.
HTTP_TIMEOUT = 10

# The root filesystem is a predicate, not a metric: the target is in trouble long
# before it is full, and `drift.py` carries no capacity rule to import, so the
# one number this script holds is here, stated rather than buried in an `if`.
DISK_MAX_PERCENT = 90

# `/var/run/reboot-required` is written by the kernel and library updates and
# removed by the next boot, so its mtime is when the target started owing a reboot.
REBOOT_REQUIRED_FILE = pathlib.Path("/var/run/reboot-required")

# A pending reboot is a deadline, not a metric (design decision 9): the policy
# keeps targets patched, so a flag that survives a week means the patched kernel is
# installed and not running. 168 h is the "reboot within a week" rule the
# fleet adopts; a pending security *upgrade* stays a warning, because a new
# advisory is not an incident — a target that will not be rebooted is.
REBOOT_MAX_HOURS = 168

# `systemctl is-active` prints one line per unit in the order asked; the parser
# pairs them positionally, exactly as `facts.UnitStates` does.
SECURITY_UPGRADE_RE = re.compile(r"^Inst .*security")


def now() -> datetime:
    return datetime.now(timezone.utc)


def fail(message: str) -> "SystemExit":
    """One shape for every refusal, so journalctl reads as a list of reasons."""
    return SystemExit(f"fleet-monitor: {message}")


# ---------------------------------------------------------------- configuration


def load_scope(path: pathlib.Path = SCOPE_FILE) -> dict:
    """The rendered scope for this target: URLs, thresholds and the unit list."""
    try:
        document = json.loads(path.read_text())
    except FileNotFoundError:
        raise fail(f"{path} is missing; apply deploy/monitor_pusher.py to this target") from None
    except json.JSONDecodeError as error:
        raise fail(f"{path} is not valid JSON: {error}") from None
    if not isinstance(document, dict) or "backup_url" not in document:
        raise fail(f"{path} does not carry a backup_url")
    return document


def read_status(path: pathlib.Path = STATUS_FILE) -> dict:
    """The backup runner's record, or {} when it is absent or unreadable.

    Absent is not the same as never-run: both are the failure R1 exists to
    report, and `drift.py` treats the two identically — an unwritten status file
    is exactly what a job that never ran looks like.
    """
    try:
        document = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    return document if isinstance(document, dict) else {}


def load_token(path: pathlib.Path = PUSH_ENV) -> str:
    """The push token from its root-only env file, never echoed.

    The file is `FLEET_PUSH_TOKEN=...` in the same `0400 root` pattern as
    `/etc/fleet-backup/credentials`. A missing or malformed file is a named
    failure rather than an unauthenticated POST the prober answers `401`.
    """
    try:
        text = path.read_text()
    except FileNotFoundError:
        raise fail(
            f"{path} is missing; place the push token by hand, mode 0400 owned by root"
        ) from None
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        if value:
            values[key.strip()] = value.strip()
    token = values.get(TOKEN_KEY)
    if not token:
        raise fail(f"{path} does not define {TOKEN_KEY}")
    return token


# ------------------------------------------------------------------- decisions


def _age_of(timestamp, moment: datetime) -> timedelta | None:
    """ISO timestamp against `moment`; a naive value is taken to be UTC."""
    try:
        parsed = datetime.fromisoformat(str(timestamp))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return moment - parsed


def _hours(age: timedelta) -> int:
    return int(age.total_seconds() // 3600)


def _scheduled_reasons(scheduled: dict | None, moment: datetime, backup_hours: int) -> list[str]:
    """Findings for the timer's own record, or its absence.

    `drift._scheduled_findings` stays silent when the sub-object is absent,
    because an old snapshot predates it; here absence is a finding, because the
    pusher runs on the target and a missing `scheduled` record means the timer's
    capture has never recorded a success — the exact "timer never fired" case.
    """
    if not scheduled:
        return ["the scheduled capture has never recorded a success"]
    last_result = scheduled.get("last_result")
    if last_result in ("failed", "retention_failed"):
        label = "FAILED" if last_result == "failed" else "retention failed"
        return [
            f"scheduled capture {label} at {scheduled.get('last_attempt', 'an unknown time')}: "
            f"{str(scheduled.get('error') or 'no detail recorded')[:120]}. "
            f"Last good scheduled: {scheduled.get('last_pass') or 'never'}"
        ]
    last_pass = scheduled.get("last_pass")
    if not last_pass:
        return ["the scheduled capture has never recorded a success"]
    age = _age_of(last_pass, moment)
    if age is None:
        return [f"last scheduled capture pass {last_pass} is unreadable"]
    if age > timedelta(hours=backup_hours):
        return [f"last scheduled capture success is {_hours(age)} h old (limit {backup_hours} h)"]
    return []


def _same_attempt(status: dict, scheduled: dict | None) -> bool:
    """Whether the top-level failure and the scheduled failure are one attempt.

    A failed *scheduled* run is written twice by the runner — under the top-level
    `result` and under `scheduled` — from the same attempt timestamp, so the push
    names it once (design.md). This mirrors `drift._same_attempt`; a manual
    failure at a different time stays a separate reason.
    """
    if not scheduled:
        return False
    if status.get("result") not in ("failed", "retention_failed"):
        return False
    if scheduled.get("last_result") not in ("failed", "retention_failed"):
        return False
    attempt = status.get("last_attempt")
    return bool(attempt) and attempt == scheduled.get("last_attempt")


def _top_level_reasons(status: dict, moment: datetime, backup_hours: int,
                       *, duplicate: bool = False) -> list[str]:
    """Findings from the top-level record: a failed run, or a stale success.

    When `duplicate` is set, the failed run is the same attempt the `scheduled`
    record names, so the detailed `scheduled` reason is the one reported and this
    copy of the incident is dropped.
    """
    reasons: list[str] = []
    attempt = status.get("last_attempt") or "an unknown time"
    last_success = status.get("last_success")
    age = None
    if last_success:
        age = _age_of(last_success, moment)
        if age is None:
            reasons.append(f"last backup success {last_success} is unreadable")
            last_success = None

    result = status.get("result")
    if result in ("failed", "retention_failed", "running"):
        if duplicate:
            return reasons
        if result == "running":
            # A capture takes minutes; only a run that never cleared is a
            # finding, or every push taken mid-backup would report staleness.
            started = _age_of(attempt, moment)
            if started is not None and started <= timedelta(hours=2):
                return reasons
            reasons.append(
                f"a run started at {attempt} has not finished; the target may have slept or the unit is stuck"
            )
            return reasons
        if last_success and age is not None:
            covered = (
                f"the good copy is {_hours(age)} h old (limit {backup_hours} h)"
                if age <= timedelta(hours=backup_hours)
                else f"no good copy is newer than {backup_hours} h — data at risk"
            )
        else:
            covered = "no success has ever been recorded — data at risk"
        if result == "retention_failed":
            reasons.append(
                f"capture succeeded but retention failed; {covered}. "
                "Look: restic forget refused; snapshots will accumulate"
            )
        else:
            reasons.append(
                f"last run FAILED at {attempt}; {covered}. "
                "Look: see `journalctl -u fleet-backup -n 80`"
            )
    elif not last_success:
        reasons.append("no backup success is recorded for the target")
    elif age is not None and age > timedelta(hours=backup_hours):
        reasons.append(f"last backup success is {_hours(age)} h old (limit {backup_hours} h)")
    return reasons


def _check_reasons(check: dict | None, moment: datetime, check_days: int) -> list[str]:
    """A failing, missing or overdue repository check, the fleet-wide early warning.

    A check that has never recorded a pass — the sub-object absent, or present
    with no `last_pass` — is a reason rather than a pass: an unwritten check is
    exactly what a check that never ran looks like. This wording mirrors
    `drift._check_findings`.
    """
    if not check:
        return ["no repository check has ever recorded a pass"]
    if check.get("last_result") == "failed":
        return [
            f"repository check FAILED at {check.get('last_attempt', 'an unknown time')}: "
            f"{str(check.get('error') or 'no detail recorded')[:120]}"
        ]
    last_pass = check.get("last_pass")
    if not last_pass:
        return ["no repository check has ever recorded a pass"]
    age = _age_of(last_pass, moment)
    if age is None:
        return [f"last check pass {last_pass} is unreadable"]
    if age > timedelta(days=check_days):
        return [f"repository check last passed {age.days} days ago (limit {check_days})"]
    return []


def _drill_reasons(drill: dict | None, moment: datetime, drill_days: int) -> list[str]:
    """A failed or overdue restore drill; only targets that carry one are checked."""
    if not drill:
        return []
    if drill.get("last_result") == "failed":
        return [
            f"restore drill FAILED at {drill.get('last_attempt', 'an unknown time')}: "
            f"{str(drill.get('error') or 'no detail recorded')[:120]}. "
            f"Last good drill: {drill.get('last_pass') or 'never'}"
        ]
    last_pass = drill.get("last_pass")
    if not last_pass:
        return ["no restore drill has ever passed on this target"]
    age = _age_of(last_pass, moment)
    if age is None:
        return [f"last drill pass {last_pass} is unreadable"]
    if age > timedelta(days=drill_days):
        return [
            f"last restore drill passed {age.days} days ago (limit {drill_days}); "
            "run `sudo fleet-backup drill`"
        ]
    return []


def _mirror_reasons(mirror: dict | None, moment: datetime, mirror_hours: int) -> list[str]:
    """A failed or stale LAN mirror refresh, reported apart from the durable copy.

    Only the target that declares a mirror runs this (`scope["mirror"]`); the
    object-storage repository is the durable copy and is unaffected by the cache.
    An absent or empty record means the refresh has never run. This wording
    mirrors `drift._mirror_findings`.
    """
    if not mirror:
        return ["the mirror has never recorded a refresh"]
    if mirror.get("last_result") == "failed":
        return [
            f"mirror refresh FAILED at {mirror.get('last_attempt', 'an unknown time')}: "
            f"{str(mirror.get('error') or 'no detail recorded')[:120]}. "
            f"Last good mirror: {mirror.get('last_pass') or 'never'} — the mirror is a "
            "cache; the object-storage copy is unaffected"
        ]
    last_pass = mirror.get("last_pass")
    if not last_pass:
        return ["the mirror has never recorded a refresh"]
    age = _age_of(last_pass, moment)
    if age is None:
        return [f"last mirror refresh {last_pass} is unreadable"]
    if age > timedelta(hours=mirror_hours):
        return [
            f"last mirror refresh is {_hours(age)} h old (limit {mirror_hours} h) — the LAN "
            "cache is stale; the object-storage copy is unaffected"
        ]
    return []


def _second_copy_reasons(second_copy: dict | None, moment: datetime, copy_hours: int) -> list[str]:
    """A failed or overdue durable-copy refresh: the holder's whole backup health.

    The holder captures nothing by design, so this is not one check beside a
    capture's — on that target it *is* the backup record, and a missing sub-object
    is a reason rather than a pass, exactly as in `_mirror_reasons`. The wording
    never says "mirror": the copy is the durability tier, the mirror a cache, and
    a reader who confused them would go looking on the wrong target. This mirrors
    `drift._second_copy_findings`, and the equivalence test pins the two together.
    """
    if not second_copy:
        return [
            "the durable copy has never recorded a run — check "
            "`systemctl status fleet-second-copy.timer`"
        ]
    if second_copy.get("last_result") == "failed":
        return [
            f"second-copy refresh FAILED at {second_copy.get('last_attempt', 'an unknown time')}: "
            f"{str(second_copy.get('error') or 'no detail recorded')[:120]}. "
            f"Last good copy: {second_copy.get('last_pass') or 'never'} — run "
            "`fleet-backup second-copy` and check `systemctl status fleet-second-copy.timer`"
        ]
    last_pass = second_copy.get("last_pass")
    if not last_pass:
        return [
            "the durable copy has never recorded a run — check "
            "`systemctl status fleet-second-copy.timer`"
        ]
    age = _age_of(last_pass, moment)
    if age is None:
        return [f"last second-copy pass {last_pass} is unreadable"]
    if age > timedelta(hours=copy_hours):
        return [
            f"last second-copy refresh is {_hours(age)} h old (limit {copy_hours} h) — the "
            "durable copy is behind; run `fleet-backup second-copy` or check "
            "`systemctl status fleet-second-copy.timer`"
        ]
    return []


def backup_decision(status: dict, thresholds: dict, moment: datetime | None = None,
                    *, is_mirror: bool = False,
                    is_durable_copy: bool = False) -> tuple[bool, str]:
    """`(success, reason)` for the backup record, using drift's staleness rule.

    The rule is `drift.backup_findings`: the timer's `scheduled` sub-object, the
    top-level result, the weekly check, the monthly drill and — only on the target
    that declares one — the LAN mirror. A failed scheduled run is written to both
    the top-level and `scheduled` records; it is reported once, from the detailed
    `scheduled` record. Only the numbers travel (`thresholds`, rendered from
    drift's constants into `scope.json` by `deploy/monitor_pusher.py`); the wording
    mirrors drift's findings so the push and a `drift.py` run read the same thing.

    `is_durable_copy` is read on the one target that holds the second copy, and it
    substitutes the signal rather than exempting the push: the holder captures
    nothing by design (design.md D-4), so its status file carries no capture,
    scheduled, check or drill record to judge. There the copy's freshness is the
    whole of the backup decision, which is why this returns before the absent-status
    branch — an absent status file on the holder means the copy has never run, not
    that the target has nothing to report.
    """
    moment = moment or now()
    if is_durable_copy:
        reasons = _second_copy_reasons(
            status.get("second_copy"), moment, int(thresholds["second_copy_hours"])
        )
        if reasons:
            return False, "; ".join(reasons)
        return True, "the durable second copy is fresh"

    backup_hours = int(thresholds["backup_hours"])
    check_days = int(thresholds["check_days"])
    drill_days = int(thresholds["drill_days"])

    if not status:
        return False, (
            "no backup status on this target (/var/lib/fleet-backup/status.json is absent) "
            "— nothing is backed up here yet"
        )

    duplicate = _same_attempt(status, status.get("scheduled"))
    reasons: list[str] = []
    reasons.extend(_top_level_reasons(status, moment, backup_hours, duplicate=duplicate))
    reasons.extend(_scheduled_reasons(status.get("scheduled"), moment, backup_hours))
    reasons.extend(_check_reasons(status.get("check"), moment, check_days))
    reasons.extend(_drill_reasons(status.get("drill"), moment, drill_days))
    if is_mirror:
        reasons.extend(_mirror_reasons(status.get("mirror"), moment, int(thresholds["mirror_hours"])))

    if reasons:
        return False, "; ".join(reasons)
    return True, "the scheduled capture is fresh, the check is current and the drill has passed"


def host_decision(facts: dict) -> tuple[bool, str]:
    """`(success, text)` from the stored predicates.

    Pure, so a fabricated fact map proves the predicate logic without a host.

    Three predicates **fail the push** and two are reported without failing it,
    and the split is deliberate. A full filesystem and a dead unit are incidents:
    the target is losing data or serving an error *now*, and the alarm must fire. So
    is a reboot that has been pending for longer than `REBOOT_MAX_HOURS`: past a
    week it is no longer a chore between windows but a patched kernel that is not
    running, which is the state the patch was meant to end (design decision 9).
    A *fresh* pending reboot and pending security upgrades stay warnings — a new
    advisory and an update waiting for its window are expected, and paging
    hourly for weeks is how an alarm channel gets ignored, which is the failure
    mode M6 exists to prevent. They travel in the message text and in the weekly
    digest instead.
    """
    disk = facts.get("disk_percent")
    reboot_age = facts.get("reboot_required_age_hours")
    # The age is the stronger signal: a file that exists has an mtime, so an age
    # present means a reboot is pending even if the boolean was collected apart.
    rebooting = bool(facts.get("reboot_required")) or reboot_age is not None
    upgrades = facts.get("security_upgrades")
    states = facts.get("units") or {}

    problems: list[str] = []
    warnings: list[str] = []
    if disk is not None and disk >= DISK_MAX_PERCENT:
        problems.append(f"root filesystem {disk}% used (limit {DISK_MAX_PERCENT}%)")
    for unit in sorted(states):
        if states[unit] != "active":
            problems.append(f"{unit} is {states[unit]}")
    if reboot_age is not None and reboot_age > REBOOT_MAX_HOURS:
        problems.append(
            f"a reboot has been required for {reboot_age} h (limit {REBOOT_MAX_HOURS} h) — "
            "the patched kernel is installed but not running. "
            "Look: /var/run/reboot-required.pkgs; fix: `sudo systemctl reboot` in a window"
        )
    elif rebooting:
        aged = f", {reboot_age} h old" if reboot_age is not None else ""
        warnings.append(f"a reboot is required (/var/run/reboot-required exists{aged})")
    if upgrades is None:
        # Unknown, not zero: the probe failed or apt is broken, and a clean
        # summary would be a claim nothing supports. Still a warning — pending
        # upgrades are not an incident, and neither is an unreadable count.
        warnings.append("pending security upgrades unknown — the apt probe did not run or failed")
    elif upgrades:
        warnings.append(f"{upgrades} pending security upgrade{'s' if upgrades != 1 else ''}")

    summary = f"root filesystem {disk}% used" if disk is not None else "root filesystem usage unknown"
    if states:
        summary += f", {len(states)} watched unit{'s' if len(states) != 1 else ''} checked"
    if warnings:
        summary += "; warning: " + "; ".join(warnings)
    if problems:
        return False, "; ".join(problems) + (f" (also: {'; '.join(warnings)})" if warnings else "")
    return True, summary


# --------------------------------------------------------------------- probing


def _disk_percent() -> int | None:
    """Root filesystem use, as `df -P /` reports it (the same source observe.py reads)."""
    try:
        result = subprocess.run(["df", "-P", "/"], capture_output=True, text=True, timeout=HTTP_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    fields = lines[-1].split()
    if len(fields) < 5:
        return None
    value = fields[4].rstrip("%")
    return int(value) if value.isdigit() else None


def _pending_security_upgrades() -> int | None:
    """Count of `^Inst ...security` lines in `apt-get -s dist-upgrade`.

    Simulated, so no network and no change: the number is what apt would
    install from a security archive, the same predicate observe.py's
    upgradable fact expresses. A probe that cannot run, or an apt that exits
    non-zero, reports `None` — unknown — because an unreadable answer is not
    evidence that zero updates are pending; a broken apt must read as broken
    here, not as a perpetually clean target.
    """
    try:
        result = subprocess.run(
            ["apt-get", "-s", "dist-upgrade"],
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, "DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return sum(1 for line in result.stdout.splitlines() if SECURITY_UPGRADE_RE.match(line))


def _reboot_required_age_hours(moment: datetime | None = None) -> int | None:
    """Whole hours since `/var/run/reboot-required` was written, or None.

    Absent is `None`, never 0: "no pending reboot" and "a reboot pending for zero
    hours" are different states, and a 0 would read as the second — a fresh file,
    which is the one reading that must never stand in for a stale one. A stat
    that fails for any other reason is unknown for the same reason.

    The clock is taken as monotonic in intent but not in fact: a file whose mtime
    is in the future (a clock stepped backwards since the write) is fresh, not
    negative, so the floor is zero rather than the raw difference.
    """
    try:
        mtime = REBOOT_REQUIRED_FILE.stat().st_mtime
    except OSError:
        return None
    written = datetime.fromtimestamp(mtime, timezone.utc)
    return max(0, _hours((moment or now()) - written))


def _unit_states(units: list[str]) -> dict[str, str]:
    """`systemctl is-active` per declared unit, paired positionally."""
    if not units:
        return {}
    try:
        result = subprocess.run(
            ["systemctl", "is-active", *units], capture_output=True, text=True, timeout=HTTP_TIMEOUT
        )
    except (OSError, subprocess.SubprocessError):
        return {unit: "unknown" for unit in units}
    lines = result.stdout.splitlines()
    return {unit: (lines[index].strip() if index < len(lines) else "unknown") for index, unit in enumerate(units)}


def collect_host(units: list[str]) -> dict:
    """The R4 predicates and the pending reboot's age, gathered without changing anything."""
    return {
        "disk_percent": _disk_percent(),
        "reboot_required": REBOOT_REQUIRED_FILE.exists(),
        "reboot_required_age_hours": _reboot_required_age_hours(),
        "security_upgrades": _pending_security_upgrades(),
        "units": _unit_states(units),
    }


# ------------------------------------------------------------------------ push


def display_url(url: str) -> str:
    """Scheme, host and path only — never the query, and never a credential."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def post_result(url: str, token: str, success: bool, reason: str) -> int:
    """POST one result to gatus; 0 when it was accepted, non-zero when not.

    `success` and `error` are query parameters (`api/external_endpoint.go`): the
    endpoint key is the URL path, the value of the decision is `success=`, and
    the reason travels as `error=` only when the decision was a failure — gatus
    ignores `error` on a success.
    """
    query = {"success": "true" if success else "false"}
    if not success and reason:
        query["error"] = reason
    separator = "&" if "?" in url else "?"
    target = f"{url}{separator}{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(
        target,
        data=b"",
        method="POST",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            status = response.status
    except urllib.error.HTTPError as error:
        # A non-2xx means gatus refused the push: a missing or wrong token, an
        # unknown endpoint key. That is the silent case, and it must be loud.
        print(f"push failed: HTTP {error.code} from {display_url(url)}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as error:
        print(f"push failed: {error} from {display_url(url)}", file=sys.stderr)
        return 1
    if status not in (200, 202):
        print(f"push reported {status} from {display_url(url)}", file=sys.stderr)
        return 1
    print(f"pushed success={query['success']} to {display_url(url)}")
    return 0


def marked(success: bool, reason: str) -> str:
    """The reason as it travels: a failed run says so.

    The prober reports one state for every `success=false`, so without the marker
    the relay cannot tell a failed capture from a target that stopped pushing —
    and announces both as a target that is not answering.
    """
    if success or not reason or reason.startswith("failed: "):
        return reason
    return f"failed: {reason}"


def _report(url: str, success: bool, reason: str, *, dry_run: bool) -> int:
    """Print the decision, then either post it or say what would be posted."""
    print(f"decision: {'ok' if success else 'FAILED'} — {reason}")
    if dry_run:
        print(f"dry-run: would POST success={str(success).lower()} to {display_url(url)}")
        return 0
    return post_result(url, load_token(), success, marked(success, reason))


# ------------------------------------------------------------------ subcommands


def cmd_backup(scope: dict, *, dry_run: bool) -> int:
    success, reason = backup_decision(
        read_status(), scope["thresholds"], is_mirror=bool(scope.get("mirror")),
        is_durable_copy=bool(scope.get("durable_copy")),
    )
    return _report(scope["backup_url"], success, reason, dry_run=dry_run)


def cmd_host(scope: dict, *, dry_run: bool) -> int:
    success, summary = host_decision(collect_host(scope.get("units") or []))
    return _report(scope["host_url"], success, summary, dry_run=dry_run)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="fleet-monitor")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("backup", "report the scheduled capture's health to the prober"),
        ("host", "report the host predicates to the prober"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--dry-run", action="store_true", help="print the decision and post nothing")

    sub.add_parser("digest", help="owned by the watchdog; not sent here")

    args = parser.parse_args(argv)

    if args.command == "digest":
        raise fail("the weekly digest is owned by the watchdog; this runner never sends it")

    scope = load_scope()
    if args.command == "backup":
        return cmd_backup(scope, dry_run=args.dry_run)
    return cmd_host(scope, dry_run=args.dry_run)


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SystemExit as exit_signal:
        if isinstance(exit_signal.code, str):
            print(exit_signal.code, file=sys.stderr)
            raise SystemExit(1) from None
        raise
