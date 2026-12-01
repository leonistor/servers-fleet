#!/usr/bin/env python3
"""Mirror the declared GitHub repositories into the git server's home.

Run by `fleet-git-mirror.service` as the `git` user. The repository list is
`/etc/fleet-git/scope.json`, rendered from `surface.GIT`; this script never
reads the declaration and never writes a secret.

A repository whose `origin` is null is the pushed copy of this repository and is
skipped. A public mirror runs without a credential prompt; a private one uses
`/usr/local/bin/fleet-git-askpass`, which reads the systemd credential
(`$CREDENTIALS_DIRECTORY/github.token`) rather than an environment value. One
repository failing does not stop the others; the exit status is non-zero when
any failed, so the timer's service shows the failure.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCOPE = Path("/etc/fleet-git/scope.json")
STATE_DIR = Path("/var/lib/fleet-git")
STATUS = STATE_DIR / "status.json"
ASKPASS = "/usr/local/bin/fleet-git-askpass"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_status(path: Path = STATUS) -> dict:
    try:
        document = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    return document if isinstance(document, dict) else {}


def write_status(patch: dict, path: Path = STATUS) -> dict:
    """Merge into the record, so a failed run keeps the last success.

    The same shape `fleet_backup.py` and `fleet_security.py` write, because the
    fleet reads all three the same way: `last_attempt`, `last_success`, `result`,
    `error`, and a `scheduled` sub-object that a top-level merge would replace.

    Only the timer runs this, so every run counts as scheduled; a manual run is a
    diagnostic and still moves the attempt.
    """
    document = {**read_status(path), **patch}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)
    # Explicit rather than inherited from the service's umask: the reader is a
    # different account, and a `0600` record is the failure mode this whole change
    # exists to avoid.
    os.chmod(path, 0o644)
    return document


def git_env(private: bool) -> dict[str, str]:
    """The environment for one mirror, with a credential only where it is needed."""
    env = {key: value for key, value in os.environ.items() if key != "GIT_ASKPASS"}
    env["GIT_TERMINAL_PROMPT"] = "0"
    if private:
        env["GIT_ASKPASS"] = ASKPASS
    return env


def command(repo: dict, home: Path) -> list[str] | None:
    """The git invocation for one repository, or None for the pushed copy."""
    origin = repo.get("origin")
    if origin is None:
        return None
    dest = home / f"{repo['name']}.git"
    if dest.exists():
        return ["git", "-C", str(dest), "remote", "update", "--prune"]
    return ["git", "clone", "--mirror", str(origin), str(dest)]


def mirrors(repositories: list[dict], home: Path) -> list[dict]:
    """The per-repository plan, without touching the network."""
    planned = []
    for repo in repositories:
        cmd = command(repo, home)
        if cmd is None:
            continue
        planned.append({
            "name": repo["name"],
            "command": cmd,
            "private": bool(repo.get("private")),
        })
    return planned


def run(planned: list[dict], runner=subprocess.run, status: Path = STATUS,
        target: str | None = None, skipped: tuple[str, ...] = ()) -> int:
    """Run every plan, record the outcome, return non-zero when any failed.

    The record is the point of this function as much as the refresh is: a service
    exit status lands in a journal nothing on this fleet reads, so a failure that
    is only an exit code is an unobserved failure.
    """
    attempt = now()
    outcomes: dict[str, str] = {name: "skipped" for name in skipped}
    failures = 0
    first_error: str | None = None
    for entry in planned:
        try:
            result = runner(
                entry["command"],
                env=git_env(entry["private"]),
                capture_output=True,
                text=True,
            )
        except OSError as error:
            failures += 1
            outcomes[entry["name"]] = "failed"
            first_error = first_error or f"{entry['name']}: could not start: {error}"
            print(f"{entry['name']}: FAILED to start: {error}", file=sys.stderr)
            continue
        if result.returncode == 0:
            outcomes[entry["name"]] = "ok"
            print(f"{entry['name']}: ok")
            continue
        failures += 1
        outcomes[entry["name"]] = "failed"
        tail = (result.stderr or "").strip().splitlines()[-3:]
        # The record carries the repository and the exit code, never the stderr:
        # git can echo a remote URL, and a truncated URL is still a URL. The detail
        # stays in the journal for whoever is diagnosing it by hand.
        first_error = first_error or f"{entry['name']}: exit {result.returncode}"
        print(f"{entry['name']}: FAILED ({result.returncode})", file=sys.stderr)
        for line in tail:
            print(f"  {line}", file=sys.stderr)

    passed = failures == 0
    patch = {
        "last_attempt": attempt,
        "result": "ok" if passed else "failed",
        "error": None if passed else first_error,
        "repos": outcomes,
        "counts": {
            "ok": sum(1 for state in outcomes.values() if state == "ok"),
            "failed": failures,
            "skipped": len(skipped),
        },
        "scheduled": {
            "last_attempt": attempt,
            "last_result": "ok" if passed else "failed",
            **({"last_pass": attempt} if passed else {}),
        },
    }
    if target is not None:
        patch["target"] = target
    if passed:
        # Only a fully successful run moves the success forward; a partial mirror
        # is a stale mirror and the record must not claim otherwise.
        patch["last_success"] = attempt
    write_status(patch, status)
    print(
        f"fleet-git-mirror: {patch['counts']['ok']} ok, {failures} failed, "
        f"{len(skipped)} skipped"
    )
    return 1 if failures else 0


def main(argv=None) -> int:
    scope = json.loads(SCOPE.read_text())
    home = Path(scope["home"])
    planned = mirrors(scope["repositories"], home)
    # The pushed copy has no origin: it is written from the operator's target, so
    # the mirror cannot refresh it and must not report it as a failure.
    skipped = tuple(
        repo["name"] for repo in scope["repositories"] if repo.get("origin") is None
    )
    for name in skipped:
        print(f"{name}: skipped (the pushed copy)")
    return run(planned, target=scope.get("target"), skipped=skipped)


if __name__ == "__main__":
    sys.exit(main())
