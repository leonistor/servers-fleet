# agent-contract Specification

## Purpose
Defines what an autonomous agent may do on which target, how approval is obtained
where it is required, and what shape its output must take so a human can decide
without reconstructing context.

## Requirements

### Requirement: Permissions are scoped by risk class

An agent's permitted actions SHALL be determined by the target's risk class. On
`internal` and `scratch` targets an agent MAY execute changes derived from
reviewed deploy files. On `customer` targets an agent MUST produce a plan and
obtain approval before executing anything that changes state.

#### Scenario: Execution attempted on a customer target
- **WHEN** an agent attempts a state-changing operation on a `customer` target without approval
- **THEN** the operation is refused and a plan is produced instead

#### Scenario: Execution on an internal target
- **WHEN** an agent executes a change from a reviewed deploy file on an `internal` target
- **THEN** the change proceeds without a separate approval step

### Requirement: Approval requires explicit words

Approval SHALL be an explicit statement by the operator. Silence, a reaction, or
acknowledgement of a prior message MUST NOT be treated as approval, and MUST NOT
carry over from one plan to another.

#### Scenario: Reaction without words
- **WHEN** the operator reacts to a plan without writing an instruction
- **THEN** nothing is executed

#### Scenario: Approval does not generalise
- **WHEN** an operator approves one plan and a later plan differs
- **THEN** the later plan requires its own approval

### Requirement: Read-only verbs are always available

Listing the inventory, collecting an observation, and producing a plan SHALL be
permitted on every target without approval. These MUST NOT be blocked by the
customer approval gate.

#### Scenario: Observation on a customer target
- **WHEN** an agent collects an observation against a `customer` target
- **THEN** it proceeds without approval

### Requirement: Plans are reviewable

A plan SHALL name its target, list the operations that would change state, show
the content diff for every file it would write, and state what it would leave
untouched. A plan MUST identify any operation that cannot be rolled back.

#### Scenario: Plan for a customer deployment
- **WHEN** an agent plans a change to a `customer` target
- **THEN** the plan lists each affected file with its before and after content
- **AND** it names any step that cannot be undone

#### Scenario: Plan that changes nothing
- **WHEN** a plan is produced for a target already in the desired state
- **THEN** the plan states that no change is required

### Requirement: Manual operations produce instructions only

For operations an agent cannot perform, output SHALL be ordered step-by-step
instructions naming the exact action, the place to perform it, and how to verify
the result. The agent MUST NOT attempt the operation or call the provider API.

#### Scenario: Adding a DNS record
- **WHEN** a new route needs a DNS record
- **THEN** the agent outputs the record type, name, and value plus verification steps
- **AND** no provider API is called

### Requirement: Secrets stay out of the repository and the logs

Secret values SHALL be referenced by name only. No command output or diff
produced by an agent SHALL contain a secret value; masked output MUST be used
where a command would otherwise render one.

#### Scenario: Operation touching an environment file
- **WHEN** a plan or execution touches a file containing secrets
- **THEN** the rendered values are masked

### Requirement: Changes are canaried on disposable targets

On non-customer targets an agent SHALL apply a change to one target before the
remainder, unless the operator explicitly scopes the change to all targets at
once.

#### Scenario: Unscoped change
- **WHEN** an agent executes a change with no explicit target scope
- **THEN** it applies to one target first
- **AND** the remainder wait for the operator's confirmation

### Requirement: A deploy file does not branch on a fact its own operations can invalidate

A deploy file MUST NOT branch on a fact read before an operation in the same run can
change it. pyinfra evaluates facts during prepare and operation code during execute, so
such a fact can be stale when the branch is taken; a file that needs a post-operation
value SHALL read it in a later phase, or verify after the run instead.

#### Scenario: A fact read for a later decision

- **WHEN** a deploy file reads a fact to decide an operation that runs after an
  operation which changes that fact's subject
- **THEN** the file is rejected in review, and the decision moves to a check after the
  run

#### Scenario: A verification after the run

- **WHEN** a deploy file needs to know what the host did
- **THEN** it asks the host after the operations, and reports rather than branches on
  the prepare-time answer

### Requirement: The contract's vocabulary is checked

The suite SHALL scan `openspec/specs/**` for the fleet's retired nouns — `tool(s)`, `server(s)`,
`machine(s)`, `box(es)` — as word-boundary matches, and MUST fail on a hit the recorded allow-list
does not permit. An allow-list entry SHALL name the text it permits and the reason it is there.

#### Scenario: A retired noun reaches a spec

- **WHEN** a requirement or scenario in `openspec/specs/**` uses `server` as the fleet's noun for a machine
- **THEN** the suite fails, naming the file, the line and the word, and the fix is the fleet's noun

#### Scenario: A recorded exception

- **WHEN** the only hits are a frozen scenario name or a kept English phrase already on the allow-list
- **THEN** the check passes, and the entry carries the reason a reader can weigh

#### Scenario: The check bites

- **WHEN** the check runs against a copy of a spec from which an allow-listed phrase has been removed
- **THEN** it fails, so a check that stopped matching is itself a failure
