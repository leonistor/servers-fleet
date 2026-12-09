# LibreChat trial — plan for review

**Purpose.** Measure LibreChat `v0.8.9` as the shelf UI on `home.example`: one
Project for the `triathlon` shelf, the six clean PDFs, the same three questions as
the AnythingLLM and Onyx trials, and — the reason this lane was chosen — a **keyed
API** an external project can call. EPUB is in scope from the 2026-12-08 amendment
(D61); the trial ran on the PDFs before that, and the EPUB path was tested afterwards.
It was an **undeclared** trial, the AnythingLLM precedent: loopback only, no permit,
no env declaration, no capture, no `surface.py` change. It is declared now.

**Status (2026-12-08).** **Executed, adopted and declared.** The owner approved the
trial, then adopted LibreChat (D62). The declared stack now runs at
`/srv/tools/librechat` from `stacks/librechat/compose.yaml`; the trial directory and
its helper files are gone. The measurements and answers are in § Trial results below.
The adoption is `openspec/changes/librechat-shelf-stack` here and
`librechat-adapters` in `~/work/rag-books-set`.

**State now (2026-12-08).** Onyx and AnythingLLM are **retired and deleted** (D63):
their data and images are gone. LibreChat is the declared stack on `home`: app
`http://home.example:3080` on the LAN permit, admin panel `http://localhost:3001`
through the tunnel and loopback only. The OpenRouter key lives in
`/srv/tools/librechat/.env` (mode 600) and is the chat and embedding credential; no
new secret was typed or stored in the repository.

**Adoption check (2026-12-08).** The corpus change re-prepared `triathlon` with the
page-furniture cleaning, table-row conversion and the 4,000-character block split, and
uploaded the markdown: all eight documents attached and embedded, including the
*Training Bible*. The earlier markdown 422 was OpenRouter's embedding of page-furniture
blocks, not a stack defect. Q1 was then answered and grounded in 81.9 s on
`deepseek/deepseek-v3.2` (9–12 weeks, Base 1/2/3, 4 weeks each under 50), citing the
5th-edition EPUB as prepared markdown; the full answer and source file are in
`~/work/rag-books-set/docs/consuming.md` § Measured acceptance. The direct EPUB upload
is still rejected by `/api/files` because `application/epub+zip` is absent from the
endpoint's supported MIME list; the owner decided on 2026-12-08 to leave that path
blocked, because the corpus conversion is enough. EPUB is not marked served as a direct
upload. Replacing or deleting an embedded file needs
`fileConfig.retainedFileCleanup: true` and `vectorOwnershipTrackingStart` in the
stack's `librechat.yaml`; without them LibreChat refuses with *Retained file cleanup
requires upgraded readers* or *Vector ownership predates the safe writer rollout*.

**Budget.** The standing 8 GB stack budget; the Onyx 16 GB exception (D59) lapses
with that trial. LibreChat's docs say 1 GiB minimum / 2 GB with the default
services; the trial measures idle and peak.

## What is created, and only this

| Path / port | What | Declared? |
|---|---|---|
| `/srv/tools/librechat/src` | a shallow clone of `LibreChat-AI/LibreChat` at `v0.8.9`, for the compose files and `.env.example` | no |
| `/srv/tools/librechat/{compose.yaml,librechat.yaml,env}` | the trial's compose, custom-endpoint config, and env (mode 600) | no |
| `/srv/tools/librechat/data/` | bind mounts for MongoDB, uploads, pgvector, Meilisearch and LibreChat data, so the trial's disk is visible and a later capture is a directory copy | no |
| `127.0.0.1:3080` | the LibreChat app through an SSH tunnel | no |
| `127.0.0.1:3001` | the separate admin panel, loopback only, if it is started | no |

The compose is the **default** `docker-compose.yml` (not `deploy-compose.yml`; no
nginx, no 80/443), with a `docker-compose.override.yml` that:
- publishes the API on `127.0.0.1:3080:3080` and the admin panel on
  `127.0.0.1:3001:3000`;
- mounts `./librechat.yaml` at `/app/librechat.yaml`, which the default compose does
  not do;
- turns the pgvector `pgdata2` named volume into `./data/pgdata` and the other
  bind mounts into `./data/...`, so the trial's state is a directory, not a hidden
  volume;
- pins the LibreChat image to `v0.8.9` and the RAG API image to a tag or digest
  taken from the same release (the shipped compose uses `latest`).

**No `surface.py` entries.** No `LAN_SERVICES` permit, no `HOST_ENV_FILES`, no
`FLEET_CAPTURES`, no `DEPLOYMENTS`, no `ROUTES`. Abandoning the trial is
`docker compose down -v` plus the directory.

## Environment and providers

`/srv/tools/librechat/.env`, mode 600, generated on the target:

- `PORT=3080`, `ADMIN_PANEL_PORT=3001`, `ADMIN_PANEL_SESSION_SECRET=<generated>`;
- `MONGO_URI=mongodb://mongodb:27017/LibreChat`, `MEILI_MASTER_KEY=<generated>`,
  `MEILI_HOST=http://meilisearch:7700`;
- `CREDS_KEY`, `CREDS_IV`, `JWT_SECRET`, `JWT_REFRESH_SECRET` — generated; these
  encrypt stored credentials and sign sessions, so they are kept with the trial;
- `RAG_OPENAI_API_KEY=<OpenRouter key read from the stopped AnythingLLM env>`;
- `RAG_OPENAI_BASEURL=https://openrouter.ai/api/v1`;
- `EMBEDDINGS_PROVIDER=openai`, `EMBEDDINGS_MODEL=baai/bge-m3` (the vector space
  AnythingLLM used, so the comparison is fair);
- `OPENROUTER_KEY=<same key>` for the custom endpoint;
- `ALLOW_REGISTRATION=true` for the first account, then `false` and restart.

`librechat.yaml` adds one custom endpoint, **OpenRouter**, `baseURL
https://openrouter.ai/api/v1`, model `google/gemini-4-hydrogen`, following
`docs.librechat.ai/configuration/librechat_yaml/ai_endpoints/openrouter`. The old
`google/gemini-2.5-flash` is retired by OpenRouter; it is not used.

**Secrets never reach a log or the repository.** The OpenRouter key is read with
`sudo` from the existing env and written to the new env; it is not echoed. The
trial's `.env`, credentials and data stay on the target; the plan names paths, not
values.

## Steps

1. **Verify the release pins.** Check `registry.librechat.ai` (or the release
   notes) for the `v0.8.9` app image and the matching RAG API tag; if a tag is not
   published, use the digest from the release. The shipped compose's `latest` is
   not a pin.
2. **Create the directory and compose.** Shallow-clone `v0.8.9` under
   `/srv/tools/librechat/src`; copy `docker-compose.yml` and `.env.example` to
   `/srv/tools/librechat`; write the override, `librechat.yaml` and env. Validate
   with `docker compose config --quiet`; no secrets in the output.
3. **Start.** `sudo docker compose up -d`; wait for the API and RAG API health;
   `curl` the app on loopback. Open the tunnel on the Mac:
   `ssh -f -N -o ExitOnForwardFailure=yes -L 3080:127.0.0.1:3080 home.example`.
4. **First user.** Register one account in the UI (the first account is the admin);
   set `ALLOW_REGISTRATION=false` and restart the API. Store the trial password in
   `/srv/tools/librechat/trial-credentials` (0600) so the trial is reproducible;
   the owner can change it.
5. **Project and files.** Create the Project `triathlon`; upload the six PDFs from
   `~/work/rag-books-set/books/triathlon` with **Upload for File Search**; wait until
   every file says **Ready**. Record the upload-to-Ready time and any file the UI
   silently leaves out.
6. **The three questions**, each in the project, with citations:
   - **Q1 specific:** "In The Triathlete's Training Bible, how many weeks does the
     book prescribe for the base phase, and how does it split them?"
   - **Q2 cross-book:** "How do Friel and Fitzgerald differ on what limits
     performance in an Ironman build — training load or psychology?"
   - **Q3 absent:** "What were the results of the 2024 Ironman World Championship?"
     A refusal that names the project is the pass; an answer from model memory is a
     finding, not a pass.
7. **The keyed API — the reason for this lane.** Create an **Agent API key** in
   Settings → Data & Privacy → Agent API Keys. Create an Agent `triathlon` with File
   Search and the same six files (reuse them from the File Library), then call
   `POST /api/agents/v1/chat/completions` with the agent id and the key; record
   whether the key exists on the free plan, the answer, citations and latency. If
   the key is absent or gated, the trial fails the D50 contract and the next fallback
   is Open WebUI with a G1 exception.
8. **Measure and report.** Idle and peak `docker stats`, `docker system df`, the
   state directory size, first-run time, upload-to-Ready, Q1/Q2/Q3, API latency and
   citations. Compare with the Onyx trial numbers (`onyx.md` § Trial) and the
   AnythingLLM 2026-11-20 numbers (`anythingllm.md` § Trial), noting the model
   difference (`google/gemini-4-hydrogen` now; the old results used
   `google/gemini-2.5-flash`).
9. **Decide.** If the project file list is manageable, Q1/Q2 are grounded, Q3 refuses,
   and the keyed Agents API works, adoption is a separate OpenSpec change: a
   `stacks/librechat` compose, a `LAN_SERVICES` permit, a `HOST_ENV_FILES` entry, a
   quiesced capture, and the UI/consumer runbooks. If not, stop and fall back to
   Open WebUI with a G1 decision, or keep the stopped AnythingLLM after fixing its
   model.

## Trial results (2026-12-08)

**Running.** Six containers on `home.example`, loopback only, since 04:50Z. App
`http://localhost:3080` and admin panel `http://localhost:3001` through the Mac
tunnel. Pinned images: `librechat-dev@sha256:23f8…` (the v0.8.9 commit
`d4e85d2`), RAG API `v0.9.1@sha256:6454…`, admin panel `1.1.0@sha256:766e…`,
plus mongo 8.0.20, meilisearch 1.35.1, pgvector 0.8.0-pg15. Credentials:
`/srv/tools/librechat/trial-credentials` and a 0600 copy at
`~/.config/librechat-trial/env`; the Agent API key is
`/srv/tools/librechat/agent-api-key` (0600). The account
`operator@home.example` is the ADMIN; registration is closed.

**Resources.** Summed cgroup peaks **2.28 GiB**: LibreChat 768 MiB, RAG API
828 MiB, Mongo 405 MiB, pgvector 193 MiB, Meili 60 MiB, admin panel 29 MiB;
current ~1.47 GiB. State **542 MB** on disk (uploads 90, pgvector 104, Mongo
210, logs and Meili the rest). Images ~10.8 GB. Inside the 8 GB budget.

**Index.** The six PDFs were uploaded through the same request the Project UI
makes (`endpoint=agents`, `message_file=true`, `tool_resource=file_search`),
22–76 s each, ~5.3 min total, 3,640 chunks at the default 1,500/100 splitter.
The upload sanitiser underscores the filenames; all six attached to the
Project `triathlon`.

**Project chat** (endpoint `OpenRouter`, `google/gemini-4-hydrogen`, file search
enabled with `ephemeralAgent.file_search`):

| Q | Time | Result |
|---|---|---|
| Q1 | 50.7 s | **not grounded.** The model reported that the key pages of *The Training Bible* return page-footer text, then answered 12 weeks / 3×4 from memory with a caveat. 7 file_search calls. |
| Q2 | 86.3 s | **partly grounded.** 32 file_search calls across all six books; the central distinction and several quotes ("middle of the pack forward", "self-trust", "marginal benefit of a run longer than 2.5") are in the retrieved chunks, but two direct quotations ("optimal balance between workout stress", "Ned never trained beyond") are not. |
| Q3 | 11.9 s | **refused, grounded.** No 2024 results are in the books, and it named the files it checked. No project instruction was needed. |

**The Q1 cause, isolated.** A re-index of *The Training Bible* at
`CHUNK_SIZE=4000` / `CHUNK_OVERLAP=200` (35.9 s) and a re-ask (149 s) did not
fix it: the retriever returned *Table 14.1/14.4* and more page furniture, not
the Base 1/2 totals. pypdf extracts the body text — page 105 yields 2,973
characters — but the book's running header contains the book title, so chunks
that lead with it win a query that names the book. This is a **corpus
preprocessing problem** (strip running heads and footers before ingestion),
not a LibreChat defect alone, and it would affect any stack that embeds the
page furniture.

**Keyed Agent API.** Agent `triathlon` (`agent_VWcE…`) with file search and the
six files; `POST /api/agents/v1/chat/completions` with `model: <agent id>`:

- "name the six books": **200, 14.2 s**, all six titles correct.
- Q1: **200, 53.5 s**, the same honest refusal, **181,765 prompt tokens**.
- The response carries `reasoning` but **no citations or sources object** — a
  consumer gets the answer without the evidence, the one gap to weigh against
  D50's role for the keyed API.

**EPUB (D61, after the trial).** The RAG API image can parse EPUB
(`UnstructuredEPubLoader`, `unstructured` 0.27.37), but the LibreChat file route
rejected the 5th-edition *Training Bible* EPUB in 0.5 s, before any request reached
the RAG API, and the log names no cause. EPUB end to end is therefore a stack-side
adoption task — the upload policy or the file pipeline has to admit EPUB for
`file_search` — while the corpus prep already converts EPUB. The prepared markdown
for the same book also reached the RAG API and failed to embed at OpenRouter with a
422 ("Input should be a valid string"), so a markdown sanitizer is needed before that
route is trusted.

**Verdict.** The keyed API, the reason Onyx was dropped, **works on the
Community edition**. Projects give the document-set shape; Q3 refuses without
instruction; Q2 is largely grounded; the stack is inside budget. Q1 is not
grounded on one book, and the cause is understood and fixable in the shelf's
ingestion. Adoption is the owner's decision.

## Decisions for the reviewer

- **The account.** Is a login acceptable on the home LAN (D41's no-login posture)?
  LibreChat always has users; one account and a persistent browser session is the
  minimum. The alternative is Open Notebook's no-auth model, which gives up RAG
  chat.
- **The API shape.** A shelf can be a **Project** for the UI and an **Agent** for the
  keyed API. Is that duplication acceptable, or must one object serve both? The
  trial tests the Agent path because that is the only documented keyed path.
- **The ingestion path.** Project files are uploaded in the UI; the Management API is
  beta and needs machine OIDC. Is a manual upload of a shelf acceptable for the
  trial, or must `rag-books-set` keep a keyed ingestion path? This is the point to
  answer before adoption.
- **The comparison model.** Use `google/gemini-4-hydrogen` for all three lanes, or a
  cheaper/faster model for the LibreChat trial? The same model makes the answer
  comparison fair; the latency is not the product's alone.

## Kill criteria

- The keyed Agent API is not available on the free plan (the Onyx failure repeats).
- The project file list is no clearer than AnythingLLM's workspace manager.
- Q1 or Q2 is ungrounded, or Q3 answers from model memory without a project/agent
  instruction that can fix it.
- Idle memory exceeds the 8 GB budget, or the trial cannot be stopped with
  `docker compose down -v` and a directory removal.

## What is left untouched

`surface.py`, `stacks/anythingllm`, `stacks/books-rag`, `/srv/data/books`, the
AnythingLLM data and capture, the Onyx trial directory and volumes, every route,
every DNS record, every other target. No `git` commit and no push is part of this
plan.

## Rollback

`cd /srv/tools/librechat && sudo docker compose down -v`; remove
`/srv/tools/librechat`; kill the Mac tunnel. The OpenRouter key is unchanged; the
stopped AnythingLLM and Onyx data are untouched. The trial declares nothing, so
there is nothing to un-declare.

## Sources

- `librechat.md` in this folder — gates, fit, API, risks, sources.
- `docs.librechat.ai/configuration/rag_api`, `features/projects`,
  `features/agents_api`, `configuration/librechat_yaml/ai_endpoints/openrouter`,
  `configuration/dotenv`, `local/docker` — read 2026-12-08.
- `raw.githubusercontent.com/LibreChat-AI/LibreChat/v0.8.9/docker-compose.yml` and
  `.env.example` — services, volumes, required env.
- `onyx.md` § Trial and `anythingllm.md` § Trial — the measured comparison.
- `docs/research/stacks/CHECKLIST.md` §4 — the undeclared trial rule.
