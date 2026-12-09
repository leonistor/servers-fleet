# LibreChat — the five questions before the decision

**Status.** The trial is running as an undeclared loopback stack on `home.example`:
`http://localhost:3080` through the Mac tunnel, admin panel `http://localhost:3001`.
The Project `triathlon` holds the six PDFs; the Agent `triathlon`
(`agent_VWcEF4d3ir61nmasvbMNa`) is the keyed one. Results are in
`librechat-trial-plan.md` § Trial results. This note answers the five questions in
the Inbox review; it does not repeat the trial record.

**Amendments, 2026-12-08.** EPUB is in scope — *"why not if available? we'll use
them, but not OCR pdfs"* (D61); PDF OCR stays out. And the Responses API's raw
`function_call_output` sources are *"the real value"* — that is the citation surface
the keyed contract is judged on, not a typed citations field.

## 1. Credits: model selection and `:floor`

**`:floor` is a routing variant, not a different model.** Appending it
(`google/gemini-4-hydrogen:floor`) sorts that model's providers by price and makes
flex-tier endpoints eligible; it bypasses OpenRouter's default price/latency/
throughput routing. It does not change how many tokens a turn sends or receives.
`[verified: openrouter.ai/docs/guides/routing/provider-selection, 2026-12-08]`

**The bigger lever is the model and the tool loop.** The trial's own token counts, at
`google/gemini-4-hydrogen` prices ($1.50/M prompt, $7.50/M completion):

| Turn | Prompt | Completion | Approx. cost |
|---|---|---|---|
| Project Q1 | 21,712 | 2,153 | **$0.049** |
| Project Q2 | 79,844 | 5,152 | **$0.158** |
| Project Q3 | 3,635 | 1,079 | **$0.014** |
| Agent API Q1 | 181,765 | 2,629 | **$0.292** |
| Agent API, list the books | 6,524 | 1,209 | $0.019 |

The API Q1 is the outlier because the model ran **95 `file_search` calls** (135.8 s),
each round re-sending the growing context. A cap is a config decision, not a model
one: `endpoints.agents.recursionLimit` defaults to 50 with
`maxRecursionLimit` 100, a per-agent "Max Agent Steps" overrides it, and the
Responses API accepts `max_tool_calls`. An instruction such as "search at most three
times, then answer or refuse" also helps. `[verified: agents object structure doc,
2026-12-08; trial]`

Cheaper models for routine shelf Q&A, same token counts (OpenRouter list prices,
2026-12-08):

| Model | Prompt/M | Completion/M | API Q1 equivalent |
|---|---|---|---|
| `google/gemini-4-hydrogen` | $1.50 | $7.50 | $0.292 |
| `openai/gpt-5-mini` | $0.25 | $2.00 | $0.051 |
| `deepseek/deepseek-v3.2` | $0.28 | $0.42 | $0.052 |
| `qwen/qwen3.8-flash` | $0.15 | $0.47 | $0.029 |

The trade is caution and synthesis quality, not retrieval: the shelf's answers are
mostly short and evidence-bound. A practical shape is a **cheap default model** plus
one `modelSpecs` preset on `gemini-4-hydrogen` for hard cross-book questions, with
`:floor` on whichever model is chosen. Embedding spend is small (cents for six books);
OpenRouter's `/models` endpoint does not list its embedding prices, so that figure
comes from the invoices, not from an estimate here.

## 2. The RAG API, and EPUBs

**What the trial runs.** The RAG API is the `-lite` image (remote embeddings only)
with the env below; the full image is only needed for local embeddings.

| Variable | Value in the trial |
|---|---|
| `EMBEDDINGS_PROVIDER` | `openai` |
| `EMBEDDINGS_MODEL` | `baai/bge-m3` |
| `RAG_OPENAI_BASEURL` | `https://openrouter.ai/api/v1` |
| `RAG_OPENAI_API_KEY` | the OpenRouter key (shared env, 0600) |
| `RAG_PORT` / `RAG_API_URL` | `8000` / `http://rag_api:8000` |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | 1500 / 100 default; the trial also tried 4000 / 200 |
| `RAG_USE_FULL_CONTEXT` | default `false` (top-4 per file, not the whole file) |
| `PDF_EXTRACT_IMAGES` | default `false` |

`[verified: docs.librechat.ai/docs/configuration/rag_api and the running env,
2026-12-08]`

**PDF parsing is pypdf, not `unstructured`.** `get_loader` maps PDF to
`SafePyPDFLoader`; `unstructured` is installed but used for EPUB and the document
formats. That is why running heads and footers survive into chunks — the Q1 snag is
in the parser/chunker, not in the retriever. `[verified:
rag-api app/utils/document_loader.py in the running image, 2026-12-08]`

**EPUBs: yes in the RAG API, not yet through LibreChat.** The loader table has
`epub → UnstructuredEPubLoader`, `unstructured` 0.27.37 is installed, and the `/embed`
path accepts the file type. The trial's 5th-edition *Training Bible* EPUB, however,
was rejected by LibreChat's file route in 0.5 s, before any request reached the RAG
API (no `rag_api` log line at all). **The declared stack still rejects it
(2026-12-08):** `/api/files` answers HTTP 500 `Error processing file`; the endpoint's
default `supportedMimeTypes` does not include `application/epub+zip`. The corpus
therefore converts the EPUB to markdown, which is the searchable copy, and **EPUB is
not marked served as a direct upload**. The owner decided on 2026-12-08 to leave that
path blocked — the corpus conversion is enough. To admit it later, add
`application/epub+zip` to `fileConfig.endpoints.<endpoint>.supportedMimeTypes`; that
would be a separate stack decision. Where a book has both, the EPUB is the searchable
copy (no running heads)
and the PDF the reading copy. `[verified: running image and trial, 2026-12-08]`

**A markdown path exists but is not clean yet.** The agents file config accepts
`text/markdown`, and the prepared *Training Bible* markdown contains the base-phase
answer. Uploading it to the trial failed at embedding with an OpenRouter 422
("Input should be a valid string"), while the PDFs indexed. The prepared corpus is
the right input; the uploader needs a sanitizer or a different chunking pass before
it is a reliable route. `[verified: trial, 2026-12-08]`

The RAG API also exposes `GET /ids` (optionally by `entity_id`), which is enough for a
`status.py` adapter to ask which files are embedded. `[verified: rag-api
document_routes.py, 2026-12-08]`

## 3. Citations in the API

**Chat Completions returns no sources.** `POST /api/agents/v1/chat/completions`
returns `content` and `reasoning`; the `file_search` tool calls are not in the
response. A consumer gets an answer with no evidence. `[verified: trial, 2026-12-08]`

**The Responses API does carry them, raw.** `POST /api/agents/v1/responses` returns
`output` items of type `function_call` and `function_call_output`; each output is the
retrieved chunk list with `File: <name>`, `Relevance: <score>` and `Content: <text>`.
The final `message.content[].annotations` is always `[]`. So the sources are **in the
API response**, but as tool output, not as a normalized citation object. A consumer
can parse them; the shape is not a contract and can change with the beta.
`[verified: trial with the agent key, 2026-12-08]`

**Upstream.** PR LibreChat-AI/LibreChat#14091 (open, updated 2026-10-01) preserves
Responses annotations on message metadata for the UI; it does not add them to the API
output. No issue or plan found for API-level citations. The docs call `/v1/responses`
"the interface LibreChat is building on going forward", and the Open Responses schema
has `annotations`, so a normalized field is plausible but not committed.
`[verified: GitHub search and the PR, 2026-12-08]`

**Consequence for the contract.** The owner's ruling, 2026-12-08: this is *"the real
value"* — the Responses API meets "sources in the API response" with a parser in the
consumer, and no typed citations field is required. Chat Completions stays unsuitable
for consumers that need evidence, so the consumer contract names the Responses API.

## 4. Using it in agentic work

The Agents API is OpenAI-compatible: base URL `https://<host>/api/agents/v1`, an Agent
API key, and the **agent ID as the model**. `GET /models` lists what the key can call.
`[verified: docs.librechat.ai/docs/features/agents_api, 2026-12-08]`

- **Pydantic AI**: `OpenAIModel("agent_VW…", provider=OpenAIProvider(base_url="…/api/agents/v1", api_key=…))`.
- **Mastra**: an OpenAI-compatible provider with `baseUrl: "…/api/agents/v1"`, `apiKey`; the model string is the agent ID.
- **smolagents**: `OpenAIServerModel(model_id="agent_VW…", api_base="…/api/agents/v1", api_key=…)`.

One agent per job is the natural shape: `triathlon-coach` with its own instructions
and file set, `brand-naming` with another. The same Agent is chattable in the UI, so
**an Agent can serve both the human and the API**; Projects are the alternative UI
shape and would duplicate the file set. On adoption, the app needs a LAN bind (D41
trusted LAN) or a tunnel; the admin panel stays loopback.

Two scoping facts matter before other projects consume it:

- **A key acts as the user, not the agent.** `POST /api/api-keys` creates a
  user-scoped key; anyone holding it can call every agent that user can reach.
  Per-consumer isolation means one LibreChat user per consumer plus a **Remote
  Access** grant on that agent, not a per-agent key. `[verified: docs, and
  `createAgentApiKey({ userId, name })`, 2026-12-08]`
- **Ingestion is UI or machine OIDC.** There is no documented Project-file API. The
  Management API (`POST /api/agents/v1/agents/{id}/files`, multipart with
  `tool_resource=file_search`) is scriptable but requires `managementApi` OIDC:
  issuer, audience and one `clientId → userId` per client. That is a real setup cost
  for a home fleet. `[verified: agents object structure doc, 2026-12-08]`

Agent Events (durable delivery with `Idempotency-Key`) and Background Responses are
there for workflows that hand work over and poll; ordinary Q&A does not need them.

## 5. What `rag-books-set` would need to do

The corpus stays the owner: `shelves.toml`, `prep.py`, `status.py`; the stack owns
the runtime and the state. If LibreChat is adopted:

1. **One Agent per shelf**, not Project + Agent. The Agent is chattable in the UI and
   callable through the API; its `tool_resources.file_search.file_ids` is the shelf.
   This avoids the duplication the trial plan flagged.
2. **Ingestion.** Either keep the UI upload for a small corpus, or add a
   `librechat.py` client that logs in for uploads (not a contract) or uses the
   Management API with OIDC (a contract, but needs an identity provider). The
   Management API's file route is the only documented scripted path.
3. **Preprocessing.** Strip running heads and footers before ingestion, or upload
   cleaned paragraph text. `prep.py` already produces markdown; it needs a sanitizer
   for the OpenRouter 422 and a check that no chunk is empty. This is the Q1 fix, and
   it benefits every stack.
4. **Status.** Replace the AnythingLLM `/api/v1` adapter with either the Management
   API file list or the RAG API's `GET /ids?entity_id=<agent>`; the second answers
   "is it embedded", which is what `status.py` compares.
5. **State and backup.** The trial's `/srv/tools/librechat/data` (Mongo, pgvector,
   uploads, logs) is the quiesced capture on adoption; the env file (OpenRouter key,
   JWT/CREDs secrets, Mongo URI) stays 0600 and is captured by path and mode. The
   trial's `docker compose down -v` rollback becomes a declared stack's retire
   procedure.
6. **Exposure.** App on a LAN port with a permit (D41); admin panel loopback only;
   keys in `~/.config/rag-books-set/env` for consumers; per-consumer users if
   isolation is needed.

Scale is not a problem: 3,640 chunks for six books is ~600 per book, so 61 books is
~37k chunks and roughly 1 GB of pgvector at this chunk size; six PDFs indexed in
~5.3 min on the trial's remote embeddings.

## What this leaves open

- **Q1** is a `prep.py`/ingestion task, not a LibreChat blocker — the owner's own
  reading.
- **Citations**: settled. The Responses API's raw `function_call_output` items are
  the accepted source surface — *"the real value"*; Chat Completions has none, and no
  typed field is required.
- **EPUB**: in scope (D61). The stack must admit EPUB for `file_search` before the
  corpus can rely on it; the RAG API already parses it.
- **Cost**: cap the agent's search loop before the corpus grows; choose a cheap
  default and `:floor` the model, keep `gemini-4-hydrogen` for hard synthesis.
