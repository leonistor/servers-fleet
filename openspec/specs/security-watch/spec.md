# security-watch Specification

## Purpose
What the fleet's targets are running that somebody already knows how to attack, and
whether the path that fixes them still works. A weekly report-only runner reads the
installed package set against the Debian security tracker, reads the update service's
own record, and checks each declared stack's pinned version against its advisory feed.
It records one status document and pushes only what a person could act on through the
channel the fleet already has — because an alarm nobody can act on stops being read.
It never fixes anything: the fix paths are unattended upgrades and reviewed changes.
A target with no pusher carries no watch, and says so in `surface.NO_PUSHER` rather
than reading clean.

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

### Requirement: A kernel build package is reported and never actionable

A finding on a kernel build input — `linux-headers-*` or `linux-kbuild-*` — SHALL be
reported and counted, and MUST NOT be counted as actionable: the package carries no
running code, and its fixed version is a different kernel the fleet installs under a new
package name. `linux-libc-dev` is the running kernel's signal and stays actionable.

#### Scenario: A leftover header set

- **WHEN** a target carries a kernel header package older than the installed kernel and a
  newer kernel supersedes it
- **THEN** its findings appear in the record and in `fixed`, are counted as
  `build_inputs`, and do not raise `actionable`
- **AND** the heartbeat is not pushed as a failure for them

#### Scenario: The running kernel falls behind a fix

- **WHEN** `linux-libc-dev` names a kernel version with a fixed version in the archive
- **THEN** that finding is actionable, because the fleet can install it and the kernel it
  describes is the one that runs

### Requirement: A target without the kernel signal reports its absence

When the package source is available and `linux-libc-dev` is not installed, the watch
SHALL record a source finding naming the gap, so a target that cannot see kernel
vulnerabilities is never indistinguishable from one that has none.

#### Scenario: The kernel signal is missing

- **WHEN** a target has `debsecan` and no `linux-libc-dev`
- **THEN** the record carries a source finding that the running kernel was not checked
- **AND** that finding is not counted as actionable

#### Scenario: The kernel signal is present

- **WHEN** `linux-libc-dev` is installed
- **THEN** no such finding is recorded and the kernel's vulnerabilities are reported with
  the rest

### Requirement: The digest is pushed as a report, not as a heartbeat

The watch SHALL mark the digest it pushes as a report, and SHALL mark a failure of its own
run as a failure, so that neither is read as a target that stopped reporting. The marker
SHALL lead the pushed text — `report:` for a digest, `failed:` for the run's own error —
and the text after it SHALL keep the counts a reader acts on.

#### Scenario: A week with findings to act on

- **WHEN** the watch finds findings whose fixed versions are not in the archive, or an
  advisory applies to a declared stack
- **THEN** it pushes `report:` with the counts, and the alarm names the target and its
  findings rather than its absence

#### Scenario: A clean week

- **WHEN** the watch finds nothing actionable
- **THEN** it pushes success with no failure text, and no alarm is sent

#### Scenario: The watch's own run fails

- **WHEN** a source the watch was configured to read cannot be read
- **THEN** it pushes `failed:` with the error, and the alarm says the run failed rather
  than that the target is absent

### Requirement: Declared image refs are scanned weekly and report-only

The watch SHALL scan, once a week on each declared target, the container image refs
that target runs — every service of each non-dormant stack on the target plus each
`docker`-verified app pin, read from the declaration that already pins them by tag.
The scan MUST NOT install, upgrade, restart, or otherwise change anything on the
target, and MUST NOT bind a socket or require inbound connectivity.

#### Scenario: A scanned image has a fix available

- **WHEN** the scan finds a HIGH or CRITICAL vulnerability with a fixed version
- **THEN** the finding names the image ref, the package, the vulnerability, the fixed
  version and the severity

#### Scenario: A finding has no fix

- **WHEN** a found vulnerability has no fixed version
- **THEN** it is reported as needs-review and is not presented as actionable

#### Scenario: The scan cannot run or read its database

- **WHEN** the runner, the ref list, or the vulnerability database cannot be read
- **THEN** the run is recorded as failed, the previous success is kept, and the failure
  is pushed so it cannot be mistaken for a clean scan

### Requirement: Scan inputs and digests are declaration-derived

A duplicate ref SHALL be scanned once. The runner SHALL resolve each tag through the
registry and record the digest it resolved, so a future digest-pinning pass is
reviewable.

#### Scenario: A verify image duplicates its stack's ref

- **WHEN** a `docker`-verified app pin names the same ref as its stack's service
- **THEN** the scope lists the ref once and the scan runs it once

#### Scenario: A tag resolves at scan time

- **WHEN** a scan completes for a tag-pinned ref
- **THEN** the status records the digest the registry resolved for that ref

### Requirement: The image scan records a status with the same staleness contract

The scan SHALL record, per target, the last attempt, the last success, the result, the
database build date, and counts by severity with the findings. Drift SHALL report a record
that exists and is failed, records no success, or is older than the declared limit. A
target with no record at all SHALL be left to the heartbeat, so a staged rollout is not
reported as drift before the scan is installed.

#### Scenario: Database is older than the scan window

- **WHEN** the scope names images and the vulnerability database build date predates
  the last refresh step
- **THEN** the status says so, and a scan that ran against it is recorded as failed

#### Scenario: The scope names no images

- **WHEN** a target runs no declared images
- **THEN** the run succeeds without refreshing the database or scanning anything,
  and the status records the database as not needed

#### Scenario: The scan is not installed yet

- **WHEN** a target has no imagewatch record
- **THEN** drift reports nothing for it, and the absent heartbeat is what surfaces the gap

### Requirement: Scan inputs come from the declaration, never hand-typed

The refs a target scans SHALL be rendered from the declaration into the scan scope; a
hand-typed image ref MUST NOT be accepted. The vulnerability database SHALL be refreshed
by the declared refresh step and treated as a rebuildable cache: it MUST NOT be captured,
backed up, or relied on across a rebuild except by re-downloading.

#### Scenario: A new stack is deployed

- **WHEN** a stack with pinned service images lands on a target
- **THEN** the next scope render includes each service ref by tag, and the scan records
  the digest the registry resolved for it

#### Scenario: A target is rebuilt

- **WHEN** a target is rebuilt from this repository
- **THEN** the scan scope and the database return by render and re-download, with nothing
  restored from a capture
