"""Install the fleet's second copy: an SSH-only git server on the scratch target.

What it installs: a system user `git` whose shell is `/usr/bin/git-shell`, the
home `/srv/git`, one bare repository that the operator pushes, a rendered mirror
scope, the mirror runner and its askpass helper, and `fleet-git-mirror.service`
on a daily `fleet-git-mirror.timer`.

What it does not do: add a listener, a route or a web UI. SSH is the transport,
on the port sshd already serves. It does not run the first mirror either — that
is a task, so a network failure is observed rather than hidden in an apply.

Scope guard: this file targets one host, the one `surface.GIT` names, and
refuses every other, because a second copy on the wrong target is not a copy. The
token is the only secret: `/etc/fleet-git/github.token`, `0400 root`, placed by
hand and read by the service through systemd's `LoadCredential`; the preflight
stops the run before any operation when it is absent or looser, and no operation
in this file writes it.

Runbook: `docs/runbooks/git-server.md`.
"""

import io
import json
import pathlib

from pyinfra import host
from pyinfra.operations import apt, files, server, systemd

import surface

CONFIG_DIR = "/etc/fleet-git"
SCOPE_FILE = CONFIG_DIR + "/scope.json"
# The mirror's record. It lives outside the config directory because it is state,
# not configuration: it changes every night, and the directory is what guards it —
# `0755` on the directory and `0644` on the file, because the writer is the service
# user and the reader is `observe.py` running as somebody else.
STATE_DIR = "/var/lib/fleet-git"
RUNNER = "/usr/local/bin/fleet-git-mirror"
ASKPASS = "/usr/local/bin/fleet-git-askpass"
UNITS_DIR = "/etc/systemd/system"
RUNBOOK = "docs/runbooks/git-server.md"

# The operator's public key. It is public by definition, so installing it is not
# a secret operation; a missing file is a plan failure with the reason, rather
# than a target nobody can push to.
OPERATOR_KEY = pathlib.Path.home() / ".ssh/id_ed25519.pub"

ASKPASS_TEXT = """#!/bin/sh
# Managed by deploy/git_server.py. Answers git's credential prompts from the
# systemd credential; the token never appears in a unit or an environment file.
case "$1" in
    *Username*) printf '%s\\n' 'x-access-token' ;;
    *) cat "${CREDENTIALS_DIRECTORY:?}/github.token" ;;
esac
"""


def _fail(reason: str) -> "SystemExit":
    return SystemExit(f"git-server: {reason}")


def scope_for(git=None) -> dict:
    """The mirror scope, with no secret in it: names, origins and private flags."""
    git = surface.GIT if git is None else git
    return {
        "target": git["target"],
        "user": git["user"],
        "home": git["home"],
        "repositories": [
            {
                "name": repository["name"],
                "origin": repository.get("origin"),
                "private": bool(repository.get("private")),
            }
            for repository in git["repositories"]
        ],
    }


def private_mirrors(git=None) -> list[dict]:
    git = surface.GIT if git is None else git
    return [repository for repository in git["repositories"] if repository.get("private")]


def local_repository(git=None) -> dict:
    git = surface.GIT if git is None else git
    return next(repository for repository in git["repositories"] if repository.get("origin") is None)


def plan_summary(target: str, git=None) -> str:
    git = surface.GIT if git is None else git
    mirrors = [repository for repository in git["repositories"] if repository.get("origin")]
    private = private_mirrors(git)
    return "\n".join([
        f"git server plan for {target} (risk {surface.risk_of(target)})",
        f"  creates        user {git['user']} (shell /usr/bin/git-shell), {git['home']}",
        f"  installs       {RUNNER}, {ASKPASS}, {SCOPE_FILE}",
        f"  initializes    {git['home']}/{local_repository(git)['name']}.git (bare, "
        f"HEAD -> {local_repository(git)['branch']})",
        f"  mirrors        {len(mirrors)} repositories ({len(private)} private) on a daily Persistent timer",
        f"  credential     {git['token']}, 0400 root; read through LoadCredential",
        "  listens        nothing new — SSH is the port sshd already serves",
        f"  untouched      other targets, the Caddyfile, the firewall, {git['home']} contents",
        f"  runbook        {RUNBOOK}",
    ])


if host.name != surface.GIT["target"]:
    raise _fail(
        f"{host.name} is not the declared git target {surface.GIT['target']!r}; "
        f"run with --limit {surface.GIT['target']}"
    )
if surface.risk_of(host.name) == "customer":
    raise _fail("the git server may not live on the customer target")
if not OPERATOR_KEY.is_file():
    raise _fail(
        f"{OPERATOR_KEY} is missing; the deploy installs the operator's public key "
        f"so the copy can be pushed. See {RUNBOOK}"
    )

print(plan_summary(host.name))

git = surface.GIT
home = git["home"]
user = git["user"]
local = local_repository()

# The token check is first: with a private mirror declared, a missing or looser
# file stops the run before a package, a user or a unit is touched.
if private_mirrors():
    server.shell(
        name="Verify the GitHub token is present and root-only",
        commands=[
            f"""
f={git['token']}
if [ ! -s "$f" ]; then
    echo "git-server: $f is missing or empty" >&2
    echo "git-server: place it by hand, never through pyinfra, with:" >&2
    echo "git-server:   install -d -m 0750 -o root -g {user} {CONFIG_DIR}" >&2
    echo "git-server:   install -m 0400 -o root -g root /path/to/github.token $f" >&2
    echo "git-server: instructions: {RUNBOOK}" >&2
    exit 1
fi
found=$(stat -c '%a %U' "$f")
if [ "$found" != "400 root" ]; then
    echo "git-server: $f must be mode 0400 owned by root, found $found" >&2
    echo "git-server: fix with: chown root:root $f && chmod 400 $f" >&2
    echo "git-server: instructions: {RUNBOOK}" >&2
    exit 1
fi
"""
        ],
        _sudo=True,
    )

apt.packages(
    name="Install git and the CA bundle",
    packages=["git", "ca-certificates"],
    _sudo=True,
)

server.group(
    name="Create the git group",
    group=user,
    system=True,
    _sudo=True,
)

server.user(
    name="Create the git system user with git-shell",
    user=user,
    group=user,
    system=True,
    shell="/usr/bin/git-shell",
    home=home,
    create_home=True,
    ensure_home=True,
    public_keys=[OPERATOR_KEY.read_text().strip()],
    _sudo=True,
)

files.directory(
    name="Restrict the home to the service user",
    path=home,
    user=user,
    group=user,
    mode="750",
    _sudo=True,
)

files.directory(
    name="Create the git-server configuration directory",
    path=CONFIG_DIR,
    user="root",
    group=user,
    mode="750",
    _sudo=True,
)

files.directory(
    name="Create the mirror's state directory",
    path=STATE_DIR,
    user=user,
    group=user,
    mode="755",
    _sudo=True,
)

files.put(
    name="Render the mirror scope",
    src=io.StringIO(json.dumps(scope_for(), indent=2, sort_keys=True) + "\n"),
    dest=SCOPE_FILE,
    mode="640",
    user="root",
    group=user,
    _sudo=True,
)

files.put(
    name="Install the mirror runner",
    src="deploy/scripts/git_mirror.py",
    dest=RUNNER,
    mode="755",
    _sudo=True,
)

files.put(
    name="Install the credential askpass helper",
    src=io.StringIO(ASKPASS_TEXT),
    dest=ASKPASS,
    mode="755",
    _sudo=True,
)

units = []


def _unit(name: str) -> None:
    units.append(
        files.template(
            name=f"Render {name}",
            src=f"deploy/templates/{name}.j2",
            dest=f"{UNITS_DIR}/{name}",
            mode="644",
            _sudo=True,
            git_user=user,
            git_home=home,
            token_path=git["token"],
            runner=RUNNER,
        )
    )


_unit("fleet-git-mirror.service")
_unit("fleet-git-mirror.timer")

systemd.daemon_reload(
    name="Reload systemd only when a unit changed",
    _sudo=True,
    _if=lambda: any(unit.did_change() for unit in units),
)

systemd.service(
    name="Enable and start fleet-git-mirror.timer",
    service="fleet-git-mirror.timer",
    running=True,
    enabled=True,
    _sudo=True,
)

server.shell(
    name="Initialize the bare repository when it is missing",
    commands=[
        f"install -d -m 0750 -o {user} -g {user} {home}",
        f"if [ ! -f {home}/{local['name']}.git/HEAD ]; then "
        f"git init --bare --initial-branch={local['branch']} --shared=group "
        f"{home}/{local['name']}.git; fi",
        f"git -c safe.directory={home}/{local['name']}.git -C {home}/{local['name']}.git "
        f"symbolic-ref HEAD refs/heads/{local['branch']}",
        f"chown -R {user}:{user} {home}/{local['name']}.git",
    ],
    _sudo=True,
)

server.shell(
    name="Verify the user, the bare repository, the scope and the timer",
    commands=[
        f"""
shell=$(getent passwd {user} | cut -d: -f7)
if [ "$shell" != "/usr/bin/git-shell" ]; then
    echo "git-server: {user} has shell $shell, not /usr/bin/git-shell" >&2
    exit 1
fi
if [ "$(git -c safe.directory={home}/{local['name']}.git -C {home}/{local['name']}.git rev-parse --is-bare-repository)" != "true" ]; then
    echo "git-server: {home}/{local['name']}.git is not a bare repository" >&2
    exit 1
fi
python3 -c "import json; json.load(open('{SCOPE_FILE}'))" || {{
    echo "git-server: {SCOPE_FILE} does not parse" >&2
    exit 1
}}
state=$(systemctl is-enabled fleet-git-mirror.timer)
if [ "$state" != "enabled" ]; then
    echo "git-server: fleet-git-mirror.timer is $state, not enabled" >&2
    exit 1
fi
"""
    ],
    _sudo=True,
)
