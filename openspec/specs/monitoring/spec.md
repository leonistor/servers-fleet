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
by a single unsubscribe. The digest SHALL also report what the channel did since the
previous digest: how many messages were sent and how many duplicates were suppressed.

#### Scenario: A healthy week
- **WHEN** a week passes with no incident
- **THEN** one digest arrives naming the monitored routes and the last backup age

#### Scenario: The recipient was suppressed
- **WHEN** the scheduled check finds the recipient suppressed
- **THEN** the finding is reported through the fallback recipient

#### Scenario: A week with incidents
- **WHEN** messages were sent and duplicates were suppressed since the previous digest
- **THEN** the digest names both counts beside the routes and the last backup age

#### Scenario: The record was lost
- **WHEN** the sender's record of what it sent cannot be read
- **THEN** the digest reports the counts as unknown rather than zero, and still sends

### Requirement: Monitoring never adds a listener to a target

Installing monitoring MUST NOT open a listener reachable from off-host on any target. A monitored
target reports outward only, and the customer-facing target carries no monitoring daemon beyond the
pusher. The prober MAY run a loopback-only relay that accepts the prober's own alerts, and every
such listener SHALL be named where the monitoring install is reviewed rather than inherited.

#### Scenario: A monitored target's listeners
- **WHEN** the target is observed after the monitoring install
- **THEN** its listening set is unchanged apart from the proxy

#### Scenario: The customer target
- **WHEN** monitoring is applied to the customer target
- **THEN** only the pusher and its timer are installed

#### Scenario: The prober's relay
- **WHEN** the prober's listening set is observed after the install
- **THEN** the relay is bound to a loopback address and appears in no route the declaration renders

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

### Requirement: Every message the fleet sends carries one rendered shape

An alert and a digest SHALL be one message carrying both an HTML part and a text part, built from one
shape: a subject that states the decision, a summary that says what happened and since when, the
facts a reader needs to act, and a footer naming the cadence, the dedupe window and the next digest's
due date.

#### Scenario: Both parts, one shape
- **WHEN** any alert or digest is sent
- **THEN** the message carries an HTML part and a text part naming the same facts, in the same order

#### Scenario: A value that looks like markup
- **WHEN** a substituted value contains `<`, `>` or `"` — an upstream error string, for instance
- **THEN** it is rendered as text, and the body stays well-formed

#### Scenario: The subject is a decision
- **WHEN** a message is composed
- **THEN** its subject names the state and the subject of the finding, not the endpoint keys and
  hostnames the message was derived from

#### Scenario: The footer carries the deadline
- **WHEN** a digest is sent
- **THEN** it states the date the next digest is due and that a missing digest means the channel
  itself is down

#### Scenario: The shape stays light
- **WHEN** a message is rendered
- **THEN** it embeds no image, webfont or external stylesheet, and stays far inside the channel's
  clipping size

### Requirement: The prober's alerts are rendered by the fleet's own code

The prober SHALL hand each triggered alert to a loopback relay rather than to the channel directly,
and the relay SHALL render the same shape and post it onward. The relay MUST accept only a request
carrying the fleet's relay token and MUST NOT open a socket reachable from off-host.

#### Scenario: An alert is triggered
- **WHEN** an endpoint passes its failure threshold
- **THEN** the relay renders one message with the endpoint's name, its group, its URL and the
  failing assertion, and posts it to the channel

#### Scenario: A body the relay cannot parse
- **WHEN** the relay receives a body whose fields are missing or malformed
- **THEN** it still sends one message, quoting the raw body as the detail, rather than dropping it

#### Scenario: An unauthenticated request
- **WHEN** a request without the relay token arrives at the relay
- **THEN** it is refused and no message is sent

#### Scenario: No second dedupe
- **WHEN** the same failing endpoint is alerted twice inside one hour, and again six hours later
- **THEN** the channel receives two messages, because the prober's reminder interval decides the
  second and the relay only collapses a repeat inside the hour

#### Scenario: The relay cannot deliver
- **WHEN** the channel refuses the relay's request
- **THEN** the relay answers the prober with an error status so the failure is logged, and it
  buffers nothing

### Requirement: A push that carries a report is not an outage

A push endpoint's message SHALL distinguish a target that stopped reporting from a target
that answered. The pushed text SHALL carry a marker as its first token — `report:` when the
target answered with findings, `failed:` when its own run failed — and a push with no marker
SHALL mean the endpoint went silent. An alert carrying `report:` MUST NOT be announced as a
target that is not answering, and MUST NOT direct its reader to a shell.

#### Scenario: A target that stopped reporting

- **WHEN** a push endpoint passes its failure threshold with no marker in its text
- **THEN** the alarm says the target is not answering, and the first step it names is a
  shell on that target

#### Scenario: A target that answered with findings

- **WHEN** a push endpoint passes its failure threshold carrying `report:`
- **THEN** the alarm names the target and what it reported, and names no shell, because
  the target answered

#### Scenario: A target whose own run failed

- **WHEN** a push endpoint passes its failure threshold carrying `failed:`
- **THEN** the alarm says the target's run failed and keeps the shell as the first step

#### Scenario: A capture fails

- **WHEN** the pusher's scheduled capture records a failure
- **THEN** the pushed text is marked `failed:`, so the alarm names the capture rather
  than an unexplained silence from a target that is answering

#### Scenario: The marker is the first token

- **WHEN** a target's run writes a marker and a message
- **THEN** the marker is the first token of the pushed text, so the reader and the alarm
  agree on what kind of message arrived without a second field

### Requirement: The weekly digest reports the watched version pins

The weekly digest SHALL report, for every watched artefact, the pin declared in this
repository, the newest stable upstream release, and whether the pin is current, behind,
or unchecked. The comparison SHALL read the pin from the declaration that already owns it
— a stack's compose tag or an app's `surface.SECURITY` version — and MUST NOT keep a
second copy. A pre-release MUST NOT be reported as the latest release.

#### Scenario: Every pin is current

- **WHEN** each watched pin equals the newest stable release of its upstream project
- **THEN** the digest carries a paragraph naming how many pins are current and no table

#### Scenario: A pin is behind

- **WHEN** a watched pin is older than the newest stable release
- **THEN** the digest names the pin, the latest release and its release page, in a table

#### Scenario: The release feed cannot be read

- **WHEN** the fetch for a watched project fails, times out, or returns no stable release
- **THEN** that pin is reported as `unchecked` with the reason, and it MUST NOT be reported
  as current

#### Scenario: A project publishes no releases

- **WHEN** a watched artefact's declaration says it has no release feed, with a reason
- **THEN** the digest reports it as `unchecked` with that reason, once, and does not retry
  a feed it does not have

### Requirement: The pin report is informational

A pin that is behind or unchecked MUST NOT change the digest's severity, add an attention
row, or send a message of its own, because a newer release is a fact to read rather than a
fault. The weekly digest SHALL remain the positive delivery signal it already is.

#### Scenario: A pin is behind but nothing is broken

- **WHEN** the only finding is a watched pin behind its upstream release
- **THEN** the digest still reports itself healthy and carries no attention row

### Requirement: A route may declare the path its probes request

A route MAY declare `probe_path`, an absolute path on its host. Every probe of the route —
the prober's endpoint and the second sender's independent check — SHALL request
`https://<host><probe_path>`. The prober's endpoint SHALL keep the route's status assertion and
certificate-expiry condition; the second sender SHALL keep the route's status assertion. A route
with no `probe_path` SHALL be probed at `https://<host>` as before.

#### Scenario: The probes follow the declaration

- **WHEN** a route declares a probe path
- **THEN** the prober's endpoint and the second sender's check request `https://<host><path>`
  and assert the route's status, which is `== 200` when the route declares no other

#### Scenario: A route with no declared path

- **WHEN** a route declares no probe path
- **THEN** both request `https://<host>`, as they did before this field existed

#### Scenario: A protected root

- **WHEN** a route's root requires authentication and the route declares the upstream's
  unauthenticated health path
- **THEN** the probe answers 200 while the app and its container are up, a 502 or a refused
  connection fails the assertion while they are down, and no credential travels with the request

#### Scenario: The certificate is still watched

- **WHEN** a route declares a probe path
- **THEN** the prober's certificate-expiry condition is unchanged and still asserted for the
  hostname

### Requirement: A malformed probe path is refused

Inventory validation SHALL refuse a `probe_path` that is not an absolute path, or that carries
whitespace, a query or a fragment, rather than rendering a request nobody declared.

#### Scenario: A malformed path is refused

- **WHEN** a route's probe path is relative, or carries whitespace, a query or a fragment
- **THEN** inventory validation fails and no probe configuration is rendered
