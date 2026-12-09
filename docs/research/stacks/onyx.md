# Onyx

## Verdict

**stopped after trial** (2026-12-08). It was a **reject on G8** at the standing 8 GB
budget; the owner raised `home`'s budget to 12–16 GB and trialled it (D59). The
trial measured ~11 GiB, ~30 min for six PDFs and 43–95 s answers, and found the
blocker: **service-account API keys are Business-plan only**, so D50's `/api/v1`
consumer contract is not available on Community. The operator chose LibreChat and
stopped the stack (D60), then retired and deleted it (D63); the trial directory and
volumes are gone.

State: **evaluated**, personal (D43) — the trial was undeclared and is now deleted;
nothing was added to `surface.py`, and nothing will be.

## What it is

Onyx (ex-Danswer) is a team knowledge and chat platform: agentic RAG over
connectors and uploaded files, Projects, Document Sets, custom Agents, MCP and
OpenAPI actions, a code interpreter, web search and a full REST API. It is built
for an organisation's knowledge layer, not for one person's book shelf, and its
deployment reflects that. The repository is MIT outside `ee/`; the `ee/`
directories carry the Onyx Enterprise License. ~33.7k stars, pushed 2026-12-07,
release `v5.2.0` on 2026-12-03. `[verified: api.github.com/repos/onyx-dot-app/onyx,
2026-12-08]`

## Gates

| # | Gate | Verdict |
|---|---|---|
| G1 | Licence | **pass as a single-user UI; fail for the shared-corpus role** — MIT outside `ee/`, Onyx Enterprise License inside. Chat, Projects and Document Sets are community; **service-account API keys are Business/Enterprise** (trial: `POST /admin/api-key` answers 402), so a keyed external consumer cannot be served on the Community Edition. If the API is a needed feature (D50), that is the open-core split G1 fails on. `[verified: LICENSE @ v5.2.0; trial, 2026-12-08]` |
| G2 | Architecture | **pass** — amd64 images published per release, tagged `v5.2.0`; the compose file is versioned with the app. `[verified: deployment/docker_compose @ v5.0.4, releases, 2026-12-08]` |
| G3 | Capturable state | **pass with a caveat** — PostgreSQL, OpenSearch, the object store (SeaweedFS; MinIO during the v5 migration), Redis (cache/session), model caches and uploaded files. Six-plus volumes; the honest capture is **quiesced** with `stop: compose:/srv/tools/onyx`, and the volumes become bind mounts for the runner to see them. Backup consistency is the weakest score in this dossier. `[verified: docker-compose.yml @ v5.0.4, docs Object Store Migration, 2026-12-08]` |
| G4 | Exposure | **pass** — the bundled nginx publishes 80/443; bind 8080→80 for the LAN. One listener, no route needed. `[verified: docker-compose.yml @ v5.0.4, 2026-12-08]` |
| G5 | Single-operator upgrade | **pass with a caveat** — pull and recreate; v5.0.0 is a major release with an automatic MinIO→SeaweedFS copy and a documented rollback window. No downgrade is documented; the snapshot is the rollback. Releases are weekly-to-fortnightly, which is a lot of movement for a target nobody watches. `[verified: docs Object Store Migration, changelog, 2026-12-08]` |
| G6 | Export | **pass for this use case, with a caveat** — the books are the fleet's own files and live outside Onyx; the index is derived. Chats and query history are readable through the API, but a whole-instance export and query-history export are documented mainly for Business/Enterprise. `[verified: docs Usage Analytics/Query History, 2026-12-08]` |
| G7 | Watchable | **pass** — `SECURITY.md` with GitHub private vulnerability reporting; published advisories including a **critical** cross-user OAuth-token leak through `/api/mcp/servers*` (patched 4.0.0) and several IDORs. Active response, current release. `[verified: github.com/onyx-dot-app/onyx/security/advisories, 2026-12-08]` |
| G8 | Fits the target's budget | **pass for the trial at the raised budget; fail at the standing 8 GB** — Standard minimum 10 GB RAM / 4 vCPU (preferred 16+ GB / 8+ vCPU); Docker Compose Standard starts about thirteen services. Lite is 2 GB / 2 vCPU but sets `DISABLE_VECTOR_DB=true`, disables connectors and RAG, and keeps only full-context Projects/Agent knowledge. The owner raised `home`'s budget to 16 GB for this trial on 2026-12-08 (D59); the trial measures the actual inside 12–16 GB. `[verified: docs.onyx.app/deployment/getting_started/resourcing and configuration §Onyx Lite; D59, 2026-12-08]` |

## Fit

Onyx has the strongest document-set model of every candidate:

- **Projects** group chats with a shared set of **Files** and **Instructions**; a
  chat started in a project uses its files, and when the files do not fit the
  model's context window Onyx searches them and uses the relevant parts. That is
  the closest thing to a shelf in any product here. `[verified:
  docs.onyx.app/overview/core_features/chat §Projects, 2026-12-08]`
- **Document Sets** group connectors into filters for users and Agents, available in
  all editions. They are for connector documents, not user uploads; the book corpus
  would be Projects, not Document Sets. `[verified:
  docs.onyx.app/admins/managing_features/document_sets, 2026-12-08]`
- **The User Library / Project files** are processed and stored locally; the File
  connector and the user-upload path both index. The per-file token limit is 200k
  by default in the admin file settings, and Projects' own per-file limit was
  raised to 100k with `SKIP_USERFILE_THRESHOLD`; a 300-page book can exceed 100k
  tokens, so a few books may be uploaded but **skipped from indexing**. That is a
  real corpus question, not a UI one. `[verified: docs File Attachment Size Limit,
  changelog Projects Token Limits, 2026-12-08]`
- **The REST API** is the most complete of the shortlist: `/chat/send-chat-message`
  accepts a `project_id`, file descriptors and document-set filters, and the same
  session/key covers ingestion and chat. **The service-account key an external
  project needs is Business-plan only**; on Community the API answers a browser
  session, which is not a consumer contract. A `rag-books-set` equivalent is a
  script against documented endpoints only if the key exists. `[verified:
  docs.onyx.app/developers/guides/chat_new_guide; trial, 2026-12-08]`
- **Retrieval** is hybrid search + an agent harness, with citations and deep
  research. It is not a LightRAG-style entity graph, and Onyx does not declare an
  ontology; the cross-book question is still better answered by the dormant graph.
  `[verified: README feature list, 2026-12-08]`
- **The login** is required for Projects; anonymous chat exists as a separate
  admin option but cannot create Agents or change settings, so it is not the shelf
  path. The D41 cost is the same as LibreChat's, with a heavier stack behind it.

The reason it was rejected at the standing budget is not capability but **shape**:
a two-core, four-thread NUC with an 8 GB stack budget is not the machine Onyx is
sized for. The owner has raised that budget to 16 GB for the trial, so the question
the trial answers is whether the shape is workable, not whether the product is
good. It
would run on the host's 31 GB, but the declared budget is the fleet's judgement,
not a physical limit; raising it is a separate decision with its own consequences
(less RAM for the second stack, a slower index, thirteen containers to upgrade and
back up). The Lite mode is not a workaround: without the vector database it cannot
answer over a shelf, which is the whole job.

## Deploy

`home.example`, personal (D43), **on the raised budget (D59)**. Standard Docker
Compose: API server, web server, PostgreSQL, OpenSearch, Redis, object store and
legacy MinIO during the v5 migration, two model servers, background Celery workers,
code interpreter, MCP server and nginx — about thirteen services. With cloud
embeddings the model servers use less memory, but the documented floor is still
10 GB. Onyx Lite starts six services (API, web, PostgreSQL, nginx, code
interpreter, MCP) and disables RAG. `[verified: resourcing and configuration,
2026-12-08]`

## Update

Pin `v5.2.0`; pull, recreate, let the migrations run. The v5.0.0 upgrade is the
warning: it runs MinIO and SeaweedFS side by side, copies every file, and keeps a
rollback window; a failed upgrade means restoring Postgres, OpenSearch and the
object store together. Releases are frequent; a target with nobody watching should
not track them weekly. `[verified: docs Object Store Migration, 2026-12-08]`

## Backup and restore

State: PostgreSQL (metadata, users, connectors, API keys), OpenSearch (chunks and
vectors), the object store (uploaded file bodies — the only copy of them), Redis
(cache and sessions, rebuildable), model caches (rebuildable). The Helm docs say
plainly that the chart configures no backups for bundled services; no Docker
Compose backup procedure is documented in the pages read for this dossier. The
honest capture is **quiesced**:
stop the stack, snapshot every volume, start. Restore is the reverse; a partial
restore (Postgres without OpenSearch, or without the object store) loses documents
or attachments, which is why this scores lower than LibreChat's directory copy.
`[verified: docs Helm backup ownership table, 2026-12-08]`

## Declaration sketch

```
LAN_SERVICES["home.example"] += {protocol: "tcp", port: 8080,
                                 network: "10.20.30.0/24",
                                 reason: "Onyx behind its bundled nginx, bound
                                 8080->80; a single account, D41 LAN bind"}
HOST_ENV_FILES += {"service": "onyx", "path": "/srv/tools/onyx/env", "mode": "600"}
FLEET_CAPTURES += {"path": "/srv/tools/onyx/data", "kind": "quiesced",
                   "stop": "compose:/srv/tools/onyx",
                   "target": "home.example"}
```

The sketch passes `surface.py --validate` on paper. The trial is undeclared, so
none of it is written until adoption; the trial's env is an undeclared file under
`/srv/tools/onyx`. The env file must hold `POSTGRES_PASSWORD` (the template defaults
to `password`), the OpenRouter key and the encryption keys.

## Operability

`/health` is the liveness probe and `/health/ready` is readiness (it answers 503
when the request threadpool is saturated). Logs are container stdout; the stack has
many of them. Secrets are the env file and the encrypted connector credentials in
Postgres; the community edition stores connector secrets unencrypted, which is a
reason not to add connectors here. The default `POSTGRES_PASSWORD=password` in
`env.prod.template` must be replaced. Drift would report the permit, the capture and
the env mode; the stack is not a deployment and has no pusher. `[verified: docs
readiness probe, env.prod.template, security FAQ, 2026-12-08]`

## Security

`SECURITY.md` offers GitHub private vulnerability reporting and tracks the latest
release. The published history includes a critical cross-user OAuth-token leak via
the MCP server routes (patched in 4.0.0) and several IDORs in chat/file routes; all
are fixed in current releases, which is the G7 answer. The data-flow page says user
uploads are processed and stored locally; outbound traffic is the configured LLM,
search/crawler and optional tracing. The Community edition stores connector
credentials without encryption; this deployment would use no connectors, so the
surface is smaller. `[verified: SECURITY.md, security advisories, data-flow docs,
2026-12-08]`

## Trial (2026-12-08)

An **undeclared** loopback stack on `home.example`, project `onyx-trial`, image
`v5.2.0`, nginx on `127.0.0.1:3080`, no permit, no env declaration, no capture.
The project `triathlon` holds the six clean PDFs (the EPUB-only editions were out of
scope at the time; D61 restored EPUB the same day, after this trial); the answering
model is `google/gemini-4-hydrogen`, because
`google/gemini-2.5-flash` is no longer served by OpenRouter. The project instruction
is "answer only from the files; if they do not contain it, say so".

| | Onyx trial | AnythingLLM trial (2026-11-20) |
|---|---|---|
| idle/peak RAM | **~11.0 GiB across 12 containers after indexing** (background 3.3, OpenSearch 2.8, indexing model 1.5, inference model 1.4, API 1.2, rest ~1.0) | 521 MiB idle, 585 MiB peak |
| state on disk | **627 MB of volumes**, 33.5 GB of images total (Onyx images ~23 GB) | 48 MB for 7 docs |
| index | **~30 min for 6 PDFs / 0.88 M tokens / 1,980 chunks**, local `ibm-granite/granite-embedding-97m-multilingual-r2` on 4 threads | 29 s, remote embeddings |
| index cost | local embeddings, **$0**; chat spend not measured | cents |
| answer latency | **43.5 s** (specific), **95.2 s** (cross-book), **40.0 s** (refusal after instructions) | 1.3–2.8 s |
| answers | Q1 correct, 1 citation; Q2 correct, 3 citations, both books; Q3 **ungrounded by default** (0 citations, model memory), **grounded refusal after the project instruction** (1 citation) | Q1/Q2 grounded; Q2 half from memory; Q3 refused |

The latency comparison is indicative, not controlled: the AnythingLLM numbers used
`google/gemini-2.5-flash`, which OpenRouter has since retired, while the Onyx trial
uses `google/gemini-4-hydrogen` (a reasoning model). The answers are comparable; the
seconds are not a clean A/B.

The first upload rejected four of six PDFs: three for "more than 500 embedded
images" and one for the 200k-token limit. Setting `MAX_EMBEDDED_IMAGES_PER_FILE=0`
did **not** disable extraction — it rejected at "more than 0"; the working change
was the admin setting `image_extraction_and_analysis_enabled=false`, plus
`file_token_count_threshold_k=0`. That is a real first-run trap: a clean PDF with
many figures is refused until image extraction is turned off, and a long book is
refused until the token limit is lifted. After that, all six indexed.

The service-account gate is the important finding: the web session cookie works for
`/user/projects` and `/chat/send-chat-message`, but `POST /admin/api-key` answers
**402 "requires the Business plan"**, and the project's own `mint_api_key.sh` stops
at the Business-only group listing. A consumer project cannot authenticate the way
`rag-books-set` does with AnythingLLM's `/api/v1` key. Whether that is a blocker is
the operator's call, not a measurement.

## Risks

- **Host class.** The failure is not a setting: 10 GB minimum, 4 vCPU minimum,
  thirteen services. On a 2-core/4-thread NUC the index and OpenSearch will be slow
  even if the RAM is granted.
- **Backup complexity.** Postgres + OpenSearch + object store must be consistent;
  a directory copy is not enough, and no Compose backup is documented.
- **Upgrade cadence.** Weekly-to-fortnightly releases and a major v5 migration with
  an object-store copy; a target nobody watches is the wrong place for it.
- **Service-account API gate.** External consumers need a Business-plan key; the
  Community Edition offers a browser session, not a keyed contract. If D50's
  `/api/v1` consumer is required, this is a G1 failure, not a tuning problem.
- **Default grounding.** The default agent answered the absent question from model
  memory with no citations; the project instruction fixed it. A shelf that does not
  set that instruction will hallucinate confident answers.
- **First-run traps.** A clean PDF with many figures is refused until image
  extraction is off; a long book is refused until the token limit is lifted. Both
  are admin settings, not file defects.
- **Index and answer latency.** ~30 minutes for six PDFs and 40–95 seconds per
  answer on four threads; acceptable for a personal shelf, not for a chat that
  feels instant.
- **Login and enterprise gravity.** Projects need an account; the analytics and
  query-history exports that make a knowledge base auditable sit in the paid half.
- **No graph.** It is a strong RAG product, not the cross-book graph; LightRAG
  remains the graph lane.

## Alternatives

`selfh.st` does not list Onyx. Its nearest self-hosted siblings by tag are
**LibreChat** and **Open WebUI**; commercially it is closest to **Glean** (an
enterprise knowledge/context layer), not to a document chat. The directory's
`alternatives` field therefore has no Onyx mapping to quote.
`[reported: selfh.st directory, 2026-12-08]`

Why not LibreChat: it clears G8 and is a UI upgrade, but its document management
is a project file list, not Onyx's Projects + Document Sets + API. Why not Open
WebUI: it is lighter and has knowledge bases, but fails G1 as written. Why not
AnythingLLM: workspaces and a single container, but the interface and set
management are the complaint.

## Open questions

- Is the 8 GB stack budget a ceiling or a starting judgement? Onyx is a 12–16 GB
  decision, and the host has 31 GB; the answer is the operator's.
- **Is a keyed service API a requirement?** Onyx Community has the REST endpoints
  but not the Business-plan service account; if D50's consumers must call it with
  a key, Onyx fails G1 for that role. The trial's browser-session path is not a
  substitute.
- Does the shelf need Onyx's API and document sets enough to pay for thirteen
  services, or is a project file list enough? The trial's six PDFs indexed and the
  answers were grounded once the project instruction was set.
- Does the graph matter enough to keep LightRAG as a second lane even if Onyx wins
  the UI? Onyx is not a graph stack.

## Sources

- `api.github.com/repos/onyx-dot-app/onyx` — licence, stars, releases, advisories,
  2026-12-08.
- `raw.githubusercontent.com/onyx-dot-app/onyx/v5.2.0/LICENSE` and `SECURITY.md`.
- `docs.onyx.app/deployment/getting_started/resourcing` — Lite and Standard
  minimums, component table.
- `docs.onyx.app/deployment/configuration/configuration` §Onyx Lite — what Lite
  disables.
- `docs.onyx.app/overview/core_features/chat` §Projects and
  `docs.onyx.app/admins/managing_features/document_sets` — the document model.
- `docs.onyx.app/developers/guides/chat_new_guide` — project-scoped chat API.
- `docs.onyx.app/admins/advanced_configs/object_store_migration` and the Helm
  backup-ownership table — upgrade and backup shape.
- `selfh.st` directory — not listed; nearest siblings by tag, 2026-12-08.
