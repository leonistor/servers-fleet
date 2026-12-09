# Deploying @@name@@

@@name@@ is built on the workstation and run as a process on `@@target@@`, behind
Caddy at `https://@@host@@/`. Its manifest starts `@@run_command@@`, and everything
the unit needs to know about it — the command, the loopback port, the variables it
reads — comes from that manifest rather than from this document.

Nothing about the name, the target or the port is written in the deploy file. The
`@@slug@@` route in `surface.ROUTES` supplies target, hostname and upstream, and
`project_site.py` derives the rest from it. That is what makes the process and the
proxy unable to point at different places.

## Where the pieces live

| Piece | Where |
|---|---|
| Route | `surface.ROUTES`, deployment `@@slug@@` — `@@host@@`, upstream `port` |
| Declared shape | the generated `declarations/@@slug@@.py`, merged into `surface.DEPLOYMENTS` as `process` |
| Declared data | `surface.DATA` / `surface.BACKUP`, from the manifest's `run.persists_state` and `run.data_paths` |
| Derivation | `project_site.py` (route, port, artifact members, release id, unit variables) |
| Install | `deploy/@@slug@@.py` |
| Unit template | `deploy/templates/project-site.service.j2`, rendered to `@@unit_name@@` |
| Proxy render | `deploy/caddy.py` |
| Service user | `@@slug@@`, system account, no shell, owns `/srv/@@slug@@` |
| Releases | `/srv/@@slug@@/releases/<release-id>/`, `current` symlinked to one |
| Certificate | Caddy, HTTP-01, issued on the first apply of the route |

The release id is a content digest over the build's declared members, so the same
build twice keeps its id and the second apply changes nothing.

## The DNS precondition

The route only gets a certificate once the name resolves to the target, because Caddy
uses HTTP-01 (D8). The record is an operator step: no agent calls a registrar API or
opens a registrar dashboard (D7). The agent prints the record, a human makes it, the
agent verifies it.

```
Type:    A
Name:    @@host@@                  zone: the zone that owns it — see docs/runbooks/dns.md
Value:   the address `dig +short A @@target@@` answers today
TTL:     3600
Verify:  dig +short A @@host@@ @192.0.2.53
```

Add the record **before** the first `deploy/caddy.py` apply. A missing record is not
a broken deploy: the site answers on loopback, while the public name fails its
certificate challenge until the record exists.

## First apply

```bash
# 0. what the deploy would call this build — the id is a content digest, so an
#    unchanged build keeps its id and the apply below changes nothing
cd ~/work/servers
FLEET_ARTIFACT=<the build directory> \
  python3 -c 'import project_site; print(project_site.release_id("@@slug@@"))'

# 1. plan
FLEET_ARTIFACT=<the build directory> \
  uv run python tasks.py run -- \
  uv run pyinfra inventory.py deploy/@@slug@@.py --limit @@target@@ --dry --diff

# 2. apply — the same command without the dry flags
FLEET_ARTIFACT=<the build directory> \
  uv run python tasks.py run -- \
  uv run pyinfra inventory.py deploy/@@slug@@.py --limit @@target@@

# 3. only when surface.ROUTES changed for this target (new route, moved name)
uv run python tasks.py run -- \
  uv run pyinfra inventory.py deploy/caddy.py --limit @@target@@ --dry --diff
uv run python tasks.py run -- uv run pyinfra inventory.py deploy/caddy.py --limit @@target@@

# 4. prove it — see the table below
```

`tasks.py` is what records an operator-launched action (D22): one invocation is one
task in `var/tasks.db`, written before the command starts and marked when it returns.
A fleet action that bypassed it would leave the answer to "what was applied, and when"
in a shell history. Read step 1's diff before approving step 2: that plan is the whole
record of what changes on the target, including the unit file and the symlink.

**Order matters against the backup timer.** If the manifest declares that the
deployment keeps state, `surface.BACKUP` captures its release tree, and
`fleet-backup` refuses a scoped path that does not exist. Between the declaration
landing and the first step 2, the nightly run on `@@target@@` fails: apply in the
same change that declares it, or accept a failed backup run until it lands.

Idempotent by design: a second step 2 with the same build uploads nothing, leaves
`current` where it is, and restarts nothing. The symlink is flipped only when it
points at a different release, and the restart is gated on exactly that plus a
unit-file change.

## Verifying a deployment

| Check | Expect |
|---|---|
| `curl -sS -o /dev/null -w '%{http_code}\n' https://@@host@@/` | the status the manifest's `verify` declares |
| `ssh @@target@@ 'systemctl status @@unit_name@@ --no-pager'` | `active (running)` |
| `readlink -f /srv/@@slug@@/current` | a directory under `/srv/@@slug@@/releases` |
| `journalctl -u @@unit_name@@ -n 80 --no-pager` | no repeating traceback |
| `python3 drift.py` | no line naming `@@host@@` |

The deploy itself already polls `http://127.0.0.1:<port>` on the manifest's `verify`
path and fails the apply unless it answers: a unit that is `active` while its target
never bound does not pass as a deployment.

## Updating

Same steps as the first apply, in the same order. What changes between them:

1. Rebuild with `@@build_command@@`. A build whose bytes changed computes a new
   release id; one that did not, does not.
2. Read the plan. It lists the member syncs, the new release directory, the
   dependency install when the manifest declares one, and the flip.
3. Apply. The old release stays where it is, which is the rollback.

**Rolling back a single bad release** is re-deploying the previous build: its content
digest already names the release directory that is on the target, so the apply syncs it,
finds nothing to upload, and flips `current` back. Nothing else is touched, and no
previous-release pointer is kept — a rollback is an explicit decision, never an
automatic one.

## Known gaps

Four things this deployment does not do. Each is a TODO with a decision behind it,
and none of them is fixed by the scaffold:

- **TODO — install the runtime, don't just check it.** The manifest's `[runtime]` pins
  are checked against `/opt` before anything changes, and the unit's `PATH` puts those
  interpreters ahead of systemd's, so `@@run_command@@` runs on the pinned version
  rather than on whatever the target happens to have. What this deploy does not do is
  put them there: the fleet installs `/opt/node` and `/opt/bun` with the first process
  deployment on a target (as `deploy/proposal-site.py` does), so a *new* target needs that
  run first. A deployment that has outgrown the shared pin gets its absolute
  interpreter path in the unit's `ExecStart` and drops the shell wrapper in
  `deploy/templates/project-site.service.j2`.
- **TODO — an undeclared dependency install is a crash loop.** The release's install
  runs only when the manifest declares `run.install`. A build that imports its
  dependencies and declares nothing installs cleanly and then fails at every start
  on a missing module — `journalctl -u @@unit_name@@` shows that as a repeating
  traceback, not as a deploy failure. Declaring the install is the project's answer,
  not something this scaffold can infer.
- **TODO — prune old releases.** Every release stays under
  `/srv/@@slug@@/releases`, and the daily capture carries all of them. Deleting one
  by hand would be a declared data path removed without an archive, and
  `deploy/retire.py` is the only sanctioned route for that, because it refuses
  without a `pre-retirement` archive. Nothing prunes automatically.
- **TODO — secrets.** No env file is generated, and nothing here writes one. The
  manifest declares which variables the process reads; the unit renders
  `Environment=` lines for those names with no values in them, so a variable with no
  value on the target starts empty. A value that must not live in a unit — a token, a
  password — is placed on the target by hand and named in `surface.ENV_FILES` by path
  and mode only, the way every other env file in this fleet is declared. Until then,
  a deployment that needs one does not start.

The unit and the Caddyfile are rendered: edit `surface.py`, `project_site.py`, the
manifest or the templates, never the target's copy.