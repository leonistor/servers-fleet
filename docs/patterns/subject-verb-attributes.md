# Subject, attributes, verbs — a portable pattern

A way to model a system whose resources are heterogeneous and whose true state can be
**missing**. Three parts and one rule:

- a **subject** is a named thing of a closed kind, declared before it is seen;
- an **attribute** is a named field on a subject, read as a declared value beside an
  observed one, with a verdict that has three answers, not two;
- a **verb** is an operation applied uniformly to subjects, from a closed set, gated by
  permission rather than by ad-hoc checks;
- the **rule** is that the projection of everything is built from the declaration, and a
  disagreement may not exist without naming what corrects it.

It works at any grain — a host, a service, a deployment, a job, a document — because it
says nothing about what a subject is. It says a lot about how you are allowed to *claim*
things.

## 1. Subjects

A subject is an identifier plus a kind drawn from a closed set:

```python
SUBJECT_KINDS = frozenset({"node", "service", "deployment", "job"})

SUBJECTS = {
    "web-1": {"kind": "node", "class": "shared", "os": "debian-13", "role": "serves web"},
    "billing": {"kind": "service", "class": "critical", "port": 8080, "supervision": "systemd"},
}
```

Four rules make it a subject rather than a table row:

1. **Declared first.** The set of subjects comes from the declaration. A query never
   discovers a subject, and never invents one.
2. **A closed kind set.** Anything outside `SUBJECT_KINDS` is refused by name. A kind
   that "sort of works" is a bug wearing a new word.
3. **Unobservable is a state.** A subject that was never read, or whose read failed,
   shows `unknown` / "not observed". It is not dropped from a list and it is not shown
   as healthy. Dropping it repeats the failure the model exists to prevent: the thing
   you could not look at disappears, and the view says all is well.
4. **Named once.** A canonical key lives in the declaration; every other form of the
   name is derived from it, and a repeated name as a string constant in code is a
   second declaration waiting to drift.

## 2. Attributes

Each kind has a fixed attribute vocabulary. Two mechanisms, both cheap:

**Enumerated values are closed sets, refused rather than defaulted.**

```python
EXPOSURES = frozenset({"public", "internal", "absent"})
RISK_CLASSES = frozenset({"customer", "internal", "scratch"})
SUPERVISION_KINDS = frozenset({"none", "n/a", "systemd"})
```

A validator rejects a value outside the set and a field that is missing. There is no
default, because a default hides the difference between "not applicable" and "somebody
forgot" — and the reader cannot tell an oversight from a fact.

**Every attribute is a pair, not a value.**

```json
{"field": "port", "declared": 8080, "observed": 8081,
 "verdict": "differs", "source": "the listener read"}
```

- `match` — both sides present and equal.
- `differs` — both sides present and unequal. This is a finding.
- `unknown` — at least one side was never read. This is **not** a finding.

`unknown` is the whole point. Reading "we could not look" as "it is wrong" turns a
silent probe into a false alarm, and the first false alarm teaches everyone to ignore
the list. The mirror-image mistake is equally real: a read that *succeeded* and returned
nothing is a fact (`absent`), and it may legitimately differ from a declaration that
says the thing is there. Distinguish the two by recording whether the read happened, not
by inferring it from an empty result.

Name the `source` of the observed side. A reader who cannot see where a value came from
cannot decide whether to believe it.

## 3. Verbs

A small closed set, applied to every subject in the same way:

| | Examples | Gate |
|---|---|---|
| read verbs | `list`, `show`, `observe`, `check`, `plan` | always available, on every subject |
| write verbs | `apply`, `restart`, `retire`, `capture` | named gate, per class of subject |

Two properties matter more than the list:

- **The gate is data, not scattering.** Which class of subject requires what (a plan, a
  review, an explicit approval in words) is stated once, in one table. If you have to
  ask "was I approved?", you were not: silence and a thumbs-up are not approval, and
  approval of one plan does not approve the next.
- **A plan is an artefact.** A write verb's plan names the subject, every operation that
  changes state, the diff of each file it writes, what it leaves untouched, and any step
  that cannot be undone. A read verb writes nothing anywhere.

**Events are verbs in the past tense.** One vocabulary, dotted, so a log can be filtered
by verb without parsing prose:

```
service.restarted   deployment.missing   job.failed   record.appeared   record.cleared
```

Record an event only on a real transition. Keep one state row per *(subject, condition)*
and diff the current judgement against it: present now, absent before → `appeared`;
absent now, present before → `cleared`; unchanged → write nothing. Give each event a
key that includes the moment, or a condition that appears, clears and appears again will
collide with its own earlier event and be silently dropped.

## 4. The rule: every finding names its correction

A disagreement is not allowed to exist without a resolution naming what fixes it — a
file to edit, a command to run, an owner, a runbook.

```python
RESOLUTIONS = {
    "missing": "apply the deployment's deploy file",
    "exposed": "bind it to loopback, or admit the port deliberately",
}

def finding(category, subject, detail, resolution=None):
    if category not in RESOLUTIONS and resolution is None:
        raise UnknownCategory(f"{category!r} has no resolution")
    return {"category": category, "subject": subject, "detail": detail,
            "resolution": resolution or RESOLUTIONS[category]}
```

Refusing an unknown category is what keeps the table honest: a new kind of finding
cannot ship without someone deciding what a reader should do about it. This is also the
part most easily lost when the pattern is copied, and it is the part that makes the
model usable at 07:00 by someone who did not write it.

Two details that follow:

- The **subject of a finding** names the thing (a unit, a path, a package, a job), and
  is built from that name. Never build it from the detail text: detail carries ages and
  counts, so the identity of the finding would change on every run and a reader could
  not follow one condition across reports.
- **Resolution text is stable.** It says "run the job the record names", not "the copy
  is 59 h old".

## 5. The projection

One function builds the whole view, and it is **declaration-first**:

```
for every declared subject:
    row = {kind, name, health, reasons, attributes: [declared-beside-observed], extras}
order by one health rank
```

- **One rank, computed once.** `contradicted` > `silent` > `degraded` > `ok` (or whatever
  your words are) lives in one function. Every view that re-implements the ordering will
  eventually disagree with every other view, and the disagreement will be about nothing.
- **A disagreement outranks an absence**, which outranks nothing. That precedence is the
  reason the rank exists: the list is a to-do list, and "we looked and it is wrong" is
  more actionable than "we have not looked".
- **Consumers inherit the order.** A UI that renders the list in order needs no opinion.
- **No control in a view that changes a subject.** Reading and navigating are verbs the
  view may offer; the write verbs belong to the command surface, behind their gate.

## 6. What the triple alone is worth

If you came here from `subject → action → payload`: that shape is a **message envelope**,
and it is about routing. This pattern is about **truth**: what is declared, what was
seen, and what you are allowed to say when you did not see. The two compose, but the
envelope is the disposable half.

The reusable core is the three-way verdict plus the resolution. Without them, a subject
list is a dashboard that lies politely. And with one caller there is no dispatcher to
justify — a typed envelope with one writer is a serialization layer with no consumer.
Add it when the second caller appears, not before.

## 7. Porting it, bottom-up

1. Pick **one** kind that really exists. Declare its subjects as plain data; write one
   validator that refuses unknown kinds, unknown enumerated values and missing fields.
2. List the attributes you actually need to compare, no more. For each, decide what the
   observed side is read from and by which read verb.
3. Write the three-way comparison and test the two mistakes: a value declared and never
   observed must not read as `differs`; a read that succeeded and found nothing must not
   read as healthy.
4. Add **one** projection row and **one** rank. Render it.
5. Add a finding type with its resolution in the same commit, and a test that an unknown
   category is refused.
6. Add a second kind only when a second real subject exists — never to fill the diagram.
   A kind with one member is a table row with extra ceremony.

## 8. What it costs

- The validation surface grows with each kind: one validator, one closed set per
  enumerated attribute. That is the price of "a default never hides a mistake".
- The resolution table must be kept in step with the finding categories; the refusal in
  §4 is what enforces it, so keep the refusal.
- One rank, one projection, one name per subject — each is a rule someone will want to
  break "just here". Breaking it is how the views start disagreeing.
- It is heavier than a status field. If every subject is always observed, always
  reachable and always either up or down, this pattern buys you nothing; use it when
  absence and disagreement are normal states.
