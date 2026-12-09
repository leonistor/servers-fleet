# DNS — zones, records, and manual changes (M9 / D7)

The fleet's one manual surface. `registrar-x` has no API and `godaddy`'s is
unused on purpose (BRIEF D7), so no agent ever calls a registrar API or opens a
registrar dashboard. What an agent produces here is an **instruction** — record
type, name, value, TTL, and the command that verifies it — and then stops
(BRIEF "Operating rules"). A human makes the change and the agent verifies it.

Nothing here is a secret value: no dashboard password, no API token. DKIM keys
are named by selector, not pasted — they live at the provider and are printed
by it whenever needed.

## 1. The zones

| Zone | Registrar / panel | Expiry | Authoritative NS | Class |
|---|---|---|---|---|
| `example.com` | 1API via registrar-x | 2026-12-21 | `dns1-3.registrar-x.com` | owner |
| `example.net` | 1API via registrar-x | 2027-07-09 | `dns1-3.registrar-x.com` | owner |
| `portfolio.example.org` | 1API via registrar-x | 2026-12-22 | `dns1-3.registrar-x.com` | owner |
| `portfolio.example.org` | 1API via registrar-x | 2027-07-05 | `dns1-3.registrar-x.com` | owner |
| `shop.example.org` | Romarg SRL | registered 2017-06-16 | `ns1-4.romarg.com` | **customer** |

- **Owner zones** — the registrar-x dashboard; agent instructions, operator
  clicks. All four publish TTL 3600 and no DNSSEC.
- **The customer zone** — `shop.example.org` is the customer's site and mailbox at
  Romarg. Every change to it is a customer decision first and a dashboard step
  second. It serves TTL 30 and no DNSSEC (ROTLD: inactive).

## 2. The record inventory — checked 2026-11-12 against the authoritative targets;
`example.com` re-read 2026-12-05 when `zeno.dev.example.com` was added

Answers below are from `dns1.registrar-x.com` (owner zones) and
`ns1.romarg.com` (the customer zone), not from a resolver cache. SOA serials
are recorded because the serial is what proves a panel edit published at all.

### `example.com` — SOA serial `2026120500`

| Type | Name | Value | Serves |
|---|---|---|---|
| `A` | `example.com` | `192.0.2.10` | customer target — brand name, no declared route |
| `A` | `www.example.com` | `192.0.2.10` | same |
| `A` | `shop.example.com` | `192.0.2.10` | route `storefront-app` (`surface.ROUTES`) |
| `A` | `analytics.example.com` | `192.0.2.10` | route `storefront-admin` |
| `A` | `dev.example.com` | `203.0.113.34` | `dev` — route `demo-site` plus the prober's two paths |
| `A` | `proposal-site.dev.example.com` | `203.0.113.34` | route `proposal-site` — the client proposal site (node, root of the name) |
| `A` | `zeno.dev.example.com` | `203.0.113.34` | route `zeno` — the customer review of the ZENO store (node, root of the name) |

### `example.net` — SOA serial `2026110906` — the fleet's alert path

| Type | Name | Value | Serves |
|---|---|---|---|
| `A` | `example.net`, `www`, `files`, `target` | `198.51.100.21` | the target; `apps.example.com` is also its ssh name |
| `MX` | `example.net` | `10 mail1.mail-provider.app` | fleet alert mail |
| `TXT` | `example.net` | `v=spf1 a:mail1.mail-provider.app ~all`, plus the mail-provider verify token | sender domain |
| `TXT` | `_dmarc.example.net` | `v=DMARC1; p=quarantine; rua=mailto:dmarc@mail-provider.app` | |
| `TXT` | `_mta-sts.example.net` | `v=STSv1; id=…` (the id rotates with the policy) | |
| `TXT` | `_smtp._tls.example.net` | `v=TLSRPTv1; rua=mailto:ops@example.com` | |
| `TXT` | `arc._domainkey`, `dkim._domainkey` | the DKIM public keys (named here, not pasted) | two selectors |
| `CNAME` | `mta-sts.example.net` | `mta-sts.mail-provider.app` | provider-hosted policy |

### `portfolio.example.org` — SOA serial `2025120900`

| Type | Name | Value | Serves |
|---|---|---|---|
| `A` | `portfolio.example.org`, `www` | `198.51.100.21` | route `leonistor` |

### `portfolio.example.org` — SOA serial `2026082400` — GitHub Pages + Zoho

| Type | Name | Value | Serves |
|---|---|---|---|
| `A` | `portfolio.example.org` | `192.0.2.153` | GitHub Pages (the apex keeps its single A record) |
| `CNAME` | `www` | `leonistor.github.io` | |
| `MX` | `portfolio.example.org` | `10 mx.zoho.eu`, `20 mx2`, `50 mx3` | Zoho mailbox |
| `TXT` | `portfolio.example.org` | `v=spf1 include:zohomail.eu include:zoho.eu ~all` | |
| `TXT` | `zmail._domainkey` | the Zoho DKIM key (named here, not pasted) | |

No `_dmarc` on this zone (checked 2026-11-12). Adding one is a small
improvement, not part of any change this runbook covers.

### `shop.example.org` — SOA serial `2026100803` — the customer's

| Type | Name | Value | Serves |
|---|---|---|---|
| `A` | `shop.example.org` | `192.0.2.10` | customer target, route `storefront-app` |
| `CNAME` | `www.shop.example.org` | `shop.example.org` | follows the apex for free |
| `A` | `mail.shop.example.org` | `203.0.113.74` | the customer's mail host, not a fleet target |
| `MX` | `shop.example.org` | `10 mx01`, `20 mx02`, `30 mx03` `.whmpanels.com` | the customer's email |
| `TXT` | `shop.example.org` | `v=spf1 include:relay.romarg.net -all` | |

Checked 2026-11-12: **no AAAA and no DNSSEC anywhere.** The twelve declared
routes in `surface.ROUTES` are covered by the rows above; the only names in DNS
without a route are `example.com` and `www.example.com` (kept deliberately),
the mail/MTA-STS names, and the CNAMEs that just follow their apex. `staging.example`
is LAN-only and has no public name — nothing to change for it.

## 3. Making a change

### The instruction an agent produces

```
Type:    A
Name:    shop.example.com            zone: example.com (registrar-x)
Value:   192.0.2.10
TTL:     3600                         leave as served unless §5 applies
Verify:  dig +short A shop.example.com @dns1.registrar-x.com   # right after saving
         dig +short A shop.example.com @192.0.2.53               # once propagated
```

Then stop. The operator makes the change; the agent re-runs the verify lines
and records the result. One instruction, one change — never a batch the
operator has to decompose.

### At registrar-x (owner zones)

1. Dashboard → the domain → the DNS record editor.
2. Add or edit the one record. Two SPF records for one name is a permanent
   failure — **merge** an include into the existing record, never add a second.
3. Save, then prove it published (below). The panel's own display is not proof:
   on 2026-11-09 the `example.net` panel's export carried serial `2026110920`
   while all three authoritative targets still answered `2026110900` — the edit
   had never published, and every check against the panel looked fine
   (`monitoring-keys.md`).

### At Romarg (the customer zone)

`shop.example.org` changes happen with the customer's say-so — it is their site and
their mailbox — and are made in the Romarg panel. The panel steps are Romarg's;
what is fixed is the verification, which is the same dig form against
`ns1.romarg.com`. Email records (`MX`, `mail`, the SPF) are the customer's
directly: an agent proposes, the customer decides.

## 4. Verifying a change

```bash
# the serial must have moved since the edit — this is the publish proof
dig +nocmd +noall +answer SOA <zone> @<auth-ns>

# the record itself, from the authoritative target (immediate)
dig +short <type> <name> @<auth-ns>

# what the world sees (resolvers follow within minutes)
dig +short <type> <name> @192.0.2.53

# only after an A/CNAME change: the service itself
curl -sI https://<name> | head -1
```

`<auth-ns>` is `dns1.registrar-x.com` for the owner zones and `ns1.romarg.com`
for `shop.example.org`. The email-record loop with the exact selector names is in
`monitoring-keys.md` §1.

## 5. When a target gets a new address

The recovery case (`recovery.md`): a rebuilt target has an address the old record
does not know. The record, and only a human, closes that gap.

```mermaid
sequenceDiagram
    participant A as Agent
    participant O as Operator
    participant P as Registrar panel
    participant NS as Authoritative NS
    participant RES as Resolvers
    participant C as Caddy on new target
    A->>O: one instruction: type/name/value/TTL/verify
    O->>P: human edits the A record — no agent API
    A->>NS: dig SOA + dig A — serial moved?
    A->>RES: dig @192.0.2.53 until propagated — TTL 3600, shop.example.org 30
    RES-->>C: name resolves to the new address
    C->>C: HTTP-01 on :80 — cert re-issued
    A->>RES: curl -sI https://name — 200
```

| Target | Names to re-point | Zone |
|---|---|---|
| customer target | `shop.example.org` (the `www` CNAME follows), `example.com`, `www`, `shop`, `analytics` | `shop.example.org`, `example.com` |
| `apps.example.com` | `example.net`, `www`, `files`, `server`, `portfolio.example.org`, `www` | `example.net`, `portfolio.example.org` |
| `dev` | `dev.example.com`, `proposal-site.dev.example.com` | `example.com` |
| `staging.example` | nothing — LAN-only | — |

Order: change the A records, verify with `dig`, then let Caddy's HTTP-01
re-issue (D8: HTTP-01 only — the challenge needs port 80 to reach the *new*
address). Until propagation the site reads as "down like a broken deploy"
(`recovery.md`); that is the DNS step being slow, not the deploy being wrong.
Owner-zone TTL is 3600, so expect up to an hour of stale answers; `shop.example.org`
serves TTL 30 and moves in seconds.

Mail never follows a target move: `example.net` mail is mail-provider, `shop.example.org` mail
is whmpanels. No `MX` changes when a target is rebuilt.

## 6. Renewals

Registrar dashboard, operator action, no agent involvement:

- `example.com` expires **2026-12-21** and `portfolio.example.org` **2026-12-22** —
  renew both in early December 2026, before the move decision, not as part of it.
- `example.net` (2027-07-09) and `portfolio.example.org` (2027-07-05) are not urgent.
- `shop.example.org` renewal terms are Romarg's (`.ro`), and it is the customer's
  account. Registered 2017-06-16.

No registrar transfer is planned. If one ever happens: unlock, auth code,
60-day lock afterwards, and the DNS stays wherever it is — registration and
DNS hosting are separate (`docs/research/dns/`).

## 7. Rules that do not lapse

- No registrar API calls, no dashboard credentials in the repository, no
  automation — D7, until the owner decides otherwise in writing.
- One SPF record per name. Merge includes; never add a second.
- `example.net`'s MX/SPF/DKIM/DMARC/MTA-STS/TLS-RPT set is load-bearing for
  fleet paging (`monitoring-keys.md`). A change there can silence every alert.
- `shop.example.org` is the customer's: their approval, their email, their registrar.
- Caddy is HTTP-01 only (D8). No DNS-01, no wildcards, and no proxied/CDN
  record in front of a fleet name — it would break the challenge.

## 8. What is not here

- **The DNS hosting move.** Moving the four owner zones off registrar-x is
  researched and **deferred** until after the December renewals —
  `docs/research/dns/` holds the recommendation (Cloudflare, DNS-only, octoDNS)
  and the four open questions. Nothing is adopted; the owner picks. When it is
  picked up it lands as its own `dns-hosting` change, and this runbook becomes
  the customer-zone procedure plus the registrar half, with the owner zones
  moving to a reviewed `octodns-sync --dry-run` code path.
- **DNSSEC.** Inactive everywhere; enabling it is a separate decision (it needs
  a DS at the registrar).
- **Monitoring record shapes and the sender domain setup** — `monitoring-keys.md`.
