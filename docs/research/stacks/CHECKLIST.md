# Checklist

How a stack candidate is evaluated, and what a dossier must contain. Written
2026-11-11; the first dossiers in this folder are its proof. Nothing here
installs anything — an evaluation produces a record, and installing is a
separate decision and a separate change.

## 0. Read this first — six states, one artefact each

A stack's state is a fact about the repository, not a word in a conversation. Each state
names the artefact that proves it, and a stack that cannot be placed is in limbo — the state
that let a runbook say "no application captures" for a day while a capture was declared.

| State | Means | The artefact that proves it |
|---|---|---|
| **candidate** | named, not examined | a line in `docs/briefs/stacks-candidates.md` |
| **evaluated** | gates answered, criteria scored | `docs/research/stacks/<slug>.md` with a dated verdict |
| **picked** | the operator chose it | a numbered decision in `docs/BRIEF.md` |
| **installed** | running and declared | `stacks/<slug>/compose.yaml`, a `LAN_SERVICES` permit or `ROUTES` entry, and any capture |
| **operated** | someone else could run it | `docs/runbooks/<slug>.md` and its update policy |
| **retired** | gone, with a copy kept | `deploy/retire.py` run, the pre-retirement archive, the permit or route removed |

Two of the gaps are where stacks rot: `installed` without `operated` is a stack nobody can
upgrade safely (`oldzen` today), and `evaluated` without `picked` is a dossier that ages.
The lifecycle lives in one place, `docs/runbooks/stacks.md`.

### Audience decides the host, and the host decides the bar

Every stack serves one audience (BRIEF D43). **Personal** stacks — notes, books, whatever
replaces them — live on `home.example` and may run unauthenticated on the LAN (D41).
**Third-party** stacks, for customers, partners or friends, go on `dev.example.com`, or on
`apps` when the stack is thin, and owe what D41 waived: authentication, TLS, a route in
`surface.ROUTES`, and a stated answer to who may create an account. A dossier's
`## Deploy` names the audience, because it selects the budget and the gate evidence.

## 1. Gates — binary, first, cheap

A candidate that fails any gate is rejected without the rest of the work. Record
the gate it failed; that is a finished dossier.

| # | Gate | What fails it |
|---|---|---|
| G1 | **Licence** | Not OSI-approved, or an open-core split that withholds a feature the fleet would need |
| G2 | **Architecture** | No amd64 artefact (binary, image or package) — every target is x86_64 |
| G3 | **Capturable state** | Its state cannot be captured as `sqlite`, `files`, `quiesced` or `archive` without a manual step the backup runner cannot perform |
| G4 | **Exposure** | It needs a public bind, a second public listener, or cannot sit behind the proxy on loopback |
| G5 | **Single-operator upgrade** | The documented upgrade path requires reading release notes across several majors, or has no migration story; D5 has no rollback ceremony |
| G6 | **Export** | The primary data cannot leave in a documented format |
| G7 | **Watchable** | No documented private report channel, or advisories are never published in a repository, OSV or distro feed. An advisory that never reaches a feed cannot reach the fleet, and no later monitoring repairs that |
| G8 | **Fits the target's budget** | Its measured idle footprint exceeds the budget for the host its audience implies (§2a). A candidate that cannot run where it would have to is rejected before a trial is spent on it |

## 2. Criteria — scored only after the gates

Same weights the git-server comparison used (`../git-server/findings.md`), so two
dossiers can be read side by side.

| Criterion | Weight | What decides it |
|---|---|---|
| Recovery simplicity | high | restore steps and time; a database dump or a file copy |
| Backup consistency | high | can the live state be captured safely; does it need a stop |
| Upgrade safety | high | what a version jump costs, and whether a failed upgrade is a restore |
| No new maintenance surface | high | releases per year, bus factor, migrations |
| Smallest attack surface | high | listeners, auth surface, dependency count |
| Monitoring integration | medium | health endpoint for the pusher, or what must be asserted instead |
| Footprint | medium | idle RAM, disk, image size against the target's budget (D16); measured per §2a |
| Fit for the job | medium | whether it does what the item says, in the operator's actual use |
| Auth and sharing | medium | single-user vs multi-user, and how auth is enforced |
| Advisory response | medium | how fast a published advisory was patched, and whether CVEs reach the feed or only NVD |

Gates are minimums; criteria say how well a minimum is cleared. A candidate that
needs a service stop to back up passes G3 and still scores poorly on backup
consistency — that is the difference, not a contradiction.

### 2a. Footprint is measured, against a stated budget

"Footprint" above is a score; the measurement is what decides G8. Desk work can size the
image and count dependencies; everything else is a trial fact.

| What | How | When |
|---|---|---|
| image size | `docker image inspect` | desk |
| idle RAM | `docker stats --no-stream` after ten idle minutes, container plus its sidecars | trial |
| peak RAM | the same, worst of twenty samples during a normal workload | trial |
| disk at rest | `du -sh` of the bind mounts | trial |
| disk per unit of work | after N documents or N records, stating N | trial |
| first-run time | start to first successful query | trial |

| Host | Audience | RAM for stacks | Disk for stacks | What the fraction leaves for everything else |
|---|---|---|---|---|
| `home.example` | personal | 8 GB of 31 GB | 60 GB of 225 GB | the kernel, Docker, a second stack, and shelf growth of ~0.7 GB each |
| `dev.example.com` | third-party | 2 GB of 4 GB | 20 GB of 80 GB | the prober, the proxy, and one stack at a time |
| `apps` | third-party, thin only | 1 GB of 7 GB | 10 GB of 75 GB | the customer's neighbours; the 1 GB ceiling is the judgement, not the host |

The ceilings are a judgement, not a measurement of the host; they are here so "fits" has an
answer. A stack whose trial exceeds its row is a `reject` on G8, not a low score.

**Exception, 2026-12-08 (D59):** `home`'s stack budget was **16 GB** for the Onyx trial,
because the owner raised it to 12–16 GB. The trial was stopped on 2026-12-08 (D60); the
standing 8 GB row applies to the LibreChat trial, and the exception lapses when the Onyx
trial is removed.

## 3. Evidence

Every fact carries either `[verified: how]` — read in the repository at a named
tag, read in official docs at a named version, or observed by running it — or
`[reported: url]` for secondary claims. An unmarked number is not evidence.
Where something cannot be established, write **not established**; the open
questions list is where it goes, not a guess.

### Secondary sources, and the one to look in first

`selfh.st` is where a self-hosted candidate is looked up before anything else: `https://selfh.st/apps/<slug>`
for the page, and `https://r2.selfh.st/directory/software.json` for one record per app — licence,
language, tags, SSO status, repository. Cite it as `[reported: selfh.st/apps/<slug>, <date>]`.

Read its shape before quoting it. `alternatives` in that file is **not** a list of competing
self-hosted stacks: it holds keys into a separate `alternatives` dictionary of *proprietary*
counterparts (`45` = Evernote, `198` = Miro), so it answers "what does this replace". The
self-hosted field is the `tags` list — every app sharing a tag is a sibling. Both are useful and
they are different questions, which is why a dossier's `## Alternatives` answers both. The file
is machine-generated and uniform across ~1,300 apps, so it is safe to cite with a fetch date; its
`repository` field can still disagree with upstream naming, so check a repo before quoting one.

**It cannot pass a gate.** It is discovery and alternatives; a gate still needs the
repository at a named tag or the official docs at a named version. An app it does not list is
not thereby unknown — write "not listed on selfh.st; the directory's nearest siblings are X
and Y" rather than leaving the section empty.

Code quality is reviewed by reading, not by auditing: at the pinned tag, the
dependency list, the presence of tests and CI, the auth path, the migration
system, and any open advisory. Timebox it — one hour, not a week.

## 4. Trial

Desk work answers the gates. A `trial` verdict buys measured facts, and it runs in
the disposable lanes only: `staging.example` (scratch) or a `vm-*` guest (D23). Never on
a declared target before the pick.

**One exception, and it is narrow.** When the thing being measured is a *per-host*
budget (G8), a trial MAY run on the target the stack would occupy — because a
footprint measured on another target is a claim about a target the stack will never
run on. `staging` and `home` differ in exactly the dimensions under test. The
exception holds only if the trial **declares nothing**: no listener permit, no route,
no capture, no env-file declaration, so abandoning it leaves a stopped container and
a directory rather than declarations `drift.py` will not report. The disposable lane
stays the rule for anything that must be declared to be tested, and for anything that
could damage data the fleet cannot rebuild.

A trial records, at minimum: idle RAM and disk after start, the restore time from
the repository's own capture, and one upgrade from the previous release.

## 5. Dossier

One file per candidate product, `docs/research/stacks/<slug>.md`, with exactly
these headings:

```
## Verdict
## What it is
## Gates
## Fit
## Deploy
## Update
## Backup and restore
## Declaration sketch
## Operability
## Security
## Risks
## Alternatives
## Open questions
## Sources
```

- **Verdict** — `adopt`, `trial`, `defer` or `reject`, the date, one line why, and the
  state from §0 with its audience (`adopt · picked (D28) · personal`). A verdict without a
  state is a research opinion that has not been placed.
- **Alternatives** — two lists and then a sentence. What the directory says the app
  **replaces** (proprietary counterparts), and what shares its **tags** (the self-hosted field),
  each named; then one line on why the nearest siblings were not picked, or "not evaluated,
  because the item named one product". An app `selfh.st` does not list says so plainly and names
  its nearest siblings by tag — "did you consider the obvious one" is the question this section
  exists to answer.
  A verdict is a research statement; the pick is the operator's, recorded as a
  BRIEF decision, and the install is an OpenSpec change.
- **Gates** — the six rows, each pass or fail with the evidence.
- **Deploy** — artefact, runtime and database, idle footprint, ports, env files,
  release channel and pinning, and which target D16 routes it to, with whether
  D20 permits docker there.
- **Update** — how an upgrade runs, what a minor jump costs, and what a failed
  upgrade would restore.
- **Backup and restore** — the state paths, the capture kind it can honestly
  claim, whether a stop is needed, and the restore procedure with a time.
- **Declaration sketch** — the `DEPLOYMENTS`, `ROUTES`, `DATA` and `BACKUP` entries
  it would add to `surface.py`, written out. If the sketch cannot be made to pass
  `--validate` on paper, the candidate does not fit.
- **Operability** — health endpoint or what the pusher must assert instead, log
  volume, secrets by path and mode, and what `drift.py` would report.
- **Security** — published advisories with ids, severity, affected range and patched
  version; the private report channel; default credentials and first-run bootstrap;
  image provenance and signing; outbound network by default; direct dependency
  count. A product with no channel and no feed fails G7.

## 6. When the item names no product

A list entry that is an intention rather than a product gets one selection memo,
`docs/research/stacks/<item>-selection.md`:

```
## Verdict
## Shortlist
## Gates
## Recommendation
## Open questions
## Sources
```

Gates run on the shortlist at desk level; the surviving one or two get a full
dossier, and the memo names which to trial. If every candidate survives, the gates
are not doing the work — score with the criteria instead of adding more options; a
shortlist that keeps growing means the item is wrong, not the shortlist.

## 7. Where the results live

- `docs/briefs/stacks-candidates.md` — the operator's list: what he wants, with a
  `Dossier` column pointing here.
- `docs/research/stacks/` — this folder: what the evidence says, one file per item.
- `docs/BRIEF.md` — the pick, as a numbered decision, once he makes it.
- `openspec/changes/` — the install, authored after the pick.
- `docs/runbooks/stacks.md` — the lifecycle: what each state means, what an upgrade and a
  retirement cost, and the standing count of stacks that would need a shared Postgres.

## 8. Effort

| Work | Budget |
|---|---|
| Desk evaluation of one candidate | 45–60 min |
| Item selection memo (3–4 candidates) | 2–3 h |
| Trial in `staging` or a `vm-*` guest | 1–2 h |
| Dossier of a trialled candidate | +1 h |
| `## Alternatives` from `selfh.st` | 10–15 min |
