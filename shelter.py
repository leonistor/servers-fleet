"""The firewall policy, the intrusion filter, and the unit that supervises the
customer site.

Pure by design: this module returns text and data. It installs nothing and talks to
no host. `deploy/shelter.py` applies it.

The admitted ports are a policy, not a setting: `22` because it is the only way in,
`80` and `443` because the proxy needs them for ACME and traffic. Everything else
is refused at the host, whatever listens behind it — which is what makes the
loopback binds a second line rather than the only one.

The unit exists because the site was a hand-started `bun run prod` inside an
abandoned session scope: `bun run --parallel` forks the web listener and the admin
listener, and `KillMode=control-group` is what stops both when the unit does.
"""

ADMITTED = ("22/tcp", "80/tcp", "443/tcp")

# `ADMITTED` is the fleet-wide edge set: what every target may offer the internet.
# A declared LAN service is a different question — what one target offers its own
# network — so it is rendered from `surface.LAN_SERVICES` per target rather than
# added here, where it would read as a fleet-wide allowance. And a `provider:
# local` target is not firewalled at all, so none of this set applies to it.


def lan_rules(permits) -> list[str]:
    """One `ufw` rule per declared LAN service permit, scoped to its network.

    The rule names the source, not just the port: `ufw allow 445` would admit the
    port from anywhere and turn a LAN service into a public one. Derived from
    `surface.LAN_SERVICES` through `deploy/shelter.py`, so the target that offers a
    service is the target that gets the rule and no other.

    A permit with `port: None` describes an ephemeral listener (avahi's per-
    interface socket) and yields no rule: `ufw` can only admit a port that
    exists, and the declaration does not name one. The firewalled targets are the
    `edge` ones; a `local` target's services are declared for `drift.py`, not
    admitted here.
    """
    rules = []
    for permit in permits:
        port = permit.get("port")
        if port is None:
            continue
        rule = f"ufw allow from {permit['network']} to any port {port}"
        protocol = permit.get("protocol")
        if protocol:
            rule += f" proto {protocol}"
        rules.append(rule)
    return rules


JAIL_PATH = "/etc/fail2ban/jail.d/fleet-sshd.example"
# sshd only, decided with the operator on 2026-11-06: ssh is the only credential
# that yields root, and a Caddy jail would mean owning a journald filter that fails
# silently when Caddy changes its log format.
JAIL_TEXT = "[sshd]\nenabled = true\nbackend = systemd\n"

UNIT_NAME = "storefront-app"
UNIT_PATH = "/etc/systemd/system/storefront-app.service"
APP_DIR = "/srv/storefront-app"
BUN = "/srv/.bun/bin/bun"

RESOLVED_PATH = "/etc/systemd/resolved.conf.d/10-fleet.conf"
# LLMNR answers on 5355/udp to anyone who asks, and the fleet has one listener
# doing it on `dev`. The proxy does not need it.
RESOLVED_TEXT = "[Resolve]\nLLMNR=no\n"


def unit_text() -> str:
    """The systemd unit for the customer site: one unit, two listeners."""
    return f"""\
[Unit]
Description=storefront-app — customer site (web :4321, admin :3000)
Documentation=file://{APP_DIR}/package.json
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=operator
Group=operator
WorkingDirectory={APP_DIR}
# The web child honours HOST (entry.mjs); the admin child takes its address from
# `-H` in the app's own `prod:admin` script, because `next start` ignores HOST.
Environment=HOST=127.0.0.1
Environment=NODE_ENV=production
ExecStart={BUN} run prod
Restart=always
RestartSec=5
# `bun run --parallel` forks both listeners; stopping the unit must stop them both.
KillMode=control-group
TimeoutStopSec=20

[Install]
WantedBy=multi-user.target
"""
