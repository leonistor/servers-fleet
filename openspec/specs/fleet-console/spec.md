# fleet-console Specification

## Purpose
Renders the declared fleet and its observations as one read-only screen — the
topology, each target's state, the prober's statuses and the age of every source —
so the fleet can be read without running four commands, and so a stale or missing
signal announces itself instead of passing for current.

## Requirements

### Requirement: The console renders the declaration and never becomes one

The console SHALL derive every node, edge and declared value from `surface.py` and
the observation files. It MUST NOT carry a second inventory, a hand-written
diagram, or any value that the declaration does not hold. Where the console shows
a fact that is not declared (an age, a probe result, a finding), it SHALL name the
source it came from.

#### Scenario: A target is added to the declaration

- **WHEN** a target, route or deployment is added to `surface.py` and the console is
  reloaded
- **THEN** the topology shows it without any change to the console's own code or
  data

#### Scenario: A node is rendered

- **WHEN** the console shows a node
- **THEN** every declared field on it (risk class, role, resources, provider) came
  from `TARGETS`, and the health state came from the observation, not from a
  default

### Requirement: The console is read-only

The console SHALL expose no endpoint that writes to a target, mutates the declaration,
deletes a capture, or runs a deploy. It MUST NOT offer a control that performs an action
by another route, and it MUST NOT weaken the approval rule for the customer target. It
MAY write one local store of its own — the record of transitions it keeps under `var/`,
declared to the reader by payload — and nothing else.

#### Scenario: An action is requested through the API

- **WHEN** a client calls a write-shaped path the console does not implement
- **THEN** the request is refused, and the refusal names `tasks.py` and the reviewed
  deploy files as the places an action happens

#### Scenario: A refresh runs

- **WHEN** the console refreshes its transitions
- **THEN** it writes only its own local store, and every target, the declaration and the
  captures are untouched

#### Scenario: The customer target is shown

- **WHEN** `storefront.example.com` is displayed
- **THEN** its risk class is visually distinct and its detail states that changes require
  approval in words

### Requirement: Every payload states its age

Every console payload SHALL carry a generation timestamp and, for each source it
was built from, an age and a stale flag computed against a declared threshold. A
source that could not be read SHALL be reported as unreadable rather than omitted,
and the console SHALL mark itself stale when any source is stale.

#### Scenario: The snapshots are older than the threshold

- **WHEN** the newest snapshot for a target is older than the declared threshold
- **THEN** that target's freshness is marked stale, the payload carries its age in
  seconds, and the interface shows the age rather than presenting the data as
  current

#### Scenario: A source is missing

- **WHEN** the prober's statuses cannot be fetched
- **THEN** the status source is present in the payload marked unreadable with the
  reason, and the rest of the console still renders

### Requirement: Health is one vocabulary, and drift comes first

A node's health SHALL be exactly one of `contradicted`, `silent`, `degraded` or
`ok`, computed with that precedence. `contradicted` SHALL be derived from the drift
findings rather than recomputed, stale backup and heartbeat ages SHALL be the
`silent` state, and the thresholds for those ages SHALL be imported from the drift
rule rather than restated.

#### Scenario: A box has an exposed listener and a healthy backup

- **WHEN** drift reports an `exposed` finding for a target whose last capture
  succeeded inside the limit
- **THEN** the node's health is `contradicted`, and the finding is shown with the
  listener that caused it

#### Scenario: A backup window passes without a capture

- **WHEN** no successful capture has been recorded inside the drift limit
- **THEN** the node's health is `silent` and the detail shows the absence and the
  age, not the last success alone

#### Scenario: Nothing is wrong, only pending work

- **WHEN** drift reports nothing and the target has a pending reboot or upgradable
  packages
- **THEN** the node's health is `degraded`, and the detail names the pending work

#### Scenario: A node is not a machine

- **WHEN** the topology renders an endpoint that is not an observed host — the
  public internet, or the off-box repository
- **THEN** it carries no health value and is marked as not measured, rather than
  defaulting to the healthy word

#### Scenario: The two payloads are read together

- **WHEN** a client reads a node from the fleet payload and the same target from the
  node payload
- **THEN** the health word and the reasons are identical, because both come from one
  judgement rather than from two derivations

### Requirement: A node shows the declaration beside the observation

The detail view for a target SHALL present, for the same subject, what the
declaration says and what the observation recorded — deployments and their
supervision, routes and the served hostnames, declared capture paths and the paths
observed, declared secret files and their observed modes — so a contradiction is
visible without reading raw JSON.

#### Scenario: A declared deployment is not running

- **WHEN** a declared deployment's unit is inactive or absent in the snapshot
- **THEN** the detail shows the declaration and the observation side by side and
  ties them to the drift finding, if one was reported

#### Scenario: A declared capture path is observed

- **WHEN** the target's backup block carries the latest capture
- **THEN** the declared capture kind is shown next to the observed result, its
  bytes, and the time of the last scheduled and manual attempts

### Requirement: The topology is derived and the layout is deterministic

Nodes SHALL be the declared targets plus the declared external endpoints, and edges
SHALL be derived from routes, captures and the mirror dependency. Hostnames MUST be
shown inside a node rather than as separate canvas nodes. The layout SHALL be
reproducible for the same declaration, so that a visual difference means a fleet
difference.

#### Scenario: The console is rendered twice from an unchanged declaration

- **WHEN** the same declaration and the same observations are rendered twice
- **THEN** the node positions and edges are identical

#### Scenario: A target is the mirror

- **WHEN** one target declares `mirror`
- **THEN** the mirror dependency is drawn as an edge and the node states that the
  mirror is a cache, not a durability tier

### Requirement: The service binds loopback unless told otherwise, deliberately

The console service SHALL bind a loopback address by default and SHALL refuse a
non-loopback bind without an explicit acknowledgement flag. It MUST NOT add a
public listener, a route, or a DNS record as part of serving itself; hosting it
elsewhere SHALL be expressed in the declaration, not in the service's defaults.

#### Scenario: A non-loopback bind is requested

- **WHEN** the service is started with a public host and without the
  acknowledgement flag
- **THEN** it exits non-zero with a message naming the exposure rules

#### Scenario: The declared surface is unchanged by running it

- **WHEN** the console has been running and serving requests
- **THEN** `surface.py --validate` reports the same declaration as before and no
  target has an additional listener

### Requirement: One API serves the interface and an agent alike

Every value the interface displays SHALL be available as JSON from the same
service, with stable field names and no HTML-only data. The payload shapes SHALL
carry a version so a later MCP projection or a script can depend on them.

#### Scenario: A script reads the fleet

- **WHEN** a client requests the fleet payload
- **THEN** it receives nodes, edges, statuses and freshness as JSON, and can
  determine the state of a target without parsing the interface

#### Scenario: The interface and the API disagree

- **WHEN** the interface is showing a value
- **THEN** that value came from the same payload the API served, so a difference is
  a rendering bug and not two answers

### Requirement: The console keeps the transitions only it can see

The console SHALL keep a local, versioned store recording what it believed at the last
refresh and every transition since, and SHALL compute a transition only where no source
already holds one. It MUST keep the sources' own timestamps for events they produced, and
SHALL label an event it computed itself as computed.

#### Scenario: A finding clears

- **WHEN** a drift finding present at the last refresh is absent from this one
- **THEN** `drift.cleared` is recorded once, scored against the console's clock, and the
  stored fingerprint is removed

#### Scenario: The sources did not change

- **WHEN** two refreshes read the same state
- **THEN** no event is written, and the refresh count still advances

#### Scenario: A task's own record is mirrored

- **WHEN** the task store holds an event newer than the feed
- **THEN** it is mirrored with the timestamp that source recorded and its identity, and a
  second refresh mirrors it once

### Requirement: The feed says what changed and the window it covers

The API SHALL serve the transitions as one feed with filters for time, target and kind,
and SHALL carry a coverage block: when the feed begins, when it was last refreshed, how
many refreshes it covers, and that events older than the retention are dropped. An empty
feed MUST NOT be presented as health.

#### Scenario: Nothing has happened

- **WHEN** the feed is empty and the last refresh is recent
- **THEN** the payload says both, so the reader can tell silence from a stalled console

#### Scenario: The window shrinks

- **WHEN** retention drops old events
- **THEN** the coverage block reports the surviving window rather than implying the full
  history

#### Scenario: An offline bundle

- **WHEN** the console is exported
- **THEN** the bundle carries the feed frozen with the coverage it had at export time

### Requirement: A scheduled job is shown against the threshold already applied

The console SHALL report, for each scheduled job it can see, the last attempt, its
outcome, its age, and whether that age is past the threshold the fleet's drift rules
apply. It MUST read that threshold rather than declare a second one.

#### Scenario: A job has not run in its window

- **WHEN** a job's age exceeds the threshold its counterpart in the drift rules declares
- **THEN** the payload marks it overdue and carries the same threshold value

#### Scenario: A job is inside its window

- **WHEN** a job's age is below that threshold
- **THEN** it is reported as current, with its age
