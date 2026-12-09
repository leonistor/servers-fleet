#!/usr/bin/env python3
"""fleet-relay: render the prober's alerts and post them to the channel.

Installed on the prober as `/usr/local/bin/fleet-relay` and driven by one unit,
`fleet-relay.service`. gatus posts each triggered alert to it on loopback instead
of to `mail-provider.app` directly, because gatus can only substitute placeholders
into a string: it cannot escape a value, cannot say how long an endpoint has been
failing, and a quote inside an error message can invalidate the whole JSON body
and lose the alert.

The relay fixes all three. It parses the prober's line-oriented body, renders the
fleet's one message shape through `fleet_mail`, adds what the placeholders cannot
carry, and posts with an idempotency key. It listens on loopback only, requires the
relay token, and keeps no state: a relay that remembered anything would be a second
dedupe, and the prober's own thresholds and reminder interval are the contract.

Body the prober sends — four fields, then free text, so only a newline inside the
error can shift anything, and the error is last:

    TRIGGERED
    staging-example_backup
    staging-example
    https://dev.example.com/api/v1/endpoints/staging-example_backup/external
    endpoint not reported inside 26h0m0s

Usage:
    fleet-relay                       # serve on 127.0.0.1:9199
    fleet-relay --port 9200           # another port, still loopback
    fleet-relay --dry-run             # render one sample message, send nothing
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# `fleet_mail` is installed beside this script on a target and lives next to it in
# the repository, so the same import works in both places.
for _candidate in (pathlib.Path(__file__).resolve().parent,
                   pathlib.Path("/usr/local/lib/fleet-mail")):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

import fleet_mail  # noqa: E402 - after the path, deliberately

# The prober posts here. Loopback only: this socket sends mail, so it must not be
# reachable from anywhere the proxy can reach.
LISTEN_ADDRESS = "127.0.0.1"
DEFAULT_PORT = 9199

# The one channel (`docs/research/monitoring/mail-provider.md`): a JSON POST, not MIME.
CHANNEL_URL = "https://mail-provider.app/api/v1/send"
SUBJECT_PREFIX = "[fleet]"

# The prober's own API, on the same loopback address. Enrichment only: if it does
# not answer, the alert is still rendered and sent.
PROBER_STATUSES_URL = "http://127.0.0.1:8080/api/v1/endpoints/statuses"

TOKEN_HEADER = "X-Fleet-Relay"

# A body is four short lines and an error string. 64 KB is already absurdly
# generous, and the limit exists so a misbehaving client cannot grow the relay.
BODY_LIMIT = 64 * 1024

# An alarm path that waits is an alarm that does not arrive. Ten seconds matches
# the watchdog's own ceiling; three seconds is enough for a loopback status read.
HTTP_TIMEOUT = 10
PROBER_TIMEOUT = 3

# Environment, injected by systemd from a file the operator places (0400 root):
# `JE_KEY`/`JE_FROM`/`JE_TO` in `/etc/gatus/alerts.env`, `FLEET_RELAY_TOKEN` in
# `/etc/gatus/tokens.env`. Never rendered by this repository and never printed.
CHANNEL_KEYS = ("JE_KEY", "JE_FROM", "JE_TO")
TOKEN_KEY = "FLEET_RELAY_TOKEN"


def _hostname() -> str:
    import socket

    try:
        return socket.gethostname() or "the prober"
    except OSError:  # pragma: no cover - a host that cannot name itself
        return "the prober"


def now() -> datetime:
    return datetime.now(timezone.utc)


def fail(message: str) -> "SystemExit":
    return SystemExit(f"fleet-relay: {message}")


# ------------------------------------------------------------------ the request


@dataclass(frozen=True)
class Alert:
    """What the prober sent, as well as it could be read."""

    state: str
    name: str
    group: str
    url: str
    detail: str
    malformed: bool = False


def parse_alert(raw: str) -> Alert:
    """Four fields, then the rest as detail.

    A body that does not hold four fields is *not* an error: an alert whose fields
    a newline moved is still an alert, and dropping it is the one outcome this
    process exists to prevent. It is marked `malformed`, rendered with whatever
    could be read, and the raw body becomes the detail it would have shown.

    The fourth field, the URL, is the one allowed to be empty: a push endpoint has
    no address to probe, so gatus substitutes `[ENDPOINT_URL]` with an empty line.
    Requiring it to be non-empty read every real push as malformed — the whole body
    became the detail, its first word was the state, and a `report:` push was
    announced as a target that stopped answering (measured 2026-12-07).
    """
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    fields = [line.strip() for line in lines[:4]]
    detail = "\n".join(lines[4:]).strip()
    malformed = len(fields) < 3 or not all(fields[:3])
    if malformed:
        # Keep what was parsed (the state word is the most useful of the four) and
        # show the whole body, because the fields are what misled the parse.
        detail = raw.strip() or detail
    state = (fields[0] if fields else "").upper() or "TRIGGERED"
    if state not in ("TRIGGERED", "RESOLVED"):
        state = "TRIGGERED"
    return Alert(
        state=state,
        name=fields[1] if len(fields) > 1 else "",
        group=fields[2] if len(fields) > 2 else "",
        url=fields[3] if len(fields) > 3 else "",
        detail=detail,
        malformed=malformed,
    )


def human_name(alert: Alert) -> str:
    """The reader's name for the endpoint, from the one rule `fleet_mail` owns."""
    return fleet_mail.human_endpoint(alert.name, alert.group)


def endpoint_key(alert: Alert) -> str:
    """gatus's key for the endpoint: the group and the name, sanitised.

    The relay only needs it to find the endpoint in the prober's own status list,
    and to give the channel a stable identity per event.
    """
    def sanitise(text: str) -> str:
        for character in (" ", "/", "_", ",", ".", "#", "+", "&"):
            text = text.replace(character, "-")
        return text.lower()

    return f"{sanitise(alert.group)}_{sanitise(alert.name)}"


def idempotency_key(alert: Alert, when: datetime) -> str:
    """One message per endpoint, state and hour — never one per retry."""
    return f"{endpoint_key(alert)}-{alert.state.lower()}-{when:%Y%m%d%H}"


# ------------------------------------------------------------------- enrichment


def read_history(key: str, name: str, group: str, url: str = PROBER_STATUSES_URL,
                 timeout: float = PROBER_TIMEOUT) -> dict | None:
    """The endpoint's recent samples from the prober, or None when it cannot say.

    Best effort by design: this adds two facts a placeholder cannot carry —
    consecutive failures and how long since the last success — and an alert is
    still worth sending without them.
    """
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"),
                                    timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if not isinstance(payload, list):
        return None
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        if entry.get("key") == key or (entry.get("name") == name
                                       and entry.get("group") == group):
            results = [result for result in entry.get("results") or []
                       if isinstance(result, dict)]
            failing = 0
            for result in reversed(results):
                if result.get("success") is True:
                    break
                failing += 1
            last_success = None
            for result in results:
                if result.get("success") is not True:
                    continue
                moment = parse_timestamp(result.get("timestamp"))
                if moment is not None and (last_success is None or moment > last_success):
                    last_success = moment
            return {"consecutive_failures": failing, "last_success": last_success}
    return None


def parse_timestamp(value) -> datetime | None:
    """Best-effort RFC3339: `Z` normalised, fractional seconds trimmed to six."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    head, dot, tail = text.partition(".")
    if dot:
        digits = "".join(character for character in tail if character.isdigit())
        rest = tail[len(digits):]
        text = f"{head}.{digits[:6]}{rest}"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment


# ------------------------------------------------------------------- composition


# A pusher marks what its message is, because the prober reports one state for
# all three cases: findings to act on, a run that failed, and a target that
# stopped pushing. The marker leads the pushed text, so the relay reads it from
# the free-text detail it already parses — `monitor_config.alert_body` keeps
# four fields and then the detail, and a new field there would be one a newline
# in a reason could shift.
REPORT_MARKER = "report:"
FAILED_MARKER = "failed:"

SILENT, REPORT, FAILED = "silent", "report", "failed"


def classify(alert: "Alert") -> str:
    """What a push's text says happened: a report, a failure, or a silence.

    Only an exact first token counts. A reason that begins "reported:" or
    "failed to …" is not marked and reads as a silence, which is the worse of
    the two misreadings and the one that keeps updating one side safe.
    """
    words = alert.detail.strip().split(None, 1)
    first = words[0].lower() if words else ""
    if first == REPORT_MARKER:
        return REPORT
    if first == FAILED_MARKER:
        return FAILED
    return SILENT


def unmarked(detail: str) -> str:
    """The detail without its marker, for the line that quotes it."""
    words = detail.strip().split(None, 1)
    if words and words[0].lower() in (REPORT_MARKER, FAILED_MARKER):
        return words[1] if len(words) > 1 else ""
    return detail.strip()


def compose(alert: Alert, when: datetime,
            history: dict | None = None) -> tuple[fleet_mail.Message, str]:
    """One message, the fleet's shape, from what the prober sent and what it knows."""
    name = human_name(alert)
    down = alert.state == "TRIGGERED"
    kind = classify(alert)
    # A push endpoint has no address to probe: gatus substitutes [ENDPOINT_URL]
    # with an empty line, so an empty URL is the push case, not a fault.
    push_endpoint = "/api/v1/endpoints/" in alert.url or not alert.url

    age = None
    if history and history.get("last_success") is not None:
        age = int((when - history["last_success"]).total_seconds())

    summary_age = f" Last success: {fleet_mail.humanise(age)} ago." if age is not None else ""
    if alert.malformed and not alert.name.strip():
        headline = "An alert arrived that the relay could not parse"
        summary = ("The prober posted a body the relay could not split into fields. "
                   "It is shown in full below rather than dropped.")
    elif down and kind == REPORT:
        # The target answered. Calling this an outage is the defect this marker
        # exists to fix: the alarm said "not answering" for a healthy box whose
        # watch had 51 findings in it (measured 2026-12-02).
        headline = f"{name} reports findings"
        summary = ("The prober passed this endpoint's failure threshold because the "
                   "target answered with findings rather than a clean result."
                   + summary_age)
    elif down and kind == FAILED:
        headline = f"{name}: the run failed"
        summary = ("The prober passed this endpoint's failure threshold because the "
                   "target's own run failed." + summary_age)
    elif down:
        headline = f"{name} is not answering"
        summary = ("The prober passed this endpoint's failure threshold and is alerting."
                   + summary_age)
    else:
        headline = f"{name} is answering again"
        summary = "The prober recorded a sustained recovery for this endpoint."


    facts = [("Endpoint group", alert.group or "unknown")]
    if alert.url:
        facts.append(("Probed at", alert.url))
    if history:
        failures = history.get("consecutive_failures")
        if failures:
            facts.append(("Failing samples", f"{failures} in a row"))
        if age is not None:
            facts.append(("Last success", f"{fleet_mail.humanise(age)} ago"))
    if alert.malformed:
        facts.append(("Body", "could not be split into fields; shown in full below"))

    blocks = [fleet_mail.facts(facts)]
    if alert.detail:
        blocks.append(fleet_mail.paragraph(f"Reported: {unmarked(alert.detail)}"))
    if push_endpoint and kind != REPORT:
        blocks.append(fleet_mail.paragraph(
            "A push endpoint has no address to fetch: it is a target that stopped "
            "reporting, so the next step is a shell on it rather than a request to it."
        ))
    elif alert.url.startswith("http") and not push_endpoint:
        blocks.append(fleet_mail.commands(
            [f"curl -sS -o /dev/null -w '%{{http_code}}\\n' {alert.url}"],
            note=("A route that answers an error status is down, not unreachable: the "
                  "proxy answered, the thing behind it did not."),
        ))

    footer = [
        "Reminders are the prober's: at most one per reminder interval while the "
        "endpoint stays down, and one message per hour even if the prober retries.",
        ("Recovery is silent here — the Monday digest is the proof this channel works."
         if down else "This is the only recovery message the fleet sends."),
    ]
    if down and kind == REPORT:
        # Neither up nor down: the target answered with work to do.
        subject = f"{SUBJECT_PREFIX} REPORT · {name}"
        severity, eyebrow = "warn", "Report · findings"
    elif down and kind == FAILED:
        subject = f"{SUBJECT_PREFIX} FAILED · {name}"
        severity, eyebrow = "down", "Alert · failed run"
    elif down:
        subject = f"{SUBJECT_PREFIX} DOWN · {name}" + (f", silent {fleet_mail.humanise(age)}" if age else "")
        severity, eyebrow = "down", "Alert · triggered"
    else:
        subject = f"{SUBJECT_PREFIX} UP · {name}"
        severity, eyebrow = "ok", "Alert · resolved"


    preheader = summary if len(summary) < 120 else summary[:117].rstrip() + "…"
    return fleet_mail.render(
        severity=severity, eyebrow=eyebrow, headline=headline, summary=summary,
        blocks=blocks, footer=footer, when=when,
        source=f"fleet-relay on {_hostname()}",
        preheader=preheader,
    ), subject


# -------------------------------------------------------------------- delivering


def deliver(message, subject: str, channel: dict, key: str, *,
            opener=urllib.request.urlopen) -> tuple[bool, str]:
    """One POST to the channel. Returns `(sent, detail)`; the key is never printed."""
    body = {
        "from": channel["JE_FROM"],
        "to": [part.strip() for part in channel["JE_TO"].split(",") if part.strip()],
        "subject": subject,
        "text": message.text,
        "html": message.html,
        "idempotencyKey": key,
    }
    request = urllib.request.Request(
        CHANNEL_URL,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {channel['JE_KEY']}"},
    )
    try:
        with opener(request, timeout=HTTP_TIMEOUT) as response:
            return 200 <= response.status < 300, str(response.status)
    except urllib.error.HTTPError as error:
        return False, str(error.code)
    except (urllib.error.URLError, OSError) as error:
        return False, str(error)


# ---------------------------------------------------------------------- service


def handle(config: "Config", token: str | None, raw: str, *,
           when: datetime | None = None, opener=urllib.request.urlopen,
           history_reader=read_history) -> tuple[int, str]:
    """The whole request path, without an HTTP server around it.

    Returns `(status, detail)`. A refusal sends nothing; a parse failure sends a
    message anyway; a channel failure answers non-2xx so the prober logs it.
    """
    if not token or token != config.token:
        return 401, "relay token missing or wrong"
    if len(raw.encode("utf-8")) > BODY_LIMIT:
        return 413, "body too large"
    moment = when or now()
    alert = parse_alert(raw)
    history = history_reader(endpoint_key(alert), alert.name, alert.group)
    message, subject = compose(alert, moment, history)
    if config.dry_run:
        return 200, subject
    sent, detail = deliver(message, subject, config.channel,
                           idempotency_key(alert, moment), opener=opener)
    return (202 if sent else 502), detail


@dataclass(frozen=True)
class Config:
    token: str
    channel: dict
    port: int = DEFAULT_PORT
    dry_run: bool = False


def load_config(dry_run: bool = False, port: int = DEFAULT_PORT, env=None) -> Config:
    """The token and the channel, read from the environment systemd injects."""
    import os

    values = os.environ if env is None else env
    if dry_run:
        return Config(token=values.get(TOKEN_KEY, "dry-run"), channel={}, port=port,
                      dry_run=True)
    missing = [name for name in (*CHANNEL_KEYS, TOKEN_KEY) if not values.get(name)]
    if missing:
        raise fail(f"the environment does not define {', '.join(missing)}; "
                   "place /etc/gatus/alerts.env and /etc/gatus/tokens.env "
                   "by hand (docs/runbooks/monitoring-keys.md)")
    return Config(token=values[TOKEN_KEY],
                  channel={name: values[name] for name in CHANNEL_KEYS},
                  port=port)


def serve(config: Config) -> None:
    """Serve until killed. One request at a time is enough for an alarm path."""
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self) -> None:  # noqa: N802 - the base class's spelling
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, BODY_LIMIT)).decode("utf-8", "replace") \
                if length else ""
            status, detail = handle(config, self.headers.get(TOKEN_HEADER), raw)
            payload = json.dumps({"status": status, "detail": detail}).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            print(f"relay: {self.path} -> {status} {detail}", flush=True)

        def do_GET(self) -> None:  # noqa: N802
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer((LISTEN_ADDRESS, config.port), Handler)
    server.daemon_threads = True
    print(f"relay: listening on {LISTEN_ADDRESS}:{config.port}", flush=True)
    server.serve_forever()


def dry_run_report() -> str:
    """What the deploy runs as its own verification: one rendered message."""
    # A neutral sample: an installed script must not spell a real target, because
    # the declaration is the only place those names live (tests/test_target_names).
    sample = ("TRIGGERED\nbackup\nexample-lan\n"
              "https://probe.example/api/v1/endpoints/example-lan_backup/external\n"
              "endpoint not reported inside 26h0m0s")
    alert = parse_alert(sample)
    message, subject = compose(alert, now(), None)
    return f"subject: {subject}\n\n{message.text}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="fleet-relay")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"loopback port to listen on (default {DEFAULT_PORT})")
    parser.add_argument("--dry-run", action="store_true",
                        help="render one sample message and exit; send nothing")
    args = parser.parse_args(argv)
    if args.dry_run:
        print(dry_run_report())
        return 0
    serve(load_config(port=args.port))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SystemExit as exit_signal:
        if isinstance(exit_signal.code, str):
            print(exit_signal.code, file=sys.stderr)
            raise SystemExit(1) from None
