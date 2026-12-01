# Backup credentials and the `apps` sudo drop-in

Operator steps for `data-backup`. An agent may not perform them: one is a
s3-compatible Console action, the others move secret values by hand. Nothing here
writes a credential into this repository, a plan diff, or a shell transcript —
that is the reason the steps are manual.

Do these before applying `deploy/backup.py` to any target. The deploy file
refuses to run until they are done, and its preflight proves the key is scoped
rather than trusting the label on it.

## Before you start

On the Mac: `aws` (`uv stack install awscli`), `openssl`, and `SCW_ACCESS_KEY` /
`SCW_SECRET_KEY` exported from `~/.bash_profile`. From step 4 you also need
`SCW_DEFAULT_ORGANIZATION_ID`, which the IAM check uses.

## 1. Create the least-privilege IAM application

The `SCW_ACCESS_KEY` / `SCW_SECRET_KEY` in `~/.bash_profile` belong to your user
and are not the backup's to use. The backup job gets its own application key.

s3-compatible IAM **cannot scope a policy below a project** — "access management at
resource level is not yet available"; a rule's scope is a Project or the
Organization. The achievable least privilege is therefore a project-scoped
application key with no control-plane rights, which is what the preflight tests
for. Do not try to limit a rule to one bucket; that scope does not exist.

In the s3-compatible Console:

1. **IAM → Applications → Create application**, name it `fleet-backup`.
2. **IAM → Policies → Create policy**. Principal: the `fleet-backup`
   application. One rule, scope: the **Project** that owns
   `fleet-backups`. Permission sets, all four and nothing else:
   `ObjectStorageObjectsRead`, `ObjectStorageObjectsWrite`,
   `ObjectStorageObjectsDelete`, `ObjectStorageBucketsRead`.
3. **IAM → Applications → fleet-backup → API keys → Create**, then copy both
   halves into the password manager. The secret is shown once.

The policy must be **attached to the application**, not merely created: a key
whose policy lives on a user or a group authenticates fine and then fails every
call. Allow up to five minutes for a new rule to take effect — s3-compatible caches
permission changes, and testing too early is how a correct policy looks broken.

What these four sets buy: listing and reading, writing and deleting objects (what
restic needs), and reading bucket configuration (so the preflight can check
versioning and website state). What they do not buy: any IAM, account, billing or
project-management right — which is the property the preflight actually tests.

Verify before going further; both commands are read-only:

```bash
AWS_ACCESS_KEY_ID="$SCW_BACKUP_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$SCW_BACKUP_SECRET_KEY" \
AWS_DEFAULT_REGION=nl-ams aws --endpoint-url https://s3.nl-ams.scw.cloud --region nl-ams \
  s3api list-objects-v2 --bucket fleet-backups --max-keys 1
```

`AccessDenied` here means the policy is missing, attached to another principal, or
scoped to another project — the key is valid, it just grants nothing.

```bash
curl -s -o /dev/null -w 'IAM API: %{http_code}\n' \
  -H "X-Auth-Token: $SCW_BACKUP_SECRET_KEY" \
  "https://api.s3-compatible.com/iam/v1alpha1/policies?organization_id=$SCW_DEFAULT_ORGANIZATION_ID"
```

`403` is the wanted answer: the key cannot read IAM. `200` means the key is
administrative and must be replaced.

## 2. Export the scoped key on the Mac

`SCW_BACKUP_ACCESS_KEY` and `SCW_BACKUP_SECRET_KEY` are **new values from step 1**.
Nothing on the target has them yet, and the account-wide `SCW_ACCESS_KEY` /
`SCW_SECRET_KEY` already in `~/.bash_profile` are not them — those are the ones
this change exists to stop using. A s3-compatible API key is a pair: the access key
looks like `SCWxxxxxxxxxxxxxxxxx`, the secret key is a UUID.

Append to `~/.bash_profile`, quoting the values, then reload it:

```bash
# bucket-scoped backup key (s3-compatible IAM application `fleet-backup`)
export SCW_BACKUP_ACCESS_KEY='SCW...'
export SCW_BACKUP_SECRET_KEY='00000000-0000-0000-0000-000000000000'
```

```bash
source ~/.bash_profile
test -n "$SCW_BACKUP_ACCESS_KEY" && test -n "$SCW_BACKUP_SECRET_KEY" \
  && echo 'scoped key exported' || echo 'one of the two is still unset'
```

Never paste either value into a chat, a commit, or a file under `~/work`. If the
Console shows the secret only once, that is the copy to keep in the password
manager beside the repository password.

The preflight in `deploy/backup.py` reads these and never an AWS profile, so a
key that is really account-wide fails the `denied on project-backups` check
instead of passing quietly.

That `project-backups` bucket is **retained deliberately** for the reminder-app
project's future use — it is not part of the fleet backup set, and this runbook
does not authorise deleting it.

## 3. Create the repository password once

All four targets write to one repository, so they share one password. Losing it
loses every backup — there is no recovery path.

```bash
test -e ~/.config/fleet-backup-password   && echo 'EXISTS — do not regenerate; a new password locks you out of every snapshot'   || { openssl rand -base64 32 > ~/.config/fleet-backup-password && chmod 600 ~/.config/fleet-backup-password; }
```

This file is not a placeholder: if the repository already exists, generating a
second password silently orphans every snapshot in it. Record the value in the
password manager now, in the same entry as the API key.

The repository itself is created once, by the **first target you apply the deploy
file to**, after step 4 and step 5:

```bash
ssh <first-target> 'sudo -n /usr/local/bin/fleet-backup init'
```

It is safe to run again — an existing repository answers "already initialised".
Confirm the password still opens it:

```bash
ssh <first-target> 'sudo -n bash -c "export RESTIC_PASSWORD_FILE=/etc/fleet-backup/password; \
  . /etc/fleet-backup/credentials; export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION=nl-ams; \
  restic -r s3:https://s3.nl-ams.scw.cloud/fleet-backups/fleet cat config >/dev/null && echo readable"'
```

## 4. Place the two files on every target

The deploy file creates the directory and verifies modes; it never writes the
contents. Copy with `scp`/`install` so no value reaches a shell history.

Every target is passwordless now: `apps.example.com` received
`/etc/sudoers.d/zz-operator` on 2026-11-05, so §4a covers it too. §4b is kept for a
rebuilt target, where the drop-in does not exist yet and the first `sudo` prompts.

### 4a. The three passwordless targets

Guard first: an unset key would write an empty credentials file that looks
placed.

```bash
test -n "$SCW_BACKUP_ACCESS_KEY" && test -n "$SCW_BACKUP_SECRET_KEY" \
  || echo 'export the bucket-scoped key from step 2 first'
```

```bash
scp ~/.config/fleet-backup-password staging.example:/tmp/fleet-backup-password
scp ~/.config/fleet-backup-password dev.example.com:/tmp/fleet-backup-password
scp ~/.config/fleet-backup-password storefront.example.com:/tmp/fleet-backup-password
for target in staging.example dev.example.com storefront.example.com; do
  if ! ssh -o BatchMode=yes "$target" 'sudo -n true' 2>/dev/null; then
    echo "STOP: $target needs a sudo password — use 4b for it, and do not continue here"
    ssh "$target" 'rm -f /tmp/fleet-backup-password /tmp/fleet-backup-credentials'
    break
  fi
  ssh "$target" 'sudo install -d -m 0700 -o root -g root /etc/fleet-backup && \
    sudo install -m 0400 -o root -g root /tmp/fleet-backup-password /etc/fleet-backup/password && \
    rm -f /tmp/fleet-backup-password' \
    || { echo "FAILED on $target"; ssh "$target" 'rm -f /tmp/fleet-backup-password'; break; }
done
```

The credentials file is two lines, in the format the runner parses:

```bash
printf 'AWS_ACCESS_KEY_ID=%s\nAWS_SECRET_ACCESS_KEY=%s\n' \
  "$SCW_BACKUP_ACCESS_KEY" "$SCW_BACKUP_SECRET_KEY" > /tmp/fleet-backup-credentials
chmod 600 /tmp/fleet-backup-credentials
for target in staging.example dev.example.com storefront.example.com; do
  ssh -o BatchMode=yes "$target" 'sudo -n true' 2>/dev/null || { echo "STOP: $target needs its password first (4b)"; continue; }
  scp -q /tmp/fleet-backup-credentials "$target":/tmp/fleet-backup-credentials
  ssh "$target" 'sudo install -m 0400 -o root -g root /tmp/fleet-backup-credentials \
    /etc/fleet-backup/credentials && rm -f /tmp/fleet-backup-credentials' \
    || { echo "FAILED on $target"; ssh "$target" 'rm -f /tmp/fleet-backup-credentials'; }
done
rm -f /tmp/fleet-backup-credentials
```

### 4b. A target whose `sudo` still prompts, from inside a TTY

Stage both files first — `scp` needs no `sudo`:

```bash
scp ~/.config/fleet-backup-password apps.example.com:/tmp/fleet-backup-password
printf 'AWS_ACCESS_KEY_ID=%s\nAWS_SECRET_ACCESS_KEY=%s\n' \
  "$SCW_BACKUP_ACCESS_KEY" "$SCW_BACKUP_SECRET_KEY" > /tmp/fleet-backup-credentials
chmod 600 /tmp/fleet-backup-credentials
scp /tmp/fleet-backup-credentials apps.example.com:/tmp/fleet-backup-credentials
rm -f /tmp/fleet-backup-credentials
ssh -t apps.example.com
```

Then on the target, where the first `sudo` prompts once for the password:

```bash
sudo install -d -m 0700 -o root -g root /etc/fleet-backup
sudo install -m 0400 -o root -g root /tmp/fleet-backup-password /etc/fleet-backup/password
sudo install -m 0400 -o root -g root /tmp/fleet-backup-credentials /etc/fleet-backup/credentials
rm -f /tmp/fleet-backup-password /tmp/fleet-backup-credentials
exit
```

### 4c. Verify without printing a value

```bash
for target in staging.example dev.example.com storefront.example.com apps.example.com; do
  printf '%-22s ' "$target"
  ssh -o BatchMode=yes "$target" 'sha256sum /etc/fleet-backup/password 2>/dev/null | cut -c1-16; \
    stat -c "credentials %a %U %s bytes" /etc/fleet-backup/credentials 2>/dev/null' 2>&1 | tr '\n' ' '
  echo
done
```

The four password hashes must match each other and
`shasum -a 256 ~/.config/fleet-backup-password | cut -c1-16` on the Mac, and each
target must report `credentials 400 root` with a size larger than zero. Until the
drop-in is installed, `apps` reports `sudo: a password is required` here —
that is step 5, not a failed placement.

## 5. Install the passwordless sudo drop-in (done on all four targets)

**State 2026-11-19:** installed everywhere — `apps.example.com` on 2026-11-05, the
other three before it. This section is the procedure for a rebuilt target, not a
pending step.

`/etc` and the root-owned stores cannot be captured without it, and a `--dry`
plan there already needs it. This is an interactive session by necessity: `sudo`
prompts once for the password *before* the drop-in exists, which is exactly why
it cannot be scripted from the Mac.

```bash
ssh -t apps.example.com
```

Then on the target. The filename is `zz-operator`, and it must sort **after every other
file** in `/etc/sudoers.d`: sudo reads the directory in lexical order and the last
matching rule wins. Measured on `apps` on 2026-11-05, the directory holds
`90-cloud-init-users`, `operator`, `README` and `timeout` — so `operator` sorts after any
numeric prefix and silently re-imposes the password requirement. That is why
`58-operator`, and even `99-zz-operator`, installed cleanly and still prompted. `zz-` sorts
after `operator` and `timeout`; a filename containing `.` is ignored by sudo.

```bash
sudo ls -l /etc/sudoers.d/
sudo cat /etc/sudoers.d/operator /etc/sudoers.d/timeout 2>/dev/null
printf 'operator ALL=(root) NOPASSWD: ALL\n' | sudo tee /etc/sudoers.d/zz-operator >/dev/null
sudo chmod 0440 /etc/sudoers.d/zz-operator
sudo visudo -cf /etc/sudoers.d/zz-operator
sudo rm -f /etc/sudoers.d/99-zz-operator /etc/sudoers.d/58-operator
sudo -k
sudo -n true && echo 'DROP-IN WORKS' || echo 'DROP-IN STILL NOT APPLYING'
exit
```

If `sudo -n true` still asks for a password, the winning rule is not this file.
Diagnose from the same TTY:

```bash
sudo ls -l /etc/sudoers.d/
sudo grep -n 'NOPASSWD\|ALL' /etc/sudoers /etc/sudoers.d/* 2>/dev/null
sudo grep -n 'includedir\|#include' /etc/sudoers
```

The first listing shows whether a later-sorting file exists (rename this one
above it, keeping the two-digit prefix and no dot in the name — a filename with a
`.` in it is ignored by sudo). The second shows which rule grants what. The third
confirms `/etc/sudoers` actually includes the directory; without an
`@includedir /etc/sudoers.d` line nothing in it applies.

Keep the session open until the check from the Mac passes:

```bash
ssh operator@apps.example.com 'sudo -n true && echo "remote sudo ok"'
```

Removing `/etc/sudoers.d/zz-operator` returns `sudo` to password-required.

## 6. Verify the bucket and the key, read-only

Both checks use the backup key itself, because `ObjectStorageBucketsRead` is part
of its permission set — no account key is needed:

```bash
AWS_ACCESS_KEY_ID="$SCW_BACKUP_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$SCW_BACKUP_SECRET_KEY" \
AWS_DEFAULT_REGION=nl-ams aws --endpoint-url https://s3.nl-ams.scw.cloud --region nl-ams \
  s3api get-bucket-versioning --bucket fleet-backups
AWS_ACCESS_KEY_ID="$SCW_BACKUP_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$SCW_BACKUP_SECRET_KEY" \
AWS_DEFAULT_REGION=nl-ams aws --endpoint-url https://s3.nl-ams.scw.cloud --region nl-ams \
  s3api get-bucket-website --bucket fleet-backups      # NoSuchWebsiteConfiguration
AWS_ACCESS_KEY_ID="$SCW_BACKUP_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$SCW_BACKUP_SECRET_KEY" \
AWS_DEFAULT_REGION=nl-ams aws --endpoint-url https://s3.nl-ams.scw.cloud --region nl-ams \
  s3api list-objects-v2 --bucket fleet-backups --max-keys 1
```

Expected: `Status: Enabled`, no website configuration, and a listing that
succeeds. The IAM probe from step 1 must still return `403`.

These are the same checks the preflight runs at the top of `deploy/backup.py`, so
a plan is refused if any of them stopped being true. Note what is *not* checked
and cannot be: the key's reach across sibling buckets in the project. IAM cannot
scope below that level; versioning with a 30-day window is what bounds a
deletion.

## Region handling for the retirement gate

The retirement gate uses `restic snapshots` against the same S3-compatible
repository. Verified on `staging.example` on 2026-11-10: `restic cat config` can read the
repository with both `AWS_DEFAULT_REGION` and `AWS_REGION` unset, using the
installed credentials and password files. The gate therefore does not need an
explicit region for this endpoint and key; `fleet_backup.py` still sets
`AWS_DEFAULT_REGION=nl-ams` for scheduled operations. Repeat the check if the
endpoint, credentials, or Restic version changes.

Reproduction (repository config output is discarded):

```bash
sudo -n bash -c 'set -a; . /etc/fleet-backup/credentials; set +a; \
  export RESTIC_REPOSITORY=s3:https://s3.nl-ams.scw.cloud/fleet-backups/fleet \
         RESTIC_PASSWORD_FILE=/etc/fleet-backup/password; \
  env -u AWS_DEFAULT_REGION -u AWS_REGION restic cat config >/dev/null'
```

## What is still manual afterwards

Nothing. `staging.example` runs `fleet-backup mirror` — `restic copy` from the
object-storage repository to `/srv/backup-mirror` — from `fleet-mirror.timer`
daily at about 07:10, using the same password file. The mirror is a cache, and a
reinstall is expected to lose it; force a refresh with
`ssh staging.example 'sudo -n fleet-backup mirror'`.

## Restoring is not just `restic restore`

Captures are read as root, so a restore gives root-owned files. After restoring
`vikunja.db` or `storefront.db` to its live path, `chown` it to the service user before
the application starts, and check `/etc` modes rather than assuming them. The
drill verifies integrity and schema; ownership is exercised by the rebuild drill
in the next change.

## If the password is lost

The repository cannot be read; every snapshot in it is gone in practice. Only the
password-manager copy prevents that, which is why step 3 asks for it before the
files are placed.
