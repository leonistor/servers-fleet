"""What a published replica must never contain.

The private repository has a renderer and an exact deny list; neither is published,
because the list would name what it protects. What a reader can check instead is
**shape**: an address that can belong to somebody, a name that resolves on a local
network, a home directory with a username in it.

The rules name no real value. That is the point — a guard that listed the fleet's
hostnames would leak them in the repository anyone can read.
"""

from __future__ import annotations

import ipaddress
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

SKIP_PARTS = {".git", ".venv", "node_modules", "__pycache__", "dist", ".mypy_cache"}
TEXT_SUFFIXES = {".md", ".py", ".json", ".yaml", ".yml", ".toml", ".txt", ".j2", ".ts",
                 ".tsx", ".css", ".html", ".sh", ".lock", ""}

IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
LAN = re.compile(r"(?<![A-Za-z0-9_\-])[a-z0-9][a-z0-9-]*\.(?:lan|local)(?![A-Za-z0-9_\-])",
                 re.IGNORECASE)
HOME = re.compile(r"/home/[a-z_][a-z0-9_.-]*")
EMAIL = re.compile(r"(?<![A-Za-z0-9_.\-])[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")

#: Loopback, the unspecified range, RFC 1918 and RFC 5737 are the only addresses a
#: replica may carry. Anything else is somebody's machine.
ALLOWED_NETWORKS = [ipaddress.ip_network(net) for net in (
    "0.0.0.0/8",
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "192.0.2.0/24",
    "198.51.100.0/24",
    "203.0.113.0/24",
)]
ALLOWED_EXACT = {"0.0.0.0", "255.255.255.255"}
EXAMPLE_SUFFIXES = (".example", "example.com", "example.net", "example.org")

#: A hostname is a fact in the declaration and its fixtures; a link in prose is not.
FACT_FILES = ("surface.py", "snapshots/")


SELF = pathlib.Path(__file__).resolve()


def files():
    for path in ROOT.rglob("*"):
        if not path.is_file() or SKIP_PARTS & set(path.parts):
            continue
        if path.resolve() == SELF:
            continue  # this file's own patterns are the shapes it looks for
        if path.suffix not in TEXT_SUFFIXES:
            continue
        try:
            path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        yield path


def is_example(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in EXAMPLE_SUFFIXES)


def allowed_address(value: str) -> bool:
    if value in ALLOWED_EXACT:
        return True
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return True  # a version string, not an address
    return any(address in network for network in ALLOWED_NETWORKS)


class NoRealShape(unittest.TestCase):
    def test_no_public_address(self):
        offenders = []
        for path in files():
            for number, line in enumerate(path.read_text().splitlines(), 1):
                for match in IPV4.finditer(line):
                    if not allowed_address(match.group(0)):
                        offenders.append(f"{path.relative_to(ROOT)}:{number}: {match.group(0)}")
        self.assertEqual(offenders, [], "an address that could be somebody's:\n" +
                         "\n".join(offenders[:20]))

    def test_no_lan_name(self):
        offenders = []
        for path in files():
            for number, line in enumerate(path.read_text().splitlines(), 1):
                offenders.extend(
                    f"{path.relative_to(ROOT)}:{number}: {match.group(0)}"
                    for match in LAN.finditer(line)
                )
        self.assertEqual(offenders, [], "a name that resolves on a local network:\n" +
                         "\n".join(offenders[:20]))

    def test_no_home_directory(self):
        offenders = []
        for path in files():
            for number, line in enumerate(path.read_text().splitlines(), 1):
                offenders.extend(
                    f"{path.relative_to(ROOT)}:{number}: {match.group(0)}"
                    for match in HOME.finditer(line)
                )
        self.assertEqual(offenders, [], "a home directory with a username in it:\n" +
                         "\n".join(offenders[:20]))

    def test_every_declared_host_is_an_example(self):
        import surface

        declared = [*surface.TARGETS, *[route["host"] for route in surface.ROUTES]]
        self.assertTrue(declared)
        for host in declared:
            self.assertTrue(is_example(host), f"{host} is not an example name")

    def test_every_served_host_is_an_example(self):
        for path in (ROOT / "snapshots").glob("*.json"):
            snapshot = json.loads(path.read_text())
            for host in snapshot.get("served_hosts", []):
                self.assertTrue(is_example(host), f"{path.name} serves {host}")

    def test_fixtures_are_addresses_of_examples(self):
        for path in (ROOT / "snapshots").glob("*.json"):
            snapshot = json.loads(path.read_text())
            self.assertTrue(is_example(snapshot["target"]), path.name)


if __name__ == "__main__":
    unittest.main()
