"""Bring this host's stacks up from the compose files in this repository.

One file for all of them, because a stack is not a deployment (D40): its definition
is `stacks/<slug>/compose.yaml`, the target keeps a copy at `/srv/tools/<slug>/`, and
the only thing this file does is put the reviewed file there and let Compose
converge on it. A new stack is a directory and a `surface.LAN_SERVICES` permit —
never a new deploy file.

**It deploys this host's stacks, not every stack.** A stack runs on the default
stacks host unless a deployment names it in `stack`, which is what graduating a
stack means (a compose app behind a route). `surface.stack_target` answers for a
slug, and this file places only the stacks whose answer is the host it is aimed at;
the plan names every stack it skipped and where that one belongs. A disposable
`vm-*` guest is the exception: it stands in for the default host, so it receives
that host's stacks and only those.

What it writes: `compose.yaml` per stack, and the stack's directory when it is
absent (mode untouched when it exists, because that directory holds bind mounts).
The stack's own state is whatever the compose file mounts (`./data`, `./images`),
created by Docker as root on first run, and captured by the deployment it graduated
to, or by the fleet paths `surface.FLEET_CAPTURES` names for an unclaimed stack.

What it does not do: it never touches a bind mount, never removes a volume, never
runs `down`, and never prunes.

**A stack with a `DORMANT` file beside its compose file is kept but not started.** The
stack file is still placed on the target — the definition stays versioned and reviewable —
and the stack is stopped instead of started, so dormancy is a declaration rather than a
promise. This exists because the container's own `restart: unless-stopped` cannot express
"stopped on purpose": the stack's `docker compose up -d` in this file re-armed a stopped
stack the moment a deploy ran, and the nightly backup does the same thing whenever a
`quiesced` capture names it (the runner starts what it stopped). A dormant stack therefore
also changes its capture kind to `files` — see `surface.FLEET_CAPTURES`. A stack that is
deleted from `stacks/` keeps running until somebody brings it down on the target and
removes its permit — stated in `docs/runbooks/home.md` because an undeclared listener
is what drift exists to catch, and the permit is the declaration.

What it refuses: a host without Docker, a stack directory with no `compose.yaml` in
it, and a stack whose declared target is not a declared target (validation refuses
that before the deploy runs). The Docker refusal is `deploy/stacks_host.py`'s job on
the personal host, and a dated decision on any other (D20).

Scope guard: no secret is written, no image is built — `docker compose up -d` pulls
the pinned tag the compose file names.
"""

import pathlib

from pyinfra import host
from pyinfra.operations import files, server

import surface

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
STACKS_DIR = REPO_ROOT / "stacks"
# The target's copy keeps the old word on purpose (D-2, 2026-11-23): `/srv/tools` is a
# path on a machine, not this repository's vocabulary, and moving it is a deploy of its
# own — the stack directories hold bind mounts and live compose files. It is the one path
# here that does; `openspec/specs/stacks/` states the same rule.
STACKS = "/srv/tools"


def stack_slugs(root: "pathlib.Path | None" = None) -> list[str]:
    """Every directory under `stacks/` that carries a compose file, by name.

    Sorted so the plan is stable: two runs print the same operation order, which is
    what makes a `--dry` diff readable.
    """
    root = STACKS_DIR if root is None else root
    if not root.is_dir():
        return []
    return sorted(path.name for path in root.iterdir() if (path / "compose.yaml").is_file())


def dormant_slugs(root: "pathlib.Path | None" = None) -> set[str]:
    """Stacks that are kept but deliberately not running.

    The marker is a file, not a line in the compose file, because Compose has no way
    to say "declared and stopped" — `restart: unless-stopped` honours a manual stop
    until something starts it again, and two things do: this deploy file and any
    `quiesced` capture that names the stack. A file beside the definition is the
    smallest thing a reviewer can see in a diff.
    """
    root = STACKS_DIR if root is None else root
    return {slug for slug in stack_slugs(root) if (root / slug / "DORMANT").is_file()}


def placements(slugs: "list[str] | None" = None) -> dict[str, "str | None"]:
    """Where each stack runs, by the one accessor that answers it."""
    slugs = stack_slugs() if slugs is None else slugs
    return {slug: surface.stack_target(slug) for slug in slugs}


def local_slugs(placements_by_slug: dict[str, "str | None"], host_name: str) -> list[str]:
    """The stacks this host deploys.

    A declared target deploys the stacks that name it. A disposable guest stands in
    for the default stacks host — it is a trial copy of that machine — and receives
    that host's stacks, so graduating a stack never drags it onto a guest.
    """
    stands_in_as = surface.stacks_target()
    if host_name in surface.TARGETS:
        return sorted(slug for slug, target in placements_by_slug.items() if target == host_name)
    return sorted(slug for slug, target in placements_by_slug.items()
                  if target is not None and target == stands_in_as)


def plan_summary() -> str:
    risk = surface.risk_of(host.name)
    placed = placements()
    here = local_slugs(placed, host.name)
    elsewhere = sorted((slug, target) for slug, target in placed.items()
                       if target is not None and slug not in here)
    unplaced = sorted(slug for slug, target in placed.items() if target is None)
    lines = [
        f"stacks plan for {host.name} (risk {risk})",
        f"  stacks         {', '.join(here) if here else 'none for this host'}",
        f"  writes         {STACKS}/<slug>/compose.yaml per stack, mode 644",
        "  brings up      docker compose up -d --remove-orphans, per stack",
        (
            "  dormant        " + ", ".join(sorted(dormant_slugs() & set(here)))
            + " (stopped, not started)"
            if dormant_slugs() & set(here)
            else "  dormant        none"
        ),
        "  untouched      bind mounts, volumes, images, other stacks, other targets",
        "  refuses        no Docker, a stack directory with no compose file",
    ]
    if elsewhere:
        lines.append(
            "  elsewhere      " + ", ".join(f"{slug} → {target}" for slug, target in elsewhere)
        )
    if unplaced:
        lines.append(
            "  no target      " + ", ".join(unplaced)
            + " (no deployment names it and the fleet declares no stacks host)"
        )
    return "\n".join(lines)


print(plan_summary())

# Docker is the gate on a declared target: `stacks_host.py` installs it on the
# personal host, and any other target got it by a recorded decision (D20). The
# parent directory is not the host's installation — it is where the stacks live —
# so it is created here when absent, and never chmod-ed when it exists.
server.shell(
    name="Refuse a host without Docker, and make the stack root",
    commands=[
        f"""
if ! systemctl is-active --quiet docker.service; then
    echo "stacks preflight failed: docker.service is not active — run deploy/stacks_host.py on the personal host, or record the decision to install Docker here (D20)" >&2
    exit 1
fi
install -d -m 0755 {STACKS}
"""
    ],
    _sudo=True,
)

PLACED = placements()
HERE = local_slugs(PLACED, host.name)
DORMANT = dormant_slugs() & set(HERE)

# A stack that names a deployment's env file needs it placed before Compose reads it.
# The check is the declaration's own path and mode, not a second list: `files` and
# `board` both answer here, and a missing or looser file stops the run before any
# stack is started.
env_checks = [
    command
    for name, entries in surface.ENV_FILES.items()
    if (surface.DEPLOYMENTS.get(name) or {}).get("stack") in HERE
    for entry in entries
    for command in (
        f'test -f {entry["path"]} && test "$(stat -c %a {entry["path"]})" = '
        f'"{entry["mode"]}" || {{ echo "stacks preflight failed: {entry["path"]} must '
        f'be a file at mode {entry["mode"]}"; exit 1; }}',
    )
]
if env_checks:
    server.shell(
        name="Refuse a stack whose declared env file is absent or looser",
        commands=env_checks,
        _sudo=True,
    )

for slug in HERE:
    # The definition directory only. `mode` is left alone: on a stack that has run,
    # this path holds the bind mounts, and the deploy has no business re-moding them.
    files.directory(
        name=f"Make {slug}'s stack directory",
        path=f"{STACKS}/{slug}",
        _sudo=True,
    )
    files.put(
        name=f"Place the {slug} stack file",
        src=str(STACKS_DIR / slug / "compose.yaml"),
        dest=f"{STACKS}/{slug}/compose.yaml",
        mode="644",
        _sudo=True,
    )
    if slug in DORMANT:
        # Dormant is the declaration; stopping is what makes it true, including
        # when something else started the stack since the last deploy.
        server.shell(
            name=f"Keep {slug} stopped (declared dormant)",
            commands=[
                f"cd {STACKS}/{slug} && docker compose stop",
            ],
            _sudo=True,
        )
        continue
    server.shell(
        name=f"Bring {slug} up from its stack file",
        commands=[
            f"cd {STACKS}/{slug} && docker compose up -d --remove-orphans",
        ],
        _sudo=True,
    )

server.shell(
    name="Report what is running",
    commands=[
        "docker ps --format '{{.Names}}\t{{.Status}}\t{{.Ports}}'",
    ],
    _sudo=True,
)
