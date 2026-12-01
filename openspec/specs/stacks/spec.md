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
`surface.DEPLOYMENTS`.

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
without a permit SHALL be reported by drift as an exposed listener.

#### Scenario: A published port
- **WHEN** a stack publishes `8080:8080` on a target with a matching permit
- **THEN** drift reports nothing about that listener

#### Scenario: A port with no permit
- **WHEN** a stack publishes a port the declaration does not permit
- **THEN** drift reports it as exposed, naming the address and the port

#### Scenario: A stack removed
- **WHEN** a stack is deleted and its containers stopped, and the permit is left behind
- **THEN** drift reports a permit that matches no listener, so the declaration is corrected

### Requirement: A stack's state is declared as target-scoped captures

A stack that persists state SHALL declare it in `surface.FLEET_CAPTURES`, scoped to the target that
runs it, using the capture kind that fits the writer: a live database as `sqlite`, content with no
live writer as `files`, and a service that must stop as `quiesced`. A stack with no state SHALL
declare no capture, and its rebuild SHALL be its stack file.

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
