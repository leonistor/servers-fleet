# Bookmarks — selection

## Verdict

**shortlist** (2026-11-11). No product is named in the list, so there is nothing to
adopt yet; three candidates clear the gates and two are worth a trial. `shiori` was
rejected the same day the *watchable* gate was adopted (G7): it publishes no
advisory and offers no private report channel. Nothing is picked — this memo exists
so the pick is a choice between read dossiers instead of between marketing pages.

State: **evaluated**, personal (D43). A shortlist is this item's evaluated state; a selection memo substitutes for a verdict because no product was named.

## Shortlist

| Candidate | Licence | Store | Deployment | Status 2026-11-11 |
|---|---|---|---|---|
| **linkding** | MIT | SQLite (Postgres opt-in) | one container, ~51 MB alpine | v1.47.0 (2026-09-13), 11.4k stars, one maintainer |
| **karakeep** | AGPL-3.0 | SQLite | compose: app + Meilisearch + headless browser | v0.34.1 (2026-10-22), 30.4k stars, a company behind it |
| wallabag | MIT | SQLite / MySQL / Postgres | one container (~111 MB) | v2.6.15 (2026-10-28), 13k stars, several maintainers |
| ~~shiori~~ | MIT | SQLite (MySQL/Postgres opt-in) | one binary or container | **rejected — G7**: no report channel, no published advisory, an unpatched brute-force CVE |

## Gates

| Candidate | G1 licence | G2 amd64 | G3 capture | G4 exposure | G5 upgrade | G6 export | G7 watchable |
|---|---|---|---|---|---|---|---|
| **linkding** | pass MIT | pass (amd64 images) | **pass, ideal** — SQLite, and upstream documents that a live copy is unsafe and prescribes `manage.py full_backup` / `.dump`; the fleet's `sqlite` capture already runs `sqlite3 .backup` | pass (proxy docs; `/health`) | pass — migrations on start, pin the tag | pass — Netscape HTML export/import | **pass** — `SECURITY.md`; one high advisory patched within days |
| **karakeep** | pass AGPL-3.0 | pass | pass — SQLite `db.db`, but three containers and a search index to keep | pass (`/api/health`) | pass — pinned `KARAKEEP_VERSION`, migrations on start | pass — API backup zip, importers for Chrome/Firefox/Pocket | **pass** — `SECURITY.md`, private reporting, `security.txt`; 12 advisories, all published |
| wallabag | pass MIT | pass | pass — SQLite in the container, documented backup | pass — **no health endpoint established** | pass — `make update`, per-version migration notes | pass — JSON/CSV/ePub + CLI export | **pass**, with a gap — feed exists, but three 2026 CVEs are only in NVD |
| shiori | pass MIT | pass (static Go binary) | pass — SQLite in `SHIORI_DIR`; no backup doc | pass — no health endpoint established | pass — auto migrations, slow cadence | pass — `shiori export` | **fail** — no `SECURITY.md`, no private channel, no published advisory; it already carries an unpatched brute-force CVE |

Three pass; **shiori fails G7** and is rejected by it, which is the gate doing its
job: it is the leanest binary of the four and the slowest-moving, and it is also the
one where a disclosure would never reach the fleet. The remaining three pass because
gates are minimums, and they say nothing about which is pleasant to run. The
criteria decide that:

- **linkding** wins on the two things this fleet scores high: recovery simplicity
  (one SQLite file the existing capture already handles, `sqlite3 .backup`) and
  maintenance (one container, one maintainer, migrations on start). It is the
  closest to "a bookmarks manager" and the furthest from "a reading platform".
- **karakeep** is the strongest product and the weakest fit for this fleet: three
  containers, a Meilisearch index, a headless browser for crawling, and an AGPL
  codebase — a real cost to operate for one person's bookmarks.
- **wallabag** is a read-later app; its export and importers are excellent, but the
  health gap means inventing the monitoring assertion, and its default account and
  NVD-only CVEs are install-time work.

## Recommendation

1. **Trial linkding** first: SQLite capture, `/health` for the pusher, import from
   Netscape HTML, one container on `apps` (D20 — docker is there; D16 is moot
   because the store is SQLite).
2. **Trial karakeep** only if the point is collecting pages (full-text, archiving,
   AI tagging) rather than storing links; then budget for the three-container stack
   and the Meilisearch index.
3. Drop wallabag unless something in the trials disqualifies both leaders; `shiori`
   is rejected on G7 and returns only with a private report channel and a published
   advisory.

The import question is **a side concern, not a blocker**: the retired `zen` app kept
bookmarks as **Markdown notes**, linkding imports **Netscape HTML**, so a one-off
Markdown → HTML conversion bridges them — and it needs the export D13 referred to,
which this repository still does not name. Worth a line in the eventual install
change; it should not hold up the pick.

## Security

Measured 2026-11-11 `[verified: GitHub advisories API, NVD/OSV, repository files]`:

| Candidate | Published advisories | Report channel | Default credentials | Egress |
|---|---|---|---|---|
| **linkding** | one high — `GHSA-3pf9-5cjv-2w7q`, stored XSS when viewing shared assets, `<= 1.44.1` → **1.44.2**; plus `CVE-2023-6646` which is **not in the repo feed** | `SECURITY.md`, an email alias; no private advisory flow | none (superuser via `createsuperuser` or `LD_SUPERUSER_*`) | none |
| **karakeep** | **12**, including three high **with no patch** — one is the bundled Chromium (`<= 151.0.7922.47-r1`, in CISA KEV) — plus three CVEs only in NVD | `SECURITY.md`, GitHub private reporting, `security.txt` | none, but signups are **enabled by default** | release check on by default |
| wallabag | six, latest 2025-04 CSRF → 2.6.11; **three 2026 CVEs exist only in NVD** (SSRF via PDF export, stored XSS via import) | `SECURITY.md`, GitHub private advisory | ⚠️ **`wallabag` / `wallabag` created on first install** | none |
| shiori | **none published** | ⚠️ **no `SECURITY.md`, no private channel** — a public issue is the only path | ⚠️ **`shiori` / `gopher`** | none |

The *watchable* gate was adopted on 2026-11-11, which is why **shiori is out**: it
is the one candidate whose advisories cannot reach the fleet at all, and it already
carries an unpatched brute-force CVE. wallabag stays but gains a mandatory install
step — the default account must be disabled or rotated in the same change that
installs it — and its 2026 CVEs are invisible to the repo feed, so it needs the NVD
step. karakeep's unpatchable advisories are the bundled browser, not the app; that is
another argument for the alpine linkding image over the `-plus` one that pulls
Chromium.

linkding's history is the best of the four: one advisory, a patch within days, no
default credentials and no outbound traffic.

## Alternatives

The item names no product, so the alternatives *are* the shortlist above. `selfh.st`'s bookmarks
and read-later tags widen it by a few names worth knowing: **Linkwarden**, **Readeck**,
**Shaarli**, **LinkAce**, **Grimoire**, **Faved**, **Anchr**, **Betula**
`[reported: selfh.st directory, 2026-11-20]`.

The shortlist stopped where it did because three candidates already covered the three shapes —
a minimal link dump (`linkding`), an archiving read-later app (`wallabag`) and a modern
all-in-one (`karakeep`) — and the gates did the rest: `shiori` fell on G7. A fourth name would
not answer the open question, which is whether bookmarks should live beside the notes app in
`znserver` at all.

## Open questions

1. linkding with the `-plus` image pulls Chromium for previews and snapshots — is
   that wanted, or is the ~51 MB alpine image enough? (`-plus` ≈ 602 MB, more RAM.)
2. karakeep's Meilisearch index: rebuildable, or does it need its own capture?
3. Single user or multi-user? All four support accounts; the fleet is one person,
   which argues for linkding's simpler model.
4. `zen` export — kept as a side note above: locate it before the import, not
   before the pick.

## Sources

- Repositories and release APIs, read 2026-11-11: `sissbruecker/linkding`,
  `karakeep-app/karakeep` (formerly `hoarder`), `wallabag/wallabag`,
  `go-shiori/shiori`.
- Docs read: `linkding.link/{installation,options}` and `docs/…/backups.md`;
  `docs.karakeep.com` (docker, env vars, API backup, target migration);
  `doc.wallabag.org/en/admin/{requirements,installation,backup,upgrade}`;
  `go-shiori/shiori` `docs/{Installation,Configuration,Storage,Usage,faq}`.
- Docker Hub tags for image sizes.
