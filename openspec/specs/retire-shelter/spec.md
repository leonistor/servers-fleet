# retire-shelter Specification

## Purpose

Takes things out of the fleet: a deletion happens only against a verified archive,
the service that matters is supervised before anything is removed, and what remains
stops being reachable except through the proxy and ssh.

## Requirements

### Requirement: A deletion is gated on a verified archive

The deletion job SHALL refuse to delete a path that holds data unless the
repository already holds a `pre-retirement` snapshot covering it, and SHALL name
the path and the missing archive when it refuses. The archive is taken and verified
by the backup capability; this requirement is the gate on the deletion side.

#### Scenario: Verified archive present
- **WHEN** a declared path's pre-retirement archive is listed in the repository and
  passed its restore check
- **THEN** the deletion proceeds for that path

#### Scenario: Archive missing or unverified
- **WHEN** a path about to be deleted has no verified archive
- **THEN** the job refuses the whole run, names the path, and deletes nothing

#### Scenario: Deletion by hand
- **WHEN** a person or agent deletes a data path outside the reviewed job
- **THEN** it is not covered by this gate and the change that authorised the
  deletion has not happened

### Requirement: Public exposure is closed by binding, not by trust

Every service that is not the reverse proxy SHALL listen on a loopback address. A
listener reachable from a public address SHALL be treated as a fault to close, not
as a configuration to note, and a service that cannot bind loopback SHALL be
disabled rather than left reachable.

#### Scenario: Container published on every interface
- **WHEN** a container publishes a port on `0.0.0.0`
- **THEN** it is republished on `127.0.0.1` and the public listener disappears

#### Scenario: Listener that has no loopback mode
- **WHEN** a listener can only bind a public address and the proxy does not need it
- **THEN** the service is disabled, and the observation no longer reports the port

#### Scenario: A new public bind appears later
- **WHEN** a target starts listening on a non-loopback address that is not the proxy
- **THEN** the observation reports it as exposed drift

### Requirement: The host firewall admits only the proxy and ssh

Each target SHALL run a host firewall whose default inbound policy is deny, with
only `22`, `80` and `443` admitted. The firewall SHALL NOT be enabled until the ssh
rule is in place, so a mistake cannot lock the operator out of a remote target.

#### Scenario: Enabling the firewall
- **WHEN** the firewall is enabled on a target reached over ssh
- **THEN** the ssh rule is already present and the connection survives

#### Scenario: A port outside the policy
- **WHEN** a client connects to a port that is not `22`, `80` or `443`
- **THEN** the connection is refused at the host, whatever listens behind it

#### Scenario: Repeated failed logins
- **WHEN** an address fails authentication repeatedly over ssh
- **THEN** it is banned for a bounded time by the intrusion filter

### Requirement: The service that matters is supervised before anything is deleted

On the customer target, the deployments that stay SHALL have a unit that is enabled
and running before any retirement is executed there, so no step of the change leaves
the site with neither its process nor a supervisor.

#### Scenario: The box reboots
- **WHEN** the customer target reboots
- **THEN** the site's listeners return without anyone logging in

#### Scenario: Deletion attempted first
- **WHEN** a retirement step is planned for the customer target whose surviving
  deployments have no enabled unit
- **THEN** the plan is refused as out of order

### Requirement: A retirement leaves no residue

A retired deployment SHALL be stopped, disabled, and removed together with its
unit, container, published port and route. A retired path SHALL be deleted. Nothing
retired MAY start again after a reboot.

#### Scenario: Retired container
- **WHEN** a container-backed deployment is retired
- **THEN** the container, its compose stack and its published port are gone

#### Scenario: Retired unit
- **WHEN** a process-backed deployment is retired
- **THEN** its unit is stopped, disabled and removed, and does not return after a
  reboot

#### Scenario: Retired route
- **WHEN** a route's deployment is retired
- **THEN** the hostname stops being served and the proxy no longer declares it

### Requirement: The closed state is observable

After a retirement, the observation SHALL report no listener reachable from a
public address except the proxy and ssh, and SHALL report no route, deployment or
data path that the inventory does not declare.

#### Scenario: Drift after the change
- **WHEN** the observation runs after the retirements are applied
- **THEN** it reports no exposed listener and no undeclared route on any target
