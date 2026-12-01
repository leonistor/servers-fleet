# recovery Specification

## Purpose
A target that is lost is rebuilt from this repository and its data is restored from
the backup repository, in a declared order, with the manual steps named and the
whole procedure measured often enough that a claim about it is a measurement.

## Requirements

### Requirement: Every loss scenario has a written procedure

The repository SHALL document a procedure for each way a target can be lost: its
data, the host, the customer target specifically, and the operator's own machine.
Each procedure MUST name the commands in the order they run, the steps a human must
perform, and how the result is verified.

#### Scenario: A procedure is followed under pressure
- **WHEN** an operator opens the runbook during an incident
- **THEN** each step is a command or an instruction, in order
- **AND** every step that a human must do says why it cannot be automated

#### Scenario: A step is missing
- **WHEN** a procedure has no verification for a step
- **THEN** the procedure is incomplete, and it must name what proves the step worked

### Requirement: A rebuild runs from the repository, in a declared order

A host rebuild SHALL take its configuration from this repository and its data from
the backup repository, and MUST NOT rely on anything carried over from the lost
target. The order of stages SHALL be declared, with the reason each stage must
precede the next.

#### Scenario: A rebuild from nothing
- **WHEN** a fresh host is available and the repository is cloned onto it
- **THEN** the declaration validates before any deploy file runs
- **AND** the package index is refreshed before anything is installed

#### Scenario: Order matters
- **WHEN** a stage is run out of order
- **THEN** the runbook names the failure it causes rather than leaving it to be discovered

### Requirement: The declared order accounts for every deploy file

Every deploy file in `deploy/` SHALL be accounted for as one of three things: a
stage of the rebuild order, a stage the declaration selects for one target, or an
exclusion carrying the reason it is not a rebuild stage. The check MUST be
automated, so adding a deploy file cannot happen without that decision being made
deliberately.

#### Scenario: A deploy file is added
- **WHEN** a deploy file exists that the order neither runs nor excludes with a reason
- **THEN** the check fails naming the file, rather than the gap waiting for a lost host to expose it

#### Scenario: An exclusion outlives its file
- **WHEN** an exclusion names a deploy file that no longer exists
- **THEN** the check fails, because the table has become a claim about nothing

### Requirement: The order and the commands name the same stages

The prose order and the command sequence an operator runs SHALL name the same
stages. A stage in one and not the other is a step missed by whoever reads only the
second, and an operator under pressure reads only the second.

#### Scenario: The order grows stale
- **WHEN** a stage is named in the runbook's order but missing from its command sequence
- **THEN** the check fails, naming the stage

#### Scenario: A command appears from nowhere
- **WHEN** the command sequence runs a stage the prose order does not explain
- **THEN** the check fails, because the runbook no longer says why that stage is there

### Requirement: The drill is timed and its result recorded

A drill SHALL record a start and an end per stage, with the date it was run and the
commands as executed. The most recent measured result MUST appear in the runbook.

#### Scenario: A drill finishes
- **WHEN** a drill completes
- **THEN** the runbook carries each stage's duration and the total
- **AND** the date of the measurement

#### Scenario: A drill is not re-run
- **WHEN** the procedure changes without a new drill
- **THEN** the recorded measurement is marked as predating the change

### Requirement: What the drill does not prove is stated

The runbook SHALL state, where the relevant step occurs, which parts of recovery a
guest drill cannot exercise — at minimum the public edge, the target's creation
at the provider, and any approval gate.

#### Scenario: A successful drill
- **WHEN** a drill completes without error
- **THEN** the runbook still says that the public edge was not proven
- **AND** it names the manual step that would prove it

### Requirement: Discovery during a drill becomes a recorded task

A gap found while drilling SHALL be recorded — as a task in `docs/PLAN.md` or as a
change of its own — rather than repaired silently inside the drill.

#### Scenario: A gap appears
- **WHEN** a drill stage fails or needs an undocumented step
- **THEN** the runbook records the gap and the task that closes it
- **AND** the drill's measured result says what was not exercised

### Requirement: The repository's own durability is stated

The runbook SHALL state where the definition of the fleet lives, and whether that
copy is durable, so that a lost operator machine is not assumed to be survivable.

#### Scenario: The repository has no remote
- **WHEN** the runbook is read and the repository is its only copy
- **THEN** the runbook says so, and points at the task that would fix it

### Requirement: Captured secret files are restored on rebuild

A rebuild procedure that starts a deployment whose secrets are captured SHALL
place those files first, restoring them from the backup repository by their
scope path and setting the mode the declaration names. A rebuild that starts
the deployment before its secrets exist SHALL name that order as wrong in the
runbook rather than leave it to be discovered.

#### Scenario: The customer app's environment file
- **WHEN** the customer target is rebuilt and its data restored
- **THEN** the runbook restores the application's environment file from the
  backup repository before the unit that reads it starts
- **AND** the file is placed with the mode the declaration names for it

#### Scenario: The wrong order
- **WHEN** the deployment's unit starts before its secret file is placed
- **THEN** the runbook names the failure that causes rather than leaving it
  to be discovered

### Requirement: The second copy's shape is recorded

The runbook section on the repository's own durability SHALL name the form of the repository's
second copy, the target that holds it, and the timer that refreshes it, so the single-copy exposure
is a stated fact with an owner change rather than an open-ended note. A restore SHALL record which
copy it read from, because two copies with no record of the one used is the ambiguity the copy
holder's uniqueness exists to remove.

#### Scenario: The exposure is read during an incident
- **WHEN** the operator reads the recovery runbook
- **THEN** it names the durable copy holder, the path the copy occupies on it, and the verb and
  timer that refresh it
- **AND** it states that the mirror is a cache and is not one of the copies

#### Scenario: A restore reads the second copy
- **WHEN** the object store is unreachable and a restore is taken from the durable copy
- **THEN** the recorded result names the copy holder and the snapshot it restored, so the restore
  is not later mistaken for one taken from the primary

#### Scenario: The copy holder is unavailable during a rebuild
- **WHEN** a rebuild runs and the durable copy holder cannot be reached
- **THEN** the runbook's order continues against the object store, and the skipped copy is recorded
  as a stop rather than as a success

### Requirement: A reboot is a measured recovery step

A reboot of a target SHALL be treated as a recovery step with its own
verification: the runbook names the signals that must return, the result is
recorded, and the customer target's first reboot is the measurement that replaces
the recovery drill's "a reboot surviving (M7)" placeholder. A reboot MUST NOT be
counted as successful because the host answered SSH again.

#### Scenario: The customer box reboots
- **WHEN** the customer target is rebooted after the upgrade backlog is cleared
- **THEN** the recovery runbook records the signals checked and their outcome
- **AND** the place that previously said a reboot was unproven cites the
  measurement instead

#### Scenario: A signal does not return
- **WHEN** the public route, a declared unit, drift, a monitor push or the next
  capture fails after a reboot
- **THEN** the runbook names the failure path rather than treating the reboot as
  complete

### Requirement: A stage that cannot complete on a guest is recorded as a stop

A drill on a disposable guest SHALL record every stage of the order, and a stage
that stops SHALL be recorded as stopped — with what stopped it — rather than
omitted or counted as passed. A guest has no bucket credential, no public name and
no approval gate, so those stops are expected; the record is what separates an
expected stop from an untested stage.

#### Scenario: A stage stops for a credential
- **WHEN** a stage cannot proceed on a guest because a manual step is required
- **THEN** the drill table records the stage, the reason, and how far it got

#### Scenario: A stage is never reached
- **WHEN** an earlier stage stops
- **THEN** the unreached stages are named as unreached, not left absent from the table

#### Scenario: The measurement predates the procedure
- **WHEN** the order changes without a new drill
- **THEN** the recorded measurement says so, in the runbook, where the number is
