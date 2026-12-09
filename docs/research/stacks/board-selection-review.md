# Board — review of the selection

Status: **complete, 2026-12-04.** An independent pass over `board-selection.md`: what holds
under checking, what is wrong or stale, what the memo did not examine, and the question it
does not name. Read beside the memo, not instead of it. Nothing here installs anything.

## Verdict

The memo's central insight holds and is the part worth keeping: **requirement 2 is not a
board feature.** No candidate sees a working tree it does not host, so a read-only reporter
on this Mac is needed under every option, and it is the one piece that should be built
before any trial is booked.

Three things in the memo do not hold:

1. **G8 is judged against a host total, not the stack allowance.** The memo measures Kaneo's
   2 GB floor against "7 GB", a figure the budget table gives to the *other* host; the host
   the brief routes the board to allows **1 GB** for a stack, and the table it relies on has
   the two targets' resources swapped.
2. **Forgejo is stale, and its board cannot be driven by the reporter.** 17.0.2 is current,
   not 15.0.11, and Forgejo's kanban has no REST API in 17.
3. **One architecture is missing** — GitHub as the system of record with the board as a
   view — and the candidate that implements it is misdescribed, which is why it was waved
   away in one clause.

None of that overturns "Kaneo suggested". It changes the host and the trial's one
measurement, and adds a decision that has to be made before the pick rather than after it.

## What holds under checking

Read on 2026-12-04. Repository facts from `gh api repos/<owner>/<repo>`; product facts
from the vendor docs at the pages named in §Sources.

| Claim in the memo | Result |
|---|---|
| Kaneo MIT, v2.50.0 (2026-11-19), 10.0k stars | **holds** — 9,966 stars, MIT, v2.50.0 |
| Kaneo compose binds `127.0.0.1:5173`, has `/api/health`, pins `KANEO_IMAGE_TAG`, migrates on start, documents an upgrade and a PG 16→18 move | **holds** — all of them in the install and operations pages |
| Kaneo syncs issues, comments and PRs with GitHub, plus Gitea and GitLab | **holds** — GitHub App integration, Gitea and GitLab integrations, and a "public project board" API |
| Kaneo public boards are read-only pages needing no account | **holds** — project visibility plus public board/description/task read endpoints |
| Kaneo has MCP, a REST API and a per-project JSON export | **holds** — plus a CLI, and imports from Linear, Jira, Trello, Plane, Planka |
| Kaneo has `SECURITY.md` with private reporting | **holds** — and advisories are published (e.g. `GHSA-xjgp-9pvw-qww9`, high, 2026-11-02) |
| Kaneo backup needs the app stopped | **holds, and it matters** — the backup page says `docker compose stop kaneo` for a consistent dump |
| Vikunja AGPL-3.0, v2.8.0, 6.3k stars | **holds** — 6,257 stars; `SECURITY.md` and three advisories on 2026-11-05 |
| Kanboard is in maintenance mode with private reporting disabled | **holds** — `SECURITY.md` says both, in those words |
| Kanboard still publishes advisories | **new** — three high advisories in February and March 2026, so it is the *channel* that is gone, not the feed |
| Planka is non-OSI | **holds** — "PLANKA Community License 1.1" (May 2025) |
| Fizzy is non-OSI | **holds** — the O'Saasy License |
| Plane AGPL v1.5.1; OpenProject 18k GPL; Kan has no tagged release; Huly is multi-service | **holds** — Huly is EPL-2.0, last release 2026-07-05 |
| Barnacles MIT, v0.14, five stars; kanzo 0.4.3 installed | **holds** — v0.14.0, 2026-09-16; `kanzo 0.4.3` |
| Local scan: 14 repositories, 6 without upstream, 4 without a remote, 0 ahead | **reproduces** — the memo's four dirty is a count from 06:51; `servers` is dirty today only because of this review's own edit |
| `gh` is authenticated as `leonistor` | **holds** |

## Correction 1 — G8, and the table it rests on

`CHECKLIST.md` §2a gives the two public hosts' resources as `dev.example.com` = 2 GB of
7 GB and `apps` = 1 GB of 4 GB. `surface.py` declares the opposite totals: **dev is 4 GB
and apps is 7 GB** (and 80 GB vs 75 GB of disk), each with the same ceilings. The two
rows have swapped their hosts. The memo's "2 GB min against 7 GB" quotes a host total — the
one from the swapped row — which is why it reads as a comfortable pass.

With the declared figures the judgement is different. The brief sends this stack to
`apps.example.com` because it brings its own database (D16 — `DATABASE_TARGET`), and the
third-party allowance there is **1 GB**. Kaneo's own installation page says "plan for at
least 2 GB of memory and 10 GB of free disk as a starting point". So at desk level Kaneo is
**not** a pass: it is twice the allowance on the host D16 points a database-bearing project
at, and `dev` refuses a new project database (`NO_NEW_DATABASE_TARGETS`).

That is not a rejection. The 2 GB is a planning figure, not a measured idle, and G8 is
decided by measurement (`CHECKLIST` §2a) — which is exactly the number the memo leaves
unmeasured. It is a **conditional** pass, and the condition is a trial that reads
`docker stats` after ten idle minutes on `apps`. The §4 exception exists for this shape.

## Correction 2 — Forgejo 17, and a board with no API

Forgejo's current release is **17.0.2 (2026-11-18)**; 15.0.12 is the LTS patch, not
15.0.11. That is a status cell dated "2026-12-04" quoting an LTS from a November dossier.

The substantive half: **Forgejo has project boards in the UI and no REST API for them.**
An independent test against 17.0.2 on 2026-12-02 got a 404 from
`/repos/{owner}/{repo}/projects`, and the API implementation is still an open series of
pull requests. The memo's Forgejo row says the reporter can drive the board "without a
browser"; on Forgejo it cannot place a card. Issues are fully scriptable; cards are not.

The sibling is where this changes: **Gitea 28.4.0 documents repository, organisation and
user project APIs** — list, create, columns, card placement — and Gitea has native pull and
push mirrors to GitHub, one binary, SQLite. The memo's alternatives list does not name Gitea
at all; it treats Forgejo as the only forge and quietly carries the GPL. Gitea is MIT, and
its board is scriptable while Forgejo's is not. The cost is its security cadence: three
high advisories on 2026-11-15, including an authenticated RCE and a password-hash leak.

## Correction 3 — aeman is not "a board whose storage is a git repository"

It is `aenix-io/aeman`, Apache-2.0, 38 stars, v0.55.9: one Go binary with **no database of
its own**, a board over **GitHub Projects v2**, with a REST API, an MCP server and live
WebSocket updates. Its storage is GitHub, not git refs. The memo's description is wrong,
and the wrong description is why the alternative is dismissed in one clause.

Being wrong about it removes the one candidate that says: the board does not have to own
the work. That is not a small omission — see the next section.

## The question the memo does not ask: who owns the work

There are two architectures, not one, and the memo only evaluates the first.

**(a) The board owns the work and syncs with GitHub.** Kaneo is the only shortlist member
that does this. Cost: a database, a capture that stops the app, a fast-moving product, and a
sync *policy* that is still open (the memo's question 2).

**(b) GitHub owns the work and the board is a view.** Nothing in the shortlist does this.
aeman does it (too young: 38 stars, pre-1.0, dependent on a GitHub App), tiko does it and is
already a **trial**, and GitHub Projects itself does it — free, needing no host, no capture,
no upgrade. Under (b), requirement 3 is GitHub's permission model (per-repo collaborators,
teams, private repos), requirement 2 shrinks to the Mac reporter plus linked PRs and
commits, and the only thing the VPS adds is requirement 1.

The owner's stated end state — "ultimately all active projects should have a private or
public GitHub repo" — is (b)'s premise. The memo never weighs it, so it compares (a) only
against (a) and the choice looks like a product comparison when it is an architecture
choice.

## Candidates the memo did not examine

| Candidate | Licence / shape | Why it matters | Desk verdict |
|---|---|---|---|
| **OneDev 17.2.7** | MIT, Java, one container, 1 core/1 GB (personal) to 2 GB (team), embedded HSQLDB, 15.4k stars | code, issues, **kanban with automation**, **service desk** (a customer emails in and gets an issue without an account), confidential issues, per-project roles, CLI and agent skills | G1–G5 pass at desk; **G6 not established**; **G7 fails as written** (no `SECURITY.md`, no documented private channel — the feed is healthy); G8 conditional |
| **Gitea 28.4.0** | MIT, Go, one binary, SQLite, 59.4k stars | repos + issues + a **scriptable** kanban + native GitHub mirrors + per-repo collaborators in one small process | G1–G7 pass; G8 pass; security cadence is the cost |
| **Taiga** | MPL-2.0 | the obvious "agile issues board" nobody named | last push on its GitHub mirror **2023-12-13** — dormant; out on maintenance |
| **Focalboard** | MIT-compiled / AGPL-source, dual | 26.5k stars, the best-known Trello alternative | last release **v8.0.0, 2024-06** — stalled |
| **Wekan 13.43** | MIT, Meteor, **FerretDB + SQLite by default** (no database server) | 21.2k stars, active, real per-board permissions and swimlanes; a genuine Trello clone | G1–G3 pass at desk on the SQLite file; no git and no GitHub story, so it adds nothing the shortlist lacks; G6/G7 not checked. Recorded because the MongoDB store a reader would assume is no longer the default |
| **git-bug** | GPL-3.0, 10.9k | issues live in git refs, so the tracker travels with the repo before any push — the only tool that touches requirement 2 by construction | web UI is read-only, no accounts → fails requirement 3 |
| **Redmine** | GPL-2.0, 6.1k | mature issue tracking, per-project roles, public projects, SQLite | no kanban out of the box; Ruby surface; not a board |
| **GitLab CE** | MIT | issues, boards, mirrors, per-project members in one tool | documented single-node baseline **8 vCPU / 16 GB** [reported] — G8 fail on every target |

## Desk gates, live field only

Kaneo, Vikunja, Forgejo, Gitea and OneDev; the memo's rejects stand as written (Kanboard G7,
Planka and Fizzy G1, Plane and OpenProject G8), and the rows above carry the rest.

| | Kaneo | Vikunja | Forgejo 17 | Gitea 28 | OneDev |
|---|---|---|---|---|---|
| G1 licence | pass MIT | pass AGPL-3.0 | pass GPL-3.0 | pass MIT | pass MIT |
| G2 amd64 | pass (image) | pass | pass | pass | pass |
| G3 capture | pass **quiesced** — stop both containers | **best** — SQLite, `sqlite` kind | pass quiesced (a container, unlike the systemd unit the git dossier declined) | pass, same | pass quiesced — HSQLDB lives in one data dir |
| G4 exposure | pass, loopback + `/api/health` | pass | pass | pass | pass, 6610 loopback (leave CI, and the docker socket, off) |
| G5 upgrade | pass, pinned tag + migrations | pass | pass, LTS migrations | pass | pass-ish, replace and migrate |
| G6 export | pass, per-project JSON + `pg_dump` | pass | pass, `forgejo dump` | pass, dump | **not established** |
| G7 watchable | pass | pass | pass | pass | **fail as written** — no channel; GHSA feed healthy |
| G8 budget | **conditional** — 2 GB floor vs 1 GB allowance on `apps` | pass, small binary | pass | pass | **conditional** — 1 GB config possible, 2 GB comfortable |

Two notes the gate table cannot carry. Kaneo would be the fleet's **first Postgres stack**,
and `docs/runbooks/stacks.md` defers a shared Postgres until two or three exist — a
container per stack is allowed, but it starts the clock. OneDev is a forge, so it reopens
the question `docs/research/git-server/findings.md` closed on 2026-11-10; the fact that the
objection there was a *systemd* unit, and a containerised forge can be quiesced, does not
make it a different decision.

## Recommendation

1. **Build the reporter first**, as the memo says, and keep it out of the stack decision.
   Read-only: branch, upstream, ahead/behind, dirty count, unpushed subjects, and `gh`
   visibility, over `~/work` and `~/srcs`; emit JSON, and let the destination be decided
   when a board exists. `var/tasks.db` is a trace of fleet actions and is not its home.
2. **Decide the architecture before the trial.** (a) the board owns the work, or (b) GitHub
   does. The memo's five open questions are all (a)-shaped; the owner's stated end state is
   (b)'s premise. This is the owner's call, not a research finding.
3. **Under (a), re-scope the Kaneo trial**: `apps`, PostgreSQL bundled, Silo off, measured
   idle RAM as the gate, and one upgrade. The 2 GB floor against a 1 GB allowance is the
   thing the trial exists to answer. If the measurement lands over the allowance, **Vikunja**
   is the fallback and is the cheapest thing on the list to operate: one binary, one SQLite
   file, one `sqlite` capture.
4. **If the point is to be the fleet's forge as well as its board**, 28-line Gitea beats
   Forgejo for this item on one fact — a scriptable board — and pays for it in advisories.
   OneDev is the only candidate that lets a customer open a ticket without an account, and
   its G7 failure is a decision to make openly, not a footnote.

## The target, and what "enrolled" means

`dev.example.com` — the cloud-b box — is a declared target: `internal`, Debian 13,
observed and drifted, SSH with passwordless `sudo`, and it holds a backup record. It is
enrolled.

It is not ready for this stack on three counts, and only the first is obvious:

- **No Docker.** The 2026-12-01 snapshot reads `docker: []`, `docker_images: []`,
  `docker_read: "absent"`. BRIEF D20 keeps Docker on the customer target and `apps`, and
  makes an install elsewhere a decision.
- **A new project database is refused there.** `NO_NEW_DATABASE_TARGETS` names
  `dev.example.com` and `staging.example`; `DATABASE_TARGET` is `apps.example.com` (D16). A
  board with its own Postgres contradicts the declaration, not the deploy file.
- **2 GB of a 4 GB host** that already runs the prober and the proxy, against a 2 GB stack
  allowance — and that allowance has to hold Kaneo, PostgreSQL *and* Silo.

`apps` needs no policy decision: Docker is already there, it is the declared database
target, and it has 7 GB. Its 1 GB allowance is a judgement in this folder rather than a
dated decision, and raising it for one measured stack is a sentence, not a BRIEF entry.

So "move it to the cloud-b VPS" is two BRIEF decisions plus half the RAM, while
`apps` is a budget line. Both remain the owner's call; only the footprint is the trial's.

## The declaration fit, checked on paper

The board would be the fleet's first **container behind a public route**, and the
declaration has no path for one today: `stacks_target()` is deliberately singular and
`deploy/stacks.py` brings *every* stack up on `home`, while `DEPLOYMENTS` knows
`shape: "container"` but nothing has used it. The smallest shape that fits the existing
fields, verified 2026-12-04 by adding it to copies of the dicts and running
`surface.validate()` in a scratch script (nothing written to `surface.py`; the sketch
passes):

- `DEPLOYMENTS["kaneo"]` — `target: apps.example.com`, `shape: container`,
  `exposure: public`, `supervision: systemd`, `unit: kaneo.service`, so the existing
  unit check keeps working and a small unit runs `docker compose up -d` / `down`;
- `DATA["kaneo"]` — `/srv/tools/kaneo`, and `BACKUP["kaneo"]` — one `quiesced` capture of
  it with `stop: compose:/srv/tools/kaneo`, excluding the two env files (the declaration
  requires a capture inside every declared data path, so the root is the directory);
- `ROUTES` — `board.*` → 5173 and `board-files.*` → 9000, two loopback upstreams;
- `ENV_FILES["kaneo"]` — `env` and `silo.env` at mode 600, never captured;
- `DISPOSITIONS["kaneo"]` — `keep`; `SECURITY["kaneo"]` — repo feed `usekaneo/kaneo`,
  pinned `2.50.0`.

Compose, unit and env example belong beside their deploy file (`deploy/kaneo.py`), not
under `stacks/`, so a `deploy/stacks.py` run cannot move them to the home box. The second
stacks host is refused by the declaration itself ("more than one target declares the
stacks host"), and a new `supervision: compose` kind would be a spec and drift change for
no gain.

Still the owner's: the two hostnames (`board.example.net` fits the zone that already
resolves; `board.portfolio.example.org` is the domain the brief names) and the two DNS records,
which no agent adds.

**The prerequisite is written** as `openspec/changes/container-deployments/` (2026-12-04):
a stack's target declared by the deployment that names it, `supervision: compose`, a
target-scoped stacks deploy, and a graduated stack admitted by a route instead of a permit.
The sketch below said `systemd` only because the declaration had no compose kind; that
pretence is what the change removes. It validates under `openspec validate --strict`.

## Open questions

Adds to the memo's five; none of the memo's are answered here.

6. **Architecture**: board-owns or GitHub-owns (above). Everything else follows from it.
7. **Budget**: is the board worth 2 GB and the first Postgres on `apps`, or does it stay
   inside the 1 GB shape? The stack allowance is a judgement, not a measurement; this is
   where it would be revised, deliberately, with the trial's number in hand.
8. **Who may create an account**: Kaneo answers concretely — `DISABLE_REGISTRATION`,
   `DISABLE_GUEST_ACCESS`, `DISABLE_WORKSPACE_CREATION`, workspace roles, email invitations.
   The policy still has to be chosen and written down.
9. **Does a customer need to write at all?** If read-only is enough, a public Kaneo board or
   a Vikunja link share removes the account question; if they must open tickets, OneDev's
   service desk is the only candidate that does it without one.
10. **Reporter destination**: JSON served by the console, board cards, or both. Deferred on
    purpose — it is the same reporter either way.
11. **Retiring kanzo.** Replaceable for the board, the MCP surface and the export; not for
    the two things that make it local. Its data folder is a git repository
    (`leonistor/kanzo-data`), so its history is a commit log and a second copy readable
    without a server, and it works offline. The migration is small — `~/kanzo/kanzo.db`
    holds 7 projects, 22 tasks, one comment and five project-to-repo links, measured
    2026-12-04 — and `kanzo export --format json` feeds Kaneo's import endpoint per
    project. The decision is whether the board replaces it outright or kanzo stays as the
    offline copy of the personal list.

    **Decided 2026-12-06: retired, cards not imported.** The launchd agent and the
    `opencode.jsonc` MCP entry are gone, the exact service definition is archived in the
    data repository (`host/…plist`, tagged `retired-2026-12-06`), and the 22 cards stay
    there as the record. Kaneo had already been re-organised into its own taxonomy (8
    projects, 18 cards), so importing would have recreated a parallel backlog; its MCP
    endpoint replaced the agent surface.

## Sources

- `gh api repos/…` for usekaneo/kaneo, go-vikunja/vikunja, kanboard/kanboard,
  plankanban/planka, basecamp/fizzy, makeplane/plane, opf/openproject, kanbn/kan,
  go-gitea/gitea, theonedev/onedev, aenix-io/aeman, kaleidos-ventures/taiga,
  mattermost-community/focalboard, wekan/wekan, git-bug/git-bug, redmine/redmine,
  gitlabhq/gitlabhq — licence, stars, latest release, advisories, read 2026-12-04.
- Codeberg API for forgejo/forgejo: 17.0.2 and 15.0.12, both 2026-11-18.
- Kaneo docs, fetched 2026-12-04: installation index, docker-compose, object storage,
  backups, environment variables, `llms.txt` index.
- Licence files read at source: Planka `LICENSE.md`, Fizzy `LICENSE.md`, Focalboard
  `LICENSE.txt`, Kanboard `SECURITY.md`.
- OneDev docs, fetched 2026-12-04: quickstart, bare metal (resource requirement, embedded
  HSQLDB); repository-mirror tutorial (mirroring is a CI job, not a toggle).
- `wekan.fi/install`, fetched 2026-12-04: FerretDB v1 with SQLite is the default store on
  every platform — the MongoDB assumption this review started from was wrong.
- Forgejo project API state: [reported: agileproject.app/forgejo/, 2026-12-02] and the
  open Forgejo API pull request series; Gitea project endpoints in its published API docs.
- `selfh.st` directory `r2.selfh.st/directory/software.json` (1,293 entries), fetched
  2026-12-04 — used to check coverage of the Kanban, Project Management and Tasks tags; it
  does not list OneDev, Taiga, Focalboard, Redmine or git-bug, which is why the memo's
  sweep of that directory reproduced its own field.
- `surface.py` `TARGETS`, `NO_NEW_DATABASE_TARGETS`, `DATABASE_TARGET`; `docs/runbooks/stacks.md`
  § "A shared Postgres"; local scan of `~/work` and `~/srcs`, 2026-12-04.
