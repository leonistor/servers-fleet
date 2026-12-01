"""Bring every stack in this repository up on the personal-stacks target.

One file for all of them, because a stack is not a deployment (D40): its definition
is `stacks/<slug>/compose.yaml`, the target keeps a copy at `/srv/tools/<slug>/`, and
the only thing this file does is put the reviewed file there and let Compose
converge on it. A new stack is a directory and a `surface.LAN_SERVICES` permit —
never a new deploy file.

What it writes: `compose.yaml` per stack, and nothing else. The stack's own state
is whatever the compose file mounts (`./data`, `./images`), created by Docker as
root on first run, and captured by the fleet paths `surface.FLEET_CAPTURES` names
for this target.

What it does not do: it never touches a bind mount, never removes a volume, never
runs `down`, and never prunes.

**A stack with a `DORMANT` file beside its compose file is kept but not started.** The
stack file is still placed on the target — the definition stays versioned and reviewable —
and the stack is stopped instead of started, so dormancy is a declaration rather than a
promise. This exists because the container's own `restart: unless-stopped` cannot express
"stopped on purpose": the stack's `docker compose up -d` in this file re-armed a stopped
stack the moment a deploy ran, and the nightly backup does the same thing whenever a
`quiesced` capture names it (the runner starts what it stopped). A dormant stack therefore
also changes its capture kind to `files` — see `surface.FLEET_CAPTURES`. A stack that is deleted from `stacks/` keeps running
until somebody brings it down on the target and removes its permit — stated in
`docs/runbooks/home.md` because an undeclared listener is what drift exists to
catch, and the permit is the declaration.

What it refuses: a host without Docker, a missing `/srv/tools`, and a stack
directory with no `compose.yaml` in it. The first two are `deploy/stacks_host.py`'s
job; the third is how a half-made stack gets caught before it reaches a target.

Scope guard: no secret is written, no target is named, and no image is built —
`docker compose up -d` pulls the pinned tag the compose file names.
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


def plan_summary() -> str:
    risk = surface.risk_of(host.name)
    slugs = stack_slugs()
    lines = [
        f"stacks plan for {host.name} (risk {risk})",
        f"  stacks         {', '.join(slugs) if slugs else 'none declared'}",
        f"  writes         {STACKS}/<slug>/compose.yaml per stack, mode 644",
        "  brings up      docker compose up -d --remove-orphans, per stack",
        (
            "  dormant        " + ", ".join(sorted(dormant_slugs())) + " (stopped, not started)"
            if dormant_slugs()
            else "  dormant        none"
        ),
        "  untouched      bind mounts, volumes, images, other stacks, other targets",
        "  refuses        no Docker, no /srv/tools, a stack directory with no compose file",
    ]
    return "\n".join(lines)


print(plan_summary())

# Both are `deploy/stacks_host.py`'s work; asserting here turns "the stack did not
# come up" into a sentence that says why.
server.shell(
    name="Refuse a host that is not a stacks host yet",
    commands=[
        f"""
if ! systemctl is-active --quiet docker.service; then
    echo "stacks preflight failed: docker.service is not active — run deploy/stacks_host.py" >&2
    exit 1
fi
if [ ! -d {STACKS} ]; then
    echo "stacks preflight failed: {STACKS} is absent — run deploy/stacks_host.py" >&2
    exit 1
fi
"""
    ],
    _sudo=True,
)

DORMANT = dormant_slugs()

for slug in stack_slugs():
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
