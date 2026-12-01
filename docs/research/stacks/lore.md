# LORE

## Verdict

**trial** (2026-11-28). The only candidate that is at once MIT, light, graph-native, has a real
reading UI and an MCP door — and the only one whose extractor is written for fiction, which is
what the shelf corpus is not. One shelf answers that, at under $3.

State: **evaluated**, personal (D43) — nothing installed, nothing declared. A trial would be an
undeclared loopback stack on `home.example`, the AnythingLLM precedent; adoption would add the
permit, the capture and the env file.

## What it is

Jatin Roopchandani's self-hosted e-book reader: EPUB/PDF in, chapters and ~1,500-character chunks
out, one LLM request per chunk to extract entities and relationships, entity resolution over
Kuzu (graph) and LanceDB (768-d vectors), then cited answers over a graph walk — with a
spoiler cap per book and MCP so an agent can ask its own questions. Python/FastAPI, React, five
compose services (app, worker, one-shot migrate, Ollama, one-shot model pull), MIT, 203★,
3 contributors, v0.2.0, created 2026-08-23 and pushed the day this was written.
`[verified: github.com/Jatin-Roopchandani/LORE, docs/self-hosting.md, docs/how-it-works.md,
api.github.com, 2026-11-28]`

## Gates

| # | Gate | Verdict |
|---|---|---|
| G1 | Licence | **pass** — MIT at the repository `LICENSE`. `[verified: api.github.com/repos/Jatin-Roopchandani/LORE, 2026-11-28]` |
| G2 | Architecture | **pass** — `ghcr.io/jatin-roopchandani/lore`, built for linux/amd64 and linux/arm64, pinned with `LORE_VERSION` to a version tag (`latest` and `edge` exist and are the ones not to use). Only `v0.2.0` is tagged so far. `[verified: docs/self-hosting.md, .env.example, api.github.com/tags, 2026-11-28]` |
| G3 | Capturable state | **pass with one compose change** — everything is the `lore-data` volume: `lore.db` (SQLite: catalog, **all chunk text**, jobs, the Gemini ledger), Parquet extraction artifacts, `kuzu/`, `lancedb/`, `secrets.env`. The app and the worker both write, so the honest kind is `quiesced` with `stop: compose:/srv/tools/lore`. Upstream ships a named volume; the fleet's shape is a bind mount (`/srv/tools/lore/data:/data`), which is a one-line change to the compose file. `[verified: docs/self-hosting.md §Backups, docker-compose.yml, 2026-11-28]` |
| G4 | Exposure | **pass** — one published listener, `:8080`, and `LORE_BIND=127.0.0.1` keeps it on loopback; publishing on the LAN is a D41 permit, not a requirement. `[verified: .env.example, 2026-11-28]` |
| G5 | Single-operator upgrade | **pass with a caveat** — `docker compose pull` + recreate; a `migrate` service brings the schema up before the app starts; `LORE_VERSION` pins. No downgrade is documented, so a failed upgrade is a restore. `[verified: docs/self-hosting.md §Upgrading, 2026-11-28]` |
| G6 | Export | **not established** — backup/restore of the volume is documented; export of a library, the graph or the chat history is not. A gate, so it needs an answer before adoption, exactly as AnythingLLM did. `[verified: docs/self-hosting.md, docs/guide.md, 2026-11-28]` |
| G7 | Watchable | **pass with a caveat** — `SECURITY.md` with a private report channel; **zero published advisories**, which at three months old is unknown rather than clean. `[verified: api.github.com/repos/…/security-advisories, empty, 2026-11-28]` |
| G8 | Fits the target's budget | **pass** — 4 GB free, 8 GB comfortable, no GPU when the model is remote; ~10 GB of images (8.5 GB of that is the bundled Ollama) and 50–200 MB per processed book. Against `home`'s 8 GB / 60 GB stack budget, and the host measured today at 29 GB free RAM and 869 GB free on `/srv/data`. `[verified: docs/self-hosting.md §Requirements; ssh home.example, 2026-11-28]` |

## Fit

**It is a fine fit for the graph and a poor fit for the corpus, and the trial exists to size the
gap.** The extraction prompt opens "You extract a knowledge graph from a passage of a **novel**";
the entity kinds are `Character`, `Place`, `Faction`, `Object`, `Concept`, `Event`; the ten
preferred predicates are `ALLEGIANCE_TO`, `MEMBER_OF`, `LOCATED_IN`, `POSSESSES`,
`INTERACTS_WITH`, `OPPOSES`, `LOVES`, `KILLS`, `BECOMES`, `EXPERIENCES`; and around them sit
front/story/back-matter classification, a per-book reading-progress prefilter, series and
"worlds". `[verified: lore/extract/prompts.py, lore/extract/schemas.py, docs/how-it-works.md,
2026-11-28]` On branding, triathlon, coaching and social-media books, some of that transfers
(`Concept`, `Object`, `LOCATED_IN`, `EXPERIENCES`) and the relational core does not: the questions
we ask are "what does this book say about X, against what that one says", not "who betrays whom
before chapter nine". The spoiler machinery is dead weight here.

Two shape facts matter more than the prompt:

- **Ingest takes EPUB/PDF only** — `upload_check` sniffs magic bytes and refuses anything that is
  not an EPUB or a PDF. The prepared Markdown in `~/work/rag-books-set` (D50) cannot be fed in;
  LORE would re-parse the originals with `ebooklib`/PyMuPDF, where `prep.py` used
  `pdftotext -layout` precisely because it kept tables. That is a real regression risk for the
  table-heavy shelves, and it is measured by the trial or not at all.
  `[verified: lore/ingest/upload_check.py, 2026-11-28]`
- **One library per person, not one corpus per fleet.** D50 keeps AnythingLLM a LAN-only
  resource that other projects consume over `/api/v1` with one developer key. LORE's integration
  surface is **MCP** (`lore mcp`, stdio or HTTP) and a web app with accounts — an agent door, not
  a documented consumer API. Whether a "world" isolates a shelf the way a workspace does is **not
  established**.

So LORE is a candidate for the *reader* role — the thing the operator opens and asks — and not
yet a candidate for the shared-corpus role the other two stacks already fill.

## Deploy

**`home.example`, undecided and undeclared during a trial.** It is the declared personal-stacks
target (D40), it holds the shelf originals at `/srv/data/books`, it runs the incumbent
AnythingLLM, and CHECKLIST §4's narrow exception applies: the footprint is what a trial measures,
and a footprint on another host is a claim about a host the stack will never run on.

`router.example` is the wrong answer twice over:

- **It is not a fleet target** — D23 rejected it as a host because it is a laptop that may be
  absent, and it is now the fast-scrape egress box, whose two SOCKS listeners are unauthenticated
  on the LAN and deliberately outside `surface.py`. Nothing there is captured, drifted, backed up
  or observed; LORE's state is exactly the kind that must be captured.
  `[verified: docs/BRIEF.md D23, docs/runbooks/huawei-egress.md, 2026-11-28]`
- **It has less to give** — measured today: 16 threads but 15 GB RAM with **0 GB available**,
  Pop!_OS, Docker 29.10.1, up 3 days. `home` measured 29 GB free and 869 GB free on
  `/srv/data`. `[verified: ssh, 2026-11-28]`

Runtime: `ghcr.io/jatin-roopchandani/lore:0.2.0`, `lore` + `worker` + `migrate` + `ollama`
(+ one-shot `ollama-pull`), bound `127.0.0.1:8080` during the trial, data at
`/srv/tools/lore/data`, embeddings local (`nomic-embed-text`, 768-d). The model is chosen in the
admin UI or from the environment; the key is encrypted into the volume, so an `env` file at
`/srv/tools/lore/env` (0600) carries `LORE_LLM_BASE_URL`, `LORE_LLM_MODEL` and
`LORE_LLM_API_KEY` and nothing is typed into a UI that a capture would not hold. A provider saved
on the admin page wins over the environment, so it is one or the other, not both.

**OpenRouter works, through the "local model" door.** `provider = "openai_compatible"` takes any
chat-completions base URL, so `https://openrouter.ai/api/v1` plus a model id and a key is the
whole configuration; it sends `response_format: json_schema` strict, falls back to `json_object`
if the server answers 400, and validates every reply against the pydantic schema either way. It is
refused in multi-user mode and allowed in self-host mode, which is the Docker default.
`[verified: lore/inference/providers/openai_compatible.py, factory.py, 2026-11-28]` What is
Gemini-only and would not come along: the request ledger and daily-quota patience, the model
cascade, and `lore disambiguate`, which reads `GEMINI_API_KEY` alone. None of it is on the ingest
path; the surname resolver just stays under-merged.

### What an ingest would cost

LORE ships its own estimator: **1,200 input and 500 output tokens per chunk**, times 1.5 for the
later stages, on ~1,600-character chunks — about 420 chunks for a 100,000-word novel. Its own
docstring says the number is an estimate, not a measurement, on Claude and OpenAI.
`[verified: lore/inference/providers/estimate.py, 2026-11-28]`

Applied to the corpus the earlier research already measured (39.8 M characters ≈ 26,500 chunks;
`docs/research/books-rag/findings.md`), at OpenRouter list prices fetched today:

| model | $/M in · out | `brand-naming` (2.3 M ch) | `triathlon` (6.7 M ch) | whole corpus (39.8 M ch) |
|---|---|---|---|---|
| `openai/gpt-5-nano` | 0.05 · 0.40 | $0.60 | $1.74 | $10.35 |
| `google/gemini-2.5-flash-lite` | 0.10 · 0.40 | $0.74 | $2.14 | $12.74 |
| `anthropic/claude-haiku-5.5` | 0.10 · 0.50 | $0.85 | $2.48 | $14.73 |
| `deepseek/deepseek-v4.1-flash` | 0.05 · 0.57 | $0.79 | $2.31 | $13.72 |
| `qwen/qwen3.8-flash` | 0.15 · 0.47 | $0.95 | $2.78 | $16.52 |
| `google/gemini-3.1-flash-lite` | 0.25 · 1.50 | $2.42 | $7.04 | $41.79 |
| `openai/gpt-5-mini` | 0.25 · 2.00 | $2.99 | $8.71 | $51.74 |
| `google/gemini-2.5-flash` | 0.30 · 2.50 | $3.70 | $10.79 | $64.08 |

The sanity check is the shelf with a measurement under it: LightRAG on `triathlon` cost **$12.40**
with `google/gemini-2.5-flash` and its gleaning prompt; LORE's estimate for the same shelf and
model is **$10.79**. Same order of magnitude from two independent designs — which is the strongest
thing that can be said about an estimate of this kind.

Three things the table hides:

- **The bill is per chunk, and LORE cannot batch chunks to save money.** Sending several chunks in
  one request lost about two thirds of the relationships in its own eval, which is why it is one
  chunk per request. Cheapness comes from a short prompt (~800 characters plus the schema) and a
  cheap model, not from fewer calls.
- **Request count is the wall on a free key.** Gemini's free tier is 500 requests/day/model: the
  `triathlon` shelf is ~4,500 chunks, so a free-key trial is **nine days**, and the whole corpus
  is two months. On a paid OpenRouter key with `llm_concurrency = 4` (default is 1) a shelf is an
  hour.
- **Refusal, not profligacy, is the risk.** LORE validates every reply and dead-letters a chunk
  after one retry; a model that cannot hold the strict schema trades quality for a smaller bill.
  Its own eval favours a strong small model: Gemini 3.1 Flash Lite 81% supported relationships
  against a local 7B's 61%.

Per question, not per book: one embedding, one graph-search selection, one synthesis and one
faithfulness check over at most 12,000 characters — cents per hundred questions at any model in
the table.

## Update

`docker compose pull && docker compose up -d`; `LORE_VERSION=0.2.0` pins. `migrate` runs first and
the app refuses to start behind a failed migration. No downgrade is documented: snapshot the data
directory, pull, recreate, verify a query. Nothing in the fleet notices a release; subscribe to
the repository's releases (`v0.2.0` is the only one).

## Backup and restore

`/srv/tools/lore/data` as `quiesced`, `stop: compose:/srv/tools/lore` — the worker writes
Parquet artifacts and the graph during processing, so a live copy is torn. Attach the capture only
on adoption; while it is a trial, the directory is disposable. Restore: stop, put the directory
back, start, confirm the library lists its books and one question answers with citations. Restore
time on a shelf-sized library is minutes; `lore doctor` is the check. The originals stay at
`/srv/data/books` and are not captured (the Mac is the only other copy — unchanged by this
dossier).

## Declaration sketch

```
LAN_SERVICES["home.example"] += {protocol: "tcp", port: 8080, network: "10.20.30.0/24",
                                 reason: "the book reader's UI and MCP door, unauthenticated
                                 on the home LAN by D41"}
HOST_ENV_FILES += {"service": "lore", "path": "/srv/tools/lore/env", "mode": "600"}
FLEET_CAPTURES += {"path": "/srv/tools/lore/data", "kind": "quiesced",
                   "stop": "compose:/srv/tools/lore", "target": "home.example"}
```

The permit is only for a LAN bind; the trial's loopback bind declares nothing. `env` holds the
model address, model id and key — the same secret-by-path pattern as the other two stacks.

## Operability

Readiness is the image's own healthcheck, `GET http://127.0.0.1:8000/healthz`; logs are container
stdout (`json-file`, 10 MB × 3, so quiet by design); `lore doctor` inside the container checks the
database, Kuzu, LanceDB and Ollama. There is no metrics endpoint. `drift.py` would report the
listener if it were published without a permit, and the capture if the directory were missing —
nothing else, which is the price of a stack whose state is one directory.

## Security

No published advisories, one private report channel, three contributors. First-run bootstrap is a
one-time setup code printed to the log (10 attempts per 15 minutes per address) — whoever reads
the log creates the admin, which is fine on a single-operator box and is the reason the trial binds
loopback. Sessions are cookie-based, `Secure` exactly when `LORE_BASE_URL` is https. Everything
runs in Docker with no sign-up and no mail service; the only outbound traffic is the model
provider and the image pull. The one secret worth naming: API keys are encrypted into the data
volume with `LORE_KEY_ENCRYPTION_KEY`, which lives in `secrets.env` **in the same volume** — so a
capture contains the key and the key's envelope together, and the backup is as sensitive as the
OpenRouter key itself. Outbound calls send every chunk of every book to the provider; that is the
same trade the LightRAG stack already made.

## Risks

- **Unmeasured fit.** The extractor is fiction-shaped and the corpus is not; a shelf that produces
  entity soup would look like a cheap failure rather than a wrong tool. The trial is the answer.
- **Beta with one author.** 4,000+ server tests and CI on every push is more than most dossiers
  can show, but v0.2.0 means migrations and prompt semantics will move; the operator is on the
  upgrade treadmill with upstream.
- **Conversion regression.** Re-parsing originals in `ebooklib`/PyMuPDF instead of ingesting the
  prepared Markdown gives back some of what `prep.py` bought — tables first.
- **A third retrieval stack on one target.** AnythingLLM runs, `books-rag` is dormant, LORE would
  be a fourth directory. If it earns a place, something else should give one up.
- **Estimates, not measurements.** The cost table is LORE's own model, applied to our character
  counts. The trial's ledger replaces it.

## Alternatives

Not listed on `selfh.st`; the directory's nearest siblings by tag are the book/document-chat
stacks this repository already wrote up — **AnythingLLM** (no graph, and what runs today),
**LightRAG** (the graph incumbent, dormant by D44, no reading UI), **RAGFlow** (best parsing,
8–16 GB on four threads), **cognee** (best ontology, no chat UI), **PaperQA2** (science-PDF CLI,
no collections), **kotaemon** (stalled since May 2026), **Microsoft GraphRAG** (maintenance mode),
**Onyx** (~10 services for teams). LORE's distinguishing claim against all of them is the
combination: a graph *and* a reader UI *and* citations verified against the passage *and* an MCP
door, in one container plus an embedding server.

## Open questions

- **Does the novel-shaped extractor build a usable graph from instructional non-fiction?** The
  honest test is `brand-naming` (2.3 M characters, ~1,500 chunks, $0.75–2.40), then the three
  questions the AnythingLLM trial asked, verbatim, on the same shelf.
- **G6: can a library leave in a documented format?**
- **Shelf isolation:** is a "world" a shelf, and does a question stay inside it?
- **Consumer access:** is there a REST API, or is MCP the only door for `rag-books-set` and the
  other projects D50 names?
- **Strict `json_schema` through OpenRouter:** honoured, or a 400 and the `json_object` fallback?
  It changes extraction quality per model and therefore the model pick.
- **Chunking of code, tables and lists** at ~1,500 characters — the shelves that are dense in
  them are the ones D50's `prep.py` was built for.

## Sources

- `github.com/Jatin-Roopchandani/LORE` at `main`, 2026-11-28: `README.md`, `docker-compose.yml`,
  `.env.example`, `lore.toml`, `docs/self-hosting.md`, `docs/how-it-works.md`, `docs/guide.md`,
  `lore/extract/prompts.py`, `lore/extract/schemas.py`, `lore/ingest/upload_check.py`,
  `lore/inference/providers/{estimate,factory,openai_compatible}.py`.
- `api.github.com/repos/Jatin-Roopchandani/LORE` — stars, licence, pushed_at, contributors, tags,
  security advisories, 2026-11-28.
- `openrouter.ai/api/v1/models` — the prices in the table, 2026-11-28.
- `docs/research/books-rag/findings.md` and `docs/runbooks/books-rag.md` — the corpus measured
  (39.8 M characters, ~10 M tokens), the LightRAG shelf at $12.40, the prepared-Markdown decision.
- `docs/BRIEF.md` D23, D40, D43, D44, D50; `docs/runbooks/huawei-egress.md`.
- Local measurement: `ssh home.example` (4 threads, 31 GB RAM, 29 GB free, 869 GB on `/srv/data`,
  Docker 29.10.0) and `ssh router.example` (16 threads, 15 GB RAM, 0 available, 855 GB free),
  2026-11-28.
