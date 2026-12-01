"""Install Docker Engine and Compose on a personal-stacks target.

Why this file exists: D20 keeps Docker where it was already installed — the
customer target and `apps`. The personal-stacks host is the first target where
Docker is *installed* rather than inherited, so D39 amends that decision for this
target and this file is where the amendment is executed. It is deliberately not a
general "install docker on anything" verb.

What it installs: the distribution's conflicting container packages are dropped,
Docker's own apt repository is added as a deb822 `.sources` file signed by
`/etc/apt/keyrings/docker.asc`, then `docker-ce`, `docker-ce-cli`,
`containerd.io`, `docker-buildx-plugin` and `docker-compose-plugin` — the five
packages Docker's Debian 13 recipe names, and nothing from Debian's `docker.io`,
which the packages conflict with.

What it configures: `/etc/docker/daemon.json` with the `local` logging driver, so
containers rotate their own logs (the default `json-file` driver never does, and
one chatty app on a 225 GB root fills it), and `data-root: /srv/data/docker` on the target's
data disk — with a preflight that refuses to run unless `/srv/data/docker` is a mounted
filesystem, because a missing mount is a directory docker creates on the root
filesystem and reports nothing about.

What it creates: `/srv/tools`, where a stack's compose file and its bind mounts
live (D40). A stack's own directory is created by the stack's change, not here.

What it verifies: `docker.service` and `containerd.service` active, the daemon
answering `docker version --format '{{.Server.Version}}'`, the logging driver read
back through `docker info`, and the daemon's own root directory — the last one is
what proves the data disk took, rather than a directory on `/`. A daemon that starts
but refuses connections fails the run rather than leaving a target that only looks ready.

What it does not do: no firewall (D37 — this is a `provider: local` target), no
`docker` group membership for `operator` (the group is the root-equivalent escalation
path; `sudo` is already NOPASSWD), no rootless extras, no published port, no
container, no `iptables: false` (packet filter rules are the daemon's own
plumbing, not a host firewall), and nothing on the target's data disk — that disk is
operator-owned, and a deploy that formats or mounts a filesystem is one typo away
from destroying what is on it.

Scope guard: nothing here writes a secret, names a target, or reads a fact whose
own operations could invalidate it.
"""

import io

from pyinfra import host
from pyinfra.operations import apt, files, server, systemd

import surface

KEYRING = "/etc/apt/keyrings/docker.asc"
SOURCES = "/etc/apt/sources.list.d/docker.sources"
DAEMON_JSON = "/etc/docker/daemon.json"
# The one path that keeps the old word on purpose (D-2): it is the target's own
# directory, not this repository's vocabulary, and moving it is a deploy of its own. The
# contract that still names it follows in its own change.
STACKS = "/srv/tools"

# Debian 13 ships `docker.io`, `docker-cli` and `containerd`; every Docker CE
# package conflicts with at least one of them, and `containerd.io` bundles the
# runtime rather than sitting beside it. Purging first is the documented order,
# and a no-op on a target that never had them.
CONFLICTING_PACKAGES = [
    "docker.io",
    "docker-cli",
    "docker-compose",
    "docker-doc",
    "docker-buildx",
    "podman-docker",
    "containerd",
    "runc",
]

# deb822, which is Debian 13's default sources format and what Docker now
# documents. Literal `trixie` and `amd64` rather than shell substitutions: this is
# a fleet declaration, and the codename should be reviewable in the diff.
SOURCES_BODY = """Types: deb
URIs: https://download.docker.com/linux/debian
Suites: trixie
Components: stable
Architectures: amd64
Signed-By: /etc/apt/keyrings/docker.asc
"""

# `local` rotates by default (20 MB x 5 per container); `max-*` are restated so
# the file says what it means rather than inheriting a driver default. `data-root`
# sits on the target's data disk, mounted at /srv before this file runs — images,
# containers and named volumes are what fills a disk, and the 225 GB root is not
# the place for them. The guard below refuses to start the daemon on a data root
# that is not a mount, because that failure mode is silent: docker would happily
# create /srv/data/docker on the root filesystem and look healthy.
DAEMON_BODY = """{
  "log-driver": "local",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  },
  "data-root": "/srv/data/docker"
}
"""

DATA_ROOT = "/srv/data/docker"


def plan_summary() -> str:
    risk = surface.risk_of(host.name)
    return (
        f"stacks host plan for {host.name} (risk {risk})\n"
        f"  drops          {', '.join(CONFLICTING_PACKAGES)}\n"
        "  adds           Docker's apt repository (deb822, trixie, amd64)\n"
        "  installs       docker-ce, docker-ce-cli, containerd.io, docker-buildx-plugin,\n"
        "                 docker-compose-plugin\n"
        f"  configures     {DAEMON_JSON} with the local logging driver and\n"
        f"                 data-root {DATA_ROOT}\n"
        f"  creates        {STACKS} (no stack, no container, no published port)\n"
        "  requires       the data disk mounted at /srv/data, asserted before anything is written\n"
        "  untouched      /etc/fstab, the disk and its filesystem, ufw, the docker group,\n"
        "                 secrets, any other target\n"
        "  verifies       docker.service and containerd.service active, the daemon\n"
        "                 answering, and the logging driver read back"
    )


print(plan_summary())

# The data root must be a filesystem of its own before the daemon is pointed at
# it: a missing mount is not an error docker reports, it is a directory it creates
# on the root filesystem. This is an assertion about the host, deliberately before
# any operation that writes daemon.json.
server.shell(
    name="Refuse a data root that is not a mounted filesystem",
    commands=[
        f"""
if ! findmnt --target {DATA_ROOT} >/dev/null 2>&1; then
    echo "stacks host preflight failed: {DATA_ROOT} is not a mountpoint." >&2
    echo "The data disk is operator property: mount it first — see" >&2
    echo "docs/runbooks/home.md (§ The data disk)." >&2
    exit 1
fi
"""
    ],
    _sudo=True,
)

apt.packages(
    name="Drop the distribution's conflicting container packages",
    packages=CONFLICTING_PACKAGES,
    present=False,
    _sudo=True,
)

apt.packages(
    name="Install what the Docker repository needs and nothing the target already has",
    packages=["ca-certificates", "curl"],
    _sudo=True,
)

files.directory(
    name="Create the apt keyring directory",
    path="/etc/apt/keyrings",
    mode="755",
    _sudo=True,
)

files.download(
    name="Fetch Docker's signing key",
    src="https://download.docker.com/linux/debian/gpg",
    dest=KEYRING,
    mode="644",
    _sudo=True,
)

files.put(
    name="Point apt at Docker's repository",
    src=io.StringIO(SOURCES_BODY),
    dest=SOURCES,
    mode="644",
    _sudo=True,
)

apt.update(
    name="Refresh the apt cache after adding the repository",
    cache_time=3600,
    _sudo=True,
)

apt.packages(
    name="Install Docker Engine, the CLI, containerd and the Compose plugin",
    packages=[
        "docker-ce",
        "docker-ce-cli",
        "containerd.io",
        "docker-buildx-plugin",
        "docker-compose-plugin",
    ],
    _sudo=True,
)

daemon_file = files.put(
    name="Set the container logging driver",
    src=io.StringIO(DAEMON_BODY),
    dest=DAEMON_JSON,
    mode="644",
    _sudo=True,
)

# `docker.socket` is socket-activated, so the service is enabled and started
# unconditionally (a package install may leave it stopped) and restarted only
# when daemon.json changed.
systemd.service(
    name="Enable and start Docker",
    service="docker",
    running=True,
    enabled=True,
    _sudo=True,
)

systemd.service(
    name="Restart Docker only when its configuration changed",
    service="docker",
    restarted=True,
    _sudo=True,
    _if=lambda: daemon_file.did_change(),
)

files.directory(
    name="Create the stacks directory",
    path=STACKS,
    mode="755",
    _sudo=True,
)

# A daemon that starts but cannot be reached is the failure this asserts away:
# `docker version` prints the target version only when the socket answers. The
# command runs as root through `_sudo`, so it needs no `sudo` of its own.
server.shell(
    name="Verify the daemon answers and the logging driver is the declared one",
    commands=[
        """
for unit in docker.service containerd.service; do
    if ! systemctl is-active --quiet "$unit"; then
        echo "stacks host verification failed: $unit is not active" >&2
        exit 1
    fi
done
version=$(docker version --format '{{.Server.Version}}' 2>/dev/null)
if [ -z "$version" ]; then
    echo "stacks host verification failed: the daemon did not answer" >&2
    exit 1
fi
driver=$(docker info --format '{{.LoggingDriver}}' 2>/dev/null)
if [ "$driver" != "local" ]; then
    echo "stacks host verification failed: logging driver is '$driver', not 'local'" >&2
    exit 1
fi
root=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)
if [ "$root" != "/srv/data/docker" ]; then
    echo "stacks host verification failed: data root is '$root', not '/srv/data/docker'" >&2
    exit 1
fi
printf '\\033[1mdocker verified: target %s, driver %s, root %s\\033[0m\\n' "$version" "$driver" "$root"
"""
    ],
    _sudo=True,
)
