# Nezha — deployment facts for this fleet

v2.6.1, observed 2026-11-08 from `nezha.wiki/en_US`, the two repos, the release
metadata, and the `nezhahq/scripts` installers. Chosen by the owner the same day;
this file is what a deploy file and a runbook have to know. Marked ⚠️ where I
could not confirm from a primary source.

**Superseded 2026-11-08, hours after it was chosen.** Nezha was withdrawn when the
owner made a status-code assertion mandatory — the gap in "Monitoring semantics"
below is the reason, and it is the one fact in this file that outlives the stack.
The rest is kept as evidence of what was checked, not as a plan: read it when
someone proposes Nezha again, and when the host-signal split (agent vs pusher)
has to be re-argued.

## Where it installs, and what listens

| Topic | Fact |
|---|---|
| Dashboard asset | `dashboard-linux-amd64.zip`, **32 MB**, single binary with the web frontends embedded — no `assets/` tree to install |
| Agent asset | `nezha-agent_linux_amd64.zip`, **6.9 MB**, single binary |
| Layout | `/opt/nezha/dashboard/app` + `data/` (config and SQLite), `WorkingDirectory=/opt/nezha/dashboard/` |
| Unit | `nezha-dashboard.service`, **no `User=` → runs as root** |
| Config | `data/config.yaml`: `listen_port` (8008), `listen_host`, `site_name`, `language`, `install_host` (what agents dial), `dashboard_host` + `reserved_hosts` (the public hostname), `jwt_secret_key`, `force_auth`, `tls`, `tsdb`, `memory.go_mem_limit_mb` |
| Ports | **UI and agent gRPC share 8008** in v2 (the 5555 of v1 is gone). gRPC is served on `/proto.NezhaService/*` |
| Caddy | documented: one `reverse_proxy @grpcProto` with `transport http { versions h2c }` for the gRPC path, a second `reverse_proxy` for everything else, both to `127.0.0.1:8008` |
| Database | SQLite at `data/sqlite.db`; no external DB. TSDB (VictoriaMetrics) is **off** unless `tsdb.data_path` is set — leaving it off only costs long-range charts |
| Footprint | upstream says single-core / 512 MB is enough; RSS at five targets ⚠️ unverified, expect ~100–200 MB without TSDB |
| Self-monitoring | **there is no automatic "self" target entry** — the dashboard host only appears if an agent runs on it |

Docker-free install is first-class: the official script's *Standalone* branch
does what the deploy file would do by hand.

## The agent, and the two defaults that must be flipped

- Outbound-only: the agent dials `install_host:8008` over gRPC. **No inbound port
  on the monitored host** — the property that lets it run on a target that may not
  grow a listener. It reports every **3 s** (`report_delay`).
- **`disable_command_execute` defaults to `false`**: the agent accepts remote
  commands, a terminal, file management, and remote config read/apply, and it
  runs as **root**. Set it `true` everywhere; anything less is a root shell on
  the customer target reachable from the dashboard.
- **Auto-update defaults to on** (`disable_auto_update: false`, random 30–90 min
  checks against GitHub/Gitee). The guardrail here is that only reviewed deploy
  files execute, so pin it: `disable_auto_update: true` and
  `disable_force_update: true`, and let the deploy file own the version.
- Other useful switches: `disable_nat`, `disable_send_query`,
  `hard_drive_partition_allowlist`, `nic_allowlist`, `tls`/`insecure_tls`.
- No vendor telemetry found; extra outbound is update checks, public-IP discovery
  and a country lookup (all avoidable by the flags above except the IP lookup).

## What it actually measures

| Reported | Not reported |
|---|---|
| CPU, memory, swap, disk used/total (**with a percentage placeholder**), network in/out, load 1/5/15, TCP/UDP connection counts, process count, uptime, temperatures (opt-in), GPU (opt-in) | **failed systemd units**, **reboot-required**, **pending apt updates**, anything about a specific *service's* state |

So R4's four signals split cleanly: disk comes from the agent (where an agent
runs), and units / reboot / updates have to come from the pusher either way.

## Monitoring semantics

- Service monitors accept exactly **three types: 1 HTTP GET, 2 ICMP Ping,
  3 TCPing**. Nothing else is scheduled.
- An `https://` target also monitors its **certificate** (expiry, change,
  expired) and can alert on a **latency range**.
- **There is no documented status-code or response-body assertion** (verified on
  the services page, 2026-11-08). The HTTP monitor is a reachability probe: a
  Caddy `502` is a complete HTTP response and reads as *up*. That is a real gap
  against "the customer's site loads", and the only honest fixes are to test it
  empirically in slice 1 or to carry a small status assertion in the pusher.
- **"Enable Failure Notification" defaults to off per monitor** — a monitor that
  is added and left alone is silent.
- Alert rules are a JSON array of `{type, duration, min, max, cover, ignore}`;
  `duration ≥ 3`, the window is `duration × 3 s`, and a threshold rule fires when
  the value is out of range for **> 70 %** of that window. Types include `offline`.
- **Offline detection**: online means a report within the last 30 s; metric rules
  treat reports older than **6 s** as unknown; with a 3 s report interval an
  `offline` rule at `duration: 10` alerts roughly 30 s after the target stops
  talking. This is the fleet's target-down detector, and it needs an agent on the target.
- **No dead-man's switch / cron-heartbeat monitor exists.** `Tasks/CRON` is Nezha
  *running* commands on agents — the opposite of "a job did not run".
- Alerts: **Always** (retries during an incident, muted for an interval) or
  **Once** per incident/recovery. Per-recipient success tracking with retry.

## Notification, and how email fits

Nezha's notification methods are, in effect, **a generic webhook you template**:
URL, method, `FORM`/`JSON`, **custom headers**, body with placeholders
(`#NEZHA#`, `#SERVER.CPU#`, `#DATETIME#`, …). The official examples list Telegram,
Slack, Bark, Matrix, DingTalk, and **email via SendCloud's HTTP API** — there is
**no built-in SMTP**.

That is exactly the shape `mail-provider.app` needs: one notification method whose
URL is `https://mail-provider.app/api/v1/send`, one `Authorization` header, and a
JSON body built from placeholders. Two constraints from the dashboard apply: the
webhook URL must be public (localhost, private and reserved targets are refused —
mail-provider is public, so fine) and redirects are not followed.

## The public page

There is **no multi-view status-page feature**. The single public surface is the
user frontend served at `/`, per target group, with per-target **"Hide for
Guests"** and per-service **"Hidden from Visitors"**. Hidden items are still
monitored and still alarm. A global `force_auth` exists — and setting it turns
the public page into a login wall, so "public status page" and "locked-down
dashboard" are the same switch, not two settings. Whatever is decided, the admin
login and the API are behind the same hostname that publishes the page.

## Configuration as code — an applier, not a renderer

- `/api/v1`, JSON `{success,data}`, auth by **PAT** (`Authorization: Bearer
  nzp_…`, created in Settings → API Tokens) with scopes
  `nezha:{service,alertrule,notification,notification-group,…}:{read,write,delete}`.
- Endpoints exist to create/list/update service monitors, alert rules,
  notification methods and notification groups, which is enough for an
  idempotent reconciler: read, diff, create/update, delete what the declaration
  no longer names.
- ⚠️ Not everything is reachable: `PATCH /api/v1/setting` takes a **full**
  `SettingForm` and is not a merge-patch (omitting a field can clear it), some
  settings are file-only (edit YAML + restart), and first-admin creation and PAT
  issuance are UI steps.
- MCP is `POST /mcp`, PAT-only, `enable_mcp` off by default; its tools include
  `server.exec` and `fs.*`. Do not enable it.

## Operations

- **Backup:** a plain copy of the running `data/` is explicitly not safe. Stop
  `nezha-dashboard` and `tar` `data/` (`config.yaml` + `sqlite.db`), or take
  `sqlite3 .backup` against the live file. The dashboard holds real state — the
  monitor list is now part of the fleet's declaration of intent — so it needs an
  entry in `surface.py`'s backup declaration like any other SQLite store.
- **Upgrade:** the script's only path is "download latest, replace `app`,
  restart"; migrations run on startup. Back up first, and never open a
  newer-migrated database with an older binary.
- **CVE-2026-47124 / GHSA-hvv7-hfrh-7gxj** (moderate, CWE-200): any authenticated
  non-admin could read every target's telemetry over the status WebSocket.
  Published 2026-06-12; fixed within the v2.6 line (the exact fix version is
  ⚠️ unconfirmed). Treat the dashboard as an internet-facing admin surface and
  keep it current.
- Licence is **WTFPL**; upstream support is **Chinese-first**, with bilingual
  docs and a mixed GitHub.

## What slice 1 has to do with all this

1. Install the dashboard from the pinned `dashboard-linux-amd64.zip` + sha256, as
   a unit the deploy file owns, on `127.0.0.1:8008` behind Caddy with the h2c
   gRPC route; `dashboard_host`/`reserved_hosts` set, `force_auth` decided,
   TSDB off.
2. Install an agent on `dev`, `apps`, `staging` with **`disable_command_execute`,
   `disable_auto_update` and `disable_force_update` all true** — and not on the
   customer target (see `findings.md`).
3. Create the 11 route monitors from `surface.py` via the API, with
   **failure notification enabled explicitly** and a certificate rule.
4. Point one notification method at the `mail-provider` send API.
5. Empirically test the one gap: serve a `502` on a test route and confirm
   whether Nezha reports it up. Record the answer; it decides whether the pusher
   carries a status assertion for the customer hostnames.
