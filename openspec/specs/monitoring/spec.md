# monitoring Specification

## Purpose
The fleet proves its own liveness: a declared route is probed with an assertion
that a broken-but-reachable site fails, the alarm reaches the operator, the prober
is not public, each target proves the freshness of its backups and host signals by
push, a second sender reports the prober's death, and one positive signal exists
so silence is never the only evidence.

## Requirements

### Requirement: Every declared route is probed with an assertion

The prober's endpoints SHALL be derived from the routes the inventory declares for
the fleet. Each HTTP endpoint SHALL assert a successful status code, and each
HTTPS endpoint SHALL additionally assert a minimum remaining certificate lifetime.
A target that answers with an error status MUST be recorded as down, because a
`502` from the reverse proxy is a complete HTTP response.

#### Scenario: A declared route
- **WHEN** the prober is installed and the declaration names a hostname
- **THEN** exactly one endpoint probes that hostname at its declared TLS scheme

#### Scenario: Broken but reachable
- **WHEN** an endpoint answers with a `502` or any non-success status
- **THEN** the endpoint is recorded down and the alert names the status assertion

#### Scenario: Certificate near expiry
- **WHEN** an HTTPS endpoint's certificate has less than the declared remaining
  lifetime
- **THEN** the endpoint is recorded down with the certificate condition as the
  reason

#### Scenario: A route is removed
- **WHEN** a route no longer appears in the declaration
- **THEN** the rendered configuration no longer probes it, and drift reports the
  rendered file as changed until it is applied

### Requirement: A monitor is never silent by default

Failure notification SHALL be enabled on every probe, and the thresholds that
decide when a failure pages and when a sustained failure reminds SHALL be
declared rather than left at a default that can be off. A single failed sample
MUST NOT page, and a flapping endpoint MUST NOT repeat without bound.

#### Scenario: One failed sample
- **WHEN** an endpoint fails once and then succeeds
- **THEN** no message is sent

#### Scenario: Sustained failure
- **WHEN** an endpoint stays down past the declared reminder interval
- **THEN** at most one reminder is sent per interval, not one per probe

### Requirement: Recovery does not send an email

When a previously alerted route or watchdog check recovers, monitoring SHALL clear its failure state without sending a recovery email. The weekly health digest SHALL remain enabled as the positive delivery-liveness signal.

#### Scenario: A probed route recovers
- **WHEN** a route that previously triggered an alert passes its configured assertions again
- **THEN** the endpoint returns to healthy without sending a recovery email

#### Scenario: A watchdog check recovers
- **WHEN** a watchdog check that previously failed passes again
- **THEN** the watchdog clears its failure state without sending a recovery email

#### Scenario: A healthy week passes
- **WHEN** a week passes without an incident
- **THEN** the weekly health digest still arrives

### Requirement: The prober's interface is not public

The prober SHALL bind a loopback address. Only paths the declaration names SHALL
be routed to it, no other path on that host SHALL answer, and the prober's own UI
MUST NOT be routed. A routed path that accepts a write SHALL require a credential
the repository does not contain.

#### Scenario: The UI is not routed
- **WHEN** a request for a path the declaration does not name arrives at the host
- **THEN** the proxy serves nothing for it

#### Scenario: An unauthenticated push
- **WHEN** a push is posted without the endpoint's token
- **THEN** it is refused and no health state changes

#### Scenario: The health path
- **WHEN** the allowlisted watchdog requests `/health`
- **THEN** it receives the prober's status, and the same request from another
  source does not

### Requirement: Alerts leave through one declared channel

Every alert SHALL be delivered through the declared channel, and its credential
SHALL be referenced by path and mode rather than stored in the repository. The
prober's state SHALL survive a restart, so that a restart does not report an
absence.

#### Scenario: Credential missing
- **WHEN** the channel's credential file is absent or not `0400 root`
- **THEN** the install refuses rather than start a silent prober

#### Scenario: Prober restarts
- **WHEN** the prober is restarted with no change in a target's behaviour
- **THEN** no alert is sent

### Requirement: A target proves backup and host freshness by push

Each target SHALL run a pusher that reports a failed capture as soon as the run
records it, using the same staleness rule the drift report uses rather than a
second copy of it. A target that has stopped reporting SHALL be reported as down
by the absence of its push inside the declared interval, and the interval SHALL be
stated for each scheduled job.

#### Scenario: A capture fails
- **WHEN** a scheduled capture records a failure
- **THEN** the pusher reports the failure with the finding text within its next run

#### Scenario: A box stops talking
- **WHEN** a target's pushes stop for the declared interval
- **THEN** the prober reports that target as down

#### Scenario: The rule is not duplicated
- **WHEN** the staleness threshold changes
- **THEN** the pusher's decision changes with it, because it reads the same rule
  the drift report does

### Requirement: The prober's death is reported by a second sender

A target other than the prober's own SHALL probe the prober's health and at least
one customer-facing hostname, and SHALL deliver its alarm directly, so that the
loss of the prober does not lose the alarm. A disposable target that sleeps MUST
NOT be the sender, because its own absence would be indistinguishable from an
outage.

#### Scenario: The prober is stopped
- **WHEN** the prober stops answering and the second sender is healthy
- **THEN** the operator receives a message naming the prober

#### Scenario: The refuge is asleep
- **WHEN** the LAN target is powered off outside its window
- **THEN** no alarm is raised by its absence

### Requirement: A positive signal exists so silence is not evidence

The fleet SHALL send a periodic message that reports that it is healthy, so that a
delivery failure and a healthy fleet cannot produce the same inbox. The channel's
suppression state SHALL be checked on a schedule, because delivery can be disabled
by a single unsubscribe.

#### Scenario: A healthy week
- **WHEN** a week passes with no incident
- **THEN** one digest arrives naming the monitored routes and the last backup age

#### Scenario: The recipient was suppressed
- **WHEN** the scheduled check finds the recipient suppressed
- **THEN** the finding is reported through the fallback recipient

### Requirement: Monitoring never adds a listener to a target

Installing monitoring MUST NOT open an inbound port on any target. A monitored
target reports outward only, and the customer-facing target carries no monitoring
daemon beyond the pusher.

#### Scenario: A monitored target's listeners
- **WHEN** the target is observed after the monitoring install
- **THEN** its listening set is unchanged apart from the proxy

#### Scenario: The customer target
- **WHEN** monitoring is applied to the customer target
- **THEN** only the pusher and its timer are installed

### Requirement: The assertion is proven against a real failure before the fleet is called monitored

Before the install is rolled out, a `502` from a reverse proxy with no live
upstream SHALL be proven to record the endpoint as down and to deliver exactly one
message, and sustained failure SHALL be proven not to repeat inside the reminder
interval.

#### Scenario: The 502 proof
- **WHEN** an endpoint points at a proxy route with nothing listening
- **THEN** the endpoint is down, one message arrives, and a healthy endpoint beside
  it sends nothing

#### Scenario: Sustained failure
- **WHEN** the failed endpoint stays down for thirty minutes
- **THEN** no additional message arrives inside the reminder interval

### Requirement: Every target reports, or declares why it does not

A target SHALL either declare the pusher's credential in `surface.HOST_ENV_FILES` or be named in
`surface.NO_PUSHER` with a reason. Validation MUST refuse a target in neither, a target in both, an
exception naming an undeclared target, and an exception with no reason. The rendered prober
configuration SHALL carry three heartbeat endpoints per target that declares the credential, and none
for a target that does not.

#### Scenario: A box that runs no pusher
- **WHEN** a declared target names no `/etc/fleet-monitor/push.env` and appears in `NO_PUSHER` with a reason
- **THEN** validation passes, and the rendered config contains no heartbeat endpoint for it
- **AND** `drift.py` still judges what it can observe, including its backup timer's record

#### Scenario: A box nobody decided about
- **WHEN** a declared target names no pusher credential and no exception
- **THEN** validation fails, naming the target and the file it owes

#### Scenario: A contradiction
- **WHEN** a declared target both declares the pusher credential and appears in `NO_PUSHER`
- **THEN** validation fails, because one of the two is wrong

#### Scenario: An exception with no target
- **WHEN** `NO_PUSHER` names a target the inventory does not declare, or gives an empty reason
- **THEN** validation fails, because an exception with no target excuses nothing

#### Scenario: The prober follows the credential
- **WHEN** the config is rendered for a fleet of two targets where only one declares the pusher credential
- **THEN** exactly three heartbeat endpoints exist, all in that target's group
