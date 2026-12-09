# project-onboarding Specification

## Purpose
A project declares what it knows about itself in a `fleet.toml` beside its code, and
onboarding renders the fleet side from it: a generated declaration, a deploy-file
scaffold, a runbook skeleton and a project skill, validated before any plan is
printed. One value is declared in one place, and a project holds a pointer to the
fleet rather than a copy of it — so the facts that build a project and the facts that
place it on a target never disagree.

## Requirements

### Requirement: A project declares only what it knows about itself

A project SHALL declare its build contract in one manifest at its repository root:
the build command, the artifact directory, the run command and port, the runtime
pins, the environment variable names, the data paths, whether it needs its own
database, and the URL the deploy verifies. The manifest MUST NOT carry a target, a
hostname, a route, a risk class or a supervision mode; one that does SHALL be
rejected, naming the fleet's declaration as the owner of those facts.

#### Scenario: A manifest describes the project

- **WHEN** a manifest names a build command, an artifact directory and a run
  command with a port
- **THEN** it is accepted, and a deployment with shape `process` is inferred

#### Scenario: Shape is inferred, not declared

- **WHEN** a manifest has no run command
- **THEN** the deployment is inferred as shape `static`, and no supervision mode is
  written on its behalf

#### Scenario: A manifest reaches for a fleet fact

- **WHEN** a manifest carries `target`, `host`, `route`, `risk` or `supervision`
- **THEN** onboarding stops and says the fleet declares those, not the project

### Requirement: Onboarding renders the fleet side and validates before printing a plan

Onboarding SHALL render a generated declaration and scaffold a deploy file, a unit
template and a runbook skeleton for the inferred shape. It SHALL run
`surface.py --validate` and the declaration tests before reporting success, then
print a `pyinfra --dry --diff` plan for the chosen target. It MUST NOT write outside
the fleet repository, and MUST NOT connect to a target except for that read-only
plan.

#### Scenario: Onboarding a project

- **WHEN** `onboard.py plan <project> --target <target> --host <hostname>` runs
- **THEN** the declaration and scaffolds are written, validation passes, and the plan
  is printed

#### Scenario: The plan cannot be produced

- **WHEN** the dry plan cannot connect to the target
- **THEN** the command that would produce it is printed and the run still succeeds,
  because validation already answered the question the plan was asked to support

#### Scenario: A generated declaration contradicts the hand-written one

- **WHEN** the generated declaration names a route, deployment or data path the
  hand-written maps already declare
- **THEN** validation fails and names both sources

### Requirement: Onboarding is idempotent and refuses rather than guessing

Rendering SHALL be a pure function of the manifest and the supplied arguments: the
same inputs MUST produce byte-identical output, and a scaffold MUST NOT be
overwritten without an explicit force. Onboarding SHALL stop with the reason instead
of writing a declaration it cannot justify.

#### Scenario: The same manifest twice

- **WHEN** the same manifest is rendered twice with the same arguments
- **THEN** the second output is byte-identical to the first

#### Scenario: Guessing is refused

- **WHEN** the artifact directory does not exist, or the hostname is already routed,
  or the slug collides with an existing declaration
- **THEN** onboarding stops with that reason and writes nothing

#### Scenario: A rule would be broken

- **WHEN** the manifest asks for a database on a target D16 forbids one on
- **THEN** onboarding names the conflict and stops

### Requirement: A project receives a pointer, never a copy

The project SHALL receive the manifest and a skill. Onboarding MUST NOT write a
systemd unit, a proxy configuration or a deployment runbook into the project
repository. A unit, a proxy configuration block or a deploy runbook found there SHALL be
reported as a copy that will drift, with the fleet-side file that owns it, and SHALL
NOT be removed by any automated step.

#### Scenario: A project carries deploy artifacts

- **WHEN** `onboard.py check <project>` finds a unit file or a proxy configuration block
- **THEN** each is reported as a copy, with the fleet file it duplicates

#### Scenario: A clean project

- **WHEN** the project holds only its own code, the manifest and the skill
- **THEN** `check` reports nothing

### Requirement: Nothing in a project repository can execute against a target

The skill onboarding installs SHALL state the build command, what ships, what the
runtime pins mean, that the unit and the proxy configuration belong to the fleet,
and that no command in the project repository may run against a target. Onboarding
MUST NOT install a credential, an inventory, or any path by which a project
repository could reach a host.

#### Scenario: An agent works in the project

- **WHEN** an agent reads the installed skill and is asked to deploy
- **THEN** it plans the build, and requests the deploy from the fleet repository
  rather than connecting to a host

### Requirement: A project declares the one-line description that becomes its app's purpose

A manifest SHALL carry a non-empty `project.description` stating, in one line, what the project is for,
and onboarding SHALL render it as the purpose on the generated deployment entry. A manifest with no
description SHALL be refused before anything is written. The description is prose: it MUST NOT be read as
a target, a hostname, a route, a risk class or a supervision, which remain the fleet's to declare.

#### Scenario: A description is rendered as the purpose

- **WHEN** a manifest declares a description and onboarding renders its declaration
- **THEN** the generated deployment carries that line as its purpose, and `surface.py --validate` passes

#### Scenario: A manifest with no description

- **WHEN** `onboard.py plan` reads a manifest that carries no description, or an empty one
- **THEN** it refuses before writing the declaration, naming the field the project owes

#### Scenario: The description lands nowhere else

- **WHEN** the generated declaration is read
- **THEN** the line appears only as the deployment's purpose, and the entry's target, exposure,
  supervision, route and captures are what the fleet and the manifest's build contract declare
