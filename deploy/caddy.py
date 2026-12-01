"""Install Caddy from Cloudsmith and render the target's Caddyfile.

The Caddyfile comes from `surface.ROUTES` through `caddyfile.render()`: every
route the surface declares for this target becomes one site block per
(deployment, upstream) group, so the inventory — not a hand-written file — decides
what is public and where it points. A target with no declared routes renders the
global block alone.

The guard that used to refuse targets with declared routes is gone: it existed
because the render was narrower than the live file on the reminder-app stack — an SPA
fallback, compression, a cache header and a `basic_auth` whose hash is a credential
— and `retire-shelter` deleted those sites. What remains is an upstream and
nothing else, so the render is what the target should serve. The proof procedure
and the measurement that justified the removal are in `docs/caddyfile-rendering.md`.
"""

import io

from pyinfra import host
from pyinfra.operations import apt, files, server, systemd

import caddyfile

KEYRING = "/usr/share/keyrings/caddy-stable-archive-keyring.gpg"
SOURCES = "/etc/apt/sources.list.d/caddy-stable.list"
CADDYFILE = "/etc/caddy/Caddyfile"

# `apt.key` shells out to `gpg` to dearmor the signing key, and a fresh Debian 13
# image ships neither `gnupg` nor `curl`. A running fleet target has had both for
# months, so this went unnoticed until the M8 drill applied this file to a guest
# and got `sh: 1: gpg: not found` (2026-11-10). A deploy file carries its own
# prerequisites rather than trusting the target's age.
apt.packages(
    name="Install the tools the signing-key step needs",
    packages=["gnupg", "curl", "ca-certificates"],
    _sudo=True,
)

apt.key(
    name="Add the Caddy signing key",
    src="https://dl.cloudsmith.io/public/caddy/stable/gpg.key",
    dest=KEYRING,
    _sudo=True,
)

files.template(
    name="Point apt at the Cloudsmith Caddy repository",
    src="deploy/templates/caddy-stable.list.j2",
    dest=SOURCES,
    mode="644",
    keyring=KEYRING,
    _sudo=True,
)

apt.update(name="Refresh the apt cache", cache_time=3600, _sudo=True)

apt.packages(
    name="Install Caddy",
    packages=["caddy"],
    _sudo=True,
)

caddyfile_file = files.put(
    name="Render the Caddyfile from the declared routes",
    src=io.StringIO(caddyfile.render(host.name)),
    dest=CADDYFILE,
    mode="644",
    _sudo=True,
)

server.shell(
    name="Validate the rendered Caddyfile before it can take effect",
    commands=["caddy validate --config " + CADDYFILE],
    _sudo=True,
)

systemd.service(
    name="Reload Caddy only when the Caddyfile changed",
    service="caddy",
    restarted=True,
    enabled=True,
    _sudo=True,
    _if=lambda: caddyfile_file.did_change(),
)
