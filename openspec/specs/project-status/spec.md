# project-status Specification

## Purpose
Publishes what the project's OpenSpec tree already knows — capabilities, work in
flight, what shipped, spec health — as a generated report, and keeps the judgement it
cannot derive (what is next, what waits, what is refused) in one curated file whose
staleness fails a command.

## Requirements

### Requirement: Two files, two jobs

The project SHALL publish its state in two files: a generated `STATUS.md` that is
never edited by hand, and a curated `ROADMAP.md` that holds only intent. Derivation
and judgement are separate problems; a file that tries to do both rots at the speed
of the derivation.

#### Scenario: A reader is told which file to edit
- **WHEN** a reader opens `STATUS.md`
- **THEN** its first lines name the command that wrote it and `ROADMAP.md` as the
  file where next, waiting and refused are hand-written

#### Scenario: The generated file carries no intent
- **WHEN** the status report is rendered
- **THEN** it contains capabilities, in-flight changes, shipped archives and health,
  and no next-step that a hand-authored file did not supply

### Requirement: A closed state vocabulary

The report SHALL end in exactly one word from a closed vocabulary, matched in a
fixed order, so that a reader knows the next move from the word: `in-flight`,
`roadmap-stale`, `ready-to-open`, `awaiting-owner-decision`, `nothing-active`.

#### Scenario: An open change is in flight
- **WHEN** at least one change is active
- **THEN** the state is `in-flight` and the action names each active change

#### Scenario: Nothing is queued
- **WHEN** no change is active, the seal is current, and `ROADMAP.md`'s `## Next` section holds no bullet
- **THEN** the state is `nothing-active` and the action asks for the next item to be written

#### Scenario: A decision is the next move
- **WHEN** no change is active and only the waiting or refused sections hold bullets
- **THEN** the state is `awaiting-owner-decision`

#### Scenario: An item is ready to open
- **WHEN** no change is active, the seal is current, and `## Next` holds a bullet
- **THEN** the state is `ready-to-open`

### Requirement: Staleness is its own question

`ROADMAP.md` SHALL record `roadmap_through: <archive folder name>`, and the report
SHALL be stale while that value is absent or differs from the newest archive's folder
name. Staleness SHALL be computed before the state word and reported independently of
it, because display priority and enforcement are different questions.

#### Scenario: Two archives land on one day
- **WHEN** `roadmap_through` names the first archive of a day and the newest archive is the second of that day
- **THEN** the report is stale, because folder names are compared and a date would not tell them apart

#### Scenario: A change in flight hides nothing
- **WHEN** a change is active and `roadmap_through` is behind the newest archive
- **THEN** the state is `in-flight` and the report is still stale, and the action names both facts

#### Scenario: The seal is missing
- **WHEN** `ROADMAP.md` has no `roadmap_through` line
- **THEN** the report is stale and the action names the value to copy into it

#### Scenario: Newest means last modtimed
- **WHEN** two archives share a folder-name date
- **THEN** the newest is the one OpenSpec reports as most recently modified

### Requirement: Exit codes are the enforcement

The command SHALL exit `0` when the report is current, `1` when the roadmap is stale,
and `2` when the tree could not be read, and the exit code SHALL be decided by
staleness alone so that a scriptable check never passes on an unreviewed roadmap.

#### Scenario: A stale roadmap fails the command
- **WHEN** `roadmap_through` differs from the newest archive
- **THEN** the command exits `1` even if the state word is `in-flight`

#### Scenario: The CLI is not installed
- **WHEN** the `openspec` binary is not on `PATH`
- **THEN** the command prints one line naming the missing binary and exits `2`, with no traceback

#### Scenario: The CLI never answers
- **WHEN** an `openspec` call runs longer than the timeout
- **THEN** the command exits `2` and says which call timed out

### Requirement: Headings are matched by prefix

The curated sections SHALL be located by heading prefix rather than equality, so a
curator may qualify a heading without silently disabling the state that reads it, and
a test SHALL fail when a consulted heading is renamed out from under the constants.

#### Scenario: A qualified heading still reaches its state
- **WHEN** the roadmap's heading is `## Waiting on a measurement or a call`
- **THEN** the state derivation still reads the bullets under it as waiting items

#### Scenario: A renamed heading fails the suite
- **WHEN** no heading in `ROADMAP.md` starts with a heading the code consults
- **THEN** `tests/test_status.py` fails and names the unreachable state

### Requirement: Summaries are slices, never paraphrase

Every summary in the report SHALL be a slice of a document that already says it: the
first sentence of an archive proposal's `## Why` for a shipped line, the first
sentence of a spec's `## Purpose` for a capability. A slice SHALL stop at a sentence
boundary and be capped at a word boundary. No model writes into the report.

#### Scenario: A shipped line comes from the proposal
- **WHEN** an archive's `proposal.md` has a `## Why` section
- **THEN** the shipped row's summary is that section's first sentence, not a summary of it

#### Scenario: A long summary does not cut a word
- **WHEN** the first sentence exceeds the summary limit
- **THEN** it is truncated at the last space before the limit and ends in an ellipsis

#### Scenario: A missing section is empty, not fatal
- **WHEN** an archive proposal has no `## Why` section
- **THEN** the shipped row renders an em dash and the report is still written

### Requirement: An unchanged report is not rewritten

The command SHALL write `STATUS.md` only when its content other than the generation
timestamp differs, so that repeated runs leave the tree clean and the archive step
does not dirty it one command after being told to commit.

#### Scenario: Two runs in the same state
- **WHEN** the command runs twice with no tree change and the same verdict
- **THEN** the second run writes nothing and the file's modification time is unchanged

### Requirement: Health reports, it does not run the gate

The report SHALL state how many specs validate under `openspec validate --all
--strict`, SHALL report a failing or absent answer as "could not run" rather than
omitting the section, and SHALL name the project's own gate without running any of it.

#### Scenario: A spec is invalid
- **WHEN** `openspec validate --all --strict` reports an invalid spec
- **THEN** the report is still written and its health section counts the valid specs

#### Scenario: Validate cannot run
- **WHEN** the validate call fails or answers with something other than JSON
- **THEN** the health section says it could not run and the report is still written

#### Scenario: The gate is named, not executed
- **WHEN** the report is rendered
- **THEN** its health section points at the gate in `AGENTS.md` and the command runs none of it

### Requirement: The archive step keeps the roadmap current

The archiving workflow SHALL set `roadmap_through` to the new archive's folder name
and regenerate `STATUS.md` in the same commit, and that instruction SHALL be present
both in `openspec/config.yaml`'s archive guidance and in the repository's
`AGENTS.md`, because guidance with no reader has no effect.

#### Scenario: An agent archives a change
- **WHEN** an agent archives a change following the documented step
- **THEN** `ROADMAP.md` names the new archive and the committed `STATUS.md` is the output of that run

#### Scenario: The guidance is readable where agents look
- **WHEN** a reader opens `AGENTS.md`'s OpenSpec section
- **THEN** it states the seal step and the command, not only a pointer to the config file
