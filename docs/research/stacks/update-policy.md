# An update policy for stacks

**Adopted 2026-12-07** as the OpenSpec change `stack-update-watch`, option A below. The live
declaration is `surface.UPDATES`; the digest block is in `deploy/scripts/fleet_watchdog.py`.
One correction came from measurement: GitHub's `/releases/latest` returned a release
candidate when the maintainer had marked it as latest (LightRAG's `v1.5.9rc1`), and a
monorepo publishes other artifacts beside the server (`usekaneo/kaneo` releases
`mobile-v0.3.2`, `cli-v0.2.0`, `mcp-v0.1.14`). The check therefore reads the releases page
and keeps only tags that start with a version number and carry no pre-release marker.

It answered the wishlist the `home` runbook carried, and the plain statement in
`docs/runbooks/stacks.md` § *Upgrading a stack*: **nothing here notices an upstream
release**. The security watch says the same about images (`images: not watched`,
2026-11-11).

The gap is already priced. Every stack is pinned, and so are the two app pins that are not
stacks; the pins move by hand:

| Watched | Image pin or version | Release feed |
|---|---|---|
| `anythingllm` | `mintplexlabs/anythingllm:1.20.0` | `Mintplex-Labs/anything-llm` |
| `board` | `ghcr.io/usekaneo/kaneo:2.50.0` | `usekaneo/kaneo` |
| `books-rag` | `ghcr.io/hkuds/lightrag:v1.5.6` | `HKUDS/LightRAG` |
| `gatus` | `5.38.0` (`surface.SECURITY`) | `TwiN/gatus` |
| `dufs` | `0.47.0` (`surface.SECURITY`) | `sigoden/dufs` |

## The policy I would write down

1. **A pin moves in the repository, never on a target.** Already true; the rule survives
   the change.
2. **Check on a cadence, upgrade on a reason.** A weekly check says which pins are behind.
   A newer release is a fact to read, not an instruction to apply. The reason to move is a
   security fix that covers us, a bug that bites, or a feature worth having; being a minor
   behind for a quarter is normal for a personal stack.
3. **The pin is the single source of truth.** `stacks_decl.py` already reads the image from
   each `compose.yaml`, so the check compares *that* tag. It does not read the running
   container and does not keep a second copy of the version in a table somewhere.
4. **A release is a GitHub release, not a tag.** `latest`/`master` are build streams:
   AnythingLLM's `latest` was rebuilt on 2026-12-07 from master while `1.20.0` stayed the
   newest numbered release. The feed is `https://github.com/<owner>/<repo>/releases.atom`;
   a registry tag with no release does not count, and pre-releases are ignored.
5. **Inform, never page.** A newer release is not a fault. It belongs in the weekly digest,
   marked as a report; a digest that arrives whether or not anything is wrong is already
   the fleet's positive signal. Only the security watch pages, and only for a vulnerability
   that covers the declared version.
6. **Stateful stacks snapshot before the tag moves, and a rollback is the restore.** The
   existing upgrade order stands unchanged; the check never stops, starts or writes to a
   target.
7. **Every `operated` stack names its honest verification, and its feed.** A stack with no
   runbook is `installed`, not `operated` — a state to fix, not a fact to keep. A stack
   whose project publishes no releases says so once, with the reason, instead of being
   silently unwatched.
8. **The report is derived, never remembered.** The list is generated from the pins; the
   shelf-table lesson applies (`status.py`): a hand-kept version table goes stale, and the
   first victim is the reader who trusts it.

## Where the check runs — the options

| | Shape | What it buys | What it costs |
|---|---|---|---|
| **A. Watchdog digest** (recommended) | `deploy/watchdog.py` renders the pins into the existing scope; the weekly `fleet-watchdog digest` fetches each feed and adds a **Stack pins** block | No new unit, timer, secret, endpoint or sender. The digest already exists to be the positive signal, and it runs on `apps`, the second sender, not on a stack host | The scope gains fleet-wide data (pins) on a target that is otherwise about targets and routes; `stacks_decl.load()` becomes a dependency of the deploy |
| B. Own weekly watch | A `stack-watch` runner and unit pair on one target, a fourth push endpoint through the prober | A finding in the console and the alert path, independent of the digest | A new endpoint, a new token, a new timer, a new scope; the label would sit under a target that does not own the pins |
| C. Diun | Registry-watcher container on the stacks host | Off-the-shelf; notifications for running images | A new container on a target with no supervisor and no pusher; watches what runs, not the pin, so a dormant stack is invisible and a repointed `latest` nags; a second notification channel |
| D. Workstation instrument | `stack-watch.py` in `INSTRUMENTS`, scheduled on the Mac, writes a local report | Lives where the pins live; nothing deployed | The Mac must be awake; no delivery path without a secret on the workstation; the console never sees it |
| E. Manual feed | Subscribe to each `releases.atom` by hand | Zero code | Fails on memory, and leaves no record a reader can check — the status quo that prompted the wishlist |

### Why A

It is the only option that adds a *fleet finding* without breaking a rule the fleet already
holds: **one sender, one secret, one channel** (`monitor_config.py`'s design note). The
watchdog is already the second sender, already weekly, already sends when healthy, and
already reads the declaration. The check is a fetch and a comparison, ~100 lines of stdlib
in the runner plus fixtures; no package, no container, no listener.

The one uncomfortable part — pins living in a scope rendered for a target — is the same
category stretch the digest already makes: it reports every target and every route, not
`apps`'s own. Naming the block **Stack pins** rather than a target row keeps the meaning
straight.

### Sketch of the change, if A is picked

- `stacks_decl.py` — already returns `image`; add nothing, or expose a small `pin()` that
  splits `repo:tag`.
- A declaration of feeds, beside the stacks: `slug → github repo` or `none` with a reason.
  Invariant: every `stacks/<slug>/` has an entry; a test refuses a stack with neither.
- `deploy/watchdog.py` — `watchdog_scope()` includes `"stacks": [{slug, image, repo}]`
  from `stacks_decl.load()` and the feed declaration.
- `deploy/scripts/fleet_watchdog.py` — `digest` fetches each feed (one GET per stack per
  week), extracts the newest non-prerelease tag, normalises `v` prefixes, and renders:
  *"Stack pins: 3 current, 1 behind."* with a row per behind stack (pin, latest, link), or
  one sentence when every pin is current. A feed that cannot be fetched is **unchecked**,
  never "current".
- `docs/runbooks/stacks.md` § *Upgrading* — the policy above replaces "Nothing here
  notices an upstream release"; `docs/runbooks/home.md` wishlist is retired; each
  per-stack runbook gains one **Update** line: feed, honest verification, snapshot command.
- Tests: a fixture feed per case (current, behind, pre-release only, unparseable, fetch
  failure), the space between `v1.20.0` and `1.20.0`, and the "every stack declares a feed
  or a reason" invariant.

**Not in scope**: auto-apply, image vulnerability scanning (a separate decision; the
security watch's `images: not watched` stays until then), release-note summarisation, and
downgrades. The pin philosophy is unchanged; only the noticing is.

## Decisions for the owner — decided 2026-12-07

1. **Channel** — watchdog digest (recommended), its own push endpoint, or a local-only
   report? **Decided: the watchdog digest**, with no new unit, sender, token or endpoint.
2. **Failure shown, never silent** — a feed that cannot be fetched appears as *unchecked*
   in the digest. Accept, or should an unreachable feed page like a dead target? **Decided:
   unchecked, never a page.**
3. **Scope** — every stack, plus the app pins already in `surface.SECURITY` for `kaneo`
   and `dufs` (which today duplicate the compose pin and could be derived, recommended), or
   only the four `stacks/<slug>/` directories? **Decided: every stack plus the app pins.**
   `kaneo` is the `board` stack and is derived from the compose pin; its `SECURITY` entry
   stays the vulnerability check's source, not a second update source. `dufs` is a binary,
   so its version stays in `SECURITY`.
4. **Pre-releases** — ignore (recommended), or report them separately so a deliberate
   early test is visible? **Decided: ignore.** Because a maintainer can mark an rc as
   latest, the implementation filters by tag shape as well as the API's `prerelease` flag.
