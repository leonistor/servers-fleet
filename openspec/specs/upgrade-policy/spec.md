# upgrade-policy Specification

## Purpose
What every target is allowed to change about itself without an operator: which
package origin may upgrade unattended, what needrestart does to the services
that depends on, and how long a pending reboot may stay pending before it is a
failure rather than a warning. The policy is declared once, rendered per target,
and verified by reading it back — so "a packaged default nobody reviewed" cannot
be the fleet's security posture.

## Requirements

### Requirement: Unattended upgrades are configured by drop-ins

Every target SHALL install `unattended-upgrades` and `needrestart` and SHALL
configure them through files under `/etc/apt/apt.conf.d/` whose names sort after
the packaged drop-ins. The packaged files (`20auto-upgrades`,
`50unattended-upgrades`) and the provider's file (`99cloud-a`) MUST NOT be
edited. An inherited origin list SHALL be cleared with `#clear` and replaced
with an explicit list, so a package's default cannot widen what upgrades itself
without a diff.

#### Scenario: A fresh target
- **WHEN** a target has neither package installed, as `staging` does
- **THEN** the deploy installs both packages and writes the fleet drop-ins
- **AND** the packaged files are left byte-for-byte unchanged

#### Scenario: A target with a provider drop-in
- **WHEN** a target carries the provider's `99cloud-a` file
- **THEN** the fleet drop-in's values are effective for the keys it manages
- **AND** the provider's file is not modified
- **AND** a key the provider manages is not silently overridden

#### Scenario: Re-run on a converged host
- **WHEN** the deploy runs on a host already carrying the policy
- **THEN** it reports no change

### Requirement: A converged policy is verifiable without writing

The deploy SHALL read the effective apt configuration back with
`apt-config dump` and SHALL fail when a declared value is absent or different.
The verification MUST be read-only and MUST be usable as a test and as a plan
step.

#### Scenario: Policy is active
- **WHEN** the deploy finishes on a target
- **THEN** `apt-config dump` contains the declared periodic and
  unattended-upgrade values
- **AND** a second `--dry` plan reports no change

#### Scenario: Policy drifted
- **WHEN** an effective value differs from the declaration
- **THEN** the check fails, naming the key and both values

### Requirement: A one-off upgrade is canaried and gated

A full upgrade SHALL run on one target at a time, in risk order: the scratch
target first, then the internal targets, then the customer target only after a
plan and approval in words. Each step MUST record the kernel, uptime,
`reboot-required` and pending-upgrade state before and after. A target that
fails MUST stop the sequence rather than be skipped silently.

#### Scenario: The canary fails
- **WHEN** the scratch target's full upgrade fails
- **THEN** no internal or customer target is upgraded in that run
- **AND** the failure is reported with the command's output and exit status

#### Scenario: The customer step
- **WHEN** the customer target is next
- **THEN** a plan names every operation and the irreversible step
- **AND** execution waits for explicit approval, separately from the reboot

### Requirement: A reboot is verified against the target's own signals

A reboot SHALL be recorded as an operator-launched task and MUST NOT be called
complete until each declared signal returns: a boot time after the record, every
declared unit active, the public route answering, `observe.py`/`drift.py`
reporting no new finding, a fresh monitor push for that target, and the next
scheduled backup succeeding.

#### Scenario: The customer box reboots
- **WHEN** the customer target is rebooted
- **THEN** the verification above is run in order and recorded
- **AND** a missing signal is treated as an incident, not as noise

#### Scenario: The prober reboots
- **WHEN** `dev` is rebooted
- **THEN** the watchdog on `apps` covers the monitoring gap
- **AND** its recovery is silent

### Requirement: The customer reboot waits for the absence proof

The customer reboot MUST NOT start until the M6 absence path has fired once,
because that heartbeat is the only signal that distinguishes a reboot that broke
reporting from a quiet target.

#### Scenario: The absence path is not proven
- **WHEN** M6 task 6.2 has not been confirmed
- **THEN** no customer reboot is attempted

### Requirement: Automatic upgrades come from the release archive and the security suite

The automatic policy SHALL upgrade from exactly two declared origins: the release archive,
`origin=Debian,codename=${distro_codename},label=Debian`, and the security suite,
`origin=Debian,codename=${distro_codename}-security,label=Debian-Security`. Both SHALL be
written explicitly after `#clear`, so an inherited list can never add a third. The policy
MUST NOT reboot the host.

#### Scenario: A security update lands

- **WHEN** the unattended timer finds an upgrade from the security suite
- **THEN** it applies it
- **AND** it does not reboot or power off the target

#### Scenario: A point release lands

- **WHEN** the unattended timer finds an upgrade from the release archive, as glibc and grub
  are published there
- **THEN** it applies it rather than leaving it for a hand-run upgrade, because a fixed
  version in the release archive is a finding the watch reports as actionable

#### Scenario: An origin nobody declared attempts an upgrade

- **WHEN** an upgrade is available only from an origin outside the declared list, such as a
  vendor's own repository
- **THEN** the policy leaves it for a deliberate upgrade

### Requirement: A kernel that arrives automatically is a pending reboot

A point release may bring a kernel, so the policy SHALL keep `Automatic-Reboot` false and SHALL
NOT remove packages: the upgrade leaves a pending reboot that the observation and the watch
report, and the reboot stays a planned operator step with its own approval.

#### Scenario: A kernel arrives with a point release

- **WHEN** an automatic upgrade installs a new kernel image
- **THEN** the target records a pending reboot and keeps running the old kernel
- **AND** nothing reboots it until an operator runs `deploy/reboot.py` for that target

### Requirement: A patched library is restarted by the declared policy

`needrestart` SHALL be configured to a declared restart policy rather than its interactive
default, so a library upgrade on a headless target cannot wait for an answer nobody sees. The
deploy itself MUST NOT restart a supervised unit; a restart caused by a package upgrade is the
needrestart policy's decision, and the runbook states it.

#### Scenario: A library needs a service restart

- **WHEN** an upgraded library leaves a running service on the old image
- **THEN** the configured needrestart policy decides what happens, and that decision is
  recorded in the runbook
