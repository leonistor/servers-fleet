# Open WebUI

## Verdict

**reject — gate G1, as written** (2026-11-20). The licence is the Open WebUI License: BSD-3-Clause
verbatim plus a branding clause, and the project states plainly that it is **not OSI-approved**.
Every other gate clears in research, and the branding clause only binds above 50 end-users per 30
days — which this fleet never reaches — so **this rejection is a statement about the rule, not
about the software**. If the fleet decides that source-available licences with a non-binding
clause are admissible for personal stacks, re-run the desk pass with that decision in hand; the
rest of this dossier already answers the other seven gates.

State: **evaluated**, personal (D43) — and closed at a gate unless the licence rule changes.

## What it is

The most used self-hosted AI chat front end (~159k stars, releases every few days): a
conversation UI over OpenRouter, Ollama, or any OpenAI-compatible endpoint, with document
retrieval bolted into the same workspace. It is a platform rather than a document stack —
knowledge bases, models, prompts, channels, tools, MCP, sub-agents, an in-browser Python
runtime — where AnythingLLM is narrower and document-first.

## Gates

| # | Gate | Verdict |
|---|---|---|
| G1 | Licence | **fail** — Open WebUI License (BSD-3 + branding); the project states it is not OSI-approved. `[verified: docs.openwebui.com/license, 2026-11-20]` |
| G2 | Architecture | pass — amd64 and arm64 images, `:main` and `:slim`. |
| G3 | Capturable state | pass — everything under `/app/backend/data` (`webui.db`, uploads, `vector_db`); the project documents a stop-and-copy with a WAL checkpoint. |
| G4 | Exposure | pass — container listens on 8080, mapped to whatever the host wants; loopback fine. |
| G5 | Single-operator upgrade | pass — pull and recreate, pin for rollback, migrations are one-way. |
| G6 | Export | pass — per-user chat JSON, knowledge base as a zip, admin DB export. |
| G7 | Watchable | pass — private reports through GitHub security advisories, and **30 published advisories**. `[verified: github.com/open-webui/open-webui/security/advisories, 2026-11-20]` |
| G8 | Fits the target's budget | pass in research — `:slim` is 197 MB and ~300 MiB idle; the full `:main` is 1.62 GB because it carries PyTorch and SentenceTransformers. Not measured, because a G1 failure ends the dossier before a trial. |

## Fit

Retrieval is scoped to a knowledge base or to files attached to a conversation, with hybrid
BM25 + vector search and an optional cross-encoder reranker — richer retrieval than AnythingLLM's
top-k, and still no graph. The flow is "create a knowledge base, upload, attach it to a chat or to
a model default", so "pick a domain and talk" works, with one more step of indirection than a
workspace selector.

## Deploy

`ghcr.io/open-webui/open-webui:0.13.4`, one container, no sidecar: the default vector store is
local ChromaDB, and `:slim` defaults to PGVector, which would add a database. On this target the
`:main` image's PyTorch is wasted weight, but `:slim` plus an external embedder
(`RAG_EMBEDDING_ENGINE=openai`, `RAG_OPENAI_API_BASE_URL=https://openrouter.ai/api/v1`,
`RAG_OPENAI_API_KEY`, `RAG_EMBEDDING_MODEL=baai/bge-m3`) is the deployment that would make sense.
`[verified: docs.openwebui.com/getting-started/quick-start, 2026-11-20]`

## Update

Release cadence is measured in days, which is the opposite of what a target with nobody watching
wants: pinning a tag and reading the release notes is the rule, and the advisory history below is
the argument for not falling behind. Upgrade is pull-and-recreate with a volume tar as the
rollback; migrations are one-way.

## Backup and restore

Volume tar of `/app/backend/data` with the container stopped. The project documents the WAL
checkpoint, which is the same reasoning the fleet's `sqlite` capture kind exists for — but this
would be one directory holding a SQLite database and a vector store, so `quiesced`, not `files`.

## Declaration sketch

Not written: a G1 failure ends the dossier, and a sketch for a stack that may not be installed is
paperwork. For the record, the shape would be identical to `anythingllm`'s — loopback, then a
permit, an env file by path, and a `quiesced` capture.

## Operability

No health endpoint; readiness is an HTTP 200 on the root. Multi-user with roles and groups is
built in (which this fleet does not need and D43 would only want for third-party stacks). Logs are
container stdout.

## Security

**30 published advisories** in the last year, several high: token exchange after role revocation,
knowledge-base collaborators keeping access to removed files, cross-origin and XSS classes, an SSRF
redirect bypass, a tool-update privilege escalation `[verified: security advisories, 2026-11-20]`.
All are patched and published, so G7 passes — and the density is a maintenance signal: a stack on a
five-day release cadence whose advisories are that frequent is a stack you keep current or do not
run. For a single-user loopback deployment the exposure is small; for a third-party-facing one it
would be the deciding cost.

## Risks

- **Licence drift.** The project has already relicensed once (MIT/BSD history to the Open WebUI
  License). A personal deployment is unaffected; anything shared needs the clause read again.
- **Scope gravity.** It is a platform: channels, stacks, automations, code execution. Installed for
  document Q&A, it invites far more configuration than the question needs.
- **Advisory density** against a target nobody watches, on a days-long release cadence.

## Alternatives

`selfh.st` lists it as `open-webui` and its self-hosted siblings are **LibreChat**, **LocalAI**,
**OpenClaw** and **Basic Memory**; the products it replaces are the proprietary chat assistants.
`[reported: selfh.st directory, 2026-11-20]`

The alternative that matters is **AnythingLLM** — MIT, narrower, document-first, fewer advisories,
and therefore the one this fleet trials. LibreChat was not evaluated: it is a chat platform with
the same licence-and-scope trade, and the question under test is a graph against vector retrieval,
not a ranking of chat UIs.

## Open questions

- Does the fleet admit a source-available licence when the restricting clause never binds? That
  is a policy decision and it would open this dossier again; it does not affect the AnythingLLM
  trial, because AnythingLLM is MIT.
- If it were admitted, `:slim` plus OpenRouter embeddings is the deployment to measure — the
  `:main` image's embedded models are the reason its footprint is eight times larger.

## Sources

- `github.com/open-webui/open-webui` — `LICENSE`, `LICENSE_HISTORY`, stars, `v0.13.4` release
  (2026-11-17), security advisories feed.
- `docs.openwebui.com/license/` — the OSI statement and the 50-end-user branding threshold.
- `docs.openwebui.com/getting-started/quick-start/` — image tags, `:slim` at 197 MB, ports, compose.
- `docs.openwebui.com/getting-started/updating/` and `/tutorials/maintenance/` — upgrade, rollback,
  volume tar, WAL checkpoint.
- `backend/open_webui/retrieval/loaders/main.py` — the format map, including
  `application/epub+zip → UnstructuredEPubLoader`; `backend/open_webui/routers/retrieval.py` — the
  `RAG_*` variables.
- `docs.openwebui.com/features/workspace/knowledge/` — knowledge bases, attach flow, zip export.
- `selfh.st` directory (`r2.selfh.st/directory/software.json`, 2026-11-20) — siblings.
