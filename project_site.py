"""Derive one onboarded project's deployment from the declaration, for the deploy file.

Generic where `proposal_site.py` is specific: that module hand-codes one site's route,
port, pins and release members; this one reads the project's facts out of
`declarations/<slug>.py` (merged into `surface.PROJECTS`) and the route out of
`surface.ROUTES`, so a scaffolded deploy file is the same file for every project.

Three rules it enforces, each with a failure behind it:

- **The route is looked up by deployment, never by a hostname written in a deploy.**
  Two copies of a host and a port is how a deploy starts a process on one port while
  the proxy forwards to another, and the result is a 502 with no error on either side.
- **The artifact root is not guessed.** It comes from `FLEET_ARTIFACT`, because the
  build lives in whatever checkout the operator used; a default path in this module
  would be a second, stale copy of one target's layout.
- **A release is identified by a content digest.** Re-applying an unchanged build
  computes the same id, finds the release already there, and changes nothing.
"""

from __future__ import annotations

import hashlib
import os
import pathlib

import surface

# The one target-specific value a deployment needs: where the build is.
ARTIFACT_ENV = "FLEET_ARTIFACT"

# Every onboarded deployment renders one shared unit template: the values are the
# declaration's, and the template is the same file for all of them. The path is
# relative to the repository root, which is where pyinfra runs: `files.template`
# resolves `src` against the working directory, not the deploy file's directory.
UNIT_TEMPLATE = "deploy/templates/project-site.service.j2"

# Where the fleet's pinned runtimes live. Neither systemd's default PATH nor the one
# `runuser` inherits from root carries /opt/node or /opt/bun, so a manifest command
# that says bare `node` (or `bun install`) resolves only when this is the unit's PATH
# and the environment of the deploy-time install. One copy of the path: both use it.
RUNTIME_PATH = (
    "/opt/node/bin:/opt/bun/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
)

# The variables whose value the fleet knows rather than the target. A Node deployment
# on a public name runs production, so its one flag is rendered as a value instead of
# passed through as an empty string — an empty NODE_ENV is not "absent" to Node.
LITERAL_ENV = {"NODE_ENV": "production"}


class ProjectSiteError(Exception):
    """The deploy cannot proceed without guessing: a missing fact or build."""


def _facts(slug: str) -> dict:
    try:
        return surface.PROJECTS[slug]
    except KeyError:
        raise ProjectSiteError(
            f"no generated project declaration for {slug!r}; onboard it with "
            f"`python3 onboard.py plan <project> --target <target> --host <host>`"
        ) from None


def project(slug: str) -> dict:
    """The project's own facts: shape, run command, data, verify, build."""
    return _facts(slug)


def route(slug: str) -> dict:
    """The one route that names this deployment."""
    matches = [entry for entry in surface.ROUTES if entry["deployment"] == slug]
    if not matches:
        raise ProjectSiteError(f"the declaration has no route for deployment {slug!r}")
    if len(matches) > 1:
        raise ProjectSiteError(
            f"deployment {slug!r} answers {len(matches)} routes; this deploy supports one"
        )
    return matches[0]


def target(slug: str) -> str:
    return route(slug)["target"]


def host(slug: str) -> str:
    return route(slug)["host"]


def port(slug: str) -> int:
    """The loopback port the route forwards to, refused when the route is not a port."""
    upstream = route(slug)["upstream"]
    if upstream["kind"] != "port":
        raise ProjectSiteError(
            f"route {host(slug)!r} has a {upstream['kind']!r} upstream, not a port; "
            f"a process deployment needs `port`"
        )
    return int(upstream["value"])


def artifact_members(slug: str) -> tuple[str, ...]:
    """Every member the build must contain, as paths relative to its root."""
    return tuple(_facts(slug)["artifact_members"])


def install_command(slug: str) -> str | None:
    """The command that makes the release runnable on the target, or None.

    A bundled build needs none; a target that imports its dependencies needs the
    project's own production install, run inside the release as the service user.
    """
    return _facts(slug).get("install")


def runtime(slug: str) -> dict[str, str]:
    """The runtime versions the manifest pins, as `{"node": "24.18.0", ...}`.

    The fleet installs these under /opt with the first process deployment, not per
    project, so a deployment checks the target against this pin instead of installing
    a second copy of an interpreter it shares.
    """
    return dict(_facts(slug).get("runtime") or {})


def runtime_check(slug: str) -> str:
    """A shell script that fails unless /opt carries every version the manifest pins.

    Run before the first operation that changes the target: a drifted interpreter is
    the failure the unit's bare `node` cannot report, because the unit starts and then
    exits instead of refusing.
    """
    pairs = " ".join(f"{name}:{version}" for name, version in runtime(slug).items())
    return f"""
set -eu
for pair in {pairs}; do
    name=${{pair%%:*}}
    want=${{pair#*:}}
    got=$(/opt/"$name"/bin/"$name" --version | sed 's/^v//')
    if [ "$got" != "$want" ]; then
        echo "{slug}: /opt/$name carries $got, the manifest pins $want" >&2
        exit 1
    fi
done
echo "{slug}: /opt carries the pinned runtimes ({pairs})"
"""


def root(slug: str) -> str:
    return f"/srv/{slug}"


def releases(slug: str) -> str:
    return root(slug) + "/releases"


def current(slug: str) -> str:
    return root(slug) + "/current"


def data_paths(slug: str) -> tuple[str, ...]:
    """State paths this deployment writes, without its release tree.

    `persists_state` puts the release root in `data_paths_all`; the unit must keep
    that read-only, so only the paths declared beside it are writable.
    """
    facts = _facts(slug)
    release = {root(slug), releases(slug)} if facts["shape"] == "process" else set()
    return tuple(path for path in facts.get("data_paths", ()) if path not in release)


def unit_template() -> str:
    """The unit template a deploy renders, relative to the deploy file's directory."""
    return UNIT_TEMPLATE


def unit_name(slug: str) -> str:
    return f"{slug}-site.service"


def unit_path(slug: str) -> str:
    return f"/etc/systemd/system/{unit_name(slug)}"


def service_user(slug: str) -> str:
    """The system account the unit runs as; its name is the deployment's."""
    return slug


def artifact_root(slug: str, path: str | pathlib.Path | None = None) -> pathlib.Path:
    """The built artifact, from `FLEET_ARTIFACT`, refusing a build that did not run."""
    raw = path or os.environ.get(ARTIFACT_ENV)
    if not raw:
        raise ProjectSiteError(
            f"{ARTIFACT_ENV} is not set: point it at the directory holding the build "
            f"(`build.artifact` in the project's fleet.toml) before applying"
        )
    root_path = pathlib.Path(raw).expanduser()
    facts = _facts(slug)
    for relative in facts["artifact_members"]:
        if not (root_path / relative).exists():
            raise ProjectSiteError(
                f"the build is missing {root_path / relative} — run "
                f"`{facts['build_command']}` in the project, or point "
                f"{ARTIFACT_ENV} at a directory that has one"
            )
    return root_path


def _members(root_path: pathlib.Path, members: tuple[str, ...]) -> list[pathlib.Path]:
    """Every release member, as files, in a stable order."""
    files: list[pathlib.Path] = []
    for member in members:
        candidate = root_path / member
        if candidate.is_dir():
            files.extend(entry for entry in candidate.rglob("*") if entry.is_file())
        elif candidate.is_file():
            files.append(candidate)
    return sorted(files, key=lambda entry: entry.relative_to(root_path).as_posix())


def release_id(slug: str, artifact=None) -> str:
    """A stable id for one build: first 12 hex of a digest over path, size and bytes."""
    root_path = artifact_root(slug, artifact)
    members = tuple(_facts(slug)["artifact_members"])
    digest = hashlib.sha256()
    for path in _members(root_path, members):
        relative = path.relative_to(root_path).as_posix()
        digest.update(f"{relative}\0{path.stat().st_size}\0".encode("utf-8"))
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    return digest.hexdigest()[:12]


def release_path(slug: str, identifier: str) -> str:
    return f"{releases(slug)}/{identifier}"


def document_root(slug: str) -> str:
    """A static deployment's document root: the `file` upstream of its own route."""
    upstream = route(slug)["upstream"]
    if upstream["kind"] != "file":
        raise ProjectSiteError(
            f"route {host(slug)!r} has a {upstream['kind']!r} upstream, not a file; "
            f"a static deployment needs `file`"
        )
    return str(upstream["value"])


def unit_variables(slug: str) -> dict:
    """The values the unit template renders.

    Names are prefixed because pyinfra passes template variables as keyword
    arguments beside `user=`/`group=`/`mode=`: a bare `user` here would be read as
    the owner of the uploaded file and never reach the template.
    """
    facts = _facts(slug)
    if facts["shape"] != "process":
        raise ProjectSiteError(f"{slug!r} is a static deployment and has no unit")
    lines = [f"Environment=HOST=127.0.0.1 PORT={port(slug)}"]
    extra = [name for name in facts["env"] if name not in {"HOST", "PORT"}]
    if extra:
        lines.append(
            "Environment="
            + " ".join(
                f"{name}={LITERAL_ENV[name]}"
                if name in LITERAL_ENV
                else f"{name}=${{{name}}}"
                for name in extra
            )
        )
    return {
        "service_description": f"{slug} — {facts['name']} (loopback :{port(slug)})",
        "service_user": service_user(slug),
        "service_group": service_user(slug),
        "service_working_directory": current(slug),
        "service_exec_start": facts["run_command"],
        "service_environment": "\n".join(lines),
        "service_path": RUNTIME_PATH,
        "service_port": port(slug),
        "service_root": root(slug),
        "service_releases": releases(slug),
        "service_current": current(slug),
        "service_write_paths": " ".join(data_paths(slug)),
        "site_host": "127.0.0.1",
        "site_port": port(slug),
    }