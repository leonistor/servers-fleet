#!/usr/bin/env python3
"""fleet-watchdog: the second sender, living on a sheep.

Installed on one target as `/usr/local/bin/fleet-watchdog` and driven by two
systemd units: `check` every five minutes and `digest` weekly. Everything
target-specific is in `/etc/fleet-watchdog/scope.json`, rendered from `surface.py`
by `deploy/watchdog.py`; the mail credential is in `/etc/fleet-watchdog/alerts.env`,
placed by the operator. This script holds no host name, no path and no secret.

Three behaviours matter more than the rest:

  * It is the second vantage. The prober on `dev` probes every route; this target
    probes the prober's `/health` and the same routes independently, and mails
    directly, so the loss of the prober does not lose the alarm. When the prober
    cries outage and this target disagrees, the difference is routing, not the site.
  * It never pretends to know more than it does. A failed check states plainly
    that the watchdog cannot distinguish "the prober is down" from "the network
    between this target and the prober is down" — both look identical from here.
  * A flapping check does not become forty emails. `state.json` remembers the last
    sent failure signature and when it was sent; the same signature is not sent
    again inside thirty minutes, and a previously failing check that passes clears
    that state without sending anything. Recovery is silent: the weekly digest is
    the positive signal that makes the silence mean healthy. The channel has a
    100/hour cap and a burst hold, and an incident storm is the traffic shape that
    trips them.

Usage:
    fleet-watchdog check             # probe the prober and every route; alert on failure
    fleet-watchdog check --dry-run   # print the decision, send nothing, touch no state
    fleet-watchdog digest            # send the weekly digest (always, even when healthy)
    fleet-watchdog digest --dry-run  # print the digest, send nothing
    fleet-watchdog digest --json     # print the parsed digest data for debugging
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

CONFIG_DIR = pathlib.Path("/etc/fleet-watchdog")
SCOPE_FILE = CONFIG_DIR / "scope.json"
ALERTS_FILE = CONFIG_DIR / "alerts.env"

DEFAULT_STATE_FILE = pathlib.Path("/var/lib/fleet-watchdog/state.json")

# The one declared delivery channel. The credential is read from the env file at
# run time and never printed; the body is short and secret-free because the
# vendor stores it (docs/research/monitoring/mail-provider.md).
API_URL = "https://mail-provider.app/api/v1/send"
SUBJECT_PREFIX = "[fleet]"

# HTTP is 10 s and TLS verification is on by default; a hung connect must not
# hold the timer past its next window.
HTTP_TIMEOUT = 10

# A missed backup is captured here for the digest: this target's own capture runs
# nightly and records `/var/lib/fleet-backup/status.json`.
BACKUP_STATUS_FILE = pathlib.Path("/var/lib/fleet-backup/status.json")

# The dedupe window from design.md: the same failure signature is not repeated
# inside it, so a flapping prober cannot walk into the channel's cap or its hold.
DEDUPE_WINDOW = timedelta(minutes=30)


def now() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def fail(message: str) -> "SystemExit":
    """One shape for every refusal, so journalctl reads as a list of reasons."""
    return SystemExit(f"fleet-watchdog: {message}")


# ---------------------------------------------------------------- configuration


def load_scope(path: pathlib.Path = SCOPE_FILE) -> dict:
    """The rendered scope for this target: the prober's two URLs and the routes."""
    try:
        document = json.loads(path.read_text())
    except FileNotFoundError:
        raise fail(f"{path} is missing; apply deploy/watchdog.py to this target") from None
    except json.JSONDecodeError as error:
        raise fail(f"{path} is not valid JSON: {error}") from None
    if not isinstance(document, dict) or "prober" not in document or "routes" not in document:
        raise fail(f"{path} does not carry the prober and routes sections")
    return document


def load_alerts(path: pathlib.Path = ALERTS_FILE) -> dict:
    """`KEY=value` lines, parsed without echoing any value.

    The file is root-only by contract; a malformed file is a named failure rather
    than a bare authorization error from the provider. `JE_KEY` is never printed,
    logged, or carried into the message body.
    """
    values: dict[str, str] = {}
    try:
        text = path.read_text()
    except FileNotFoundError:
        raise fail(
            f"{path} is missing; place it by hand (docs/runbooks/monitoring-keys.md)"
        ) from None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        if value:
            values[key.strip()] = value.strip()
    missing = [name for name in ("JE_KEY", "JE_FROM", "JE_TO") if not values.get(name)]
    if missing:
        raise fail(f"{path} does not define {', '.join(missing)}")
    return values


# ------------------------------------------------------------------- time parsing


def parse_timestamp(value) -> datetime | None:
    """Best-effort RFC3339: `Z` normalised, fractional seconds trimmed to six.

    gatus emits nanosecond precision, and older Python would reject more than six
    fractional digits. A value that cannot be read is None, never a fabricated
    date — the digest degrades honestly rather than inventing an age.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if "." in text:
        head, _, tail = text.partition(".")
        digits, rest = "", ""
        for index, character in enumerate(tail):
            if character.isdigit():
                digits += character
            else:
                rest = tail[index:]
                break
        text = head + (("." + digits[:6]) if digits else "") + rest
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def humanise(seconds: int | None) -> str | None:
    """An age in a few characters, or None when there is no age to show."""
    if seconds is None:
        return None
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds}s"
    if seconds < 90 * 60:
        return f"{seconds // 60}m"
    if seconds < 48 * 3600:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def url_host(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc or url


# ------------------------------------------------------------------- HTTP probing


def status_ok(status, expect: str = "== 200") -> bool:
    """Whether a status satisfies a declared expectation like `== 200` or `< 500`.

    The expectation comes from the declaration (`surface.ROUTES`, `expect_status`),
    so a route whose correct answer is not 200 — a file dump with no index answers
    404 — is judged by what it declared rather than by a number typed here.
    """
    if status is None:
        return False
    op, _, code = str(expect).partition(" ")
    try:
        code = int(code)
    except ValueError:
        return False
    return {
        "==": status == code,
        "!=": status != code,
        "<": status < code,
        "<=": status <= code,
        ">": status > code,
        ">=": status >= code,
    }.get(op, False)


def probe(url: str, expect: str = "== 200") -> dict:
    """One GET, judged against the declared expectation.

    A `502` is a *complete* response and raises `HTTPError`, so it is still judged
    by status — the whole reason the assertion is a status and not a reachability
    check. A timeout or a DNS failure is a `URLError`; both are down from here.
    """
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            ok = status_ok(response.status, expect)
            return {"url": url, "ok": ok, "status": response.status,
                    "error": None if ok else f"HTTP {response.status} does not satisfy {expect}"}
    except urllib.error.HTTPError as error:
        ok = status_ok(error.code, expect)
        return {"url": url, "ok": ok, "status": error.code,
                "error": None if ok else f"HTTP {error.code} does not satisfy {expect}"}
    except urllib.error.URLError as error:
        return {"url": url, "ok": False, "status": None, "error": str(error.reason)}
    except (OSError, ValueError) as error:
        return {"url": url, "ok": False, "status": None, "error": str(error)}


def fetch_statuses(url: str):
    """The gatus statuses API, or an error dict when it cannot be read or parsed."""
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            body = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return {"error": f"HTTP {error.code}"}
    except urllib.error.URLError as error:
        return {"error": str(error.reason)}
    except (OSError, ValueError) as error:
        return {"error": str(error)}
    try:
        return json.loads(body)
    except json.JSONDecodeError as error:
        return {"error": f"invalid JSON: {error}"}


# ------------------------------------------------------------------ failure logic


def probe_all(scope: dict) -> list[dict]:
    """Every failure, from the prober's health and from each declared route."""
    failures: list[dict] = []
    health_url = scope["prober"]["health_url"]
    result = probe(health_url)
    if not result["ok"]:
        failures.append({"id": "prober", "url": health_url, "status": result["status"],
                         "error": result["error"]})
    for route in scope["routes"]:
        result = probe(route["url"], route.get("expect_status", "== 200"))
        if not result["ok"]:
            failures.append({"id": f"route:{route['url']}", "url": route["url"],
                             "status": result["status"], "error": result["error"]})
    return failures


def signature_for(failures: list[dict]) -> str:
    """A stable identity for a set of failures, so a repeat can be recognised.

    Sorted, so the same failing set yields the same signature whatever order the
    probes ran in; a new failure changes it and is therefore a new event.
    """
    return "|".join(sorted(failure["id"] for failure in failures))


def _detail(failure: dict) -> str:
    if failure.get("status"):
        return f"status {failure['status']}"
    return failure.get("error") or "unreachable"


def failure_message(scope: dict, failures: list[dict]) -> tuple[str, str]:
    """The subject and body for a failing check.

    The body must say plainly that the watchdog cannot tell prober-down from
    network-down: that sentence is required, not optional, because the reader
    otherwise assumes the prober is broken when the link to it might be.
    """
    host = url_host(scope["prober"]["health_url"])
    lines = [f"The watchdog on this target found {len(failures)} failing check(s):", ""]
    for failure in failures:
        kind = "the prober" if failure["id"] == "prober" else "route"
        lines.append(f"  {failure['url']} — {kind}: {_detail(failure)}")
    lines += [
        "",
        "The watchdog cannot distinguish 'the prober is down' from 'the network "
        f"between this target and {host} is down'. Both look the same from here.",
    ]
    return f"watchdog: {len(failures)} failing check(s)", "\n".join(lines)


# -------------------------------------------------------------- digest summarising


def summarise_statuses(payload, now_moment: datetime | None = None) -> list[dict]:
    """Each endpoint's name, last result and how long since it last succeeded.

    Degrades honestly: a payload the API did not shape as expected yields what was
    parsed and never a fabricated zero. The latest result is the one with the
    greatest timestamp, not blindly the first, because the order is not promised.
    """
    now_moment = now_moment or now()
    if not isinstance(payload, list):
        return []
    endpoints: list[dict] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        results = entry.get("results")
        if not isinstance(results, list):
            results = []
        latest: tuple[datetime, dict] | None = None
        succeeded: tuple[datetime, dict] | None = None
        for result in results:
            if not isinstance(result, dict):
                continue
            moment = parse_timestamp(result.get("timestamp"))
            if moment is None:
                continue
            if latest is None or moment > latest[0]:
                latest = (moment, result)
            if result.get("success") is True and (succeeded is None or moment > succeeded[0]):
                succeeded = (moment, result)
        age = None
        if succeeded is not None:
            age = int((now_moment - succeeded[0]).total_seconds())
        endpoints.append({
            "name": entry.get("name") or entry.get("key") or "?",
            "group": entry.get("group"),
            "last_status": latest[1].get("status") if latest else None,
            "last_success": (latest[1].get("success") is True) if latest else None,
            "since_success_seconds": age,
        })
    return endpoints


def backup_age_seconds(path: pathlib.Path = BACKUP_STATUS_FILE,
                       now_moment: datetime | None = None) -> int | None:
    """This target's own last backup age, or None when it cannot be read."""
    now_moment = now_moment or now()
    try:
        document = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    if not isinstance(document, dict):
        return None
    candidates = [document.get("last_success")]
    scheduled = document.get("scheduled")
    if isinstance(scheduled, dict):
        candidates.append(scheduled.get("last_pass"))
    candidates.append(document.get("last_attempt"))
    for value in candidates:
        moment = parse_timestamp(value)
        if moment is not None:
            return int((now_moment - moment).total_seconds())
    return None


def digest_body(scope: dict, statuses: list[dict], routes: list[dict],
                answered: int, backup_seconds: int | None,
                now_moment: datetime | None = None) -> str:
    """The weekly digest: the positive signal that makes silence mean healthy."""
    now_moment = now_moment or now()
    host = url_host(scope["prober"]["health_url"])
    lines = [f"Weekly fleet digest — {now_moment.date().isoformat()}", ""]

    if statuses:
        lines.append(f"Prober ({host}) reported {len(statuses)} endpoint(s):")
        for entry in statuses:
            if entry.get("last_status") is None:
                state = "no results"
            elif entry.get("last_success"):
                state = f"ok (status {entry['last_status']})"
            else:
                state = f"DOWN (status {entry['last_status']})"
            age = humanise(entry.get("since_success_seconds"))
            if age is not None:
                state += f", last success {age} ago"
            elif entry.get("last_success") is False:
                state += ", no success on record"
            lines.append(f"  {entry['name']}: {state}")
    else:
        lines.append(f"Prober ({host}) returned no parseable endpoints.")

    lines.append("")
    lines.append(f"Routes probed from this target: {answered}/{len(routes)} answered.")
    down = [route["host"] for route in routes if not route["ok"]]
    if down:
        lines.append(f"  not answering: {', '.join(down)}")

    lines.append("")
    age = humanise(backup_seconds)
    if age is None:
        lines.append("This target's last backup: unknown (no /var/lib/fleet-backup/status.json).")
    else:
        lines.append(f"This target's last backup: {age} ago.")
    return "\n".join(lines)


def probe_routes(scope: dict) -> list[dict]:
    """Every declared route probed, with its result kept for the digest count."""
    routes = []
    for route in scope["routes"]:
        result = probe(route["url"], route.get("expect_status", "== 200"))
        routes.append({"host": route["host"], "url": route["url"], **result})
    return routes


# --------------------------------------------------------------------- the send


def split_recipients(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def send_email(alerts: dict | None, subject: str, text: str, *, dry_run: bool) -> tuple[bool, str]:
    """POST one message to the declared channel; the key is never printed.

    Returns `(sent, detail)`. On any provider error the detail is the HTTP status
    code, which is the one fact a reader needs and the key is not.
    """
    subject = f"{SUBJECT_PREFIX} {subject}"
    if dry_run:
        print(f"dry-run: would send subject {subject!r}")
        print(text)
        return True, "dry-run"

    body = {
        "from": alerts["JE_FROM"],
        "to": split_recipients(alerts["JE_TO"]),
        "subject": subject,
        "text": text,
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {alerts['JE_KEY']}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            return 200 <= response.status < 300, str(response.status)
    except urllib.error.HTTPError as error:
        return False, str(error.code)
    except (urllib.error.URLError, OSError) as error:
        return False, str(error)


# --------------------------------------------------------------------- the state


def load_state(path: pathlib.Path) -> dict:
    try:
        document = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    return document if isinstance(document, dict) else {}


def write_state(path: pathlib.Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    os.replace(temporary, path)


def dedupe_suppressed(state: dict, signature: str, moment: datetime) -> bool:
    """True when this failure signature was already sent inside the window.

    The rule as implemented: the same signature, from a state already flagged
    failing, whose `sent_at` is less than `DEDUPE_WINDOW` ago. A *different*
    signature is a new event and is always sent; the same signature after the
    window is the bounded reminder.
    """
    if not state.get("failing"):
        return False
    if state.get("signature") != signature:
        return False
    sent_at = parse_timestamp(state.get("sent_at"))
    if sent_at is None:
        return False
    return (moment - sent_at) < DEDUPE_WINDOW


# ------------------------------------------------------------------ subcommands


def cmd_check(scope: dict, alerts: dict | None, *, dry_run: bool, state_path: pathlib.Path) -> int:
    """Probe the prober and every route; alert on failure, deduped, silent on recovery."""
    failures = probe_all(scope)
    moment = now()
    state = load_state(state_path)

    if failures:
        signature = signature_for(failures)
        if dedupe_suppressed(state, signature, moment):
            print(f"check: {len(failures)} failing, signature already sent inside "
                  f"{int(DEDUPE_WINDOW.total_seconds() // 60)}m; staying silent")
            return 0

        subject, text = failure_message(scope, failures)
        sent, detail = send_email(alerts, subject, text, dry_run=dry_run)
        if not sent:
            print(f"check: send failed: {detail}", file=sys.stderr)
            return 1
        if not dry_run:
            write_state(state_path, {"failing": True, "signature": signature,
                                     "sent_at": now_iso()})
        print(f"check: {len(failures)} failing; "
              + ("alert would be sent (dry-run)" if dry_run else "alert sent"))
        return 0

    if state.get("failing"):
        # Recovery is silent by policy: the weekly digest is the positive signal,
        # and a "recovered" mail only doubles the traffic of every incident.
        if not dry_run:
            write_state(state_path, {"failing": False, "signature": None})
        print("check: recovered; " + ("failing state would be cleared (dry-run)"
                                      if dry_run else "failing state cleared, no message sent"))
        return 0

    print(f"check: {1 + len(scope['routes'])} checks passed; nothing to send")
    return 0


def cmd_digest(scope: dict, alerts: dict | None, *, dry_run: bool, json_output: bool) -> int:
    """Fetch the prober's statuses, probe the routes, and always send the digest."""
    payload = fetch_statuses(scope["prober"]["statuses_url"])
    statuses = summarise_statuses(payload)
    routes = probe_routes(scope)
    answered = sum(1 for route in routes if route["ok"])
    backup_seconds = backup_age_seconds()

    if json_output:
        print(json.dumps({
            "statuses": statuses,
            "routes": [{"host": route["host"], "ok": route["ok"],
                        "status": route["status"], "error": route["error"]}
                       for route in routes],
            "answered": answered,
            "route_count": len(routes),
            "backup_age_seconds": backup_seconds,
            "statuses_parse_error": payload.get("error") if isinstance(payload, dict) else None,
        }, indent=2, default=str))

    subject = "weekly digest"
    text = digest_body(scope, statuses, routes, answered, backup_seconds)
    sent, detail = send_email(alerts, subject, text, dry_run=dry_run)
    if not sent:
        print(f"digest: send failed: {detail}", file=sys.stderr)
        return 1
    print("digest: sent" if not dry_run else "digest: dry-run, nothing sent")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="fleet-watchdog")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="probe the prober and every route; alert on failure")
    check.add_argument("--dry-run", action="store_true", help="print the decision and send nothing")

    digest = sub.add_parser("digest", help="send the weekly digest")
    digest.add_argument("--dry-run", action="store_true", help="print the digest and send nothing")
    digest.add_argument("--json", action="store_true", help="print the parsed digest data")

    args = parser.parse_args(argv)
    scope = load_scope()

    if args.command == "check":
        state_path = pathlib.Path(scope.get("state_file") or DEFAULT_STATE_FILE)
        alerts = None if args.dry_run else load_alerts()
        return cmd_check(scope, alerts, dry_run=args.dry_run, state_path=state_path)

    alerts = None if args.dry_run else load_alerts()
    return cmd_digest(scope, alerts, dry_run=args.dry_run, json_output=args.json)


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SystemExit as exit_signal:
        if isinstance(exit_signal.code, str):
            print(exit_signal.code, file=sys.stderr)
            raise SystemExit(1) from None
        raise
