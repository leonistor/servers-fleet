# fleet-dashboard Specification

## Purpose

The fleet's read-only view over every **subject** — a target, a stack, an app or an instrument —
so that what is running, whether it is declared, what it holds and what it costs can be read at a
glance, with disagreements first. The view is served by the console's service and inherits its
guarantees — it derives every value from the declaration and the observation, it is read-only, its
service binds loopback, its payload carries each source's age, and every value it shows is
available as JSON (`fleet-console`). This spec owns only what is the view's own behaviour.

## Requirements

### Requirement: The dashboard shows every declared subject

The dashboard SHALL render one row for every subject the declaration holds, naming its kind
(`target`, `stack`, `app` or `instrument`), and MUST NOT derive the set of subjects from the
observation. A subject it cannot observe SHALL read **"not observed"**, which is a state, and MUST
NOT read as healthy, empty or zero. A subject nothing can observe — an instrument, which has no
observer anywhere in the fleet — SHALL read **not measured**, and that absence MUST NOT read as a
fault.

#### Scenario: A subject is added to the declaration

- **WHEN** a stack, app or instrument is added to the declaration and the dashboard is reloaded
- **THEN** a row for it appears without any change to the dashboard's own code or data

#### Scenario: A declared subject is stopped

- **WHEN** a declared stack's container is not running
- **THEN** the dashboard still shows its row, with its lifecycle state and the observation's
  absence named, rather than dropping it

#### Scenario: A subject was never observed

- **WHEN** a declared subject has no observation at all
- **THEN** its row reads "not observed", and no value is shown in place of one that was never
  collected

#### Scenario: An instrument is shown

- **WHEN** an instrument's row is rendered
- **THEN** it reads not measured, carries no health word, and shows no collected value in a
  column where nothing was collected

### Requirement: Each row presents what is declared beside what was observed

For every fact the declaration and the observation can both answer, the row SHALL present the
declared value beside the observed one and SHALL NOT show either alone: the image tag declared
against the tag running, a published port against the permit that admits it, and a capture declared
against the capture rendered. Where the two differ the row SHALL say so as a disagreement.

#### Scenario: A declared tag differs from the running tag

- **WHEN** a stack's declared image tag is not the tag its container runs
- **THEN** the row shows both, marked as a disagreement, and not one value in place of the other

#### Scenario: A capture is declared and not rendered

- **WHEN** a declared capture has no rendered entry in the observation's capture scope
- **THEN** the row shows the declaration beside the render, and the disagreement is the row's
  emphasis

### Requirement: Disagreements are ordered first

The dashboard SHALL order subjects by the fleet's health rank — `contradicted`, `silent`,
`degraded`, `ok` — using the one rank the console computes, not a second one. A subject whose
declaration and observation agree SHALL NOT precede one where they disagree. A subject with no
health value — an instrument — SHALL sort after every subject that has one, among themselves by
kind and then name, so an absence never outranks a disagreement.

#### Scenario: A disagreeing subject and an agreeing one

- **WHEN** one subject is contradicted and another is ok
- **THEN** the contradicted subject is ordered first

#### Scenario: Nothing disagrees

- **WHEN** every subject is ok
- **THEN** the order is stable across reloads and is not derived from the observation's arrival
  order

#### Scenario: A subject nothing observes is in the list

- **WHEN** the list holds an instrument beside subjects that carry a health word
- **THEN** the instrument is placed after all of them, and its position does not change between
  reloads

### Requirement: The dashboard offers no action

The dashboard SHALL expose no control that stops, starts, deploys, upgrades or captures a subject,
and MUST NOT perform an action by another route. It is a view: every state change in the fleet
comes from a reviewed deploy file, and a click on a dashboard is not one.

#### Scenario: An action is requested through the service

- **WHEN** a write is requested against the service that serves the dashboard
- **THEN** the request is refused, and the refusal is the service's own, not the view's

#### Scenario: A subject row is rendered

- **WHEN** a subject is shown
- **THEN** it offers reading and navigation only — no button that changes the subject's state

### Requirement: A subject's lifecycle state is shown with its source named

Where a subject has a lifecycle state — `installed`, `operated` or `dormant` — the dashboard SHALL
show it, and SHALL name the source of anything it did not derive from the declaration or the
observation, so a state read from a marker file is not mistaken for one the fleet measured.

#### Scenario: A parked stack

- **WHEN** a stack is declared dormant by its marker
- **THEN** its row reads dormant, and the source of that state is named, though its container is
  absent from the observation
