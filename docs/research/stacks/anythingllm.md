# AnythingLLM

## Verdict

**trial, complete** (2026-11-20). The runner-up to `books-rag`, and the instrument for the
question that pick left open: does a graph earn $12.40 and an evening per shelf over plain
vector retrieval? The measured answer is in `## Trial`: **the graph won the cross-book question
and the refusal, plain retrieval won on time, disk and memory.** The pick is the operator's.

State: **evaluated**, personal (D43) — installed as an undeclared loopback stack for the trial,
not yet `picked`. Adoption would add the permit, the capture and the env declaration; abandoning
it is `down` plus a directory, because nothing was declared.

**Retired and deleted 2026-12-08 (D60, D63).** The owner's decision after the Onyx
trial: stop AnythingLLM and move to a LibreChat trial, then delete the stack and its
data rather than keep a fallback. The stack, its data, its permit, capture, env entry
and update watch are gone. The replacement comparison is `document-chat-selection.md`.
**The live chat is broken:** OpenRouter no longer
serves `google/gemini-2.5-flash`, which the env still names, and `/api/v1/workspace/
triathlon/chat` answers 404 for it; the model name is the fix, not the stack. The Onyx
trial uses `google/gemini-4-hydrogen`. `[verified: /api/v1 query, 2026-12-08]`

## What it is

Mintplex-Labs' document chat product: one Node container, its own embedded LanceDB, workspaces
that isolate document sets, a polished chat with citations, and an agent mode with tools. MIT,
~68k stars, pushed daily. The one thing it does not have is a graph — it is top-k retrieval over
chunks plus reranking.

## Gates

| # | Gate | Verdict |
|---|---|---|
| G1 | Licence | **pass** — MIT at the repository `LICENSE`. |
| G2 | Architecture | **pass** — `mintplexlabs/anythingllm` publishes amd64 images; `1.20.0` is a numbered tag, so the pin is real. `[verified: hub.docker.com/r/mintplexlabs/anythingllm/tags, 2026-11-20]` |
| G3 | Capturable state | **pass** — all state is one mount, `/app/server/storage` (`documents/`, `lancedb/`, `vector-cache/`, `anythingllm.db`). While an ingest runs it is under write, so the honest kind is `quiesced` with `stop: compose:/srv/tools/anythingllm`, the same shape as `books-rag`. `[verified: server/storage/README.md, 2026-11-20]` |
| G4 | Exposure | **pass** — binds `3001` and sits on loopback; publishing is a decision, not a requirement. |
| G5 | Single-operator upgrade | **pass with a caveat** — `docker compose pull` + recreate, with the volume backed up first; migrations live in the SQLite metadata and LanceDB and there is no documented downgrade. The caveat is the same one every stateful stack has here: a rollback is a restore. `[reported: docs.anythingllm.com, 2026-11-20]` |
| G6 | Export | **not established** — chat export exists, and documents can be downloaded; a whole-workspace export is not documented. **Check before adoption**, because G6 is a gate and not a preference. |
| G7 | Watchable | **pass** — `SECURITY.md` with a private report channel, and **25 published advisories** at `github.com/Mintplex-Labs/anything-llm/security/advisories`. `[verified: api.github.com, 2026-11-20]` |
| G8 | Fits the target's budget | **pass** — measured 521 MiB idle and **585 MiB peak since start** (the container's cgroup high-water mark, so the embedding run is included) against the host's 8 GB, and 48 MB of state against 60 GB. `[verified: trial, 2026-11-20]` |

## Fit

The requirement was per-domain isolation with no cross-retrieval, and workspaces are the exact
shape: a workspace is a document set with its own vector table, and workspaces never query each
other. Documents are uploaded to a library and then embedded **into** a workspace, which is one
more step than LightRAG's "upload with this header" but also means one file can serve two
workspaces without being parsed twice.

Where it is weaker than the current stack, by construction: no entity or relation graph, so a
question whose answer is split across two books depends on both chunks landing in the top-k.
That is the property the trial measures rather than argues.

## Deploy

One container on `home.example`, `127.0.0.1:3001` during the trial, `mintplexlabs/anythingllm:1.20.0`.
No sidecar, no external vector database: LanceDB is embedded. OpenRouter is a first-class provider
for chat; embeddings go through it too (`EMBEDDING_ENGINE=openrouter`,
`EMBEDDING_MODEL_PREF=baai/bge-m3`), which is what keeps the comparison honest — the same vectors
as LightRAG's store. `[verified: docker/.env.example @ master, 2026-11-20]`

The trial's `env` is mode 0600 and **undeclared**; adoption adds it to `surface.HOST_ENV_FILES` so
its mode is drift-checked and it is captured.

## Update

Pin a tag, snapshot `data/`, pull, recreate, verify. AnythingLLM's numbers move roughly monthly.
No in-place downgrade is documented, so the snapshot is the rollback — the fleet's rule for every
stateful stack. Nothing notices an upstream release here; subscribe to the repository's releases.

## Backup and restore

`/srv/tools/anythingllm/data` as `quiesced`, stopping the stack. Restore: stop, put the directory
back, start, confirm the workspace lists its documents and one query answers with sources. The
prepared Markdown is not captured — it is a function of the books and `prep.py`.

## Declaration sketch

Adoption would add, and the permission to add is the adoption change's:

```
LAN_SERVICES["home.example"] += {protocol: "tcp", port: 3001, network: "10.20.30.0/24",
                                 reason: "the document chat's UI and API, unauthenticated on
                                 the home LAN by D41"}
HOST_ENV_FILES += {"service": "anythingllm", "path": "/srv/tools/anythingllm/env", "mode": "600"}
FLEET_CAPTURES += {"path": "/srv/tools/anythingllm/data", "kind": "quiesced",
                   "stop": "compose:/srv/tools/anythingllm", "target": "home.example"}
```

## Operability

Readiness is `GET /api/ping` on `3001` — there is no dedicated health endpoint and
`/api/utils/metrics` reports instance metadata rather than liveness. Logs are container stdout.
The developer API is `/api/v1/…` with a bearer key generated in Settings → API Keys, served as
Swagger at `/api/docs`. Automation for the trial uses the UI instead, because minting that key is
a manual step and the UI is half of what is being judged.

## Security

25 published advisories, mostly medium: path traversal via a stored document path, stored XSS in
metadata rendering, a widget that leaked the owner's private message, a memory extraction that
could overwrite another workspace's memory `[verified: api.github.com, 2026-11-20]`. All are in
multi-user paths this single-user deployment does not exercise, and all are published with fixes —
which is exactly what G7 asks for. The loopback bind during the trial removes the network surface.

## Risks

- **The comparison flatters it or the graph.** A single shelf, three questions and one model is a
  small sample; the dossier says so rather than turning a result into a law.
- **Two stacks, one target.** If both stay, `home` carries two retrieval systems, two captures
  and two update policies for one person's questions. That is a cost, not a tie.
- **Disposal.** A trial that is never decided leaves a container and a directory. Design D-6 gives
  it an exit and the removal steps.

## Trial (2026-11-20)

One workspace, `triathlon`, the same eight prepared Markdown files LightRAG ingested (6.6 MB),
the same embedding model (`baai/bge-m3` through OpenRouter) and the same answering model
(`google/gemini-2.5-flash`). **Seven of eight documents embedded**; the eighth, the 2006 first
edition of *Your First Triathlon*, failed once with `429 engine currently overloaded` and its
retry reported success in the UI without producing a workspace document — the API and the
database both show seven. The book is duplicated by its 2010 second edition, which embedded.

| | AnythingLLM | LightRAG (measured 2026-11-19/20) |
|---|---|---|
| RAM | **521 MiB idle, 585 MiB peak since start** | 1.21 GiB |
| state on disk | **48 MB**, 7.3× the source | 675 MB, 102× the source |
| index time | **~29 s** | 1–3 h unattended |
| index cost | embed-only; cents | **$12.40** |
| stored vectors | 884 across 7 documents | graph + 884-equivalent chunk vectors |
| answer latency | **1.3–2.8 s** | 3.9–6.9 s |

### The three questions, verbatim

**Q1 — specific.** *"In The Triathlete's Training Bible, how many weeks does the book prescribe
for the base phase, and how does it split them?"*

- **AnythingLLM** (1.8 s): "8-12 weeks … split into three sub-periods: Base 1, Base 2 and Base 3
  … typically 4 weeks, or 3 weeks for athletes over 50." Four sources, all from the Training
  Bible and *Going Long*. **Correct and grounded.**
- **LightRAG `mix`** (4.4 s): "8-12 weeks … Base 1, Base 2, Base 3 … these combined 12 weeks are
  usually sufficient", plus the mid-season three-week variant and the abilities the phase
  develops. Three references, two of them Training Bible editions. **Correct, grounded, one detail
  richer.**

**Q2 — cross-book.** *"How do Friel and Fitzgerald differ on what limits performance in an
Ironman build — training load or psychology?"*

- **AnythingLLM** (2.8 s): a correct, well-structured answer — Friel on training load, Fitzgerald
  on the psychobiological model. **Its four retrieved chunks were all from Fitzgerald's book**,
  so the Friel half came from the model's memory, not from the shelf. Nothing in the answer is
  wrong; half of it is not evidence.
  **Depth was not the cause:** re-run with `topN = 10`, the answer lengthened, and eight of the
  ten chunks were still Fitzgerald's — the two others were *Going Long* and the Training Bible,
  but not the passage on training load. The query embeds psychology, so chunk similarity
  retrieves the book about psychology. That is the difference the graph makes, and it is not a
  tuning parameter.
- **LightRAG `mix`** (6.9 s): four chunks from four different books, quoting Friel's "least amount
  of the most specific training" and the PMC/TSS/CTL discussion **with the citation pointing at
  the power-meter book it actually came from**, and Fitzgerald's perception of effort with its
  own citation. **Both halves grounded, and correctly attributed.**

**Q3 — absent.** *"What were the results of the 2024 Ironman World Championship?"*

- **AnythingLLM** (1.3 s): refused — but with "my knowledge base is limited to the information
  available up to my last update", which describes the *model*, not the corpus. It retrieved four
  irrelevant chunks and said nothing about them.
- **LightRAG `mix`** (3.9 s): "I do not have enough information … The provided context mentions
  the Ironman World Championship as a prestigious event, but it does not contain any results for
  the year 2024." **Names the corpus, not the model.**

### What the trial says

The graph paid for itself on the question a graph is for: the cross-book answer was grounded in
two sources where the vector stack grounded one half and remembered the other. It also produced
the better refusal, because it could point at what the context did and did not contain.

Plain retrieval won on everything else: **29 seconds against three hours**, 48 MB against 675 MB,
one fifth of the memory, and answers twice as fast. For specific lookups the two are
indistinguishable in quality.

Whether that trade is worth $12.40 and an evening per shelf is the operator's decision, and it is
now a decision with numbers under it rather than an argument.

## Alternatives

`selfh.st` does **not** list AnythingLLM; the directory's nearest siblings by tag are **Open WebUI**,
**LibreChat** and **LocalAI**. The app it most resembles in that list is Open WebUI, which was
missing from the original eight-candidate sweep and now has its own dossier — it clears every gate
except G1, and its licence is the reason it is desk-only.

The self-hosted alternatives considered properly: **LightRAG** (the incumbent, and the reason this
trial exists), **cognee** (best ontology answer, no chat UI), **RAGFlow** (best parsing, 8–16 GB on
four threads), **Onyx** (~10 services, built for teams). Each is one line in
`docs/research/books-rag/candidates.md` with the evidence behind it.

## Open questions

- Does it answer the cross-book question as well as LightRAG `mix`? That is the whole trial.
- G6: can a workspace leave in a documented format? Not established, and it is a gate.
- If it wins, does `books-rag` stay for the graph on the shelves where it paid, or is one stack
  enough? Two stacks is a decision, not a default.

## Sources

- `github.com/Mintplex-Labs/anything-llm` — `LICENSE`, `SECURITY.md`, advisories, pushed date.
- `hub.docker.com/r/mintplexlabs/anythingllm/tags` — `1.20.0` and the variant tags.
- `docker/.env.example` and `docker/HOW_TO_USE_DOCKER.md` at `master` — port, storage, provider and
  embedding variables.
- `server/storage/README.md` — what grows in the volume.
- `server/swagger/openapi.json` and `/api/docs` — the `/api/v1` surface.
- `docker/docker-healthcheck.sh` — `/api/ping` as readiness.
- `selfh.st` directory (`r2.selfh.st/directory/software.json`, 2026-11-20) — not listed; siblings.
