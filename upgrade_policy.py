"""The standing apt policy as text: two drop-ins, and the script that reads them back.

Pure by design, like `monitor_config.py`, `caddyfile.py` and `backup_scope.py`:
this module renders strings and decides nothing about a host. It installs
nothing, talks to no target, writes no file, and holds no secret.
`deploy/upgrade_policy.py` renders the results onto a target, so what a target will
carry is reviewable as a text diff before it runs, and what the read-back
compares can be tested offline.

Why drop-ins and not the packaged files: `20auto-upgrades` and
`50unattended-upgrades` are the image's, `99cloud-a` is the provider's, and the
spec forbids editing any of them. `52fleet-unattended-upgrades` sorts after both
packaged files, so its scalars are the effective ones for the keys it names;
`#clear` removes an inherited origin list before the declared list is
written, so a package's default cannot widen what upgrades itself without
showing up as a diff here. `99cloud-a` still sorts after this file — it sets only
`Acquire::` keys, and this module manages none, so neither file overrides the
other.

`Unattended-Upgrade::Remove-Unused-Kernel-Packages` is **false**, unlike the
reference policy's default: that policy can run the removal inside a scheduled
upgrade, while `AGENTS.md` forbids deleting packages on the customer target and
kernel cleanup has not been reviewed for it. `apps` and the customer target carry
19 and 23 old kernels at 17% and 25% disk — a hygiene change of its own, not a
reason to widen this one. `Automatic-Reboot` is false, and a reboot stays a
planned operation in `deploy/reboot.py`.

Why the read-back exists: a converged host has to be *provably* converged, and
"the timer is enabled" is not evidence that the policy is in force. The check
runs `apt-config dump`, keeps exactly the keys this module manages, normalises a
named list entry (`Key:: "value";`) to `Key::value`, sorts both sides and
compares; it also refuses `APT::Periodic::Enable "0"`, a missing
`unattended-upgrade` binary, and an unenabled daily timer. It writes nothing, and
neither does the pre-write guard beside it.
"""

from __future__ import annotations

import re

import surface

#: The two packages. `unattended-upgrades` is the timer pair, `needrestart` is
#: what turns a patched library into a restarted service.
PACKAGES = ("unattended-upgrades", "needrestart")

APT_DROPIN = "/etc/apt/apt.conf.d/52fleet-unattended-upgrades"
NEEDRESTART_DROPIN = "/etc/needrestart/conf.d/60-fleet-unattended-upgrades.conf"

#: The only paths this module writes, through the deploy file. The guard below
#: reads them and the plan names them, so the three cannot drift apart.
WRITTEN_PATHS = (APT_DROPIN, NEEDRESTART_DROPIN)

HEADER = "Managed by this repository (deploy/upgrade_policy.py). Do not edit by hand."

# The periodic scalars, in the order the design's drop-in lists them.
PERIODIC = (
    ("APT::Periodic::Update-Package-Lists", "1"),
    ("APT::Periodic::Unattended-Upgrade", "1"),
    ("APT::Periodic::AutocleanInterval", "7"),
)

ALLOWED_ORIGINS_KEY = "Unattended-Upgrade::Allowed-Origins"
ORIGINS_KEY = "Unattended-Upgrade::Origins-Pattern"
BLACKLIST_KEY = "Unattended-Upgrade::Package-Blacklist"

# The two declared origins: the release archive and the security suite. The first
# is the packaged file's own default, typed out rather than inherited — since
# 2026-12-01 security fixes also arrive in the release archive as point releases
# (glibc, grub, sudo), and a security-only list leaves them unappliable forever.
# `${distro_codename}` is left for unattended-upgrades to expand at run time, which
# is why the dump still carries it literally.
ORIGINS = (
    "origin=Debian,codename=${distro_codename},label=Debian",
    "origin=Debian,codename=${distro_codename}-security,label=Debian-Security",
)

# Cleared before the blocks below are declared: an inherited list would otherwise
# add an origin (or an exemption) that nobody reviewed.
CLEARED = (ALLOWED_ORIGINS_KEY, ORIGINS_KEY, BLACKLIST_KEY)

#: The two cleared lists whose declared state is empty. A value on
#: `Allowed-Origins` is an origin set wider than the declared one; a value on
#: `Package-Blacklist` is a package held back from automatic updates. Both are
#: compared, not merely cleared.
EMPTY_KEYS = (ALLOWED_ORIGINS_KEY, BLACKLIST_KEY)

UNATTENDED = (
    ("Unattended-Upgrade::Remove-Unused-Kernel-Packages", "false"),
    ("Unattended-Upgrade::Remove-Unused-Dependencies", "false"),
    ("Unattended-Upgrade::Automatic-Reboot", "false"),
    ("Unattended-Upgrade::Automatic-Reboot-Time", "04:30"),
    ("Unattended-Upgrade::SyslogEnable", "true"),
)

#: Every key the check judges: the scalars above, the list it writes, and both
#: lists it empties. A value a foreign drop-in adds to any of them is a finding.
MANAGED_KEYS = tuple(key for key, _ in PERIODIC + UNATTENDED) + (ORIGINS_KEY,) + EMPTY_KEYS

#: The two dump line shapes, applied in this order: a named list entry
#: (`Key:: "value";`) keeps its `::` and gains the value, a scalar
#: (`Key "value";`) gains the `::`. Both land on `Key::value`, which is why the
#: two sides can be compared as sorted text. The entry rule runs first because it
#: is the narrower one — after it, a line no longer looks like a scalar.
LIST_ENTRY_SED = r's/^([^ ]+::) "(.*)";$/\1\2/'
SCALAR_SED = r's/^([^ ]+) "(.*)";$/\1::\2/'


def apt_dropin() -> str:
    """The apt drop-in, byte for byte as the design's decision 4 states it."""
    lines = ["// " + HEADER]
    lines += [f'{key} "{value}";' for key, value in PERIODIC]
    lines.append("")
    lines += [f"#clear {key};" for key in CLEARED]
    lines.append(f"{ORIGINS_KEY} {{")
    lines += [f'        "{origin}";' for origin in ORIGINS]
    lines.append("};")
    lines += [f"{BLACKLIST_KEY} {{", "};", ""]
    lines += [f'{key} "{value}";' for key, value in UNATTENDED]
    return "\n".join(lines) + "\n"


def needrestart_dropin() -> str:
    """The needrestart drop-in: restart the affected service, do not just list it.

    `a` restarts; the modes that only list leave a patched library loaded in a
    running process until someone logs in, which on a headless target is never.
    needrestart reads `conf.d/*.conf` last-wins, so no packaged file is edited.
    """
    return "\n".join(
        [
            "# " + HEADER,
            "# 'a' restarts the affected service instead of only listing it.",
            "$nrconf{restart} = 'a';",
            "",
        ]
    )


def expected_lines() -> list[str]:
    """The declared state as sorted `key::value` lines: the check's expected side.

    A scalar is one line, a named list entry one line, and a cleared list is the
    bare `key::` — empty on purpose, so a value a later drop-in adds there is an
    extra line the comparison sees rather than an absence it cannot.

    Both sides come from the same constants that render the drop-in, so a value
    that drifts in the renderer cannot pass its own check.
    """
    lines = [f"{key}::{value}" for key, value in PERIODIC + UNATTENDED]
    lines += [f"{ORIGINS_KEY}::{origin}" for origin in ORIGINS]
    lines += [f"{key}::" for key in EMPTY_KEYS]
    return sorted(lines)


def filter_pattern() -> str:
    """`grep -E` alternation of exactly the managed keys, longest name first.

    Longest first because `Unattended-Upgrade::Automatic-Reboot` is a prefix of
    `...Automatic-Reboot-Time`, and the alternation must not stop at the shorter
    name. `( |::)` is the boundary: a scalar follows its key with a space, a
    named list entry with `::`.
    """
    keys = sorted(MANAGED_KEYS, key=len, reverse=True)
    return "^(" + "|".join(re.escape(key) for key in keys) + ")( |::)"


def guard_command(paths=WRITTEN_PATHS) -> str:
    """Refuse a drop-in path that exists and is not a regular file.

    `files.put` follows a symlink and writes its target, and it unlinks whatever
    else is in the way, so a path this repository does not own could be
    redirected or replaced silently. pyinfra has no per-operation precondition,
    so the refusal is an operation before the write: a plan shows it, and a
    non-zero exit stops the run before the first byte is placed.
    """
    return "\n".join(
        [
            "set -eu",
            "for path in " + " ".join(paths) + "; do",
            '    if [ -L "$path" ]; then',
            '        echo "upgrade-policy: $path is a symlink; refusing to write through it" >&2',
            "        exit 1",
            "    fi",
            '    if [ -e "$path" ] && [ ! -f "$path" ]; then',
            '        echo "upgrade-policy: $path exists and is not a regular file; refusing to replace it" >&2',
            "        exit 1",
            "    fi",
            "done",
        ]
    ) + "\n"


def check_command() -> str:
    """The read-back: `apt-config dump` against the declaration, and nothing written.

    A shell script because it runs on the target, and one script because a check
    split into steps can pass between them. `LC_ALL=C` makes the target's sort
    and `expected_lines()` agree on order.
    """
    effective = (
        "effective=\"$(printf '%s\\n' \"$dump\" | grep -E '"
        + filter_pattern()
        + "' | sed -E -e '"
        + LIST_ENTRY_SED
        + "' -e '"
        + SCALAR_SED
        + "' | grep -v '::$' | sort)\""
    )
    return "\n".join(
        [
            "set -eu",
            "export LC_ALL=C",
            "",
            'dump="$(apt-config dump)"',
            "",
            "# Periodic::Enable 0 stops the daily runs without disabling the units, so",
            "# the is-enabled check below would still report them as enabled.",
            "if printf '%s' \"$dump\" | grep -qxF 'APT::Periodic::Enable \"0\";'; then",
            "    echo 'upgrade-policy: APT::Periodic::Enable is 0; the daily runs would never happen' >&2",
            "    exit 1",
            "fi",
            "",
            "# A drop-in for a tool nobody installed is a policy that never runs.",
            "if ! command -v unattended-upgrade >/dev/null 2>&1; then",
            "    echo 'upgrade-policy: unattended-upgrade is not on PATH; unattended-upgrades is not installed' >&2",
            "    exit 1",
            "fi",
            "",
            "# `enabled-runtime` is a tmpfs link that does not survive the next boot, so",
            "# it is refused with `disabled` and `masked`.",
            "for unit in apt-daily.timer apt-daily-upgrade.timer; do",
            '    state="$(systemctl is-enabled "$unit" 2>&1 || true)"',
            '    if [ "$state" != "enabled" ]; then',
            '        echo "upgrade-policy: $unit is $state, not enabled" >&2',
            "        exit 1",
            "    fi",
            "done",
            "",
            "# Only the keys this module manages: the packaged drop-ins' own keys and",
            "# the provider's Acquire pair are not this file's to judge.",
            effective,
            "",
            "# The cleared lists are expected empty, and their marker is synthesised from",
            "# the absence of a value rather than read from the dump: whether apt prints",
            "# nothing or `Key \"\";` for an empty list is a detail this check does not",
            "# depend on. A value on either one is therefore an extra line, not a gap.",
            'cleared=""',
            "for key in " + " ".join(EMPTY_KEYS) + "; do",
            '    if ! printf \'%s\\n\' "$dump" | grep -q "^$key:: "; then',
            '        cleared="$cleared',
            '$key::"',
            "    fi",
            "done",
            "effective=\"$(printf '%s\\n%s\\n' \"$effective\" \"$cleared\" | grep -v '^$' | sort)\"",
            "",
            "expected=\"$(cat <<'EOF'",
            "\n".join(expected_lines()),
            "EOF",
            ")\"",
            "",
            'if [ "$effective" != "$expected" ]; then',
            "    printf '%s\\n' 'upgrade-policy: the effective apt policy differs from the declaration' >&2",
            "    printf '%s\\n' '--- expected' >&2",
            "    printf '%s\\n' \"$expected\" >&2",
            "    printf '%s\\n' '--- effective' >&2",
            "    printf '%s\\n' \"$effective\" >&2",
            "    exit 1",
            "fi",
            "",
            # `tr -d ' '` because BSD `wc` pads its count and GNU's does not, and both
            # should print the same line here.
            "printf 'upgrade-policy: %s managed values match apt-config dump\\n' "
            "\"$(printf '%s\\n' \"$expected\" | wc -l | tr -d ' ')\"",
        ]
    ) + "\n"


def plan_summary(target: str) -> str:
    """What a person approving this plan needs, in the order they ask it."""
    risk = surface.risk_of(target)
    return "\n".join(
        [
            f"upgrade policy plan for {target} (risk {risk})",
            f"  installs       {', '.join(PACKAGES)} (reconciled; present is no change)",
            "  writes         " + WRITTEN_PATHS[0],
            "                 " + WRITTEN_PATHS[1],
            "  policy         release archive + security suite; no automatic reboot; no kernel or "
            "dependency removal",
            "  needrestart    $nrconf{restart} = 'a' — a patched library restarts its service",
            "  checks         apt-config dump, read-only: the managed keys as sorted sets, plus "
            "APT::Periodic::Enable, the binary and both daily timers",
            "  untouched      /etc/apt/apt.conf.d/20auto-upgrades, 50unattended-upgrades and "
            "99cloud-a, every other packaged file, no reboot, no package removal, other targets",
            "  rollback       remove the two drop-ins; the packaged policy is what remains",
        ]
    )


if __name__ == "__main__":
    print(apt_dropin(), end="")
