# stacks Specification

## Purpose

A personal-stacks host runs small self-hosted services as compose stacks. This capability says how
one is declared in this repository — a pinned image under `stacks/`, copied to `/srv/tools/<slug>/`
on the target, its published ports as `LAN_SERVICES` permits, and its state as target-scoped
captures — so that adding a stack never means a bespoke deploy file and a stack nobody watches
cannot move on its own. The target's directory keeps the former name on purpose: `/srv/tools` is a
path on a machine, and moving live stack directories is a deploy of its own (`stacks-sweep` D-2).

## Requirements

### Requirement: A stack is a compose file in this repository, applied by one deploy

A stack on a personal-stacks host SHALL be defined by `stacks/<slug>/compose.yaml` in this repository,
copied to `/srv/tools/<slug>/` on the target and converged with `docker compose up -d`. Its image
MUST name an explicit tag and not `latest`, because a stack nobody watches must not move on its own.
Adding a stack MUST NOT require a new deploy file, and a stack MUST NOT be entered in
`surface.DEPLOYMENTS` unless a deployment names it to graduate it.

#### Scenario: A new stack

- **WHEN** a directory is added under `stacks/` with a `compose.yaml` naming a pinned image
- **THEN** one run of the stacks deploy places it and brings it up, with no other file changed

#### Scenario: A moving tag

- **WHEN** a stack's compose file names `:latest`
- **THEN** the repository's checks refuse it, because a personal-stacks host has no operator
  watching upgrades

#### Scenario: A stack that needs a deployment

- **WHEN** a stack's state must be captured per deployment, or retired with a procedure
- **THEN** it graduates to `DEPLOYMENTS`, `DATA`, `BACKUP` and a disposition, and its fleet captures
  are removed in the same change

### Requirement: Every port a stack publishes is a declared permit

Each port a stack publishes on the LAN SHALL be a `surface.LAN_SERVICES` permit for the target it
runs on, naming the protocol, the port, the network and why it cannot be loopback. Publishing a port
without a permit SHALL be reported by drift as an exposed listener. A graduated stack MUST NOT
publish a LAN port: it binds loopback and is admitted by a route.

#### Scenario: A published port

- **WHEN** a stack publishes `8080:8080` on a target with a matching permit
- **THEN** drift reports nothing about that listener

#### Scenario: A port with no permit

- **WHEN** a stack publishes a port the declaration does not permit
- **THEN** drift reports it as exposed, naming the address and the port

#### Scenario: A stack removed

- **WHEN** a stack is deleted and its containers stopped, and the permit is left behind
- **THEN** drift reports a permit that matches no listener, so the declaration is corrected

#### Scenario: A graduated stack's port

- **WHEN** a stack graduates and is reachable from the internet
- **THEN** its compose file binds `127.0.0.1:<port>`, the route names that loopback port as its
  upstream, and no `LAN_SERVICES` permit is declared for it

### Requirement: A stack's state is declared as target-scoped captures

A stack that persists state SHALL declare it in `surface.FLEET_CAPTURES`, scoped to the target that
runs it, using the capture kind that fits the writer: a live database as `sqlite`, content with no
live writer as `files`, and a service that must stop as `quiesced`. A stack with no state SHALL
declare no capture, and its rebuild SHALL be its stack file. A graduated stack's state SHALL be
declared by its deployment.

#### Scenario: A live SQLite store

- **WHEN** a stack keeps its data in a SQLite file in WAL mode
- **THEN** the capture is declared as `sqlite`, so the runner takes a `.backup` rather than a copy of
  a file that a writer is using

#### Scenario: Content beside it

- **WHEN** a stack also writes files into a directory no service owns
- **THEN** that directory is a `files` capture on the same target

#### Scenario: The capture belongs to one target

- **WHEN** the same repository contains two personal-stacks hosts
- **THEN** each stack's captures name their own target, so a path is never captured from a target
  that does not hold it

#### Scenario: A graduated stack's state

- **WHEN** a stack graduates and persists state
- **THEN** its paths are declared in `DATA` and captured by `BACKUP`, and no `FLEET_CAPTURES` entry
  remains for it

### Requirement: A stack declares its purpose beside its compose file

A stack SHALL declare a one-line purpose in a `PURPOSE` file in its own directory, so a view can say
what the stack is for without reading its image, its ports or its compose file. The file SHALL hold one
non-empty line and MUST NOT be read as a second declaration of the stack's image, its ports or its
state — those stay in the compose file and in the permits. The repository's checks SHALL refuse a stack
directory that carries none, or an empty one.

#### Scenario: A stack carrying a purpose

- **WHEN** a stack directory holds a `PURPOSE` file with one line
- **THEN** the projection reports that line as the stack's purpose, verbatim, beside the stack's slug

#### Scenario: A stack with no purpose

- **WHEN** a stack directory carries no `PURPOSE` file, or one that is empty
- **THEN** the stacks check refuses it and names the slug, because a view would otherwise show a
  stack it cannot name

#### Scenario: The file answers one question

- **WHEN** a stack's `PURPOSE` line is read
- **THEN** the declared image, the published ports and the dormant marker are still taken from the
  compose file and the permits, and nothing in the purpose is read as one of them

### Requirement: A stack's target is declared, and one deploy serves one host

A stack's target SHALL be the default stacks host unless a deployment names it, in which case that
deployment's target is the stack's and the stack has graduated. `surface.stack_target` SHALL answer
the target for a slug, and the one deploy SHALL place and converge only the stacks whose target is
the host it runs on, naming every stack it skipped in the plan.

#### Scenario: A stack on the default host

- **WHEN** no deployment names a stack
- **THEN** it stays on the default stacks host and the stacks deploy targeted there places it

#### Scenario: A stack on a declared target

- **WHEN** a deployment names a stack and declares another target
- **THEN** the stacks deploy targeted at that host places and converges it, and the same deploy
  targeted at the default host skips it and says so in the plan

#### Scenario: Two deployments naming one stack

- **WHEN** two deployments name the same stack
- **THEN** validation refuses the declaration, because "where does this stack run" would have two
  answers

### Requirement: A stack may declare several services, and the projection names one

A stack's compose file MAY declare more than one service, because a compose app commonly runs
beside its own database or object store. The projection SHALL name the primary service — the first
that publishes a host port, else the first declared — as the stack's image and container, and SHALL
record every published host port across the file, so a permit or a route admits each one.

#### Scenario: A stack with a sidecar

- **WHEN** a compose file declares an app service with a published port and a database service with
  none
- **THEN** the projection names the app as the stack's container, records the app's port, and
  reports both services

#### Scenario: Several services publish a port

- **WHEN** more than one service publishes a host port
- **THEN** every port is recorded, and the first service that publishes is the one named as the
  stack's container

#### Scenario: A sidecar that cannot be read

- **WHEN** a service other than the primary carries a port the reader cannot parse
- **THEN** the primary is still named and the unreadable port is reported against its own service,
  because a sidecar's fault is not the stack's face

### Requirement: Every stack names where its updates are watched

Every `stacks/<slug>/` SHALL be named by `surface.UPDATES` with the GitHub repository its
releases are read from, or with no repository and a stated reason. A stack MUST NOT be
silently unwatched, and the repository's checks SHALL refuse a stack with no entry. An
entry's pin SHALL be the tag in the stack's compose file, so the watch cannot drift from
what is deployed.

#### Scenario: A new stack

- **WHEN** a directory is added under `stacks/` with a `compose.yaml` naming a tagged image
- **THEN** validation refuses the declaration until `surface.UPDATES` names that stack

#### Scenario: A stack with no release feed

- **WHEN** a stack's upstream project publishes no GitHub releases
- **THEN** its entry carries no repository and a reason, and the watch reports it once as
  unchecked rather than omitting it

#### Scenario: An entry names no stack

- **WHEN** `surface.UPDATES` names an artefact that is neither a stack directory nor an app
  pinned in `surface.SECURITY`
- **THEN** validation refuses it, because an entry with nothing to compare is a typo

#### Scenario: The image is not pinned

- **WHEN** a watched stack's image carries no tag, or pins `latest`
- **THEN** validation refuses the entry, because there is no version to compare

### Requirement: A retired stack is removed in one change

A retired stack SHALL be brought down on its target, and its `stacks/<slug>/`
directory, `LAN_SERVICES` permit, `FLEET_CAPTURES` entry, `HOST_ENV_FILES` entry and
`UPDATES` watch SHALL be removed in the same change. Its data path SHALL be deleted only
when the owner has declared the data disposable or a `pre-retirement` archive covers it,
and the change SHALL record which. A later deploy MUST NOT place or start a retired stack.

#### Scenario: A stack is retired

- **WHEN** a stack is retired
- **THEN** its containers are stopped, its definition and runbook are deleted, and its permit, capture, env entry and watch are gone

#### Scenario: The data is declared disposable

- **WHEN** the owner declares the stack's data disposable
- **THEN** the data path is deleted and the change records that no pre-retirement archive was taken

#### Scenario: The data is not declared disposable

- **WHEN** the data has not been declared disposable
- **THEN** the deletion waits for a `pre-retirement` archive and names the missing archive

#### Scenario: A deploy after retirement

- **WHEN** the stacks deploy runs after a stack's retirement
- **THEN** the retired stack is neither placed nor started
