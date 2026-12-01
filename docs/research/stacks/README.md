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
| `anythingllm.md` | AnythingLLM — **trial complete, kept** (D44); MIT product, workspaces, embed-only ingest; measured against the graph |
| `lore.md` | LORE — **trial**; MIT reader with a graph, MCP and Miles-per-dollar; but a novel-shaped extractor against a non-fiction corpus, one shelf answers it |
| `open-webui.md` | Open WebUI — **reject on G1 as written**; source-available licence, and the rejection is a statement about the rule rather than the software |

## How to read a dossier

`## Verdict` first: `adopt`, `trial`, `defer` or `reject`, with the date. Then
`## Gates` — seven binary rows; a failed gate is a finished dossier. Then the scored
sections, and `## Declaration sketch`, which is the `surface.py` entries the
candidate would add. If the sketch cannot pass `--validate` on paper, it does not
fit.

## What a verdict is not

It is research, not a decision. The pick is the operator's and is recorded as a
numbered decision in `docs/BRIEF.md`; the install is an OpenSpec change authored
after it. Nothing in this folder installs, restarts or writes to a target.
