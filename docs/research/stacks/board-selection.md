# Board — selection

## Verdict

**adopted 2026-12-06**, installed 2026-12-04. Kaneo is the board now: five days of real use
(8 projects, 18 cards, the local kanzo cockpit retired), 363 MiB across its three containers
under load rather than the 309 MiB it measured idle. It runs on `apps.example.com` with
Silo beside it; `docs/runbooks/board.md` is the operator's. The measured footprint is §
Measured below, and the budget it is measured against is the 1 GB third-party allowance.
Three candidates clear the gates; Kanboard
falls on G7, the gate adopted after `shiori` (see `bookmarks-selection.md`), and
Planka and Fizzy fall on G1. The owner picked Kaneo on 2026-12-04, with `apps` as the
host, Silo beside it and `board.example.net` / `board-files.example.net` as the names; the
install is `openspec/changes/kaneo-board`, and the primitive it needed first is
`openspec/changes/container-deployments`. The pick belongs in `BRIEF.md`; this memo exists
so that pick was a choice between read dossiers instead of marketing pages. Reviewed the same day in
`board-selection-review.md`, which corrects the G8 comparison and Forgejo's version, adds
three candidates this memo did not examine, and names the architecture question it does not
ask.

State: **installed**, third-party (D43). A board for partners and customers belongs
on `apps.example.com` (D16 — it brings its own database — and D20 — docker).

## The item

Three needs, stated by the owner (2026-12-04):

1. A task/kanban board installed on the VPS, reachable on a public URL, for example
   `https://board.portfolio.example.org` (the domain is owned).
2. Git visibility: see the commits on this Mac and what still needs pushing to
   GitHub; ultimately every active project has a private or public GitHub repo.
   **Reporting only** — no git actions are wanted.
3. Partners and customers can reach specific projects, so the board doubles as an
   issues board.

Kanzo 0.4.3 was this Mac's cockpit (local, single board, MCP, no accounts); it could not
serve 1 or 3, so it was not a candidate here, and it was retired on 2026-12-06 once Kaneo
had the cards.

### Requirement 2 is not a board feature

No candidate can see a working tree it does not host. Every board learns about a
commit only after it has been pushed somewhere it can read — GitHub, a mirror, or
the board's own forge. The local state therefore needs a **read-only reporter on
this Mac** in every scenario, and that is a separate decision from the board.

Measured 2026-12-04 over `~/work` and `~/srcs` (no fetch run, so ahead/behind
reflects each repository's last fetch):

```
14 repositories
 4 dirty        docs-conta (14 files), research (7), listmonk, zen
 6 no upstream  docs-conta, learnerr, product-manager-assist,
                rag-books-set, research, servers
 4 no remote    docs-conta, product-manager-assist, rag-books-set, research
 0 ahead        nothing local was waiting for a push
```

`gh` is authenticated as `leonistor`, so visibility and "has no GitHub repo" are
checkable per project. A reporter of ~150 lines can emit branch, upstream,
ahead/behind, dirty count, unpushed subjects and visibility, then write cards or a
JSON page. It performs no writes and no pushes.

## Shortlist

| Candidate | Licence | Store | Deployment | Status 2026-12-04 |
|---|---|---|---|---|
| **Kaneo** | MIT | PostgreSQL 16+ | compose: app + Postgres, 2 GB min | v2.50.0 (2026-11-19), 10.0k stars |
| **Vikunja** | AGPL-3.0 | SQLite / MySQL / Postgres | single Go binary or container | v2.8.0 (2026-11-05), 6.3k stars |
| **Forgejo** | GPL-3.0 | SQLite / Postgres | single binary or container | 17.0.2 (2026-11-18); 15.0.12 is the LTS patch |
| ~~Kanboard~~ | MIT | SQLite | PHP + container | **rejected — G7**: maintenance mode, private reporting disabled |

## Gates

| Candidate | G1 licence | G2 amd64 | G3 capture | G4 exposure | G5 upgrade | G6 export | G7 watchable | G8 budget |
|---|---|---|---|---|---|---|---|---|
| **Kaneo** | pass MIT | pass, images published; arch list not checked | pass, with a cost — Postgres volume; attachments need Silo/S3, so DB-only keeps one capture | pass — published compose binds `127.0.0.1:5173`, `/api/health` | pass — pinned `KANEO_IMAGE_TAG`, migrations on start, documented upgrade and 16→18 guide | pass — per-project tasks as JSON; instance is `pg_dump` | pass — `SECURITY.md` with private reporting | **conditional** — the vendor floor is "at least 2 GB" against `apps`'s 1 GB third-party allowance, the host D16 gives a new database; decide by measuring idle RAM in the trial |
| **Vikunja** | pass AGPL-3.0 | pass | **pass, ideal** — SQLite file the `sqlite` capture already handles; uploads as `files` | pass — proxy docs | pass — migrations on start, pin the tag | pass — project export and DB dump | pass — `SECURITY.md`, private advisories | pass — single small binary |
| **Forgejo** | pass GPL-3.0 | pass | pass, with a cost — live copy unsafe, so `quiesced` or a `forgejo dump` hook the runner has | pass — proxy on loopback | pass, with a cost — monthly-ish upgrades and LTS migrations | pass — `forgejo dump` | pass — advisories published, monthly security releases | pass — one binary |

Kanboard's `SECURITY.md` (read 2026-12-04) declares the project in **maintenance
mode** and says private vulnerability reporting is disabled because of AI-generated
reports. An advisory can still reach the fleet through its release notes, but there
is no private channel to report one — that is G7 as written, so it is out.

## Why Kaneo is suggested

The constraints are 1 and 3, not 2. Kaneo is the only candidate that turns the
GitHub repositories into the board partners actually see:

- **Issues, comments and pull requests sync with GitHub (and Gitea/GitLab)**, so a
  partner can work in GitHub and the card moves, or work in Kaneo and GitHub sees
  it. Vikunja and Forgejo do not sync an external tracker: Vikunja has no git at
  all, and Forgejo becomes the tracker, which reopens the forge question the
  git-server dossier closed.
- **Public project boards** are read-only pages that need no account, which is the
  customer shape; anyone who needs to write gets an invitation and a role.
- **MCP and a REST API** fit the agent workflow; the reporter can write to it
  without a browser.
- **MIT** is the simplest licence for something partners touch; AGPL is fine while
  the fleet is the only operator, but MIT removes the question.

The cost is real: PostgreSQL is a second database engine in the fleet, the capture
is `quiesced`, and the project moves fast (v2.50 in under two years). That is what
a trial measures, exactly as `tiko`'s dossier defines one.

### The alternatives, and when they win

- **Vikunja** wins if the board is for the owner first and partners second: one
  binary, SQLite, mature, and link shares that need no account. It loses the git
  sync, so the board and GitHub stay two places.
- **Forgejo** wins if the answer to "issues board" is "host the repositories
  ourselves": issues, project boards, mirrors and per-repo collaborators in one
  tool, at the price of the forge upkeep the git-server dossier declined.
- **tiko** (already **trial** in `tiko.md`) wins if GitHub Issues is the tracker of
  record and the board is only a view over it; it does not own the issues, so
  partners keep using GitHub's permissions.

## Recommendation

1. **Trial Kaneo** on `apps.example.com`, behind the proxy, with PostgreSQL and
   Silo off (DB-only attachments). Set `KANEO_CLIENT_URL` to the public origin and
   pin `KANEO_IMAGE_TAG`. Measure idle footprint and run one upgrade before
   deciding.
2. **Write the reporter** as a separate, read-only piece: `git status`/`rev-list`
   after a fetch, `gh` visibility, and a card or JSON page. It is needed whichever
   board wins and should not wait for the pick.
3. Keep **Vikunja** as the fallback if the trial shows Postgres upkeep is the cost
   that breaks the fleet's rules; keep **Forgejo** for the day repos and issues
   should live together.

`board.portfolio.example.org` needs a DNS record pointing at `apps.example.com` and a
route in `surface.ROUTES`; `portfolio.example.org` itself stays on GitHub Pages for now
(BRIEF, hosting undecided).

## Measured (2026-12-04, `apps.example.com`)

After ten idle minutes, with the stack converged and nothing else on the host but Caddy and
the pusher:

| what | value |
|---|---|
| idle RAM | **309 MiB** — `kaneo` 187, `board-silo` 95, `board-postgres` 26 |
| disk at rest | 50 MB (`pgdata`); `silo-data` 104 KB empty; the directory 16 KB |
| images | 920 MB across three — kaneo 462, postgres 295, silo 163 |
| allowance | 1 GB for a third-party stack on `apps` → **31%** |

**G8: pass, measured.** The vendor's "at least 2 GB" is a planning floor for a team, not an
idle figure: the three containers take 309 MiB at rest on a 7.7 GB host with 7.2 GB free.
Peak is unmeasured — the first week with a partner attaching files is what would raise it,
and the 60-second route probe is the signal to watch. One capture run added 32 MB and took
43 seconds including the stop and start of the stack. No upgrade was exercised: 2.50.0
(2026-11-19) is still the newest release on 2026-12-04, so the first real one is the next
tag.

Measured again **2026-12-06** with real content (8 projects, 18 cards): 363 MiB in total —
`kaneo` 236, `board-silo` 100, `board-postgres` 27 — and 0.7% CPU, against 1 GB allowed. The
idle figure was not optimistic.

## Alternatives considered

From `selfh.st`'s Kanban, Project Management and Tasks tags (1,293 apps in the
directory, ~50 in scope), checked against GitHub metadata on 2026-12-04:

- **Planka** (12.7k stars) — non-OSI licence, no SPDX id from the GitHub licence
  API. **G1 fail.**
- **Fizzy** (8.3k) — non-OSI licence. **G1 fail.**
- **Plane** (63.7k, AGPL, v1.5.1) — multi-service stack, the heaviest shortlist
  member; the right product if the fleet budget were not a gate.
- **OpenProject** (18k, GPL) and **Huly** — multi-service, Ruby/Elixir stacks and
  a footprint a 7 GB target should not spend on a board.
- **Kan** (6.1k, AGPL) — no tagged release; pre-1.0.
- **Wekan**, **Nextcloud Deck**, **4ga Boards**, **Windshift**, **Worklenz**,
  **Operately**, **Leantime**, **tududi**, **Donetick** — named, not examined
  beyond the directory entry; none adds a capability the shortlist lacks.
- **aeman** (Apache-2.0, 36 stars) — a board whose storage *is* a git repository on
  GitHub/GitLab, with OAuth and MCP; interesting for requirement 2, too young and
  too forge-dependent to shortlist.
- **lokalboards** (20 stars, v0.43, MIT, MySQL) — already **trial** in
  `lokalboards.md`; a kanban with MCP but no git and no partner model.
- **Barnacles** (5 stars, v0.14, MIT) — desktop project discovery with git status
  and an MCP server; it is a Mac-side answer to requirement 2, not a VPS board.
- **kanzo** (installed, v0.4.3) — this Mac's cockpit; single board, no accounts.

## Open questions

1. **Partner identity**: Kaneo accounts with roles, public read-only pages, or
   both? Who may create an account on a public instance?
2. **Source of truth**: does Kaneo own issues and push them to GitHub, or does
   GitHub own them and Kaneo mirror? The sync is bidirectional; the policy is not.
3. **Reporter scope and cadence**: which roots, hourly or on demand, and does its
   output land as board cards or as a JSON page beside `parsedwink-site`?
4. **Attachments**: DB-only, or Silo/S3 as a second service and a second capture?
5. **Subdomain**: `board.portfolio.example.org` needs DNS and a route; is that the name,
   or a `example.net` host?

## Sources

- GitHub release API, read 2026-12-04: `usekaneo/kaneo`, `go-vikunja/vikunja`,
  `kanboard/kanboard`, `plankanban/planka`, `basecamp/fizzy`, `makeplane/plane`,
  `opf/openproject`, `kanbn/kan`, `florian-strasser/LokalBoards`, `tiko-run/tiko`,
  `jcz530/barnacles`.
- `selfh.st` directory: `r2.selfh.st/directory/software.json` (1,293 entries; tags
  Kanban, Project Management, Tasks and To-Do Lists).
- Docs read: `kaneo.app/docs/core/installation` and `.../docker-compose`,
  `kaneo.app/docs/llms.txt` (public boards, GitHub integration, export);
  `vikunja.io/docs`; `forgejo.org/docs`; `kanboard.org/docs`.
- Repository files read 2026-12-04: `SECURITY.md` for Kaneo, Vikunja and Kanboard;
  Kaneo's published compose.
- Local scan 2026-12-04 of `~/work` and `~/srcs` (14 repositories).
