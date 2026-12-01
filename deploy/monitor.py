"""Install the fleet prober (gatus) on the one target the declaration routes to it.

Only one instance exists, by design: two probers would double every alarm and
split the push state, so this file refuses any other target at parse time and
names the target it wants. The target is not written here — it is read from the
declaration (`surface.ROUTES`), as the same routes `monitor_config.render()` turns
into endpoints, so replacing the target is a `surface.py` edit rather than two files.

The artifact is built from the pinned tag on the Mac, because `dev` is not a build
host (D16) and v5.38.0 ships no release assets:

    git clone --branch v5.38.0 --depth 1 https://github.com/TwiN/gatus /tmp/gatus-src
    cd /tmp/gatus-src
    CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \\
        go build -trimpath -ldflags "-s -w" -o <repo>/artifacts/gatus-amd64 .

The result is a static `ELF 64-bit LSB executable, x86-64`:

    size    35848352 bytes
    sha256  6a7013082f399b339bbc167d0962b254b2ccc5288e883599e9c9c1fef4848fe9

Both are asserted **locally before any operation**; a wrong binary must never
reach a target. The upload is verified again on the target with `sha256sum`, inside a
command that fails the deploy on a mismatch.

What it installs: a `gatus` system account with no shell and no home, the
root-owned binary, `/etc/gatus/config.yaml` rendered from `monitor_config.render()`
(0640 root:gatus), `/var/lib/gatus` for the sqlite store, and `gatus.service`.

What it does not do: write a secret. `/etc/gatus/alerts.env` and
`/etc/gatus/tokens.env` are placed by the operator, mode `0400 root:root`; the
verification below stops the run before any other operation when either is
missing, empty or readable by anyone else, and prints the `install` line to run.
The runbook is `docs/runbooks/monitoring-keys.md`.

Run with `--limit <the prober's target>`: the target guard is a parse-time
refusal, so a fleet-wide invocation stops on the first other host rather than
quietly skipping it.

Order: run `deploy/caddy.py` after this file. The prober binds loopback, so the
paths the watchdog and the pushers use (`/health`, `/api/v1/endpoints/statuses`,
`/api/v1/endpoints/*/external`) only exist once the render with `paths` is applied.
"""

import hashlib
import io
import pathlib

from pyinfra import host
from pyinfra.operations import files, server, systemd

import monitor_config
import surface

ARTIFACT = pathlib.Path("artifacts/gatus-amd64")
SIZE = 35848352
SHA256 = "6a7013082f399b339bbc167d0962b254b2ccc5288e883599e9c9c1fef4848fe9"

BINARY = "/usr/local/bin/gatus"
CONFIG_DIR = "/etc/gatus"
CONFIG_FILE = CONFIG_DIR + "/config.yaml"
STATE_DIR = "/var/lib/gatus"
ALERTS_ENV = CONFIG_DIR + "/alerts.env"
TOKENS_ENV = CONFIG_DIR + "/tokens.env"
UNIT_FILE = "/etc/systemd/system/gatus.service"

RUNBOOK = "docs/runbooks/monitoring-keys.md"
HEALTH_URL = f"http://{monitor_config.WEB_ADDRESS}:{monitor_config.WEB_PORT}/health"


def _prober_target(routes=None) -> str:
    """The one target the declaration routes to the prober's loopback port.

    Not a constant: two identical strings in two files is how a deploy converges
    on a target the inventory no longer names. The prober is the target whose route
    carries a `paths` handle pointing at `monitor_config.WEB_PORT`, which is the
    same value `monitor_config.render()` writes as `web.port`.
    """
    routes = surface.ROUTES if routes is None else routes
    targets = {
        route["target"]
        for route in routes
        for handle in route.get("paths", [])
        if handle.get("upstream", {}).get("kind") == "port"
        and handle.get("upstream", {}).get("value") == monitor_config.WEB_PORT
    }
    if len(targets) != 1:
        raise SystemExit(
            "the declaration must route exactly one target to the prober's loopback "
            f"port {monitor_config.WEB_PORT}; it names {sorted(targets) or 'none'}"
        )
    return targets.pop()


PROBER = _prober_target()

# Refused at parse time, before a single operation is built. A second prober is
# not a redundancy win: it doubles every alarm and the two split the push state.
if host.name != PROBER:
    raise SystemExit(
        f"the prober installs only on {PROBER}, the target the declaration routes to "
        f"it (this run is on {host.name}): the prober is a single instance by design, "
        "and two would double every alarm and split the push state"
    )


def _fingerprint(path: pathlib.Path):
    """(size, sha256) of a local file, streamed so a 35 MB binary is not held twice."""
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


# The local assertion, before any operation. A build that drifted fails here and
# never reaches an upload, rather than being corrected on the target.
if not ARTIFACT.is_file():
    raise SystemExit(
        f"the gatus artifact is missing: {ARTIFACT} — build it from tag v5.38.0 "
        "(recipe in this file's docstring) before deploying"
    )
_size, _digest = _fingerprint(ARTIFACT)
if _size != SIZE or _digest != SHA256:
    raise SystemExit(
        f"the gatus artifact does not match the pin: expected {SIZE} bytes / {SHA256}, "
        f"found {_size} bytes / {_digest} — a wrong binary must never reach a target"
    )
print(f"monitor: {ARTIFACT} matches the pin ({_size} bytes, sha256 {_digest})")

# The credential check comes first: if the operator has not placed both env files,
# this stops before a user, a package, a file or a unit is touched. The contents
# are never written here — only the two paths are known.
server.shell(
    name="Verify the prober credentials are present and root-only",
    commands=[
        f"""
for f in {ALERTS_ENV} {TOKENS_ENV}; do
    if [ ! -s "$f" ]; then
        echo "gatus: $f is missing or empty" >&2
        echo "gatus: place it by hand, never through pyinfra, with:" >&2
        echo "gatus:   install -d -m 0750 -o root -g gatus {CONFIG_DIR}" >&2
        echo "gatus:   install -m 0400 -o root -g root /path/to/local/file $f" >&2
        echo "gatus: instructions: {RUNBOOK}" >&2
        exit 1
    fi
    found=$(stat -c '%a %U' "$f")
    if [ "$found" != "400 root" ]; then
        echo "gatus: $f must be mode 0400 owned by root, found $found" >&2
        echo "gatus: fix with: chown root:root $f && chmod 400 $f" >&2
        echo "gatus: instructions: {RUNBOOK}" >&2
        exit 1
    fi
done
"""
    ],
    _sudo=True,
)

# A system account, no shell, no home. systemd reads `EnvironmentFile=` as root,
# so the `0400 root` env files above still reach the prober without widening them
# to the service user.
server.group(
    name="Create the gatus group",
    group="gatus",
    system=True,
    _sudo=True,
)

server.user(
    name="Create the gatus system user",
    user="gatus",
    group="gatus",
    system=True,
    shell="/usr/sbin/nologin",
    home="/nonexistent",
    create_home=False,
    ensure_home=False,
    _sudo=True,
)

# The directory is group-readable so the `gatus` user can traverse it and read its
# 0640 config; the env files inside stay 0400 root and are read by systemd as root.
files.directory(
    name="Create the prober configuration directory",
    path=CONFIG_DIR,
    user="root",
    group="gatus",
    mode="750",
    _sudo=True,
)

files.directory(
    name="Create the prober state directory",
    path=STATE_DIR,
    user="gatus",
    group="gatus",
    mode="750",
    _sudo=True,
)

binary_file = files.put(
    name="Upload the pinned gatus binary",
    src=str(ARTIFACT),
    dest=BINARY,
    user="root",
    group="root",
    mode="755",
    _sudo=True,
)

# Verify on the target, not just locally: the upload is where a truncated or
# swapped file would appear, and the command fails the deploy on a mismatch.
server.shell(
    name="Verify the uploaded binary matches the pinned digest",
    commands=[
        f'actual=$(sha256sum {BINARY} | cut -d " " -f1); '
        f'if [ "$actual" != "{SHA256}" ]; then '
        f'echo "gatus: uploaded binary digest mismatch: expected {SHA256}, got $actual" >&2; '
        "exit 1; fi; "
        f'echo "gatus: {BINARY} verified (sha256 {SHA256})"'
    ],
    _sudo=True,
)

config_file = files.put(
    name="Render the gatus configuration",
    src=io.StringIO(monitor_config.render()),
    dest=CONFIG_FILE,
    user="root",
    group="gatus",
    mode="640",
    _sudo=True,
)

unit_file = files.template(
    name="Render gatus.service",
    src="deploy/templates/gatus.service.j2",
    dest=UNIT_FILE,
    mode="644",
    _sudo=True,
)

systemd.daemon_reload(
    name="Reload systemd only when the unit changed",
    _sudo=True,
    _if=lambda: unit_file.did_change(),
)

systemd.service(
    name="Enable and start gatus",
    service="gatus",
    running=True,
    enabled=True,
    _sudo=True,
)

systemd.service(
    name="Restart gatus when the binary, config or unit changed",
    service="gatus",
    restarted=True,
    _sudo=True,
    _if=lambda: binary_file.did_change()
    or config_file.did_change()
    or unit_file.did_change(),
)

# A unit that is `active` but whose target never bound is the failure mode this
# deploy runs on: poll `/health` and fail unless it answers, printing what it said.
server.shell(
    name="Confirm gatus answers /health within 30 seconds",
    commands=[
        f"""python3 - <<'PY'
import sys, time, urllib.request

url = "{HEALTH_URL}"
deadline = time.time() + 30
last = None
while time.time() < deadline:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            body = response.read().decode("utf-8", "replace").strip()
            print(f"gatus /health: HTTP {{response.status}} {{body}}")
            sys.exit(0)
    except Exception as exc:  # not bound yet, or a non-2xx status
        last = exc
        time.sleep(1)
print(f"gatus did not answer {{url}} within 30s: {{last}}", file=sys.stderr)
sys.exit(1)
PY
"""
    ],
    _sudo=True,
)
