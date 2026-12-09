#!/usr/bin/env python3
"""fleet-imagewatch: the weekly container-image watch.

Installed on every target as `/usr/local/bin/fleet-imagewatch` and driven by
`fleet-imagewatch.service` on a weekly `fleet-imagewatch.timer`. Everything
target-specific is in `/etc/fleet-imagewatch/scope.json`, rendered from
`surface.py` by `deploy/imagewatch.py`; this script holds no host name, no path
and no secret.

Three behaviours matter more than the rest:

  * **It changes nothing.** It refreshes Trivy's vulnerability database, scans the
    declared image refs and writes one status document. The fix path for a
    vulnerable image is a reviewed stack change, never this runner.
  * **A run that did not complete records no success.** `status.json` keeps its
    previous `last_success` and gains `result: "failed"`, so a broken watch is
    never mistaken for a clean one.
  * **It never claims more than it checked.** The tag pins in the scope are what
    the declaration owns; the digest the registry resolved for each ref is
    recorded beside the findings, so a future digest-pinning pass is reviewable.

Usage:
    fleet-imagewatch run                # the weekly run
    fleet-imagewatch run --scheduled    # the timer's run; records timer health
    fleet-imagewatch run --dry-run      # print the plan, read nothing, POST nothing
    fleet-imagewatch status             # print the last record
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

CONFIG_DIR = pathlib.Path("/etc/fleet-imagewatch")
SCOPE_FILE = CONFIG_DIR / "scope.json"
STATE_DIR = pathlib.Path("/var/lib/fleet-imagewatch")
STATUS_FILE = STATE_DIR / "status.json"

# Trivy's own cache, pinned beside the runner's state so the database build date
# is always read from a known path. Explicitly not captured: it is rebuilt by
# `--download-db-only`, and a rebuild re-downloads it.
CACHE_DIR = STATE_DIR / "cache"
DB_METADATA = CACHE_DIR / "db" / "metadata.json"

# The push token lives beside the monitor pusher's, because it is the same kind of
# secret for the same prober. Placed by hand, mode 0400, owned by root.
PUSH_ENV = pathlib.Path("/etc/fleet-monitor/push.env")
TOKEN_KEY = "FLEET_PUSH_TOKEN"

HTTP_TIMEOUT = 30
SCAN_TIMEOUT = 600
SEVERITIES = {"critical", "high"}


class SourceError(RuntimeError):
    """A source the scope asked for could not be read this run."""


# ------------------------------------------------------------------ primitives


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fail(message: str) -> "SystemExit":
    raise SystemExit(f"fleet-imagewatch: {message}")


def load_scope(path: pathlib.Path = SCOPE_FILE) -> dict:
    try:
        document = json.loads(path.read_text())
    except FileNotFoundError:
        raise fail(f"{path} is missing; deploy it from deploy/imagewatch.py") from None
    except json.JSONDecodeError as error:
        raise fail(f"{path} is not valid JSON: {error}") from None
    if not isinstance(document, dict) or "target" not in document:
        raise fail(f"{path} does not carry a target")
    if not isinstance(document.get("images"), list):
        raise fail(f"{path} does not carry an image list")
    return document


def read_status(path: pathlib.Path = STATUS_FILE) -> dict:
    try:
        document = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    return document if isinstance(document, dict) else {}


def write_status(patch: dict, path: pathlib.Path = STATUS_FILE) -> dict:
    """Merge into the record, so a failed run keeps the last success."""
    document = {**read_status(path), **patch}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)
    return document


def write_scheduled(patch: dict, path: pathlib.Path = STATUS_FILE) -> dict:
    """Merge into the `scheduled` sub-object, which a top-level merge replaces."""
    current = read_status(path).get("scheduled") or {}
    return write_status({"scheduled": {**current, **patch}}, path)


def _run(command: list[str], timeout: int = SCAN_TIMEOUT) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, capture_output=True, text=True, timeout=timeout,
        env={
            "LC_ALL": "C",
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "TRIVY_CACHE_DIR": str(CACHE_DIR),
        },
    )


VERSION_LINE = re.compile(r"^Version:\s*(\S+)", re.MULTILINE)


def trivy_version() -> str:
    """The installed Trivy version, or `unknown` when it cannot be read."""
    try:
        result = _run(["trivy", "version"], timeout=60)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if result.returncode != 0:
        return "unknown"
    match = VERSION_LINE.search(result.stdout or "")
    return match.group(1) if match else "unknown"


def db_updated_at(path: pathlib.Path = DB_METADATA) -> str | None:
    """The vulnerability database's own build date, or None when unreadable."""
    try:
        metadata = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    updated = metadata.get("UpdatedAt") if isinstance(metadata, dict) else None
    return str(updated) if updated else None


def refresh_db() -> None:
    """Refresh the vulnerability database; scans never refresh it themselves."""
    try:
        result = _run(["trivy", "image", "--download-db-only"])
    except FileNotFoundError:
        raise SourceError("trivy is not installed; the deploy owns the binary") from None
    except (OSError, subprocess.SubprocessError) as error:
        raise SourceError(f"database refresh: {error}") from None
    if result.returncode != 0:
        raise SourceError(
            f"database refresh: {result.stderr.strip()[-300:] or 'exit ' + str(result.returncode)}"
        ) from None


# --------------------------------------------------------------------- scanning


SCAN_FLAGS = [
    "--format", "json",
    "--severity", "HIGH,CRITICAL",
    "--ignore-unfixed",
    "--skip-db-update",
    "--skip-java-db-update",
    "--offline-scan",
    "--skip-version-check",
    "--disable-telemetry",
    "--exit-code", "1",
]

# A vulnerability database older than this is not a database, it is a
# fossil: the refresh step either did not happen or the upstream stopped
# publishing. Either way the scan that follows cannot claim to have checked.
DB_MAX_AGE_DAYS = 8


def scan_image(ref: str) -> dict:
    """Scan one ref; exit 1 means findings, any other non-zero exit is a failure."""
    try:
        result = _run(["trivy", "image", *SCAN_FLAGS, ref])
    except FileNotFoundError:
        raise SourceError("trivy is not installed; the deploy owns the binary") from None
    except (OSError, subprocess.SubprocessError) as error:
        raise SourceError(f"scan of {ref}: {error}") from None
    if result.returncode not in (0, 1):
        raise SourceError(
            f"scan of {ref}: {result.stderr.strip()[-300:] or 'exit ' + str(result.returncode)}"
        ) from None
    try:
        return json.loads(result.stdout or "{}")
    except json.JSONDecodeError as error:
        raise SourceError(f"scan of {ref} did not return JSON: {error}") from None


def parse_trivy(document: dict, name: str, ref: str) -> tuple[list[dict], str | None]:
    """Findings plus the digest the registry resolved, when Trivy reports one."""
    if not isinstance(document, dict):
        raise SourceError(f"scan of {ref} did not return an object")
    metadata = document.get("Metadata") or {}
    digests = metadata.get("RepoDigests") or []
    resolved = digests[0] if digests else metadata.get("ImageID")
    findings = []
    for result in document.get("Results") or []:
        for vulnerability in (result or {}).get("Vulnerabilities") or []:
            severity = str(vulnerability.get("Severity") or "").lower()
            if severity not in SEVERITIES:
                continue
            findings.append(
                {
                    "kind": "image",
                    "source": "trivy",
                    "subject": name,
                    "ref": ref,
                    "resolved": resolved,
                    "id": vulnerability.get("VulnerabilityID"),
                    "package": vulnerability.get("PkgName"),
                    "installed": vulnerability.get("InstalledVersion"),
                    "fixed": vulnerability.get("FixedVersion") or None,
                    "severity": severity,
                    "title": vulnerability.get("Title"),
                }
            )
    return findings, resolved


# ------------------------------------------------------------------------ push


def load_token(path: pathlib.Path = PUSH_ENV) -> str:
    try:
        text = path.read_text()
    except FileNotFoundError:
        raise fail(f"{path} is missing; place the push token by hand, mode 0400 owned by root") from None
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        if value:
            values[key.strip()] = value.strip()
    if not values.get(TOKEN_KEY):
        raise fail(f"{path} does not define {TOKEN_KEY}")
    return values[TOKEN_KEY]


def failed_reason(message: str) -> str:
    """The run's error as it travels, marked as a failure."""
    return f"failed: {message}"


def digest_reason(counts: dict) -> str:
    """`""` for a clean week, else the marked digest the channel carries.

    `report:` leads, because this is a target answering with work to do. The
    prober reports one state for every `success=false`, and without the marker
    the relay announces findings as a target that stopped answering.
    """
    if not counts.get("actionable"):
        return ""
    return (f"report: {counts['fixed']} fixable image findings, "
            f"{counts['needs_review']} without a fix")


def post_result(url: str, token: str, success: bool, reason: str) -> None:
    query = {"success": "true" if success else "false", "error": reason[:200]}
    separator = "&" if "?" in url else "?"
    request = urllib.request.Request(
        f"{url}{separator}{urllib.parse.urlencode(query)}",
        headers={"Authorization": f"Bearer {token}", "User-Agent": "fleet-imagewatch/1"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            if response.status >= 300:
                raise SourceError(f"the prober answered {response.status}")
    except (urllib.error.HTTPError, urllib.error.URLError, OSError) as error:
        raise SourceError(f"push failed: {error}") from None


# ------------------------------------------------------------------------- run


def summarise(findings: list[dict]) -> dict:
    fixed = sum(1 for f in findings if f.get("fixed"))
    needs_review = sum(1 for f in findings if not f.get("fixed"))
    return {
        "fixed": fixed,
        "needs_review": needs_review,
        # What a person would act on today: a fix exists for a layer that runs.
        # Findings without a fix stay in the status; they are not a page.
        "actionable": fixed,
    }


def cmd_run(scope: dict, *, scheduled: bool, dry_run: bool) -> int:
    target = scope["target"]
    if dry_run:
        print(f"target: {target}")
        images = scope.get("images") or []
        if images:
            print("refresh: trivy image --download-db-only")
        else:
            print("refresh: skipped (no images in scope)")
        for entry in images:
            print(f"scan: {entry.get('name')} {entry.get('ref')}")
        print(f"push: {'would POST' if scope.get('imagewatch_url') else 'no url in scope'}")
        return 0

    attempt = now()
    write_status({"target": target, "last_attempt": attempt, "result": "running"}, STATUS_FILE)
    if scheduled:
        write_scheduled({"last_attempt": attempt, "last_result": "running"})
    try:
        if scope.get("imagewatch_url"):
            token = load_token()
        else:
            token = None
        images = [entry for entry in scope.get("images") or [] if entry.get("name") and entry.get("ref")]
        if images:
            refresh_db()
            db_refreshed_at = now()
            updated = db_updated_at(DB_METADATA)
            if updated is None:
                raise SourceError("the database has no readable build date after refresh")
            try:
                built = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            except ValueError:
                raise SourceError(f"the database build date is unreadable: {updated!r}") from None
            if built.tzinfo is None:
                built = built.replace(tzinfo=timezone.utc)
            age = datetime.now(timezone.utc) - built
            if age > timedelta(days=DB_MAX_AGE_DAYS):
                raise SourceError(
                    f"the database build is {age.days} days old (limit {DB_MAX_AGE_DAYS})"
                )
        else:
            # No refs, no database: pulling 144 MB weekly for zero scans would
            # fail a target for work it was never asked to do.
            db_refreshed_at = None
        version = trivy_version()
        findings: list[dict] = []
        resolved_digests: dict[str, str] = {}
        for entry in images:
            name, ref = entry["name"], entry["ref"]
            parsed, resolved = parse_trivy(scan_image(ref), name, ref)
            findings.extend(parsed)
            if resolved:
                resolved_digests[name] = resolved
        counts = summarise(findings)
        document = {
            "target": target,
            "last_attempt": attempt,
            "last_success": now(),
            "result": "ok",
            "error": None,
            "trivy_version": version,
            "db_refreshed_at": db_refreshed_at,
            "db_updated_at": db_updated_at(DB_METADATA) if images else None,
            "resolved_digests": resolved_digests,
            "sources": {"trivy": "ok", "db": "refreshed" if images else "not-needed"},
            "counts": counts,
            "findings": findings,
        }
        write_status(document, STATUS_FILE)
        if scheduled:
            write_scheduled({"last_result": "ok", "last_pass": document["last_success"]})
    except (SourceError, SystemExit) as error:
        message = str(error)[:500]
        write_status({"result": "failed", "error": message}, STATUS_FILE)
        if scheduled:
            write_scheduled({"last_result": "failed", "error": message})
        print(f"fleet-imagewatch: {message}", file=sys.stderr)
        if scope.get("imagewatch_url"):
            try:
                post_result(scope["imagewatch_url"], load_token(), False,
                            failed_reason(message))
            except (SourceError, SystemExit):
                pass
        return 1

    if scope.get("imagewatch_url"):
        # The heartbeat carries the findings that need action; a clean week is
        # success=true, an actionable one success=false with the counts.
        try:
            post_result(
                scope["imagewatch_url"],
                token,
                counts["actionable"] == 0,
                digest_reason(counts),
            )
        except SourceError as error:
            write_status({"result": "failed", "error": f"heartbeat: {error}"}, STATUS_FILE)
            print(f"fleet-imagewatch: {error}", file=sys.stderr)
            return 1
    print(
        f"fleet-imagewatch: {target} ok — fixed {counts['fixed']}, "
        f"needs review {counts['needs_review']}"
    )
    return 0


def cmd_status() -> int:
    document = read_status()
    if not document:
        print("no imagewatch record")
        return 0
    print(json.dumps(document, indent=2, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fleet-imagewatch")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the watch")
    run.add_argument("--scheduled", action="store_true", help="the timer's run")
    run.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    sub.add_parser("status", help="print the last record")
    arguments = parser.parse_args(argv)

    if arguments.command == "status":
        return cmd_status()
    return cmd_run(load_scope(), scheduled=arguments.scheduled, dry_run=arguments.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
