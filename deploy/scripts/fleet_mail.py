#!/usr/bin/env python3
"""fleet_mail: the one shape every fleet email is rendered from.

Installed on a target as `/usr/local/lib/fleet-mail/fleet_mail.py` and imported by
`fleet-watchdog` and `fleet-relay`, so an alert and a digest cannot drift apart. It
is standard-library only — the interpreters on the targets have nothing else — and
it talks to no host: it turns facts into a `Message` and hands it back.

Why a shape rather than three bodies string-built in place: the channel's own facts
say what a message must carry (`docs/research/monitoring/mail-provider.md`). It stores
every body for the life of the subscription, so bodies stay short and secret-free.
It adds a one-click unsubscribe that silently mutes the recipient, so the message
itself has to state the deadline that makes silence evidence. And it is read on a
phone at 02:00, so the subject has to be the decision, not the mechanism.

Two rules the module enforces rather than documents:

  * **Both parts come from the same facts.** Blocks are built once and rendered
    twice — an HTML part and a text part — so the two cannot disagree about what
    happened, and the text part is not a lossy conversion of the HTML.
  * **Every value is escaped on the way into HTML.** An error string, a hostname or
    a URL containing `<`, `>` or a quote is text, not markup. That is the whole
    reason this module exists instead of f-strings at each call site.

Layout notes worth keeping: table-based, 600 px, inline styles only, no images, no
webfonts, no external stylesheet. Gmail clips at 102 KB and blocks remote images;
an operational alert is worth ~5 KB and a reader who does not have to download
anything to see it.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# The severity vocabulary every caller uses. Anything else is a bug, and
# `render` refuses it rather than inventing a colour.
SEVERITIES = ("down", "warn", "ok", "muted")

# The operator's clock. The targets run UTC; the reader is in Romania, and an age
# in hours is useless if the reader has to do arithmetic to place it. `zoneinfo`
# is standard library and Debian ships tzdata; the fixed fallback exists because a
# target without tzdata must still render a message rather than fail.
OPERATOR_ZONE = "Europe/Bucharest"
_EET_SHIFT = 2

# One accent, one card. Taken from the layout research: 600 px, a hairline, and
# whitespace instead of a second colour.
INK = "#101828"
BODY = "#475467"
MUTED = "#667085"
FAINT = "#98a2b3"
HAIRLINE = "#eaecf0"
HAIRLINE_SOFT = "#f2f4f7"
PAGE = "#f2f4f7"
CARD = "#ffffff"
PANEL = "#f9fafb"

ACCENT = {
    "down": {"bar": "#b42318", "text": "#b42318", "panel": "#fef3f2", "edge": "#fda29b"},
    "warn": {"bar": "#b54708", "text": "#b54708", "panel": "#fffaeb", "edge": "#fedf89"},
    "ok": {"bar": "#067647", "text": "#067647", "panel": "#ecfdf3", "edge": "#abefc6"},
    "muted": {"bar": "#98a2b3", "text": "#667085", "panel": PANEL, "edge": HAIRLINE},
}

FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,"
        "sans-serif")
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"


@dataclass(frozen=True)
class Message:
    """What the channel takes: a subject, a text part and an HTML part."""

    subject: str
    text: str
    html: str


# --------------------------------------------------------------------- the clock


def operator_time(moment: datetime) -> str:
    """`Tue 1 Dec 2026 · 14:02 EET` — the reader's clock, always named."""
    local, label = _to_operator(moment)
    return f"{local:%a} {local.day} {local:%b %Y} · {local:%H:%M} {label}"


def operator_date(moment: datetime) -> str:
    """`Mon 7 Dec 2026` — a date without a time, for a deadline."""
    local, _ = _to_operator(moment)
    return f"{local:%a} {local.day} {local:%b %Y}"


def operator_short_date(moment: datetime) -> str:
    """`24 Nov` — a date for a subject line, where the year is noise."""
    local, _ = _to_operator(moment)
    return f"{local.day} {local:%b}"


def operator_stamp(moment: datetime) -> str:
    """`2026-11-30 08:12 EET` — a machine fact in the reader's clock."""
    local, label = _to_operator(moment)
    return f"{local:%Y-%m-%d %H:%M} {label}"


def _to_operator(moment: datetime):
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        local = moment.astimezone(ZoneInfo(OPERATOR_ZONE))
        return local, local.tzname() or "EET"
    except Exception:  # no tzdata on this target: a named fixed offset, not silence
        local = moment.astimezone(timezone.utc) + timedelta(hours=_EET_SHIFT)
        return local, f"UTC+{_EET_SHIFT}"


def humanise(seconds: int | None) -> str | None:
    """An age in a few characters, or None when there is no age to show."""
    if seconds is None:
        return None
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 48 * 3600:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


# The three kinds the fleet's pusher declares (`monitor_config.external_endpoints`).
# A route endpoint is named after its hostname; a push endpoint is named after its
# kind, and its group is the target's slug — so its human name is the two together.
PUSH_KINDS = ("backup", "host", "security")


def human_endpoint(name, group: str = "") -> str:
    """`staging-example_backup` is a machine key; `staging-example backup` is a thing.

    One definition, because the relay's alert and the watchdog's digest must name
    the same endpoint the same way — a reader matching the two emails by hand is
    the alternative.
    """
    name = str(name or "").strip()
    if not name:
        return "an endpoint"
    if name in PUSH_KINDS and group:
        return f"{group} {name}"
    return name.replace("_", " ")


# ------------------------------------------------------------------- the blocks
#
# A block is a dict so a caller can build one without importing a class per shape,
# and so the two renderers below cannot disagree about the order of what they show.


def paragraph(text: str) -> dict:
    return {"kind": "paragraph", "text": text}


def facts(rows) -> dict:
    """`[(label, value), …]` — label left, value right, hairlines between."""
    return {"kind": "facts", "rows": [{"label": label, "value": value} for label, value in rows]}


def table(headers, rows, align_last: bool = True) -> dict:
    """`rows` is a list of rows; a cell is text or `(text, severity)`."""
    normalised = []
    for row in rows:
        cells = []
        for cell in row:
            if isinstance(cell, (tuple, list)):
                text, severity = cell
            else:
                text, severity = cell, None
            if severity is not None and severity not in SEVERITIES:
                raise ValueError(f"unknown severity {severity!r}")
            cells.append({"text": text, "severity": severity})
        normalised.append(cells)
    return {"kind": "table", "headers": list(headers), "rows": normalised,
            "align_last": align_last}


def attention(items) -> dict:
    """`[{"title":…, "note":…, "detail":…, "severity":…}, …]` — what needs a person, first.

    `note` is the short suffix beside the title (`502 for 3 days`), `detail` the
    sentence under it, and `severity` only decides the colour.
    """
    normalised = []
    for item in items:
        severity = item.get("severity", "warn")
        if severity not in SEVERITIES:
            raise ValueError(f"unknown severity {severity!r}")
        normalised.append({"title": item["title"], "note": item.get("note", ""),
                           "detail": item.get("detail", ""), "severity": severity})
    return {"kind": "attention", "items": normalised}


def commands(lines, note: str = "") -> dict:
    """The commands a reader runs next, monospaced, in one copyable block."""
    return {"kind": "commands", "lines": list(lines), "note": note}


# ------------------------------------------------------------------ the messages


def render(*, severity: str, eyebrow: str, headline: str, summary: str, blocks,
           footer, when: datetime, source: str, preheader: str = "",
           subject: str = "") -> Message:
    """One message, both parts, from one set of facts.

    `footer` is a list of short lines: the cadence, the dedupe window, the next
    digest's due date. `source` names what sent it — `gatus on dev.example.com`,
    `fleet-watchdog on apps.example.com` — because "which of the two senders is
    this" is the first question a reader asks.
    """
    if severity not in SEVERITIES:
        raise ValueError(f"unknown severity {severity!r}")
    return Message(
        subject=subject or headline,
        text=_text_part(eyebrow=eyebrow, headline=headline, summary=summary,
                        blocks=blocks, footer=footer, when=when, source=source),
        html=_html_part(severity=severity, eyebrow=eyebrow, headline=headline,
                        summary=summary, blocks=blocks, footer=footer, when=when,
                        source=source, preheader=preheader or summary),
    )


def _text_part(*, eyebrow, headline, summary, blocks, footer, when, source) -> str:
    """The same facts, in the same order, in prose a terminal can read."""
    lines = [f"{eyebrow.upper()} · {headline}", "", summary, ""]
    for block in blocks:
        if block["kind"] == "paragraph":
            lines += [block["text"], ""]
        elif block["kind"] == "facts":
            width = max((len(row["label"]) for row in block["rows"]), default=0)
            for row in block["rows"]:
                lines.append(f"  {row['label'].ljust(width)}  {row['value']}")
            lines.append("")
        elif block["kind"] == "table":
            lines.append("  " + " | ".join(block["headers"]))
            for row in block["rows"]:
                lines.append("  " + " | ".join(cell["text"] for cell in row))
            lines.append("")
        elif block["kind"] == "attention":
            for item in block["items"]:
                suffix = f" · {item['note']}" if item["note"] else ""
                lines.append(f"  • {item['title']}{suffix}")
                if item["detail"]:
                    lines.append(f"    {item['detail']}")
            lines.append("")
        elif block["kind"] == "commands":
            for line in block["lines"]:
                lines.append(f"  {line}")
            if block["note"]:
                lines.append("")
                lines.append(block["note"])
            lines.append("")
        else:  # pragma: no cover - a block kind nobody renders is a bug
            raise ValueError(f"unknown block {block['kind']!r}")
    lines += [*footer, f"{source} · {operator_time(when)}"]
    return "\n".join(line.rstrip() for line in lines).strip() + "\n"


# The HTML part is one table. Email clients that are not CSS-aware are the
# majority of a Gmail inbox, and a table survives all of them.


def _html_part(*, severity, eyebrow, headline, summary, blocks, footer, when,
               source, preheader) -> str:
    accent = ACCENT[severity]
    out = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta name="color-scheme" content="light dark">',
        f"<title>{_esc(headline)}</title></head>",
        f'<body style="margin:0;padding:0;background:{PAGE};">',
        _preheader(preheader),
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'border="0" style="background:{PAGE};"><tr><td align="center" '
        'style="padding:28px 12px;">',
        f'<table role="presentation" width="600" cellpadding="0" cellspacing="0" '
        f'border="0" style="width:600px;max-width:600px;background:{CARD};'
        f'border-radius:12px;overflow:hidden;font-family:{FONT};">',
        f'<tr><td style="height:3px;background:{accent["bar"]};'
        'font-size:0;line-height:0;">&nbsp;</td></tr>',
        _masthead(when),
        _headline(eyebrow, headline, summary, accent),
    ]
    for block in blocks:
        out.append(_html_block(block, accent))
    out.append(_footer(footer, when, source))
    out += ["</table>", "</td></tr></table>", "</body></html>", ""]
    return "\n".join(out)


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _preheader(text: str) -> str:
    """The line a phone shows under the subject: a sentence, not a repeat."""
    return (
        f'<div style="display:none;font-size:1px;color:{PAGE};line-height:1px;'
        f'max-height:0;max-width:0;opacity:0;overflow:hidden;mso-hide:all;">'
        f"{_esc(text)}</div>"
    )


def _masthead(when: datetime) -> str:
    return (
        '<tr><td style="padding:20px 28px 0;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        "<tr>"
        f'<td style="font-family:{MONO};font-size:12px;letter-spacing:.16em;'
        f'text-transform:uppercase;color:{MUTED};">fleet</td>'
        f'<td align="right" style="font-size:12px;color:{FAINT};">'
        f"{_esc(operator_time(when))}</td>"
        "</tr></table></td></tr>"
    )


def _headline(eyebrow: str, headline: str, summary: str, accent: dict) -> str:
    return (
        '<tr><td style="padding:18px 28px 0;">'
        f'<div style="font-size:11px;font-weight:600;letter-spacing:.1em;'
        f'text-transform:uppercase;color:{accent["text"]};">{_esc(eyebrow)}</div>'
        f'<h1 style="margin:8px 0 0;font-size:23px;line-height:1.3;font-weight:600;'
        f'color:{INK};letter-spacing:-.01em;">{_esc(headline)}</h1>'
        f'<p style="margin:12px 0 0;font-size:15px;line-height:1.55;color:{BODY};">'
        f"{_esc(summary)}</p></td></tr>"
    )


def _html_block(block: dict, accent: dict) -> str:
    kind = block["kind"]
    if kind == "paragraph":
        return (f'<tr><td style="padding:18px 28px 0;font-size:14px;line-height:1.6;'
                f'color:{BODY};">{_esc(block["text"])}</td></tr>')
    if kind == "facts":
        return _html_facts(block["rows"])
    if kind == "table":
        return _html_table(block)
    if kind == "attention":
        return _html_attention(block["items"], accent)
    if kind == "commands":
        return _html_commands(block)
    raise ValueError(f"unknown block {kind!r}")  # pragma: no cover


def _html_facts(rows) -> str:
    out = ['<tr><td style="padding:20px 28px 0;">',
           f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
           f'border="0" style="border-top:1px solid {HAIRLINE};font-size:13px;">']
    for index, row in enumerate(rows):
        if index:
            out.append(f'<tr><td colspan="2" style="border-top:1px solid {HAIRLINE_SOFT};'
                       'font-size:0;line-height:0;">&nbsp;</td></tr>')
        out.append(
            f'<tr><td style="padding:9px 0;color:{MUTED};width:38%;">'
            f'{_esc(row["label"])}</td>'
            f'<td style="padding:9px 0;color:{INK};">{_esc(row["value"])}</td></tr>'
        )
    out.append("</table></td></tr>")
    return "\n".join(out)


def _html_table(block: dict) -> str:
    headers = "".join(
        f'<td style="padding:8px 0;color:{FAINT};font-size:11px;letter-spacing:.04em;'
        f'text-transform:uppercase;border-bottom:1px solid {HAIRLINE};'
        f'{"text-align:right;" if block["align_last"] and index == len(block["headers"]) - 1 else ""}">'
        f"{_esc(header)}</td>"
        for index, header in enumerate(block["headers"])
    )
    out = ['<tr><td style="padding:22px 28px 0;">',
           f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
           f'border="0" style="font-size:13px;"><tr>{headers}</tr>']
    for row_index, cells in enumerate(block["rows"]):
        last = row_index == len(block["rows"]) - 1
        border = "" if last else f"border-bottom:1px solid {HAIRLINE_SOFT};"
        rendered = []
        for index, cell in enumerate(cells):
            colour = INK if cell["severity"] in (None, "ok") else ACCENT[cell["severity"]]["text"]
            align = ("text-align:right;" if block["align_last"] and index == len(cells) - 1 else "")
            rendered.append(
                f'<td style="padding:10px 0;color:{colour};{border}{align}">'
                f'{_esc(cell["text"])}</td>'
            )
        out.append("<tr>" + "".join(rendered) + "</tr>")
    out.append("</table></td></tr>")
    return "\n".join(out)


def _html_attention(items, accent: dict) -> str:
    rows = []
    for index, item in enumerate(items):
        tone = ACCENT[item["severity"]]
        if index:
            rows.append(f'<tr><td style="padding:10px 0 0;border-top:1px solid {accent["edge"]};">')
        else:
            rows.append('<tr><td style="padding:0;">')
        rows.append(
            f'<div style="font-size:13.5px;line-height:1.55;color:{INK};">'
            f'<strong style="font-weight:600;">{_esc(item["title"])}</strong>'
            f'<span style="color:{tone["text"]};"> · {_esc(item["note"] or item["severity"])}'
            "</span></div>"
            f'<div style="font-size:13px;line-height:1.55;color:{MUTED};padding-top:2px;">'
            f'{_esc(item["detail"])}</div></td></tr>'
        )
    return (
        '<tr><td style="padding:18px 28px 0;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'border="0" style="background:{accent["panel"]};border:1px solid '
        f'{accent["edge"]};border-radius:8px;"><tr><td style="padding:14px 18px 16px;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'border="0">{"".join(rows)}</table></td></tr></table></td></tr>'
    )


def _html_commands(block: dict) -> str:
    lines = "<br>".join(_esc(line) for line in block["lines"])
    note = ""
    if block["note"]:
        note = (f'<div style="margin-top:10px;font-size:13px;line-height:1.55;'
                f'color:{MUTED};">{_esc(block["note"])}</div>')
    return (
        '<tr><td style="padding:20px 28px 0;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'border="0" style="background:{PANEL};border:1px solid {HAIRLINE};'
        'border-radius:8px;"><tr><td style="padding:16px 18px;">'
        f'<div style="font-size:11px;font-weight:600;letter-spacing:.08em;'
        f'text-transform:uppercase;color:{MUTED};">What to check</div>'
        f'<div style="margin-top:10px;font-family:{MONO};font-size:12.5px;'
        f'line-height:1.9;color:{INK};">{lines}</div>{note}'
        "</td></tr></table></td></tr>"
    )


def _footer(lines, when: datetime, source: str) -> str:
    body = "".join(f"{_esc(line)}<br>" for line in lines)
    return (
        '<tr><td style="padding:22px 28px 26px;">'
        f'<div style="border-top:1px solid {HAIRLINE};padding-top:16px;font-size:12px;'
        f'line-height:1.7;color:{FAINT};">{body}'
        f'Sent by <span style="color:{MUTED};">{_esc(source)}</span> · '
        f"{_esc(operator_time(when))}</div></td></tr>"
    )


__all__ = [
    "Message", "SEVERITIES", "render", "paragraph", "facts", "table", "attention",
    "commands", "human_endpoint", "PUSH_KINDS", "operator_time", "operator_date",
    "operator_short_date",
    "operator_stamp", "humanise",
]
