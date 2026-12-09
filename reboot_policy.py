"""The reboot cadence, rendered per target from `surface.REBOOT`.

Pure, like `monitor_config.py` and `caddyfile.py`: it reads the declaration and
returns text. It installs nothing, reboots nothing, and talks to no host.

The cadence exists because the apt policy never reboots (`Automatic-Reboot` is
false, D15): a kernel that arrives with a point release is a pending reboot, and
"when that becomes a running kernel" has to be somebody's decision. Without one,
every target drifts past the 168-hour rule the pusher pages on, and a finding that
is always true is a finding nobody reads.

Two properties are load-bearing and rendered rather than assumed:

  * **The window carries its zone.** Targets run UTC and the operator plans in
    `Europe/Bucharest`; `OnCalendar=Tue *-*-* 03:15:00 Europe/Bucharest` is accepted
    by systemd 257 and follows daylight saving on a host whose clock never moves.
    Rendered as `HH:MM` with no zone, every timer would silently drift by an hour
    twice a year.
  * **Offsets come from the order, the order comes from the risk class.** A
    hand-written order is one more place a new target has to be remembered; the
    position in `surface.reboot_scheduled()` is the offset, so a plan that shows the
    order also shows when each target fires.
"""

from __future__ import annotations

import json

import surface


def window(reboot: dict | None = None) -> dict:
    reboot = surface.REBOOT if reboot is None else reboot
    return reboot["window"]


def on_calendar(target: str, targets=None, reboot=None) -> str:
    """The timer's `OnCalendar` for one target, zone included.

    `Tue *-*-* 03:15:00 Europe/Bucharest` — the weekday and time from the
    declaration, the offset from the target's position in the order.
    """
    reboot = surface.REBOOT if reboot is None else reboot
    start = window(reboot)
    clock = surface.reboot_slot_clock(target, targets=targets, reboot=reboot)
    return f"{start['weekday']} *-*-* {clock}:00 {start['zone']}"


def scope(target: str, units=(), targets=None, reboot=None) -> dict:
    """What the runner on one target needs, and nothing that lives elsewhere.

    `units` is the list the target's own deployments declare — the same list the
    pusher watches — so a target whose service is dead declines its own reboot
    instead of restarting into a worse state.
    """
    reboot = surface.REBOOT if reboot is None else reboot
    start = window(reboot)
    return {
        "target": target,
        "window": {
            "weekday": start["weekday"],
            "start": start["start"],
            "end": start["end"],
            "zone": start["zone"],
        },
        "threshold_hours": int(reboot["threshold_hours"]),
        "slot_clock": surface.reboot_slot_clock(target, targets=targets, reboot=reboot),
        "on_calendar": on_calendar(target, targets=targets, reboot=reboot),
        "units": sorted(units),
        "flag": "/var/run/reboot-required",
        "state_file": "/var/lib/fleet-reboot/state.json",
    }


def render_scope(target: str, units=(), targets=None, reboot=None) -> str:
    """The scope file's text, ending in a newline, as a diff can read it."""
    document = scope(target, units=units, targets=targets, reboot=reboot)
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def describe(targets=None, reboot=None) -> str:
    """The whole cadence in a few lines: the window, the order, the exclusions.

    Printed by the deploy's plan and copied into the runbook, so what a reader is
    told and what a timer does are the same text.
    """
    reboot = surface.REBOOT if reboot is None else reboot
    start = window(reboot)
    lines = [
        "reboot cadence",
        f"  window      {start['weekday']} {start['start']}–{start['end']} "
        f"{start['zone']} ({start.get('note', 'no note')})",
        f"  threshold   {reboot['threshold_hours']}h behind the kernel, before the "
        "168h rule the pusher pages on",
        "  order       " + " · ".join(
            f"{name} {surface.reboot_slot_clock(name, targets=targets, reboot=reboot)}"
            for name in surface.reboot_scheduled(targets=targets, reboot=reboot)
        ),
    ]
    excluded = reboot.get("excluded") or {}
    if excluded:
        def clause(reason: str) -> str:
            text = reason.split(";")[0].strip()
            return text if len(text) <= 110 else text[:107].rstrip() + "…"

        lines.append("  excluded    " + "; ".join(
            f"{name} — {clause(reason)}" for name, reason in sorted(excluded.items())
        ))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(describe(), end="")
