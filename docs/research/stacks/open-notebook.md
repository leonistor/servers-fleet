# Open Notebook

## Verdict

**defer** (2026-12-08). The best document-set model of the light candidates and
MIT, but its notebook chat sends the selected sources whole — no retrieval — and
Ask is single-turn, so it cannot be the chat-over-a-shelf replacement. It is a
credible reader/notes companion, not the AnythingLLM replacement.

State: **evaluated**, personal (D43) — nothing installed, nothing declared.

## What it is

Luis Novo's self-hosted NotebookLM alternative: notebooks hold **sources** (PDFs,
URLs, text, audio/video), **insights** produced by transformations, and **notes**;
a chat panel talks over the sources you put in context, and an Ask page searches
the embedded knowledge base. Two services: SurrealDB and one container running the
Next.js UI, the FastAPI REST API and the background worker. MIT, ~42.6k stars,
pushed 2026-12-06, release `v1.16.0` on 2026-11-29.
`[verified: api.github.com/repos/lfnovo/open-notebook, 2026-12-08]`

## Gates

| # | Gate | Verdict |
|---|---|---|
| G1 | Licence | **pass** — MIT at the repository `LICENSE`. `[verified: api.github.com/repos/lfnovo/open-notebook, 2026-12-08]` |
| G2 | Architecture | **pass** — amd64 images on Docker Hub and GHCR, tagged `v1-latest`; the compose pins SurrealDB `v2`. The fleet would pin a `v1.16.0` tag or digest. `[verified: docker-compose.yml @ v1.16.0, 2026-12-08]` |
| G3 | Capturable state | **pass** — two bind mounts: `./surreal_data` (metadata, sources, insights, notes, chat checkpoints) and `./notebook_data` (uploaded files, generated audio). The project documents the stop-and-tar backup. `[verified: docs/1-INSTALLATION/docker-compose.md, 2026-12-08]` |
| G4 | Exposure | **pass** — UI 8502 and API 5055; both can bind loopback, or the UI can proxy the API with `API_URL` so only 8502 is published. `[verified: docs/1-INSTALLATION/docker-compose.md, 2026-12-08]` |
| G5 | Single-operator upgrade | **pass with a caveat** — `docker compose pull && up -d`; migrations run on start. Since 1.15.0 the stored provider keys use an encryption format older versions cannot read, so a rollback is the backup. `[verified: docs/1-INSTALLATION/docker-compose.md §Update, 2026-12-08]` |
| G6 | Export | **pass for this use case, with a caveat** — the sources are the fleet's own PDFs; notes and chats live in SurrealDB and are readable through the REST API. A whole-notebook export is not documented. `[verified: docs/3-USER-GUIDE, 2026-12-08]` |
| G7 | Watchable | **pass** — `SECURITY.md` with GitHub private vulnerability reporting; **10 published advisories**, including a critical Jinja2 SSTI remote-code-execution in transformations (patched 1.8.4), path traversal, SSRF and SurrealDB default-credential findings; the latest is patched. `[verified: github.com/lfnovo/open-notebook/security/advisories, 2026-12-08]` |
| G8 | Fits the target's budget | **pass in research** — the install guide asks for 4 GB of free RAM; two services against `home`'s 8 GB. Not measured. `[verified: docs/1-INSTALLATION/docker-compose.md §Prerequisites, 2026-12-08]` |

## Fit

The notebook is the best **document-set** shape in this sweep: a list of sources per
notebook with a processing state, a source viewer, per-source chat, insights, notes
and citations. It is the model the owner asked for when the complaint is "poor
documents sets management". The problem is the question the set is asked:

- **Notebook chat sends the selected sources whole.** Every source has a context
  level — *not included*, *insights only*, or *full content* — and the prompt
  contains all of it, every turn. There is no search step. The app warns when the
  prompt passes about 105,000 tokens and switches to a Large Context Model, but a
  shelf of six to eight books is millions of tokens; the chat cannot hold it.
  `[verified: docs/2-CORE-CONCEPTS/ai-context-rag.md, 2026-12-08]`
- **Ask is retrieval, but single-turn.** It plans up to five searches, vector
  searches the embedded chunks, writes partial answers and a final cited answer.
  It can be limited to notebooks, but there are no follow-ups; to continue you move
  the topic to chat. That is a research tool, not a conversation over a shelf.
  `[verified: docs/2-CORE-CONCEPTS/ai-context-rag.md and
  docs/3-USER-GUIDE/search.md, 2026-12-08]`
- **Source chat** is full text of one source, truncated to ~50k tokens. That is
  good for a single book, not for cross-book questions.
- **Citations are item-level** (`[source:abc123]`), not passage- or page-level, so
  checking a claim means opening the source, not jumping to the line.
- **PDF** is parsed by the default extraction engine; Docling is optional and is
  the heavy ML/OCR path. Clean PDFs do not need it. `[verified: docker-compose.yml,
  optional OPEN_NOTEBOOK_ENABLE_DOCLING, 2026-12-08]`
- **OpenRouter** is a first-class provider for both language and embedding models.
  `[verified: docs/4-AI-PROVIDERS/index.md, 2026-12-08]`
- **Auth** is off by default and can be a single password; there is no user model.
  That is the closest fit to D41 of any candidate, and the reason it is a good
  companion rather than a replacement.

So: if the job is "open a book, read it, ask about it, keep notes", this is the best
product here and it fits the host. If the job is "pick a shelf and chat across its
books", the chat architecture is wrong and no setting fixes it.

## Deploy

`home.example`, personal (D43), two services: `surrealdb` (rocksdb on
`./surreal_data`, port 8000 bound to `127.0.0.1` only) and `open_notebook` (UI 8502,
API 5055, worker inside). 4 GB free RAM. No external database, no model server; the
LLM and embeddings are remote (OpenRouter) or an optional Ollama. The UI can proxy
the API with `API_URL` so only 8502 is published. `[verified:
docker-compose.yml @ v1.16.0, 2026-12-08]`

## Update

Pin `v1.16.0`; back up both directories; `docker compose pull && up -d`; check
`/health` and one source. There is no documented downgrade after 1.15, so the
backup is the rollback. The release cadence is monthly-ish, with security releases
between.

## Backup and restore

Stop the stack and tar `surreal_data` and `notebook_data`; restart. The project
documents exactly this. Restore is the reverse; the app runs migrations on start.
There is no separate database dump: SurrealDB's rocksdb directory is the database.
`[verified: docs/1-INSTALLATION/docker-compose.md §Back up, 2026-12-08]`

## Declaration sketch

```
LAN_SERVICES["home.example"] += {protocol: "tcp", port: 8502,
                                 network: "10.20.30.0/24",
                                 reason: "the notebook UI, with the API proxied
                                 through API_URL; no password by D41"}
HOST_ENV_FILES += {"service": "open-notebook",
                   "path": "/srv/tools/open-notebook/env", "mode": "600"}
FLEET_CAPTURES += {"path": "/srv/tools/open-notebook", "kind": "quiesced",
                   "stop": "compose:/srv/tools/open-notebook",
                   "target": "home.example"}
```

The env file holds `OPEN_NOTEBOOK_ENCRYPTION_KEY` (not the public placeholder) and
optionally `OPEN_NOTEBOOK_PASSWORD`. Port 5055 stays on loopback.

## Operability

`GET /health` on 5055 answers `{"status":"healthy"}`; the UI does not expose a
separate health page. Logs are container stdout. Secrets are the env file and the
provider keys encrypted with `OPEN_NOTEBOOK_ENCRYPTION_KEY` in the database.
SurrealDB's default `root:root` is bound to `127.0.0.1`; keep it there. Drift would
report the permit, the capture and the env mode; no pusher.

## Security

`SECURITY.md` has GitHub private vulnerability reporting and a five-day
acknowledgement target. The advisory history is the risk to read: a **critical RCE**
through Jinja2 server-side template injection in transformations (1.8.4), arbitrary
file read/write via source creation and upload (1.8.4), an SSRF DNS-rebinding
bypass (1.15.1), a SurrealDB default-credential exposure (1.11.0) and a plaintext
provider-key log (1.15.0). All are patched in 1.15.1 or later; 1.16.0 is current.
The default is no auth, which is acceptable only on a trusted LAN or behind a
reverse proxy. `[verified: github.com/lfnovo/open-notebook/security/advisories,
2026-12-08]`

## Risks

- **Wrong chat model for the shelf.** This is the decisive risk: no retrieval in
  notebook chat, single-turn Ask.
- **No auth by default.** Fine under D41, not fine if the port ever leaves the LAN.
- **Security history.** Three critical/high classes in the last year, all patched;
  a single-user deployment reduces the blast radius but not to zero.
- **One user.** No accounts, no sharing; that is the intended shape.
- **No graph.** Same as every light candidate.

## Alternatives

`selfh.st` does not list Open Notebook. Its nearest self-hosted siblings by tag are
**LibreChat** and **Open WebUI**; its proprietary counterpart is **Google
NotebookLM**, which the README names explicitly. `[reported: selfh.st directory,
2026-12-08]`

Why not LibreChat: it has RAG over a project and a better API for consumers, but
its document-set model is a flat file list, and it needs a login. Why not Onyx:
the document management is even better, but it fails G8. Why not AnythingLLM: the
notebook/source model is what the owner asked for, but the chat is not RAG.

## Open questions

- Will per-notebook RAG chat or multi-turn Ask ship? That is the trigger to revisit;
  the dossier's verdict is otherwise stable.
- Is a reader/notes companion wanted at all, separate from the chat stack? If yes,
  this is the best of the light candidates.
- Do the notes and insights justify a second stack on `home`, or is one
  document chat enough?

## Sources

- `api.github.com/repos/lfnovo/open-notebook` — licence, stars, releases,
  advisories, 2026-12-08.
- `raw.githubusercontent.com/lfnovo/open-notebook/v1.16.0/docker-compose.yml` and
  `SECURITY.md`.
- `docs/1-INSTALLATION/docker-compose.md` — services, ports, 4 GB prerequisite,
  backup and update.
- `docs/2-CORE-CONCEPTS/ai-context-rag.md` — chat is full content, Ask is
  single-turn retrieval.
- `docs/3-USER-GUIDE/search.md`, `chat-effectively.md` — the user-facing behaviour.
- `docs/4-AI-PROVIDERS/index.md` — OpenRouter language and embeddings.
- `selfh.st` directory — not listed; nearest siblings, 2026-12-08.
