# Recovery

What to do when something is lost, in the order to do it. `docs/BRIEF.md` D5 says
recovery is rebuilding a target from this repository and restoring its data from the
backup repository; this is how, and how long it took last time it was measured.

Written for the middle of an incident: each step is a command or an instruction, the
manual steps say why they are manual, and the last drill is at the bottom.

## Pick the scenario

| Lost | Section | What comes back |
|---|---|---|
| a data path, a database, a bad deploy | [Data](#data) | the data, into the existing host |
| a whole target | [A host](#a-host) | a target rebuilt from this repository |
| `storefront.example.com` | [The customer target](#the-customer-target) | as above, plus approval and DNS |
| the laptop | [The operator's target](#the-operators-target) | the repository — **read this one now** |

## The order, and why it is the order

The numbered list is the instruction; this groups it by the reason each phase
precedes the next. The per-role stages run only on the target the declaration gives
them to, and backups come last:

```mermaid
flowchart TB
    subgraph F["Foundation — before anything listens"]
        direction LR
        A["Bootstrap"] --> B["apt update + gnupg"] --> C["Repo + surface.py --validate"] --> D["etckeeper"] --> E["shelter"] --> H1["hygiene"] --> G["upgrade policy"]
    end
    subgraph V["Services — Docker before stacks, routes before units"]
        direction LR
        H["stacks host"] --> I["stacks"] --> J["caddy"] --> K["deployment file"]
    end
    subgraph OB["Observers — after the services they watch"]
        L["pusher → security → imagewatch → reboot cadence"] --> M{"Fleet role declared?"}
    end
    subgraph BK["Backup — last"]
        N["backup.py"] --> Z["observe.py + drift.py"]
    end
    G --> H
    K --> L
    M -->|"prober on dev"| P["monitor.py"]
    M -->|"sender on apps"| W["watchdog.py"]
    M -->|"git + VM host on staging"| R["git_server.py + vmhost.py"]
    M -->|"none"| N
    P --> N
    W --> N
    R --> N
```

1. **Bootstrap the target minimally** — hostname, user, key. `sshd` is not touched:
   hardening it before the key is verified is the one mistake that loses the target.
2. **`apt update`, then the tooling a fresh image does not ship.** No index means
   `Unable to locate package` (measured 2026-11-10); no `gnupg` means
   `deploy/caddy.py` dies at `sh: 1: gpg: not found` (measured 2026-11-10, on the
   same drill). A target that has been running for months hides both.
3. **Get the repository onto the target**, and run `python3 surface.py --validate`.
   Until that passes, the rebuild is guessing.
4. **`deploy/etckeeper.py`**, so the rebuild's own edits land in a history.
5. **`deploy/shelter.py`** — the firewall, `fail2ban`, the loopback binds, and on the
   customer target the unit that supervises `storefront-app`. Before anything else listens,
   so no later stage runs on a host with open ingress. It installs and enables that
   unit without starting it, so it does not need the deployment to exist first.
6. **`deploy/hygiene.py`** — masks the daemons no target needs. Beside the other
   exposure work, because masking a daemon removes a socket.
7. **`deploy/upgrade_policy.py`** — the standing apt policy. Before the first
   unattended window: a rebuilt host that waits for its policy runs the packaged
   default at least once.
8. **`deploy/stacks_host.py`, then `deploy/stacks.py`** — Docker Engine, the Compose
   plugin and its logging driver, then the stacks themselves, on the one target
   the declaration gives them to (D39, D40). Before any stack is expected to run,
   because `docker compose up` is what the stacks file does, and a host that gets
   Docker after its services exist would start them under a daemon nobody configured.
   The data disk, where a target has one, is mounted before this stage — it is operator
   property and the runbook says how. A stack whose deployment declares an env file
   needs that file placed by hand first; the file sharing stack is the current case
   (`/srv/filebrowser/admin.env`, `0600`, and its directories owned by `1000:1000`;
   see `docs/file-browser.md`). The stage refuses before starting it.
9. **`deploy/caddy.py`, then the deployment's own file** — a route with no unit is a
   `502`, a unit with no route is invisible. `deploy/unpe.py` is that file on `dev`
   today; every deployment has one.
10. **`deploy/monitor_pusher.py`, then `deploy/security.py`, then
    `deploy/imagewatch.py`, then `deploy/reboot_schedule.py`** — after the services they
    observe exist. A pusher reporting on a unit that is not there pushes a failure, the
    security watch's first run should read a converged package set, and the imagewatch's
    first run should read converged images. The cadence comes last of the
    four because it is the only one that can restart the host: it declines until the
    target's own predicates are healthy, and until a pending reboot is older than its
    threshold.
11. **The per-role stages, on the target the declaration gives them to** —
    `deploy/monitor.py` on the prober, `deploy/watchdog.py` on the second sender, and
    `deploy/git_server.py` plus `deploy/vmhost.py` on the scratch target. After the
    target is otherwise itself, because each one gives it a fleet-wide role.
12. **`deploy/backup.py` last** — the runner captures on its first scheduled run, and
    capturing a half-built target is worse than not capturing it. On `vault.example`
    the same file installs the copy's timer instead of capture units (that target
    carries no captures by design), and the copy's first run wants a repository the
    other targets have already pushed to.

Every deploy file is one of those stages, a stage the declaration selects for one
target, or in this table. `tests/test_rebuild_order.py` fails when that stops being
true, so adding a deploy file means deciding which it is.

| Deploy file | Why it is not a rebuild stage |
|---|---|
| `deploy/retire.py` | It deletes, gated on pre-retirement archives. A rebuild has nothing to delete yet. |
| `deploy/reboot.py` | An operation with its own preflight, not a stage of constituting a host. |
| `deploy/upgrade_now.py` | One-off backlog clearance (M7). A rebuilt host starts current. |
| `deploy/proposal-site.py` | Publishes a build made on the operator's target. A rebuilt host restores `/srv/proposal-site/releases` from the backup repository, and this file refuses without the build; the gap is stated in `docs/runbooks/proposal-site-deploy.md`. |

## Data

The repository holds data; the host holds nothing that matters.

```bash
# On the target, as the data owner. Reads the repository, restores into /var/tmp.
sudo fleet-backup drill          # restores the customer database and verifies it
sudo fleet-backup run --no-prune # a capture, without touching retention
```

For one path rather than the drill, restore it explicitly and read it before it
replaces anything:

```bash
sudo restic -r "$REPOSITORY" restore latest --target /var/tmp/restore --path /path/from/scope.json
```

When the object store is unreachable, the same restore is taken from the durable
copy, on the target that holds it — and the incident note says so:

```bash
ssh operator@vault.example 'sudo restic -r /srv/timemachine/fleet/restic \
  --password-file /etc/fleet-backup/password restore latest \
  --target /var/tmp/restore --path /path/from/scope.json'
```

`/etc/fleet-backup/scope.json` is the rendered list of what a target captures and how
(`sqlite`, `files`, `quiesced`, `archive`) — read it before assuming a path is in
there.

**Manual:** the repository password is a root-only file on each target, with a second
copy in the password manager. If both are gone, every backup is gone; there is no
recovery path, and this is the only step in the document with no fallback.

### The copies, and which one you read

There are two copies of the data, and the runbook names both so neither can be
mistaken for the other:

| Copy | Where | Freshness |
|---|---|---|
| the object store | `s3:https://s3.nl-ams.scw.cloud/fleet-backups/fleet`, versioned, deleted objects kept 30 days | every target's scheduled capture |
| the durable copy | `vault.example:/srv/timemachine/fleet/restic` | `fleet-second-copy.timer`, weekly on Sunday 08:10, `Persistent=true`; refreshed by `fleet-backup second-copy` |

```mermaid
flowchart LR
    T["Every target: sqlite / files / quiesced captures"] --> OS["s3-compatible object store — fleet-backups/fleet, versioned, 30-day expiry"]
    OS -->|"daily restic copy"| M["staging.example — /srv/backup-mirror — CACHE, not a restore source of record"]
    OS -->|"weekly pull, Sun 08:10"| S["vault.example — /srv/timemachine/fleet/restic — DURABLE second copy"]
    OS -->|"restore"| R["restore into /var/tmp, then into place"]
    S -->|"restore when the object store is unreachable"| R
```

The LAN mirror on `staging` is **not** one of them: it is a cache, rebuilt from the
object store, and a restore that read it says so as a convenience, not as a copy.

**A restore records which copy it read.** Two copies with no record of the one
used is the ambiguity the copy holder's uniqueness exists to remove. State it in
the incident note as `<target> ← <copy>, snapshot <id>` — `vault.example` or the
object store — every time, including when the copy was the only one reachable.

## A host

A fresh Debian 13 x86_64 target at the provider, reachable by SSH, nothing else.

```bash
# 1. Bootstrap as root. Idempotent; touches hostname, /etc/hosts, the user, its key.
ssh root@<new-ip> 'bash -s' < scripts/bootstrap-droplet.sh <target-fqdn>

# 2. Package index, then the stacks a fresh image lacks but the deploy files assume.
ssh operator@<new-ip> 'sudo apt update && sudo apt install -y git gnupg curl ca-certificates'

# 3. The repository. It is the only copy of the configuration (see below).
#    From the operator's target, until the mirror in PLAN's backlog exists:
tar czf - --exclude .venv --exclude var --exclude .git . \
  | ssh operator@<new-ip> 'mkdir -p ~/work/servers && tar xzf - -C ~/work/servers'

# 4. The declaration validates before any deploy file runs.
ssh operator@<new-ip> 'cd ~/work/servers && python3 surface.py --validate'

# 5. The deploy files, in the order of "The order" above, from a target with uv.
uv run pyinfra inventory.py deploy/etckeeper.py      --limit <target>
uv run pyinfra inventory.py deploy/shelter.py        --limit <target>
uv run pyinfra inventory.py deploy/hygiene.py        --limit <target>
uv run pyinfra inventory.py deploy/upgrade_policy.py --limit <target>
uv run pyinfra inventory.py deploy/stacks_host.py     --limit <target>   # a container host (D39)
uv run pyinfra inventory.py deploy/stacks.py          --limit <target>   # its stacks (D40)
uv run pyinfra inventory.py deploy/caddy.py          --limit <target>
uv run pyinfra inventory.py deploy/unpe.py           --limit <target>   # the deployment's own file
uv run pyinfra inventory.py deploy/monitor_pusher.py --limit <target>
uv run pyinfra inventory.py deploy/security.py       --limit <target>
uv run pyinfra inventory.py deploy/imagewatch.py      --limit <target>
uv run pyinfra inventory.py deploy/reboot_schedule.py --limit <target>  # internal and scratch only

# 5b. The per-role stages — only on the target the declaration gives them to.
uv run pyinfra inventory.py deploy/monitor.py        --limit dev.example.com
uv run pyinfra inventory.py deploy/watchdog.py       --limit apps.example.com
uv run pyinfra inventory.py deploy/git_server.py     --limit staging.example
uv run pyinfra inventory.py deploy/vmhost.py         --limit staging.example

# 5c. Backups last.
uv run pyinfra inventory.py deploy/backup.py         --limit <target>

# 6. Prove it.
uv run python observe.py <target> && uv run python drift.py
```

`ssh_user` and the address come from `surface.TARGETS`; a rebuilt host keeps the
declaration's name, and the address in the declaration is only there for the routes
that allowlist it.

**Manual:** creating the target is a provider action. An agent does not call the
provider API (D7's sibling rule for DNS).

## The customer target

As [A host](#a-host), plus three things that make it different, in this order.

1. **Approval first.** `storefront.example.com` is the `customer` class: a plan, then
   explicit words, then execution (BRIEF D3). A rebuild is not exempt because it is
   urgent.
2. **Then DNS.** The record points at the old address until a human changes it. Until
   it propagates, Caddy's HTTP-01 challenge cannot complete and the site is down for
   a reason that looks like a broken deploy.
3. **Then the app's own files, before its unit starts.** The deployment's code is a
   git clone (`shop-site/storefront-app`) — clone it to
   `/srv/storefront-app` first. Its secrets are in the backup repository,
   captured as the `env` entry of the rendered scope (`/etc/fleet-backup/scope.json`),
   so a rebuilt target does not have to guess them:

   ```bash
   sudo restic -r "$REPOSITORY" restore latest --target /var/tmp/restore \
     --path /srv/storefront-app/.env
   sudo install -o operator -g operator -m 644 \
     /var/tmp/restore/srv/storefront-app/.env /srv/storefront-app/.env
   ```

   The mode is the declared one (`surface.ENV_FILES`), and drift observes it, so a
   target whose `.env` is missing or mis-moded is a finding, not a surprise. The unit
   (`storefront-app.service`) starts only after both exist — started before them, it
   reads an environment that is not there.

```bash
dig +short shop.example.org                 # the old address, until the record changes
dig +short shop.example.org @192.0.2.53       # and at the resolver the browser will use
```

Verification, after propagation:

```bash
curl -sI https://shop.example.org | head -1     # 200 or the redirect the site intends
```

**Manual:** the DNS record and its propagation. No agent calls a registrar API.

**Not proven by any drill:** this step. A guest has no public name, so ACME never
runs there.

## The operator's target

**This is the exposure.** The repository has no remote: it lives on one laptop and
nowhere else. Losing the laptop loses the fleet's definition, its decisions and this
document. Everything else in this runbook assumes that has not happened.

What exists today:

- The declaration and every deploy file: this repository, one copy.
- The data: the restic repository in s3-compatible, versioned, plus the durable copy on
  `vault.example` (`/srv/timemachine/fleet/restic`, weekly) and the LAN mirror on
  `staging` (a cache, not a durability tier).
- The secrets: the password manager (repository password, bucket key, push token).

The fix is decided (BRIEF D28, 2026-11-10) and live: an SSH-only git server on
`staging.example` — a `git` user with `git-shell`, bare repositories under `/srv/git`,
this repository pushed from this target, and the ten active GitHub repositories
mirrored (four private) — implemented by `openspec/changes/archive/2026-11-13-git-second-copy`. It
is not a forge and adds no public route. The first push was `5d3f412` on
2026-11-10; the recovery path is:

```bash
git clone git@staging.example:/srv/git/servers.git
```

The copy is only as fresh as the last push: `githooks/post-commit` pushes every
commit to the mirror, and its warning (staging asleep) is retried by hand with
`git push staging --all`. The bundle
stays the zero-dependency fallback when the LAN is unreachable:

```bash
git bundle create /path/to/offline/targets-$(date +%F).bundle --all
```

## Last drill

Run 2026-11-10 on a disposable guest, `staging.example` → KVM → Debian 13 x86_64
(`surface.VIRT`). Stage boundaries are wall clock, and the commands are as executed.

| Stage | How | Duration |
|---|---|---|
| create and boot the target | `uv run python vm.py new vm-drill` | 17 s |
| package index + git | `apt update && apt install -y git` | 7 s |
| repository onto the target | `tar` over ssh from the operator's target | 2 s |
| declaration validates | `python3 surface.py --validate` | <1 s |
| etckeeper applied | `pyinfra vm-drill deploy/etckeeper.py` | 40 s |
| **total to a rebuilt, validated host** | | **66 s** |

**That number is the software stack up to etckeeper, and nothing more.** Caddy, the
deployments and the backup runner are not in it: a guest has no route to serve, no
bucket credentials and no scope, so adding them would have measured a fiction.

**The measurement predates the order above.** The order grew to twelve stages on
2026-11-13 — the firewall, the apt policy, the pusher and the security watch were
not in it when this was timed — so 66 s describes a rebuild that stops four stages
early. The section below records the drill that followed the current order.

### The drill that followed the order, 2026-11-13

On a fresh `vm-1` guest (`vm.py new`, Debian 13, `6.12.115`), the deploy files run in
the order above from the operator's target. `risk_of('vm-1')` resolves to
`scratch`.

| Stage | What it did on a guest | Time |
|---|---|---|
| `deploy/etckeeper.py` | 4/4 — repository initialised, daily autocommit enabled, one commit verified | 12 s |
| `deploy/shelter.py` | 8 changed, 1 unchanged — `ufw` and `fail2ban`, ssh admitted **before** the firewall is enabled; `ufw status` afterwards: `active`, `deny (incoming)` | 12 s |
| `deploy/hygiene.py` | 2/2 — converges nothing on a cloud image; the daemon it masks is `staging`'s | 1 s |
| `deploy/upgrade_policy.py` | 5/5 — two packages, two drop-ins, the read-back | 4 s |
| `deploy/caddy.py` | 8/8 — **the M8 finding is closed**: a fresh guest now installs `gnupg` from this file and the signing-key step succeeds | 10 s |
| `deploy/unpe.py` | **stopped**: `'demo-site' has no file upstream on 'vm-1'` — a guest declares no route | 1 s |
| `deploy/monitor_pusher.py` | **stopped** at the secret guard; `push.env` is placed by hand | 1 s |
| `deploy/security.py` | **stopped** at the same guard | <1 s |
| `deploy/monitor.py` | **refused**: the prober is a single instance, and the declaration routes it elsewhere | <1 s |
| `deploy/watchdog.py` | **refused**: runs only on the second sender | 1 s |
| `deploy/git_server.py` | **refused**: `vm-1` is not the declared git target | <1 s |
| `deploy/vmhost.py` | **refused**: `vm-1` declares no test bed | 1 s |
| `deploy/backup.py` | **stopped** at the manual repository password | 4 s |

**The five stages that converge take 39 s**, on top of the 66 s to a validated host
— which this drill did not re-measure, because `vm.py` creates the guest and the
declaration validated on the operator's target rather than on the guest.

**What it proves.** The ordered sequence turns a fresh Debian image into a host with
a firewall, an apt policy, an edge and an `/etc` history — and the ordering is
visible in the artifact it produces: `git -C /etc log` on the guest carries
`install caddy`, because etckeeper was applied before Caddy was.

**What it does not prove**, and why, at the stage it occurs: the public edge (a
guest has no name), the push path (no token), the bucket (no credential), the
customer's approval gate (a human step), and the four per-role stages — each of
which is already proven live on the one target the declaration gives it to, and
each of which refuses to run anywhere else, which is the drill's evidence that a
rebuilt target cannot take on a fleet role by accident.

A second drill on 2026-11-10 pushed past etckeeper and measured what the later
stages actually do on a guest:

| Stage | Result |
|---|---|
| `deploy/monitor_pusher.py` | plans cleanly — it asks `risk_of`, which answers `scratch` for a guest |
| `deploy/caddy.py` | **failed**: `sh: 1: gpg: not found`. A fresh image has no `gnupg`, and the fleet targets have had it for months |
| `deploy/backup.py` | **3 s, then it stops on purpose**: the scope now answers for a guest (no captures), and the run refuses with `install -m 0400 … /etc/fleet-backup/password` — the one step that is manual |

That is the drill doing its job: the two stages past etckeeper were a missing
prerequisite and an assumption in the code, neither visible from a target that already
worked. Both are closed — `deploy/caddy.py` installs `gnupg`, `curl` and
`ca-certificates` itself, and `backup_scope` answers for a `vm-*` name with an empty
capture set (`fleet-rebuild-gaps`). What remains at the last stage is the credential,
which is manual by design and now fails with the command that fixes it.

Not exercised in this drill, and why: DNS and ACME (no public name on a guest), the
provider's target creation (a console action), and the customer approval gate (a human
step). A reboot is no longer on this list: M7 rebooted the customer target on
2026-11-12, from `6.12.41` to `6.12.116` in **32 s**, with `storefront-app.service`
active and both listeners back on `127.0.0.1` — a guest rebuild is still not
expected to reproduce that, but the reboot itself is measured rather than planned
(`openspec/changes/archive/2026-11-13-upgrade-and-reboot`).

Found while drilling, and recorded rather than fixed:

- **`tar` on macOS emits `LIBARCHIVE.xattr` warnings** into the stream. Harmless, but
  they bury the output an operator is reading mid-incident: prefix the copy with
  `COPYFILE_DISABLE=1`.
- The repository copy is a `tar` pipe because **the repository has no remote**. That
  is the exposure in [The operator's target](#the-operators-target), not a detail
  of this command.
