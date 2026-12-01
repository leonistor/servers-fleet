# Deploying @@name@@

@@name@@ is built on the workstation with `@@build_command@@` and served from
`@@target@@` as files, behind Caddy at `https://@@host@@/`. Nothing runs: there is no
unit, no service user and no process for Caddy to forward to.

What it does *not* decide is where the site lives. The `@@slug@@` route in
`surface.ROUTES` names this target, this hostname and the `file` upstream, and
`deploy/@@slug@@.py` reads that upstream through `project_site.document_root()`. Two
copies of the path is how a deploy writes one place while the proxy serves another,
and the result is a 404 with no error in either log.

## Where the pieces live

| Piece | Where |
|---|---|
| Route | `surface.ROUTES`, deployment `@@slug@@` — `@@host@@`, upstream `file @@static_root@@` |
| Generated declaration | `declarations/@@slug@@.py`, merged into `surface.DEPLOYMENTS` as `static` (no unit, supervision `n/a`) |
| Document root | `@@static_root@@`, the route's own `file` upstream — never a path written in the deploy file |
| Install | `deploy/@@slug@@.py` — `files.sync` of the build's members into that path, root:root, 644/755, `delete=True` |
| Proxy render | `deploy/caddy.py` |
| Certificate | Caddy, HTTP-01, issued on the first apply of the route |

The build's tree on the target is an artifact, not state: a rebuild reproduces it, which
is why the declaration captures nothing for it.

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
a broken deploy: Caddy serves the files on this target either way, while the public name
fails its certificate challenge until the record exists.

## First apply

```bash
# 0. plan
cd ~/work/servers
FLEET_ARTIFACT=<the build directory> \
  uv run python tasks.py run -- \
  uv run pyinfra inventory.py deploy/@@slug@@.py --limit @@target@@ --dry --diff

# 1. apply — the same command without the dry flags
FLEET_ARTIFACT=<the build directory> \
  uv run python tasks.py run -- \
  uv run pyinfra inventory.py deploy/@@slug@@.py --limit @@target@@

# 2. only when surface.ROUTES changed for this target (new route, moved name)
uv run python tasks.py run -- \
  uv run pyinfra inventory.py deploy/caddy.py --limit @@target@@ --dry --diff
uv run python tasks.py run -- uv run pyinfra inventory.py deploy/caddy.py --limit @@target@@
```

`tasks.py` is what records an operator-launched action (D22): one invocation is one
task in `var/tasks.db`, written before the command starts and marked when it returns.
Read the plan before the apply: `files.sync` compares checksums and sweeps what the
build no longer contains, so the diff is a short list of exactly what moves.

Idempotent by design: a second apply of the same build uploads nothing. A build that
changed replaces its files and deletes the ones it dropped.

## Verifying a deployment

| Check | Expect |
|---|---|
| `curl -sS -o /dev/null -w '%{http_code}\n' https://@@host@@/` | the status the manifest's `verify` declares |
| `ssh @@target@@ 'ls -ld @@static_root@@'` | a directory owned by `root:root`, `drwxr-xr-x` |
| `python3 drift.py` | no line naming `@@host@@` |

There is no loopback to poll and no unit to inspect: the install either wrote the
files or the deploy failed, and what Caddy answers is the route's business.

## Updating

Rebuild with `@@build_command@@`, then the same plan and apply as above. There is no
release tree and nothing to flip, so an update is the sync and nothing else — no
restart is needed, because no process holds the old files open and Caddy reads the
next request from disk.

Rolling back is deploying the previous build the same way: `files.sync` restores the
files it deleted and returns the ones it replaced, because the build's bytes are the
only description of what serves.

## Known gaps

- **Nothing here proves the site is served.** The deploy proves the files are in the
  document root; whether the name answers depends on the route (`deploy/caddy.py`)
  and the prober, neither of which this file touches. A green apply with a failing
  certificate challenge is a DNS precondition problem, not a failed install.
- **There is no unit to pin a runtime in.** A static deployment runs no process, so
  the fleet installs no interpreter for it: the build's own runtime is whatever the
  workstation had when `@@build_command@@` ran. What ships is HTML, CSS, JS and
  whatever else the build wrote, and nothing on `@@target@@` needs a version to serve
  it. If the site ever needs a process, it is a different shape — onboard it as one.

The document root is served by Caddy and written by `deploy/@@slug@@.py`: edit
`surface.py`, the manifest or the templates, never the target's copy.