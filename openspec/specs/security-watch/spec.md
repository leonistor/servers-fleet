# security-watch Specification

## Purpose
What four Debian targets are running that somebody already knows how to attack, and
whether the path that fixes them still works. A weekly report-only runner reads the
installed package set against the Debian security tracker, reads the update service's
own record, and checks each declared stack's pinned version against its advisory feed.
It records one status document and pushes only what a person could act on through the
channel the fleet already has — because an alarm nobody can act on stops being read.
It never fixes anything: the fix paths are unattended upgrades and reviewed changes.

## Requirements

### Requirement: The watch runs weekly on every declared target and opens no listener

Each declared target SHALL run the watch once a week from a scope rendered from the
declaration, under a timer that survives a missed window (`Persistent=true`). The
watch MUST NOT bind a socket, MUST NOT add a route, and MUST NOT require inbound
connectivity; it reads local state and posts outward only.

#### Scenario: The watch runs on a target

- **WHEN** the weekly timer fires on a target
- **THEN** the watch reads that target's package and service state and reports
  outward, and the target's listening set is unchanged

#### Scenario: A window is missed

- **WHEN** a target was suspended or down when the timer should have fired
- **THEN** the run happens after it comes back rather than being skipped

### Requirement: Installed packages with known vulnerabilities are reported, fixed and unfixed separately

The watch SHALL report every installed package with a known vulnerability in the
running release, SHALL distinguish vulnerabilities with a fix available from those
without, and SHALL carry the tracker's urgency so the operator can order the work.
A report that only counts vulnerabilities, without naming the packages, SHALL NOT be
produced.

#### Scenario: A fixed vulnerability is installed

- **WHEN** an installed package is affected and a fixed version exists in the release
- **THEN** the finding names the package, the vulnerability, the fixed version and the
  urgency

#### Scenario: Only unfixed vulnerabilities exist

- **WHEN** every vulnerability affecting an installed package has no fix yet
- **THEN** it is reported as unfixed and is not presented as actionable

### Requirement: The health of the platform's own update path is reported

The watch SHALL report whether the automatic security-update service is working:
pending security upgrades, errors and kept-back packages from its log, whether a
service is still running an outdated library, and whether a reboot is pending. A
pending reboot SHALL be reported as a signal, never as a pass, because on this
platform only the kernel hook records it.

#### Scenario: The update service is failing

- **WHEN** the update service's log shows an error or kept-back security packages
- **THEN** the status records it and the digest names it

#### Scenario: A library upgrade needs a restart

- **WHEN** a service is still running against an outdated library
- **THEN** the finding names the service

### Requirement: Declared stacks are checked against a machine-readable advisory feed

For every deployment the declaration marks as watched, the watch SHALL query that
feed for the declared version and report the advisories that apply, with identifiers,
severity, affected range and patched version. Where a range cannot be evaluated, the
advisory SHALL be reported as needing review; the watch MUST NOT report a deployment
as unaffected on the strength of a comparison it could not perform.

#### Scenario: An advisory covers the declared version

- **WHEN** a published advisory's affected range includes the declared version
- **THEN** the finding names the advisory, its severity and the patched version

#### Scenario: The range cannot be parsed

- **WHEN** an advisory's affected range is not in a form the watch can evaluate
- **THEN** it is reported as needing review, alongside the declared version

#### Scenario: A CVE exists only outside the repository feed

- **WHEN** a vulnerability for a watched stack is published in a national database but
  not in the repository's advisory feed
- **THEN** the watch still surfaces it, marked as needing review

### Requirement: The watch records a status and its absence is a finding elsewhere

The watch SHALL record, per target, the last attempt, the last success, the result,
counts by severity and the findings. A failed run SHALL keep the previous success and
record the failure, so a broken watch is never mistaken for a clean one. Drift SHALL
report a record that exists and is failed, records no success, or is older than the
declared limit. A target with no record at all SHALL be left to the heartbeat, so a
staged rollout is not reported as drift before the watch is installed.

#### Scenario: A run fails

- **WHEN** a source the watch was configured to read cannot be read
- **THEN** the run is recorded as failed, the previous success is kept, and drift
  reports the target

#### Scenario: No run for longer than the limit

- **WHEN** the last success is older than the declared limit
- **THEN** drift reports the record as stale, and the target's heartbeat is absent

#### Scenario: The watch is not installed yet

- **WHEN** a target has no security record
- **THEN** drift reports nothing for it, and the absent heartbeat is what surfaces
  the gap

### Requirement: The watch changes nothing

The watch MUST NOT install, upgrade, remove or restart anything, and MUST NOT modify
the declaration. A vulnerability it finds is a report; the fix is the platform's
automatic security updates or a reviewed change.

#### Scenario: A vulnerability is found

- **WHEN** the watch finds a vulnerable package or a stack advisory
- **THEN** it reports it and makes no change to the target

### Requirement: Uncovered surfaces are stated, not implied

The status SHALL state what the watch does not cover. Container image layers SHALL be
reported as not watched, and a deployment with no declared feed SHALL be reported as
`none` rather than as clean.

#### Scenario: A deployment has no feed

- **WHEN** a deployment is declared without a watch entry
- **THEN** the status names it as `none`, and no advisory check is implied for it
