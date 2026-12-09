#!/usr/bin/env python3
"""fleet-security: the weekly vulnerability watch.

Installed on every target as `/usr/local/bin/fleet-security` and driven by
`fleet-security.service` on a weekly `fleet-security.timer`. Everything
target-specific is in `/etc/fleet-security/scope.json`, rendered from
`surface.py` by `deploy/security.py`; this script holds no host name, no path and
no secret.

Three behaviours matter more than the rest:

  * **It changes nothing.** It reads package state, queries advisory feeds and
    writes one status document. The fix path for host packages is
    `unattended-upgrades`; for a declared stack it is a reviewed change.
  * **A run that did not complete records no success.** `status.json` keeps its
    previous `last_success` and gains `result: "failed"`, so the observation
    reports the target instead of the timer's existence being taken as evidence.
  * **It never claims more than it checked.** Container images are reported as
    `not watched`; an advisory range it cannot evaluate is `needs review` beside
    the declared version, never "not affected".

Usage:
    fleet-security run                # the weekly run
    fleet-security run --scheduled    # the timer's run; records timer health
    fleet-security run --dry-run      # print the plan, read nothing, POST nothing
    fleet-security status             # print the last record
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

CONFIG_DIR = pathlib.Path("/etc/fleet-security")
SCOPE_FILE = CONFIG_DIR / "scope.json"
STATE_DIR = pathlib.Path("/var/lib/fleet-security")
STATUS_FILE = STATE_DIR / "status.json"

# The push token lives beside the monitor pusher's, because it is the same kind of
# secret for the same prober. Placed by hand, mode 0400, owned by root.
PUSH_ENV = pathlib.Path("/etc/fleet-monitor/push.env")
TOKEN_KEY = "FLEET_PUSH_TOKEN"

GHSA_URL = "https://api.github.com/repos/{repo}/security-advisories?state=published&per_page=100"
NVD_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"

# The packages a kernel's CVEs are attached to. debsecan never names
# `linux-image-*`: it attributes the kernel's finding to the headers and kbuild
# sources built from it, so a header set pinned to an older kernel repeats that
# kernel's whole list. They are build inputs — nothing in them executes — and they
# are excluded from `actionable` while staying in the record.
KERNEL_BUILD_PREFIXES = ("linux-headers-", "linux-kbuild-")

# The one package that carries the running kernel's own signal. It is deliberately
# not a build prefix: an installed `linux-libc-dev` below a fixed version is the
# fleet's "the kernel we run is behind a fix", and that pages.
KERNEL_SIGNAL_PACKAGE = "linux-libc-dev"

HTTP_TIMEOUT = 30
# NVD allows 5 requests per 30 seconds without a key; one query per watched entry
# must be spaced or the second one is answered 403.
NVD_SPACING_SECONDS = 7

UU_LOG = pathlib.Path("/var/log/unattended-upgrades/unattended-upgrades.log")
UU_STAMP = pathlib.Path("/var/lib/apt/periodic/upgrade-stamp")
REBOOT_PKGS = pathlib.Path("/var/run/reboot-required.pkgs")

SEVERITIES = {"critical", "high", "medium", "low"}
URGENCIES = ("high", "medium", "low", "unimportant", "end-of-life", "not yet assigned")


class SourceError(RuntimeError):
    """A feed the scope asked for could not be read this run."""


# ------------------------------------------------------------------ primitives


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fail(message: str) -> "SystemExit":
    raise SystemExit(f"fleet-security: {message}")


def load_scope(path: pathlib.Path = SCOPE_FILE) -> dict:
    try:
        document = json.loads(path.read_text())
    except FileNotFoundError:
        raise fail(f"{path} is missing; deploy it from deploy/security.py") from None
    except json.JSONDecodeError as error:
        raise fail(f"{path} is not valid JSON: {error}") from None
    if not isinstance(document, dict) or "target" not in document:
        raise fail(f"{path} does not carry a target")
    if not isinstance(document.get("watch"), list):
        raise fail(f"{path} does not carry a watch list")
    return document


def read_status(path: pathlib.Path = STATUS_FILE) -> dict:
    try:
        document = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    return document if isinstance(document, dict) else {}


def write_status(patch: dict, path: pathlib.Path = STATUS_FILE) -> dict:
    """Merge into the record, so a failed run keeps the last success."""
    document = {**read_status(path), **patch}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)
    return document


def write_scheduled(patch: dict, path: pathlib.Path = STATUS_FILE) -> dict:
    """Merge into the `scheduled` sub-object, which a top-level merge replaces."""
    current = read_status(path).get("scheduled") or {}
    return write_status({"scheduled": {**current, **patch}}, path)


def read_codename(release_file: pathlib.Path = pathlib.Path("/etc/os-release")) -> str | None:
    try:
        text = release_file.read_text()
    except OSError:
        return None
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "VERSION_CODENAME":
            return value.strip().strip('"') or None
    return None


# ------------------------------------------------------------- version handling


def semver_key(version: str) -> tuple:
    """A comparable key for the version strings advisories carry.

    Numeric components compare as integers and trailing zeros are dropped, so
    `2.0` and `2.0.0` are the same version — which is what an advisory range
    means. A pre-release suffix (`-rc1`) sorts before the release.
    """
    text = str(version).strip().lstrip("v")
    text = text.split("+", 1)[0]
    main, _, suffix = text.partition("-")
    chunks = [chunk for chunk in re.split(r"[._]", main) if chunk]
    if chunks and all(chunk.isdigit() for chunk in chunks):
        numbers = [int(chunk) for chunk in chunks]
        while len(numbers) > 1 and numbers[-1] == 0:
            numbers.pop()
        base = (0, tuple(numbers))
    else:
        base = (1, tuple(chunks))
    return base, (0, suffix) if suffix else (1, "")


def version_compare(left: str, right: str) -> int:
    a, b = semver_key(left), semver_key(right)
    return (a > b) - (a < b)


CLAUSE = re.compile(r"^(<=|>=|==|<|>|=)\s*(v?\d[0-9A-Za-z.+~\-]*)$")


def version_in_range(version: str, spec: str) -> bool | None:
    """True/False when every clause parses; None when the range is not understood."""
    if not isinstance(spec, str) or not spec.strip():
        return None
    result = True
    for clause in spec.split(","):
        match = CLAUSE.match(clause.strip())
        if match is None:
            return None
        operator, bound = match.groups()
        comparison = version_compare(version, bound)
        if operator in ("<", "<="):
            if comparison > 0 or (comparison == 0 and operator == "<"):
                result = False
        elif operator in (">", ">="):
            if comparison < 0 or (comparison == 0 and operator == ">"):
                result = False
        elif comparison != 0:  # "=" and "=="
            result = False
    return result


def advisory_applies(advisory: dict, version: str) -> bool | None:
    """None means the advisory carries a range this runner cannot evaluate."""
    affected = advisory.get("vulnerable_version_range")
    return version_in_range(version, affected)


# ------------------------------------------------------------------ host checks


DEBSECAN_LINE = re.compile(r"^(?P<id>\S+) (?P<package>\S+)(?: \((?P<notes>[^)]*)\))?\s*$")


def parse_debsecan(output: str) -> list[dict]:
    """`debsecan --suite <codename> --format summary`, one finding per line.

    Summary format is `<bug> <package>` with `(notes)` when there are notes:
    `fixed`, `remotely exploitable`, `<urgency> urgency`, `obsolete`
    (verified in debsecan 0.4.20.1's SummaryFormatter).
    """
    findings = []
    for line in output.splitlines():
        match = DEBSECAN_LINE.match(line.strip())
        if match is None or not line.strip():
            continue
        notes = [note.strip() for note in (match.group("notes") or "").split(",") if note.strip()]
        urgency = next((note.split(" ")[0] for note in notes if note.endswith("urgency")), None)
        findings.append(
            {
                "kind": "package",
                "source": "debsecan",
                "id": match.group("id"),
                "package": match.group("package"),
                "fixed": "fixed" in notes,
                "remote": "remotely exploitable" in notes,
                "obsolete": "obsolete" in notes,
                "urgency": urgency if urgency in URGENCIES else None,
            }
        )
    return findings


APT_LINE = re.compile(r"^(?P<package>[^/\s]+)/(?P<suite>\S+)\s+(?P<version>\S+)")


def parse_security_upgrades(output: str) -> list[dict]:
    """Pending upgrades coming from a security archive.

    Debian 13 renders the archive, so the suite reads `stable-security`; an
    explicit `trixie-security` is matched too. Anything else is a normal update.
    """
    upgrades = []
    for line in output.splitlines():
        match = APT_LINE.match(line.strip())
        if match is None:
            continue
        if "security" not in match.group("suite"):
            continue
        upgrades.append(
            {
                "package": match.group("package"),
                "suite": match.group("suite"),
                "version": match.group("version"),
            }
        )
    return upgrades


def parse_needrestart(returncode: int) -> str:
    """needrestart -p is a Nagios plugin: 0 ok, 1 warning, 2 critical."""
    if returncode == 0:
        return "ok"
    if returncode == 1:
        return "warning"
    if returncode == 2:
        return "critical"
    return "unknown"


def unattended_upgrades_state(text: str, stamp_age_days: float | None) -> dict:
    """The update service's own record: errors, kept-back packages, last attempt."""
    errors = [line for line in text.splitlines() if "ERROR" in line]
    kept_back = [line for line in text.splitlines() if "kept back" in line.lower()]
    return {
        "errors": errors[-5:],
        "kept_back": kept_back[-5:],
        "stamp_age_days": stamp_age_days,
    }


def _run(command: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, capture_output=True, text=True, timeout=timeout,
        env={"LC_ALL": "C", "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"},
    )


def _absent(command: list[str]) -> bool:
    try:
        return _run(["sh", "-c", f"command -v {command[0]}"]).returncode != 0
    except OSError:
        return True


def is_kernel_build(finding: dict) -> bool:
    """Whether a package finding names a kernel build input rather than running code."""
    return str(finding.get("package") or "").startswith(KERNEL_BUILD_PREFIXES)


def _installed(package: str) -> bool:
    """Whether dpkg reports a package as installed; a missing database reads as no."""
    try:
        result = _run(["dpkg-query", "-W", "-f=${Status}", package])
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and "install ok installed" in result.stdout


def host_checks(scope: dict) -> dict:
    """Packages, pending security upgrades and the update path's health."""
    findings: list[dict] = []
    sources: dict[str, str] = {}
    codename = read_codename()

    if codename is None or _absent(["debsecan"]):
        sources["debsecan"] = "absent"
        findings.append(
            {
                "kind": "source",
                "source": "debsecan",
                "detail": "debsecan or the release codename is missing; installed "
                          "packages were not checked",
            }
        )
    else:
        command = ["debsecan", "--suite", codename, "--format", "summary"]
        if scope.get("debsecan_source"):
            command += ["--source", scope["debsecan_source"]]
        try:
            result = _run(command)
            if result.returncode != 0:
                raise SourceError(result.stderr.strip()[:300] or f"exit {result.returncode}")
            findings.extend(parse_debsecan(result.stdout))
            sources["debsecan"] = "ok"
            # debsecan attributes a kernel's CVEs to its headers and to
            # `linux-libc-dev`. A target without that package reports no kernel
            # finding at all, which reads exactly like a kernel with nothing
            # against it; say so instead.
            if _installed(KERNEL_SIGNAL_PACKAGE):
                sources["kernel"] = "ok"
            else:
                sources["kernel"] = "absent"
                findings.append(
                    {
                        "kind": "source",
                        "source": "kernel",
                        "detail": f"{KERNEL_SIGNAL_PACKAGE} is not installed, so no kernel "
                                  "vulnerability is attributed to this target and the "
                                  "running kernel was not checked",
                    }
                )
        except (OSError, subprocess.SubprocessError, SourceError) as error:
            sources["debsecan"] = "failed"
            raise SourceError(f"debsecan: {error}") from None

    try:
        pending = parse_security_upgrades(_run(["apt", "list", "--upgradable"]).stdout)
        sources["apt"] = "ok"
    except (OSError, subprocess.SubprocessError) as error:
        pending = []
        sources["apt"] = "failed"
        raise SourceError(f"apt: {error}") from None

    text = ""
    try:
        text = UU_LOG.read_text(errors="replace")
    except OSError:
        pass
    stamp_age = None
    try:
        age = time.time() - UU_STAMP.stat().st_mtime
        stamp_age = round(age / 86400, 2)
    except OSError:
        pass
    update_service = unattended_upgrades_state(text, stamp_age)
    sources["unattended_upgrades"] = "ok" if text else "absent"

    needrestart = "absent"
    if not _absent(["needrestart"]):
        try:
            needrestart = parse_needrestart(_run(["needrestart", "-p"]).returncode)
        except (OSError, subprocess.SubprocessError):
            needrestart = "unknown"
    sources["needrestart"] = needrestart

    reboot_packages: list[str] = []
    try:
        reboot_packages = [
            line.strip() for line in REBOOT_PKGS.read_text().splitlines() if line.strip()
        ]
    except OSError:
        pass

    return {
        "findings": findings,
        "pending_security": pending,
        "update_service": update_service,
        "needrestart": needrestart,
        "reboot_packages": reboot_packages,
        "codename": codename,
        "sources": sources,
    }


# ------------------------------------------------------------------- app checks


def _get(url: str, headers: dict[str, str], timeout: int = HTTP_TIMEOUT) -> str:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        raise SourceError(f"HTTP {error.code} from {urllib.parse.urlsplit(url).netloc}") from None
    except (urllib.error.URLError, OSError) as error:
        raise SourceError(f"{error} from {urllib.parse.urlsplit(url).netloc}") from None


def fetch_ghsa(repo: str, token: str | None = None) -> list[dict]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "fleet-security/1"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = json.loads(_get(GHSA_URL.format(repo=repo), headers))
    if not isinstance(payload, list):
        raise SourceError("the advisory feed did not return a list")
    return [entry for entry in payload if isinstance(entry, dict)]


def fetch_nvd(keyword: str) -> list[dict]:
    query = urllib.parse.urlencode({"keywordSearch": keyword, "resultsPerPage": 5})
    payload = json.loads(_get(f"{NVD_URL}?{query}", {"User-Agent": "fleet-security/1"}))
    found = []
    for wrapper in payload.get("vulnerabilities", []):
        cve = (wrapper or {}).get("cve") or {}
        if cve.get("id"):
            found.append({"id": cve["id"], "status": cve.get("vulnStatus")})
    return found


def docker_tag(entry: dict) -> str | None:
    """The tag the declared image is running under, when docker can tell us."""
    verify = entry.get("verify") or {}
    if verify.get("kind") != "docker":
        return None
    try:
        result = _run(
            ["docker", "image", "inspect", "--format", "{{json .RepoTags}}", verify["image"]]
        )
        if result.returncode != 0:
            return None
        tags = json.loads(result.stdout.strip() or "[]")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None
    for tag in tags or []:
        if tag.endswith(f":{entry.get('version')}"):
            return entry.get("version")
    return tags[0].rsplit(":", 1)[-1] if tags else None


def app_checks(scope: dict, token: str | None) -> dict:
    """Advisories for the entries the declaration watches."""
    findings: list[dict] = []
    sources: dict[str, str] = {}
    for index, entry in enumerate(scope.get("watch") or []):
        name = entry.get("name") or "unnamed"
        feed = entry.get("feed")
        version = entry.get("version")
        if feed == "none":
            sources[name] = "none"
            continue
        if feed == "repo":
            advisories = fetch_ghsa(entry["repo"], token)
            sources[name] = "repo"
        elif feed == "osv":
            # One code path with the repository feed would be wrong: OSV needs
            # package+ecosystem and is queried per version. Left explicit so the
            # gap is visible rather than silently returning nothing.
            advisories = []
            sources[name] = "osv-not-implemented"
        else:
            sources[name] = "unknown-feed"
            continue

        for advisory in advisories:
            if advisory.get("withdrawn_at") or advisory.get("state") == "withdrawn":
                continue
            verdict = advisory_applies(advisory, version) if version else None
            findings.append(
                {
                    "kind": "advisory",
                    "source": "ghsa",
                    "subject": name,
                    "id": advisory.get("ghsa_id") or advisory.get("cve_id"),
                    "severity": (advisory.get("severity") or "").lower() or None,
                    "range": advisory.get("vulnerable_version_range"),
                    "declared": version,
                    "applies": verdict,
                }
            )

        running = docker_tag(entry)
        if running is not None and version and running != version:
            findings.append(
                {
                    "kind": "version-mismatch",
                    "source": "verify",
                    "subject": name,
                    "detail": f"declared {version}, running {running}",
                }
            )
        elif running is None and entry.get("verify"):
            findings.append(
                {
                    "kind": "verify-unavailable",
                    "source": "verify",
                    "subject": name,
                    "detail": "the declared image could not be inspected",
                }
            )

        if entry.get("nvd"):
            if index:
                time.sleep(NVD_SPACING_SECONDS)
            try:
                for cve in fetch_nvd(entry["nvd"]):
                    findings.append(
                        {
                            "kind": "advisory",
                            "source": "nvd",
                            "subject": name,
                            "id": cve["id"],
                            "severity": None,
                            "declared": version,
                            "applies": None,
                        }
                    )
                sources[f"{name}:nvd"] = "ok"
            except SourceError as error:
                sources[f"{name}:nvd"] = "failed"
                raise SourceError(f"nvd for {name}: {error}") from None
    return {"findings": findings, "sources": sources}


# ------------------------------------------------------------------------ push


def load_token(path: pathlib.Path = PUSH_ENV) -> str:
    try:
        text = path.read_text()
    except FileNotFoundError:
        raise fail(f"{path} is missing; place the push token by hand, mode 0400 owned by root") from None
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        if value:
            values[key.strip()] = value.strip()
    if not values.get(TOKEN_KEY):
        raise fail(f"{path} does not define {TOKEN_KEY}")
    return values[TOKEN_KEY]


def failed_reason(message: str) -> str:
    """The run's error as it travels, marked as a failure."""
    return f"failed: {message}"


def digest_reason(counts: dict) -> str:
    """`""` for a clean week, else the marked digest the channel carries.

    `report:` leads, because this is a target answering with work to do. The
    prober reports one state for every `success=false`, and without the marker
    the relay announces 51 findings as a target that stopped answering
    (measured 2026-12-02).
    """
    if not counts.get("actionable"):
        return ""
    applied = counts["fixed"] - counts["build_inputs"]
    return (f"report: {applied} fixed vulnerabilities not applied, "
            f"{counts['applies']} advisories covering the declared version, "
            f"{counts['version_mismatch']} version mismatches")


def post_result(url: str, token: str, success: bool, reason: str) -> None:
    query = {"success": "true" if success else "false", "error": reason[:200]}
    separator = "&" if "?" in url else "?"
    request = urllib.request.Request(
        f"{url}{separator}{urllib.parse.urlencode(query)}",
        headers={"Authorization": f"Bearer {token}", "User-Agent": "fleet-security/1"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            if response.status >= 300:
                raise SourceError(f"the prober answered {response.status}")
    except (urllib.error.HTTPError, urllib.error.URLError, OSError) as error:
        raise SourceError(f"push failed: {error}") from None


# ------------------------------------------------------------------------- run


def summarise(findings: list[dict], host: dict) -> dict:
    fixed = sum(1 for f in findings if f["kind"] == "package" and f.get("fixed"))
    unfixed = sum(1 for f in findings if f["kind"] == "package" and not f.get("fixed"))
    advisories = sum(1 for f in findings if f["kind"] == "advisory")
    needs_review = sum(1 for f in findings if f["kind"] == "advisory" and f.get("applies") is None)
    applies = sum(1 for f in findings if f["kind"] == "advisory" and f.get("applies") is True)
    mismatches = sum(1 for f in findings if f["kind"] == "version-mismatch")
    # Kernel build inputs: reported, never actionable. debsecan attributes a kernel's
    # CVEs to the header and kbuild packages that were built from it, so a header set
    # pinned to an older kernel repeats that kernel's whole list as "fixed" — 10,992
    # findings from six packages on vault.example, 2026-12-01 — for a kernel that is
    # neither running nor the newest. No header executes; `linux-libc-dev` does not
    # match these prefixes and stays the running kernel's signal.
    build_inputs = sum(
        1 for f in findings
        if f["kind"] == "package" and f.get("fixed") and is_kernel_build(f)
    )
    return {
        "fixed": fixed,
        "unfixed": unfixed,
        "advisories": advisories,
        "applies": applies,
        "needs_review": needs_review,
        "version_mismatch": mismatches,
        "pending_security": len(host["pending_security"]),
        "build_inputs": build_inputs,
        # What a person would act on today: a fix that is not applied to something
        # that runs, an advisory that covers the declared version, or a declaration
        # that no longer matches the artefact. Unfixed and needs-review stay in the
        # status; they are not a page.
        "actionable": fixed - build_inputs + applies + mismatches,
    }


def cmd_run(scope: dict, *, scheduled: bool, dry_run: bool) -> int:
    target = scope["target"]
    if dry_run:
        codename = read_codename() or "unknown"
        print(f"target: {target}")
        print(f"codename: {codename}")
        print("host: debsecan --suite <codename> --format summary; apt list --upgradable; "
              "unattended-upgrades log; needrestart -p; reboot-required.pkgs")
        for entry in scope.get("watch") or []:
            print(f"watch: {entry.get('name')} feed={entry.get('feed')} "
                  f"version={entry.get('version')}")
        print("images: not watched")
        print(f"push: {'would POST' if scope.get('security_url') else 'no url in scope'}")
        return 0

    attempt = now()
    write_status({"target": target, "last_attempt": attempt, "result": "running"})
    if scheduled:
        write_scheduled({"last_attempt": attempt, "last_result": "running"})
    try:
        token = load_token()
        host = host_checks(scope)
        # The advisory fetch is unauthenticated on purpose. `load_token()` is the
        # *prober's* token, and sending it to api.github.com is what broke this:
        # GitHub answers 401 to a bearer it does not know, so every `repo` entry
        # became a failed source and the run failed on `dev` (2026-11-13, task
        # 5.2). `staging` watched nothing, so it never made the call — a canary
        # that passes on the empty case is not a pass. The design measured the
        # unauthenticated allowance at 60 requests/hour against six a week.
        apps = app_checks(scope, None)
        findings = host["findings"] + apps["findings"]
        counts = summarise(findings, host)
        document = {
            "target": target,
            "last_attempt": attempt,
            "last_success": now(),
            "result": "ok",
            "error": None,
            "codename": host["codename"],
            "sources": {**host["sources"], **apps["sources"]},
            "counts": counts,
            "update_service": host["update_service"],
            "needrestart": host["needrestart"],
            "reboot_packages": host["reboot_packages"],
            "findings": findings,
            "images": "not watched",
        }
        write_status(document)
        if scheduled:
            write_scheduled({"last_result": "ok", "last_pass": document["last_success"]})
    except (SourceError, SystemExit) as error:
        message = str(error)[:500]
        write_status({"result": "failed", "error": message})
        if scheduled:
            write_scheduled({"last_result": "failed", "error": message})
        print(f"fleet-security: {message}", file=sys.stderr)
        if scope.get("security_url"):
            try:
                post_result(scope["security_url"], load_token(), False,
                            failed_reason(message))
            except (SourceError, SystemExit):
                pass
        return 1

    if scope.get("security_url"):
        # The heartbeat carries the findings that need action, so the existing
        # alert channel is the digest: no second sender, no second secret. A
        # clean week is success=true; an actionable one is success=false with the
        # counts, and recovery stays silent (send-on-resolved: false).
        actionable = counts["actionable"]
        try:
            post_result(
                scope["security_url"],
                token,
                actionable == 0,
                digest_reason(counts),
            )
        except SourceError as error:
            write_status({"result": "failed", "error": f"heartbeat: {error}"})
            print(f"fleet-security: {error}", file=sys.stderr)
            return 1
    print(
        f"fleet-security: {target} ok — fixed {counts['fixed']} "
        f"({counts['build_inputs']} kernel build inputs), unfixed {counts['unfixed']}, "
        f"advisories {counts['advisories']} ({counts['applies']} apply), "
        f"needs review {counts['needs_review']}, "
        f"pending security {counts['pending_security']}"
    )
    return 0


def cmd_status() -> int:
    document = read_status()
    if not document:
        print("no security record")
        return 0
    print(json.dumps(document, indent=2, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fleet-security")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the watch")
    run.add_argument("--scheduled", action="store_true", help="the timer's run")
    run.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    sub.add_parser("status", help="print the last record")
    arguments = parser.parse_args(argv)

    if arguments.command == "status":
        return cmd_status()
    return cmd_run(load_scope(), scheduled=arguments.scheduled, dry_run=arguments.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
