# stacks — the lifecycle of a stack on this fleet

One place for what a stack's states are, what an upgrade costs, and what retirement
leaves behind. It does not describe a host (that is `docs/runbooks/home.md`,
`docs/runbooks/vault-example.md` and the per-deployment runbooks) and it does not describe an evaluation (that
is `docs/research/stacks/CHECKLIST.md`). It is the seam between them.

A stack is not a deployment (D40). Its definition is `stacks/<slug>/compose.yaml` in this
repository, the target keeps a copy at `/srv/tools/<slug>/`, and its state — if it has one —
is declared in `surface.FLEET_CAPTURES` (D42). `deploy/stacks.py` puts the reviewed file
there and lets Compose converge; it never touches a bind mount, a volume or another stack.

## Trialling a stack on a declared host

`CHECKLIST.md` §4 sends a trial to a disposable lane. The exception is a trial whose
measurement **is** a per-host budget: it runs where the stack would live, because a footprint
measured on another target answers a question nobody asked. The condition is that it
**declares nothing** —

- bind loopback (`127.0.0.1:<port>:<port>`), no `LAN_SERVICES` permit, no `ROUTES` entry;
- reach it with `ssh -L <port>:127.0.0.1:<port> <host>` from the workstation;
- no `FLEET_CAPTURES` entry and no `HOST_ENV_FILES` entry, so its `env` is neither
  drift-checked nor captured. That is stated here rather than discovered.

The point is the exit. Adopting it is a change that adds the permit, the capture and the
declaration; abandoning it is:

```
ssh <host> 'sudo docker compose -f /srv/tools/<slug>/compose.yaml down'
ssh <host> 'sudo rm -rf /srv/tools/<slug>'
```

and deleting `stacks/<slug>/` from this repository. Nothing was declared, so nothing has to be
undeclared — which matters because a left-behind permit is the one thing `drift.py` does not
report (see Retiring a stack).

## Six states, one artefact each

| State | Means | Proved by |
|---|---|---|
| **candidate** | named, not examined | a line in `docs/briefs/stacks-candidates.md` |
| **evaluated** | gates answered, criteria scored | `docs/research/stacks/<slug>.md` with a dated verdict |
| **picked** | the operator chose it | a numbered decision in `docs/BRIEF.md` |
| **installed** | running and declared | `stacks/<slug>/compose.yaml`, a `LAN_SERVICES` permit or `ROUTES` entry, and any capture |
| **operated** | someone else could run it | this runbook's upgrade and restore sections applied to it, plus a per-stack runbook |
| **retired** | gone, with a copy kept | `deploy/retire.py` run, the pre-retirement archive, the permit or route removed |

### Dormant

A stack that is kept but not running is **`installed` and stopped**, and the declaration says
so: a `DORMANT` file beside its `compose.yaml`. `deploy/stacks.py` then places the stack file
and runs `docker compose stop` instead of `up -d`, so a deploy cannot resurrect it by
accident. Two consequences follow and both are the stack's business to record:

- **The capture kind changes.** A stopped store has no writer, so `files` rather than
  `quiesced` — and it must change, because a `quiesced` capture names the compose stack and
  the backup runner *starts what it stopped*, reviving the stack nightly.
- **The permit or route stays.** Drift reports what listens, not what is allowed, so a
  dormant stack with a permit is silent; the declaration is what makes revival one command.

`books-rag` is dormant today; `docs/runbooks/books-rag.md` § Dormant is the worked example.

`installed` without `operated` is the state stacks rot in. `oldzen` is there today: a
compose file, a permit and two captures, and a runbook that says "change the tag and
re-deploy". That is a state, not a criticism — it is written down so a reader knows which
stack has no answer yet.

## Adding a stack

1. **A directory**: `stacks/<slug>/compose.yaml`, pinned to a tag and never to `latest`,
   with a comment saying what the pin is for. Its state is a bind mount under `./data`.
   **Own that directory before the first start** if the image runs as a non-root user:
   `deploy/stacks.py` never touches a bind mount, so Docker creates `./data` as root and a
   container running as uid 1000 fails with `unable to open database file` — a permission
   error wearing a database error's clothes. `chown -R <uid>:<gid>` it, and say in the
   compose comment which uid, because the next person will hit the same wall.
2. **A declaration**: a `LAN_SERVICES` permit for every port it publishes, with a reason
   naming what serves it — and `surface.ROUTES` instead, if it is a third-party stack
   behind the proxy (D43).
3. **Captures**, if it holds state: a `surface.FLEET_CAPTURES` entry with the path, the
   kind, and the service to stop when it needs one (D42). Then `deploy/backup.py --limit
   <target>`, because a declaration nobody rendered is a finding (`unrendered`), not a
   capture.
4. **A runbook**: `docs/runbooks/<slug>.md`, saying how it is verified and how it is
   restored. `onboard.py` scaffolds one for a project; a stack needs the same four
   facts by hand.
5. **The apply**: `uv run pyinfra inventory.py deploy/stacks.py --limit <target> --yes`.
   `--yes` because pyinfra prompts for confirmation on a changed plan and an agent without
   a terminal gets `EOFError`, which reads like a credential fault and is not one.

## Upgrading a stack

The pin moves in a commit, never on the target, and a stateful stack is snapshotted before
the tag moves — a rollback is a restore, not a re-tag, because a newer version may have
migrated its store in place.

```
stop the stack → snapshot the store → bump the tag in one commit → read that version's
upgrade notes → apply → verify per the stack's runbook → delete the snapshot once the
verification has held for a day
```

**Verification is per stack, and it is the honest one for that stack**: a smoke query with
citations for a retrieval store (`books-rag`), a note count for a notes database
(`oldzen`), an HTTP 200 and a rendered page for a chat UI. "The container is up" is not a
verification — it is what a failed migration also looks like.

**Nothing here notices an upstream release.** The targets run no watcher, `drift.py` does
not read image tags, and a timer that fetched release feeds would be the first thing on
this fleet to page about software. Watching a project means subscribing to its release
atom feed — `https://github.com/<owner>/<repo>/releases.atom` — and upgrading on a reason:
a security fix, a bug that bites, or a feature worth having. Being a minor behind for a
quarter is fine for a personal stack.

## Retiring a stack

Retirement is four steps and only the first is automatic:

1. **`deploy/retire.py`** is the only thing that deletes a declared data path, and it
   refuses without a `pre-retirement` archive.
2. **Remove the declaration**: `stacks/<slug>/`, its `LAN_SERVICES` permit or `ROUTES`
   entry, and its `FLEET_CAPTURES` entries.
3. **Bring it down on the target** and delete `/srv/tools/<slug>`: `docker compose -f
   /srv/tools/<slug>/compose.yaml down`, then `rm -rf`. A deploy file never does this.
4. **A left-behind permit is not reported by `drift.py`.** Drift reports what listens, not
   what is allowed (`server-inventory`, "A permit matches nothing"), so removing the permit
   is a step a person does and a reader checks. This is the one place the fleet's
   declared-versus-observed model has a blind spot, and it is stated rather than papered
   over.

## A shared Postgres: not now, and how to know when

**Stacks that need Postgres: none.** That is the trigger's whole state, and it is a count a
reader can check rather than a decision to remember: the fleet defers a shared instance
until **two or three real Postgres stacks exist**.

Meeting it would mean, concretely: one container, one database and role per stack, a
version aligned across all of them, and a new capture kind — `pg_dump` — with its parser,
its validation, its drift comparison and its tests, because a shared cluster cannot be
captured as `files` or `quiesced` without stopping every stack that uses it. That last item
is the real price, and it is why the trigger is not worth meeting early. AnythingLLM is
not a Postgres stack; the first candidates that are would be a search or analytics stack.

## Audience decides the bar

A **personal** stack lives on `home.example` and may run unauthenticated on the home LAN
(D41): the LAN is the boundary. A **third-party** stack — customers, partners, friends —
lives on `dev.example.com`, or on `apps` when it is thin, and owes what D41 waived:
authentication, TLS, a route in `surface.ROUTES`, and a stated answer to who may create an
account. Moving a stack between the two audiences is its own change, never a side effect of
a deploy (D43).
