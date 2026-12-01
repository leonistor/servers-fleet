# What M6 has to deliver

Derived from `docs/PLAN.md` (M6), `docs/BRIEF.md` (roles, decisions 1-21), and
`AGENTS.md`; each requirement names the evidence it rests on.

| # | Requirement | Evidence |
|---|---|---|
| R1 | A failed, missing, stale or never-run backup reaches the operator | `PLAN.md`: "the customer's 02:21 failure is the proof that a manual `drift.py` run is not a signal" |
| R2 | Liveness and TLS validity of the public hostnames across three targets — 11 in `surface.ROUTES`, four of them the customer's | `surface.ROUTES`; the customer target carries `shop.example.org` |
| R3 | The customer site's supervision is visible | `storefront-app.service` forks `:4321` (web) and `:3000` (admin); `deploy/shelter.py` |
| R4 | Signals that bite on a host: disk fill, unit death, pending reboot, pending updates | `snapshots/*.json` already collect all four; `AGENTS.md` closes exposure, not capacity |
| R5 | A public status page — **deferred 2026-11-08** by the owner: the prober UI stays private and the page must not be paid for today | `BRIEF.md` targets table: `dev` is "stacks and the public status page"; the deferral is recorded in `findings.md`, "Third round" |
| R6 | A delivery channel to the operator | none exists today: no SMTP relay, no bot, no webhook anywhere in the repo |

R1 is the one that decides the architecture. It is a **dead-man's switch**, not an
uptime check: the signal is the *absence* of a successful run. Nothing in the
current fleet turns an absence into a message; `drift.py` reports staleness only
when a human runs it, which is exactly the failure M6 exists to close.

R2 and R3 overlap by design: `storefront-app.service` forks both listeners, so unit
death takes `:4321` and `:3000` down together. Probing both routed hostnames
(`shop.example.org` and `analytics.example.com`, both already public) is unit-death
detection without an agent on the customer target.

R4 is where "metrics" temptation enters. The four predicates above are answerable
from what the target already knows (`df`, `reboot-required`, `apt list
--upgradable`, `systemctl is-active`); none of them needs a time series. History
is not a requirement here, and no decision this repo makes consumes it.
