# test-bed Specification

## Purpose
A disposable Debian 13 guest exists so a deploy file's first mutation can be
applied to a target that serves nothing, on a host that already runs the fleet's
own architecture natively. It is reproducible from a pinned base, reachable from
the operator's machine, never public, and never a fleet target.

## Requirements

### Requirement: A guest is reproducible from a pinned base image

The test bed SHALL build guests from one base image whose content is verified
against a hash recorded in the repository. A fetched image that does not match
MUST be refused before any guest is created.

#### Scenario: Image matches
- **WHEN** the deploy fetches the base image and its digest equals the recorded value
- **THEN** the image is installed as the base and any guest may clone from it

#### Scenario: Image was republished
- **WHEN** the fetched image's digest differs from the recorded value
- **THEN** the deploy refuses it and names both digests
- **AND** no guest is created from it

### Requirement: The base is built once and never used in service

Guests SHALL be clones of the base, and the base MUST NOT be booted as a working
machine, so that every run starts from the same state.

#### Scenario: Creating a guest
- **WHEN** a guest is created
- **THEN** it is a copy-on-write overlay on the base
- **AND** the base file is unchanged afterwards

#### Scenario: The base is never addressed directly
- **WHEN** an operator or agent targets a host for an apply
- **THEN** it targets a guest, not the base

### Requirement: A guest is not a fleet target

A test-bed guest SHALL NOT be declared in the fleet inventory, and its risk class
SHALL resolve by name to `scratch`. A name that is neither declared nor a test-bed
guest MUST raise rather than default to any class.

#### Scenario: A deploy file asks for a guest's risk
- **WHEN** a deploy file asks the risk class of a name matching the test-bed prefix
- **THEN** the answer is `scratch`

#### Scenario: A name that is neither
- **WHEN** the risk class of an unrecognised name is requested
- **THEN** the request fails and the name is reported

#### Scenario: A guest is not in the host list
- **WHEN** the pyinfra inventory is derived from the declaration
- **THEN** no guest appears in it

### Requirement: A guest is reachable for a plan or an apply

A guest SHALL accept an SSH connection from the operator's machine without being
reachable from the network the host sits on.

#### Scenario: A plan against a guest
- **WHEN** the operator runs a deploy file against a running guest
- **THEN** the connection is made through the host that holds it
- **AND** the guest's address is discoverable from the tooling rather than guessed

#### Scenario: Host is reachable, guest is not
- **WHEN** another machine on the LAN attempts to reach the guest's address
- **THEN** the attempt fails

### Requirement: The test bed adds no public listener

The virtualization stack and every guest SHALL bind no address outside the host,
and no port SHALL be admitted by the host's firewall for them.

#### Scenario: The stack is installed
- **WHEN** the deploy completes on the host
- **THEN** the host's admitted ports are unchanged
- **AND** the daemon's sockets are not publicly reachable

### Requirement: Teardown removes the guest and its storage

Destroying a guest SHALL remove its definition and its disk, and MUST NOT leave
state that the base or a later guest depends on.

#### Scenario: Destroying a guest
- **WHEN** a guest is destroyed
- **THEN** its definition and its overlay are both gone
- **AND** the base image remains usable for the next guest

### Requirement: The stack is provisioned from a reviewed deploy file

Installing or changing the virtualization stack SHALL happen through a deploy file
whose plan is reviewable like any other, on the host that declares it.

#### Scenario: A plan for the host
- **WHEN** the deploy file is applied in dry mode on the host
- **THEN** the plan lists the packages, the pool, the image and the service state
- **AND** nothing on the host changes
