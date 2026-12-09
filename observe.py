"""Read-only observation.

Collects one JSON document per target into `snapshots/`, and changes nothing:
every command below either reads a file, asks the kernel what is listening, or
asks a daemon what it is. There is no write, no restart, no install.

Run:
    python3 observe.py                 # every target
    python3 observe.py dev.example.com

The snapshot is the baseline drift is measured against, so it is committed.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

import facts
import surface

SNAPSHOT_DIR = pathlib.Path(__file__).parent / "snapshots"
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR"]

# What this writer emits. A reader that does not know a version refuses the document
# rather than reading fields that may have changed meaning (`drift.load_snapshot`).
SCHEMA_VERSION = 1

# The first transport failure of the collection in progress. A global rather than a
# threaded return value because every helper here already returns its own answer and
# the collector is single-threaded and one target at a time; `collect()` resets it.
_attempt_error: str | None = None


def _reset_attempt() -> None:
    global _attempt_error
    _attempt_error = None


def _record_error(message: str) -> None:
    """Keep the first failure: the later ones are its consequences."""
    global _attempt_error
    if _attempt_error is None:
        _attempt_error = message


def ssh(target: str, command: str, timeout: int = 40) -> str:
    """Run a read-only command and return its stdout, or '' on failure.

    Only a *transport* failure is recorded as an attempt failure: ssh exits 255 when it
    cannot reach or authenticate, while a remote command is free to exit 1 for its own
    reasons (`test -f` on an absent file, `sudo -n` denied). Those are answers, not a
    target that cannot be seen.
    """
    try:
        result = subprocess.run(
            ["ssh", *SSH_OPTS, target, command],
            capture_output=True, text=True, timeout=timeout,
        )
        if result.returncode == 255:
            _record_error(
                (result.stderr or "").strip() or f"ssh exited {result.returncode}"
            )
        return result.stdout
    except subprocess.TimeoutExpired:
        _record_error(f"ssh timed out after {timeout}s")
        return ""
    except (subprocess.SubprocessError, OSError) as error:
        _record_error(str(error))
        return ""


def privileged_then_plain(target: str, command: str, timeout: int = 40) -> tuple[str, str]:
    """Try the privileged form, fall back to unprivileged.

    Returns (output, source) so the snapshot records which one answered instead
    of silently pretending a denied probe was a negative result.
    """
    out = ssh(target, f"sudo -n {command} 2>/dev/null", timeout)
    if out.strip():
        return out, "sudo"
    out = ssh(target, f"{command} 2>/dev/null", timeout)
    return out, "unprivileged"


def served_hosts(target: str) -> list[str]:
    """Hostnames Caddy actually serves, parsed by Caddy itself."""
    raw = ssh(target, "caddy adapt --config /etc/caddy/Caddyfile --pretty 2>/dev/null")
    if not raw.strip():
        return []
    try:
        config = json.loads(raw)
    except json.JSONDecodeError:
        return []

    hosts: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "host" and isinstance(value, list):
                    hosts.update(str(item) for item in value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(config)
    return sorted(hosts)


def docker_summary(target: str) -> list[dict]:
    """Every container, the image each runs, its state, its layer and its memory.

    Without `sudo` the socket's 0660 root:docker mode answers permission denied,
    and `2>/dev/null` turned that into an empty list — which reads as "nothing is
    running" rather than "this was not read". `privileged_then_plain` keeps a
    target whose `docker` is reachable unprivileged in the same path.

    `docker ps -a`, so a stopped stack is a row here and not only in the
    declaration; its memory is then `None`, because `docker stats` reports
    running containers and a stopped one holds nothing *now* — unknown, never
    zero. The memory is one sample, a moment rather than an average.
    """
    seen, _ = privileged_then_plain(target, facts.DockerContainers.command)
    rows = facts.DockerContainers().process(seen.splitlines())

    sampled, _ = privileged_then_plain(target, facts.DockerMemory.command)
    memory = facts.DockerMemory().process(sampled.splitlines())

    for row in rows:
        row["memory"] = memory.get(row["name"]) if row["state"] == "running" else None
    return rows


def docker_images(target: str) -> list[dict]:
    """The images the target holds and the disk each occupies, by reference."""
    out, _ = privileged_then_plain(target, facts.DockerImages.command)
    return facts.DockerImages().process(out.splitlines())


def stack_dirs(target: str) -> dict:
    """The disk each stack's directory holds, keyed by the stack's name.

    The parts of a stack's cost — this, its image and its container layer — are
    recorded separately and summed by the projection, which is where the declared
    image is known.
    """
    out, _ = privileged_then_plain(target, facts.StackDirs.command)
    return facts.StackDirs().process(out.splitlines())


def docker_access(target: str) -> str:
    """Whether docker is installed and answers: read / denied / absent / unknown.

    Recorded beside the container list so an empty list is never read as an
    empty fleet — a target whose socket refused the probe has told us nothing
    about its containers.
    """
    out, _ = privileged_then_plain(target, facts.DockerAccess.command)
    return facts.DockerAccess().process(out.splitlines())


def collect(name: str, target: dict) -> tuple[dict, str | None]:
    """One target's body, and the transport error that stopped it (None when seen)."""
    _reset_attempt()
    listeners_out, _ = privileged_then_plain(name, facts.Listeners.command)
    listeners = facts.Listeners().process(listeners_out.splitlines())

    effective, source = privileged_then_plain(name, facts.SshdEffective.command)
    sshd = facts.SshdEffective().process(effective.splitlines())
    if sshd.get("source") == "unavailable":
        declared = facts.SshdConfigDeclared().process(
            ssh(name, facts.SshdConfigDeclared.command).splitlines()
        )
        if declared:
            sshd = {**declared, "effective": False}

    firewall_out, firewall_source = privileged_then_plain(name, facts.FirewallState.command)
    firewall = facts.FirewallState().process(firewall_out.splitlines())
    if firewall["backend"] == "none":
        firewall = {**firewall, "source": "not installed"}

    upgradable = facts.UpgradablePackages().process(
        ssh(name, facts.UpgradablePackages.command).splitlines()
    )
    backup = facts.BackupStatus().process(
        ssh(name, facts.BackupStatus.command).splitlines()
    )
    # The scope the runner was actually given, not the one the declaration
    # promises: a capture declared and never rendered is invisible in every
    # record the runner writes, because it was never told to capture the path.
    scope_out, _ = privileged_then_plain(name, facts.BackupScope.command)
    rendered_scope = facts.BackupScope().process(scope_out.splitlines())
    security = facts.SecurityStatus().process(
        ssh(name, facts.SecurityStatus.command).splitlines()
    )
    imagewatch = facts.ImagewatchStatus().process(
        ssh(name, facts.ImagewatchStatus.command).splitlines()
    )
    git_mirror = facts.GitMirrorStatus().process(
        ssh(name, facts.GitMirrorStatus.command).splitlines()
    )
    # The commit timestamp lives inside `/etc/.git`, which etckeeper keeps
    # root-only (0700). Try `sudo -n` first, falling back to unprivileged, like
    # the other facts that want root to read something they must not invent.
    etckeeper_out, _ = privileged_then_plain(name, facts.EtckeeperState.command)
    etckeeper = facts.EtckeeperState().process(etckeeper_out.splitlines())
    # Collected on every target, not just the customer target: the fact's cost is
    # uniform, and the day a second target gains a unit it is already visible.
    units = facts.UnitStates().process(
        ssh(name, facts.UnitStates.command).splitlines()
    )
    # The declared mode of every secret file, made observable: `sudo -n`
    # first, because the operational agents' files sit in 0700 root
    # directories an unprivileged stat cannot even traverse.
    env_out, _ = privileged_then_plain(name, facts.EnvFileModes.command)
    env_files = facts.EnvFileModes().process(env_out.splitlines())

    os_name = ssh(name, ". /etc/os-release && echo $PRETTY_NAME").strip()
    kernel = ssh(name, "uname -r").strip()
    disk = ssh(name, r"df -P / | tail -1 | awk '{print $5}'").strip().rstrip("%")
    reboot = ssh(name, "test -f /var/run/reboot-required && echo yes").strip() == "yes"

    document = {
        "target": name,
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "risk": target["risk"],
        "os": os_name,
        "kernel": kernel,
        "listeners": listeners,
        "served_hosts": served_hosts(name),
        "sshd": sshd,
        "sshd_source": source,
        "firewall": {**firewall, "probe_source": firewall_source},
        "upgradable": upgradable,
        "backup": backup,
        # Named `rendered_scope` rather than `backup_scope`: the latter is the
        # module that derives the expected set, and a snapshot key of the same
        # name would read as if it held the declaration rather than its output.
        "rendered_scope": rendered_scope,
        "security": security,
        "imagewatch": imagewatch,
        "git_mirror": git_mirror,
        "etckeeper": etckeeper,
        "units": units,
        "env_files": env_files,
        "docker": docker_summary(name),
        "docker_read": docker_access(name),
        "docker_images": docker_images(name),
        "stack_dirs": stack_dirs(name),
        "disk_used_percent": int(disk) if disk.isdigit() else None,
        "reboot_required": reboot,
    }
    return document, _attempt_error


class UnknownSnapshotVersion(Exception):
    """A document this writer must not overwrite: it was written by a newer version."""


def _attempt(ok: bool, error: str | None) -> dict:
    return {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "ok": ok, "error": error}


def _previous(path: pathlib.Path) -> dict:
    """The document already on disk, or {} — refused if a newer writer made it."""
    if not path.is_file():
        return {}
    document = json.loads(path.read_text())
    version = document.get("schema_version", 0)
    if version > SCHEMA_VERSION:
        raise UnknownSnapshotVersion(
            f"{path.name} carries schema_version {version}; this observer writes "
            f"{SCHEMA_VERSION} and will not overwrite it"
        )
    return document


def _dumps(document: dict) -> str:
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def main(argv: list[str], *, collect_target=None,
         snapshot_dir: pathlib.Path | None = None) -> int:
    wanted = argv[1:]
    targets = {
        name: target for name, target in surface.TARGETS.items()
        if not wanted or name in wanted
    }
    if not targets:
        print(f"no such target; known: {', '.join(surface.TARGETS)}", file=sys.stderr)
        return 2

    collector = collect_target or collect
    directory = SNAPSHOT_DIR if snapshot_dir is None else snapshot_dir
    directory.mkdir(exist_ok=True)
    failures = 0
    for name, target in targets.items():
        document, error = collector(name, target)
        path = directory / f"{name}.json"
        try:
            previous = _previous(path)
        except UnknownSnapshotVersion as refusal:
            print(f"{name}: {refusal}", file=sys.stderr)
            failures += 1
            continue

        if not error and document.get("os"):
            path.write_text(_dumps({**document, "schema_version": SCHEMA_VERSION,
                                    "last_attempt": _attempt(True, None)}))
            print(
                f"{name}: {len(document['served_hosts'])} served, "
                f"{len(document['listeners'])} listeners, "
                f"{len(document['upgradable'])} upgradable -> {path.name}"
            )
            continue

        # The attempt failed. Keep the last body — the console needs the only picture
        # it has of the target at exactly the moment the target is gone — and record the
        # attempt beside it. With no body, say so and write what can be said.
        reason = error or "the target answered but reported no OS"
        if previous.get("collected_at"):
            written = {**previous, "schema_version": SCHEMA_VERSION,
                       "last_attempt": _attempt(False, reason)}
            note = "previous snapshot kept"
        else:
            written = {"target": name, "schema_version": SCHEMA_VERSION,
                       "collected_at": None, "last_attempt": _attempt(False, reason)}
            note = "no previous snapshot"
        path.write_text(_dumps(written))
        print(f"{name}: unreachable ({reason}), {note} -> {path.name}", file=sys.stderr)
        failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
