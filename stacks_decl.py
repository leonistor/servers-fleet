"""Read the declared side of a stack from `stacks/<slug>/compose.yaml`.

This is a **reader** for the shape this repository writes into a stack's compose
file, not a general YAML parser. A stack's declaration is its directory plus its
`surface.LAN_SERVICES` permit (D40); this module reads the one file and reports
what it did read and what it could not, so a projection can show declared beside
observed (design D-1: per-stack disk is *parts on the target, a sum in the
projection* — the declared image is the part that lives in the repository, not on
the target, and this module supplies it). It is a reader, never a second
declaration: where the file's shape is not one this reader knows, it records a
reason in `unreadable` and never invents a value.

A file may declare **several services** — a board runs beside its database and its
object store — so each is reported in `services`. The top-level fields name the
primary service (the first that publishes a host port, else the first declared)
and the union of every host port, because a permit or a route admits each one.
A port published on `127.0.0.1` is recorded in `loopback_ports` as well: it is an
operator tool on the target, not a LAN service, so no permit admits it and drift
excludes it as loopback.

Stdlib only and pure: no network, no subprocess, no written file. PyYAML is not
available here and must not be added, so the compose files are read with the
small, regular subset they are written in — comments, quoting, and the block
mappings and sequences the three real files use.

The `dormant` flag mirrors `deploy/stacks.py`'s `DORMANT` rule: a file named
`DORMANT` sits beside the compose file. That deploy file cannot be imported —
importing it runs pyinfra operations at module level and needs a pyinfra host —
so the rule is restated here rather than imported. It is one rule, and both
places say the same thing: a stack is kept but deliberately stopped.

The `purpose` is prose from a `PURPOSE` file beside the compose file, and it is not
the compose file's to carry: a view that names a stack without it is a list of
slugs. The file is not YAML and is never read as an image, a port or a dormant
marker — those keep their own readers, below.
"""

from __future__ import annotations

import pathlib
import re

# Mirror `deploy/stacks.py`'s STACKS_DIR. Computed from this file's location, not
# imported, so no pyinfra host or connection is needed to read the declarations.
STACKS_DIR = pathlib.Path(__file__).resolve().parent / "stacks"

# The host side of a port spec must be a plain number. `\d` would admit
# non-ASCII digits on some builds, so the class is explicit.
_HOST_PORT = re.compile(r"[0-9]+")

# The compose short-syntax protocols. Anything else is a shape this reader does
# not know and is reported rather than guessed.
_PROTOCOLS = ("tcp", "udp", "sctp")


def load(root: pathlib.Path | None = None) -> dict[str, dict]:
    """One entry per `stacks/<slug>/compose.yaml`, keyed by slug.

    `root` defaults to this repository's `stacks/`; pass another directory in a
    test to read a synthesised tree. A directory with no `compose.yaml` is not a
    stack (mirroring `deploy/stacks.py`), and the entries are keyed and ordered
    by slug so a projection iterates them stably.
    """
    root = STACKS_DIR if root is None else pathlib.Path(root)
    out: dict[str, dict] = {}
    if not root.is_dir():
        return out

    for slug in _slugs(root):
        entry = {
            "slug": slug,
            # Repo-relative by contract, like every other declaration path this
            # repository reports; it is the file's address in the repository
            # even when `root` points at a synthesised tree.
            "path": (pathlib.PurePosixPath("stacks") / slug / "compose.yaml").as_posix(),
            "dormant": (root / slug / "DORMANT").is_file(),
            "purpose": _purpose(root / slug / "PURPOSE"),
            "image": None,
            "container": None,
            "ports": [],
            "loopback_ports": [],
            "volumes": [],
            "unreadable": None,
        }
        try:
            text = (root / slug / "compose.yaml").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            entry["unreadable"] = f"the compose file could not be read: {exc}"
        else:
            entry.update(_read(text))
        out[slug] = entry

    return out


def _slugs(root: pathlib.Path) -> list[str]:
    """Directories under `root` that carry a compose file, sorted by name."""
    return sorted(path.name for path in root.iterdir() if (path / "compose.yaml").is_file())


def _purpose(path: pathlib.Path) -> str | None:
    """The one-line purpose beside a compose file, or None when there is none.

    The file is prose, not YAML: the first line that is neither blank nor a `#`
    comment, stripped. An absent or empty file leaves `purpose` None rather than
    inventing a line — the stacks-layer check is what refuses that, because this
    reader's job is to report what the directory says.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return stripped
    return None


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_ignorable(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def _read(text: str) -> dict:
    """Read one compose file's text into the entry fields it can supply.

    A compose file may declare several services: a board runs beside its database
    and its object store, and that is one app, not three stacks. Each is recorded
    in `services`. The top-level `image`, `container` and `volumes` name the
    **primary** service — the first that publishes a host port, else the first
    declared — and `ports` is the union of every host port in the file, because a
    permit or a route has to admit each one. Order the app's service first: the
    file is written by hand, and this reader does not guess which sidecar is the
    face of the app.
    """
    lines = text.splitlines()
    index = _find_services(lines)
    if index is None:
        return _blank("the file has no top-level services: block")

    blocks = _service_blocks(lines[index + 1 :])
    if not blocks:
        return _blank("the services: block declares no service")

    services: list[dict] = []
    for name, entries in blocks:
        parsed = _parse_service(name, entries)
        parsed["name"] = name
        services.append(parsed)

    primary = next((service for service in services if service["ports"]), services[0])
    # A port is loopback-only when every service that publishes it binds 127.0.0.1;
    # one service binding it on the LAN makes the permit question real for the port.
    occurrences: dict[int, list[bool]] = {}
    for service in services:
        for port in service["ports"]:
            occurrences.setdefault(port, []).append(port in service["loopback_ports"])
    ports = sorted(occurrences)
    loopback_ports = sorted(port for port, binds in occurrences.items() if all(binds))
    volumes: list[str] = []
    for service in services:
        for source in service["volumes"]:
            if source not in volumes:
                volumes.append(source)
    return {
        "image": primary["image"],
        "container": primary["container"],
        "ports": ports,
        "loopback_ports": loopback_ports,
        "volumes": volumes,
        "services": services,
        # The reason a *primary* service could not be read is the stack's; a
        # sidecar's bad port is its own service's finding and must not blank a
        # row that has a readable face.
        "unreadable": primary["unreadable"],
    }


def _blank(reason: str) -> dict:
    """The entry fields for a file nothing about which can be read."""
    return {
        "image": None,
        "container": None,
        "ports": [],
        "loopback_ports": [],
        "volumes": [],
        "services": [],
        "unreadable": reason,
    }


def _find_services(lines: list[str]) -> int | None:
    """The index of the top-level `services:` key, or None."""
    for index, line in enumerate(lines):
        if _is_ignorable(line):
            continue
        if _indent(line) == 0 and line.strip().partition(":")[0] == "services":
            return index
    return None


def _service_blocks(lines: list[str]) -> list[tuple[str, list[tuple[int, str]]]]:
    """Split the text after `services:` into one (name, lines) pair per service.

    The indent a service name sits at is taken from the first indented line, so
    nothing here assumes two spaces; the lines a service owns are every deeper
    non-comment line up to the next service or the next top-level key.
    """
    blocks: list[tuple[str, list[tuple[int, str]]]] = []
    service_indent: int | None = None
    current: tuple[str, list[tuple[int, str]]] | None = None

    for line in lines:
        if _is_ignorable(line):
            continue
        indent = _indent(line)
        content = line.strip()
        if indent == 0:
            # A new top-level key ends the services section.
            break
        if service_indent is None:
            service_indent = indent
        if indent == service_indent:
            if content.endswith(":"):
                current = (_scalar(content[:-1]), [])
                blocks.append(current)
            else:
                # A service written inline is not a shape this reader knows.
                current = None
            continue
        if current is not None:
            current[1].append((indent, content))

    return blocks


def _parse_service(name: str, entries: list[tuple[int, str]]) -> dict:
    """Read one service's `image`, `container_name`, `ports` and `volumes`."""
    reasons: list[str] = []
    image: str | None = None
    container: str | None = None
    ports: list[int] = []
    loopback_ports: list[int] = []
    volumes: list[str] = []
    current_key: str | None = None

    # A service key sits at the shallowest indent inside the service; deeper
    # lines are either a key's block (healthcheck fields) or a sequence item.
    key_indent = min(
        (indent for indent, content in entries if not content.startswith("-")),
        default=None,
    )

    for indent, content in entries:
        if content.startswith("-"):
            item = content[1:].strip()
            if current_key == "ports":
                port, loopback, reason = _port(item)
                if reason is not None:
                    reasons.append(reason)
                elif port is not None:
                    ports.append(port)
                    if loopback:
                        loopback_ports.append(port)
            elif current_key == "volumes":
                source, reason = _volume_source(item)
                if reason is not None:
                    reasons.append(reason)
                elif source is not None:
                    volumes.append(source)
            continue

        if key_indent is None or indent != key_indent:
            # A nested key under healthcheck/environment/etc.: not a field of
            # this reader, and its sequence items are not a declared port or bind.
            continue

        key, _, value = content.partition(":")
        key = key.strip()
        value = _scalar(value)
        if key == "image":
            image = value or None
            current_key = None
        elif key == "container_name":
            container = value or None
            current_key = None
        elif key in ("ports", "volumes"):
            if value:
                reasons.append(
                    f"{key}: is written inline ({value!r}); this reader knows only a block list"
                )
                current_key = None
            else:
                current_key = key
        else:
            current_key = None

    if image is None:
        reasons.append(f"the service {name!r} declares no image:")

    return {
        "image": image,
        "container": container,
        "ports": sorted(set(ports)),
        "loopback_ports": sorted(set(loopback_ports)),
        "volumes": volumes,
        "unreadable": "; ".join(reasons) if reasons else None,
    }


def _scalar(value: str) -> str:
    """A scalar value: strip whitespace, a trailing comment, and quotes.

    A `#` only starts a comment in YAML when whitespace precedes it, so a tag or
    a path that contains one is left alone.
    """
    value = value.strip()
    if " #" in value:
        value = value.split(" #", 1)[0].strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def _port(spec: str) -> tuple[int | None, bool, str | None]:
    """The host port from one `ports:` entry, whether it binds loopback, or a reason.

    Understood: a bare `"8080"`, a `"host:container"` pair, and the full
    `"ip:host:container"` form, each with an optional `/tcp` or `/udp`. The value
    recorded is the **host** port. A range or any other shape is a reason, never
    a port — an unreadable declaration is a finding, not a number to guess.

    A bare port is read as the port on both sides: the declaration names one
    number, and inventing the ephemeral host port Compose would assign would be a
    guess this reader does not make. It is not loopback: Compose publishes it on
    every interface. The loopback flag is the `ip` side of the full form, and only
    `127.0.0.1` is understood today — the shape this repository writes.
    """
    text = _scalar(spec)
    if not text:
        return None, False, "an empty port entry"

    if "/" in text:
        address, _, protocol = text.rpartition("/")
        if protocol.lower() not in _PROTOCOLS:
            return None, False, f"port {spec!r} names an unknown protocol {protocol!r}"
        text = address

    parts = text.split(":")
    if len(parts) > 3:
        return None, False, f"port {spec!r} has more parts than ip:host:container"
    bind = parts[0] if len(parts) == 3 else None
    host = parts[0] if len(parts) == 1 else parts[-2]

    if "-" in host:
        return None, False, f"port {spec!r} is a range; ranges are not recorded"
    if not _HOST_PORT.fullmatch(host):
        return None, False, f"port {spec!r} has no readable host port"
    return int(host), bind == "127.0.0.1", None


def _volume_source(item: str) -> tuple[str | None, str | None]:
    """The host side of one `volumes:` entry, verbatim, or a reason.

    A single path is an anonymous (container-only) volume: it has no host side to
    record, which is not the same as a declaration this reader failed to read, so
    it is simply left out rather than reported.
    """
    text = _scalar(item)
    parts = text.split(":")
    if len(parts) == 1:
        return None, None
    source = parts[0].strip()
    if not source:
        return None, f"volume {item!r} has an empty host side"
    return source, None
