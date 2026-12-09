# Fleet console — research folder

Restarted 2026-11-12. The earlier round (`../stacks/`) evaluated self-hosted
*products* against a task-board idea; this round evaluates **how to build a fleet
console**, and what to reuse. Nothing here installs, restarts or writes to a
target. The pick is the operator's and becomes a numbered decision in
`docs/BRIEF.md`; the install is an OpenSpec change authored after it.

## The shape the owner asked for (2026-11-12)

- **Web interface.** A TUI is wishlist only, not this round.
- **Young packages and libraries are acceptable** — age is not a veto, so the
  gates from `../stacks/CHECKLIST.md` are used as *evidence* here, not as
  disqualifiers. A five-week-old project is judged on what it can be made to do.
- Five features:
  1. a diagram with the VPSes and the local target as nodes;
  2. clicking a node shows target info;
  3. basic monitoring info/status;
  4. a feed of events — backups, alerts, planned actions;
  5. agent integration.
- Plus: suggestions for what else is essential (`features.md`).

## Files

| File | What it holds |
|---|---|
| `data.md` | what the console would render, source by source, and what is missing today |
| `features.md` | the five asked-for features, the essential additions, and what is deliberately out |
| `tiko.md` | tiko as a canvas host — **reject as console**, at most a diagram layer |
| `flet-mermaid.md` | Flet + Mermaid — **reject**; the two halves do not compose into a clickable live graph |
| `stacks.md` | the build options compared: static SPA, FastAPI + HTMX, NiceGUI, Dash; buy-don't-build table |
| `agent-integration.md` | what "agents integration" should concretely mean: MCP surface, annotations, audit |
| `nixopus.md` | a self-hosted deployment platform read for its feature list (2026-11-15): what to take into our five, what to skip, and the three concrete takes — not a candidate for install |
| `kelso.md` | a single-host self-hosting platform read for its feature list **and** its admin interface (2026-12-05): eight concrete takes — finding triple, questions as data, job rows, chrome counts — and the rules worth porting without the skin |
| `verdict.md` | the shortlist, the recommendation, and the open decisions |

## Evidence rules

`[verified: how]` for something read at a named version, a repository at a tag,
or observed by running it; `[reported: url]` for secondary claims; **not
established** where it could not be answered. An unmarked number is not evidence.
