#!/usr/bin/env python3
"""Regenerate `public/mock/fleet.json` from the committed snapshots.

The sample is the projection's own output, copied verbatim. The console's rule is
that nothing carries a second inventory, so the fallback data is built from
`surface.py` and `snapshots/` rather than typed by hand — a row that is not
declared cannot appear here.

    uv run python ui/make-sample.py

No prober is reachable from a generator run, so the sample is built the way a
replica is: `statuses` is empty and the payload says the prober is not
configured. That is what a reader of a copy should see, and it is a state the
interface already renders.

Run it when the payload's shape or the declaration changes; the file is not
checked in CI, because its ages are relative to the moment it was written.
"""

from __future__ import annotations

import json
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import console_data  # noqa: E402  (after sys.path: the flat layout imports by name)
import console_server  # noqa: E402
import stacks_decl  # noqa: E402

SAMPLE = pathlib.Path(__file__).resolve().parent / "public" / "mock" / "fleet.json"


def build() -> dict:
    return console_data.payload(
        snapshots=console_server.read_snapshots(),
        statuses=None,
        declaration_commit=console_server.read_declaration_commit(),
        stacks=stacks_decl.load(),
        statuses_requested=False,
    )


def main() -> int:
    payload = build()
    SAMPLE.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    kinds: dict[str, int] = {}
    for subject in payload["subjects"]:
        kinds[subject["kind"]] = kinds.get(subject["kind"], 0) + 1
    print(f"wrote {SAMPLE.relative_to(REPO)}")
    print("subjects: " + ", ".join(f"{count} {kind}" for kind, count in sorted(kinds.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
