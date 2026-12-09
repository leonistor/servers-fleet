"""Custom facts for the things pyinfra has no built-in for.

pyinfra's CLI can only call built-in facts, so these are executed through the
same read-only transports: `command` is exactly the shell that runs, `process`
turns its stdout into the shape a snapshot stores. Both are pure, which is why
they live here instead of being inlined as strings in the collector — they can be
tested without a server.

Two of them want root (sshd -T and ufw status). The collector tries `sudo -n`
first and falls back to the unprivileged command, recording which source answered,
so an observation still says something useful on a target without a sudo drop-in.

BackupStatus reads a file the backup runner owns. Its absence is a fact worth
recording, not an error: `default()` says "present: False" so drift can report a
target that has no backup record at all. BackupScope reads the scope the deploy
rendered, and records an unreadable file as such rather than as an empty scope,
because "the runner was never told" and "the runner was told nothing" are
different facts about a target that declares captures.
"""

import json
import re

import surface

try:
    from pyinfra.api import FactBase
except ImportError:  # the collector and its tests run on a Python without pyinfra
    class FactBase:  # minimal stand-in; these classes only use the two hooks below
        def requires_command(self, *args, **kwargs):
            return None

        def default(self):
            return None


SSHD_KEYS = (    "permitrootlogin",
    "passwordauthentication",
    "pubkeyauthentication",
    "x11forwarding",
    "port",
)


class Listeners(FactBase):
    """TCP and UDP listeners and the addresses they are bound to.

    One record per socket: `{protocol, address, port}`, protocol "tcp" or "udp".
    The address is normalized (brackets stripped from IPv6, a bare wildcard kept
    as "*"), so a consumer compares a single shape whether the socket is IPv4,
    IPv6, or a wildcard. `ss -tulnH` prints a `Netid` column once both protocols
    are asked for, which shifts the local address one field to the right; a
    single-protocol line without it is still parsed as TCP.
    """

    command = "ss -tulnH"
    needs_root = False

    def default(self):
        return []

    def process(self, output):
        rows = []
        for line in output:
            fields = line.split()
            if not fields:
                continue
            if fields[0] in ("tcp", "udp"):
                protocol, local_index = fields[0], 4
            else:
                protocol, local_index = "tcp", 3
            if len(fields) <= local_index:
                continue
            address, _, port = fields[local_index].rpartition(":")
            if not port.isdigit():
                continue
            rows.append({
                "protocol": protocol,
                "address": address.strip("[]") or "*",
                "port": int(port),
            })
        return sorted(rows, key=lambda row: (row["port"], row["protocol"], row["address"]))


class SshdEffective(FactBase):
    """The effective sshd configuration, or the declared one when it is unreadable."""

    command = "sshd -T"
    needs_root = True

    def requires_command(self, *args, **kwargs):
        return "sshd"

    def default(self):
        return {"source": "unavailable"}

    def process(self, output):
        values = {}
        for line in output:
            line = line.strip()
            key, _, value = line.partition(" ")
            if key:
                values[key] = value.strip()
        if not values:
            return self.default()
        found = {"source": "sshd -T"}
        found.update({key: values[key] for key in SSHD_KEYS if key in values})
        return found


class SshdConfigDeclared(FactBase):
    """Key directives as written in sshd_config, readable without root."""

    command = "grep -iE '^(PermitRootLogin|PasswordAuthentication|PubkeyAuthentication|Port|Include)' /etc/ssh/sshd_config"
    needs_root = False

    def default(self):
        return {}

    def process(self, output):
        declared = {"source": "sshd_config"}
        for line in output:
            parts = line.split(None, 1)
            if len(parts) == 2:
                declared[parts[0].lower()] = parts[1].strip()
        return declared


def _incoming_allow_rule(line: str):
    """Normalize a ufw rule line into an incoming-allow record, or None.

    A rule line reads `To  Action  From` — `22/tcp  ALLOW IN  Anywhere`. Only an
    inbound ALLOW or LIMIT is an admission; a DENY/REJECT line restricts, and an
    outgoing or forward ALLOW does not face the world. The `To` handle is
    `port/proto` (proto optional, so absent means both) or an application profile
    name, which has no port and is recorded with a null one rather than invented.

    The `From` column is returned too, because a scoped admission and a
    fleet-wide one print the same `To` and `Action`: whether a rule is the
    declared LAN service or an open door lives entirely in its source. The
    column is normalized the way `To` is — the `(v6)` suffix dropped so the v4
    and v6 halves of one rule compare equal — and a line with no readable source
    yields None rather than an invented one, because "not recorded" and
    "Anywhere" are different facts about an admission.
    """
    tokens = line.split()
    for index, token in enumerate(tokens):
        if token not in ("ALLOW", "LIMIT", "DENY", "REJECT"):
            continue
        if token not in ("ALLOW", "LIMIT") or tokens[index + 1:index + 2] != ["IN"]:
            return None
        target = " ".join(tokens[:index]).replace("(v6)", "").strip()
        port_part, _, protocol = target.partition("/")
        port = int(port_part) if port_part.isdigit() else None
        source = " ".join(tokens[index + 2:]).replace("(v6)", "").strip() or None
        return (protocol.strip().lower() or "any", port, source)
    return None


class FirewallState(FactBase):
    """Whichever firewall is in charge, whether it is on, and what it admits.

    Normalized so a consumer can tell the four cases apart without re-parsing
    ufw prose: `active` False with `readable` True is inactive, `readable` False
    is unreadable (a denied probe must not read as "no firewall"), a
    `default_incoming_policy` other than "deny" is default-allow, and
    `incoming_allow` is the set of admitted inbound sockets. Each admission
    records `{protocol, port, source}`: the source is the `From` column, because
    a rule scoped to one network and a rule open to `Anywhere` are otherwise
    indistinguishable, and a legacy record without one is read as unscoped
    rather than as safe. The raw `default_incoming` string and the `rules` count
    are kept for existing consumers and the committed snapshots.
    """

    # `ufw status` needs root, but `command -v` and `systemctl is-active` do not.
    # Without that split, a target whose sudo is unavailable looks like a target
    # with no firewall at all — a false negative on a security check.
    command = (
        "sh -c 'if command -v ufw >/dev/null 2>&1; then echo __HAS_UFW__; "
        "ufw status verbose 2>&1; echo \"__UNIT__$(systemctl is-active ufw 2>/dev/null)\"; "
        "else echo __NO_UFW__; fi'"
    )
    needs_root = False

    def default(self):
        return {
            "backend": "none",
            "active": None,
            "readable": False,
            "default_incoming": None,
            "default_incoming_policy": None,
            "incoming_allow": [],
            "rules": 0,
        }

    def process(self, output):
        if any("__NO_UFW__" in line for line in output):
            return self.default()
        state = {
            "backend": "ufw",
            "active": None,
            "readable": False,
            "default_incoming": None,
            "default_incoming_policy": None,
            "incoming_allow": [],
            "rules": 0,
        }
        seen_status = False
        allow = set()
        for raw in output:
            line = raw.strip()
            if line.startswith("__UNIT__"):
                unit = line[len("__UNIT__"):].strip()
                if not seen_status and unit in ("active", "inactive"):
                    state["active"] = unit == "active"
                continue
            if line.startswith("Status:"):
                seen_status = True
                state["readable"] = True
                state["active"] = line.split(":", 1)[1].strip().lower() == "active"
            elif line.startswith("Default:"):
                value = line.split(":", 1)[1].split(",")[0].strip()
                state["default_incoming"] = value
                state["default_incoming_policy"] = value.split()[0].lower() if value else None
            elif seen_status and any(
                action in line for action in ("ALLOW", "DENY", "REJECT", "LIMIT")
            ):
                state["rules"] += 1
                record = _incoming_allow_rule(line)
                if record is not None:
                    allow.add(record)
        state["incoming_allow"] = [
            {"protocol": protocol, "port": port, "source": source}
            for protocol, port, source in sorted(
                allow,
                key=lambda item: (item[1] is None, item[1] or 0, item[0], item[2] or ""),
            )
        ]
        return state


class UpgradablePackages(FactBase):
    """Names of installed packages with a newer candidate."""

    command = "apt list --upgradable"
    needs_root = False

    def default(self):
        return []

    def process(self, output):
        names = []
        for line in output:
            name = line.split("/")[0].strip()
            if name and "listing" not in name.lower():
                names.append(name)
        return sorted(names)


class BackupStatus(FactBase):
    """The last backup run's record, or the fact that there is none."""

    command = "cat /var/lib/fleet-backup/status.json 2>/dev/null"
    needs_root = False

    def default(self):
        return {"present": False}

    def process(self, output):
        body = "\n".join(output).strip()
        if not body:
            return self.default()
        try:
            record = json.loads(body)
        except json.JSONDecodeError:
            return self.default()
        if not isinstance(record, dict):
            return self.default()
        return {**record, "present": True}


SCOPE_FILE = "/etc/fleet-backup/scope.json"


def _scope_entries(entries) -> list[dict]:
    """Each rendered capture reduced to what drift compares.

    The rendered file also carries `deployment` and `exclude`, which the finding
    does not name; the path, the kind and the stop target are the three facts
    that say whether the target was given the capture its declaration promised.
    """
    return [
        {"path": entry["path"], "kind": entry.get("kind"), "stop": entry.get("stop")}
        for entry in entries or []
        if isinstance(entry, dict) and entry.get("path")
    ]


class BackupScope(FactBase):
    """The capture scope this target's backup runner was actually given.

    `/etc/fleet-backup/scope.json` is the file `deploy/backup.py` renders from
    `backup_scope.scope_for()`, so reading it back is what turns a declaration
    into a fact about the target. An absent, unreadable or malformed file is
    recorded as `read: False` with the reason, never as an empty capture list:
    a target that was never told and one that was told nothing would otherwise
    look the same, and only the first is a defect on a target that declares
    captures.

    The deploy creates `/etc/fleet-backup` as `0700 root` around a world-readable
    `0644` scope, so an unprivileged `cat` cannot traverse the directory; the
    collector tries `sudo -n` first, like the other facts that read a root-only
    file.
    """

    command = f"cat {SCOPE_FILE} 2>/dev/null"
    needs_root = False

    def default(self):
        return {
            "read": False,
            "error": f"no rendered scope at {SCOPE_FILE}: the file is absent or unreadable",
            "path": SCOPE_FILE,
            "captures": [],
            "archives": [],
        }

    def process(self, output):
        body = "\n".join(output).strip()
        if not body:
            return self.default()
        try:
            document = json.loads(body)
        except json.JSONDecodeError as error:
            return {**self.default(), "error": f"{SCOPE_FILE} is not valid JSON: {error}"}
        if not isinstance(document, dict):
            return {**self.default(), "error": f"{SCOPE_FILE} is not a JSON object"}
        # A valid document without a captures list is not a rendered scope, and
        # reading it as one would make "told nothing" out of a wrong file.
        if not isinstance(document.get("captures"), list):
            return {
                **self.default(),
                "error": f"{SCOPE_FILE} has no captures list — not a rendered scope",
            }
        return {
            "read": True,
            "error": None,
            "path": SCOPE_FILE,
            # The rendered file calls the second list `archive`: what the
            # pre-retirement run takes and the schedule never does.
            "captures": _scope_entries(document["captures"]),
            "archives": _scope_entries(document.get("archive")),
        }


class SecurityStatus(FactBase):
    """The last security watch's record, or the fact that there is none."""

    command = "cat /var/lib/fleet-security/status.json 2>/dev/null"
    needs_root = False

    def default(self):
        return {"present": False}

    def process(self, output):
        body = "\n".join(output).strip()
        if not body:
            return self.default()
        try:
            record = json.loads(body)
        except json.JSONDecodeError:
            return self.default()
        if not isinstance(record, dict):
            return self.default()
        # The record carries every advisory as its own row, and on a real target that
        # is thousands of them (`staging` read 3529 unfixed on 2026-11-13). This fact
        # feeds the committed drift baseline, so keeping the rows grew a snapshot
        # from ~3 KB to 865 KB and made it churn on every observation — a baseline
        # nobody can read a diff of. Nothing consumes them: `drift.security_findings`
        # needs `result`, `error`, `last_success` and `scheduled`, and the console
        # reads drift's findings rather than the record's. The rows stay on the target
        # in `/var/lib/fleet-security/status.json`; the baseline keeps the count.
        findings = record.pop("findings", None)
        if isinstance(findings, list):
            record["finding_count"] = len(findings)
        return {**record, "present": True}


class ImagewatchStatus(FactBase):
    """The last imagewatch run's record, or the fact that there is none."""

    command = "cat /var/lib/fleet-imagewatch/status.json 2>/dev/null"
    needs_root = False

    def default(self):
        return {"present": False}

    def process(self, output):
        body = "\n".join(output).strip()
        if not body:
            return self.default()
        try:
            record = json.loads(body)
        except json.JSONDecodeError:
            return self.default()
        if not isinstance(record, dict):
            return self.default()
        # The record carries one finding per vulnerability, and a target with old
        # images can carry hundreds. This fact feeds the committed drift baseline,
        # so the rows stay on the target in
        # `/var/lib/fleet-imagewatch/status.json`; the baseline keeps the count.
        findings = record.pop("findings", None)
        if isinstance(findings, list):
            record["finding_count"] = len(findings)
        return {**record, "present": True}


class GitMirrorStatus(FactBase):
    """The last git mirror run's record, or the fact that there is none.

    Read as a different account than the one that writes it, which is why the
    deploy makes `/var/lib/fleet-git` `0755` and the runner gives its record
    `0644`: a `0600` record would report `present: false` here and silence the
    whole signal.
    """

    command = "cat /var/lib/fleet-git/status.json 2>/dev/null"
    needs_root = False

    def default(self):
        return {"present": False}

    def process(self, output):
        body = "\n".join(output).strip()
        if not body:
            return self.default()
        try:
            record = json.loads(body)
        except json.JSONDecodeError:
            return self.default()
        if not isinstance(record, dict):
            return self.default()
        # No trimming: a repository name and an `ok`/`failed`/`skipped` is the
        # whole record, unlike the security watch's thousands of advisory rows.
        return {**record, "present": True}


class EtckeeperState(FactBase):
    """Whether /etc is under etckeeper's git history, and how it auto-commits.

    The probe is read-only and unprivileged: it asks `command -v`, reads two
    directories, reads `git log`, and asks `systemctl is-active` — none of which
    writes or needs root. On a target that has neither etckeeper nor git it prints
    the absent marker instead of failing, so "not installed" is a fact an
    observation can record, not an error a collect trips over.
    """

    command = (
        "sh -c '"
        "if command -v etckeeper >/dev/null 2>&1; then "
        "echo __HAS_ETCKEEPER__; "
        "if [ -d /etc/.git ]; then echo __REPO__; fi; "
        "if command -v git >/dev/null 2>&1; then "
        "echo \"__COMMIT__$(git -C /etc log -1 --format=%ci 2>/dev/null)\"; "
        "fi; "
        "if [ \"$(systemctl is-active etckeeper.timer 2>/dev/null)\" = active ]; then "
        "echo __AUTOCOMMIT_TIMER__; "
        "elif [ -f /etc/cron.daily/etckeeper ]; then echo __AUTOCOMMIT_CRON__; "
        "else echo __AUTOCOMMIT_NONE__; fi; "
        "else echo __NO_ETCKEEPER__; fi'"
    )
    needs_root = False

    def default(self):
        return {"installed": False, "repo": False}

    def process(self, output):
        if not any("__HAS_ETCKEEPER__" in line for line in output):
            return self.default()
        state = {
            "installed": True,
            "repo": any("__REPO__" in line for line in output),
            "last_commit": None,
            "autocommit": "unknown",
        }
        for raw in output:
            line = raw.strip()
            if line.startswith("__COMMIT__"):
                value = line[len("__COMMIT__"):].strip()
                if value:
                    state["last_commit"] = value
            elif line.startswith("__AUTOCOMMIT_TIMER__"):
                state["autocommit"] = "timer"
            elif line.startswith("__AUTOCOMMIT_CRON__"):
                state["autocommit"] = "cron.daily"
            elif line.startswith("__AUTOCOMMIT_NONE__"):
                state["autocommit"] = "none"
        return state


def declared_units() -> list[str]:
    """Every unit the inventory says supervises a deployment, deduped and sorted.

    Derived from `surface.DEPLOYMENTS` rather than written here, so a second
    supervised deployment is observed the day it is declared instead of the day
    someone remembers to edit this fact. The same list, in the same order, backs
    both the command and its parser.
    """
    return sorted({
        deployment["unit"]
        for deployment in surface.DEPLOYMENTS.values()
        if deployment.get("unit")
    })


def declared_env_paths() -> list[str]:
    """Every secret-file path the declaration names, deduped and sorted.

    Union of `ENV_FILES` (keyed by deployment) and `HOST_ENV_FILES` (keyed by
    target), so the fact asks one target about every declared path the way
    `UnitStates` asks about every declared unit. Drift judges only the paths
    declared for the target it is reading, so a path that lives on another target
    not answering here is a fact, not a finding.
    """
    paths: set[str] = set()
    for files in surface.ENV_FILES.values():
        for entry in files:
            paths.add(entry["path"])
    for files in surface.HOST_ENV_FILES.values():
        for entry in files:
            paths.add(entry["path"])
    return sorted(paths)


class EnvFileModes(FactBase):
    """The observed mode of every secret file the declaration names.

    `stat` prints `%n %a` for each path that exists on this target; a path the target
    does not hold prints nothing, so its absence is a fact drift can report
    rather than an error the collector trips over. The trailing `true` keeps a
    missing path from failing the whole probe: `stat` exits non-zero when any
    operand is absent, and one absent path must not blank the rest.

    `needs_root` because the operational agents' files sit inside `0700`
    root-owned directories; the collector tries `sudo -n` first.
    """

    command = (
        "sh -c 'stat -c \"%n %a\" " + " ".join(declared_env_paths()) + " 2>/dev/null; true'"
        if declared_env_paths() else "true"
    )
    needs_root = True

    def default(self):
        return {}

    def process(self, output):
        modes = {}
        for line in output:
            # Split from the right so a path containing a space still pairs
            # with its mode; a line that does not end in digits is not ours.
            fields = line.rsplit(None, 1)
            if len(fields) == 2 and fields[1].isdigit():
                modes[fields[0]] = fields[1]
        return modes


class UnitStates(FactBase):
    """The runtime state of every unit a deployment declares.

    `systemctl is-active` prints one line per unit, in the order asked, so the
    parser pairs lines to units positionally. A line the target did not print is
    recorded as "unknown" — a missing line says nothing about the unit, and must
    not read as "down". With no unit declared the command is a no-op and the
    parser returns the same empty map `default()` does.
    """

    command = (
        "systemctl is-active " + " ".join(declared_units())
        if declared_units() else "true"
    )
    needs_root = False

    def default(self):
        return {}

    def process(self, output):
        states = {}
        for index, unit in enumerate(declared_units()):
            line = output[index].strip() if index < len(output) else ""
            states[unit] = line or "unknown"
        return states


_SIZE_UNITS = {
    "": 1,
    "b": 1,
    "kb": 1000, "k": 1024, "kib": 1024, "ki": 1024,
    "mb": 1000**2, "m": 1024**2, "mib": 1024**2, "mi": 1024**2,
    "gb": 1000**3, "g": 1024**3, "gib": 1024**3, "gi": 1024**3,
    "tb": 1000**4, "t": 1024**4, "tib": 1024**4, "ti": 1024**4,
    "pb": 1000**5, "p": 1024**5, "pib": 1024**5, "pi": 1024**5,
}


def parse_size(text: str) -> int | None:
    """Docker's human size ("251.5MiB", "5.15GB", "484K") as bytes, or ``None``.

    Docker prints both SI units (GB) and IEC units (GiB) depending on the
    command, and the two differ by about 7 %, so the unit is honoured rather
    than assumed. Anything not recognized — a bare number with no unit is
    allowed, a word that carries no digits is not — is ``None``: an unparsed
    size is unknown, and unknown must never collapse into zero.
    """
    match = re.fullmatch(r"([0-9]*\.?[0-9]+)\s*([A-Za-z]*)", text.strip())
    if not match:
        return None
    number, unit = match.groups()
    factor = _SIZE_UNITS.get(unit.lower())
    if factor is None:
        return None
    return int(float(number) * factor)


class DockerContainers(FactBase):
    """Every container, running or not, with the image it was started from.

    `docker ps -a`, not `docker ps`: a stack that is stopped is still a container
    with a state of its own and a writable layer that still costs disk, and
    `docker ps` would omit it — the parked stack that must remain a row rather
    than vanish from the view. The image is recorded as it runs (`{{.Image}}`),
    so a declared tag can be compared with the one actually running rather than
    with what the compose file says should be. `state` is the daemon's own word
    ("running", "exited"), not a boolean; `writable` is the container layer in
    bytes, the `(virtual …)` half of `{{.Size}}` discarded.
    """

    command = (
        "docker ps -a --format "
        "'{{.Names}}|{{.Image}}|{{.State}}|{{.Size}}|{{.Ports}}'"
    )
    needs_root = True

    def default(self):
        return []

    def process(self, output):
        rows = []
        for line in output:
            name, _, rest = line.partition("|")
            image, _, rest = rest.partition("|")
            state, _, rest = rest.partition("|")
            size, _, ports = rest.partition("|")
            if name.strip():
                rows.append({
                    "name": name.strip(),
                    "image": image.strip(),
                    "state": state.strip(),
                    "writable": parse_size(size.split("(")[0]),
                    "ports": ports.strip(),
                })
        return rows


class DockerMemory(FactBase):
    """What each running container holds, from one `docker stats` sample.

    A point sample, not an average: `--no-stream` samples for about two seconds
    and reports the moment it lands, and its CPU figure reads `0.00` on a fresh
    sample, so only memory is taken. A container the output omits has no entry
    here and its memory stays unknown — never zero — which is why a missing name
    is left out rather than defaulted, and why the value is `None` rather than
    `0` when the usage cannot be parsed.
    """

    command = "docker stats --no-stream --format '{{.Name}}|{{.MemUsage}}'"
    needs_root = True

    def default(self):
        return {}

    def process(self, output):
        samples = {}
        for line in output:
            name, _, usage = line.partition("|")
            if name.strip():
                samples[name.strip()] = parse_size(usage.split("/")[0])
        return samples


class DockerImages(FactBase):
    """The images the target holds, with the disk each occupies.

    Keyed by reference (`repository:tag`), because that is what a compose file
    names and what `docker ps` reports as running. The size is the image's own
    layers, shared with every container started from it — so a per-stack total
    that adds it counts those bytes once per stack. That is the per-stack cost
    the view wants and it says so; it is not a fleet total.
    """

    command = "docker images --format '{{.Repository}}:{{.Tag}}|{{.Size}}'"
    needs_root = True

    def default(self):
        return []

    def process(self, output):
        rows = []
        for line in output:
            reference, _, size = line.partition("|")
            if reference.strip():
                rows.append({
                    "reference": reference.strip(),
                    "size": parse_size(size),
                })
        return rows


class StackDirs(FactBase):
    """The disk each stack directory holds, keyed by the stack's name.

    A stack keeps its directory at `/srv/tools/<slug>/` on the target
    (`deploy/stacks.py`; the path keeps the old word on purpose, D-2), so the
    directory's own name is the stack's name and no second mapping is needed.
    Only that directory is measured: a recursive size of the data root would walk
    the overlayfs mounts of every running container and count them twice, and
    would still miss the image layers, which live in containerd's store rather
    than under the declared `data-root` (`measure-disk-memory.md`). A directory
    the glob does not match is **absent, not zero** — a stack whose disk was not
    measured and one that holds nothing are different facts.
    """

    command = "sh -c 'du -s -B1 /srv/tools/*/ 2>/dev/null; true'"
    needs_root = True

    def default(self):
        return {}

    def process(self, output):
        sizes = {}
        for line in output:
            fields = line.split(None, 1)
            if len(fields) != 2 or not fields[0].isdigit():
                continue
            slug = fields[1].strip().rstrip("/").rpartition("/")[2]
            if slug:
                sizes[slug] = int(fields[0])
        return sizes


class DockerAccess(FactBase):
    """Whether docker is installed on the target, and whether it answers.

    Three states, because "nothing is running" and "I could not look" are
    different facts about a target that declares a stack: `absent` (no docker
    installed), `denied` (installed, but the socket refused the read — no
    `sudo -n` and no docker-group membership), and `read`. Without it an empty
    container list from a refused socket reads as an empty fleet, which is the
    one mistake this fleet's views keep being built to avoid.
    """

    command = (
        "sh -c 'command -v docker >/dev/null 2>&1 || { echo __NO_DOCKER__; exit 0; }; "
        "docker ps -aq >/dev/null 2>&1 && echo __DOCKER_READ__ || echo __DOCKER_DENIED__'"
    )
    needs_root = True

    def default(self):
        return "unknown"

    def process(self, output):
        text = " ".join(output)
        if "__DOCKER_READ__" in text:
            return "read"
        if "__DOCKER_DENIED__" in text:
            return "denied"
        if "__NO_DOCKER__" in text:
            return "absent"
        return "unknown"
