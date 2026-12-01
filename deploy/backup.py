"""Install the fleet backup capture job on one target.

Scope guard: this file never writes a secret. `/etc/fleet-backup/password` and
`/etc/fleet-backup/credentials` are placed by the operator, mode 0400 owned by
root; the verification below stops the run *before any operation is applied*
when either is missing, empty, or readable by anyone else, and prints the
placement instructions. The runbook is `docs/runbooks/backup-credentials.md`, or
`docs/runbooks/vault-example.md` on the durable copy holder.

What it installs: `restic` and `sqlite3` from the distribution,
`/etc/fleet-backup/scope.json` rendered from `surface.py` for this target, the
runner at `/usr/local/bin/fleet-backup`, and the capture, check and drill units.
On the declared durable copy holder it installs that host's two units instead —
no capture runs there, because the target's `/etc` is rendered from this repository.
The holder's preflight is the bucket's, not a credential proof: it holds the
fleet's one project-scoped key, the same key every capture writes with, and
versioning on the bucket is what bounds what a key on a target can destroy.

What it does not do: provision anything in s3-compatible. The bucket already exists;
the preflight below checks it read-only and refuses to run when versioning is
off, website hosting is on, or the configured key can act on the organization's
control plane. s3-compatible IAM cannot scope below a project, so the achievable
least privilege is a project-scoped object-storage key that is not an
administrator — see `design.md`. No credential value is printed, rendered, or
logged.
"""

import io
import json
import os
import subprocess
import urllib.error
import urllib.request

from pyinfra import host
from pyinfra.operations import apt, files, server, systemd

import backup_scope
import surface

BUCKET = "fleet-backups"
ENDPOINT = "https://s3.nl-ams.scw.cloud"
REGION = "nl-ams"
RUNBOOK = "docs/runbooks/backup-credentials.md"
COPY_RUNBOOK = "docs/runbooks/vault-example.md"
CREDENTIAL_ENV = ("SCW_BACKUP_ACCESS_KEY", "SCW_BACKUP_SECRET_KEY")
# The control-plane probe. A key that can read the organization's IAM policies is
# an administrative key whatever its label says; s3-compatible IAM cannot restrict a
# policy below a project, so this is the check that actually distinguishes them.
IAM_API = "https://api.s3-compatible.com/iam/v1alpha1/policies"
ORG_ENV = "SCW_DEFAULT_ORGANIZATION_ID"

CONFIG_DIR = "/etc/fleet-backup"
STATE_DIR = "/var/lib/fleet-backup"
SCOPE_FILE = CONFIG_DIR + "/scope.json"
PASSWORD_FILE = CONFIG_DIR + "/password"
CREDENTIALS_FILE = CONFIG_DIR + "/credentials"
UNITS_DIR = "/etc/systemd/system"
RUNNER = "/usr/local/bin/fleet-backup"

# Only one host mirrors: it holds the cache the LAN restores from. The
# declaration names it, so replacing that target is a `surface.py` edit rather than
# a second literal in a deploy file.
MIRROR_HOST = surface.mirror_target()
# Only one host holds the durable copy, and it is read from the declaration for
# the same reason: the role is a `surface.py` fact, not a hostname in this file.
COPY_HOST = surface.durable_copy_target()
TIMERS = ("fleet-backup.timer", "fleet-backup-check.timer", "fleet-backup-drill.timer")

_preflight_passed = False


def _redact(text, values):
    """Never let a credential reach a plan, a log, or a scrollback."""
    for value in values:
        if value:
            text = text.replace(value, "<redacted>")
    return text


def _fail(check, detail, values=()):
    """Stop the whole run, naming the check that failed."""
    raise SystemExit(f"backup preflight failed: {check}\n{_redact(str(detail).strip(), values)}")


def _control_plane_status(secret_key, organization):
    """HTTP status from the IAM API for this key: 2xx means it is an admin.

    Reads nothing and changes nothing; the request is a list call that an
    object-storage key is not allowed to make.
    """
    request = urllib.request.Request(
        f"{IAM_API}?organization_id={organization}",
        headers={"X-Auth-Token": secret_key},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except (urllib.error.URLError, OSError):
        return 0


def _preflight():
    """Read-only checks against s3-compatible; run once, before any operation.

    The aws CLI is driven with the bucket-scoped key from the environment, never
    with an account-wide profile, so the `denied on the control bucket` check is
    a real proof of scoping rather than a property of the operator's shell.
    """
    global _preflight_passed
    if _preflight_passed:
        return

    missing = [name for name in CREDENTIAL_ENV if not os.environ.get(name)]
    if missing:
        _fail(
            "the bucket-scoped backup credentials are configured",
            f"{', '.join(missing)} {'are' if len(missing) > 1 else 'is'} unset; create "
            f"the key and export it as described in {RUNBOOK}",
        )

    access_key = os.environ[CREDENTIAL_ENV[0]]
    secret_key = os.environ[CREDENTIAL_ENV[1]]
    values = (access_key, secret_key)

    def aws(*args):
        env = {
            **os.environ,
            "AWS_ACCESS_KEY_ID": access_key,
            "AWS_SECRET_ACCESS_KEY": secret_key,
            "AWS_DEFAULT_REGION": REGION,
        }
        # A profile or a session token would mask the key under test: this
        # preflight is about the key in SCW_BACKUP_*, and nothing else.
        env.pop("AWS_PROFILE", None)
        env.pop("AWS_SESSION_TOKEN", None)
        try:
            return subprocess.run(
                ["aws", *args, "--endpoint-url", ENDPOINT, "--region", REGION],
                capture_output=True,
                text=True,
                env=env,
                timeout=60,
            )
        except FileNotFoundError:
            _fail("the aws CLI is installed", f"`aws` is not on PATH; see {RUNBOOK}")
        except subprocess.TimeoutExpired:
            _fail("the aws CLI answers", f"`aws {args[0]} {args[1]}` timed out after 60s")

    def output(result):
        return (result.stdout or "") + (result.stderr or "")

    # 1. The data path: the key must see its own bucket. Listing is what restic
    #    needs before anything else, and it needs no write to prove it.
    listing = aws("s3api", "list-objects-v2", "--bucket", BUCKET, "--max-keys", "1")
    if listing.returncode != 0:
        _fail(
            f"the backup key can list {BUCKET}",
            output(listing) + f"\nThe key authenticates but grants nothing here: check that "
            f"the policy is attached to the application and includes object storage "
            f"read/write/list in this project — see {RUNBOOK}",
            values,
        )

    # 2. Bucket settings. `ObjectStorageBucketsRead` is part of the key's
    #    intended permission set, so these are real checks rather than a note.
    versioning = aws("s3api", "get-bucket-versioning", "--bucket", BUCKET)
    if versioning.returncode != 0:
        _fail(
            f"the backup key can read {BUCKET} settings",
            output(versioning) + "\nAdd ObjectStorageBucketsRead to the policy",
            values,
        )
    try:
        status = json.loads(versioning.stdout or "{}").get("Status")
    except json.JSONDecodeError:
        status = None
    if status != "Enabled":
        _fail(
            f"bucket {BUCKET} has versioning Enabled",
            f"it reports {status!r}; a deleted snapshot would not be recoverable",
            values,
        )

    website = aws("s3api", "get-bucket-website", "--bucket", BUCKET)
    if website.returncode == 0:
        _fail(
            f"bucket {BUCKET} has no website configuration",
            "it is configured as a static website; turn website hosting off before a run",
            values,
        )
    if "NoSuchWebsiteConfiguration" not in output(website):
        _fail(f"bucket {BUCKET} reports NoSuchWebsiteConfiguration", output(website), values)
    print(f"backup preflight: {BUCKET} versioning Enabled, no website configuration")

    # 3. The control plane: a key that can read the organization's IAM policies is
    #    an administrator, and a VPS holding it could rewrite every policy in the
    #    account. s3-compatible cannot scope a policy below a project, so this refusal
    #    is what separates a backup key from an account key.
    organization = os.environ.get(ORG_ENV)
    if not organization:
        _fail(
            "the organization id is available",
            f"{ORG_ENV} is unset; the control-plane check needs it to address the IAM API "
            f"(see {RUNBOOK})",
            values,
        )
    status_code = _control_plane_status(secret_key, organization)
    if 200 <= status_code < 300:
        _fail(
            "the backup key cannot manage IAM",
            "it can read the organization's IAM policies, so it is an administrative key; "
            "replace it with the project-scoped application key",
            values,
        )
    if status_code not in (401, 403):
        _fail(
            "the IAM API refuses the scoped key",
            f"the probe returned {status_code}; 0 means the API was unreachable",
            values,
        )
    print(f"backup preflight: the key lists {BUCKET} but not the organization's IAM (HTTP {status_code})")

    _preflight_passed = True


# Runs before any operation, including under --dry, on every target: the
# holder included, because its preflight is the bucket's, not a credential
# proof. A failed check means no operation is applied.
_preflight()


def plan_summary(target: str, scope: dict) -> str:
    """What a person approving this plan needs, in the order they ask it.

    `--dry --diff` shows every file and unit, and buries the four facts a
    customer-target decision actually turns on: when it runs, what it stops, that
    every run prunes, and what the plan does not check. The copy holder gets its
    own summary: nothing is captured there, so the capture-oriented lines would
    describe a job that does not run.
    """
    retention = scope["retention"]
    if target == COPY_HOST:
        service, timer = backup_scope.SECOND_COPY["units"]
        return "\n".join([
            f"backup plan for {target} (risk {surface.risk_of(target)})",
            "  role           durable copy holder: no capture runs here, by design (D-4)",
            f"  source         {backup_scope.REPOSITORY}",
            f"  destination    {backup_scope.SECOND_COPY['directory']} (a local restic repository)",
            "  schedule       weekly, Sunday 08:10 local (+0-10 min), Persistent=true; "
            "offset from the mirror's 07:10 so the two never overlap",
            f"  each run       restic copy, then restic forget --group-by host --keep-tag "
            f"pre-retirement --keep-daily {retention['keep_daily']} "
            f"--keep-weekly {retention['keep_weekly']} --keep-monthly {retention['keep_monthly']} "
            "--prune (retention applies to the copy; DELETES older snapshots there)",
            f"  installs       restic, {RUNNER}, {service} and {timer}",
            f"  credentials    {PASSWORD_FILE} and {CREDENTIALS_FILE} — the repository "
            "password and the fleet's bucket key, placed by hand",
            "  not checked    by --dry: the secret files exist (checked at apply)",
            "  untouched      the RAID array, its filesystem and the Samba share: this file "
            "never partitions, formats or mounts them",
        ])

    stops = sorted({c["stop"] for c in scope["captures"] if c.get("stop")})
    archive_stops = sorted({c["stop"] for c in scope["archive"] if c.get("stop")})
    hour = backup_scope.hour_for(target)
    risk = surface.risk_of(target)
    lines = [
        f"backup plan for {target} (risk {risk})",
        f"  bucket         {BUCKET}, preflight passed (versioning Enabled, no website config)",
        "  installs       restic, sqlite3, /usr/local/bin/fleet-backup, three units",
        f"  captures       {len(scope['captures'])} paths; see /etc/fleet-backup/scope.json below",
        f"  archives       {len(scope['archive'])} paths, taken only by `run --pre-retirement`",
        f"  schedule       daily ~{hour:02d}:20 local (+0-15 min), Persistent=true; "
        "weekly check; monthly drill",
        f"  stops          {', '.join(stops) if stops else 'none - no capture needs its service down'}",
        f"  each run       restic forget --keep-daily {retention['keep_daily']} "
        f"--keep-weekly {retention['keep_weekly']} --keep-monthly {retention['keep_monthly']} "
        "--prune (DELETES older snapshots)",
        "  not checked    by --dry: the secret files exist (checked at apply)",
        "  untouched      services, Caddyfile, firewall, bucket settings, other targets",
    ]
    if archive_stops:
        lines.append(f"  archives stop  {', '.join(archive_stops)} (pre-retirement runs only)")
    if target == MIRROR_HOST:
        lines.append("  mirror         creates /srv/backup-mirror and refreshes it daily at ~07:10 "
                     "(a cache, rebuilt from the bucket)")
    return "\n".join(lines)


print(plan_summary(host.name, backup_scope.scope_for(host.name)))

# The secret check comes first: if the operator has not placed the password and
# credentials, this stops before a package, a file, or a unit is touched. Every
# target holds the same two files — the holder authenticates with the fleet's one
# project-scoped key — so only the runbook that places them differs.
secret_runbook = COPY_RUNBOOK if host.name == COPY_HOST else RUNBOOK

server.shell(
    name="Verify the backup secrets are present and root-only",
    commands=[
        f"""
for f in {PASSWORD_FILE} {CREDENTIALS_FILE}; do
    if [ ! -s "$f" ]; then
        echo "fleet-backup: $f is missing or empty" >&2
        echo "fleet-backup: place it by hand, never through pyinfra, with:" >&2
        echo "fleet-backup:   install -d -m 0700 -o root -g root {CONFIG_DIR}" >&2
        echo "fleet-backup:   install -m 0400 -o root -g root /path/to/local/file $f" >&2
        echo "fleet-backup: instructions: {secret_runbook}" >&2
        exit 1
    fi
    found=$(stat -c '%a %U' "$f")
    if [ "$found" != "400 root" ]; then
        echo "fleet-backup: $f must be mode 0400 owned by root, found $found" >&2
        echo "fleet-backup: fix with: chown root:root $f && chmod 400 $f" >&2
        echo "fleet-backup: instructions: {secret_runbook}" >&2
        exit 1
    fi
done
"""
    ],
    _sudo=True,
)

apt.packages(
    name="Install restic and sqlite3",
    packages=["restic", "sqlite3"],
    _sudo=True,
)

files.directory(
    name="Create the backup configuration directory",
    path=CONFIG_DIR,
    user="root",
    group="root",
    mode="700",
    _sudo=True,
)

files.directory(
    name="Create the backup state directory",
    path=STATE_DIR,
    user="root",
    group="root",
    mode="755",
    _sudo=True,
)

files.put(
    name="Render the capture scope for this target",
    src=io.StringIO(
        json.dumps(backup_scope.scope_for(host.name), indent=2, sort_keys=True) + "\n"
    ),
    dest=SCOPE_FILE,
    mode="644",
    _sudo=True,
)

files.put(
    name="Install the backup runner",
    src="deploy/scripts/fleet_backup.py",
    dest=RUNNER,
    mode="755",
    _sudo=True,
)

units = []


def _unit(name, **data):
    """Render one unit from its template; reload is driven by what changed."""
    units.append(
        files.template(
            name=f"Render {name}",
            src=f"deploy/templates/{name}.j2",
            dest=f"{UNITS_DIR}/{name}",
            mode="644",
            _sudo=True,
            **data,
        )
    )


if host.name == COPY_HOST:
    # The holder carries no captures by design (design.md D-4): its own `/etc` is
    # rendered from this repository, so the copy of it already exists. Only the
    # copy's own two units are installed — no capture, check, drill or mirror.
    second_copy_service, second_copy_timer = backup_scope.SECOND_COPY["units"]
    _unit(second_copy_service)
    _unit(second_copy_timer)
    timers = [second_copy_timer]
else:
    _unit("fleet-backup.service")
    _unit("fleet-backup.timer", hour=backup_scope.hour_for(host.name))
    _unit("fleet-backup-check.service")
    _unit("fleet-backup-check.timer")
    _unit("fleet-backup-drill.service")
    _unit("fleet-backup-drill.timer")

    timers = list(TIMERS)
    if host.name == MIRROR_HOST:
        _unit("fleet-mirror.service")
        _unit("fleet-mirror.timer")
        timers.append("fleet-mirror.timer")

systemd.daemon_reload(
    name="Reload systemd only when a unit changed",
    _sudo=True,
    _if=lambda: any(unit.did_change() for unit in units),
)

for timer in timers:
    systemd.service(
        name=f"Enable and start {timer}",
        service=timer,
        running=True,
        enabled=True,
        _sudo=True,
    )
