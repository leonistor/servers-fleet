"""Deploy ZENO wallet shop: a release tree under `/srv/zeno` and one systemd unit.

Generated for ZENO wallet shop by `onboard.py` from the project's `fleet.toml`. From here on
this is the operator's file: edit it, and change the declaration rather than the
values it derives from it.

Where the site lives is not decided here: target, hostname and loopback port come
from the `zeno` route in `surface.ROUTES` through `project_site.py` — the same
declaration `caddyfile.render()` turns into the `reverse_proxy` this unit must sit
behind. The run command is the manifest's, built on the workstation with
`bun run build` (`dev` is not a build host, D16); `FLEET_ARTIFACT` points this
file at the build.

Order: refuse first, then install — a wrong host and a build that did not run are both
parse-time refusals, answered before a single operation is built. The release id is a
content digest, so the same build twice computes the same id and the second apply
uploads nothing, flips nothing and restarts nothing.

Run with `--limit <the route's target>`: the guard stops a fleet-wide run on the first
other host rather than quietly skipping it. Apply `deploy/caddy.py` after this file
when the route is new: nothing is publicly reachable until the proxy is rendered.

It does not prune old releases: a deletion here would be a declared data path removed
without an archive, and `retire.py` is the only thing that deletes one.
"""

import shlex

from pyinfra import host
from pyinfra.operations import files, server, systemd

import project_site

# The declaration decides the target and the port; the manifest decides the command.
SLUG = "zeno"
TARGET = project_site.target(SLUG)
PORT = project_site.port(SLUG)

if host.name != TARGET:
    raise SystemExit(
        f"zeno deploys only on {TARGET}, the target its route declares (this run "
        f"is on {host.name}); run with --limit {TARGET}"
    )

# The artifact check names the missing member, because the unit's first start is not
# where a half-built release should be discovered.
ARTIFACT = project_site.artifact_root(SLUG)
RELEASE = project_site.release_id(SLUG, ARTIFACT)
RELEASE_DIR = project_site.release_path(SLUG, RELEASE)
CURRENT = project_site.current(SLUG)
UNIT = project_site.unit_name(SLUG)
USER = project_site.service_user(SLUG)
print(f"zeno: release {RELEASE} from {ARTIFACT}")

# The manifest names the runtime versions this build was validated against, and the
# target already carries them under /opt: the fleet installs them with the first
# process deployment, not per project. The check runs before the first operation that
# changes anything, so a drifted interpreter is a refusal rather than a unit that
# starts and exits on the wrong version.
if project_site.runtime(SLUG):
    server.shell(
        name="Confirm /opt carries the runtime versions the manifest pins",
        commands=[project_site.runtime_check(SLUG)],
        _sudo=True,
    )

# A system account with no shell, home at the release root. Nothing logs in as this
# user, and `create_home=False` keeps a login directory from appearing beside a path
# the declaration does not name.
server.group(
    name="Create the zeno group",
    group=USER,
    system=True,
    _sudo=True,
)

server.user(
    name="Create the zeno system user",
    user=USER,
    group=USER,
    system=True,
    shell="/usr/sbin/nologin",
    home=project_site.root(SLUG),
    create_home=False,
    ensure_home=False,
    _sudo=True,
)

# The paths come from `project_site` rather than from this file: one copy of a layout
# is what keeps the deploy and the capture scope (`backup_scope.py`) agreeing.
files.directory(
    name="Create the release root",
    path=project_site.root(SLUG),
    user=USER,
    group=USER,
    mode="755",
    _sudo=True,
)

files.directory(
    name="Create the releases directory",
    path=project_site.releases(SLUG),
    user=USER,
    group=USER,
    mode="755",
    _sudo=True,
)

# State paths the manifest declares beside the release tree (the orders JSONL). The
# unit is read-only elsewhere, so this directory is the one it may write.
for state_path in project_site.data_paths(SLUG):
    files.directory(
        name=f"Create the state directory {state_path}",
        path=state_path,
        user=USER,
        group=USER,
        mode="755",
        _sudo=True,
    )

# Every member the build must contain: a directory is synced, a file is put. The
# list comes from the manifest through project_site, so a project that ships three
# members is one declaration rather than three lines a hand-edit can lose. The loop
# runs here, on the Mac, where the build is — never on the target.
for member in project_site.artifact_members(SLUG):
    source = ARTIFACT / member
    if source.is_dir():
        files.sync(
            name=f"Install {member} into the release",
            src=str(source),
            dest=f"{RELEASE_DIR}/{member}",
            user=USER,
            group=USER,
            mode="644",
            dir_mode="755",
            delete=True,
            add_deploy_dir=False,
            _sudo=True,
        )
    else:
        files.put(
            name=f"Install {member} into the release",
            src=str(source),
            dest=f"{RELEASE_DIR}/{member}",
            user=USER,
            group=USER,
            mode="644",
            _sudo=True,
        )

# `files.sync` creates the release directory itself as root, because the parent it
# makes is not one of the files it chowns: a write into that directory at deploy time
# needs the ownership settled here rather than inherited from whichever ran first.
files.directory(
    name="Hand the release directory to the service user",
    path=RELEASE_DIR,
    user=USER,
    group=USER,
    mode="755",
    _sudo=True,
)

# A release that imports its dependencies needs them installed inside it, as the
# service user, before anything flips onto it. A failed install stops the run here:
# pyinfra aborts on a failing command unless `_ignore_errors` is set, and nothing
# here sets it. The stamp is written after success only, so a retry repeats the
# install rather than trusting a partial node_modules. No `_sudo`: `runuser` drops
# to the service user, and the release directory is already theirs.
#
# `runuser` inherits root's environment, whose HOME is root's and whose PATH lacks the
# pinned runtimes: both are set here rather than assumed. Bun's install cache is kept
# beside the releases, not inside one, so the captured tree stays the release.
INSTALL = project_site.install_command(SLUG)
if INSTALL and "bun " in INSTALL:
    files.directory(
        name="Create the install cache",
        path=project_site.root(SLUG) + "/.bun-cache",
        user=USER,
        group=USER,
        mode="755",
        _sudo=True,
    )
if INSTALL:
    install_env = [f"HOME={project_site.root(SLUG)}"]
    if "bun " in INSTALL:
        install_env.append(f"BUN_INSTALL_CACHE_DIR={project_site.root(SLUG)}/.bun-cache")
    install_env.append(f"PATH={project_site.RUNTIME_PATH}")
    server.shell(
        name="Install the release's dependencies as the service user",
        commands=[
            f"""
set -eu
# pyinfra's shell is started with a minimal PATH that need not carry /usr/sbin,
# where `runuser` lives on Debian; the child's PATH is set separately below.
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
release={RELEASE_DIR}
if [ -f "$release/.installed" ]; then
    echo "zeno: dependencies already installed in $release"
    exit 0
fi
cd "$release"
runuser -u {USER} -- env {" ".join(install_env)} /bin/sh -c {shlex.quote(INSTALL)}
touch "$release/.installed"
chown {USER}:{USER} "$release/.installed"
echo "zeno: installed dependencies in $release"
"""
        ],
        # `runuser` is root's tool: the operator connects as a sudo user, so the shell
        # that drops to the service user is the one operation here that needs sudo.
        _sudo=True,
    )

# The flip reports a change only when the symlink points somewhere else, which is
# what gates the restart below and makes a re-apply of the same release a no-op.
CURRENT_LINK = files.link(
    name="Point current at the release",
    path=CURRENT,
    target=RELEASE_DIR,
    symbolic=True,
    user=USER,
    group=USER,
    _sudo=True,
)

# The unit runs the manifest's command through a shell wrapper with the fleet's
# pinned-runtime PATH ahead of systemd's, so a bare `node` resolves to the version the
# manifest pins — the version `project_site.runtime_check` confirmed above. An
# absolute interpreter path in ExecStart is the next step when a deployment outgrows
# the shared pin; nothing else in the unit changes when it does.
UNIT_FILE = files.template(
    name=f"Render {UNIT}",
    src=project_site.unit_template(),
    dest=project_site.unit_path(SLUG),
    mode="644",
    _sudo=True,
    # The prefixed variable names never collide with the operation's own `user`,
    # `group` and `mode` arguments, so every one of them reaches the template.
    **project_site.unit_variables(SLUG),
)

systemd.daemon_reload(
    name="Reload systemd only when the unit changed",
    _sudo=True,
    _if=lambda: UNIT_FILE.did_change(),
)

systemd.service(
    name=f"Enable and start {UNIT}",
    service=UNIT,
    running=True,
    enabled=True,
    _sudo=True,
)

systemd.service(
    name=f"Restart {UNIT} when the release or the unit changed",
    service=UNIT,
    restarted=True,
    _sudo=True,
    _if=lambda: CURRENT_LINK.did_change() or UNIT_FILE.did_change(),
)

# A unit that is `active` but whose target never bound is the failure mode this deploy
# runs on: poll the loopback on the manifest's `verify` path and fail unless it answers
# the status the manifest declares, printing what it got instead.
server.shell(
    name=f"Confirm the site answers 200 on loopback :{PORT}",
    commands=[
        f"""python3 - <<'PY'
import sys, time, urllib.request

url = "http://127.0.0.1:{PORT}"
path = "/"
want = 200
deadline = time.time() + 30
last = None
while time.time() < deadline:
    try:
        with urllib.request.urlopen(url + path, timeout=2) as response:
            print("zeno:", url + path, "answered HTTP", response.status)
            sys.exit(0 if response.status == want else 1)
    except Exception as exc:  # not bound yet, or a status other than `want`
        last = exc
        time.sleep(1)
print("zeno: did not get", want, "from", url + path, "within 30s:", last, file=sys.stderr)
sys.exit(1)
PY
"""
    ],
    _sudo=True,
)