# git-server Specification

## Purpose
The fleet's own definition — `surface.py`, every deploy file, every decision —
must survive the laptop it was written on. This capability names one second copy
on a disposable host: an SSH-only server with no database, no web UI and no new
listener, holding this repository and a mirror of the external ones, captured by
the backup runner like any other declared path. A bare repository is chosen
because it has no secret to rotate, no forge to upgrade monthly and no
backup-consistency problem.

## Requirements

### Requirement: A second copy exists off the operator's machine

The declaration SHALL name exactly one git-server target, exactly one repository
that is pushed there from the operator's machine, and the external repositories
that are mirrored there. The target MUST NOT be the customer target. A clone from
the server SHALL yield the repository's history without the operator's machine.

#### Scenario: The definition is pushed
- **WHEN** the operator pushes the declared repository to the server
- **THEN** a clone from a machine that does not have the operator's copy returns
  the same history

#### Scenario: A second origin-less repository is declared
- **WHEN** the declaration names more than one repository with no origin
- **THEN** the inventory is rejected rather than picking one silently

### Requirement: The git server is SSH-only and adds no listener

Repositories SHALL be served over SSH by a user whose shell is `git-shell`, so
the account cannot run arbitrary commands. The git server MUST NOT add a public
route, a web UI or a non-loopback listener; the transport is the SSH port the
host already exposes.

#### Scenario: The server is observed
- **WHEN** the git server is applied and observed
- **THEN** the listening set is unchanged and drift reports no new listener

#### Scenario: The git account is used as a shell
- **WHEN** someone connects as the git user without a git command
- **THEN** `git-shell` refuses anything but the three git verbs

### Requirement: Mirrors refresh on a persistent schedule

Each declared external repository SHALL be cloned when absent and updated when
present by a timer that survives a sleeping host. One repository's failure MUST
NOT stop the others, and the run MUST report a non-zero result when any
repository failed.

#### Scenario: A repository is missing
- **WHEN** the mirror runs and a declared repository has no local bare copy
- **THEN** it clones the repository and reports success for it

#### Scenario: One repository fails
- **WHEN** a declared repository cannot be reached or authenticated
- **THEN** the other repositories are still refreshed
- **AND** the run exits non-zero and names the failed repository

#### Scenario: The host slept through the window
- **WHEN** the timer's scheduled time passed while the host was suspended
- **THEN** the run happens on wake rather than being skipped

### Requirement: The mirror credential is declared and read at run time

A private mirror SHALL require a credential declared by path and mode. The
deploy MUST refuse a missing or loosely-moded file before changing anything, and
MUST NOT write the value. The credential MUST NOT appear in the repository, a
diff, a unit file or a log; the service SHALL read it through a run-time
credential mechanism.

#### Scenario: The credential is absent
- **WHEN** a private repository is declared and its token file is absent or not
  `0400 root`
- **THEN** the deploy stops before any operation and prints the placement
  instructions

#### Scenario: The credential is rendered
- **WHEN** the deploy renders a unit, a scope or a plan
- **THEN** no output contains the token value

### Requirement: The git home is captured off-box

The git server's git home SHALL be a `files` capture scoped to that target, and the
capture MUST NOT be requested from a target that does not hold it. A capture
that races a push MAY be one ref stale; it MUST NOT be treated as a corrupt
repository.

#### Scenario: The server's scope is rendered
- **WHEN** the backup scope is rendered for the git-server target
- **THEN** it contains the git home as a `files` capture

#### Scenario: Another target's scope is rendered
- **WHEN** the backup scope is rendered for any other target
- **THEN** it does not contain the git home

### Requirement: Recovery from the copy is documented and verified

The runbook SHALL name the clone command, the `git bundle` fallback, and the
freshness boundary — the copy is only as fresh as the last push. A clone from the
server MUST produce a repository that can be used as the working definition.

#### Scenario: The operator's machine is lost
- **WHEN** the operator rebuilds from the second copy
- **THEN** the runbook gives the clone command and the bundle fallback
- **AND** it says what was last pushed

#### Scenario: The copy is stale
- **WHEN** commits exist on the lost machine that were never pushed
- **THEN** the runbook says they are not recoverable from the server

### Requirement: A mirror run leaves a record

The mirror SHALL record the outcome of every run where the fleet's other scheduled
jobs do, in the same shape: the attempt, the last success, the result, an error when
there is one, the per-repository outcomes, and a `scheduled` sub-object. The record
MUST NOT carry a credential, an authenticated URL, or any environment value.

A failed run SHALL keep the previous success rather than erasing it, so a mirror
that has been failing still reports when it was last whole.

#### Scenario: A daily run succeeds
- **WHEN** every declared repository is refreshed
- **THEN** the record says `ok`, keeps the per-repository outcomes, and moves
  `last_success` forward

#### Scenario: A run fails
- **WHEN** any declared repository fails
- **THEN** the record says `failed`, names the repository, and keeps the previous
  success

#### Scenario: A repository cannot be reached
- **WHEN** git writes a remote URL, with a credential in it, to stderr
- **THEN** the record carries the repository and the exit code, and not the stderr

### Requirement: Observability is a property of the run, not of the journal

A run whose result is only a service exit status MUST be treated as unobserved,
because nothing on this fleet reads journald. The record SHALL be read by drift, so
a failure reaches a person through the same path as the backup, the repository check
and the security watch.

#### Scenario: The run never happens
- **WHEN** a target has no record at all
- **THEN** drift does not report it, because "never ran" is the heartbeat's
  business and a staged rollout must not page for every target not yet applied

#### Scenario: The record goes stale
- **WHEN** the last success is older than the staleness limit
- **THEN** drift reports it, using the same limit the fleet's other durability
  signals use

#### Scenario: The reader is a different account
- **WHEN** the record's mode makes it unreadable to the account that observes the fleet
- **THEN** the record reads as absent, which is why the mode is part of the deploy
  rather than left to the runner's umask
