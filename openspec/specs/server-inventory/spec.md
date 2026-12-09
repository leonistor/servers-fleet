# server-inventory Specification

## Purpose
Declares what the fleet is supposed to contain — targets, routes, deployments,
data — and keeps that declaration verifiable against what the targets actually
run, so every other capability has one authoritative source to read.

## Requirements

### Requirement: The repository is the declared surface

The system SHALL treat the repository inventory as the authoritative record of
every target, route, and deployment in the fleet. State observed on a target but
absent from the inventory, and state declared but absent from a target, SHALL
both be reported as drift.

#### Scenario: Route served but not declared
- **WHEN** a target serves a hostname that the inventory does not declare
- **THEN** the observation reports that hostname as undeclared

#### Scenario: Route declared but not served
- **WHEN** the inventory declares a route whose hostname the target does not serve
- **THEN** the observation reports that route as missing

### Requirement: Targets carry a risk class

Every target SHALL declare a risk class of `customer`, `internal`, or `scratch`.
Policies SHALL be selected by risk class and MUST NOT be selected by environment
names such as "production" or "staging".

#### Scenario: Target without a risk class
- **WHEN** a target is declared with no risk class
- **THEN** the inventory is rejected as invalid

#### Scenario: Policy resolved by risk class
- **WHEN** an agent asks what it may do on a target
- **THEN** the answer depends on that target's risk class and on nothing else

### Requirement: Routes are the unit of declaration

Each public name SHALL map to exactly one upstream, and the upstream kind SHALL be
either a file path, a loopback port, or a container. A deployment MAY own several
routes. Any upstream that is not a loopback address or a file path SHALL be
invalid, because only the reverse proxy may listen publicly.

#### Scenario: Two routes claim one name
- **WHEN** two declarations claim the same hostname
- **THEN** the inventory is rejected as invalid

#### Scenario: Upstream bound to a public interface
- **WHEN** a declared upstream is reachable on a non-loopback address
- **THEN** the inventory is rejected as invalid

### Requirement: Observation is read-only

Collecting observed state SHALL NOT modify the target in any way. It MAY read
processes, listeners, service units, installed packages, and files. It MUST NOT
write, restart, install, or reload anything.

#### Scenario: Observation on a customer target
- **WHEN** observation runs against a target with risk class `customer`
- **THEN** no file, service, or configuration on that target changes

### Requirement: Snapshots are committed

Each observation SHALL be stored as one JSON document per target in the repository. The
document SHALL carry `schema_version`, the `collected_at` of the last successful
collection, and `last_attempt` — when the most recent attempt ran, whether it succeeded,
and its error. Consecutive observations of an unchanged target SHALL differ only in
those timestamps.

#### Scenario: Two observations, no change

- **WHEN** observation runs twice against an unchanged target
- **THEN** the two documents are identical apart from `collected_at` and the attempt
  timestamps

#### Scenario: A document from an older writer

- **WHEN** a reader meets a snapshot whose `schema_version` it does not know
- **THEN** it refuses the document by name rather than reading fields that may have
  changed meaning

### Requirement: Drift is reported, never resolved

The system SHALL report drift as categories — undeclared, missing, exposed, stale,
unbacked, unrendered, security, unreachable — and MUST NOT correct it automatically. Every finding
SHALL carry a `resolution` naming the file or verb that corrects it, a `subject` naming
what it is about, and the report SHALL print the resolution. A category with no
resolution SHALL be a defect in the reporter, not a quiet omission.

#### Scenario: Publicly exposed service

- **WHEN** a listener is bound to a non-loopback address and is not the reverse proxy
- **THEN** it is reported as exposed, with a resolution and a subject, and nothing is
  changed

#### Scenario: Two findings of one category

- **WHEN** one target has two missing hostnames
- **THEN** each finding carries its own hostname as its subject

#### Scenario: A finding ages

- **WHEN** the same finding is reported by two runs whose detail text differs only in an
  age
- **THEN** the subject is identical, so a reader can follow one finding across reports

#### Scenario: A target that cannot be reached

- **WHEN** a target's most recent attempt failed and it has no body to compare
- **THEN** it is reported as `unreachable` and no other category is reported for it,
  because "everything is missing" is what a failed observation looks like

#### Scenario: A target seen, then lost

- **WHEN** a target has a body from an earlier success and its latest attempt failed
- **THEN** it is reported as `unreachable` by its own timestamps, and its categories are
  still reported from the body it has

#### Scenario: A declared capture was never rendered

- **WHEN** a capture is declared for a target and the target's rendered scope does not carry it
- **THEN** it is reported as `unrendered`, with the verb that re-renders the scope

### Requirement: Drift observes all network listener exposure

The system SHALL observe TCP and UDP listeners, and drift MUST report a non-loopback
listener that is not explicitly permitted. A permitted socket SHALL come from a
declaration, never inferred from the process that bound it. A LAN permit SHALL name its
target and network and MUST NOT be fleet-wide. A `local` target is trusted: drift MUST
NOT report a firewall's absence or inactivity, and MUST still report any admission
beyond the edge set or a declared LAN permit.

#### Scenario: Service binds to the target address
- **WHEN** a non-permitted service listens on the target's declared address
- **THEN** drift reports it as exposed

#### Scenario: UDP service binds outside loopback
- **WHEN** a UDP listener binds outside loopback on a port that is not permitted for an edge service, a test-bed host or a declared client socket
- **THEN** drift reports it as exposed

#### Scenario: A host holds a client socket
- **WHEN** a listener matches a `surface.CLIENT_SOCKETS` entry, whose reason says the socket receives a reply rather than serving traffic
- **THEN** drift does not report it, and the declaration carries the reason a reviewer can read

#### Scenario: A permit matches nothing
- **WHEN** a permitted socket has no matching listener on a target
- **THEN** nothing is reported, because drift reports what listens rather than what is allowed

#### Scenario: A malformed permit is declared
- **WHEN** a `CLIENT_SOCKETS` key is not a protocol and port, or its reason is empty
- **THEN** `surface.validate()` rejects the declaration rather than carrying an unexplained exception

#### Scenario: A LAN service is offered to one network
- **WHEN** a declared LAN service listens on a non-loopback address of its own target
- **THEN** drift does not report the listener, and it reports the service as exposed if the
  observed firewall admits it from anywhere other than the declared network

#### Scenario: A LAN service binds an ephemeral port
- **WHEN** a declared LAN service names no port, because the service binds one the
  declaration cannot know in advance
- **THEN** drift permits that protocol on that target, and the permit still carries its reason

#### Scenario: A home box has no firewall
- **WHEN** a target whose provider is `local` is observed with no firewall, or an inactive one
- **THEN** drift reports nothing about it, because a trusted LAN target is not required to have one

#### Scenario: A LAN service is declared for a target that does not offer it
- **WHEN** a LAN service permit names a target that the inventory does not declare
- **THEN** `surface.validate()` rejects the declaration, because a permit with no target permits
  nothing and hides the target that should have been declared

### Requirement: Drift reports an unsafe or unknown firewall state

Observed firewall state SHALL be evaluated against the fleet's declared ingress
policy. An inactive, permissive, or unreadable firewall MUST NOT be treated as
healthy.

#### Scenario: Firewall is inactive or permits incoming by default
- **WHEN** an observation reports an inactive firewall or a default-incoming policy other than deny
- **THEN** drift reports the target as exposed and identifies the firewall condition

#### Scenario: Firewall admits an undeclared port
- **WHEN** an active firewall admits an incoming port outside the declared edge set
- **THEN** drift reports the unexpected admission as exposed

#### Scenario: Firewall state cannot be read
- **WHEN** observation cannot determine whether the firewall is active and default-deny
- **THEN** drift reports the firewall state as unknown rather than silently passing

### Requirement: Data paths are declared

Every deployment that persists state SHALL declare each of its data paths
together with a capture kind, so that both the backup scope and the capture
method are derived from the inventory rather than guessed. A persisting
deployment with no declared paths, or a path whose capture kind is unknown,
SHALL be reported as a fault rather than skipped.

#### Scenario: Deployment with undeclared data
- **WHEN** a deployment persists state but declares no data path
- **THEN** the observation flags it as unbacked

#### Scenario: Capture kind unknown
- **WHEN** a declared data path names a capture kind the backup job does not
  implement
- **THEN** the inventory is rejected as invalid rather than the path being
  silently omitted

#### Scenario: Live database declared
- **WHEN** a data path is declared as a live SQLite store
- **THEN** the backup captures it through a method that never reads the live file
  directly, and a directory declared as a database is rejected as invalid

### Requirement: Retirement removes the declaration with the resource

A resource that is retired SHALL be removed from the inventory in the change that
deletes it: its route, deployment entry, data paths, environment-file entries and
disposition. An entry left behind SHALL be reported as missing rather than read as
a successful deletion.

#### Scenario: Deployment retired
- **WHEN** a deployment is deleted from a target
- **THEN** its route, deployment entry, data paths, environment files and
  disposition are absent from the inventory in the same change

#### Scenario: Entry left behind
- **WHEN** the declaration still names a deployment that no longer exists on its
  target
- **THEN** the observation reports it as missing drift

#### Scenario: A captured path is retired
- **WHEN** a deployment whose path a capture covers is retired
- **THEN** the capture is removed with it, and the rendered scope on every target
  is re-rendered before the next scheduled run

#### Scenario: Artifact retired
- **WHEN** a declared artifact that is not a deployment — a directory, a dump — is
  deleted
- **THEN** its disposition entry is removed with it

### Requirement: Risk is asked for by name, and only named exceptions exist

A deploy file SHALL obtain a host's risk class through the declaration rather than
by indexing the target map. The declaration SHALL answer with a declared target's
class, MAY answer `scratch` for a name matching the test-bed prefix, and MUST raise
for every other undeclared name.

#### Scenario: A declared target
- **WHEN** the risk class of `storefront.example.com` is requested
- **THEN** the answer is `customer`, as declared

#### Scenario: A test-bed guest
- **WHEN** the risk class of `vm-1` is requested
- **THEN** the answer is `scratch`

#### Scenario: An unrecognised name
- **WHEN** the risk class of a name that is neither declared nor test-bed shaped is requested
- **THEN** the request raises, naming the name and the prefix it expected

### Requirement: The inventory host list stays the declared fleet

The host list derived for execution SHALL contain exactly the declared targets, and
MUST NOT contain a test-bed guest.

#### Scenario: Deriving the host list
- **WHEN** the inventory is built from the declaration
- **THEN** every declared target appears once
- **AND** no guest name appears

### Requirement: A route may declare path handles

A route MAY declare `paths`: a list of handles, each naming a path, the upstream
that answers it, and — where the path accepts a write — the credential it requires
by name. A route without `paths` keeps its single whole-host upstream. A declared
path MUST begin with `/`, MUST be unique within its hostname, and MUST NOT name a
public address, because only the reverse proxy may listen publicly.

#### Scenario: A route with paths
- **WHEN** a route declares two paths with loopback upstreams
- **THEN** validation accepts them and the proxy render emits one handle per path

#### Scenario: A duplicate path
- **WHEN** two handles on the same hostname name the same path
- **THEN** validation refuses the declaration

#### Scenario: A public upstream
- **WHEN** a path handle names a public address
- **THEN** validation refuses it, for the same reason a whole-host route would be
  refused

#### Scenario: A path without a credential where one is required
- **WHEN** a path accepts a write and names no credential
- **THEN** validation refuses it rather than render an open write path

### Requirement: A deployment declares its supervision and the unit that provides it

A deployment SHALL declare how it stays running: `systemd` where a unit supervises it, `compose`
where its own stack file is converged by the stacks deploy, or `n/a`/`none` where nothing runs it —
never absent, because a reader cannot tell an oversight from a fact. A `systemd` deployment SHALL
name its unit, and a `process` deployment declared `systemd` MUST name one. A `compose` deployment
SHALL name its `stack` and declare `shape: container`.

#### Scenario: A supervised process

- **WHEN** a deployment's shape is `process` and a unit runs it
- **THEN** the declaration names the unit, and the observation reports that unit's state under that
  name

#### Scenario: Unit claimed, none installed

- **WHEN** a deployment names a unit that the target does not have
- **THEN** the observation reports it as missing drift

#### Scenario: Supervision omitted

- **WHEN** a `process` deployment declares supervision `systemd` and no unit name
- **THEN** validation refuses the declaration

#### Scenario: A compose-supervised deployment

- **WHEN** a deployment declares supervision `compose` and names its stack
- **THEN** validation accepts it, the stacks deploy converges that stack on the deployment's target,
  and the route probe over the public name is what reports it alive or dead

#### Scenario: A compose deployment with no stack

- **WHEN** a deployment declares supervision `compose` and names no stack, or declares a stack while
  its supervision is not `compose`
- **THEN** validation refuses the declaration

### Requirement: Operational agent secret files are declared by target

Secret-bearing files owned by operational agents that run at target level SHALL be declared against
their target and owning service by absolute path and file mode. The declaration MUST NOT contain
secret values and MUST reject unknown targets, relative paths, or malformed modes.

#### Scenario: An operational agent file is declared
- **WHEN** an operational agent uses a secret-bearing file on a declared target
- **THEN** the inventory records the target, owning service, absolute path, and mode without the file's contents

#### Scenario: An invalid host secret-file declaration
- **WHEN** a target-scoped secret-file entry names an unknown target, relative path, or invalid mode
- **THEN** inventory validation refuses the declaration

### Requirement: Secret-file modes are observed

Observation SHALL include the permission mode of every secret file the
declaration names, in both `ENV_FILES` and `HOST_ENV_FILES`. Drift MUST report
a declared secret file the observation cannot see as missing, and a mode that
differs from the declared one as exposed. A snapshot that predates the
observation MUST NOT be read as either.

#### Scenario: Declared secret file is absent
- **WHEN** the declaration names a secret file for a target and the
  observation cannot see that file on the target
- **THEN** drift reports it as missing, naming the path

#### Scenario: Mode differs from the declaration
- **WHEN** an observed secret-file mode differs from the mode the declaration
  names for it
- **THEN** drift reports it as exposed, naming both the observed and the
  declared mode

#### Scenario: Snapshot predates the observation
- **WHEN** a snapshot carries no secret-file modes
- **THEN** drift reports nothing about secret files for that target

#### Scenario: Declaration omits the mode
- **WHEN** an `ENV_FILES` entry names no octal mode
- **THEN** the inventory is rejected as invalid rather than the mode being
  silently unobserved

### Requirement: The declaration names how each deployment is watched

The inventory SHALL allow a per-deployment watch entry naming a feed kind (`repo` for
a repository advisory feed, `osv` for an ecosystem package, `none` for nothing) and
the version that is watched. An entry SHALL be validated against the deployment it
names: an unknown deployment, an unknown feed kind, a `repo` entry without a
repository, an `osv` entry without a package and ecosystem, and a version that is not
a non-empty string SHALL all be rejected.

#### Scenario: A watch entry names nothing real

- **WHEN** the declaration carries a watch entry for a deployment that does not exist,
  or a feed kind outside the enum
- **THEN** the inventory is rejected rather than carrying a check nobody performs

#### Scenario: A watched entry is incomplete

- **WHEN** a `repo` entry carries no repository, or an `osv` entry carries no package
  or ecosystem
- **THEN** the inventory is rejected

#### Scenario: The scope is rendered

- **WHEN** the watch scope is rendered for a target
- **THEN** it contains that target's deployments, their feed kinds and versions, and
  no secret value or path that the runner does not need

### Requirement: A deployment without a watch entry is not a defect

A deployment with no watch entry SHALL be rendered as `none`, because a first-party
deployment legitimately has no upstream feed. Drift MUST NOT report a missing watch
entry; the watch's status SHALL name the deployment as `none` so the gap is visible
without being a failure.

#### Scenario: A deployment is declared without a watch entry

- **WHEN** a deployment has no watch entry
- **THEN** the rendered scope marks it `none`, and drift does not report it as a
  failure

### Requirement: The declaration merges generated project declarations with the hand-written maps

`surface.py` SHALL merge every `declarations/<slug>.py` into `ROUTES`,
`DEPLOYMENTS`, `DATA`, `BACKUP`, `DISPOSITIONS` and `PROJECTS` at import, resolving
the directory relative to the repository rather than the working directory. A name declared by both a generated
file and the hand-written maps SHALL raise at import, naming the file and the
declaration, so validation, renders and tests cannot proceed on a contradiction.

#### Scenario: An onboarded project is declared

- **WHEN** `declarations/proposal-site.py` declares the `proposal-site` route and deployment
- **THEN** `surface.ROUTES` and `surface.DEPLOYMENTS` contain them, and
  `surface.py --validate` reports them like any hand-written entry

#### Scenario: The same name twice

- **WHEN** a generated file declares a name that is also hand-written
- **THEN** importing the declaration raises and names both sources

#### Scenario: A generated declaration is deleted

- **WHEN** a project's `declarations/<slug>.py` is removed
- **THEN** the merged maps no longer contain its entries, and validation passes if
  nothing else referred to them

### Requirement: Validation and drift treat generated entries exactly like hand-written ones

Every existing declaration check SHALL apply to merged entries without exception:
route upstreams, deployment shapes, exposure, data paths, backups, and the drift
comparison. A generated entry MUST NOT be exempted from a check, and no check may
depend on the source file of an entry.

#### Scenario: A generated entry is wrong

- **WHEN** a generated deployment names a unit that none of its routes serve, or a
  data path the shape does not allow
- **THEN** `--validate` rejects it with the same message a hand-written entry would
  produce

### Requirement: A failed observation is recorded, not omitted

When collection cannot reach a target, the observation SHALL keep the previous
document's body and record the attempt in `last_attempt`. When no previous body
exists it SHALL write a document with `collected_at: null` and no body. It MUST NOT
leave the previous document unchanged and silent, and MUST NOT discard a body it
already has.

#### Scenario: A target that was observed before goes away

- **WHEN** collection fails for a target that has a previous observation
- **THEN** the document keeps that body and its `collected_at`, and `last_attempt`
  records the failure, its time and the error

#### Scenario: A target never seen

- **WHEN** collection fails for a target with no previous observation
- **THEN** a document is written with `collected_at: null`, no body, and the failed
  attempt

### Requirement: The durable copy role is declared once

A target MAY declare itself the fleet's durable copy holder, and at most one target MAY do so;
`surface.py` SHALL reject a second declaration rather than choosing between them. The role SHALL NOT
be carried by a target whose risk class is `scratch`, because a target expected to be wiped cannot
hold the last copy.

#### Scenario: The role is declared twice
- **WHEN** two targets declare the durable copy role
- **THEN** validation fails and names both, rather than reporting one as the holder

#### Scenario: A scratch box claims the role
- **WHEN** a target with risk class `scratch` declares the durable copy role
- **THEN** validation fails, naming the risk class as the reason

### Requirement: The durable copy holder is an ordinary fleet member

A target carrying the role SHALL be present in the derived host list, observed into `snapshots/`,
drifted against its declaration, and rendered into `STATUS.md`. It MUST NOT be exempted from a
declaration check or a drift category because of the role.

#### Scenario: The holder is observed like any other member
- **WHEN** observation runs across the fleet
- **THEN** the durable copy holder produces a snapshot, appears in the host list, and its drift
  findings are reported in the same categories as every other target

#### Scenario: The holder is unreachable
- **WHEN** observation cannot reach the durable copy holder
- **THEN** its previous snapshot body is kept and the attempt is recorded, as for any other target

### Requirement: A target is named once, in the declaration

A target's name SHALL be declared once, as its `surface.TARGETS` key, and every other use
SHALL reference the declaration rather than repeat the name. A short name SHALL be derived
from the declared key and MUST be unique across the fleet. A target-name literal in code
outside the declaration (`surface.py`, `declarations/`) and the test suite SHALL be refused
by the suite.

#### Scenario: A literal in code

- **WHEN** a module outside the declaration and the suite carries a target's name as a string
  literal
- **THEN** the suite fails, naming the file and the target, and the fix is a lookup against
  the declaration

#### Scenario: Two targets derive one short name

- **WHEN** two declared targets derive the same short name
- **THEN** validation refuses the declaration, because a short name that is not unique is not
  a name

#### Scenario: A new target

- **WHEN** a target is added to `surface.TARGETS`
- **THEN** its short name exists without editing a second map or any other file

#### Scenario: Prose is not a literal

- **WHEN** a docstring, a comment or a document names a target
- **THEN** nothing refuses it, because the rule is about code that needs the name to work,
  not about prose that explains it

### Requirement: Observation records what a container and a stack cost

The observation SHALL record, per running container, its image tag and its memory, and per declared
stack, its disk — assembled from the bind directory, the image size and the writable layer, never a
single recursive size of the data root, because image layers are stored outside it. A value that
cannot be measured SHALL be recorded as unknown, not zero, and collecting SHALL leave the target
unmodified.

#### Scenario: A stack is running

- **WHEN** the observation runs against a target with a running stack
- **THEN** the record carries that container's running image tag and its memory, so a difference
  from the declared tag can be reported without a second command

#### Scenario: A stack is declared and stopped

- **WHEN** a declared stack's container is not running
- **THEN** the disk it occupies is still recorded where it can be assembled from the declaration,
  so a parked stack is not invisible to the cost view

#### Scenario: A value cannot be measured

- **WHEN** a container's memory or a stack's disk cannot be read
- **THEN** the record holds an explicit unknown for that value, and a reader shows "unknown" rather
  than a zero that would read as "nothing"

#### Scenario: The observation runs

- **WHEN** the observation collects these facts
- **THEN** nothing on the target is written, restarted or installed

### Requirement: An instrument is declared with where it runs

An **instrument** SHALL be declared in `surface.INSTRUMENTS`, keyed by its name, with the
`runs_on` it lives on (`workstation`, or a declared target's name), a one-line `purpose`, and the
`source` path or repository that holds it. It MUST NOT carry a deployment, a route, a permit, a
capture or an observer, and its absence MUST NOT be reported as a drift finding: nothing here
executes it.

#### Scenario: A workstation utility is declared

- **WHEN** an instrument is added to `INSTRUMENTS` and `surface.py --validate` runs
- **THEN** it is reported among the declared instruments, and no deployment, route, capture or
  listener is created for it

#### Scenario: An instrument names somewhere the fleet does not hold

- **WHEN** an entry sets `runs_on` to a name that is neither `workstation` nor a declared target
- **THEN** validation refuses it, naming the target it could not find

#### Scenario: An instrument is missing a field

- **WHEN** an entry declares no `source`, or an empty `purpose`
- **THEN** validation refuses it, naming the instrument and the field it owes

#### Scenario: An instrument is never observed

- **WHEN** `observe.py` runs with the declaration holding an instrument
- **THEN** the snapshot carries no observation for it, and drift reports nothing about it

### Requirement: An app declares its one-line purpose

An app's `DEPLOYMENTS` entry SHALL declare a non-empty one-line `purpose`, stating what the app is for
in the fleet, so a view can name it without reading its unit, its routes or its shape.
`surface.py --validate` SHALL refuse an entry whose purpose is absent or empty, and the purpose MUST
NOT restate a value the entry already declares.

#### Scenario: An app with a purpose

- **WHEN** a deployment declares its purpose
- **THEN** the subject row for that app carries it, and the overview and the app's page show it
  verbatim

#### Scenario: A deployment with no purpose

- **WHEN** an entry omits `purpose`, or declares an empty one
- **THEN** validation refuses the declaration and names the deployment and the field it owes

#### Scenario: A purpose changes nothing else

- **WHEN** an entry's purpose is edited
- **THEN** its target, shape, exposure, supervision, routes, captures and permits are unchanged, and
  validation still passes
