# Upgrades and reboots

One `apt` upgrade per target, then the reboot that makes the new kernel real, then
the standing policy that keeps it that way. `docs/BRIEF.md` D15 says automatic
updates are adopted in two steps — one manual `full-upgrade` per target first, then
unattended upgrades — and this is the first step, done once, in an order chosen
by who is watching while each target is down.

Three deploy files, separated by what a plan can show, because an approval for
one must not carry the others:

| File | What it does | Undo |
|---|---|---|
| `deploy/upgrade_now.py` | lock, `dpkg --audit` gate, `apt-get update`, `dist-upgrade --force-confold` | none |
| `deploy/reboot.py` | refuses unless a reboot is owed, then reboots and waits | none |
| `deploy/upgrade_policy.py` | installs `unattended-upgrades` + `needrestart`, writes two drop-ins, reads back | remove the two drop-ins |

## The order, and why it is the order

1. **`staging.example`** — disposable, so it is the canary for both the upgrade and the
   reboot, and it is the only target that lacked both policy packages, so it is the
   one that proves the install path.
2. **`apps.example.com`** — while the prober on `dev` still watches it.
3. **`dev.example.com`** — its downtime is covered by the watchdog on `apps`.
4. **`storefront.example.com`** — last, after every file has run somewhere else
   already. The upgrade, the policy and the reboot are three separate approvals
   there; the target is the customer's revenue and `AGENTS.md` requires the words.

A failure at any step stops the sequence. Nothing that changes a target starts
before the monitoring gate below is closed.

## The gate: M6's absence proof

The customer reboot is only safe once the absence path has actually fired, which
is why M6 task 6.2 held this change. Closed 2026-11-12: the host half was
received 2026-11-10 22:46 EET and the backup half was detected
2026-11-12 17:46:18Z. The backup *message* collided with a host reminder in the
same pass — one mail of two — and was accepted at the detection layer, with the
reasoning and what stays unverified in
`openspec/changes/archive/2026-11-12-monitor-fleet/tasks.md`, task 6.2. If a
future plant is run, read that first: stopping the whole timer cannot isolate the
backup message, because the 3 h host heartbeat and the 26 h backup heartbeat fail
on the same ticker.

## What the standing policy installs now

Since 2026-12-01 (D15, the owner's answer to the security watch's page) the policy
upgrades from the release archive as well as the security suite. Debian publishes a
growing share of its security fixes as point releases in `trixie/main` — glibc, grub,
sudo, rsync, patch — and a security-suite-only list left them unappliable forever while
the watch reported them every week.

That has three consequences an operator sees rather than infers:

- **A pending reboot is the normal state between reboots.** A point release can bring a
  kernel, and `Automatic-Reboot` stays `false`. The watch and `observe.py` report it, and
  `deploy/reboot.py` stays the only thing that reboots. The fleet therefore owes itself a
  reboot roughly when a point release lands, not once a year.
- **`needrestart` restarts a service whose library changed**, at the timer's hour
  (06:00 UTC plus the randomized delay). On the customer target that is a restart no one
  planned, and it is the accepted cost of the decision, not a fault.
- **There is no rollback (D5).** An upgrade the timer ran is as irreversible as one run
  by hand; the recovery path is the rebuild and the backup.

The read-back still compares the origin list exactly, so a target carrying the old
security-only list fails the plan rather than passing quietly:

```bash
uv run python tasks.py run -- uv run pyinfra inventory.py deploy/upgrade_policy.py \
    --limit <target> --dry        # the diff names both origin lines
```

## The commands, as executed

Every run is recorded: `tasks.py run -- …` keeps the command, the exit status and
the per-target result, so "did it happen" is a record rather than a recollection.

```bash
# The upgrade, on a public target.
uv run python tasks.py run -- uv run pyinfra inventory.py deploy/upgrade_now.py \
    --limit <target> --dry         # then without --dry, with -y

# The reboot, same shape.
uv run python tasks.py run -- uv run pyinfra inventory.py deploy/reboot.py \
    --limit <target> -y

# The policy: plan, apply, then re-dry. On a converged host the package
# operation and both writes report no change; the two read-only shell
# operations still list, because pyinfra reports every `server.shell`.
uv run python tasks.py run -- uv run pyinfra inventory.py deploy/upgrade_policy.py \
    --limit <target> --dry
```

**`staging.example` needs a loopback forward.** macOS denies local-network sockets to
the interpreter while allowing `ssh`, so a plan against it fails with
`[Errno 65] No route to host` even though `ssh staging.example` works (see
`AGENTS.md`). Present it on `127.0.0.1` with an inventory naming
`ssh_hostname: 127.0.0.1` and `ssh_port: 2222`.

The forward must be a **reconnecting loop**, not a single `ssh -L`, when the run
is a reboot — the forward dies with the host it points at, and `reboot_timeout`
would then expire against a target that is already up:

```bash
while true; do
  ssh -N -L 2222:127.0.0.1:22 -o ExitOnForwardFailure=yes -o ConnectTimeout=5 \
      -o ServerAliveInterval=5 staging.example
  sleep 3
done
```

The other three targets are public addresses and need none of this.

The upgrade does **not** restart a service of its own accord, but a package's
postinst can: on 2026-11-12 the `caddy` upgrade sent `SIGTERM` to the edge and
brought it back inside three seconds, while `storefront-app.service` kept its old
process throughout. Both are readable from the plan only if you know which
packages own units — the `deploy/*.py` files never restart anything, so a
restart that does happen belongs to the package and its postinst.

## The cadence: who reboots a target, and when

`deploy/reboot.py` is the operator's instrument — one target, its own approval. The
cadence is the other half: a target whose pending reboot has aged past the declared
threshold reboots itself inside the declared window, so the 168-hour rule the pusher
pages on becomes a backstop rather than the trigger.

`surface.REBOOT` is the single place it is declared, and `uv run python
reboot_policy.py` prints what it renders:

```
reboot cadence
  window      Tue 03:00–05:00 Europe/Bucharest
  threshold   120h behind the kernel, before the 168h rule the pusher pages on
  order       staging.example 03:00 · dev.example.com 03:15 · apps.example.com 03:30 · vault.example 03:45
  excluded    home.example — no pusher and no route…; storefront.example.com — a customer target…
```

The timer carries the zone (`OnCalendar=Tue *-*-* 03:15:00 Europe/Bucharest`), so a
target whose clock is UTC still fires at the operator's 03:15 and daylight saving
moves it correctly. `storefront.example.com` has no timer at all; `deploy/reboot_schedule.py`
refuses to give it one rather than trusting the operator to remember the `--limit`.

**Reading a decline.** The runner prints its decision to the journal on every run:

```
ssh <target> 'journalctl -u fleet-reboot -n 5 --no-owner -o cat'
```

Four answers, and three of them are normal: `no pending reboot`, `pending 20h,
threshold is 120h`, `this target rebooted 4h ago, inside the cooldown`. The fourth
is the one that matters — `this target is already reporting a problem` — and it
means the pusher is already failing that target's host predicates; fix those, and
the next window reboots it. The last decision is also recorded in
`/var/lib/fleet-reboot/state.json`.

**Pausing a target.** `sudo systemctl mask fleet-reboot.timer` stops the cadence on
that target until it is unmasked; nothing else reads the timer. Do that before a
maintenance window you are working inside, and unmask after.

## The reboot instrument

`deploy/reboot.py` runs a read-only preflight and then one `server.reboot`. The
preflight accepts **either** signal — `/var/run/reboot-required` exists, or a
`/boot` kernel that `sort -V` ranks above `uname -r` — and fails otherwise,
naming the running and the newest kernel. A reboot nothing asked for is a
self-inflicted outage, so the refusal happens before the reboot is reached.

`delay=5` lets the reply reach the controller; `reboot_timeout=600` is generous
on purpose, because a customer-target boot includes service startup and a timeout
there would be a false alarm about a target that is merely slow. A run where the
host does not answer fails, and that failure is the only thing the controller can
observe.

## After a reboot

This is the section `deploy/reboot.py`'s plan summary points at. Check in this
order, and treat a failure as the signal it is rather than retrying until it
passes:

1. **The host answers.** `ssh <target> 'uptime -p'` — `up 0 minutes` is the
   expected reading.
2. **The kernel is the new one.** `uname -r` must match the newest installed
   `linux-image-*`, and `/var/run/reboot-required` must be gone.
3. **No unit failed to come back.** `systemctl --failed --no-legend` empty. This
   is the first thing to look at when something is wrong, because a unit that
   failed at boot is usually the reason the next checks fail.
4. **The fleet units are up.** `caddy` where a target serves routes, `docker`
   where it has it, `fail2ban`, `fleet-backup.timer`, `fleet-monitor.timer`.
   **`staging.example` has no caddy at all** (`systemctl is-enabled caddy` →
   `not-found`); asserting it there is a false alarm, not a finding.
5. **The firewall is enforcing.** `sudo ufw status verbose` → `Status: active`,
   `Default: deny (incoming)`, and exactly 22/80/443. **Do not use
   `systemctl is-active ufw`:** Debian's `ufw.service` is a oneshot that applies
   the rules and exits, so the unit reads `inactive/dead` with `Result=success`
   on a target whose firewall is up. Measured on `apps` 2026-11-12.
6. **The routes answer.** Every host in `surface.ROUTES` for that target, at its
   declared status — `files.example.net` is a file dump whose `/` is
   legitimately `404`.
7. **The observers agree.** `uv run python observe.py <target>` then
   `uv run python drift.py` → no drift. On the customer target, additionally the
   next pusher run exiting 0 with a fresh gatus host result, and the next
   scheduled capture succeeding.

**What the observers cannot see.** Both signals have a floor, measured
2026-11-12:

- a route alert needs **three consecutive failed probes at 60 s** — about three
  minutes — so a fast reboot produces no alert and no recovery message;
- the watchdog on `apps` checks every **five minutes**, so a reboot shorter
  than that never reaches it.

Neither needs changing: a short reboot is not something to be paged about. But a
claim that monitoring "covers" a reboot is only true above those floors.

## What is not reversible

The upgrade and the reboot both. There is no downgrade path: D5 says recovery is
rebuilding the target from this repository and restoring its data, which is
[`recovery.md`](recovery.md), not an `apt` rollback. The plan for each run says
so, because otherwise the operator discovers it afterwards.

The policy *is* reversible: remove the two drop-ins and the packaged policy is
what remains. No packaged file is written, so nothing needs restoring.

## Kernel cleanup stays deferred

`Unattended-Upgrade::Remove-Unused-Kernel-Packages "false"` and
`Remove-Unused-Dependencies "false"`. The reference policy sets the first true so
a scheduled upgrade cleans up after itself; this fleet does not, because
`AGENTS.md` forbids deleting packages on the customer target and kernel cleanup has
not been reviewed for it. The measured cost is stated rather than discovered
later: `apps` carried 19 installed kernels at 17% disk and the customer target 23
at 25% on 2026-11-12 — a hygiene item for its own reviewed change, not a reason
to widen this one.

## Measured, 2026-11-12

| Target | Upgraded | Kernel before → after | Reboot |
|---|---|---|---|
| `staging.example` | 1 installed, 75 upgraded | `6.12.115+deb13.1` → `6.12.116` | canary, clean |
| `apps.example.com` | 7 upgraded | `6.12.63` (41 weeks up) → `6.12.116` | clean, no alert |
| `dev.example.com` | 1 upgraded (`tzdata`) | `6.12.113` → `6.12.116` | clean, no alert |
| `storefront.example.com` | 7 upgraded | `6.12.41` (436 days up) → `6.12.116` | watchable; **32 s**, edge 200 |

The customer reboot took **32 s** from `19:11:57Z` to `up 0 minutes`, with
`storefront-app` never restarting and all four routes 200 immediately afterwards.
The 20:00Z push afterwards is the first on the reboot-age runner: its decision is
`ok — root filesystem 25% used, 1 watched unit checked`, with none of the
"a reboot is required" warning the 19:00Z run carried.

**The baseline understated `staging` badly.** Its apt index was dated 2026-09-12, so
`apt list --upgradable` answered `0` against a two-month-old index and the run
then changed 76 package entries. `apps` and the customer target carried the same
index date but listed their real sets, so the lesson is not "stale indexes always
understate" — it is that the index age has to be checked per target rather than
assumed in either direction. `deploy/upgrade_now.py`'s plan summary therefore
prints the observed list only with the observation's timestamp.
