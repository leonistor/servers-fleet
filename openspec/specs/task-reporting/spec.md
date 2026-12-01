# task-reporting Specification

## Purpose
An operator-launched fleet action leaves a durable, queryable record: what ran,
against which targets, what each target's result was, and when. The record is a
trace, never an authority — approval still comes from the operator in words.

## Requirements

### Requirement: An operator action is one task with a lifecycle

Each operator-launched fleet command SHALL be recorded as one task whose lifecycle
is explicit: it is recorded before the command runs, marked finished with an exit
status after it returns, and marked failed when the command cannot be started at
all. A task MUST NOT be recorded as finished while its result is unknown.

#### Scenario: A command that completes
- **WHEN** the operator runs a wrapped fleet command and it returns
- **THEN** one task row exists with its start, its finish, and the command's exit status

#### Scenario: A command that fails to start
- **WHEN** the wrapped command cannot be executed — a missing binary, a bad path
- **THEN** the task is recorded as failed, and the failure names the reason

#### Scenario: An interrupted command
- **WHEN** the operator interrupts the command before it returns
- **THEN** the task is marked interrupted rather than finished or succeeded

### Requirement: A plan or an apply records per-target results

For a command whose output carries structured per-target data, the task SHALL
record each target the operation touched, its result, and whether that target had a
change. The record MUST state whether the run was a dry plan or an apply, because
the same structured output means *would change* in one and *did change* in the
other.

#### Scenario: A dry plan
- **WHEN** a `pyinfra … --dry --json` run completes
- **THEN** each target is recorded as planned, with the operations that would change it
- **AND** no target is recorded as applied

#### Scenario: An apply
- **WHEN** a `pyinfra … --json` run without `--dry` completes
- **THEN** each target is recorded with the operations it actually changed

#### Scenario: A command without structured output
- **WHEN** the wrapped command is not pyinfra and reports no per-target data
- **THEN** the task records its lifecycle and exit status, and no per-target rows

### Requirement: No command output is persisted

The store SHALL NOT contain raw stdout, stderr, or file contents produced by a
wrapped command. Output MAY stream to the operator's terminal while the task runs.

#### Scenario: Verbose command
- **WHEN** a wrapped command prints output that includes an environment file
- **THEN** the store contains no part of that output

#### Scenario: A summary is allowed
- **WHEN** a task is recorded
- **THEN** it may carry a short generated summary, and nothing copied from output

### Requirement: Task history is local and survives the session

The store SHALL be a local file created without a third-party dependency, and a
completed task MUST remain queryable after the process that created it is gone.

#### Scenario: Next session
- **WHEN** the operator lists tasks in a new shell, days later
- **THEN** the earlier runs are listed with their outcomes intact

#### Scenario: No dependency
- **WHEN** the task store is created and queried
- **THEN** it uses only the standard library

### Requirement: A task record never grants approval

The store SHALL NOT be consulted to decide whether an operation may run. Recording
a plan MUST NOT authorise its execution, and no stored value may substitute for the
operator's explicit words on a `customer` target.

#### Scenario: Recorded plan, no approval
- **WHEN** a plan for `storefront.example.com` is recorded as planned
- **THEN** applying it is still refused without the operator's explicit approval

#### Scenario: No approval verb
- **WHEN** the task CLI is invoked
- **THEN** it offers no verb that marks a task approved or unblocked

### Requirement: Progress is event-based

A running task SHALL report step and per-target transitions from what the
operation can actually observe. A percentage or an estimate MUST NOT be shown
unless the underlying operation can compute it.

#### Scenario: A plan with no measurable progress
- **WHEN** a task streams output that carries no completion signal
- **THEN** no percentage or ETA is displayed

#### Scenario: Target transition
- **WHEN** a target's operation result becomes known
- **THEN** that transition is reported against the target's name

### Requirement: The view is read-only

Any interface over the task store SHALL read it and SHALL NOT write, mutate, or
delay a task. It SHALL add no listener to any host.

#### Scenario: Viewing history
- **WHEN** the operator opens the terminal view
- **THEN** tasks, their targets and results are shown
- **AND** the store is unchanged afterwards

### Requirement: The task store declares its schema version

The task store SHALL declare its schema version in the database itself. A store at the
version this code writes SHALL be accepted; a store at version zero whose tables match
what this code expects SHALL be stamped without touching its data; a store at a version
this code does not know SHALL be refused by name rather than read.

#### Scenario: A store written before versions existed

- **WHEN** the runner opens a database with version zero and the expected tables
- **THEN** it stamps the current version and every stored task is still readable

#### Scenario: A store written by a newer version

- **WHEN** the runner opens a database whose version is higher than it knows
- **THEN** it refuses, names the version it found, and does not write

### Requirement: An interrupted task records what the host says, or why it could not

When a recorded command ends interrupted or by signal and named exactly one declared
target, the runner SHALL collect that target's observation once and record the outcome
as an event. When the command named no single target, or verification was turned off,
the runner SHALL record that reason as an event. The runner MUST NOT store the
re-observation's output.

#### Scenario: An interrupted apply on one target

- **WHEN** a single-target apply is interrupted
- **THEN** the task records one `observe` event carrying what the host says — the
  snapshot's `collected_at`, or the failure

#### Scenario: An interrupted fleet-wide run

- **WHEN** an interrupted command named several targets or none
- **THEN** the task records why it could not verify instead of guessing which host to
  check

#### Scenario: Verification turned off

- **WHEN** the run was started with verification disabled
- **THEN** the record says so, and no host is contacted
