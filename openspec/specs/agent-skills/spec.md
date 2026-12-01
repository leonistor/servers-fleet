# agent-skills Specification

## Purpose

An agent that works in a repository starts cold, and the rules it needs are spread across
instruction files, declarations, runbooks and research records. A project-local skill can
hold the order of operations that ties them together, but only if it is justified by
behaviour it changes, scoped to the project whose rules it states, and anchored to the file
that owns each step rather than restating it. This capability says when such a skill may be
adopted, where it is installed, what it may contain, how it is reviewed and audited before
an agent follows it, and how the procedure is carried to another project without carrying
this one's rules along.

## Requirements

### Requirement: A skill is justified by behaviour it changes

A project-local skill SHALL be adopted only when a fresh agent, given a real task, fails
or mishandles it without the skill. The failure SHALL be recorded in the change that adds
the skill.

#### Scenario: A skill that restates existing documentation
- **WHEN** removing the proposed skill leaves an agent a correct path through the existing documentation
- **THEN** the skill is not adopted, and the evaluation record says so

#### Scenario: A skill with a demonstrated failure
- **WHEN** a fresh agent mishandles a task the skill is meant to cover
- **THEN** the skill may be adopted, and the mishandled task is recorded as its justification

### Requirement: Project-local skills are installed at project scope

A skill that carries knowledge specific to this repository SHALL be installed under
`.agents/skills/<name>/` and committed. It MUST NOT be installed globally, and a global
skill MUST NOT be modified by this work.

#### Scenario: Installing a fleet-specific skill
- **WHEN** a skill describes this fleet's procedure
- **THEN** it is installed at project scope and appears in the repository

#### Scenario: A skill proposed for global scope
- **WHEN** a change installs this fleet's procedure globally
- **THEN** the change is refused, because its rules are wrong in every other repository

### Requirement: A skill points at the source of truth and does not restate it

A skill SHALL name the file and the step that owns each rule it invokes. It MUST NOT
restate a rule in full when the repository already states it, and any quoted line SHALL
carry the file it came from.

#### Scenario: A rule that already exists in AGENTS.md
- **WHEN** a skill needs the approval rule for a customer target
- **THEN** it names `AGENTS.md` and the section, rather than copying the paragraph

#### Scenario: Divergence after an edit
- **WHEN** a rule quoted in a skill changes in its source file
- **THEN** the skill's quotation no longer matches and is corrected in the same change

### Requirement: A skill is reviewed and audited before an agent follows it

A skill SHALL be read in full before it is installed, and `asm audit security` SHALL pass
before it is adopted. An installed skill MUST NOT be updated automatically; an update is a
reviewed change.

#### Scenario: A registry skill proposed for adoption
- **WHEN** a skill is taken from a registry rather than authored here
- **THEN** it is read in full, audited, and recorded with its source and version

#### Scenario: An upstream update
- **WHEN** `asm outdated` reports a newer version of an installed skill
- **THEN** nothing updates until the change is reviewed and the audit is re-run

### Requirement: The procedure is reusable in another project

The decision rules and the install sequence SHALL exist as a runbook that names no
project-specific path, so another project can follow it to author its own skill.

#### Scenario: Applying the procedure elsewhere
- **WHEN** another project wants a project-local skill
- **THEN** it follows the runbook, applies the behaviour test, and writes its own recipe
