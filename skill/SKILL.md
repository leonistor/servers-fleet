---
name: servers
description: Operate a fleet from its declaration repository — read the declared surface, observe a target, check drift, and plan a change. Use when asked what is deployed where, whether a target is healthy or drifted, or to plan a deploy to any of the four targets. Never execute on storefront.example.com without explicit approval.
---

# servers

The repository at `~/work/servers-fleet` is the source of truth for four
targets and ~21 public hostnames. Read its `AGENTS.md` before doing anything —
it is the contract, not a suggestion.

## Read-only, always allowed

```
cd /Users/operator/work/servers
python3 surface.py                 # targets, routes, deployments, dispositions
python3 surface.py --validate      # the declaration is internally consistent
python3 observe.py <target>        # refresh the snapshot (writes only under snapshots/)
python3 drift.py                   # undeclared / missing / exposed / stale / unbacked
```

## A plan, also allowed on any target

```
pyinfra inventory.py deploy/<name>.py --dry --diff --limit <target> \
  --ssh-user operator --ssh-key ~/.ssh/id_ed25519
```

## Execution rules

| Target | Risk | Rule |
|---|---|---|
| `storefront.example.com` | customer | plan, then approval **in words**, then execute |
| `apps.example.com` | internal | execute from a reviewed deploy file, canary first |
| `dev.example.com` | internal | execute from a reviewed deploy file, canary first |
| `staging.example` | scratch | execute freely |

A reaction is not approval. Approval of one plan does not approve the next.

## Never

- Call a registrar API. DNS is manual; output instructions instead.
- Put a secret value in a file, a diff, or output. Reference env files by path.
- `docker system prune` or `apt autoremove` on the customer target.
- Run `restic prune` on the customer target by hand. Retention runs only through
  the reviewed `fleet-backup.timer` job; the first prune there was a `--dry-run`
  inside an approval.
- Treat `/srv/backup-mirror` on `staging.example` as a copy. It is a cache that a
  reinstall removes; the object-storage repository is the only copy.
- Edit `/etc/caddy/Caddyfile` by hand; it is rendered from `surface.ROUTES`
  through `caddyfile.py`. The proof procedure is `docs/caddyfile-rendering.md`.
- Disable `ufw` or `fail2ban` to unblock something. Every target admits only `22`,
  `80` and `443`; a service that needs to be reachable binds loopback behind the
  proxy instead.
- Delete a declared data path by hand. `deploy/retire.py` is the only deleter, and
  it refuses a path whose `pre-retirement` archive is missing.
