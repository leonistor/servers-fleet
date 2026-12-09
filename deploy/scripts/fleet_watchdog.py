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
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# `fleet_mail` is installed beside this runner on a target and lives next to it in
# the repository, so the same import works in both places. One shape for every
# message the fleet sends is the point of the module; a second copy here would be
# how the alert and the digest start to disagree.
for _candidate in (pathlib.Path(__file__).resolve().parent,
                   pathlib.Path("/usr/local/lib/fleet-mail")):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

import fleet_mail  # noqa: E402 - after the path, deliberately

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

# GitHub's releases API, one page per watched project. The `latest` endpoint is not
# enough: a maintainer can mark a release candidate as latest (LightRAG's
# `v1.5.9rc1`, measured 2026-12-07), so the page is read and a pre-release is
# filtered by the API's own flag and by the tag's shape. Thirty is more history
# than a weekly check needs, and one request per project stays far inside the
# unauthenticated 60/hour limit.
GITHUB_RELEASES = "https://api.github.com/repos/{repo}/releases?per_page=30"

# The words a tag uses for a pre-release. `rc` is the common one and is sometimes
# attached without a separator (`v1.5.9rc1`), so a digit counts as a boundary
# before the word.
PRERELEASE = re.compile(
    r"(?i)(?:^|[.\-_]|\d)(?:rc|alpha|beta|preview|pre|dev|snapshot|nightly|canary)\d*"
)

# A missed backup is captured here for the digest: this target's own capture runs
# nightly and records `/var/lib/fleet-backup/status.json`.
BACKUP_STATUS_FILE = pathlib.Path("/var/lib/fleet-backup/status.json")

# The dedupe window from design.md: the same failure signature is not repeated
# inside it, so a flapping prober cannot walk into the channel's cap or its hold.
DEDUPE_WINDOW = timedelta(minutes=30)


def now() -> datetime:
    return datetime.now(timezone.utc)


def hostname() -> str:
    """What this sender calls itself in a message footer."""
    import socket

    try:
        return socket.gethostname() or "this target"
    except OSError:  # pragma: no cover - a host that cannot name itself
        return "this target"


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
    """An age in a few characters. One definition, in `fleet_mail`, so an age in an
    alert and an age in the digest are never spelled differently."""
    return fleet_mail.humanise(seconds)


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


# ------------------------------------------------------------- release watching


def fetch_releases(repo: str):
    """One page of a project's releases, or an error dict when it cannot be read."""
    request = urllib.request.Request(
        GITHUB_RELEASES.format(repo=repo),
        method="GET",
        headers={
            "Accept": "application/vnd.github+json",
            # GitHub asks every API client to name itself; an anonymous weekly read
            # needs no token, and the name is all it gets.
            "User-Agent": "fleet-watchdog",
        },
    )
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
        payload = json.loads(body)
    except json.JSONDecodeError as error:
        return {"error": f"invalid JSON: {error}"}
    if not isinstance(payload, list):
        return {"error": "the releases API returned no list"}
    return payload


def normalise(tag) -> tuple | None:
    """A comparable key for a release tag, or None when it names no version.

    One leading `v` is decoration: `v1.20.0` and `1.20.0` are the same release.
    Segments compare numerically where they are numbers and as text otherwise, so
    `1.20.0` is above `1.9.9`. Trailing zero segments are dropped, so `1.20` and
    `1.20.0` are equal. A pre-release, or a tag with no numeric segment, is None:
    it has no place in an ordering of stable releases.
    """
    if not isinstance(tag, str):
        return None
    text = tag.strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    # A tag must begin with the version itself. A monorepo can publish `mobile-v0.3.2`
    # beside `v2.50.0` (Kaneo does), and ordering the mobile app against the server
    # pin is worse than saying nothing: a tag that does not start with a number is
    # some other artifact's release, not this pin's upstream.
    if not text[:1].isascii() or not text[:1].isdigit():
        return None
    if PRERELEASE.search(text):
        return None
    key = []
    for part in re.split(r"[.+\-_]", text):
        if not part:
            continue
        if part.isascii() and part.isdigit():
            key.append((0, int(part), ""))
        else:
            key.append((1, 0, part))
    if not any(kind == 0 for kind, _, _ in key):
        return None
    while len(key) > 1 and key[-1] == (0, 0, ""):
        key.pop()
    return tuple(key)


def stable_release(payload) -> dict:
    """The newest stable release in one API page, or why there is none."""
    if isinstance(payload, dict) and payload.get("error"):
        return {"tag": None, "url": None, "error": payload["error"]}
    if not isinstance(payload, list):
        return {"tag": None, "url": None, "error": "the releases API returned no list"}
    best = None
    for release in payload:
        if not isinstance(release, dict):
            continue
        if release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name")
        key = normalise(tag)
        if key is None:
            continue
        if best is None or key > best[0]:
            best = (key, tag, release.get("html_url"))
    if best is None:
        return {"tag": None, "url": None, "error": "no stable release"}
    return {"tag": best[1], "url": best[2], "error": None}


def pin_result(entry: dict, release: dict) -> dict:
    """One watched pin judged against the release that was read.

    `unchecked` is the only state a missing fact produces: an absent feed, a failed
    fetch, or a tag that cannot be ordered never becomes `current`.
    """
    result = {
        "name": entry.get("name") or entry.get("repo") or "unknown",
        "pin": entry.get("pin"),
        "latest": release.get("tag"),
        "url": release.get("url"),
    }
    if not entry.get("repo"):
        result.update(status="unchecked",
                      reason=entry.get("reason") or "no release feed declared")
        return result
    if release.get("error"):
        result.update(status="unchecked", reason=release["error"])
        return result
    pin_key = normalise(result["pin"])
    if pin_key is None:
        result.update(status="unchecked",
                      reason=f"the pin {result['pin']!r} cannot be compared")
        return result
    latest_key = normalise(result["latest"])
    if latest_key is None:
        result.update(status="unchecked",
                      reason=f"the latest tag {result['latest']!r} cannot be compared")
        return result
    result["status"] = "behind" if latest_key > pin_key else "current"
    return result


def fetch_pins(entries: list[dict], fetch=None) -> list[dict]:
    """Every watched pin with its upstream's newest stable release."""
    fetch = fetch_releases if fetch is None else fetch
    results = []
    for entry in entries:
        release = (stable_release(fetch(entry["repo"]))
                   if entry.get("repo")
                   else {"tag": None, "url": None, "error": None})
        results.append(pin_result(entry, release))
    return results


def stack_pins_blocks(pins: list[dict]) -> list[dict]:
    """The *Stack pins* report: a count, and a table when anything needs a look.

    Informational by construction: it returns blocks, never an attention item, and
    the digest's severity is decided without it. `pins` empty means the rendered
    scope predates the watch, so there is nothing honest to say.
    """
    if not pins:
        return []
    current = sum(1 for pin in pins if pin["status"] == "current")
    behind = sum(1 for pin in pins if pin["status"] == "behind")
    unchecked = sum(1 for pin in pins if pin["status"] == "unchecked")
    counts = [f"{current} current"]
    if behind:
        counts.append(f"{behind} behind")
    if unchecked:
        counts.append(f"{unchecked} unchecked")
    blocks = [fleet_mail.paragraph("Stack pins: " + ", ".join(counts) + ".")]
    if not behind and not unchecked:
        return blocks
    rows = []
    for pin in pins:
        if pin["status"] == "behind":
            latest = (f"{pin['latest']} — {pin['url']}"
                      if pin.get("url") else str(pin["latest"]))
        elif pin["status"] == "unchecked":
            latest = f"unchecked — {pin['reason']}"
        else:
            latest = pin["latest"] or pin["pin"]
        rows.append([pin["name"], pin["pin"], latest])
    blocks.append(fleet_mail.table(["Name", "Pin", "Latest"], rows))
    return blocks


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


def alert_message(scope: dict, failures: list[dict],
                  when: datetime | None = None) -> fleet_mail.Message:
    """The message for a failing set, in the fleet's one shape.

    The body must say plainly that the watchdog cannot tell prober-down from
    network-down: that sentence is required, not optional, because the reader
    otherwise assumes the prober is broken when the link to it might be.
    """
    moment = when or now()
    host = url_host(scope["prober"]["health_url"])
    count = len(failures)
    checks = 1 + len(scope.get("routes") or [])
    rows = []
    for failure in failures:
        kind = "the prober" if failure["id"] == "prober" else "a route"
        rows.append([kind, failure["url"], (f"status {failure['status']}"
                                            if failure.get("status")
                                            else (failure.get("error") or "unreachable"))])
    return fleet_mail.render(
        severity="down",
        eyebrow="Watchdog alert",
        headline=f"{count} check{'s' if count != 1 else ''} failing",
        summary=(f"The second sender probed {checks} check{'s' if checks != 1 else ''} "
                 f"from this target and {count} did not answer as declared."),
        blocks=[
            fleet_mail.table(["Check", "Address", "Result"], rows),
            fleet_mail.paragraph(
                "The watchdog cannot distinguish \u2018the prober is down\u2019 from "
                f"\u2018the network between this target and {host} is down\u2019. "
                "Both look the same from here."
            ),
        ],
        footer=[
            "This is the fleet's second sender: it probes independently of the prober "
            "and mails directly, so losing the prober does not lose the alarm.",
            f"The same failing set is not re-sent inside "
            f"{int(DEDUPE_WINDOW.total_seconds() // 60)} minutes. Recovery is silent — "
            "the weekly digest is the proof this channel works.",
        ],
        when=moment,
        source=f"fleet-watchdog on {hostname()}",
        subject=f"DOWN \u00b7 {count} check{'s' if count != 1 else ''} failing",
    )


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
        errors = latest[1].get("errors") if latest else None
        if isinstance(errors, str):
            errors = [errors]
        if not isinstance(errors, list):
            errors = []
        endpoints.append({
            "name": entry.get("name") or entry.get("key") or "?",
            "group": entry.get("group"),
            "last_status": latest[1].get("status") if latest else None,
            "last_success": (latest[1].get("success") is True) if latest else None,
            "since_success_seconds": age,
            # The failure text is what makes the digest actionable: "security is
            # failing" sends the reader to a dashboard, "90 fixed vulnerabilities
            # not applied" sends them to apt.
            "errors": [str(error) for error in errors if error],
            "last_seen_seconds": (int((now_moment - latest[0]).total_seconds())
                                  if latest else None),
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


def target_rows(statuses: list[dict]) -> list[list]:
    """One row per target, from the prober's push endpoints.

    The prober names them `<group>_<kind>` (`monitor_config.push_key`), so the
    digest reads the fleet's own naming rather than a second list. A target with no
    push endpoints — the prober itself, and any target declared without a pusher —
    simply does not appear, and says so in the summary rather than showing zeroes.
    """
    kinds = ("backup", "host", "security", "imagewatch")
    by_target: dict[str, dict] = {}
    for entry in statuses:
        name = str(entry.get("name") or "")
        kind = name.rsplit("_", 1)[-1]
        if kind not in kinds:
            continue
        group = entry.get("group") or name.rsplit("_", 1)[0]
        by_target.setdefault(group, {})[kind] = entry
    rows = []
    for group in sorted(by_target):
        cells = [group]
        for kind in kinds:
            entry = by_target[group].get(kind)
            if entry is None:
                cells.append(("\u2014", "muted"))
                continue
            age = humanise(entry.get("since_success_seconds"))
            if entry.get("last_success") is False:
                # A push endpoint that reported a failure is failing its own check,
                # which is not the same as a target that stopped talking: it said so.
                cells.append(("failing", "warn"))
            elif age is not None:
                cells.append((age, None))
            else:
                cells.append(("no result yet", "muted"))
        rows.append(cells)
    return rows


def digest_message(scope: dict, statuses: list[dict], routes: list[dict],
                   answered: int, backup_seconds: int | None,
                   counts: dict | None = None,
                   now_moment: datetime | None = None,
                   pins: list[dict] | None = None) -> fleet_mail.Message:
    """The weekly digest: the positive signal that makes silence mean healthy."""
    moment = now_moment or now()
    host = url_host(scope["prober"]["health_url"])
    down = [route["host"] for route in routes if not route["ok"]]
    failing_statuses = [entry for entry in statuses if entry.get("last_success") is False]
    attention = (
        [{"title": route["host"], "note": "not answering",
          "detail": (f"Last probe: {route['status']}." if route.get("status")
                     else f"Last probe: {route.get('error') or 'unreachable'}."),
          "severity": "down"} for route in routes if not route["ok"]]
    )
    def reported(entry: dict) -> str:
        """What the pusher said, or how long it has been quiet."""
        errors = entry.get("errors") or []
        if errors:
            first = errors[0]
            more = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
            return (first if len(first) <= 180 else first[:177].rstrip() + "…") + more
        seen = fleet_mail.humanise(entry.get("last_seen_seconds"))
        return (f"Last report {seen} ago, no detail." if seen
                else "No detail on record.")

    attention += [
        {"title": fleet_mail.human_endpoint(entry.get("name"), entry.get("group") or ""),
         "note": ("reported a failure "
                  + (f"{fleet_mail.humanise(entry.get('last_seen_seconds'))} ago"
                     if entry.get("last_seen_seconds") is not None else "and went quiet")),
         "detail": reported(entry),
         "severity": "warn"}
        for entry in failing_statuses
    ]

    rows = target_rows(statuses)
    route_line = (f"Routes probed from this target: {answered}/{len(routes)} answered.")
    if down:
        route_line += " Not answering: " + ", ".join(down) + "."

    age = fleet_mail.humanise(backup_seconds)
    backup_line = ("This target's last backup: unknown — no "
                   "/var/lib/fleet-backup/status.json could be read."
                   if age is None else f"This target's last backup: {age} ago.")

    if counts is None or not counts.get("readable", False):
        counts_line = ("Alerts since the previous digest: unknown — this target's record "
                       "of what it sent could not be read.")
    else:
        counts_line = (f"Alerts since the previous digest: {counts['sent']} sent, "
                       f"{counts['suppressed']} suppressed as duplicates.")

    blocks = []
    if attention:
        blocks.append(fleet_mail.attention(attention))
    if rows:
        blocks.append(fleet_mail.table(["Target", "Backup", "Host", "Security", "Images"], rows))
    else:
        blocks.append(fleet_mail.paragraph(
            f"The prober ({host}) returned no push endpoints to read."))
    blocks.append(fleet_mail.paragraph(route_line))
    blocks.append(fleet_mail.paragraph(backup_line))
    blocks.append(fleet_mail.paragraph(counts_line))
    blocks.extend(stack_pins_blocks(pins or []))

    healthy = not attention and not down
    headline = "Everything is healthy" if healthy else (
        f"{len(attention)} thing{'s need' if len(attention) != 1 else ' needs'} attention")
    reporting = f"{len(rows)} target{'s' if len(rows) != 1 else ''}"
    checked = (f"{reporting} and {len(routes)} route{'s' if len(routes) != 1 else ''}"
               if rows else f"{len(routes)} route{'s' if len(routes) != 1 else ''}")
    summary = (
        f"{checked}, checked from this target at "
        f"{fleet_mail.operator_stamp(moment)}. No route failed and no push endpoint "
        "reported a failure."
        if healthy else
        f"{len(down)} of {len(routes)} route{'s' if len(routes) != 1 else ''} did not "
        f"answer and {len(failing_statuses)} endpoint"
        f"{'s' if len(failing_statuses) != 1 else ''} last reported a failure."
    )
    week_start = moment - timedelta(days=7)
    return fleet_mail.render(
        severity="ok" if healthy else "warn",
        eyebrow=f"Weekly digest \u00b7 week of {fleet_mail.operator_short_date(week_start)}",
        headline=headline,
        summary=summary,
        blocks=blocks,
        footer=[
            "This email is the channel's own heartbeat: it was composed here, posted to "
            "mail-provider.app and delivered. If no digest arrives by Monday evening, treat "
            "the alarm path itself as down.",
        ],
        when=moment,
        source=f"fleet-watchdog on {hostname()}",
        preheader=summary,
        subject=(f"digest \u00b7 week of {fleet_mail.operator_short_date(week_start)} \u00b7 "
                 + ("everything healthy" if healthy
                    else f"{len(attention)} thing"
                         f"{'s' if len(attention) != 1 else ''} need attention")),
    )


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


def send_email(alerts: dict | None, message: fleet_mail.Message, *,
               dry_run: bool) -> tuple[bool, str]:
    """POST one rendered message to the declared channel; the key is never printed.

    Both parts always travel: the HTML is what a reader sees in a client that
    renders it, and the text part is what a terminal, a screen reader and a
    client that strips HTML gets. The channel takes both in one request.
    """
    subject = f"{SUBJECT_PREFIX} {message.subject}"
    if dry_run:
        print(f"dry-run: would send subject {subject!r}")
        print(message.text)
        return True, "dry-run"

    body = {
        "from": alerts["JE_FROM"],
        "to": split_recipients(alerts["JE_TO"]),
        "subject": subject,
        "text": message.text,
        "html": message.html,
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


# What the digest can say about the channel itself. Two counters and the digest's
# own timestamp are enough for "2 sent, 6 suppressed"; a database for two integers
# would be a second thing to keep consistent, and the state file is already
# written on every check.
COUNTER_LIMIT = 200
COUNTER_KEYS = ("sent", "suppressed")


def _entries(state: dict, key: str) -> list[dict]:
    entries = state.get(key)
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)][-COUNTER_LIMIT:]


def record_send(state: dict, kind: str, subject: str, moment: datetime) -> None:
    """Add one send to the record, trimmed so the file cannot grow without bound."""
    state["sent"] = _entries(state, "sent") + [{
        "at": moment.isoformat(timespec="seconds"), "kind": kind, "subject": subject,
    }]
    state["sent"] = state["sent"][-COUNTER_LIMIT:]


def record_suppression(state: dict, moment: datetime) -> None:
    state["suppressed"] = _entries(state, "suppressed") + [
        {"at": moment.isoformat(timespec="seconds")}]
    state["suppressed"] = state["suppressed"][-COUNTER_LIMIT:]


def channel_counts(state_path: pathlib.Path,
                   now_moment: datetime | None = None) -> dict:
    """What the channel did since the previous digest.

    `readable` is the honest part: a record that cannot be read is reported as
    unknown by the digest, never as zero, because "nothing was sent" and "nobody
    wrote down what was sent" are different facts about the alarm path.
    """
    moment = now_moment or now()
    try:
        state = json.loads(state_path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {"readable": False, "sent": 0, "suppressed": 0}
    if not isinstance(state, dict):
        return {"readable": False, "sent": 0, "suppressed": 0}
    window = parse_timestamp(state.get("last_digest_at"))

    def counted(key: str, kinds=None) -> int:
        total = 0
        for entry in _entries(state, key):
            if kinds is not None and entry.get("kind") not in kinds:
                continue
            at = parse_timestamp(entry.get("at"))
            if window is not None and (at is None or at <= window):
                continue
            total += 1
        return total

    return {"readable": True, "sent": counted("sent", ("alert",)),
            "suppressed": counted("suppressed"), "as_of": moment}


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
            if not dry_run:
                record_suppression(state, moment)
                write_state(state_path, state)
            print(f"check: {len(failures)} failing, signature already sent inside "
                  f"{int(DEDUPE_WINDOW.total_seconds() // 60)}m; staying silent")
            return 0

        message = alert_message(scope, failures, moment)
        sent, detail = send_email(alerts, message, dry_run=dry_run)
        if not sent:
            print(f"check: send failed: {detail}", file=sys.stderr)
            return 1
        if not dry_run:
            state.update({"failing": True, "signature": signature, "sent_at": now_iso()})
            record_send(state, "alert", message.subject, moment)
            write_state(state_path, state)
        print(f"check: {len(failures)} failing; "
              + ("alert would be sent (dry-run)" if dry_run else "alert sent"))
        return 0

    if state.get("failing"):
        # Recovery is silent by policy: the weekly digest is the positive signal,
        # and a "recovered" mail only doubles the traffic of every incident.
        if not dry_run:
            state.update({"failing": False, "signature": None})
            write_state(state_path, state)
        print("check: recovered; " + ("failing state would be cleared (dry-run)"
                                      if dry_run else "failing state cleared, no message sent"))
        return 0

    print(f"check: {1 + len(scope['routes'])} checks passed; nothing to send")
    return 0


def cmd_digest(scope: dict, alerts: dict | None, *, dry_run: bool, json_output: bool,
               state_path: pathlib.Path | None = None) -> int:
    """Fetch the prober's statuses, probe the routes, and always send the digest."""
    state_path = state_path or pathlib.Path(scope.get("state_file") or DEFAULT_STATE_FILE)
    payload = fetch_statuses(scope["prober"]["statuses_url"])
    statuses = summarise_statuses(payload)
    routes = probe_routes(scope)
    answered = sum(1 for route in routes if route["ok"])
    backup_seconds = backup_age_seconds()
    counts = channel_counts(state_path)
    pins = fetch_pins(scope.get("pins") or [])

    if json_output:
        print(json.dumps({
            "statuses": statuses,
            "routes": [{"host": route["host"], "ok": route["ok"],
                        "status": route["status"], "error": route["error"]}
                       for route in routes],
            "answered": answered,
            "route_count": len(routes),
            "backup_age_seconds": backup_seconds,
            "counts": counts,
            "pins": pins,
            "statuses_parse_error": payload.get("error") if isinstance(payload, dict) else None,
        }, indent=2, default=str))

    moment = now()
    message = digest_message(scope, statuses, routes, answered, backup_seconds,
                             counts, moment, pins)
    sent, detail = send_email(alerts, message, dry_run=dry_run)
    if not sent:
        print(f"digest: send failed: {detail}", file=sys.stderr)
        return 1
    if not dry_run:
        state = load_state(state_path)
        state["last_digest_at"] = moment.isoformat(timespec="seconds")
        record_send(state, "digest", message.subject, moment)
        write_state(state_path, state)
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
    return cmd_digest(scope, alerts, dry_run=args.dry_run, json_output=args.json,
                      state_path=pathlib.Path(scope.get("state_file")
                                              or DEFAULT_STATE_FILE))


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SystemExit as exit_signal:
        if isinstance(exit_signal.code, str):
            print(exit_signal.code, file=sys.stderr)
            raise SystemExit(1) from None
        raise
