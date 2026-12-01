---
name: fleet-deploy
description: Build @@name@@ and ask the fleet to deploy it to @@host@@. Use when asked to deploy, release, or update this project. This repository cannot reach a target; the deployment is declared and applied from the `targets` repository.
---

# fleet-deploy

`@@name@@` runs on `@@target@@` behind `@@host@@`. The fleet declares that in
`~/work/servers` — this repository declares only what it knows about itself, in
`fleet.toml`.

## Build

```
@@build_command@@
```

It must exit 0 before anything leaves this target. It writes `@@artifact_name@@`,
and the deploy refuses a build whose members are missing rather than installing a
half-built tree.

## What ships

`@@artifact_name@@` is uploaded into a content-addressed release directory on the
target and `current` is flipped to it; nothing is built there. What the process
needs at run time — its interpreter, and any variable not filled from the
declaration — is in the unit, on the target.

## Request a deploy

From the fleet repository, plan first:

```
cd ~/work/servers
FLEET_ARTIFACT=<this repository> uv run python tasks.py run -- \
  uv run pyinfra inventory.py deploy/@@slug@@.py --dry --diff --limit @@target@@ \
  --ssh-user operator --ssh-key ~/.ssh/id_ed25519
```

Read the diff, then run the same command without `--dry --diff`. On
`storefront.example.com` the apply needs approval **in words**; `@@target@@` is risk
class `@@risk@@`, and the fleet's rules decide what that allows.

## Never

- Connect to `@@target@@`, `scp` a build onto it, or restart a unit by hand. A deploy
  is planned and applied from the fleet repository, which is the only path that
  leaves a record.
- Keep a systemd unit, a proxy configuration or a deploy runbook in this repository.
  The fleet owns all three (`deploy/@@slug@@.py`, `surface.ROUTES` through
  `caddyfile.py`, `docs/runbooks/@@slug@@.md`), and a copy here will drift from what
  actually runs.
- Put a secret in a file, a command, or a diff. A variable with a value is declared
  as an env file in the fleet's `surface.ENV_FILES`, by path and mode, never by value.

## Where to look

| Question | Answer |
| --- | --- |
| What is declared about this project? | `~/work/servers/declarations/@@slug@@.py` |
| How is it installed? | `~/work/servers/deploy/@@slug@@.py` |
| How do I deploy it, step by step? | `~/work/servers/docs/runbooks/@@slug@@.md` |
| Why did the last deploy fail? | `cd ~/work/servers && python3 tasks.py` |