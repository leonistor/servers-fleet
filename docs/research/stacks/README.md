# Stacks — research folder

Dossiers for the applications in `docs/briefs/stacks-candidates.md`, written against
one checklist so they can be read side by side.

| File | What it holds |
|---|---|
| `CHECKLIST.md` | the gates, the weighted criteria, the evidence rules, the trial lane, the dossier template, and the effort budget |
| `znserver.md` | ZenNotes server — **adopt** for single-user notes; MIT, one binary, Markdown vault |
| `bookmarks-selection.md` | the bookmarks item — linkding, karakeep, wallabag after shiori failed G7 |
| `hycanvas.md` | HyCanvas — **defer**; passes the gates and discloses actively, but is pre-1.0 and a whole design suite |
| `excalidash.md` | ExcaliDash — **reject** on G7; best capture story of the whiteboards, but no report channel and no published advisory |
| `tiko.md` | tiko — **trial**; documented upgrade/backup/restore, five weeks old |
| `lokalboards.md` | LokalBoards — **trial**; MIT Kanban with MCP, but MySQL and no upgrade docs |
| `board-selection.md` | the project board — **adopted** 2026-12-06 (installed 2026-12-04); Kaneo on `apps` with Silo, `docs/runbooks/board.md` |
| `board-selection-review.md` | the board, reviewed — **corrections**; G8 re-judged against the declared budget, Forgejo 17's board has no API, Gitea and OneDev added, the architecture question named |
| `anythingllm.md` | AnythingLLM — **trial complete, kept** (D44); MIT product, workspaces, embed-only ingest; measured against the graph |
| `lore.md` | LORE — **trial**; MIT reader with a graph, MCP and Miles-per-dollar; but a novel-shaped extractor against a non-fiction corpus, one shelf answers it |
| `open-webui.md` | Open WebUI — **reject on G1 as written**; source-available licence, and the rejection is a statement about the rule rather than the software |
| `librechat.md` | LibreChat — **trial plan for review**; MIT chat platform, Projects and Agents, light enough for `home`, but file search is per-project/agent and the ingestion API is beta |
| `librechat-trial-plan.md` | the LibreChat trial — **plan for the operator's review**; loopback on `home`, one shelf, the API test |
| `onyx.md` | Onyx — **stopped after trial** (D59/D60); the best document management in the sweep, but 10 GB / 4 vCPU minimum, ~13 services, Lite has no RAG, and **service-account API keys are Business-plan only** |
| `open-notebook.md` | Open Notebook — **defer**; MIT notebooks with the best light source management, but chat is full-context and Ask is single-turn |
| `document-chat-selection.md` | the shelf UI — **stopped Onyx; LibreChat next** (D60); the comparison against LibreChat, Open Notebook, Open WebUI and RAGFlow after PDF OCR was dropped and EPUB restored (D61) |

## How to read a dossier

`## Verdict` first: `adopt`, `trial`, `defer` or `reject`, with the date. Then
`## Gates` — eight binary rows; a failed gate is a finished dossier. Then the scored
sections, and `## Declaration sketch`, which is the `surface.py` entries the
candidate would add. If the sketch cannot pass `--validate` on paper, it does not
fit.

## What a verdict is not

It is research, not a decision. The pick is the operator's and is recorded as a
numbered decision in `docs/BRIEF.md`; the install is an OpenSpec change authored
after it. Nothing in this folder installs, restarts or writes to a target.
