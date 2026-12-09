"""Read a project's `fleet.toml`: what that project knows about itself, and nothing else.

The split this module enforces is the whole point of onboarding. A project knows
how it builds, what it ships, how it starts and what it writes at run time. It
does not know which target it runs on, which hostname it answers, or how it is
supervised — those are declared in `surface.py` by the operator who owns the
fleet, and a manifest that reaches for one is refused rather than warned about,
because two declarations of one value is how a deploy starts a process on a port
the proxy does not forward to.

A manifest is a `fleet.toml` at the project root. The artifact directory in it is
resolved against the manifest's own directory, so reading never depends on the
working directory.
"""

from __future__ import annotations

import hashlib
import pathlib
import re
from dataclasses import dataclass, field

try:
    import tomllib
except ModuleNotFoundError:  # 3.10: onboarding runs on the workstation, not a target
    tomllib = None

MANIFEST_NAME = "fleet.toml"

# The tables a manifest may carry, and the keys each allows. An unknown table or
# key is a fault, not a shrug: a typo in `persists_state` would silently declare a
# project that keeps nothing.
TABLES = {
    "project": {"slug", "name", "description"},
    "build": {"command", "artifact", "members"},
    "run": {"command", "port", "env", "install", "persists_state", "data_paths",
            "note"},
    "runtime": {"node", "bun", "python"},
    "verify": {"path", "status"},
    "database": {"engine"},
}

# A key from this set is the fleet's to declare. `unit` and `exposure` are here for
# the same reason as `target`: they describe where the project runs, not what it is.
FLEET_KEYS = frozenset({
    "target", "host", "hosts", "route", "routes", "risk", "risk_class",
    "supervision", "exposure", "unit",
})

# The slug becomes a deployment name, a route's `deployment`, a unit's stem and a
# directory under `declarations/`. Anything outside this alphabet is a rename away
# and not something to guess at.
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")

DATABASE_ENGINES = frozenset({"sqlite", "postgres"})

# The variables the generated unit can render from the declaration: the loopback
# address and port the route already declares, and the one flag every Node target
# needs in production. Any other name needs a file on the target, and a file is
# declared by hand in `surface.ENV_FILES` — the generator refuses rather than write
# a unit that starts with an empty variable and no error.
UNIT_ENV = frozenset({"HOST", "PORT", "NODE_ENV"})

# Where a `process` deployment keeps its releases. The manifest says whether the
# project persists state; this module names the tree, because it is a fleet
# convention and a project that carried it would be declaring a path on a target it
# has never seen.
RELEASE_ROOT = "/srv/{slug}/releases"


class ManifestError(Exception):
    """The manifest cannot be read without guessing."""


@dataclass(frozen=True)
class Manifest:
    """One project's declaration of itself, already validated."""

    slug: str
    name: str
    description: str
    build_command: str
    artifact: pathlib.Path
    members: tuple[str, ...]
    run_command: str | None
    port: int | None
    install: str | None = None
    env: tuple[str, ...] = ()
    persists_state: bool = False
    data_paths: tuple[str, ...] = ()
    runtime: dict[str, str] = field(default_factory=dict)
    verify_path: str = "/"
    verify_status: int = 200
    database: str | None = None
    data_note: str | None = None

    @property
    def shape(self) -> str:
        """`process` when the project starts something, `static` when it ships files."""
        return "process" if self.run_command else "static"

    @property
    def release_root(self) -> str | None:
        """The tree a process deployment releases into, or None for a static site."""
        return RELEASE_ROOT.format(slug=self.slug) if self.shape == "process" else None

    @property
    def data_paths_all(self) -> tuple[str, ...]:
        """Every path this deployment keeps state in: its release tree first."""
        root = self.release_root
        declared = root is not None and self.persists_state
        return ((root,) if declared else ()) + self.data_paths


def digest(path: pathlib.Path) -> str:
    """The manifest's own bytes, so a generated declaration can name its source."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _refuse_fleet_keys(document: dict, where: str = "") -> None:
    for key, value in document.items():
        if key in FLEET_KEYS:
            raise ManifestError(
                f"{where}{key} belongs to the fleet, not the project: declare a "
                f"target, hostname, route, risk class or supervision in surface.py"
            )
        if isinstance(value, dict):
            _refuse_fleet_keys(value, f"{where}{key}.")


def _check_keys(document: dict) -> None:
    unknown = set(document) - set(TABLES) - FLEET_KEYS
    if unknown:
        raise ManifestError(f"unknown table(s): {sorted(unknown)}")
    for table, allowed in TABLES.items():
        entry = document.get(table)
        if entry is None:
            continue
        if not isinstance(entry, dict):
            raise ManifestError(f"{table} must be a table")
        extra = set(entry) - allowed - FLEET_KEYS
        if extra:
            raise ManifestError(f"{table} has unknown key(s): {sorted(extra)}")
        _refuse_fleet_keys(entry, f"{table}.")


def _string(table: dict, key: str, where: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{where}{key} must be a non-empty string")
    return value.strip()


def _optional_string(table: dict, key: str, where: str) -> str | None:
    value = table.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{where}{key} must be a non-empty string")
    return value.strip()


def read(path: pathlib.Path | str) -> Manifest:
    """Parse and validate a manifest, resolving the artifact against its directory."""
    if tomllib is None:  # pragma: no cover - exercised only below 3.11
        raise ManifestError("reading a manifest needs Python 3.11 or newer (tomllib)")
    path = pathlib.Path(path)
    if not path.is_file():
        raise ManifestError(f"no manifest at {path}")
    try:
        document = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as error:
        raise ManifestError(f"{path} is not valid TOML: {error}") from error

    _refuse_fleet_keys(document)
    _check_keys(document)

    project = document.get("project", {})
    build = document.get("build")
    if not isinstance(build, dict) or not build:
        raise ManifestError("build is required: a command and an artifact")

    slug = _string(project, "slug", "project.")
    if not SLUG.match(slug):
        raise ManifestError(
            f"project.slug {slug!r} must be lower-case letters, digits and hyphens"
        )
    name = _optional_string(project, "name", "project.") or slug
    # The project's one-line answer to "what is this for": rendered as the
    # deployment's purpose, and required because a generated entry without one
    # would fail `surface.py --validate` after it was already written.
    description = _string(project, "description", "project.")

    build_command = _string(build, "command", "build.")
    artifact_name = _string(build, "artifact", "build.")
    raw_members = build.get("members", [artifact_name])
    if not isinstance(raw_members, list) or not all(
        isinstance(item, str) and item for item in raw_members
    ):
        raise ManifestError("build.members must be a list of paths inside the build")
    if artifact_name not in raw_members:
        raise ManifestError(
            f"build.members must include the artifact {artifact_name!r} itself"
        )
    artifact = (path.parent / artifact_name).resolve()
    if not artifact.is_dir():
        raise ManifestError(
            f"build.artifact {artifact_name!r} does not exist under {path.parent}"
        )
    if path.parent.resolve() not in [artifact, *artifact.parents]:
        raise ManifestError(f"build.artifact {artifact_name!r} leaves the project")

    run = document.get("run")
    run_command = port = install = data_note = None
    env: tuple[str, ...] = ()
    persists_state = False
    data_paths: tuple[str, ...] = ()
    if run is not None:
        run_command = _string(run, "command", "run.")
        port = run.get("port")
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ManifestError("run.port must be a port number when run.command is set")
        install = _optional_string(run, "install", "run.")
        data_note = _optional_string(run, "note", "run.")
        raw_env = run.get("env", [])
        if not isinstance(raw_env, list) or not all(
            isinstance(item, str) and item for item in raw_env
        ):
            raise ManifestError("run.env must be a list of variable names")
        unknown_env = set(raw_env) - UNIT_ENV
        if unknown_env:
            raise ManifestError(
                f"run.env names {sorted(unknown_env)}, which the generated unit cannot "
                f"render; only {sorted(UNIT_ENV)} are filled from the declaration. A "
                f"variable with a value needs an env file, declared in surface.ENV_FILES"
            )
        env = tuple(raw_env)
        persists_state = run.get("persists_state", False)
        if not isinstance(persists_state, bool):
            raise ManifestError("run.persists_state must be true or false")
        raw_paths = run.get("data_paths", [])
        if not isinstance(raw_paths, list) or not all(
            isinstance(item, str) and item for item in raw_paths
        ):
            raise ManifestError("run.data_paths must be a list of paths")
        for candidate in raw_paths:
            if not candidate.startswith("/") or not candidate.startswith("/srv/"):
                raise ManifestError(
                    f"run.data_paths entry {candidate!r} must be an absolute path "
                    f"under /srv, where deployments keep state"
                )
        data_paths = tuple(raw_paths)

    runtime_table = document.get("runtime", {})
    runtime: dict[str, str] = {}
    for key in ("node", "bun", "python"):
        value = _optional_string(runtime_table, key, "runtime.")
        if value:
            runtime[key] = value

    verify = document.get("verify", {})
    verify_path = _optional_string(verify, "path", "verify.") or "/"
    if not verify_path.startswith("/"):
        raise ManifestError("verify.path must start with /")
    verify_status = verify.get("status", 200)
    if not isinstance(verify_status, int) or not 100 <= verify_status <= 599:
        raise ManifestError("verify.status must be an HTTP status code")

    database = document.get("database")
    engine = None
    if database is not None:
        engine = _string(database, "engine", "database.")
        if engine not in DATABASE_ENGINES:
            raise ManifestError(
                f"database.engine {engine!r} is not one of {sorted(DATABASE_ENGINES)}"
            )

    return Manifest(
        slug=slug,
        name=name,
        build_command=build_command,
        artifact=artifact,
        members=tuple(raw_members),
        run_command=run_command,
        port=port,
        install=install,
        env=env,
        persists_state=persists_state,
        data_paths=data_paths,
        runtime=runtime,
        verify_path=verify_path,
        verify_status=verify_status,
        database=engine,
        description=description,
        data_note=data_note,
    )


def starter(slug: str, name: str) -> str:
    """A commented manifest with nothing guessed: every value is the project's to state."""
    return f'''# fleet.toml — what this project knows about itself.
#
# The fleet declares the rest: which target it runs on, which hostname it answers
# and how it is supervised belong to the `targets` repository, in `surface.py`.
# A target, host, route or risk key here is refused, not ignored.

[project]
slug = "{slug}"              # the deployment name it will be declared under
name = "{name}"
description = "what this project is for, in one line"   # becomes the app's purpose

[build]
command = "bun run ci"       # must exit 0 before anything leaves this target
artifact = "dist"            # the directory that ships

# Uncomment for a site that runs a process. Without it, the deployment is `static`.
# [run]
# command = "node dist/server/entry.mjs"
# port = 4321
# env = ["HOST", "PORT", "NODE_ENV"]
# persists_state = true      # the release tree is the only copy of what shipped
# data_paths = []            # absolute paths under /srv this deployment writes

# [runtime]
# node = "24.18.0"           # pinned into /opt/node on the target
# bun = "1.4.4"              # deploy-time only, never started by the unit

[verify]
path = "/"                   # the one path a deploy asserts after install
status = 200
'''