# data-backup Specification

## Purpose

Keeps the fleet's unreproducible data recoverable: what is captured, how a
consistent copy is taken while a service runs, where the copies live, how a run
proves it happened, how long copies are kept, and how a restore is proven before
anyone relies on it.

## Requirements

### Requirement: Unreproducible data is captured off-box

The system SHALL capture, off the target's own disk, every data path the
inventory declares for a deployment that persists state. Content that a rebuild
from the repository can recreate MUST NOT be captured, so the copy stays small
enough to verify. A transfer deployment's content is not state; the
configuration it keeps in order to serve that content is.

#### Scenario: Deployment that persists state
- **WHEN** a target hosts a deployment whose inventory entry declares persistence
- **THEN** a backup run from that target stores those paths in the off-box
  repository

#### Scenario: Rebuildable content
- **WHEN** a path belongs to a deployment that a rebuild from the repository
  recreates — a static site, a compiled artefact, a container image
- **THEN** it is not part of the capture set

#### Scenario: Content that exists to be transferred

- **WHEN** a deployment exists to receive and serve files a person transfers to it
  or downloads from it
- **THEN** the transferred content is covered by no capture, because the durable copy
  is wherever the person keeps it and a restore recreates an empty transfer surface
  rather than losing data

#### Scenario: The configuration a transfer service keeps

- **WHEN** such a deployment holds accounts, shares or settings that a restore could not
  recreate from the transferred files
- **THEN** they are declared as the deployment's data and captured, because they are
  state even though the content they point at is not

#### Scenario: The secret a transfer service holds

- **WHEN** a deployment whose transferred content is not captured is guarded by a secret
  file named in the declaration
- **THEN** that file is still captured, because a secret file is captured on its own
  account and not as the deployment's data

### Requirement: A live database is captured consistently

A capture of a live SQLite store SHALL be taken through a method that yields a
consistent copy — while the writer runs, or with the writer stopped — and MUST NOT
be a copy of the live database file, which omits or half-applies the write-ahead
log.

#### Scenario: Capture while the service is up
- **WHEN** a backup runs against a target whose deployment is running and holds an
  uncheckpointed WAL
- **THEN** the captured database opens, passes an integrity check, and contains
  the rows that were committed before the capture began

#### Scenario: Copy of a live file
- **WHEN** a capture would read the database file directly while its service runs
- **THEN** the capture refuses and reports the path as uncaptured

### Requirement: One off-box repository, written by push

The primary destination SHALL be a single restic repository in s3-compatible object
storage, written by each target over HTTPS. A capture MUST NOT require any
inbound connection to a target on the LAN, because no LAN host is reachable from
a VPS.

#### Scenario: Target on a VPS
- **WHEN** a backup runs on a target that the LAN cannot reach
- **THEN** it completes by pushing to the object-storage endpoint

#### Scenario: The local mirror is gone
- **WHEN** the LAN mirror has been wiped
- **THEN** every target's data can still be restored from the object-storage
  repository alone

### Requirement: The local mirror is a cache, not a durability tier

`staging.example` SHALL hold a mirror of the repository for restore speed. The mirror MUST NOT be
counted as a copy: it shares a target with staging and is expected to be lost in a reinstall. A
second copy held on the target the inventory declares as the durable copy holder SHALL be counted
as a copy, and no report the system produces MAY describe the mirror as the fleet's second copy.

#### Scenario: Mirror lost in a reinstall
- **WHEN** `staging.example` is reinstalled and its disk is wiped
- **THEN** no restore path depends on the mirror, and the mirror is rebuilt from
  the object-storage repository

#### Scenario: Restoring on the LAN
- **WHEN** a target is restored while the mirror is present
- **THEN** the restore reads from the mirror and does not pull the data over the
  internet

#### Scenario: The system counts the copies it has
- **WHEN** any report states how many copies of the fleet's data exist
- **THEN** it names the object-storage repository and the durable copy holder, and it does not
  count the mirror

### Requirement: The destination survives a compromised target

The bucket SHALL keep deleted objects recoverable for a defined window, so a
target that holds the write credential cannot erase the history it writes.
Versioning SHALL be enabled, non-current versions SHALL expire on a bounded
policy, and static website hosting MUST be off.

#### Scenario: A target deletes a snapshot
- **WHEN** a target removes or overwrites an object in the repository
- **THEN** the previous version remains retrievable until the expiry window
  elapses

#### Scenario: Bucket exposes itself
- **WHEN** the bucket is checked and reports website hosting enabled
- **THEN** the backup preflight fails and no run proceeds

### Requirement: Backup credentials are least-privilege

The backup job SHALL authenticate with a project-scoped object-storage credential
that can list, read, write and delete objects and read bucket configuration, and
MUST NOT act on the organization's control plane. IAM cannot scope below a project,
so reach across sibling buckets is accepted, bounded by versioning and the 30-day
expiry. The durable copy holder SHALL use that same credential: its run reads the
repository and MUST NOT write to it.

#### Scenario: Administrative credential
- **WHEN** the configured key can read the organization's IAM policies
- **THEN** the preflight refuses to run and names the credential to replace

#### Scenario: Object-storage credential
- **WHEN** the configured key lists the repository bucket, reads its versioning
  and website settings, and is refused by the IAM API
- **THEN** the run proceeds

#### Scenario: The copy's run writes nothing to the repository
- **WHEN** a second-copy run executes
- **THEN** every restic command against the object store is a read, and the only
  `forget`/`prune` in the run targets the local repository

### Requirement: The repository password is recoverable and never in the repository

The restic password SHALL exist as a root-only file on each target and as a
second copy in the operator's password manager. No copy of it, and no secret
value from a captured file, MAY appear in the repository, a plan, or a log.

#### Scenario: Password file lost on one target
- **WHEN** a target's password file is deleted but the password manager copy
  exists
- **THEN** the file is restored and the existing repository remains usable

#### Scenario: Secret value in output
- **WHEN** a plan, run log, or observation is produced for a target whose
  environment file is captured
- **THEN** the output names the file and never renders its contents

### Requirement: Every scheduled run proves it happened

Each target SHALL run its capture on a recurring schedule that survives a missed
window, and a successful run SHALL record a completion timestamp in observed
state. A run that has not succeeded within its own interval SHALL be reported as
drift.

#### Scenario: The box was asleep
- **WHEN** a target is suspended across its scheduled time and wakes later
- **THEN** the missed run starts after wake rather than being skipped

#### Scenario: No run for an interval
- **WHEN** a target has no recorded successful run inside the expected interval
- **THEN** the observation reports the backup as stale and names the target

#### Scenario: A run fails
- **WHEN** a capture exits non-zero
- **THEN** no success timestamp is recorded, so the following observation reports
  the target as stale

#### Scenario: A manual run does not excuse the schedule
- **WHEN** run is invoked from the timer, it SHALL be recorded as the scheduled
  run, separately from any ad-hoc run
- **THEN** a hand-run that succeeds afterwards does not clear a scheduled failure,
  and drift continues to report the scheduled run as stale until one succeeds

#### Scenario: A retired path cannot break the next run
- **WHEN** a retirement deletes a declared data path
- **THEN** the same change re-renders the target's capture scope so the next
  scheduled run captures the current declaration rather than failing on a path
  that no longer exists

### Requirement: Repository integrity is verified on a schedule

The repository SHALL be checked for corruption on a recurring schedule, and the
result of the most recent check SHALL be recorded in observed state. A failed or
overdue check SHALL be reported, because one repository holds every target's
history and a corrupt pack reaches all of them at once.

#### Scenario: Check passes
- **WHEN** a scheduled check completes without errors
- **THEN** the pass is recorded with its timestamp

#### Scenario: Check fails
- **WHEN** a check reports a damaged pack or exits non-zero
- **THEN** the failure is recorded and reported as a finding naming the target

#### Scenario: Check silent
- **WHEN** no check has passed inside the expected interval
- **THEN** the absence is reported rather than assumed

### Requirement: Retention is bounded by a stated policy

Snapshots SHALL be pruned by a stated retention policy, and pruning SHALL happen
only through the reviewed scheduled job. On the customer target that job is the
single sanctioned exception to the rule against pruning there.

#### Scenario: Retention runs on the customer target
- **WHEN** the scheduled job applies its retention policy on
  `storefront.example.com`
- **THEN** snapshots outside the policy are removed and the repository does not
  grow without bound

#### Scenario: Prune attempted outside the job
- **WHEN** an operator or agent runs a prune by hand on the customer target
- **THEN** it is not covered by the exception and is refused as before

### Requirement: A backup is not working until a restore has been proven

The system SHALL restore the customer's database to a scratch path and verify
its integrity — at least once before any change deletes data, and monthly
afterwards — recording the result with a timestamp.

#### Scenario: Drill passes
- **WHEN** the drill restores `storefront.db` to a scratch path and the integrity check
  returns no errors
- **THEN** the pass is recorded with its timestamp and the restore is deleted

#### Scenario: Drill fails under a pending deletion
- **WHEN** the drill fails while a change intends to delete that data
- **THEN** the deletion does not proceed and the failure is reported

### Requirement: Data is archived and verified before it is deleted

Data belonging to a deployment that a later change retires SHALL be captured to
the repository and verified as restorable before that change deletes anything.

#### Scenario: Archive taken, not verified
- **WHEN** a retirement is about to delete a path whose archive has not been
  verified
- **THEN** the path is reported as uncaptured and the deletion is blocked

#### Scenario: Archive verified
- **WHEN** the archive is listed in the repository and its snapshot passes a
  restore check
- **THEN** the retirement may proceed

### Requirement: Every declared persistent data path is covered by a capture

Every data path declared for a persisting deployment SHALL be covered by at least
one capture at that path or below it. A declaration with an uncovered path MUST
be rejected rather than reported as a complete backup scope.

#### Scenario: A persistent deployment has an uncovered path
- **WHEN** a deployment declares multiple data paths but a path has no capture beneath it
- **THEN** inventory validation fails and names the uncovered path

### Requirement: A quiesced capture requires a successful stop

A capture that requires a writer to be stopped MUST NOT copy its data unless the
stop operation succeeds. A failed stop SHALL be recorded as a failed capture,
and any service already stopped by the run SHALL still be restarted.

#### Scenario: Stop operation fails
- **WHEN** a quiesced backup cannot stop its declared writer
- **THEN** the path is not copied and the run records a failure

### Requirement: Backup operation exceptions are recorded as failures

An exception or timeout during capture, retention, repository check, or mirror
execution SHALL be recorded in status as a failure of that operation. A failed
retention operation MUST NOT leave the run recorded as fully successful.

#### Scenario: Retention times out after a successful capture
- **WHEN** the capture succeeds but the retention command times out or raises an execution error
- **THEN** status reports retention failure and the scheduled run is not reported as successful

#### Scenario: Repository check times out
- **WHEN** a scheduled repository check times out or raises an execution error
- **THEN** status records the failed check and monitoring reports it

#### Scenario: Mirror operation times out
- **WHEN** the mirror command times out or raises an execution error
- **THEN** status records the mirror failure without treating the mirror as a durable backup copy

### Requirement: Repository check and mirror freshness are reported

A missing or overdue repository check SHALL be reported once the check's expected
interval has elapsed. A failed or overdue mirror refresh SHALL be reported
separately from the primary off-box backup's health.

#### Scenario: No repository check has passed in its interval
- **WHEN** the expected check interval elapses without a recorded pass
- **THEN** drift or monitoring reports the missing or overdue check

#### Scenario: Mirror refresh has failed or gone stale
- **WHEN** the mirror records a failure or has no successful refresh within its configured interval
- **THEN** monitoring reports the mirror as stale while continuing to treat object storage as the durable copy

### Requirement: One failed backup attempt produces one finding per reporting surface

When the same scheduled attempt is represented in both general and scheduled
status, each reporting surface SHALL report the underlying failure once rather
than duplicating the same incident.

#### Scenario: Scheduled capture fails
- **WHEN** a scheduled capture failure is present in both top-level and scheduled status
- **THEN** drift and the fleet monitor each emit one finding for that attempt

### Requirement: A test-bed guest has a capture scope that declares nothing

The capture scope SHALL be derivable for a test-bed guest, and that scope MUST
declare no captures and no archive. It SHALL carry the same repository, credential
paths and retention policy as any other scope, and a scheduled hour that does not
collide with a declared target's.

#### Scenario: A guest's scope
- **WHEN** the scope is derived for a name matching the test-bed prefix
- **THEN** it names that target, carries the fleet repository and retention
- **AND** its captures and archive are empty

#### Scenario: A guest's schedule hour
- **WHEN** the first-run hour is derived for a guest
- **THEN** it falls after every declared target's hour, so two targets never push together

#### Scenario: An unrecognised name is still refused
- **WHEN** the scope is derived for a name that is neither declared nor test-bed shaped
- **THEN** the derivation raises, as before

### Requirement: A declared capture counts only once it is rendered on its target

A capture declared in `surface.FLEET_CAPTURES` SHALL be trusted only when the target's
rendered capture scope contains it. Observation SHALL record the rendered scope, and drift
SHALL report one finding per declared capture whose path is absent from it, naming the path
and the deploy file that renders the scope.

A snapshot that carries no rendered scope MUST NOT be read as an empty one: absence of the
observation is not evidence that the target was given nothing.

#### Scenario: A declared capture that was never rendered
- **WHEN** a capture is declared for a target and the target's rendered scope does not contain its path
- **THEN** drift reports the declared path as missing from the rendered scope
- **AND** the finding's resolution names `deploy/backup.py` limited to that target

#### Scenario: A rendered scope that matches the declaration
- **WHEN** every declared capture for a target appears in the rendered scope with the same path, kind and stop target
- **THEN** drift reports nothing for that target

#### Scenario: An older snapshot without the observation
- **WHEN** a snapshot was written before the rendered scope was observed
- **THEN** drift reports no capture finding for that target, because a record that was never taken cannot be a failure

### Requirement: One declared target holds the durable copy

The inventory SHALL declare exactly one target as the durable copy holder, and a declaration with
two SHALL be rejected rather than resolved by preference. That target SHALL hold a restic copy of the
repository on disk, refreshed on a schedule that survives a missed window, and each run SHALL record
a completion timestamp and a snapshot count in observed state.

#### Scenario: The weekly copy runs
- **WHEN** the copy's timer fires on the declared target
- **THEN** it pulls every snapshot the object store holds into the local repository and records the
  completion time and snapshot count

#### Scenario: Two targets claim the role
- **WHEN** `surface.py` is imported and two targets declare the durable copy flag
- **THEN** validation fails and names both targets, because two copies with no record of which one
  restores is the ambiguity the role exists to remove

#### Scenario: A target lacks the role
- **WHEN** a deploy file asks for the durable copy holder
- **THEN** it receives the declared name, and a fleet with no such target yields nothing rather
  than a default

### Requirement: The second copy is pulled, never pushed

The copy SHALL be taken by the holder reading the object store; no target MAY gain an inbound path
to make it possible. A run that cannot reach the object store SHALL be recorded as a failure of the
copy, leaving the previous local snapshots intact.

#### Scenario: The object store is unreachable
- **WHEN** a scheduled copy cannot reach the object store
- **THEN** the run is recorded as failed, the previous local snapshots are left intact, and the
  failure is reported against the copy rather than against a target's capture

#### Scenario: A push is proposed as the transport
- **WHEN** a design or a plan makes a target write to the LAN copy directly
- **THEN** it is refused, because no LAN host accepts an inbound connection from a VPS

### Requirement: The second copy's freshness is reported in its own right

A failed or overdue second-copy refresh SHALL be reported as its own finding, distinct from the
mirror's freshness and from any target's capture health, so that a stale copy cannot be read as a
stale mirror and a healthy primary cannot hide a missing second copy.

#### Scenario: The copy has not run in its interval
- **WHEN** the copy's expected interval elapses without a recorded success
- **THEN** drift reports the copy as stale, naming the timer and the verb that refreshes it

#### Scenario: The primary is healthy and the copy is not
- **WHEN** every target's capture succeeded and the second copy has not run for longer than its
  interval
- **THEN** one finding is reported, against the copy, and the primary is still reported healthy

### Requirement: A target may be enrolled with fleet captures only

A declared target with no deployment, no declared data path and no application capture SHALL be
derivable a capture scope. That scope MUST carry the fleet repository, credential paths, retention and
one fleet-scoped capture, and its archive MUST be empty. Its backup health SHALL be judged by its
timer's own record, and a missing record SHALL be reported as `stale` naming the timer.

#### Scenario: The scope of a box with no deployments
- **WHEN** the capture scope is derived for a declared target with no deployment
- **THEN** every capture in it is a fleet path, and no capture names a deployment
- **AND** the scope carries the fleet repository, credential paths and retention unchanged

#### Scenario: The archive stays empty
- **WHEN** the scope is derived for a target whose `pre_retirement` is not `required`
- **THEN** its archive is empty, because nothing on that target belongs to a retired deployment

#### Scenario: Health is the timer's record
- **WHEN** the timer has never run and the status file is absent
- **THEN** drift reports `stale` naming the timer, and not a missing deployment capture

#### Scenario: The schedule does not collide
- **WHEN** the schedule hour is derived for that target
- **THEN** it differs from every other declared target's hour and from a test-bed guest's
