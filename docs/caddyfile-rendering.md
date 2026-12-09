# The rendered Caddyfile

`/etc/caddy/Caddyfile` is not written by hand and is not a template. It is
derived from `surface.ROUTES` by `caddyfile.py` and installed by
`deploy/caddy.py`, so the inventory — not a file on one target — decides what is
public and where it points.

## What it renders

One site block per **(deployment, upstream)** group for the target, in
declaration order. Hosts that name the same deployment and the same upstream
share a block, because they are one site with one certificate:

```
shop.example.org, www.shop.example.org, shop.example.com {
	reverse_proxy localhost:4321
}
```

The upstream kind decides the directives: `port` → `reverse_proxy localhost:<n>`,
`file` → `root * <path>` plus `file_server`, `container` → `reverse_proxy
<endpoint>`. Every target also gets the global block, which puts Caddy's admin
endpoint on IPv4 loopback:

```
{
	admin 127.0.0.1:2019
}
```

The render is canonical: `caddy fmt` on it changes nothing, and a test asserts
that.

## Why it must be proven before a target serves it

`caddy adapt` is the test. It turns a Caddyfile into the JSON Caddy actually
runs, so comparing two adapted files compares *behaviour*, not spelling: host
order inside a matcher, comments, and an `import` split into two files all
disappear, while a dropped `basic_auth` or `try_files` does not.

Run it on a target that serves no routes — `dev.example.com` — with the live
files copied beside the rendered ones, so a mistake is absorbed by a disposable
target:

```mermaid
flowchart TD
    R["surface.ROUTES"] --> G["caddyfile.render(target)"]
    G --> C["rendered Caddyfile"]
    C --> A["caddy adapt on dev — rendered side"]
    L["live Caddyfile from target"] --> A2["caddy adapt on dev — live side"]
    A --> J["diff the adapted JSON"]
    A2 --> J
    J --> EQ{"Behaviour equal?"}
    EQ -->|"yes"| OK["render proven equivalent"]
    EQ -->|"no"| FIX["find the dropped directive — auth, rewrite, encode, headers"]
    OK -. "then apply" .-> DEP["deploy/caddy.py — reload only on change"]
```

```bash
# on the Mac: render, then stage both sides under identical basenames so that
# file_server's `hide` entry is comparable
python3 -c "import caddyfile; print(caddyfile.render('storefront.example.com'), end='')" \
  > /tmp/caddy-proof/storefront/rendered/Caddyfile

ssh storefront.example.com 'sudo -n cat /etc/caddy/Caddyfile' \
  | ssh dev.example.com 'cat > /tmp/caddy-proof/storefront/live/Caddyfile'

# on dev: adapt both, then diff
cd /tmp/caddy-proof/storefront
( cd live     && caddy adapt --config Caddyfile --adapter caddyfile --pretty > ../live.json )
( cd rendered && caddy adapt --config Caddyfile --adapter caddyfile --pretty > ../rendered.json )
diff -u live.json rendered.json
```

For `apps.example.com`, whose live file `import`s a second file, stage
`reminder-app.caddyfile` beside the live `Caddyfile` and rewrite the import to the
relative path in the *copy* only. An import is inlined by `adapt`, so this does
not change the comparison.

Sort the matcher host lists before diffing, or compare leaf sets: a host list is
a set and its order is not a behaviour.

## Result, 2026-11-06

`storefront.example.com` — the render is **equivalent to the live file**. Zero
leaves only in the live file; the only addition is `admin.listen =
127.0.0.1:2019`. Host order inside the `h-ct` matcher differs, which is a set.
This is the target whose routes matter, and its four sites survive `retire-shelter`.

`apps.example.com` — the render is **narrower than the live file**, and every
loss belongs to the reminder-app stack that `retire-shelter` deletes:

| Lost | Site | Why it is not in the inventory |
|---|---|---|
| `authentication` (bcrypt `admin`) | `admin.reminder-app.me` | a password hash is a credential; it never enters this repository |
| `rewrite` + `try_files` (SPA fallback) | `reminder-app.me` | no declared word for it |
| `encode` (zstd, gzip) | `reminder-app.me` | same |
| `headers` (`Cache-Control` for `/static/*`) | `reminder-app.me` | same |
| `hide` of the imported file | the four `file_server` sites | the import is collapsed into one file |
| `dial` `127.0.0.1:*` → `localhost:*` | four reminder-app ports | the render uses `localhost`, which is what the customer target's live file uses |

## Current state after `retire-shelter`

The 2026-11-06 comparison above is historical evidence from before the reminder-app
retirement. That stack and the other listed retired deployments have since been
removed from the declared surface, so their missing Caddy directives are no longer
part of the current render.

`deploy/caddy.py` now renders `surface.ROUTES` for the target, validates the
rendered Caddyfile, and reloads Caddy only when that file changes. The old guard
that refused targets with declared routes was removed after `retire-shelter`; it
does not still block `apps.example.com`. See the deploy file's header for the
reason and the measured proof. The customer target remains subject to the normal
plan-and-explicit-approval gate before any execution.

Empty targets (`dev.example.com`, `staging.example`) render the global block plus any
routes currently declared for those targets.
