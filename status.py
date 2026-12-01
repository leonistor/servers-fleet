"""The durable project status: what exists, what is in flight, what shipped, and what is next.

Two files, because derivation and judgement are different problems (design D1). ``STATUS.md`` is
written by this module from OpenSpec's own ``--json``; ``ROADMAP.md`` is written by a person, because
"next", "waiting" and "refused" are calls no command recovers. Comparing one against the other is the
seal: a roadmap not reviewed past the newest archive makes this exit non-zero instead of rotting
quietly (D2, D3).

``uv run python status.py`` runs :func:`main`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
STATUS_PATH = ROOT / "STATUS.md"
ROADMAP_PATH = ROOT / "ROADMAP.md"
ARCHIVE_DIR = ROOT / "openspec" / "changes" / "archive"
SPECS_DIR = ROOT / "openspec" / "specs"

# A shipped line is the archive proposal's own first sentence, capped at a word boundary (D4).
# 120, not the reference's 200: the devdocs round flagged multi-paragraph table cells
# (`docs/PLAN.md`'s M2/M6 rows) as this repository's documentation defect, and a row that
# wraps three times in a terminal is that defect again.
SUMMARY_LIMIT = 120
# One archive in this repository takes seconds; a hung CLI must not hang the command that seals it.
CLI_TIMEOUT_SECONDS = 60

# The closed vocabulary a status ends in (D2). A reader knows the next move from the word.
IN_FLIGHT = "in-flight"
ROADMAP_STALE = "roadmap-stale"
READY_TO_OPEN = "ready-to-open"
AWAITING_OWNER = "awaiting-owner-decision"
NOTHING_ACTIVE = "nothing-active"

# The headings the state derivation consults. Matched by prefix, so a qualifier is free (D5).
NEXT_HEADING = "Next"
WAITING_HEADING = "Waiting on a measurement"
REFUSED_HEADING = "Refused"

_DATE_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})-")
_ROADMAP_THROUGH = re.compile(r"^roadmap_through:\s*(\S+)", re.MULTILINE)


@dataclass(frozen=True)
class Capability:
    """One spec: what the system must do, and how much of it."""

    id: str
    summary: str
    requirements: int


@dataclass(frozen=True)
class Shipped:
    """One archived change. ``archive`` is the folder name the seal compares."""

    archive: str
    name: str
    date: date
    tasks_done: int
    tasks_total: int
    summary: str


@dataclass(frozen=True)
class InFlight:
    """One active change and the state of each of its artifacts."""

    name: str
    artifacts: tuple[tuple[str, str], ...]
    next_step: str


@dataclass(frozen=True)
class Facts:
    """Everything a report needs about the tree, already parsed."""

    capabilities: tuple[Capability, ...]
    shipped: tuple[Shipped, ...]
    in_flight: tuple[InFlight, ...]
    valid_specs: int | None
    newest_archive: str | None


@dataclass(frozen=True)
class Verdict:
    """What to say, and whether the roadmap has fallen behind — two separate questions (D2)."""

    state: str
    action: str
    stale: bool


def first_sentence(text: str, limit: int = SUMMARY_LIMIT) -> str:
    """One line, first sentence, capped at a word boundary. No model: a slice of what is written."""
    line = " ".join(text.split())
    stop = line.find(". ")
    if stop != -1:
        line = line[: stop + 1]
    if len(line) > limit:
        head = line[:limit].rsplit(" ", 1)[0].rstrip() or line[:limit]
        line = head + "…"
    return line


def parse_section(text: str, heading: str) -> str:
    """The first sentence of a level-two section, or ``""`` when the section is absent."""
    pattern = re.compile(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", re.MULTILINE | re.DOTALL)
    match = pattern.search(text)
    if match is None:
        return ""
    body = match.group(1).strip()
    if not body:
        return ""
    return first_sentence(body.split("\n\n", 1)[0])


def archive_date(name: str) -> date | None:
    """The date in an archive's folder prefix, or ``None`` when it carries none."""
    match = _DATE_PREFIX.match(name)
    if match is None:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def roadmap_through(roadmap: str) -> str | None:
    """The newest archive ``ROADMAP.md`` has been reviewed through (D3)."""
    match = _ROADMAP_THROUGH.search(roadmap)
    return match.group(1) if match else None


def section_bullets(roadmap: str, heading: str) -> list[str]:
    """The top-level bullets under a level-two heading, matching the heading by prefix (D5)."""
    lines = roadmap.splitlines()
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if line.strip().startswith("## ") and line.strip()[3:].startswith(heading)
        ),
        None,
    )
    if start is None:
        return []
    bullets: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if line.startswith("- "):
            bullets.append(line[2:].strip())
    return bullets


def build_shipped(changes: list[dict[str, Any]], summaries: dict[str, str]) -> tuple[Shipped, ...]:
    """Archived changes, newest first, with the date prefix kept out of the display name."""
    shipped: list[Shipped] = []
    for change in changes:
        if not change.get("archived"):
            continue
        archive = str(change["name"])
        when = archive_date(archive)
        if when is None:
            continue
        shipped.append(
            Shipped(
                archive=archive,
                name=_DATE_PREFIX.sub("", archive),
                date=when,
                tasks_done=int(change["completedTasks"]),
                tasks_total=int(change["totalTasks"]),
                summary=summaries.get(archive, ""),
            )
        )
    shipped.sort(key=lambda item: (item.date, item.name), reverse=True)
    return tuple(shipped)


def newest_archive_name(changes: list[dict[str, Any]]) -> str | None:
    """The archive that landed last, by the modification time OpenSpec reports (D3)."""
    archived = [
        change
        for change in changes
        if change.get("archived") and archive_date(str(change["name"])) is not None
    ]
    if not archived:
        return None
    newest = max(
        archived,
        key=lambda change: (str(change.get("lastModified", "")), str(change["name"])),
    )
    return str(newest["name"])


def _stale_action(recorded: str | None, newest: str | None) -> str:
    if recorded is None:
        if newest is None:
            return "`ROADMAP.md` has no `roadmap_through` line and nothing is archived."
        return f"`ROADMAP.md` has no `roadmap_through`; set it to `{newest}`."
    if newest is None:
        return f"`ROADMAP.md` is through `{recorded}`; nothing is archived yet."
    return (
        f"`ROADMAP.md` is through `{recorded}` and the newest archive is `{newest}`. "
        "Review it and update `roadmap_through`."
    )


def derive_state(
    *, in_flight: tuple[InFlight, ...], roadmap: str, newest_archive: str | None
) -> Verdict:
    """The state word, its action, and staleness — computed first and independently (D2)."""
    recorded = roadmap_through(roadmap)
    stale = recorded is None or (newest_archive is not None and recorded != newest_archive)
    stale_action = _stale_action(recorded, newest_archive)

    if in_flight:
        names = ", ".join(f"`{change.name}`" for change in in_flight)
        action = f"{len(in_flight)} active change(s): {names}. Run `openspec status --all`."
        if stale:
            action = f"{action} {stale_action}"
        return Verdict(state=IN_FLIGHT, action=action, stale=stale)

    if stale:
        return Verdict(state=ROADMAP_STALE, action=stale_action, stale=True)

    if section_bullets(roadmap, NEXT_HEADING):
        return Verdict(
            state=READY_TO_OPEN,
            action="Open the first `## Next` item: `openspec new change <name>`.",
            stale=False,
        )

    if section_bullets(roadmap, WAITING_HEADING) or section_bullets(roadmap, REFUSED_HEADING):
        return Verdict(
            state=AWAITING_OWNER,
            action="Nothing is queued; the next move is a decision recorded in `ROADMAP.md`.",
            stale=False,
        )

    return Verdict(
        state=NOTHING_ACTIVE,
        action="Nothing is queued. Add to `## Next` when the next work is chosen.",
        stale=False,
    )


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def render_status(facts: Facts, verdict: Verdict, generated_at: datetime) -> str:
    """The document. Pure: same facts and verdict, same bytes."""
    requirements = sum(capability.requirements for capability in facts.capabilities)
    lines = [
        "<!-- generated by `uv run python status.py` from OpenSpec's own --json; do not edit.",
        "     What is next, refused, or waiting is hand-written in ROADMAP.md. -->",
        "",
        "# servers — status",
        "",
        f"**State: `{verdict.state}`** — {verdict.action}",
        "",
        f"Generated {generated_at.strftime('%Y-%m-%d %H:%M')}; regenerate with "
        "`uv run python status.py`.",
        "",
        f"## Capabilities — {len(facts.capabilities)} specs, {requirements} requirements",
        "",
        "| Spec | What it is | Requirements |",
        "| --- | --- | --- |",
    ]
    for capability in facts.capabilities:
        lines.append(
            f"| `{capability.id}` | {_cell(capability.summary)} | {capability.requirements} |"
        )

    lines.extend(["", "## In flight", ""])
    if facts.in_flight:
        for change in facts.in_flight:
            artifacts = " · ".join(f"{name} {state}" for name, state in change.artifacts)
            lines.append(f"- `{change.name}` — {artifacts}. Next: {change.next_step}")
    else:
        lines.append("None. No change is open.")

    lines.extend(["", f"## Shipped — {len(facts.shipped)} archives, newest first", ""])
    if facts.shipped:
        lines.extend(["| Date | Change | Tasks | Why |", "| --- | --- | --- | --- |"])
        for change in facts.shipped:
            summary = _cell(change.summary) if change.summary else "—"
            lines.append(
                f"| {change.date.isoformat()} | `{change.name}` | "
                f"{change.tasks_done}/{change.tasks_total} | {summary} |"
            )
    else:
        lines.append("Nothing archived yet.")

    lines.extend(["", "## Health", ""])
    if facts.valid_specs is None:
        lines.append("- `openspec validate --all --strict`: could not run.")
    else:
        lines.append(
            f"- `openspec validate --all --strict`: {facts.valid_specs} of "
            f"{len(facts.capabilities)} specs valid."
        )
    lines.extend(
        [
            "- The gate is in `AGENTS.md` — ruff, the suite, `surface.py --validate`, "
            "`openspec validate`; this report runs none of it.",
            "",
        ]
    )
    return "\n".join(lines)


def _openspec(*args: str, lenient: bool = False) -> Any:
    """One OpenSpec call, JSON only. The single place this module runs a subprocess (D4)."""
    try:
        completed = subprocess.run(
            ["openspec", *args, "--json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=CLI_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as error:
        raise RuntimeError("the `openspec` CLI is not on PATH") from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"openspec {' '.join(args)} took longer than {CLI_TIMEOUT_SECONDS}s"
        ) from error
    if completed.returncode != 0 and not lenient:
        raise RuntimeError(f"openspec {' '.join(args)} failed: {completed.stderr.strip()}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        if lenient:
            return None
        raise RuntimeError(f"openspec {' '.join(args)} did not answer with JSON: {error}") from error


def gather() -> Facts:
    """Read the tree: specs, archives, active changes and spec health (D4)."""
    capabilities: list[Capability] = []
    for spec in _openspec("list", "--specs")["specs"]:
        spec_id = str(spec["id"])
        page = SPECS_DIR / spec_id / "spec.md"
        summary = (
            parse_section(page.read_text(encoding="utf-8"), "Purpose") if page.is_file() else ""
        )
        capabilities.append(
            Capability(id=spec_id, summary=summary, requirements=int(spec["requirementCount"]))
        )

    changes = list(_openspec("list", "--all")["changes"])
    summaries: dict[str, str] = {}
    for change in changes:
        name = str(change["name"])
        proposal = ARCHIVE_DIR / name / "proposal.md"
        if change.get("archived") and proposal.is_file():
            summaries[name] = parse_section(proposal.read_text(encoding="utf-8"), "Why")
    shipped = build_shipped(changes, summaries)

    active: list[InFlight] = []
    for change in _openspec("status", "--all")["changes"]:
        artifacts = tuple(
            (str(artifact["id"]), str(artifact["status"]))
            for artifact in change.get("artifacts", [])
        )
        steps = change.get("nextSteps") or []
        active.append(
            InFlight(
                name=str(change["changeName"]),
                artifacts=artifacts,
                next_step=str(steps[0]) if steps else "—",
            )
        )

    validated = _openspec("validate", "--all", "--strict", lenient=True)
    valid: int | None = None
    if validated is not None:
        items = [item for item in validated.get("items", []) if item.get("type") == "spec"]
        valid = sum(1 for item in items if item.get("valid"))

    return Facts(
        capabilities=tuple(capabilities),
        shipped=shipped,
        in_flight=tuple(active),
        valid_specs=valid,
        newest_archive=newest_archive_name(changes),
    )


def _without_timestamp(text: str) -> str:
    """The document minus its timestamp line, so an unchanged run writes nothing (D6)."""
    return "\n".join(line for line in text.splitlines() if not line.startswith("Generated "))


def main() -> int:
    try:
        facts = gather()
    except (RuntimeError, OSError, KeyError, TypeError, ValueError) as error:
        print(f"status: {error}", file=sys.stderr, flush=True)
        return 2

    roadmap = ROADMAP_PATH.read_text(encoding="utf-8") if ROADMAP_PATH.is_file() else ""
    verdict = derive_state(
        in_flight=facts.in_flight, roadmap=roadmap, newest_archive=facts.newest_archive
    )
    document = render_status(facts, verdict, datetime.now())

    existing = STATUS_PATH.read_text(encoding="utf-8") if STATUS_PATH.is_file() else None
    if existing is None or _without_timestamp(existing) != _without_timestamp(document):
        STATUS_PATH.write_text(document, encoding="utf-8")

    print(f"{verdict.state}: {verdict.action}", flush=True)
    return 1 if verdict.stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
