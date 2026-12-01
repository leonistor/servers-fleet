# config-history Specification

## Purpose
`/etc` is configuration a rebuild must get back. This capability makes that config
history real: etckeeper tracks `/etc` in git on every target, the daily autocommit
is active, the claim is only made once a commit has been verified, and the state is
observable so a target that silently stops recording is found by drift rather than
discovered during a rebuild.

## Requirements

### Requirement: Configuration history is installed and verified per target

etckeeper SHALL be installed on every target, the `/etc` git repository SHALL be
initialised, and the claim that config is tracked SHALL only be made once a commit
has been verified on that target.

#### Scenario: A target without etckeeper
- **WHEN** a target is added to the fleet
- **THEN** the deploy installs etckeeper and initialises `/etc/.git` there before
  the target counts as having config history

#### Scenario: Verification
- **WHEN** the deploy finishes
- **THEN** `etckeeper vcs log -1` returns a commit, and a deploy that produces no
  commit fails rather than reporting success

### Requirement: The daily autocommit is active

The daily autocommit SHALL be enabled by whatever mechanism the install provides
— the `etckeeper.timer` unit where it exists, and the packaged `cron.daily` hook —
so `/etc` changes are recorded whether or not an operator commits by hand.

#### Scenario: A target sleeps through the window
- **WHEN** a target is suspended across the autocommit time
- **THEN** the autocommit runs on wake rather than being skipped

### Requirement: Configuration history is observable

Whether etckeeper is installed, whether the repository is initialised, and when
the last commit happened SHALL be recorded in the read-only observation, so a target
whose history stopped is a drift finding, not a surprise during a rebuild.

#### Scenario: History stopped
- **WHEN** a target's `/etc` last commit is older than the freshness window
- **THEN** the observation reports it
