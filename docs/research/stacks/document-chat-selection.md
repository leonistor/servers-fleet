# The shelf UI — replacing AnythingLLM's interface and document sets

**Question.** AnythingLLM's retrieval is not the complaint; its interface and its
workspace/document-set management are. Which self-hosted UI should replace it over
the book shelves, on `home.example` (2 cores / 4 threads, 31 GB, 8 GB stack
budget), with OpenRouter and a single user on the home LAN — with PDF OCR out of
scope, and EPUB used where a book has one (D61)?

**Verdict.** **LibreChat adopted** (2026-12-08, D62), after the Onyx trial was
stopped (D60). The trial ran and
measured: ~11 GiB across 12 containers, ~30 min to index six clean PDFs, Q1/Q2
grounded, Q3 grounded only after a project instruction, and **service-account API
keys are Business-plan only** — a G1 failure for D50's shared-corpus role. The owner
chose to stop Onyx and AnythingLLM and review a LibreChat trial plan
(`librechat-trial-plan.md`). The research below keeps the pre-pick and trial
reasoning.

State: **adopted**, personal (D43) — the LibreChat trial is the running stack and
its adoption change is `openspec/changes/librechat-shelf-stack`; the corpus
adapters are `librechat-adapters` in `~/work/rag-books-set`.

## Decision (2026-12-08)

The owner's answer in the Inbox: *"Trial Onyx, raising the stack budget to 12–16
GB"*. D59 records it. The trial ran as an **undeclared** loopback stack on
`home.example` — no `LAN_SERVICES` permit, no `HOST_ENV_FILES` entry, no capture, the
AnythingLLM precedent — with a 16 GB ceiling. It fits: **~11 GiB across 12
containers** after indexing, **~30 min for six clean PDFs / 0.88 M tokens / 1,980
chunks**, and **43–95 s per answer**. Q1 and Q2 were grounded; Q3 was ungrounded
until a project instruction ("answer only from the files") made it refuse with a
citation. The **service-account API key is Business-plan only** (`POST
/admin/api-key` → 402), so the shared-corpus API contract is not available on
Community. The owner then chose **stop Onyx and AnythingLLM; review a LibreChat
trial** (D60). Both stacks were later retired and deleted (D63); the LibreChat trial ran —
its results are in `librechat-trial-plan.md`.

**Amendment (2026-12-08, D61).** EPUB is used where a book has one; PDF OCR remains
out. The owner's words: *"why not if available? we'll use them, but not OCR pdfs"*.
The owner also called the Responses API's raw `function_call_output` sources "the
real value", which is the citation surface the keyed contract is judged on.

## What changed since the 2026-11-19 sweep

- **EPUB is back in; OCR stays out.** Amended 2026-12-08 (D61), in the owner's
  words: *"why not if available? we'll use them, but not OCR pdfs"*. The earlier
  narrowing to clean PDFs was only for the UI comparison; a book that exists as EPUB
  is used, and image-only PDFs remain a finding rather than an OCR job. LibreChat's
  RAG API can parse EPUB, but its upload pipeline rejected the trial's EPUB before
  embedding — enabling EPUB end to end is an adoption task, not a corpus limitation.
- **The complaint moved to the UI.** The 2026-11-20 trial measured the graph against
  plain retrieval and kept both stacks (D44). The failure now is the runner-up's
  interface and its workspace management, not its answers. AnythingLLM held six
  loaded shelves and 36 documents before it was retired and deleted (D63);
  `coach-companion` and `personal-branding` were prepared but never uploaded
  (`status.py`, 2026-12-08).
- **The fallback is broken.** OpenRouter no longer serves `google/gemini-2.5-flash`,
  which AnythingLLM's env still names; `/api/v1/workspace/triathlon/chat` answers
  **404** for it. The trial uses `google/gemini-4-hydrogen`. AnythingLLM needs the
  model name changed before it can serve again; the fix is an env edit and a restart,
  not a re-index. `[verified: /api/v1 query, 2026-12-08]`
- **LibreChat has Projects.** `v0.8.9` (2026-11-17) added chat Projects with shared
  instructions and reference files, which makes it readable as a document-set
  product rather than a chat UI with attachments.
  `[verified: release notes v0.8.9, 2026-12-08]`
- **Onyx has a Lite mode, and it is not this product.** Onyx `v5.2.0` (2026-12-03)
  is the current release; Lite runs in 2 GB but disables vector indexing, connectors
  and RAG. Standard is 10 GB minimum. `[verified: docs.onyx.app resourcing and
  configuration, 2026-12-08]`
- **Open Notebook is the notebook-shaped alternative.** MIT, two services, 4 GB free;
  it is the best source-management UI in the sweep, but its chat is not RAG.

## Shortlist

| Candidate | Licence | Footprint | Document sets | Chat over a shelf | API | Verdict |
|---|---|---|---|---|---|---|
| **LibreChat** | MIT | ~2 GB recommended, 6–7 containers | Projects + File Library + agent knowledge | top-k file search, 5/file, 10 total | Agents API, beta | **trial** |
| **Onyx** | MIT + EE | 10 GB min / 16 GB preferred, ~13 services | Projects + Document Sets + User Library (**best**) | hybrid + agentic RAG | full REST; **keys paid** | **trial (budget raised)** |
| **Open Notebook** | MIT | 4 GB free, 2 services | Notebooks + Sources (**best light**) | **no RAG in chat; Ask single-turn** | full REST | **defer** |
| **Open WebUI** | custom (BSD-3 + branding) | ~300 MiB, 1 container | Knowledge bases + chunk settings (**best light**) | hybrid BM25 + vector | API | **reject G1 as written** |
| **RAGFlow** | Apache-2.0 | 8–16 GB, Elasticsearch/MySQL/MinIO/Redis | Knowledge bases, strong | RAG | API | **reject G8** |
| **AnythingLLM** | MIT | 521 MiB idle measured, 1 container | Workspaces (the complaint) | top-k | `/api/v1` | incumbent |

AnythingLLM's 521 MiB idle and 48 MB of trial state are the 2026-11-20 measured
values; the other footprints are desk facts from the projects' docs, not
measurements on `home`. A trial is what turns the second column into a fact.

## Gates

- **LibreChat — all pass.** MIT; amd64 images; state is Mongo + uploads + pgvector +
  Meili (the pgvector named volume must become a bind mount); loopback fine; no
  downgrade so the snapshot is the rollback; per-conversation export and file
  download; `.github/SECURITY.md` and ten patched advisories; 1 GiB minimum / 2 GB
  recommended. The caveats are G3 (one compose change), G5 (no downgrade) and G6
  (no whole-instance export). Full dossier: `librechat.md`.
- **Onyx — G8 fail at the standing 8 GB; trial at the raised 16 GB; G1 concern for
  the API role.** The best document management of the sweep, but Standard starts at
  10 GB / 4 vCPU and ~13 services against the old 8 GB budget; Lite is 2 GB and has
  no RAG. The trial measured ~11 GiB, so the raised budget is the right shape. The
  **service-account API key is Business-plan only** (`POST /admin/api-key` → 402),
  so a keyed external consumer cannot be served on Community; if D50's `/api/v1`
  contract is required, that is the open-core split G1 fails on. The other gates
  pass with G3/G5/G6 caveats. Full dossier: `onyx.md`.
- **Open Notebook — all gates pass, fit fails.** The notebook chat sends selected
  sources whole and Ask is single-turn; a shelf of six to eight books is millions of
  tokens, so the product cannot answer across it. Full dossier: `open-notebook.md`.
- **Open WebUI — G1 fail as written.** The licence is the Open WebUI License
  (BSD-3 plus a branding clause), which the project says is not OSI-approved. Every
  other gate clears, and the dossier says the rejection is a statement about the
  rule rather than the software. It remains the closest light fit on the merits.
  `open-webui.md`.
- **RAGFlow — G8 fail.** Knowledge-base management and parsing are strong, but the
  floor is 8–16 GB on four threads. With OCR out and EPUB covered by the stack's own
  loader, its parsing edge no longer pays for the weight.
- **AnythingLLM — all gates pass; the complaint is fit.** One container, workspaces
  per shelf, `/api/v1`; the UI and the set management are what disappointed.

## What each one actually fixes

| Complaint / need | LibreChat | Onyx | Open Notebook | Open WebUI |
|---|---|---|---|---|
| Horrible interface | fixes | fixes | fixes | fixes |
| Poor document-set management | improves | **best** | **best light** | **best light** |
| Chat across a shelf | yes (top-k) | yes (hybrid) | **no** | yes (hybrid) |
| No login on the LAN (D41) | no | no | **yes** | no |
| Fits 8 GB on `home` | yes | **no** | yes | yes |
| API for other projects | beta | full, **keys paid** | full | API |
| Entity graph | no | no | no | no |

No candidate supplies the graph; that stays LightRAG's job, dormant by D44. This
decision is about the UI and ingestion layer, not a reversal of the graph choice.

## Recommendation before the pick

The owner chose Onyx (D59); the sequence below is kept as the reasoning that led
to the choice, not as the current plan.

1. **Trial LibreChat on one shelf.** One undeclared loopback stack on `home`,
   the AnythingLLM precedent: the prepared `triathlon` set — eight documents today —
   in one Project, the same embedding model and the same answering model as the
   2026-11-20 trial. Measure idle RAM/disk, ingest time, the three trial questions, and one
   consumer call through the Agents API. Keep AnythingLLM untouched; do not migrate
   the other shelves until this passes.
2. **If the trial's document-set flow is still clunky, do not jump to the heaviest
   stack by reflex.** The next decision is one of two one-line choices: relax G1 for
   Open WebUI (best light knowledge-base management), or raise the stack budget to
   12–16 GB for Onyx (best overall document management and API). They cost
   different things: a licence exception is a rule change; Onyx is a host-class
   change with thirteen services to run and back up.
3. **Do not install Onyx under the current 8 GB budget.** Lite is not the product —
   without the vector database it cannot answer over a shelf. Standard on this host
   is possible only as a deliberate budget decision, and it will still index on four
   threads.
4. **Defer Open Notebook.** It is the best reader/notes companion and the closest to
   D41's no-login posture, but it is not the shelf chat. Revisit if per-notebook RAG
   chat or multi-turn Ask ships.
5. **Keep AnythingLLM until a trial passes.** The loaded shelves keep working; the
   fallback is not a failure, and the corpus is rebuildable from the PDFs.

## Not shortlisted

- **Dify** — 162k stars and strong knowledge bases, but the licence is Apache-2.0
  with additional conditions (not a clean G1 pass) and the platform is heavier than
  Onyx. `[verified: api.github.com/repos/langgenius/dify, 2026-12-08]`
- **Khoj** — AGPL and capable, but the repository was last pushed 2026-08-02 (four
  months stale) with 182 open issues; not a target for a new install.
  `[verified: api.github.com/repos/khoj-ai/khoj, 2026-12-08]`
- **SurfSense** — Apache-2.0, but the product has pivoted to a local desktop app
  with its own model runtime; the Docker path is secondary. Not a fleet stack.
  `[verified: README @ v2.4.0, 2026-12-08]`
- **LORE** — already trialled (`lore.md`); its extractor is fiction-shaped and it is
  a reader with MCP, not the shelf chat.
- **LightRAG** — the incumbent graph, dormant by D44, no reading UI. Kept for the
  cross-book question; not a candidate for this slot.

## Open questions

- **The keyed API.** Answered 2026-12-08: it is a requirement. Onyx CE cannot meet
  it, the trial was stopped, and LibreChat's Agents API is the next test. If
  LibreChat's beta API fails the trial, the fallback is Open WebUI with a G1
  exception.
- **The G1 rule.** Is the Open WebUI branding clause acceptable for personal stacks?
  If yes, it is the shortest path to good knowledge-base management and a fallback
  if LibreChat's document sets or API disappoint. If no, the rejection is final.
- **The Onyx budget.** Answered 2026-12-08: raised to 12–16 GB for the trial (D59),
  measured **~11 GiB**, then the trial was stopped (D60). The exception lapses with
  the trial; the LibreChat trial uses the standing 8 GB.
- **Login.** LibreChat, Onyx and Open WebUI all require an account; AnythingLLM and
  Open Notebook do not. Is a login acceptable on the home LAN, or does D41's
  no-login posture rule out the three?
- **Ingestion.** LibreChat's project-file path is a UI upload; its Agents API
  Management is beta and needs machine OIDC. Onyx's upload API works with the web
  session but not a service key. Is a manual upload of a shelf acceptable, or must
  `rag-books-set` keep a keyed API path?
- **The EPUB/PDF pairs.** EPUB is back in scope (D61), so the loaded shelves keep
  their EPUB-only titles. Where a book exists as both, the searchable copy should be
  the EPUB — no running heads or page footers — while the PDF stays the reading copy.
  `shelves.toml` + `status.py` remain the count; the preference rule is a
  `rag-books-set` change, not this one.
- **The graph.** Is the cross-book question still worth a second lane? If not, the
  dormant LightRAG can be retired; if yes, the new UI is the fast lane and the graph
  stays the deep one.

## Sources

- `librechat.md`, `onyx.md`, `open-notebook.md`, `open-webui.md`, `anythingllm.md`
  in this folder — the per-product evidence.
- `docs/research/books-rag/candidates.md` and `findings.md` — the 2026-11-19 sweep
  and the 2026-11-20 trial this memo re-opens.
- GitHub API for LibreChat, Onyx, Open Notebook, Open WebUI, RAGFlow, Dify and Khoj
  — licence, stars, pushed date, releases, advisories, 2026-12-08.
- Project docs read 2026-12-08: `docs.librechat.ai/*`, `docs.onyx.app/*`,
  `raw.githubusercontent.com/lfnovo/open-notebook/v1.16.0/docs/*`,
  `docs.openwebui.com/*`, `ragflow.io/docs/*`.
- `selfh.st` directory (`r2.selfh.st/directory/software.json`) for siblings and
  proprietary counterparts, fetched 2026-12-08.
- `~/work/rag-books-set/shelves.toml` and `status.py` for the current shelf set and
  the loaded document counts, read 2026-12-08.
