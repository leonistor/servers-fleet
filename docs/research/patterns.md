# Patterns for a Python fleet app — a ChatGPT brief, read against this repository

Source: `~/Downloads/python-fleet-management-patterns-and-tools.md`, produced
2026-11-15 from a prompt that described *a* Python fleet-management app for home
targets and VPSes using pyinfra and agentic coding. It saw no code. Read here for
the **patterns**; the stacks are judged last, because that is where the missing
context costs most.

Nothing here is a decision and nothing is installed. `candidates.md` holds the
stack-level notes; this file holds the pattern-level argument.

## What the brief assumed, and what this repository is

| The brief assumed | Here | Evidence |
|---|---|---|
| Many hosts, concurrency, async | Four targets, one operator; a command is one foreground process, serial by construction | `tasks.py:275` (one `Popen`, then `wait`) |
| Desired state is maintained continuously | Desired state is reviewed in git; `drift.py` **reports, never resolves** | `drift.py:3` |
| Operations are long, resumable workflows | A fleet operation is one `pyinfra` run; "resume" is re-running the file, which is idempotent by design | `deploy/*.py` |
| Failures should be retried with backoff | Absence of retries is a stated design choice in the prober: "no retry count and no debounce" | `deploy/scripts/fleet_monitor.py:15` |
| Tests want pytest, fixtures, properties | 661 `def test_` functions, `unittest`, no pytest in the tree | `tests/*.py`, `pyproject.toml` |
| Observability means tracing across services | One app process, four targets, no collector, one email channel by D10 | `docs/BRIEF.md` D10 |
| Commands are an application-level message type | The only message type is pyinfra's operation; `tasks.py` records a command as one row with events | `tasks.py:91`, `tasks.py:103` |

The `subject → action → payload` shape the prompt noticed is real, but it is
pyinfra's: an operation is a host-scoped action with arguments, and `tasks.py`
records the whole invocation as one command row. There is no application-level
envelope because there is no dispatcher — one caller, one process.

## The patterns, judged

**1. Command / query / event separation — already present, at three grains.**
Commands: `deploy/*.py` and `tasks.py`. Queries: `observe.py`, `drift.py`, and the
console's `GET /api/*` behind a read-only middleware (`console_server.py:321`).
Events: `task_event`, already with a dotted vocabulary in use — `task.started`,
`target.conditional`, `plan.parsed`, `apply.no-results` (`tasks.py:98`, `:176`,
`:311`, `:319`). What is missing is a *schema*, and the test for adding one is a
second caller: the console's plan API or the MCP projection. Until then a typed
envelope is a serialization layer with one writer.

**2. Reconciliation loop — half is ours, the other half is a decision already
taken.** Their observe → compare → decide → act → verify is our `observe.py` →
`drift.py` → plan → deploy file → re-observe. The deliberate difference is step
four: `drift.py` reports and a human runs the plan, because on a `customer` target
an automatic convergence step is D3 violated by design. **Take** "events trigger
reconciliation" as *observe*: an event (a task finishing, a capture running) may
schedule a re-observe, never a repair. **Skip** one controller per resource — the
five drift categories already are the controllers, and they are pure functions
over snapshots, which is why they can be tested offline.

**3. State target — the states exist; the library is unnecessary.**
`tasks.py:37` is `("running", "finished", "failed", "interrupted")`,
`close_task` refuses `running` as a terminal status (`:123`), and every transition
writes an event. Four states and one guard do not need a statechart dependency and
a second description of the same lifecycle. **Take** the invariant as a test: a
terminal task cannot return to running, and an unknown status never reaches the
store.

**4. Retries, timeouts, outcomes — the missing concept is "unknown", not
"retry".** There is no retry policy anywhere; timeouts are per call. The genuinely
missing distinction is the one the brief states best: a command can succeed
remotely while the caller times out. `tasks.py` records `interrupted` and then
nothing re-checks the target, so the operator gets a status with no fact behind
it. **Take**: after an interrupted or unknown-outcome run, re-observe the target
and record what the host says — read-only, one call, and the honest completion of
an action whose result is unknown. **Skip** Tenacity, backoff and aiobreaker: with
no retry loop there is nothing to wrap, and running the deploy file again *is* the
retry.

**5. Workflow engines and durable execution — disagree, for the reason that
already deferred Hatchet.** An operation is one pyinfra run whose resumption is the
file itself; a workflow engine adds a target and a second state store to a fleet
whose failure path is `status.json` plus an email (`candidates.md`).

**6. Hypothesis stateful testing — the one test idea with real fit.**
Not against SSH; against the pure decision layer. `drift.py` is 754 lines of
functions over snapshot dicts, and its invariants are exactly the sort a property
test generates counterexamples for: a target with a fresh capture and a recovering
check cannot be `stale`; a declared unit with no observed state cannot also be
reported healthy. This is a dev dependency and one test module, and it targets the
class of bug an agent writes. Cheaper alternative with no dependency: a
table-driven test over hand-written contradictory snapshots, which covers the
invariants you thought of — not the ones you didn't.

**7. pyinfra's prepare/execute phases — true, and currently irrelevant.** The
brief is right that facts read at prepare can be stale by execute, and that this
deserves a rule. It cannot bite here because no deploy file calls
`host.get_fact(...)` (grep: none); operations are declarative and pyinfra collects
what they need. The rule is still worth one line in `AGENTS.md` as a "never" for
new files: a file that branches on a fact read before an operation that can change
it is not a plan you can trust. No dependency, one sentence.

**8. Hexagonal architecture / execution port — already the shape.** `inventory.py`
is the adapter, `facts.py` isolates each command and its parser so they test
offline, deploy files are the execution side. Nothing to do.

**9. Enterprise Integration Patterns — a vocabulary, mostly already in use.**
Correlation identifier is `task.id`; dead letter channel is `failed`/`interrupted`
plus their events; idempotent receiver is `retire.py` refusing a path whose
pre-retirement archive is missing. Keep the naming habit, not the patterns book.

**10. The four-layer diagram — this repository, drawn by someone who had not seen
it.** Declaration → planner → dispatcher → adapter → observed is `surface.py` →
`drift.py` + plan → `tasks.py` → `pyinfra`/`inventory.py` → `snapshots/`. There is
no dispatcher module because there is one caller. The diagram is useful as a
prediction of where a second caller lands, not as work to do now.

## The stack list, judged with context

| Stack | The brief | Here | Why |
|---|---|---|---|
| structlog | high | **yes** | The one entry that survives. The value is the correlation fields — task id, target, phase, attempt — and `task_event` already carries them; the library is the rendering. One dependency, one `configure()` per entry point. |
| pydantic | high | already installed (via FastAPI), unused directly | Worth adopting only with a second caller of the payloads (MCP projection, plan API). Today it is a schema for one writer. |
| dataclasses / enum | high | already the style (`STATUSES`, sqlite rows) | No change. |
| tenacity / backoff / aiobreaker | high | **no** | Nothing to wrap; no retry loop exists and one is deliberately absent in the prober. |
| python-statemachine / transitions | high | **no** | Four states, one guard. |
| hypothesis | highest | **maybe** | Pattern 6. Dev dependency only, one module. |
| pytest | — | **no** | 661 `def test_` functions in `unittest`; converting is churn with no behavioural gain. |
| pytest-testinfra | — | **no** | It asserts live host state over SSH. `observe.py` + `drift.py` against the `vm-*` clone already do that, and the assertion vocabulary is the declaration itself. |
| Temporal / Prefect | study, defer adoption | **no** | Pattern 5. |
| OpenTelemetry / Prometheus client | — | **no** | No collector and no scrape endpoint; gatus and the pushers own the signal path, and D10 keeps it to one channel. A metrics client with nothing to send to is dead weight. |
| ruff / pyright | baseline | ruff present, no type checker | Pyright would find real things in the dict-shaped payloads, but it is a repo-wide annotation policy, not a pattern — an option for you, not research. |
| five reviewer skills | — | one has content | The pyinfra checklist (dry-run compatibility, facts at prepare, idempotency) is real and missing. The other four restate `AGENTS.md` and `/simplify`. |

## The menu (a menu, not a decision)

1. **Re-observe after an interrupted task** — small, no dependency, closes the
   "unknown outcome" gap that pattern 4 names.
2. **One `AGENTS.md` line** on facts read before an operation that can change them
   — no dependency.
3. **A property test over `drift.compare`** — Hypothesis as a dev dependency, or
   the table-driven version as the cheap first pass. *Recommended:* the table-driven
   version first; Hypothesis only if it misses something. **Decided 2026-11-15**
   (D36, `docs/research/README.md` § Closed threads).
4. **structlog with correlation fields** when the logging item starts, not before.
5. **A schema (pydantic) when the second caller appears** — the console write path
   or the MCP projection. Not while there is one writer.

## The short answer to "perhaps I'm wrong"

On the stacks: mostly right, with three exceptions. structlog is the one that
survives contact with the repository; Hypothesis is a genuine second; and
**pydantic is already installed** — so "lacked context" is fair for ten of twelve
entries, and two of those are already in the tree.

On the patterns: the brief is worth more than its stack list, and its best two
points are not the ones it headlines. "A command can succeed remotely while the
caller times out" is a real gap here (no verification after an interrupted run),
and "facts read at prepare can be stale at execute" is a real rule, even though it
cannot bite today. Its headline recommendation — the reconciling controller — is
the one thing this repository has consciously chosen not to be, so the value of
reading it is the vocabulary, not the architecture.