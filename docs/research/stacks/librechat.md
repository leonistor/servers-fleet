# LibreChat

## Verdict

**trial** (2026-12-08). The only candidate at once MIT, inside `home`'s 8 GB
stack budget, and a real UI upgrade over AnythingLLM; the trial measures whether
Projects fix the document-set complaint and whether the beta Agents API can
replace AnythingLLM's `/api/v1`. It is the operator's pick after the Onyx trial
(D60); the plan is `librechat-trial-plan.md` and **is not executed until the
operator reviews it**.

State: **evaluated**, personal (D43) — nothing installed, nothing declared. The
trial would be an undeclared loopback stack on `home.example`, the AnythingLLM
precedent.

## What it is

LibreChat-AI's chat platform: a React front end over any OpenAI-compatible
endpoint, with Agents, MCP, Projects, file search, multi-user auth and a separate
admin panel. It is not document-first. The document set is a **Project** (chats,
instructions and reference files) or an **Agent** (instructions, tools and files);
retrieval is the RAG API, a separate FastAPI service over PostgreSQL/pgvector.
MIT, ~47.9k stars, pushed 2026-12-07, release `v0.8.9` on 2026-11-17.
`[verified: api.github.com/repos/LibreChat-AI/LibreChat, 2026-12-08]`

## Gates

| # | Gate | Verdict |
|---|---|---|
| G1 | Licence | **pass** — MIT at the repository `LICENSE`. `[verified: api.github.com/repos/LibreChat-AI/LibreChat, 2026-12-08]` |
| G2 | Architecture | **pass** — amd64 images are published per release; the shipped compose uses `latest`, so the fleet pins `v0.8.9` (or a digest). `[verified: docker-compose.yml @ v0.8.9, 2026-12-08]` |
| G3 | Capturable state | **pass with one compose change** — MongoDB (`./data-node`), uploads (`./uploads`), Meilisearch (`./meili_data_v1.35.1`, derived), `librechat-data`, and the pgvector volume (`pgdata2`). The named volume becomes a bind mount, the LORE precedent, so the capture can see it. Quiesced with `stop: compose:/srv/tools/librechat`. `[verified: docker-compose.yml @ v0.8.9, 2026-12-08]` |
| G4 | Exposure | **pass** — the app listens on `${PORT}` (3080); the admin panel on 3000. Both can bind loopback; publishing is a `LAN_SERVICES` permit. `[verified: docker-compose.yml @ v0.8.9, 2026-12-08]` |
| G5 | Single-operator upgrade | **pass with a caveat** — pull + recreate; most schema changes run at startup, but the upgrade guide also lists explicit `npm run migrate:*` commands (agent permissions, terms timestamp), so the tag being crossed decides the steps. No downgrade is documented; the snapshot is the rollback. Releases are roughly six-weekly. `[verified: docs.librechat.ai/configuration/upgrade, 2026-12-08]` |
| G6 | Export | **pass with a caveat** — a conversation exports as JSON or PNG, one at a time; the File Library downloads files; a whole-instance export is not documented. `[verified: docs.librechat.ai/features/import_convos, 2026-12-08]` |
| G7 | Watchable | **pass** — `.github/SECURITY.md` with private reporting; **10 advisories published 2026-11-17 and patched in 0.8.9**, including a high LDAP denial-of-service and medium MCP-authorization, SSRF and shared-link findings. `[verified: github.com/LibreChat-AI/LibreChat/security/advisories, 2026-12-08]` |
| G8 | Fits the target's budget | **pass in research** — the docs state at least 1 GiB and 1 vCPU, and 2 GB with the default services. Inside `home`'s 8 GB; idle and peak are trial facts. `[verified: docs.librechat.ai/remote, 2026-12-08]` |

## Fit

The requirement is a shelf as a document set with good management and a chat that
uses it. LibreChat's shape is close, but with one fewer layer than AnythingLLM:

- **A Project** is a folder of conversations that share instructions and up to 50
  reference files by default (500 maximum). The files are indexed for file search;
  a chat in the project pulls the relevant passages. Files are uploaded once and
  can be chosen from the File Library by another project, so one book can serve two
  shelves without a second parse. `[verified: docs.librechat.ai/features/projects,
  2026-12-08]`
- **The File Library** is a single table with filters, preview, download, and a
  trash with a 30-day restore window. It is a better *inventory* than AnythingLLM's
  document list, and a worse *library* than a product with folders and per-collection
  chunk settings; there is no equivalent of a workspace-level retrieval knob.
  `[verified: docs.librechat.ai/features/my_files, 2026-12-08]`
- **Retrieval** is the RAG API's top 5 chunks per attached file, 10 overall, with
  citations. It is plain vector retrieval; there is no entity graph, and the
  graph question is not changed by this stack. `[verified:
  docs.librechat.ai/features/rag_api, 2026-12-08]`
- **An Agent** is the other document-set shape: instructions, tools, MCP, and a
  knowledge base of files that everyone who chats with the agent can search. A
  shelf as an agent is the shape the Agents API exposes to other projects.
- **PDF** is parsed by the RAG API (pypdf and `unstructured`); OCR is available but
  is not needed for the clean-PDF scope. `[verified:
  github.com/LibreChat-AI/rag-api/requirements.lite.txt, 2026-12-08]`
- **OpenRouter** is a custom endpoint in `librechat.yaml`; embeddings can use the
  same key through `RAG_OPENAI_BASEURL` pointed at OpenRouter, or a local Ollama
  embedding model. `[verified: docs.librechat.ai/configuration/rag_api,
  2026-12-08]`

The one D41 cost is the **login**: LibreChat always has users, the first registered
account is the admin, and registration can then be closed. It is one account and
the browser keeps the session, but it is a step the current stack does not have.
`[verified: docs.librechat.ai/configuration/dotenv §Registration and Login,
2026-12-08]`

The operational gap is **ingestion automation**. AnythingLLM's `/api/v1` is a
simple bearer key; LibreChat's documented external API is the **Agents API (beta)**:
OpenAI-compatible chat completions and responses for consumers, a Management API
for agents and their files using machine OIDC tokens, and no documented API for
Project files. A shelf-per-agent migration can be scripted; a shelf-per-project
migration is a UI upload until the Management API covers it. The trial has to answer
which shape is acceptable. `[verified: docs.librechat.ai/features/agents_api,
2026-12-08]`

## Deploy

`home.example`, personal (D43), as an undeclared loopback stack during a trial and
a `stacks/librechat/compose.yaml` on adoption. The default compose starts the API,
the admin panel, MongoDB, Meilisearch, the RAG API and PostgreSQL/pgvector; the
deploy compose adds nginx. Ports: 3080 for the app, 3000 for the admin panel.
Images pinned to `v0.8.9`; the RAG API image is a separate release and needs its
own pin. `[verified: docker-compose.yml @ v0.8.9, 2026-12-08]`

Memory: 2 GB recommended with the default services; the trial measures idle and
peak against the host. The RAG API uses the lite image with remote embeddings, so
there is no local model; that is the point of the lite image.

## Update

Pin the LibreChat release and the RAG API tag, snapshot the state, pull, recreate,
run the `npm run migrate:*` commands the upgrade guide lists for that tag, then ask
one question with a known answer. There is no documented downgrade, so the snapshot
is the rollback. The release cadence is roughly six-weekly, and the advisory history
argues for keeping up rather than freezing a tag for a year. `[verified:
docs.librechat.ai/configuration/upgrade, 2026-12-08]`

## Backup and restore

State: `./data-node` (MongoDB), `./uploads`, `./pgdata2` (pgvector), `./meili_data`
(derived conversation search), `./librechat-data`, and the env file. Capture
**quiesced** with `stop: compose:/srv/tools/librechat`; Meilisearch is derived and a
restore without it re-indexes. Restore: stop, put the directories back, start,
confirm the project lists its files and one query answers with sources. There is no
documented backup command; the directories are the backup, which is why the named
pgvector volume must become a bind mount first. `[verified:
docker-compose.yml @ v0.8.9, 2026-12-08]`

## Declaration sketch

```
LAN_SERVICES["home.example"] += {protocol: "tcp", port: 3080,
                                 network: "10.20.30.0/24",
                                 reason: "the document chat's UI, API and file search,
                                 authenticated by a single account; D41 permits the
                                 LAN bind"}
HOST_ENV_FILES += {"service": "librechat", "path": "/srv/tools/librechat/env",
                   "mode": "600"}
FLEET_CAPTURES += {"path": "/srv/tools/librechat/data", "kind": "quiesced",
                   "stop": "compose:/srv/tools/librechat",
                   "target": "home.example"}
```

The admin panel on 3000 stays loopback-only unless a second person needs it; 3080
is the only published port. The env file holds the OpenRouter key, the RAG
embedding key and the Mongo credentials, so it is captured by path and mode like
AnythingLLM's.

## Operability

`/health` is liveness and answers 200 while the process serves; `/readyz` is
readiness and follows Redis when Redis is deployed. With no Redis in this stack,
`/health` is the pusher check and `/readyz` is not needed. Logs are container
stdout; the app's logs also land in `./logs`. Secrets are the env file only. Drift
would report the LAN permit, the capture and the env mode; the stack is not a
deployment and has no pusher (`surface.NO_PUSHER`). `[verified:
docs.librechat.ai/configuration/redis, 2026-12-08]`

## Security

`.github/SECURITY.md` offers GitHub private vulnerability reporting and a 72-hour
acknowledgement target. The ten advisories published on 2026-11-17 are the useful
signal: a high (LDAP login with a non-string password stops the server), two
mediums on MCP authorization and SSRF, one medium on shared-link permission
enumeration, and several medium account/2FA issues; all are patched in 0.8.9.
`[verified: github.com/LibreChat-AI/LibreChat/security/advisories, 2026-12-08]`

Registration is open by default and the first account becomes the admin; a LAN
deployment must register one account and then set `ALLOW_REGISTRATION=false`.
There are no default credentials. The image comes from `registry.librechat.ai`;
signing is not established. Outbound traffic is the configured LLM and embedding
endpoints; Meilisearch analytics are disabled in the shipped compose. The
dependencies are a Node API, a React client, the RAG API, MongoDB, Meilisearch and
PostgreSQL — a larger surface than AnythingLLM's one container, which is the price
of the UI.

## Risks

- **The trial may not fix the complaint.** Projects are one flat file list per
  project, and the File Library is an inventory rather than a document library. If
  the complaint is "I want folders, per-set chunking and a retrieval inspector",
  LibreChat is simpler than AnythingLLM, not richer.
- **Ingestion automation is beta.** The Agents API is marked beta; the Management
  API needs machine OIDC and a configured client. The existing `upload.py` does not
  map one-to-one, and a shelf-per-project path is a manual upload.
- **Login friction.** AnythingLLM is unauthenticated on the LAN; LibreChat is not.
  One account is a small cost, but it is a D41 change in practice.
- **No downgrade.** Schema changes and the explicit migration scripts are one-way;
  a failed upgrade is a restore.
- **Retrieval is not better.** It is the same top-k vector idea as AnythingLLM,
  with a nicer UI; the cross-book graph question stays with LightRAG.

## Alternatives

`selfh.st` lists LibreChat under **Artificial Intelligence** and **Web UI**; its
nearest self-hosted siblings are **Open WebUI** and **LocalAI**, and its proprietary
counterparts are **ChatGPT**, **Google Gemini**, **Microsoft Copilot** and
**Perplexity**. `[reported: selfh.st/apps/librechat, 2026-12-08]`

The nearest sibling, **Open WebUI**, is the better document-set product on the
merits — knowledge bases with chunk settings and hybrid retrieval in one container —
but it fails G1 as written; its dossier is `open-webui.md`. **Onyx** is the richer
document-management product and fails G8 on this host; its dossier is `onyx.md`.
**Open Notebook** has the best notebook-shaped source management but its chat is
full-context, not RAG; its dossier is `open-notebook.md`. None of them was picked
over LibreChat for this trial because LibreChat is the only one that clears every
gate *and* is a plausible UI replacement.

## Open questions

- Does a Project with one shelf feel like a document set, or like AnythingLLM's
  workspaces with a better paint job? That is the whole trial.
- Can one consumer call an agent through the Agents API with a key, without the
  OIDC Management API? If not, the shelf-as-agent path is not automatable and the
  project path is manual.
- Is a login acceptable on the home LAN, or does D41 rule out every account-based
  UI? The alternative is Open Notebook's no-auth model, which gives up RAG chat.
- Do the clean-PDF shelves need the graph at all? If not, this stack can be the only
  UI; if yes, LightRAG stays the second lane.

## Sources

- `api.github.com/repos/LibreChat-AI/LibreChat` — licence, stars, pushed date,
  releases, advisories, 2026-12-08.
- `raw.githubusercontent.com/LibreChat-AI/LibreChat/v0.8.9/docker-compose.yml` and
  `deploy-compose.yml` — services, ports, volumes.
- `docs.librechat.ai/features/projects`, `features/my_files`, `features/rag_api`,
  `features/agents_api`, `configuration/rag_api`, `configuration/upgrade`,
  `configuration/redis`, `configuration/dotenv` — 2026-12-08.
- `raw.githubusercontent.com/LibreChat-AI/rag-api/main/README.md` and
  `requirements.lite.txt` — file-level embeddings, pypdf/unstructured, providers.
- `selfh.st` directory (`r2.selfh.st/directory/software.json`) — listing, siblings,
  proprietary counterparts, fetched 2026-12-08.
