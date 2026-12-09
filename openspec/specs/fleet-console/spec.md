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

### Requirement: The interface shows every declared subject

The interface SHALL show one row for every subject the declaration holds — target, stack, app or
instrument — beside the topology and not in place of it, read from the same `/api/fleet` payload
the API serves. A row for an instrument SHALL carry no health word and SHALL read **not measured**,
sorting after every row that has one. Selecting a row SHALL select its host node where it has one
and SHALL NOT ask for a payload no endpoint serves.

#### Scenario: A subject is added to the declaration

- **WHEN** a target, stack, app or instrument is added to `surface.py` and the interface reloads
- **THEN** a row for it appears from the payload, with no change to the interface's own code or
  data

#### Scenario: An instrument is shown

- **WHEN** an instrument's row is rendered
- **THEN** it reads not measured and carries no health word, rather than defaulting to one it
  cannot earn

#### Scenario: A row for a stack is selected

- **WHEN** a reader selects a stack or app whose host is a declared target
- **THEN** that target's node is selected and its detail is shown from the payload the interface
  already holds

#### Scenario: The interface and the API disagree

- **WHEN** the interface is showing a subject row
- **THEN** every value on it came from the payload the API served, so a difference is a rendering
  bug and not two answers

### Requirement: The app opens on a screen that answers the glance

The interface SHALL open on an overview holding, above the fold, a band of four answers: the worst
health state the fleet holds with its count and reason — never a count of one state standing in for
another — the age of the newest snapshot against its limit, the customer target's state with its
approval rule, and the last and next capture. It MUST NOT report nothing wrong while any subject is
contradicted, silent or degraded, nor when the payload carries no subject.

#### Scenario: Nothing is contradicted and three targets are silent

- **WHEN** the fleet holds no contradiction and three silent subjects
- **THEN** the band leads with `3 silent`, not with a zero count of contradictions

#### Scenario: Nothing is wrong

- **WHEN** every subject reads `ok` or is not measured
- **THEN** the band says nothing disagrees, and still states the snapshot's age against its limit

#### Scenario: The screen is older than the limit

- **WHEN** the newest snapshot is past the drift threshold
- **THEN** every screen carries a non-dismissible stale banner naming the age and the limit

#### Scenario: A payload with no subjects

- **WHEN** the payload carries no subject — the committed sample, or a bundle written before
  subjects were projected
- **THEN** the overview says the payload carries none, and does not read nothing disagrees

### Requirement: Every subject and every target has one address

The interface SHALL address `#/` for the overview, `#/subjects` for the ledger,
`#/subject/<kind>/<name>` for a subject, `#/targets` for the graph, `#/target/<target>` for one target
with its drawer open, `#/activity` for the feed, and `#/help` for the explanation. It SHALL redirect the
retired `#/node/<target>` form in the same history entry, and open the overview for any hash it does not
recognise. A subject with no host target SHALL have a page and SHALL NOT link to one.

#### Scenario: A retired address is opened

- **WHEN** a reader follows a `#/node/<target>` link
- **THEN** the same target's drawer opens under `#/target/<target>`, without adding a history entry

#### Scenario: An instrument's page

- **WHEN** an instrument's page is opened
- **THEN** it shows its purpose and source, and offers no host link

#### Scenario: A bookmark from before the overview

- **WHEN** a reader opens a `#/` bookmark
- **THEN** the overview renders, and the nav marks Overview — nothing redirects them away

#### Scenario: An address nothing claims

- **WHEN** a hash the interface does not recognise is opened
- **THEN** the overview renders, so the reader is never left on a blank screen

### Requirement: The customer target states its approval rule wherever it is shown

Wherever `storefront.example.com` appears — the landing band, the graph's node, its drawer, its
subject page — the interface SHALL show its risk class and the rule in words: changes there need
approval in words, and silence is not approval. It MUST NOT reduce the rule to a colour, a pill or
a tooltip.

#### Scenario: The customer target's drawer is opened

- **WHEN** the drawer for the customer target is open
- **THEN** the approval sentence is present in words, not only the risk pill

### Requirement: A probe is shown as it was read

The interface SHALL render each route probe and push heartbeat with the state the payload carries —
`ok`, `stale`, `failed`, never probed, or never arrived — and SHALL render an unreadable prober as
its own state, with the reason. It MUST NOT render a probe as `ok` for want of a state, and a
summary count of healthy probes SHALL count only probes that answered.

#### Scenario: A route fails

- **WHEN** one hostname's last probe failed
- **THEN** that hostname reads failed wherever it appears, and the healthy count excludes it

#### Scenario: The prober cannot be read

- **WHEN** the prober's statuses cannot be fetched
- **THEN** the interface says the prober is unreadable and names the reason, and no probe reads `ok`

### Requirement: The interface refreshes, and says when it has not

The interface SHALL re-read the fleet payload every 60 seconds and SHALL show the age of what it
holds. Where a refresh fails, it SHALL keep the last payload and mark it stale with the reason and
the time of the last success. It MUST NOT present a payload of unknown age as current.

#### Scenario: A refresh fails

- **WHEN** the service stops answering after a successful load
- **THEN** the last payload stays on screen, marked stale, with the failure's reason and the last
  successful read's time

### Requirement: One bundle exports the whole app

`console_server.py export` SHALL write one bundle serving every route of the app: the fleet payload,
the prober's statuses, the feed with its coverage, the schedule, each target's detail and the built
interface. An exported bundle MUST NOT be a partial app that hides a view the live app serves.

#### Scenario: The bundle is opened from disk

- **WHEN** an exported bundle is served statically
- **THEN** the overview, the ledger, a subject page, the targets view, the activity view and help all
  render from the bundle, and the feed carries the coverage it had at export time

### Requirement: The keyboard keeps two promises

The interface SHALL focus the name filter on `/` when the ledger is on screen, and close an open
drawer on `Escape`. Row-by-row keyboard navigation is deliberately absent, because the app is read in
a glance rather than kept open; that absence SHALL be recorded rather than left as a gap.

#### Scenario: The reader types a slash

- **WHEN** `/` is pressed with no field focused and the ledger is on screen
- **THEN** the name filter takes focus and typing narrows the ledger

#### Scenario: A slash on another screen

- **WHEN** `/` is pressed on the overview, help, the graph or the feed
- **THEN** no field takes focus and the reader is not moved to another screen

### Requirement: The overview reports errors and nothing else

The overview SHALL list every subject the payload judges `contradicted` or `silent`, every route probe
that failed and every scheduled job past its threshold and left overdue — each naming its subject, the
reason the payload carries, its age, and a link to the page holding it in full. It SHALL report
`degraded` as a count of pending work and MUST NOT list it as an error. Below the band the overview
MUST NOT show a commit, a unit, an image, a port or a threshold.

#### Scenario: A contradicted app

- **WHEN** an app's declaration and observation disagree
- **THEN** it leads the error list with the reason the payload gives and the age of the observation,
  and its link opens that app's page

#### Scenario: Only pending work

- **WHEN** every subject is `ok` or `degraded`, no route probe failed and no job is overdue
- **THEN** the error list says there are no errors and names the degraded count as pending work

#### Scenario: A probe failed on a target that reads ok

- **WHEN** a route probe failed while its target's health is `ok`
- **THEN** the failure is listed with the probe's own state, because health does not carry it

#### Scenario: Nothing technical below the band

- **WHEN** the overview is rendered
- **THEN** no unit name, image tag, port, commit or threshold appears below the band

### Requirement: The overview shows every subject with the purpose declared for it

The overview SHALL show one line for every declared app, stack and instrument, grouped by kind,
carrying the purpose the payload declares for it, its location — the target it runs on, or the
workstation — its state and a link to its page. It SHALL NOT derive a description from an image, a
port, a unit or a route, and a payload that carries no purpose SHALL read as not declared rather than
as an empty column.

#### Scenario: An app, a stack and an instrument

- **WHEN** the overview is rendered
- **THEN** each has its name, its declared purpose, its location, its state and a working link to its
  page

#### Scenario: A payload written before the purpose existed

- **WHEN** the payload carries no purpose for a subject
- **THEN** the line says the purpose is not declared, and the link still opens the subject's page

#### Scenario: An instrument's line

- **WHEN** an instrument is shown and nothing observes it
- **THEN** it reads not measured and names where it runs, never a health word it cannot earn

### Requirement: Help is one page and the vocabulary has one copy

The interface SHALL serve `#/help`, reachable in one click from every screen, stating how to read the
health words, the risk classes and the ages, the vocabulary of subject, target, stack, app and
instrument, the read-only rule in words, and where the runbooks live. The vocabulary and those
explanations SHALL be rendered from one copy, so the overview and help cannot disagree.

#### Scenario: A reader asks what silent means

- **WHEN** a reader follows the Help link
- **THEN** the page defines the word and the age limits it is judged against without leaving the app

#### Scenario: The vocabulary exists once

- **WHEN** the vocabulary on the overview is compared with the vocabulary in help
- **THEN** both are the same words, because one copy renders both

#### Scenario: The read-only rule is stated, not implied

- **WHEN** help is read
- **THEN** it says every change in the fleet comes from a reviewed deploy file and a click in the
  console is not one
