"""The declared surface (library module; `inventory.py` is the pyinfra adapter).

This module is the authoritative record of what the fleet is supposed to contain:
targets and their risk classes, the routes that make anything public, the
deployments behind those routes, where they keep data, and which environment file
carries their secrets by name.

Nothing here performs work. It declares, it validates, and it is importable by
both pyinfra (as an inventory) and the observation code (as a baseline).

Run `python3 inventory.py` for a summary, or `python3 inventory.py --validate`
to validate and exit non-zero on a bad declaration.
"""

from __future__ import annotations

import importlib.util
import ipaddress
import pathlib
import re
import sys

import stacks_decl

# A target's risk class decides every policy that applies to it. Nothing may
# key on the words "production" or "staging" — see docs/BRIEF.md, D-decisions.
RISK_CLASSES = frozenset({"customer", "internal", "scratch"})

# Names beginning with this are test-bed guests rather than fleet members. The
# prefix is the whole safety property: it is narrow and greppable, and
# `risk_of` refuses every name it does not recognise instead of defaulting.
TEST_BED_PREFIX = "vm-"

# Labels that name a role rather than a target. A short name skips them, because
# `storefront.example.com` and `apps.example.com` are told apart by their domain
# and "server" tells nothing apart. Every other target's first label is its own.
ROLE_LABELS = frozenset({"server", "www"})

# What an upstream may be. Anything else is invalid, because only the reverse
# proxy may listen publicly.
UPSTREAM_KINDS = frozenset({"file", "port", "container"})

DEPLOY_SHAPES = frozenset({"static", "process", "container"})

EXPOSURES = frozenset({"public", "internal", "absent"})

# How a path is captured. One meaning each, so the job never has to guess:
#   sqlite    one database, taken with `sqlite3 .backup` against a live writer
#   files     no live writer; copied as-is, with restic excludes
#   quiesced  stop the named unit or container, copy, start again
#   archive   never scheduled — only the pre-retirement run takes it
BACKUP_KINDS = frozenset({"sqlite", "files", "quiesced", "archive"})

# What a deployment is left with before it retires. There is no default: a
# retiring deployment has to state one, because the wrong answer here is data
# nobody kept. `required` means the archive pass must take it; `skip` means the
# recurring capture is the last copy kept, and the reason says why that is enough.
PRE_RETIREMENT_STANCES = frozenset({"required", "skip"})

# How a deployment stays running. `systemd` means a unit runs it, and that unit's
# name travels beside it in `unit`; `compose` means the deployment's own stack file,
# named by `stack`, is converged by the stacks deploy and kept up by Docker's restart
# policy; `n/a` is for a static site nothing runs. The field is never absent, because
# a reader cannot tell an oversight from a fact.
SUPERVISION_KINDS = frozenset({"none", "n/a", "systemd", "compose"})

# The methods a path handle may accept. Anything outside GET and HEAD is a write,
# and a write must name the credential it requires.
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"})
READ_ONLY_METHODS = frozenset({"GET", "HEAD"})


class InventoryError(Exception):
    """The declaration contradicts itself or the rules in the spec."""


TARGETS = {
    "storefront.example.com": {
        "risk": "customer",
        "provider": "cloud-a",
        "os": "debian-13",
        "arch": "x86_64",
        "ssh_user": "operator",
        "resources": "4 vCPU / 7 GB / 75 GB",
        "role": "the paying customer's live site",
        # An address is declared only because something needs to reference it by
        # name (an allowlist); it is not a fact this repository re-checks.
        "address": "192.0.2.10",
    },
    "apps.example.com": {
        "risk": "internal",
        "provider": "cloud-a",
        "os": "debian-13",
        "arch": "x86_64",
        "ssh_user": "operator",
        "resources": "4 vCPU / 7 GB / 75 GB",
        "role": "apps and low-resource stacks",
        # Declared for the same reason: a route handle names this target in its
        # allowlist. Not re-checked here.
        "address": "198.51.100.21",
    },
    "dev.example.com": {
        "risk": "internal",
        "provider": "cloud-b",
        "os": "debian-13",
        "arch": "x86_64",
        "ssh_user": "operator",
        "address": "203.0.113.34",
        "resources": "2 vCPU / 4 GB / 80 GB",
        "role": "stacks and the prober; the public status page is deferred (D10)",
        # The one target running the prober. Read through `prober_target()`, the
        # way the mirror is read through `mirror_target()`: the console borrows
        # this target's SSH relationship to read the prober's statuses and the pusher
        # posts to it, so the name is declared once and derived twice.
        "prober": True,
    },
    "staging.example": {
        "risk": "scratch",
        "provider": "local",
        "os": "debian-13",
        "arch": "x86_64",
        "ssh_user": "operator",
        "address": "10.20.30.13",
        "resources": "8 threads / 15.7 GB / 238 GB SSD",
        "role": "staging and backup mirror",
        # The one target holding the LAN mirror. `deploy/backup.py` asks for this
        # instead of naming the host, so replacing the target or adding a second one
        # is a declaration change. At most one target may carry it.
        "mirror": True,
    },
    "vault.example": {
        "risk": "internal",
        "provider": "local",
        "os": "debian-13",
        "arch": "x86_64",
        "ssh_user": "operator",
        "address": "10.20.30.12",
        "resources": "4 threads / 7.6 GB / 256 GB SSD + 4×4 TB RAID6",
        "role": "the fleet's durable second copy, and this Mac's Time Machine host",
        # The one target holding the durable copy. Read through
        # `durable_copy_target()`, the way the mirror is read through
        # `mirror_target()`; at most one target may carry it, and never a
        # `scratch` one. A copy held here is a durability tier, which the mirror
        # is not.
        "durable_copy": True,
    },
    "home.example": {
        "risk": "internal",
        "provider": "local",
        "os": "debian-13",
        "arch": "x86_64",
        "ssh_user": "operator",
        "resources": "4 threads / 31 GB / 225 GB SSD, plus a 931 GB disk that is "
                     "operator-owned and that no deploy touches",
        "role": "personal stacks: the home LAN's container host, whose stacks are "
                "compose files in this repository and whose listeners are declared "
                "one permit at a time (D40); nothing on it is probed, no pusher runs "
                "there, and only its /etc is captured",
        # No `address`: the target holds a DHCP lease on the home LAN, and an address
        # is declared only when something must resolve one (a route's
        # `allow_from`). Nothing does. A lease that moves would leave a stale
        # address in a field nothing re-checks, which is worse than no field.
        # The one target hosting the stacks. Read through `stacks_target()`, so
        # `deploy/stacks.py` and the dashboard join a stack to the box it runs on
        # without either naming the host a second time. At most one target may
        # carry it.
        "stacks": True,
    },
}


# A new project's own database may not land on every target (D16): `dev` is sized for
# stacks and a local target exists to be quiet and easy. `DATABASE_TARGET` is where
# such a project goes instead. Both are facts about the fleet, declared here
# rather than spelled into the command that enforces them.
NO_NEW_DATABASE_TARGETS = frozenset({"dev.example.com", "staging.example"})
DATABASE_TARGET = "apps.example.com"


def short_name(target: str) -> str:
    """A target's short name, derived from its declared key.

    Prose and messages use it, so a target is named in the declaration and
    nowhere else, and a second form cannot drift from the first. The first label
    that is not a role (`ROLE_LABELS`) is the name: `apps.example.com` →
    `apps`, `home.example` → `home`. Uniqueness across the fleet is
    `target_short_names`'s business; this derives one name, declared or not,
    because a deploy plan may be aimed at a test-bed guest.
    """
    labels = [label for label in target.split(".") if label]
    if not labels:
        raise InventoryError(f"{target!r} has no label to derive a short name from")
    for label in labels:
        if label not in ROLE_LABELS:
            return label
    raise InventoryError(
        f"{target!r} is made only of role labels {sorted(ROLE_LABELS)}, so it has "
        "no short name"
    )


def target_short_names(targets=None) -> dict[str, str]:
    """Every declared target's short name, with collisions refused.

    Two targets deriving one short name is not a convention to settle: the short
    name is what prose and messages use, so a collision would make it ambiguous
    exactly where it is meant to be a shorthand.
    """
    targets = TARGETS if targets is None else targets
    names = {name: short_name(name) for name in targets}
    by_short: dict[str, list[str]] = {}
    for name, short in names.items():
        by_short.setdefault(short, []).append(name)
    collided = {short: sorted(owners) for short, owners in by_short.items() if len(owners) > 1}
    if collided:
        raise InventoryError(
            "targets derive the same short name: "
            + "; ".join(f"{short} from {owners}" for short, owners in sorted(collided.items()))
        )
    return names


def prober_target(targets=None) -> str:
    """The target that runs the prober.

    Exactly one carries the role. A fleet without one has a monitor nobody reads,
    and two leave "where do these statuses come from" unanswered, so the
    ambiguity is refused here rather than picked silently.
    """
    targets = TARGETS if targets is None else targets
    probers = [name for name, target in targets.items() if target.get("prober")]
    if len(probers) != 1:
        raise InventoryError(
            f"exactly one target must declare the prober; found {sorted(probers)}"
        )
    return probers[0]


def mirror_target(targets=None) -> str | None:
    """The target that holds the LAN mirror, or None when the fleet has none.

    A mirror is a cache, not a durability tier, so a fleet without one is valid.
    Two is not: there would be two caches and no answer to "which one restores
    this", so the ambiguity is refused here rather than picked silently.
    """
    targets = TARGETS if targets is None else targets
    mirrors = [name for name, target in targets.items() if target.get("mirror")]
    if len(mirrors) > 1:
        raise InventoryError(f"more than one target declares a mirror: {sorted(mirrors)}")
    return mirrors[0] if mirrors else None


def durable_copy_target(targets=None) -> str | None:
    """The target that holds the durable copy, or None when the fleet has none.

    The copy is the durability tier, read from the object store by its holder and
    written to local disk; the `mirror` flag keeps its own name and meaning beside
    this one, because one flag with two meanings is exactly the ambiguity this
    accessor exists to remove. A fleet without a holder is valid — the object
    store is still a copy. Two is not: there would be two copies and no record of
    which one restores this, so the ambiguity is refused here rather than picked
    silently.
    """
    targets = TARGETS if targets is None else targets
    holders = [name for name, target in targets.items() if target.get("durable_copy")]
    if len(holders) > 1:
        raise InventoryError(f"more than one target declares the durable copy: {sorted(holders)}")
    return holders[0] if holders else None


def stacks_target(targets=None) -> str | None:
    """The default target for stacks, or None when the fleet declares none.

    A stack is a directory of compose files in this repository, placed on its
    target at `/srv/tools/<slug>/` and admitted by a `LAN_SERVICES` permit (D40);
    which target that is was prose in the role until the dashboard needed to join
    a stack to the observation of the box it runs on. It is declared once here,
    read through this accessor the way the mirror and the durable copy are. A
    fleet without one is valid; two is not, because there would be two answers to
    where a stack's containers were observed.

    This is a *default*, not a limit: a stack that graduates to a deployment runs
    on that deployment's target, and `stack_target` is the accessor that answers
    for a slug.
    """
    targets = TARGETS if targets is None else targets
    hosts = [name for name, target in targets.items() if target.get("stacks")]
    if len(hosts) > 1:
        raise InventoryError(f"more than one target declares the stacks host: {sorted(hosts)}")
    return hosts[0] if hosts else None


def stack_target(slug: str, deployments=None, targets=None) -> str | None:
    """Where a stack runs.

    A deployment that names the stack in `stack` owns its target, and that is what
    graduating a stack means; every other stack stays on the default stacks host.
    One answer for the deploy, the console and the tests, because two answers would
    be two places a stack's containers could be observed.
    """
    deployments = DEPLOYMENTS if deployments is None else deployments
    targets = TARGETS if targets is None else targets
    for deployment in deployments.values():
        if deployment.get("stack") == slug:
            return deployment["target"]
    return stacks_target(targets)


def risk_of(name: str, targets=None) -> str:
    """The risk class of the host a deploy file is planning for.

    A deploy file used to index `TARGETS` directly, which is right for the fleet
    and wrong for the one case it must also handle: applying a real deploy file to
    a disposable test-bed guest. A guest is deliberately not declared — `TARGETS`
    drives the pyinfra host list, the backup stagger and the monitor targets, so a
    guest there would become a host for every deploy file by default.

    So the answer is one of exactly three things, and `scratch` is granted only to
    a `vm-*` name. Anything else raises, because a typo must not quietly weaken a
    gate by resolving to the weakest class.
    """
    targets = TARGETS if targets is None else targets
    if name in targets:
        return targets[name]["risk"]
    if name.startswith(TEST_BED_PREFIX):
        return "scratch"
    raise InventoryError(
        f"no risk class for {name!r}: it is not a declared target and does not "
        f"begin with the test-bed prefix {TEST_BED_PREFIX!r}"
    )


def virt_sockets(target: str, virt=None) -> set[tuple[str, int]]:
    """The non-loopback sockets a test-bed host is expected to listen on.

    Empty for every other host, so a stray `allowed_sockets` on a target that does
    not host the bed grants nothing.
    """
    virt = VIRT if virt is None else virt
    spec = virt.get(target) or {}
    return {
        (socket["protocol"], socket["port"])
        for socket in spec.get("allowed_sockets") or []
    }


# Sockets a host holds as a *client* rather than as a service: it opened them to
# receive a reply. A DHCP client binds the wildcard on `udp/68` so the lease
# renewal reaches it, and it cannot be moved to loopback without losing the
# address; the listener scan cannot tell that apart from a service facing the
# world. Declared here, with the reason, so the allowance is a reviewed fact
# instead of a filter inside the scan — and so a new entry has to answer "why
# can this not be loopback?", which is the question the rule exists to ask.
CLIENT_SOCKETS = {
    ("udp", 68): "dhcp client — how this target holds its address; it receives the "
                 "lease reply and serves nothing",
    ("udp", 546): "dhcpv6 client — the IPv6 half of the same lease renewal, bound on "
                  "the interface's link-local address. It receives a reply and serves "
                  "nothing. Declared because a link-local bind is not a loopback bind, "
                  "so the listener scan reports it and the declaration has to answer "
                  "for it (D39).",
}


def client_sockets(sockets=None) -> set[tuple[str, int]]:
    """The declared client sockets, as a set for the exposure scan."""
    sockets = CLIENT_SOCKETS if sockets is None else sockets
    return set(sockets)


# Services a declared target offers to one private network. A fourth question
# beside the three above: not what the fleet serves publicly (`EDGE_LISTENERS` in
# `drift.py`), not what a disposable host must hold (`VIRT`), not what a host holds
# as a client (`CLIENT_SOCKETS`), but what one target offers its own network. Each
# permit names its target, the network it is offered to, and why it cannot be
# loopback; a permit that is not scoped to a network is refused, because a
# fleet-wide `445` is an exposure rather than a service.
LAN_SERVICES = {
    "home.example": [
        {
            "protocol": "tcp",
            "port": 3080,
            "network": "10.20.30.0/24",
            "reason": "the shelf UI and its keyed API: the book chat the owner reads, and "
                      "the surface other projects call with an Agent API key. Published "
                      "on the home LAN by D41/D62; the admin panel beside it stays "
                      "loopback.",
        },
        {
            "protocol": "tcp",
            "port": 9621,
            "network": "10.20.30.0/24",
            "reason": "the books retrieval server (LightRAG): its WebUI and its API, "
                      "unauthenticated on the home LAN by D41 — an internal stack whose "
                      "owner found a key on every visit more trouble than the LAN is worth. "
                      "Anything on this subnet can therefore query it (spending OpenRouter "
                      "credits) and delete documents; that is the stated trade, and the "
                      "reason a loopback bind is not used: it would put the chat on the "
                      "workstation only, and the point is asking a question from a phone "
                      "while reading.",
        },
    ],
    "vault.example": [
        {
            "protocol": "tcp",
            "port": 445,
            "network": "10.20.30.0/24",
            "reason": "Samba serves this Mac's Time Machine destination over the LAN. "
                      "Time Machine drives its own mount unattended, so a loopback bind "
                      "behind an ssh tunnel would turn every interrupted backup into a "
                      "client-side mystery; the permit is the LAN, never the internet.",
        },
        {
            "protocol": "tcp",
            "port": 139,
            "network": "10.20.30.0/24",
            "reason": "Samba's NetBIOS session service. `smbd` binds it whether or not "
                      "`disable netbios` is set, and it serves the same shares on 445 — "
                      "declared because it listens, not because anything here needs it.",
        },
        {
            "protocol": "udp",
            "port": 5353,
            "network": "10.20.30.0/24",
            "reason": "mDNS, through avahi: how this Mac finds the Time Machine share "
                      "without being told its address. A LAN discovery protocol is the "
                      "opposite of a public listener, and the target is a home target.",
        },
        {
            "protocol": "udp",
            "port": None,
            "network": "10.20.30.0/24",
            "reason": "Avahi's per-interface unicast socket, on an ephemeral port that "
                      "changes at every start, for the legacy mDNS answers it owes the "
                      "LAN. Declared without a port because the only alternative is a "
                      "permit inferred from the process that bound it, which this "
                      "declaration does not do.",
        },
    ],
}


def lan_permits(target: str, services=None) -> list[dict]:
    """The declared LAN service permits for one target, in declaration order."""
    services = LAN_SERVICES if services is None else services
    return list(services.get(target) or [])


def lan_services(target: str, services=None) -> set[tuple[str, int | None]]:
    """The `(protocol, port)` sockets one target offers its own network.

    Beside `virt_sockets()` and `client_sockets()` so the exposure scan asks by
    target and adds only what that target may hold — a permit declared for another
    host grants nothing here. A permit with `port: None` is a wildcard for that
    protocol: the service binds an ephemeral port, and the declaration says so
    once rather than the scan inferring it from the process.
    """
    return {(permit["protocol"], permit["port"]) for permit in lan_permits(target, services)}


def is_local(name: str, targets=None) -> bool:
    """Whether a target is a home target, and therefore trusted rather than hardened.

    `provider` decides the threat model; the risk class decides only what an agent
    may do. An internet-facing target is `edge` and is hardened — firewall,
    loopback binds, no discovery daemons. A `local` target is on this LAN and is
    trusted: its listeners are declared, not closed, because an attacker already
    on the LAN has won and the target exists to be quiet and easy. See `AGENTS.md`,
    "Exposure is declared per target".
    """
    targets = TARGETS if targets is None else targets
    target = targets.get(name)
    return bool(target) and target.get("provider") == "local"



# Every public name, exactly as the two live Caddy configurations define it.
# One entry per hostname, so "two routes claim one name" is detectable.
#
# A route MAY also carry `paths`: a list of handles that split one hostname by
# path, so a private service is reachable at one path without publishing its
# hostname or its UI. Each handle names a `path` (leading `/`, unique within the
# host), an `upstream` of the same three kinds a whole-host route uses, an
# optional `allow_from` naming targets whose declared `address` is admitted, and
# an optional `methods` list. A handle with no `methods` is read-only; a handle
# that accepts a write must name the `credential` it requires, by name only.
#
# A route MAY also carry `expect_status`: the probe expectation, default `== 200`.
# It exists for a route whose correct answer is not 200 (an object store's API
# refuses `/`), so the monitor does not page forever over a healthy route. A 5xx
# still fails either way.
#
# A route is one hostname, one target, one deployment and one upstream. A file
# upstream is a directory served from disk; a port upstream is a loopback service
# behind the proxy. `paths` splits a hostname by path where a second service needs
# its own handle.
ROUTES = [
    # storefront.example.com
    {"host": "shop.example.org", "target": "storefront.example.com", "deployment": "storefront-app",
     "upstream": {"kind": "port", "value": 4321}},
    {"host": "www.shop.example.org", "target": "storefront.example.com", "deployment": "storefront-app",
     "upstream": {"kind": "port", "value": 4321}},
    {"host": "shop.example.com", "target": "storefront.example.com", "deployment": "storefront-app",
     "upstream": {"kind": "port", "value": 4321}},
    {"host": "analytics.example.com", "target": "storefront.example.com", "deployment": "storefront-admin",
     "upstream": {"kind": "port", "value": 3000}},
    {"host": "example.net", "target": "apps.example.com", "deployment": "apps-site",
     "upstream": {"kind": "file", "value": "/var/web/example.net"}},
    {"host": "www.example.net", "target": "apps.example.com", "deployment": "apps-site",
     "upstream": {"kind": "file", "value": "/var/web/example.net"}},
    {"host": "apps.example.com", "target": "apps.example.com", "deployment": "apps-site",
     "upstream": {"kind": "file", "value": "/var/web/example.net"}},
    {"host": "portfolio.example.org", "target": "apps.example.com", "deployment": "leonistor",
     "upstream": {"kind": "file", "value": "/var/web/portfolio.example.org"}},
    {"host": "www.portfolio.example.org", "target": "apps.example.com", "deployment": "leonistor",
     "upstream": {"kind": "file", "value": "/var/web/portfolio.example.org"}},
    # The file sharing surface: one app over `/srv/files`, both the listing and the
    # upload. Loopback 8090 is the proxy's upstream; the app owns shares, the admin
    # credential and the archive cap.
    {"host": "files.example.net", "target": "apps.example.com", "deployment": "files",
     "upstream": {"kind": "port", "value": 8090}},

    # The board: the app on 5173 and its object store on 9000, both loopback. The store
    # answers `/` with a refusal (it is an S3 API, not a page), so the probe asserts
    # "not broken" rather than 200 — the same shape `files.example.net` has.
    {"host": "board.example.net", "target": "apps.example.com", "deployment": "board",
     "upstream": {"kind": "port", "value": 5173}},
    {"host": "board-files.example.net", "target": "apps.example.com", "deployment": "board",
     "upstream": {"kind": "port", "value": 9000}, "expect_status": "< 500"},

    # The bookmarks library: the fork's daemon on 3210, carrying its own credential.
    # `/` is a 401 to a request without a browser's Accept, so the route declares the
    # app's unauthenticated health path and both probes request it; the certificate
    # condition is unchanged. The app is the credential — a plain reverse_proxy.
    {"host": "bookmarks.example.net", "target": "apps.example.com",
     "deployment": "grimoire", "upstream": {"kind": "port", "value": 3210},
     "probe_path": "/health"},

    # dev.example.com — the first route rendered on this target. The name already
    # resolves, so the certificate issues on the first apply; a project subdomain
    # would have meant a manual record at the registrar before HTTPS could work.
    # The prober on this target is private (loopback :8080); two paths reach it.
    {"host": "dev.example.com", "target": "dev.example.com", "deployment": "demo-site",
     "upstream": {"kind": "file", "value": "/var/web/demo-site"},
     "paths": [
         # the watchdog on a sheep probes this; the allowlist is the whole gate
         {"path": "/health", "upstream": {"kind": "port", "value": 8080},
          "allow_from": ["apps.example.com"]},
         # the same watchdog reads every endpoint's last result, so the weekly
         # digest can report real ages rather than "no news"
         {"path": "/api/v1/endpoints/statuses", "upstream": {"kind": "port", "value": 8080},
          "allow_from": ["apps.example.com"]},
         # every pusher posts here; gatus itself enforces the per-endpoint token,
         # so the credential is named rather than held by the proxy
         {"path": "/api/v1/endpoints/*/external", "upstream": {"kind": "port", "value": 8080},
          "methods": ["POST"], "credential": "gatus-push-token"},
     ]},

]


# What sits behind each route. `exposure` is what makes "orphaned" a test rather
# than a judgement: a public deployment must have a route, an internal one must
# not have one, and an absent one is declared but not running.
DEPLOYMENTS = {
    # --- storefront.example.com
    "storefront-app": {
        "target": "storefront.example.com",
        "shape": "process",
        "exposure": "public",
        "supervision": "systemd",
        "unit": "storefront-app.service",
        "purpose": "the customer's public catalogue: the products and services HCT "
                   "sells, in Romanian and English",
        "note": "the unit `storefront-app.service` forks the web child on :4321 and the "
                "admin on :3000, so stopping the unit stops the pair",
    },
    "storefront-admin": {
        "target": "storefront.example.com",
        "shape": "process",
        "exposure": "public",
        "supervision": "systemd",
        "unit": "storefront-app.service",
        "purpose": "the customer's back office: the catalogue and content HCT staff edit",
        "note": "the project's Payload CMS admin behind `next-server` on :3000, "
                "routed under the misleading name analytics.example.com; it shares "
                "`storefront-app.service` with the web child",
    },

    # --- apps.example.com
    "apps-site": {
        "target": "apps.example.com",
        "shape": "static",
        "exposure": "public",
        "supervision": "n/a",
        "purpose": "the apps project's public page, served from the target",
    },
    "leonistor": {
        "target": "apps.example.com",
        "shape": "static",
        "exposure": "public",
        "supervision": "n/a",
        "purpose": "my own site: who I am and what I build",
    },
    "files": {
        "target": "apps.example.com",
        "shape": "container",
        "exposure": "public",
        "supervision": "compose",
        "stack": "filebrowser-quantum",
        "purpose": "the file sharing surface: one root, anonymous read shares and an "
                   "authenticated write path",
        "note": "FileBrowser Quantum over /srv/files: one container, one root, no "
                "publish step. The old two-halves drop (dufs plus the proxy listing) "
                "is retired with this deployment.",
    },
    "board": {
        "target": "apps.example.com",
        "shape": "container",
        "exposure": "public",
        "supervision": "compose",
        "stack": "board",
        "purpose": "the project board partners and customers read",
        "note": "Kaneo with its own PostgreSQL and Silo object store: three containers, "
                "one stack file, converged by deploy/stacks.py on this target and kept "
                "up by docker.service and the restart policy",
    },
    "grimoire": {
        "target": "apps.example.com",
        "shape": "container",
        "exposure": "public",
        "supervision": "compose",
        "stack": "grimoire",
        "purpose": "my bookmarks library, reachable from anywhere: a passkey for me, a "
                   "scoped integration token for agents",
        "note": "the fork of goniszewski/grimoire: one Bun daemon serving the API and "
                "the SPA, authenticated by the app itself. The route is a plain "
                "reverse_proxy — the app is the credential, not `forward_auth`.",
    },
    # --- dev.example.com
    "demo-site": {
        "target": "dev.example.com",
        "shape": "static",
        "exposure": "public",
        "supervision": "n/a",
        "purpose": "the lab mouse: a throwaway site that proves the build, render and "
                   "deploy loop",
        "note": "the lab mouse: a built static site installed by deploy/unpe.py from "
                "the document root its route names, to exercise the render/deploy loop",
    },
}


# What the operator runs from the workstation. An instrument is declared for one
# reason: so the fleet's one view can show it beside the targets, stacks and apps
# (D52, amending D49). It has no deployment, route, permit, capture or observer —
# nothing in this repository executes it — and its absence is never a drift
# finding. `runs_on` is the literal "workstation" or a declared target's name,
# never a pseudo-target: a workstation in `TARGETS` would be observed, drifted and
# expected to answer ssh, none of which is true.
WORKSTATION = "workstation"

INSTRUMENTS = {
    "backup-dev": {
        "runs_on": WORKSTATION,
        "purpose": "the Mac-side copy of ~/work, taken before a project is trusted to "
                   "the fleet's own captures",
        "source": "~/backup-dev.sh",
    },
    "fleet-console": {
        "runs_on": WORKSTATION,
        "purpose": "the read-only projection of the declaration, the snapshots and the "
                   "prober's statuses, served on loopback; an instrument by D51",
        "source": "console_server.py and ui/ in this repository",
    },
    "book-corpus": {
        "runs_on": WORKSTATION,
        "purpose": "the shelf manifest, conversion and ingest that feed the librechat "
                   "and books-rag stacks; the repository owns the corpus (D50)",
        "source": "~/work/rag-books-set",
    },
}


# Where each deployment keeps state. `persists_state` is what lets the
# observation tell "nothing to back up" apart from "nobody declared the data".
# A deployment that persists state but declares no path is reported as
# `unbacked` drift — it is a finding, not an invalid declaration.
DATA = {
    "storefront-app": {
        "persists_state": True,
        "paths": ["/srv/storefront-app/db", "/srv/storefront-app/backups"],
        "note": "storefront.db plus its WAL and the hand-made dumps; newest dump was "
                "2026-09-08 at the time of the survey",
    },
    "storefront-admin": {
        "persists_state": True,
        "paths": ["/srv/storefront-app/db"],
        "note": "the Payload CMS shares the project's SQLite store with the web app",
    },
    "apps-site": {"persists_state": False, "paths": []},
    "leonistor": {"persists_state": False, "paths": []},
    # The transfer surface's own state: users, shares and settings. The file root
    # itself is transfer content, not state; a rebuild recreates it empty and the
    # durable copy of anything in it is wherever the owner keeps it (`data-backup`,
    # "Content that exists to be transferred").
    "files": {"persists_state": True, "paths": ["/srv/filebrowser/data"]},
    # One root, because the whole stack directory is the state: the database, the object
    # store and the compose file that describes them. The env files inside it are excluded
    # from the directory copy and captured once by `ENV_FILES`.
    "board": {"persists_state": True, "paths": ["/srv/tools/board"]},
    # One root: the SQLite library, the media beside it and the compose file that
    # names the image. The auth material lives in the database, so a restore keeps
    # the owner's passkey and the signing key — no second store, no second recovery.
    "grimoire": {"persists_state": True, "paths": ["/srv/tools/grimoire/data"]},
    # A static site is rebuilt from its repository; the built tree on the target is an
    # artifact, not state. Stating that keeps "nothing to back up" a decision
    # rather than a path nobody declared.
    "demo-site": {"persists_state": False, "paths": []},
}


# How each deployment's state is captured — the method, not the directory. The
# paths are ordered: a database is taken before the tree it sits in, so a restore
# reads the consistent copy rather than files that were live while copied. A
# deployment either captures something itself or names the deployment that
# captures the same thing; a persisting deployment with neither is a fault.
BACKUP = {
    "storefront-app": {
        "captures": [
            {"path": "/srv/storefront-app/db/storefront.db", "kind": "sqlite"},
            {"path": "/srv/storefront-app/backups", "kind": "files"},
        ],
    },
    # The Payload admin shares the web app's SQLite store, so it is captured once
    # through `storefront-app` rather than taken twice or split by guesswork.
    "storefront-admin": {"shared_with": "storefront-app"},
    # The whole directory, stopped first: PostgreSQL and Silo have live writers, and one
    # compose stop covers all three containers. The two env files are excluded from this
    # copy so each secret is taken once — as its own `files` entry from `ENV_FILES`.
    "board": {
        "captures": [
            {"path": "/srv/tools/board", "kind": "quiesced",
             "stop": "compose:/srv/tools/board", "exclude": ["env", "silo.env"]},
        ],
    },
    # The library: the database with `.backup` while the daemon runs, and the media
    # beside it copied live. Neither needs a stop — SQLite's backup is consistent
    # with a live writer, and the media directory is append-only. The database also
    # holds the passkey and the session-signing key, so a restore is self-contained.
    "grimoire": {
        "captures": [
            {"path": "/srv/tools/grimoire/data/littleimp.db", "kind": "sqlite"},
            {"path": "/srv/tools/grimoire/data/media-cache", "kind": "files"},
        ],
    },
    # The app's database is the state a restore cannot recreate: users, shares and
    # settings. The file root is not captured, and the cache is reproducible.
    "files": {
        "captures": [
            {"path": "/srv/filebrowser/data/filebrowser.db", "kind": "sqlite"},
        ],
    },
}


# What the weekly security watch reads for each target. `feed` names the shape of
# the advisory lookup: `repo` is a GitHub repository's advisory feed, `osv` an
# ecosystem package, `none` nothing. `version` is the pin the watch reports
# against, and `verify` names how the running artefact is checked against it
# (only `docker` today); an entry without `verify` is reported as declared-only,
# never as verified. `nvd` adds a keyword lookup for CVEs that never reached a
# repository feed — measured on linkding, karakeep and wallabag in
# `docs/research/stacks/bookmarks-selection.md`. A target with no entries is
# legitimate: `storefront-app` is first-party and has no upstream feed.
SECURITY_FEEDS = frozenset({"repo", "osv", "none"})

SECURITY = {
    "gatus": {
        "target": "dev.example.com",
        "feed": "repo",
        "repo": "TwiN/gatus",
        "version": "5.38.0",
        "nvd": "gatus",
        "note": "the prober; v5.38.0 is the tag deploy/monitor.py builds the "
                "static artifact from, so the pin is the artifact's own tag",
    },
    "kaneo": {
        "target": "apps.example.com",
        "feed": "repo",
        "repo": "usekaneo/kaneo",
        "version": "2.50.0",
        "verify": {"kind": "docker", "image": "ghcr.io/usekaneo/kaneo:2.50.0"},
        "nvd": "kaneo",
        "note": "the board's app container; the database and the store are watched "
                "through their own projects' releases, not this entry",
    },
    # The file sharing app: one container behind the route, pinned to a release tag
    # and verified against the running image. Its root is transfer content; the
    # database and the admin secret are the state that is captured.
    "filebrowser-quantum": {
        "target": "apps.example.com",
        "feed": "repo",
        "repo": "gtsteffaniak/filebrowser",
        "version": "2.1.0-stable",
        "verify": {"kind": "docker",
                   "image": "ghcr.io/gtsteffaniak/filebrowser:2.1.0-stable"},
        "nvd": "filebrowser",
    },
}


# What the weekly digest watches for a newer release: one entry per artefact, keyed
# by the name the digest shows. A stack's pin is the tag in its `compose.yaml`,
# read by `stacks_decl`, never a second copy here; an app pin's is its `SECURITY`
# version and says so with `version_from`. `kaneo` is the board's stack and is
# watched through the compose pin — its `SECURITY` entry is for the vulnerability
# check, not a second update source. A project that publishes no releases names no
# repository and gives the reason, so the watch reports it once instead of omitting
# it silently.
UPDATES = {
    "board": {"repo": "usekaneo/kaneo"},
    "books-rag": {"repo": "HKUDS/LightRAG"},
    "filebrowser-quantum": {"repo": "gtsteffaniak/filebrowser"},
    "grimoire": {"repo": "leonistor/grimoire"},
    "librechat": {"repo": "LibreChat-AI/LibreChat"},
    "gatus": {"repo": "TwiN/gatus", "version_from": "security"},
}


# The imagewatch scanner's own pin. Trivy is a program the fleet runs, not an
# artefact it watches, so it lives outside `SECURITY` and `UPDATES`: the deploy
# installs exactly this release tarball and the runner records the version it
# ran in every status. A newer release is a reviewed bump, like any other pin.
IMAGEWATCH = {
    "trivy_version": "v0.77.0",
}


# The repository's second copy: a git server on the scratch target, not a
# deployment behind a route. The `targets` entry has no origin because it is
# pushed from the operator's target; the other entries are pull-mirrors of the
# active GitHub repositories, with `private` naming the ones that need the token.
# The token is declared by path and mode in HOST_ENV_FILES below and placed by
# hand; no deploy writes it. One origin-less repository, never the customer target.
GIT = {
    "target": "staging.example",
    "user": "git",
    "home": "/srv/git",
    "token": "/etc/fleet-git/github.token",
    "repositories": [
        # The fleet definition itself. `git push --mirror staging` from the Mac.
        # `branch` is the ref the bare repository's HEAD follows, so a normal
        # clone checks out the definition instead of an unborn `master`.
        {"name": "targets", "origin": None, "branch": "main"},
        {"name": "my-opencode-config", "origin": "https://github.com/leonistor/my-opencode-config.git"},
        {"name": "storefront-app", "origin": "https://github.com/leonistor/storefront-app.git"},
        {"name": "al-yo-bo", "origin": "https://github.com/leonistor/al-yo-bo.git"},
        {"name": "demo-site", "origin": "https://github.com/leonistor/demo-site.git"},
        {"name": "reminder-app-app-pwa", "origin": "https://github.com/leonistor/reminder-app-app-pwa.git"},
        {"name": "snatch", "origin": "https://github.com/leonistor/snatch.git", "private": True},
        {"name": "argus", "origin": "https://github.com/leonistor/argus.git", "private": True},
        {"name": "gleandata", "origin": "https://github.com/leonistor/gleandata.git", "private": True},
        {"name": "dzc-harvest", "origin": "https://github.com/leonistor/dzc-harvest.git", "private": True},
        {"name": "storefront-website", "origin": "https://github.com/leonistor/storefront-website.git"},
    ],
}


# What every target captures because it belongs to no deployment. `/etc` is the
# configuration a rebuild must get back, and it is captured precisely because it
# belongs to no deployment; once etckeeper is installed and verified it is also
# tracked in git, but the capture is what survives a lost git repo. Only
# pseudo-files that change every boot are excluded, so the snapshot does not churn
# over something nobody changed. Host keys are captured deliberately, not skipped:
# a rebuilt target with its previous keys keeps `known_hosts` and pinned fingerprints
# valid, and the repository is encrypted.
# A fleet capture may name the one target it lives on; without `target` it applies
# everywhere. `archive` means the pre-retirement pass takes it and the schedule
# never does — which is how a file that belongs to no deployment is still captured
# before the change that deletes it.
FLEET_CAPTURES = [
    {"path": "/etc", "kind": "files", "exclude": ["/etc/mtab", "/etc/adjtime"]},
    # The git server's home. It belongs to no deployment, and the target scope
    # keeps it off every other target. A bare repository writes objects before refs,
    # so a copy racing a push can miss one ref, never tear history; the next run
    # catches up. The `.ssh` directory is public key material.
    {"path": GIT["home"], "kind": "files", "target": GIT["target"]},
    # The books target's stores: chunks, the entity graph and the vectors.
    # **`files` while the stack is dormant**, which it is by the owner's decision
    # (2026-11-20): the container is stopped, so nothing writes and nothing needs
    # quiescing. The kind was `quiesced` while it ran, and it is the kind to restore
    # on revival — a `quiesced` capture that names the compose stack would otherwise
    # start a dormant stack every night, because the runner's `finally` starts what
    # it stopped. The prepared markdown under `inputs/` is regenerated by the
    # `rag-books-set` repository on the workstation and is never captured.
    {"path": "/srv/tools/books-rag/data/rag_storage", "kind": "files",
     "target": "home.example"},
    # The corpus itself: the originals every shelf is built from, 61 files and
    # 1.2 GB, whose only other copy is the Mac. This is the one capture that makes
    # a workstation disk failure survivable rather than just leaving an index of
    # the lost books. `prepared/` is excluded because it is converted markdown the
    # `rag-books-set` instrument regenerates from these files (D50); capturing it
    # would store a second copy of derived content.
    {"path": "/srv/data/books", "kind": "files",
     "exclude": ["/srv/data/books/prepared"], "target": "home.example"},
    # The shelf UI's state: Mongo, pgvector, the uploads, the logs and the Meili index,
    # all under one directory. Quiesced while it runs, because the app and the RAG API
    # write continuously; the corpus that feeds it is prepared by the `rag-books-set`
    # instrument on the workstation (D50), never here.
    {"path": "/srv/tools/librechat/data", "kind": "quiesced",
     "stop": "compose:/srv/tools/librechat", "target": "home.example"},
]


# Environment and configuration files that carry secrets, by path only — never
# by value. `mode` is what was observed on the target; drift compares the
# observation against it, so a file that no longer holds its declared mode
# becomes a finding rather than a surprise. The paths ride into the backup
# scope as `files` captures (`backup_scope._env_captures`), so a secret file
# named here is captured nightly without being declared as data.
ENV_FILES = {
    "storefront-app": [{"path": "/srv/storefront-app/.env", "mode": "644"}],
    "storefront-admin": [{"path": "/srv/storefront-app/.env", "mode": "644"}],
    "board": [
        {"path": "/srv/tools/board/env", "mode": "600"},
        {"path": "/srv/tools/board/silo.env", "mode": "600"},
    ],
    "files": [{"path": "/srv/filebrowser/admin.env", "mode": "600"}],
}


# Operational agents run on the host itself rather than behind a route, so their
# secret-bearing files belong to the target — unlike ENV_FILES, which is keyed by
# deployment. Each entry names the owning `service`, an absolute `path`, and the
# `mode` the file should hold, by path only and never by value. Gatus and the
# watchdog live on one target each; the pusher runs on every target and reads its
# own push token.
HOST_ENV_FILES = {
    "dev.example.com": [
        {"service": "gatus", "path": "/etc/gatus/alerts.env", "mode": "400"},
        {"service": "gatus", "path": "/etc/gatus/tokens.env", "mode": "400"},
        {"service": "fleet-monitor", "path": "/etc/fleet-monitor/push.env", "mode": "400"},
    ],
    "apps.example.com": [
        {"service": "fleet-watchdog", "path": "/etc/fleet-watchdog/alerts.env", "mode": "400"},
        {"service": "fleet-monitor", "path": "/etc/fleet-monitor/push.env", "mode": "400"},
    ],
    "staging.example": [
        {"service": "fleet-monitor", "path": "/etc/fleet-monitor/push.env", "mode": "400"},
        # The only credential the git server holds: a fine-grained GitHub token,
        # read by the mirror service through systemd's LoadCredential. Declared by
        # path and mode; the deploy refuses when it is absent or looser.
        {"service": "fleet-git-mirror", "path": GIT["token"], "mode": "400"},
    ],
    "storefront.example.com": [
        {"service": "fleet-monitor", "path": "/etc/fleet-monitor/push.env", "mode": "400"},
    ],
    "home.example": [
        # The books target's environment: the OpenRouter key, the target's own API
        # key, the model and embedding choices. Placed by the operator at mode 0600
        # and declared by path and mode only, like every other secret here — the
        # file is also captured, so a rebuilt target does not have to be retyped.
        {"service": "books-rag", "path": "/srv/tools/books-rag/env", "mode": "600"},
        # The shelf UI's environment: the OpenRouter key, the JWT/CREDs secrets, the
        # admin-panel session secret and the provider configuration. Named `.env`
        # because the stacks deploy runs plain `docker compose up -d`, so only the
        # default file is read for interpolation. Mode 0600 on the target; captured
        # with the other secrets so a rebuild does not retype it.
        {"service": "librechat", "path": "/srv/tools/librechat/.env", "mode": "600"},
    ],
    "vault.example": [
        # The pusher runs on every target, so this target reports its own death too.
        {"service": "fleet-monitor", "path": "/etc/fleet-monitor/push.env", "mode": "400"},
        # The copy's unit reads the repository password, shared with every target
        # that pushes, and the same project-scoped key they all hold: versioning on
        # the bucket is what bounds what a key on a target can destroy, so a second,
        # read-only application would be ceremony rather than a guarantee. Both are
        # placed by the operator and never written by a deploy.
        {"service": "fleet-second-copy", "path": "/etc/fleet-backup/password", "mode": "400"},
        {"service": "fleet-second-copy", "path": "/etc/fleet-backup/credentials", "mode": "400"},
    ],
}


# The credential a target declares when the pusher runs there, and the file the
# validity check reads to decide that. Named once so the template that renders
# heartbeats and the rule that requires them cannot disagree.
PUSHER_ENV = "/etc/fleet-monitor/push.env"

# Targets that run no pusher, and why. The fleet's rule is that no target is silent
# by default — something posts a heartbeat for it, or a dead target reads as a quiet
# one. This map is the only place a target says otherwise in words, so its silence
# is a decision a reviewer can check instead of an omission nobody notices, and
# `validate()` refuses a target that appears in neither this map nor
# `HOST_ENV_FILES` with the pusher's credential.
NO_PUSHER = {
    "home.example": "a personal-stacks target on the home LAN: no deployment, no prober "
                    "route, and no heartbeat, so its death costs a stack nobody is "
                    "watching at 03:00. Its captures are `/etc` plus whatever state a "
                    "stack declares in `FLEET_CAPTURES` (D42) — a capture is a copy, not "
                    "a supervision route, and it does not make this target supervised. "
                    "Declared rather than omitted, because a heartbeat endpoint that "
                    "never receives would page about a target that was never told to speak "
                    "(D40).",
}


# The reboot cadence (D50): when a target reboots itself, in what order, and how
# old a pending reboot may get first. The apt policy never reboots (`Automatic-Reboot`
# is false, D15) — a kernel that arrives with a point release becomes a pending reboot,
# and the fleet decides when that becomes a running kernel rather than the packager.
#
# The window is stated in the operator's clock because that is the clock a person
# plans in, and rendered with its zone attached: systemd 257 accepts
# `OnCalendar=Tue *-*-* 03:15:00 Europe/Bucharest`, so the timer follows daylight
# saving on a target whose own clock is UTC. Offsets are `step_minutes` apart in the
# declared order, so no two targets reboot inside the same quarter hour.
REBOOT = {
    "window": {
        "weekday": "Tue",
        "start": "03:00",
        "end": "05:00",
        "zone": "Europe/Bucharest",
        "note": "the operator's clock; targets run UTC and the timer carries the zone",
    },
    # Five days behind the kernel, two days and change ahead of the 168-hour rule the
    # pusher pages on: the page becomes the backstop rather than the trigger.
    "threshold_hours": 120,
    "step_minutes": 15,
    # Targets that never reboot themselves. Every other target whose risk class is
    # `scratch` or `internal` does; a `customer` target must appear here, and
    # `validate_reboot` refuses the declaration otherwise.
    "excluded": {
        "storefront.example.com": "a customer target reboots on an approved window, never "
                                "on a timer — the contract asks for approval in words, "
                                "and a reboot is the one step that cannot be undone",
        "home.example": "no pusher and no route: nothing would report the target's "
                        "absence or its return, so a reboot nobody observes is not a "
                        "risk a timer should take",
    },
}


# The host that runs the disposable test bed, and what a guest is built from.
# Not a role: a guest is the ephemeral target, while the host is an ordinary
# fleet member that happens to have KVM and spare disk. One entry, because a
# second virtualization host would need a reason rather than a loop — and a
# `customer` target may never appear here, since the test bed brings packages and
# a daemon to whatever hosts it.
VIRT = {
    "staging.example": {
        "pool": "/var/lib/libvirt/images",
        "network": "default",
        "base_image": "debian-13-genericcloud-amd64.qcow2",
        "base_url": "https://cloud.debian.org/images/cloud/trixie/latest/debian-13-genericcloud-amd64.qcow2",
        # The publisher's URL is a moving `latest`, so the content is pinned here:
        # from SHA512SUMS beside it, checked on 2026-11-10. A republished image
        # fails the plan instead of silently changing what a test measures.
        "base_sha512": (
            "d25999de0770d4cde1be72c299ba3ad94eac7ea8fd4d18f8cc86c69df69337e2"
            "e8a91d64465a9bfd8f2a78c566fcbcb0842eacc91c09efdef72d719d9f13b535"
        ),
        "os_variant": "debian13",
        "guest": {"vcpus": 2, "memory_mib": 3072, "disk_gib": 20},
        # libvirt's own dnsmasq. It serves DNS and DHCP to the guest network and
        # binds them on virbr0 (10.30.40.1) and on that bridge's DHCP socket —
        # not on the LAN. drift reports every non-loopback listener, so this host
        # declares the three it is expected to have; the global edge set stays
        # proxy-and-ssh only, because a DNS server on the customer target would not
        # be this.
        "allowed_sockets": [
            {"protocol": "tcp", "port": 53},
            {"protocol": "udp", "port": 53},
            {"protocol": "udp", "port": 67},
        ],
    },
}


# What happens to each deployment, and to the artifacts that are not deployments
# but still occupy a disk. Decisions live in docs/BRIEF.md, D13.
# `decision` says what happens; the fields beside it say what removal *is*, so the
# deletion job reads the declaration instead of guessing from a supervision string.
# A retiring entry may name a `unit`, a `package` (apt purge, which takes its unit),
# a `compose` directory, a `container`, a `volume`, and the `paths` to delete. An
# artifact that holds nothing unreproducible says `redeployable: true`; anything
# else must be covered by a `pre-retirement` archive before it is deleted.
DISPOSITIONS = {
    "storefront-app": {"decision": "keep", "reason": "the paying customer's live site"},
    "storefront-admin": {"decision": "keep", "reason": "the customer's CMS admin"},
    "apps-site": {"decision": "keep"},
    "leonistor": {"decision": "keep"},
    "files": {"decision": "keep"},
    "board": {"decision": "keep", "reason": "the partner-facing board"},
    "grimoire": {"decision": "keep", "reason": "the owner's bookmarks library"},
    # The M5 lab mouse; rebuilt from `~/work/demo-site/demo-site-web` any time.
    "demo-site": {"decision": "keep"},

    # Artifacts that are not deployments but still hold disk.
}


# What each onboarded project's deploy file reads at apply time: shape, run command,
# build command, the artifact members it needs, data and verify facts. Generated
# from the project's own manifest, never hand-written.
PROJECTS = {}


# --- generated project declarations ---------------------------------------------
# A project onboarded through `onboard.py` declares its own route, deployment, data,
# capture and disposition in `declarations/<slug>.py`, rendered from the project's
# `fleet.toml`. Generated content never lands in this file: this file is read, and
# the merge below is the only thing it does with them — the same relationship the
# Caddyfile has with `caddyfile.py`.
#
# A name declared by both a generated file and this file raises at import rather
# than becoming a finding. Drift is for declared versus observed; a declaration that
# contains itself twice is a contradiction, and validation, renders and tests would
# otherwise each answer it differently.
DECLARATIONS_DIR = pathlib.Path(__file__).resolve().parent / "declarations"

# What a generated file may declare. `ROUTES` is a list (a project may answer more
# than one name); the rest are dicts. `PROJECTS` is what the deploy file needs to
# know about the project at apply time — its shape, run command, build and data —
# kept beside the declaration so one file holds everything one project declares.
GENERATED = {
    "ROUTES": list,
    "DEPLOYMENTS": dict,
    "DATA": dict,
    "BACKUP": dict,
    "DISPOSITIONS": dict,
    "PROJECTS": dict,
}


def _declaration_files(directory: pathlib.Path) -> list[pathlib.Path]:
    """Every generated declaration, in a stable order, ignoring helper oddities."""
    if not directory.is_dir():
        return []
    return sorted(
        path for path in directory.glob("*.py")
        if not path.name.startswith("_")
    )


def _load_declaration(path: pathlib.Path) -> dict:
    """Execute one generated declaration and return only its declared maps."""
    spec = importlib.util.spec_from_file_location(f"declarations.{path.stem}", path)
    if spec is None or spec.loader is None:
        raise InventoryError(f"generated declaration {path} cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as error:  # the file is generated; an error here is the file
        raise InventoryError(f"generated declaration {path} failed to load: {error}") from error

    declared = {}
    for name, kind in GENERATED.items():
        value = getattr(module, name, None)
        if value is None:
            continue
        if not isinstance(value, kind):
            raise InventoryError(
                f"generated declaration {path} has {name} of type "
                f"{type(value).__name__}, expected {kind.__name__}"
            )
        declared[name] = value
    if not declared:
        raise InventoryError(f"generated declaration {path} declares nothing")
    return declared


def _merge_generated(directory: pathlib.Path | None = None) -> None:
    """Merge every project declaration into the hand-written maps above."""
    directory = DECLARATIONS_DIR if directory is None else directory
    merge_declarations(directory, {
        "ROUTES": ROUTES,
        "DEPLOYMENTS": DEPLOYMENTS,
        "DATA": DATA,
        "BACKUP": BACKUP,
        "DISPOSITIONS": DISPOSITIONS,
        "PROJECTS": PROJECTS,
    })


def merge_declarations(directory: pathlib.Path, maps: dict) -> None:
    """Merge generated declarations into `maps`, mutating it; split out to be testable.

    The caller owns the containers, so a test can merge into throwaway dicts instead
    of polluting the module's own maps.
    """
    if set(maps) != set(GENERATED):
        raise ValueError(f"merge needs exactly {sorted(GENERATED)}")
    seen_routes = {route["host"] for route in maps["ROUTES"]}
    for path in _declaration_files(directory):
        declared = _load_declaration(path)
        for route in declared.get("ROUTES", []):
            if "host" not in route:
                raise InventoryError(f"generated declaration {path.name} has a route with no host")
            if route["host"] in seen_routes:
                raise InventoryError(
                    f"generated declaration {path.name} declares route "
                    f"{route['host']!r}, which is already declared"
                )
            seen_routes.add(route["host"])
            maps["ROUTES"].append(route)
        for name in ("DEPLOYMENTS", "DATA", "BACKUP", "DISPOSITIONS", "PROJECTS"):
            for key, value in declared.get(name, {}).items():
                if key in maps[name]:
                    raise InventoryError(
                        f"generated declaration {path.name} declares "
                        f"{name[:-1].lower()} {key!r}, which is already declared"
                    )
                maps[name][key] = value


_merge_generated()


def validate_targets(targets=None) -> None:
    """Every target must declare a risk class the policy layer understands."""
    targets = TARGETS if targets is None else targets
    for name, target in targets.items():
        # The prefix is how `risk_of` recognises a guest, so a fleet member using
        # it would make one name resolve two ways.
        if name.startswith(TEST_BED_PREFIX):
            raise InventoryError(
                f"target {name!r} uses the test-bed prefix {TEST_BED_PREFIX!r}, "
                "which is reserved for guests that are not fleet members"
            )
        if "risk" not in target:
            raise InventoryError(f"target {name!r} declares no risk class")
        if target["risk"] not in RISK_CLASSES:
            raise InventoryError(
                f"target {name!r} has unknown risk class {target['risk']!r}; "
                f"expected one of {sorted(RISK_CLASSES)}"
            )
        # A flag a deploy file branches on must be a boolean, not a truthy string
        # that happens to read like one.
        if "mirror" in target and not isinstance(target["mirror"], bool):
            raise InventoryError(
                f"target {name!r} has non-boolean mirror flag {target['mirror']!r}"
            )
        if "durable_copy" in target and not isinstance(target["durable_copy"], bool):
            raise InventoryError(
                f"target {name!r} has non-boolean durable_copy flag {target['durable_copy']!r}"
            )
        if "prober" in target and not isinstance(target["prober"], bool):
            raise InventoryError(
                f"target {name!r} has non-boolean prober flag {target['prober']!r}"
            )
        if "stacks" in target and not isinstance(target["stacks"], bool):
            raise InventoryError(
                f"target {name!r} has non-boolean stacks flag {target['stacks']!r}"
            )
        # A target expected to be wiped cannot hold the last copy, so the role is
        # refused by risk class rather than left to the operator's judgement.
        if target.get("durable_copy") and target["risk"] == "scratch":
            raise InventoryError(
                f"target {name!r} is scratch but declares the durable copy; a target "
                "expected to be wiped cannot hold the last copy"
            )
    mirror_target(targets)
    durable_copy_target(targets)
    prober_target(targets)
    stacks_target(targets)
    target_short_names(targets)
    # The database policy names targets, so a name that is not declared — or one
    # that both refuses a new database and is where one goes — is a declaration
    # that cannot be honoured.
    for named in sorted(NO_NEW_DATABASE_TARGETS | {DATABASE_TARGET}):
        if named not in targets:
            raise InventoryError(
                f"the database policy names {named!r}, which is not a declared target"
            )
    if DATABASE_TARGET in NO_NEW_DATABASE_TARGETS:
        raise InventoryError(
            f"{DATABASE_TARGET!r} both refuses a new project database and is where "
            "one goes instead"
        )


def _validate_upstream(upstream, where: str) -> None:
    """One upstream, whether a whole host or a path handle.

    A known kind, a sane value, and never a public address: only the reverse
    proxy may listen publicly, whichever shape declares the upstream. Shared so a
    path handle cannot pass a check a whole-host route fails.
    """
    kind, value = upstream.get("kind"), upstream.get("value")
    if kind not in UPSTREAM_KINDS:
        raise InventoryError(f"{where} has unknown upstream kind {kind!r}")
    if kind == "port":
        if not isinstance(value, int) or not 0 < value < 65536:
            raise InventoryError(f"{where} has invalid port {value!r}")
    elif kind == "file":
        if not str(value).startswith("/"):
            raise InventoryError(f"{where} has a non-absolute file upstream {value!r}")
    else:  # container
        if ":" not in str(value):
            raise InventoryError(f"{where} has malformed container upstream {value!r}")

    # Only the reverse proxy may listen publicly, so a declared upstream may
    # never be a public address.
    if any(marker in str(value) for marker in ("0.0.0.0", "::", "http://", "https://")):
        raise InventoryError(
            f"{where} declares a non-loopback upstream {value!r}; "
            "only the reverse proxy may listen publicly"
        )


def _validate_path_handle(handle, host: str, seen_paths: set, targets: dict) -> None:
    """One `paths` entry: a unique absolute path, a loopback upstream, and a gate."""
    path = handle.get("path")
    if not isinstance(path, str) or not path.startswith("/"):
        raise InventoryError(
            f"route {host!r} has a path handle that does not start with '/': {path!r}"
        )
    if any(char.isspace() for char in path):
        raise InventoryError(f"route {host!r} path handle {path!r} contains whitespace")
    if path in seen_paths:
        raise InventoryError(f"route {host!r} declares the path {path!r} twice")
    seen_paths.add(path)

    # A handle with no upstream is a dead path; `upstream` stays required beside
    # `paths` too, because the site still serves something at `/`.
    upstream = handle.get("upstream") or {}
    _validate_upstream(upstream, f"route {host!r} path {path!r}")

    allow_from = handle.get("allow_from")
    if allow_from is not None:
        if not isinstance(allow_from, list) or not allow_from:
            raise InventoryError(
                f"route {host!r} path {path!r} allow_from is not a non-empty list"
            )
        if upstream.get("kind") not in {"port", "container"}:
            raise InventoryError(
                f"route {host!r} path {path!r} declares allow_from for an upstream "
                f"of kind {upstream.get('kind')!r}, which cannot enforce the allowlist"
            )
        for name in allow_from:
            if name not in targets:
                raise InventoryError(
                    f"route {host!r} path {path!r} allow_from names unknown target {name!r}"
                )
            # An allowlist is expressed as addresses; a target that declares none
            # cannot be admitted by name.
            if "address" not in targets[name]:
                raise InventoryError(
                    f"route {host!r} path {path!r} allow_from names {name!r}, "
                    "which declares no address"
                )

    methods = handle.get("methods")
    if methods is not None:
        if not isinstance(methods, list) or not methods:
            raise InventoryError(
                f"route {host!r} path {path!r} methods is not a non-empty list"
            )
        unknown = set(methods) - HTTP_METHODS
        if unknown:
            raise InventoryError(
                f"route {host!r} path {path!r} has unknown methods {sorted(unknown)}"
            )
        # A write path is reachable by anyone who can reach the proxy unless the
        # declaration names the credential that gates it. A handle with no
        # `methods` is read-only and needs none.
        if set(methods) - READ_ONLY_METHODS:
            credential = handle.get("credential")
            if not isinstance(credential, str) or not credential:
                raise InventoryError(
                    f"route {host!r} path {path!r} accepts a write but names no credential"
                )


def validate_routes(routes=None, targets=None) -> None:
    """Every public name resolves once, to a loopback port or a file path."""
    routes = ROUTES if routes is None else routes
    targets = TARGETS if targets is None else targets
    seen: dict[str, dict] = {}
    for route in routes:
        host = route["host"]
        if host in seen:
            raise InventoryError(f"two routes claim the hostname {host!r}")
        seen[host] = route

        if route["target"] not in targets:
            raise InventoryError(f"route {host!r} names unknown target {route['target']!r}")

        # The whole-host upstream is required even when the route also declares
        # `paths`: the site still serves something at `/`.
        _validate_upstream(route.get("upstream") or {}, f"route {host!r}")

        # A probe path is what the prober and the second sender request. It is a
        # path on the host, not a URL: a scheme, host, query or fragment would mean
        # the declaration asks for a different thing than it says.
        probe_path = route.get("probe_path")
        if probe_path is not None:
            if not isinstance(probe_path, str):
                raise InventoryError(
                    f"route {host!r} declares probe_path {probe_path!r}; it must be a string"
                )
            if (not probe_path.startswith("/") or "?" in probe_path
                    or "#" in probe_path or any(ch.isspace() for ch in probe_path)):
                raise InventoryError(
                    f"route {host!r} declares probe_path {probe_path!r}; it must be an "
                    "absolute path with no whitespace, query or fragment"
                )

        # An expectation is a comparator and a code, so a typo cannot silently
        # become "whatever answers is fine".
        expect = route.get("expect_status")
        if expect is not None:
            op, _, code = str(expect).partition(" ")
            if op not in {"==", "!=", "<", "<=", ">", ">="} or not code.isdigit() \
                    or not 100 <= int(code) <= 599:
                raise InventoryError(
                    f"route {host!r} has a malformed expect_status {expect!r}; "
                    "expected e.g. '== 200' or '< 500'"
                )

        paths = route.get("paths")
        if paths is None:
            continue
        if not isinstance(paths, list) or not paths:
            raise InventoryError(
                f"route {host!r} declares paths that are not a non-empty list"
            )
        seen_paths: set[str] = set()
        for handle in paths:
            _validate_path_handle(handle, host, seen_paths, targets)


def validate_deployments(deployments=None, routes=None, targets=None) -> None:
    """Every route names a real deployment, and exposure matches reality."""
    deployments = DEPLOYMENTS if deployments is None else deployments
    routes = ROUTES if routes is None else routes
    targets = TARGETS if targets is None else targets

    for name, deployment in deployments.items():
        if deployment["target"] not in targets:
            raise InventoryError(f"deployment {name!r} names unknown target {deployment['target']!r}")
        if deployment["shape"] not in DEPLOY_SHAPES:
            raise InventoryError(f"deployment {name!r} has unknown shape {deployment['shape']!r}")
        if deployment["exposure"] not in EXPOSURES:
            raise InventoryError(f"deployment {name!r} has unknown exposure {deployment['exposure']!r}")

    claimed: dict[str, int] = {name: 0 for name in deployments}
    for route in routes:
        name = route["deployment"]
        if name not in deployments:
            raise InventoryError(f"route {route['host']!r} names unknown deployment {name!r}")
        if deployments[name]["target"] != route["target"]:
            raise InventoryError(
                f"route {route['host']!r} is on {route['target']!r} but its deployment "
                f"{name!r} belongs to {deployments[name]['target']!r}"
            )
        claimed[name] += 1

    for name, count in claimed.items():
        exposure = deployments[name]["exposure"]
        if exposure == "public" and count == 0:
            raise InventoryError(f"public deployment {name!r} has no route — orphaned")
        if exposure == "internal" and count:
            raise InventoryError(f"internal deployment {name!r} is publicly routed")
        if exposure == "absent" and count:
            raise InventoryError(f"deployment {name!r} is declared absent but has a route")

    # Read last, so a route fault is still reported as the route fault: the
    # purpose is a naming rule, and it must not stand in front of a contradiction
    # about what exists.
    for name, deployment in deployments.items():
        purpose = deployment.get("purpose")
        if not isinstance(purpose, str) or not purpose.strip():
            raise InventoryError(
                f"deployment {name!r} declares no purpose — a view that names an app "
                "without saying what it is for is a list of names"
            )


def validate_supervision(deployments=None) -> None:
    """Every deployment states how it stays running, and names what provides it.

    The field is never absent: a reader cannot tell an oversight from a fact. A
    `systemd` deployment must name its unit, and a named unit must be `systemd`'s,
    so the two cannot disagree about what runs the thing. A `compose` deployment
    must name its stack and may name no unit: the stack file is what the stacks
    deploy converges, and a unit beside it would be a second supervisor. A stack is
    named by at most one deployment, or "where does this stack run" has two answers.
    """
    deployments = DEPLOYMENTS if deployments is None else deployments
    owners: dict[str, str] = {}
    for name, deployment in deployments.items():
        supervision = deployment.get("supervision")
        if supervision not in SUPERVISION_KINDS:
            raise InventoryError(
                f"deployment {name!r} has unknown supervision {supervision!r}; "
                f"expected one of {sorted(SUPERVISION_KINDS)}"
            )
        if supervision == "systemd" and not deployment.get("unit"):
            raise InventoryError(
                f"deployment {name!r} declares systemd supervision but names no unit"
            )
        if "unit" in deployment and supervision != "systemd":
            raise InventoryError(
                f"deployment {name!r} names unit {deployment['unit']!r} but its "
                f"supervision is {supervision!r}, not 'systemd'"
            )
        # `n/a` is for a static site nothing runs; a process is always something.
        if supervision == "n/a" and deployment.get("shape") == "process":
            raise InventoryError(
                f"deployment {name!r} is a process but declares supervision 'n/a'"
            )
        stack = deployment.get("stack")
        if stack is not None:
            if not isinstance(stack, str) or not stack.strip():
                raise InventoryError(
                    f"deployment {name!r} names a stack that is not a non-empty string: {stack!r}"
                )
            if supervision != "compose":
                raise InventoryError(
                    f"deployment {name!r} names stack {stack!r} but its supervision is "
                    f"{supervision!r}, not 'compose'"
                )
            if deployment.get("shape") != "container":
                raise InventoryError(
                    f"deployment {name!r} names stack {stack!r} but its shape is "
                    f"{deployment.get('shape')!r}, not 'container'"
                )
            if stack in owners:
                raise InventoryError(
                    f"stack {stack!r} is named by both {owners[stack]!r} and {name!r}; "
                    "one stack runs on one target"
                )
            owners[stack] = name
        elif supervision == "compose":
            raise InventoryError(
                f"deployment {name!r} declares compose supervision but names no stack"
            )


def validate_data(deployments=None, data=None) -> None:
    """Every deployment declares its persistence and absolute data paths."""
    deployments = DEPLOYMENTS if deployments is None else deployments
    data = DATA if data is None else data

    missing = set(deployments) - set(data)
    if missing:
        raise InventoryError(f"deployments with no data declaration: {sorted(missing)}")
    extra = set(data) - set(deployments)
    if extra:
        raise InventoryError(f"data declared for unknown deployments: {sorted(extra)}")

    for name, entry in data.items():
        if not isinstance(entry.get("persists_state"), bool):
            raise InventoryError(f"deployment {name!r} must declare persists_state as a bool")
        for path in entry["paths"]:
            if not str(path).startswith("/"):
                raise InventoryError(f"deployment {name!r} declares a relative data path {path!r}")


def validate_env_files(deployments=None, env_files=None) -> None:
    """Secret files are named by absolute path, with no value anywhere near them."""
    deployments = DEPLOYMENTS if deployments is None else deployments
    env_files = ENV_FILES if env_files is None else env_files

    for name, files in env_files.items():
        if name not in deployments:
            raise InventoryError(f"env files declared for unknown deployment {name!r}")
        for entry in files:
            path = entry["path"]
            if not str(path).startswith("/"):
                raise InventoryError(f"deployment {name!r} names a relative env file {path!r}")
            if "=" in path:
                raise InventoryError(f"deployment {name!r} env entry looks like a value, not a path")
            # The same octal rule `validate_host_env_files` applies: the mode
            # is what drift compares the observation against, so an entry that
            # cannot be compared is a rejected declaration, not a silent skip.
            mode = entry.get("mode")
            if not isinstance(mode, str) or not mode or any(ch not in "01234567" for ch in mode):
                raise InventoryError(
                    f"deployment {name!r} env file {path!r} has a non-octal mode {mode!r}"
                )


def validate_host_env_files(targets=None, host_env_files=None) -> None:
    """Operational-agent secret files: a known target, an owning service, a path, a mode.

    The host-scoped twin of `validate_env_files`: entries are keyed by target
    rather than deployment, but the same rules apply — an absolute path and no
    value. On top of those, each entry names the `service` that owns the file and
    an octal `mode`, so a file with no owner or an unreadable mode is the fault
    rather than a surprise on the target.
    """
    targets = TARGETS if targets is None else targets
    host_env_files = HOST_ENV_FILES if host_env_files is None else host_env_files

    for target, files in host_env_files.items():
        if target not in targets:
            raise InventoryError(f"host env files declared for unknown target {target!r}")
        if not isinstance(files, list) or not files:
            raise InventoryError(
                f"target {target!r} declares host env files that are not a non-empty list"
            )
        for entry in files:
            if not isinstance(entry, dict) or not entry:
                raise InventoryError(f"target {target!r} has a malformed host env entry {entry!r}")
            service = entry.get("service")
            if not isinstance(service, str) or not service:
                raise InventoryError(
                    f"target {target!r} host env entry names no owning service"
                )
            path = entry.get("path")
            if not isinstance(path, str) or not path.startswith("/"):
                raise InventoryError(
                    f"target {target!r} host env entry for {service!r} names a "
                    f"relative env file {path!r}"
                )
            if "=" in path:
                raise InventoryError(
                    f"target {target!r} host env entry for {service!r} looks like a "
                    "value, not a path"
                )
            mode = entry.get("mode")
            if not isinstance(mode, str) or not mode or any(ch not in "01234567" for ch in mode):
                raise InventoryError(
                    f"target {target!r} host env entry for {service!r} has a "
                    f"non-octal mode {mode!r}"
                )


def validate_git(targets=None, git=None, host_env_files=None) -> None:
    """The second copy: one target, one pushed repository, declared mirrors.

    The git server is not a deployment — it serves no route — so its rules are
    here rather than in `validate_deployments`. The customer target is refused
    because the second copy must not add a service to the paying host. Exactly
    one repository has no origin: it is the fleet definition, pushed from the
    operator's target, and a second such entry would mean two things called
    "the copy" with no answer to which one restores. A private mirror is only
    valid with the token declared by path and mode, because a mirror that
    silently skips itself is the failure this change exists to remove.
    """
    targets = TARGETS if targets is None else targets
    git = GIT if git is None else git
    host_env_files = HOST_ENV_FILES if host_env_files is None else host_env_files

    target = git.get("target")
    if target not in targets:
        raise InventoryError(f"git server names unknown target {target!r}")
    if targets[target]["risk"] == "customer":
        raise InventoryError("the git server may not live on the customer target")

    user = git.get("user")
    if not isinstance(user, str) or not user:
        raise InventoryError("git server declares no user")
    home = git.get("home")
    if not isinstance(home, str) or not home.startswith("/") or home.rstrip("/") == "":
        raise InventoryError(f"git server home {home!r} is not an absolute, non-root path")
    token = git.get("token")
    if not isinstance(token, str) or not token.startswith("/"):
        raise InventoryError(f"git server token path {token!r} is not absolute")

    repositories = git.get("repositories")
    if not isinstance(repositories, list) or not repositories:
        raise InventoryError("git server declares no repositories")

    names: set[str] = set()
    originless = 0
    private = False
    for repository in repositories:
        if not isinstance(repository, dict):
            raise InventoryError(f"git repository is not an object: {repository!r}")
        name = repository.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name):
            raise InventoryError(f"git repository name {name!r} is not a bare name")
        if name in names:
            raise InventoryError(f"git repository {name!r} is declared twice")
        names.add(name)

        origin = repository.get("origin")
        if origin is None:
            originless += 1
            branch = repository.get("branch")
            if not isinstance(branch, str) or not branch or any(ch.isspace() for ch in branch):
                raise InventoryError(
                    f"git repository {name!r} has no origin, so it must name the "
                    f"branch its HEAD follows"
                )
        else:
            if "branch" in repository:
                raise InventoryError(
                    f"git repository {name!r} has an origin, so it does not declare "
                    "a HEAD branch"
                )
            if not isinstance(origin, str) or not origin.startswith("https://"):
                raise InventoryError(f"git repository {name!r} origin must be an https URL")
        if repository.get("private"):
            private = True

    if originless != 1:
        raise InventoryError(
            "exactly one git repository must have no origin: the copy pushed from "
            "the operator's target"
        )

    if private:
        declared = [
            entry
            for entry in host_env_files.get(target, [])
            if entry.get("path") == token
        ]
        if not declared or declared[0].get("mode") != "400":
            raise InventoryError(
                f"a private git mirror requires {token} declared for {target!r} "
                "with mode 400"
            )


def validate_security(targets=None, security=None) -> None:
    """Every watch entry names a declared target, a known feed, and what it reads."""
    targets = TARGETS if targets is None else targets
    security = SECURITY if security is None else security
    if not isinstance(security, dict):
        raise InventoryError("SECURITY must be a mapping")
    for name, entry in security.items():
        where = f"SECURITY[{name!r}]"
        if not isinstance(name, str) or not name.strip():
            raise InventoryError(f"{where}: the watch name must be a non-empty string")
        if not isinstance(entry, dict):
            raise InventoryError(f"{where}: must be a mapping")
        target = entry.get("target")
        if target not in targets:
            raise InventoryError(f"{where}: unknown target {target!r}")
        feed = entry.get("feed")
        if feed not in SECURITY_FEEDS:
            raise InventoryError(
                f"{where}: feed must be one of {sorted(SECURITY_FEEDS)}, got {feed!r}"
            )
        if feed == "repo":
            repo = entry.get("repo")
            if (
                not isinstance(repo, str)
                or repo.count("/") != 1
                or not all(part.strip() for part in repo.split("/"))
            ):
                raise InventoryError(f"{where}: a repo feed needs 'owner/name', got {repo!r}")
        if feed == "osv":
            for key in ("package", "ecosystem"):
                value = entry.get(key)
                if not isinstance(value, str) or not value.strip():
                    raise InventoryError(f"{where}: an osv feed needs a non-empty {key!r}")
        if feed != "none":
            version = entry.get("version")
            if not isinstance(version, str) or not version.strip():
                raise InventoryError(f"{where}: a watched entry needs the version it is watched at")
        nvd = entry.get("nvd")
        if nvd is not None and (not isinstance(nvd, str) or not nvd.strip()):
            raise InventoryError(f"{where}: nvd must be a non-empty keyword when present")
        verify = entry.get("verify")
        if verify is not None:
            if (
                not isinstance(verify, dict)
                or verify.get("kind") != "docker"
                or not isinstance(verify.get("image"), str)
                or not verify["image"].strip()
            ):
                raise InventoryError(
                    f"{where}: verify must be {{'kind': 'docker', 'image': 'name:tag'}}"
                )


def image_tag(image: str | None) -> str | None:
    """The tag an image reference pins, or None when it carries none.

    A reference may carry a tag and a digest together
    (`repo/name:1.2@sha256:…`): the tag is what the release watch compares and
    the digest is the stronger pin beside it. A digest-only reference names no
    tag to compare, and a registry port (`localhost:5000/name`) is not a tag;
    both are None rather than a guess.
    """
    if not isinstance(image, str) or not image.strip():
        return None
    reference = image.split("@", 1)[0]
    _, separator, tag = reference.rpartition(":")
    if not separator or not tag or "/" in tag:
        return None
    return tag


def validate_updates(updates=None, security=None, stacks=None) -> None:
    """Every stack is watched, and every watch entry names what it compares."""
    updates = UPDATES if updates is None else updates
    security = SECURITY if security is None else security
    stacks = stacks_decl.load() if stacks is None else stacks
    if not isinstance(updates, dict):
        raise InventoryError("UPDATES must be a mapping")
    for name, entry in updates.items():
        where = f"UPDATES[{name!r}]"
        if not isinstance(name, str) or not name.strip():
            raise InventoryError("UPDATES: every watch name must be a non-empty string")
        if not isinstance(entry, dict):
            raise InventoryError(f"{where}: must be a mapping")
        repo = entry.get("repo")
        if repo is None:
            reason = entry.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise InventoryError(
                    f"{where}: an artefact with no release feed needs a reason"
                )
        elif (
            not isinstance(repo, str)
            or repo.count("/") != 1
            or not all(part.strip() for part in repo.split("/"))
        ):
            raise InventoryError(f"{where}: repo must be 'owner/name', got {repo!r}")
        version_from = entry.get("version_from")
        if version_from not in (None, "security"):
            raise InventoryError(
                f"{where}: version_from must be 'security' when present, "
                f"got {version_from!r}"
            )
        if version_from == "security":
            if name in stacks:
                raise InventoryError(
                    f"{where}: names a stack — watch it through its compose pin, not "
                    "SECURITY, so one version has one source"
                )
            watched = security.get(name)
            if (
                not isinstance(watched, dict)
                or not isinstance(watched.get("version"), str)
                or not watched["version"].strip()
            ):
                raise InventoryError(
                    f"{where}: version_from 'security' needs a SECURITY version"
                )
        else:
            if name not in stacks:
                raise InventoryError(
                    f"{where}: names no stack under stacks/ — a stack entry's key is "
                    "its slug"
                )
            image = stacks[name].get("image")
            tag = image_tag(image)
            if tag is None:
                raise InventoryError(
                    f"{where}: the stack image must carry a tag, got {image!r}"
                )
            if tag.lower() == "latest":
                raise InventoryError(
                    f"{where}: the stack image pins 'latest', which has no version to "
                    "compare"
                )
    missing = sorted(set(stacks) - set(updates))
    if missing:
        raise InventoryError(
            "UPDATES does not name every stack: " + ", ".join(missing)
            + " — add a GitHub repo, or no repo and the reason its project has none"
        )


def update_pins(updates=None, security=None, stacks=None) -> list[dict]:
    """The watched artefacts in scope order, each with the pin its declaration owns.

    A stack's pin is its compose tag, an app pin's is its `SECURITY` version — the
    same sources validation checks, so the watch cannot disagree with what is
    deployed. `repo` is None for a project with no releases, with `reason` saying
    why.
    """
    updates = UPDATES if updates is None else updates
    security = SECURITY if security is None else security
    stacks = stacks_decl.load() if stacks is None else stacks
    pins = []
    for name in sorted(updates):
        entry = updates[name]
        if entry.get("version_from") == "security":
            pin = security[name]["version"]
        else:
            pin = image_tag(stacks[name]["image"])
        if not isinstance(pin, str) or not pin.strip():
            raise InventoryError(
                f"UPDATES[{name!r}]: no pin to compare — validate the declaration"
            )
        item = {"name": name, "repo": entry.get("repo"), "pin": pin}
        if entry.get("reason"):
            item["reason"] = entry["reason"]
        pins.append(item)
    return pins


def security_scope(target: str, security=None, targets=None) -> dict:
    """The watch's scope for one target, in the shape the runner reads.

    Render-only: no secret, no path the runner does not need. An entry with no
    `verify` stays declared-only, and the runner says so rather than claiming a
    check it cannot perform.
    """
    security = SECURITY if security is None else security
    targets = TARGETS if targets is None else targets
    if target not in targets:
        raise InventoryError(f"unknown target {target!r}")
    entries = []
    for name in sorted(security):
        entry = security[name]
        if entry["target"] != target:
            continue
        item = {"name": name, "feed": entry["feed"]}
        for key in ("repo", "package", "ecosystem", "version", "verify"):
            if entry.get(key) is not None:
                item[key] = entry[key]
        if entry.get("nvd"):
            item["nvd"] = entry["nvd"]
        entries.append(item)
    return {"target": target, "watch": entries}


def imagewatch_scope(target: str, stacks=None, security=None, deployments=None,
                     targets=None) -> dict:
    """The image refs one target runs, in the shape the imagewatch runner reads.

    Render-only: refs and names, no secret. Every service of each non-dormant stack
    on the target contributes its compose image, and each `docker`-verified app pin
    on the target contributes its verify image; a duplicate ref is listed once. A
    dormant stack contributes nothing — its containers are stopped, so there is no
    running layer to scan.
    """
    stacks = stacks_decl.load() if stacks is None else stacks
    security = SECURITY if security is None else security
    deployments = DEPLOYMENTS if deployments is None else deployments
    targets = TARGETS if targets is None else targets
    if target not in targets:
        raise InventoryError(f"unknown target {target!r}")
    images = []
    seen = set()
    for slug in sorted(stacks):
        entry = stacks[slug] or {}
        if entry.get("dormant"):
            continue
        if stack_target(slug, deployments, targets) != target:
            continue
        for service in entry.get("services") or []:
            ref = (service or {}).get("image")
            if not ref or ref in seen:
                continue
            seen.add(ref)
            images.append({"name": f"{slug}/{service.get('name')}", "ref": ref})
    for name in sorted(security):
        entry = security[name]
        if entry["target"] != target:
            continue
        verify = entry.get("verify") or {}
        if verify.get("kind") != "docker" or not verify.get("image"):
            continue
        if verify["image"] in seen:
            continue
        seen.add(verify["image"])
        images.append({"name": name, "ref": verify["image"]})
    return {"target": target, "images": images}


def validate_imagewatch(stacks=None, security=None, deployments=None,
                        targets=None) -> None:
    """Every image ref the watch would scan carries a tag, never `latest`,
    and the scanner pin is a release tag."""
    stacks = stacks_decl.load() if stacks is None else stacks
    security = SECURITY if security is None else security
    deployments = DEPLOYMENTS if deployments is None else deployments
    targets = TARGETS if targets is None else targets
    version = IMAGEWATCH.get("trivy_version")
    if not isinstance(version, str) or not re.fullmatch(r"v\d+\.\d+\.\d+", version):
        raise InventoryError(
            f"IMAGEWATCH trivy_version must be 'vX.Y.Z', got {version!r}"
        )
    for target in sorted(targets):
        for item in imagewatch_scope(target, stacks, security, deployments,
                                     targets)["images"]:
            tag = image_tag(item["ref"])
            if tag is None or tag.lower() == "latest":
                raise InventoryError(
                    f"imagewatch: {item['name']!r} on {target!r} pins no tag to "
                    f"scan, got {item['ref']!r}"
                )


def validate_dispositions(deployments=None, dispositions=None) -> None:
    """Every deployment, and every retired artifact, carries a stated decision."""
    deployments = DEPLOYMENTS if deployments is None else deployments
    dispositions = DISPOSITIONS if dispositions is None else dispositions

    decisions = {"keep", "retire", "gone"}
    missing = set(deployments) - set(dispositions)
    if missing:
        raise InventoryError(f"deployments with no disposition: {sorted(missing)}")

    for name, entry in dispositions.items():
        if entry["decision"] not in decisions:
            raise InventoryError(f"disposition for {name!r} has unknown decision {entry['decision']!r}")
        if name not in deployments:
            if "kind" not in entry or "path" not in entry:
                raise InventoryError(f"retired artifact {name!r} needs a kind and a path")
            if not str(entry["path"]).startswith("/"):
                raise InventoryError(f"retired artifact {name!r} has a relative path")


def _within(path: str, root: str) -> bool:
    """True when `path` is `root` itself or lies below it, not merely shares a prefix."""
    if root == "/":
        return path.startswith("/")
    return path == root or path.startswith(root + "/")


def _validate_exclude(pattern, where: str) -> None:
    """An exclude is either absolute or a bare glob, never a relative path.

    restic matches bare patterns against the basename, which is how a directory
    capture says "no database files here" without naming each one; a relative
    path with a slash in it would silently match nothing, so it is the fault.
    """
    text = str(pattern)
    if not text:
        raise InventoryError(f"{where} has an empty exclude")
    if "/" in text and not text.startswith("/"):
        raise InventoryError(f"{where} has a relative exclude {pattern!r}")


def validate_backup(deployments=None, data=None, dispositions=None, backup=None,
                    fleet=None) -> None:
    """Every capture names a real path, a known method, and a stated stance.

    This is declaration validation only: it reads no filesystem and no network,
    because a path that is missing right now is an observation, not a
    contradiction in the declaration.
    """
    deployments = DEPLOYMENTS if deployments is None else deployments
    data = DATA if data is None else data
    dispositions = DISPOSITIONS if dispositions is None else dispositions
    backup = BACKUP if backup is None else backup
    fleet = FLEET_CAPTURES if fleet is None else fleet

    for name in backup:
        if name not in deployments:
            raise InventoryError(f"backup declared for unknown deployment {name!r}")

    for name, deployment in deployments.items():
        entry = backup.get(name, {})
        has_captures, has_share = "captures" in entry, "shared_with" in entry

        # Two capture methods for one deployment means the job captures it twice or
        # picks one, and which one is not something a reader can answer.
        if has_captures and has_share:
            raise InventoryError(
                f"deployment {name!r} both shares another deployment's capture and "
                "declares its own"
            )

        persists = data.get(name, {}).get("persists_state") is True
        if persists and not (has_captures or has_share):
            raise InventoryError(
                f"deployment {name!r} persists state but declares no capture"
            )

        if has_share:
            shared = entry["shared_with"]
            if shared not in deployments:
                raise InventoryError(
                    f"deployment {name!r} shares the capture of unknown deployment {shared!r}"
                )
            if deployments[shared]["target"] != deployment["target"]:
                raise InventoryError(
                    f"deployment {name!r} is on {deployment['target']!r} but shares the "
                    f"capture of {shared!r} on {deployments[shared]['target']!r}"
                )
            # A chain would make "which deployment is captured" a question with no
            # answer, and a reader would have to follow it twice.
            if "shared_with" in backup.get(shared, {}):
                raise InventoryError(
                    f"deployment {name!r} shares the capture of {shared!r}, which itself "
                    "shares another deployment's capture"
                )
            shared_paths = [c.get("path", "") for c in backup.get(shared, {}).get("captures", [])]
            # The share is only honest if every data path this deployment declares is
            # actually covered by something the shared deployment captures.
            for root in data.get(name, {}).get("paths", []):
                if not any(_within(capture, root) for capture in shared_paths):
                    raise InventoryError(
                        f"deployment {name!r} shares the capture of {shared!r}, which "
                        f"captures nothing inside its data path {root!r}"
                    )

        roots = data.get(name, {}).get("paths", [])
        for capture in entry.get("captures", []):
            path = str(capture.get("path", ""))
            if not path.startswith("/"):
                raise InventoryError(
                    f"deployment {name!r} declares a relative capture path {path!r}"
                )
            # A capture outside the declared data is a path nobody reviewed as data;
            # either the declaration or the capture is wrong.
            if not any(_within(path, root) for root in roots):
                raise InventoryError(
                    f"deployment {name!r} captures {path!r}, which lies outside its "
                    f"declared data paths {sorted(roots)}"
                )

            kind = capture.get("kind")
            if kind not in BACKUP_KINDS:
                raise InventoryError(
                    f"deployment {name!r} capture {path!r} has unknown kind {kind!r}; "
                    f"expected one of {sorted(BACKUP_KINDS)}"
                )
            # `sqlite3 .backup` cannot open a directory, so a directory declared as a
            # live database is exactly the mistake this catches.
            if kind == "sqlite" and not path.rsplit("/", 1)[-1].endswith(".db"):
                raise InventoryError(
                    f"deployment {name!r} declares {path!r} as a sqlite capture, but the "
                    "path does not name a .db file"
                )
            # Without the stop target the job would copy a live writer, which is the
            # one thing the kind exists to avoid.
            if kind == "quiesced" and not capture.get("stop"):
                raise InventoryError(
                    f"deployment {name!r} declares {path!r} quiesced but names no stop target"
                )
            # Archives are never scheduled, so they only exist on the retirement path;
            # anywhere else they would silently never run.
            if kind == "archive" and entry.get("pre_retirement") != "required":
                raise InventoryError(
                    f"deployment {name!r} declares an archive capture {path!r} without "
                    "pre_retirement 'required'"
                )
            for excluded in capture.get("exclude", []):
                _validate_exclude(excluded, f"deployment {name!r} capture {path!r}")

        if persists and has_captures:
            capture_paths = [str(c.get("path", "")) for c in entry["captures"]]
            for root in roots:
                if not any(_within(path, root) for path in capture_paths):
                    raise InventoryError(
                        f"deployment {name!r} has no capture inside its data path {root!r}"
                    )

        stance = entry.get("pre_retirement")
        if stance is None:
            if persists and dispositions.get(name, {}).get("decision") == "retire":
                raise InventoryError(
                    f"deployment {name!r} is retired and persists state but declares no "
                    "pre_retirement stance"
                )
            continue
        if stance not in PRE_RETIREMENT_STANCES:
            raise InventoryError(
                f"deployment {name!r} has unknown pre_retirement stance {stance!r}; "
                f"expected one of {sorted(PRE_RETIREMENT_STANCES)}"
            )
        # A skip with no reason is indistinguishable from an oversight.
        if stance == "skip" and not entry.get("reason"):
            raise InventoryError(
                f"deployment {name!r} skips pre-retirement but gives no reason"
            )

    for capture in fleet:
        path = str(capture.get("path", ""))
        if not path.startswith("/"):
            raise InventoryError(f"fleet capture has a relative path {path!r}")
        if "target" in capture and capture["target"] not in TARGETS:
            raise InventoryError(
                f"fleet capture {path!r} names unknown target {capture['target']!r}"
            )
        kind = capture.get("kind")
        if kind not in BACKUP_KINDS:
            raise InventoryError(
                f"fleet capture {path!r} has unknown kind {kind!r}; "
                f"expected one of {sorted(BACKUP_KINDS)}"
            )
        for excluded in capture.get("exclude", []):
            _validate_exclude(excluded, f"fleet capture {path!r}")


def validate_virt(targets=None, virt=None) -> None:
    """The test-bed host is a fleet member, and its image is pinned."""
    targets = TARGETS if targets is None else targets
    virt = VIRT if virt is None else virt
    for name, spec in virt.items():
        if name not in targets:
            raise InventoryError(
                f"test-bed host {name!r} is not a declared target"
            )
        if targets[name]["risk"] == "customer":
            raise InventoryError(
                f"test-bed host {name!r} is a customer target; the bed installs "
                "packages and a daemon, so it may not live there"
            )
        for field in ("pool", "base_image", "base_url", "base_sha512", "os_variant"):
            if not spec.get(field):
                raise InventoryError(f"test-bed host {name!r} declares no {field}")
        if not spec["pool"].startswith("/"):
            raise InventoryError(
                f"test-bed host {name!r} has non-absolute pool {spec['pool']!r}"
            )
        digest = spec["base_sha512"]
        if len(digest) != 128 or any(character not in "0123456789abcdef" for character in digest):
            raise InventoryError(
                f"test-bed host {name!r} has a base_sha512 that is not 128 hex characters"
            )
        for socket in spec.get("allowed_sockets") or []:
            protocol, port = socket.get("protocol"), socket.get("port")
            if protocol not in ("tcp", "udp"):
                raise InventoryError(
                    f"test-bed host {name!r} allows socket with protocol {protocol!r}"
                )
            if not isinstance(port, int) or not 1 <= port <= 65535:
                raise InventoryError(
                    f"test-bed host {name!r} allows socket with port {port!r}"
                )
        guest = spec.get("guest") or {}
        for field in ("vcpus", "memory_mib", "disk_gib"):
            value = guest.get(field)
            if not isinstance(value, int) or value <= 0:
                raise InventoryError(
                    f"test-bed host {name!r} guest {field} must be a positive integer, "
                    f"got {value!r}"
                )


def validate_client_sockets(sockets=None) -> None:
    """A client-socket permit is a protocol, a port, and a reason a reviewer reads."""
    sockets = CLIENT_SOCKETS if sockets is None else sockets
    for key, reason in sockets.items():
        if (not isinstance(key, tuple) or len(key) != 2
                or key[0] not in ("tcp", "udp")
                or not isinstance(key[1], int) or not 1 <= key[1] <= 65535):
            raise InventoryError(
                f"client socket {key!r} is not a (protocol, port) pair with a protocol of tcp or udp"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise InventoryError(
                f"client socket {key!r} declares no reason — a permit that cannot say "
                "why it cannot be loopback is an exception, not a declaration"
            )


def validate_lan_services(targets=None, services=None) -> None:
    """A LAN service permit: a declared target, a socket, one network, and a reason.

    The extra rule beside `validate_client_sockets()` is the network: a permit
    offered to `0.0.0.0/0` is not a LAN service, it is a public listener declared
    in a private vocabulary, so the widest accepted scope is a real prefix. A
    permit may name `port: None` when the service binds an ephemeral socket; it is
    then a wildcard for that protocol on that one target, and it still has to say
    what it is for.
    """
    targets = TARGETS if targets is None else targets
    services = LAN_SERVICES if services is None else services
    for name, permits in services.items():
        if name not in targets:
            raise InventoryError(
                f"LAN service permit names {name!r}, which the inventory does not declare; "
                "a permit with no target permits nothing and hides the target that should "
                "have been declared"
            )
        for permit in permits:
            protocol, port = permit.get("protocol"), permit.get("port")
            if protocol not in ("tcp", "udp"):
                raise InventoryError(
                    f"LAN service permit for {name!r} has protocol {protocol!r}; expected "
                    "tcp or udp"
                )
            # `port: None` is a wildcard for one protocol — a service that binds an
            # ephemeral socket, which cannot be named and must not be inferred from
            # the process that bound it. It still needs a network and a reason.
            if port is not None and (not isinstance(port, int) or not 1 <= port <= 65535):
                raise InventoryError(
                    f"LAN service {protocol} permit for {name!r} names port {port!r}, "
                    "which is neither a port nor an explicit None"
                )
            network = permit.get("network")
            if not isinstance(network, str) or not network:
                raise InventoryError(
                    f"LAN service {protocol}/{port} for {name!r} names no network scope "
                    f"({network!r}); a permit that is not scoped to a network is a "
                    "fleet-wide allowance"
                )
            try:
                scope = ipaddress.ip_network(network, strict=False)
            except ValueError:
                raise InventoryError(
                    f"LAN service {protocol}/{port} for {name!r} names an unreadable "
                    f"network {network!r}"
                ) from None
            if scope.prefixlen == 0:
                raise InventoryError(
                    f"LAN service {protocol}/{port} for {name!r} is offered to "
                    f"{network!r}, which is the whole internet; a LAN permit names one "
                    "private network"
                )
            reason = permit.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise InventoryError(
                    f"LAN service {protocol}/{port} for {name!r} declares no reason — a "
                    "permit that cannot say why it is not loopback is an exception, not a "
                    "declaration"
                )


def validate_no_pusher(targets=None, host_env_files=None, no_pusher=None) -> None:
    """No target is silent by default, and an exception states its reason.

    Three faults, each a different mistake: an exception naming a target that does
    not exist (a typo, or a target that left the fleet), an exception that also
    declares the pusher's credential (a contradiction — apply the pusher, or drop
    the exception), and a target in neither place (a new target somebody forgot to
    decide about). The third is the one this rule exists for: it turns the question
    "should this target report?" into a validation error instead of a discovery during
    an incident.
    """
    targets = TARGETS if targets is None else targets
    host_env_files = HOST_ENV_FILES if host_env_files is None else host_env_files
    no_pusher = NO_PUSHER if no_pusher is None else no_pusher

    for name, reason in no_pusher.items():
        if name not in targets:
            raise InventoryError(
                f"no-pusher declaration names {name!r}, which the inventory does not "
                "declare; an exception with no target excuses nothing"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise InventoryError(
                f"no-pusher declaration for {name!r} gives no reason — a target that "
                "does not report has to say why, or it is an omission wearing a name"
            )

    for name in targets:
        declares = any(
            entry["path"] == PUSHER_ENV for entry in host_env_files.get(name, [])
        )
        if declares and name in no_pusher:
            raise InventoryError(
                f"target {name!r} declares the pusher's credential and a reason it runs "
                "no pusher; one of the two is wrong"
            )
        if not declares and name not in no_pusher:
            raise InventoryError(
                f"target {name!r} declares no {PUSHER_ENV} and no reason for its "
                "silence; every target reports, or says in NO_PUSHER why it does not"
            )


#: The risk classes whose targets reboot themselves. Ordered: the cheapest to lose
#: first, so a window that goes wrong costs a scratch target before an internal one.
REBOOT_RISK_ORDER = ("scratch", "internal")

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def units_for(target: str, deployments: dict | None = None) -> list[str]:
    """The units a target's deployments declare, deduped and sorted.

    Derived from `DEPLOYMENTS`, so a second supervised deployment is watched the day
    it is declared. The customer target's two deployments share
    `storefront-app.service`, so it appears once; the other targets declare none.

    Lives here rather than in a deploy file because two of them need it and neither
    may import the other: the pusher watches these units, and the reboot cadence
    declines a reboot when one of them is dead.
    """
    deployments = DEPLOYMENTS if deployments is None else deployments
    return sorted({
        deployment["unit"]
        for deployment in deployments.values()
        if deployment["target"] == target and deployment.get("unit")
    })


def reboot_scheduled(targets=None, reboot=None) -> list[str]:
    """The targets that reboot themselves, in the order they take the window.

    Derived from the risk class rather than listed: a hand-written order is one
    more place a new target has to be remembered, and `validate_reboot` refuses the
    declaration when a target has neither a slot nor an exclusion.
    """
    targets = TARGETS if targets is None else targets
    reboot = REBOOT if reboot is None else reboot
    excluded = reboot.get("excluded") or {}
    rank = {risk: index for index, risk in enumerate(REBOOT_RISK_ORDER)}
    scheduled = [
        name for name, entry in targets.items()
        if name not in excluded and entry.get("risk") in rank
    ]
    return sorted(scheduled, key=lambda name: (rank[targets[name]["risk"]], name))


def reboot_slot_minutes(name: str, targets=None, reboot=None) -> int:
    """When inside the window this target's timer fires, in minutes after it opens."""
    reboot = REBOOT if reboot is None else reboot
    order = reboot_scheduled(targets=targets, reboot=reboot)
    if name not in order:
        raise InventoryError(
            f"target {name!r} has no reboot slot: it is excluded, or its risk class "
            "does not schedule one"
        )
    return order.index(name) * int(reboot["step_minutes"])


def reboot_window_starts(reboot=None) -> str:
    """The window's opening time as `HH:MM`, which every offset is measured from."""
    reboot = REBOOT if reboot is None else reboot
    return str(reboot["window"]["start"])


def _minutes_of(hhmm: str) -> int:
    hours, _, minutes = str(hhmm).partition(":")
    return int(hours) * 60 + int(minutes)


def reboot_slot_clock(name: str, targets=None, reboot=None) -> str:
    """The `HH:MM` this target's timer fires at, inside the declared window."""
    total = _minutes_of(reboot_window_starts(reboot)) + reboot_slot_minutes(
        name, targets=targets, reboot=reboot)
    return f"{total // 60:02d}:{total % 60:02d}"


def validate_reboot(targets=None, reboot=None) -> None:
    """The cadence names every target, and the ones it skips say why.

    Four faults: a window that cannot be parsed, an exclusion naming a target the
    inventory does not declare, an exclusion without a reason, and a target with
    neither a slot nor an exclusion. The last is the one this rule exists for — it
    turns "does this target reboot itself?" into a validation error instead of a
    discovery at 03:00.
    """
    targets = TARGETS if targets is None else targets
    reboot = REBOOT if reboot is None else reboot

    window = reboot.get("window") or {}
    weekday = window.get("weekday")
    if weekday not in _WEEKDAYS:
        raise InventoryError(f"the reboot window's weekday {weekday!r} is not one of {_WEEKDAYS}")
    try:
        start, end = _minutes_of(window["start"]), _minutes_of(window["end"])
    except (KeyError, ValueError):
        raise InventoryError(
            "the reboot window needs a `start` and an `end` as HH:MM"
        ) from None
    if not 0 <= start < end <= 24 * 60:
        raise InventoryError(
            f"the reboot window {window['start']}–{window['end']} does not start before it ends"
        )
    if not str(window.get("zone") or "").strip():
        raise InventoryError("the reboot window names no time zone")
    threshold = reboot.get("threshold_hours")
    if not isinstance(threshold, int) or not 1 <= threshold <= 24 * 30:
        raise InventoryError("the reboot threshold must be a whole number of hours, at least 1")
    if not isinstance(reboot.get("step_minutes"), int) or reboot["step_minutes"] < 1:
        raise InventoryError("the reboot step must be a whole number of minutes, at least 1")
    span = (len(reboot_scheduled(targets, reboot)) - 1) * reboot["step_minutes"]
    if span > end - start:
        raise InventoryError(
            f"the offsets span {span} minutes and the window is only {end - start} long"
        )

    excluded = reboot.get("excluded") or {}
    for name, reason in excluded.items():
        if name not in targets:
            raise InventoryError(
                f"the reboot cadence excludes {name!r}, which the inventory does not "
                "declare; an exclusion with no target excuses nothing"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise InventoryError(
                f"the reboot cadence excludes {name!r} without a reason — a target that "
                "does not reboot itself has to say why"
            )

    scheduled = set(reboot_scheduled(targets, reboot))
    for name, entry in targets.items():
        if name in excluded or name in scheduled:
            continue
        raise InventoryError(
            f"target {name!r} has no reboot slot and no exclusion: its risk class "
            f"{entry.get('risk')!r} does not schedule one"
            + (", and a customer reboot waits for approval in words, never for a timer"
               if entry.get("risk") == "customer" else "")
            + ", so say in REBOOT.excluded why it does not reboot itself"
        )


def validate_instruments(instruments=None, targets=None) -> None:
    """Every instrument says where it runs and where it lives; nothing else is owed."""
    instruments = INSTRUMENTS if instruments is None else instruments
    targets = TARGETS if targets is None else targets
    for name, instrument in instruments.items():
        if not isinstance(name, str) or not name.strip():
            raise InventoryError("an instrument needs a non-empty name")
        for field in ("runs_on", "purpose", "source"):
            value = instrument.get(field)
            if not isinstance(value, str) or not value.strip():
                raise InventoryError(f"instrument {name!r} declares no {field}")
        # A mistyped target would render as a row pointing at nothing.
        if instrument["runs_on"] != WORKSTATION and instrument["runs_on"] not in targets:
            raise InventoryError(
                f"instrument {name!r} runs on {instrument['runs_on']!r}, which is neither "
                f"{WORKSTATION!r} nor a declared target"
            )


def validate(targets=None, routes=None, deployments=None) -> None:
    """Validate the whole declaration. Raises InventoryError on the first fault."""
    validate_targets(targets)
    validate_virt(targets)
    validate_routes(routes, targets)
    validate_deployments(deployments, routes, targets)
    validate_supervision(deployments)
    validate_instruments()
    validate_data(deployments)
    validate_env_files(deployments)
    validate_host_env_files(targets)
    validate_git(targets)
    validate_dispositions(deployments)
    validate_reboot(targets)
    validate_backup(deployments)
    validate_security(targets)
    validate_updates()
    validate_imagewatch()
    validate_client_sockets()
    validate_lan_services(targets)
    validate_no_pusher(targets)


def summary() -> str:
    lines = [
        f"{len(TARGETS)} targets, {len(ROUTES)} public names, "
        f"{len(DEPLOYMENTS)} deployments, {len(INSTRUMENTS)} instruments"
    ]
    for name, target in TARGETS.items():
        routes = sum(1 for r in ROUTES if r["target"] == name)
        lines.append(
            f"  {name:22} {target['risk']:9} {target['os']:10} {routes:2} routes  {target['resources']}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    validate()
    if "--validate" in sys.argv:
        print("inventory valid")
        raise SystemExit(0)
    print(summary())
