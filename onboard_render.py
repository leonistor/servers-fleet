"""Render a project's generated declaration and the file scaffolds that go with it.

Pure where it can be: the declaration is a function of the manifest and the two
arguments the operator supplies, so the same manifest twice is byte-identical and a
diff is a review rather than a surprise. Reading the templates from disk is the one
impurity, and it is a read of this repository's own files.

Two contracts, deliberately different:

- **The declaration is derived.** It is rendered whole every time; a hand edit is
  overwritten, and the header says so.
- **The deploy file and the runbook are scaffolds.** They are written once and are
  the operator's from then on, because they carry the specifics a manifest
  deliberately does not know — which runtime to pin, which secrets to place.

Templates use `@@key@@` placeholders rather than jinja: these files are Python and
shell, and `{{` appears in them legitimately (an f-string's escaped brace, a
heredoc's variable), so a templating language that claims braces would corrupt
what it renders.
"""

from __future__ import annotations

import json
import pathlib
import re

import onboard_manifest
import surface

TEMPLATES = pathlib.Path(__file__).resolve().parent / "onboard" / "templates"

# A static site's document root is a fleet convention, not a project fact: the
# manifest names the artifact, the fleet decides where a static tree is served from.
STATIC_ROOT = "/var/web/{slug}"

PLACEHOLDER = re.compile(r"@@([a-z_]+)@@")


class RenderError(Exception):
    """A template and the values it is given do not agree."""


def render(text: str, values: dict) -> str:
    """Substitute `@@key@@`, refusing both a missing value and a stranded placeholder."""
    missing = sorted({key for key in PLACEHOLDER.findall(text) if key not in values})
    if missing:
        raise RenderError(f"no value for {missing}")
    rendered = PLACEHOLDER.sub(lambda match: str(values[match.group(1)]), text)
    leftover = PLACEHOLDER.findall(rendered)
    if leftover:
        raise RenderError(f"unsubstituted placeholders: {sorted(set(leftover))}")
    return rendered


def _q(value: str) -> str:
    """A Python string literal in the repository's double-quote style."""
    return json.dumps(value, ensure_ascii=False)


def _lines(items: list[str], indent: int, quote: bool = True) -> str:
    pad = " " * indent
    body = "\n".join(f"{pad}{_q(item)}," if quote else f"{pad}{item}," for item in items)
    return body


def project_facts(manifest: onboard_manifest.Manifest, target: str, host: str) -> dict:
    """What the deploy file reads at apply time, as it will be written into PROJECTS."""
    facts = {
        "name": manifest.name,
        "shape": manifest.shape,
        "target": target,
        "host": host,
        "build_command": manifest.build_command,
        "artifact_members": list(manifest.members),
        "persists_state": manifest.persists_state,
        "data_paths": list(manifest.data_paths_all),
        "verify": {"path": manifest.verify_path, "status": manifest.verify_status},
    }
    if manifest.shape == "process":
        facts["port"] = manifest.port
        facts["run_command"] = manifest.run_command
        if manifest.install:
            facts["install"] = manifest.install
        facts["env"] = list(manifest.env)
    if manifest.runtime:
        facts["runtime"] = dict(manifest.runtime)
    return facts


def declaration(manifest: onboard_manifest.Manifest, target: str, host: str,
                digest: str) -> str:
    """The text of `declarations/<slug>.py`.

    The manifest's one-line description is the deployment's `purpose` and appears
    once: it is what the console shows, not a second `note` beside it.
    """
    slug = manifest.slug
    facts = project_facts(manifest, target, host)
    process = manifest.shape == "process"
    upstream = (
        {"kind": "port", "value": manifest.port}
        if process
        else {"kind": "file", "value": STATIC_ROOT.format(slug=slug)}
    )
    paths = list(manifest.data_paths_all)

    out = [
        f'"""Generated from {slug}\'s fleet.toml; do not edit by hand.',
        "",
        f"Target: {target}",
        f"Host: {host}",
        f"Manifest digest: sha256:{digest}",
        "",
        "Re-render with `python3 onboard.py plan <project> --target "
        f"{target} --host {host}`.",
        '"""',
        "",
        "ROUTES = [",
        "    {",
        f'        "host": {_q(host)},',
        f'        "target": {_q(target)},',
        f'        "deployment": {_q(slug)},',
        f'        "upstream": {{"kind": {_q(upstream["kind"])}, '
        f'"value": {upstream["value"]!r}}},',
        "    },",
        "]",
        "",
        "DEPLOYMENTS = {",
        f"    {_q(slug)}: {{",
        f'        "target": {_q(target)},',
        f'        "shape": {_q(manifest.shape)},',
        '        "exposure": "public",',
        f'        "supervision": {_q("systemd" if process else "n/a")},',
    ]
    if process:
        out.append(f'        "unit": {_q(f"{slug}-site.service")},')
    out.append(f'        "purpose": {_q(manifest.description)},')
    out += [
        "    },",
        "}",
        "",
        "DATA = {",
        f"    {_q(slug)}: {{",
        f'        "persists_state": {manifest.persists_state!r},',
    ]
    if paths:
        out.append('        "paths": [')
        out.append(_lines(paths, 12))
        out.append("        ],")
    else:
        out.append('        "paths": [],')
    if manifest.data_note:
        out.append(f'        "note": {_q(manifest.data_note)},')
    out += ["    },", "}", ""]

    if paths:
        out += [
            "BACKUP = {",
            f"    {_q(slug)}: {{",
            '        "captures": [',
        ]
        for path in paths:
            out.append(f'            {{"path": {_q(path)}, "kind": "files"}},')
        out += ["        ],", "    },", "}", ""]

    out += [
        "DISPOSITIONS = {",
        f"    {_q(slug)}: {{\"decision\": \"keep\"}},",
        "}",
        "",
        "PROJECTS = {",
        f"    {_q(slug)}: {{",
    ]
    for key, value in facts.items():
        if isinstance(value, dict):
            out.append(f'        {_q(key)}: {{')
            for inner_key, inner_value in value.items():
                shown = _q(inner_value) if isinstance(inner_value, str) else repr(inner_value)
                out.append(f"            {_q(inner_key)}: {shown},")
            out.append("        },")
        elif isinstance(value, list):
            out.append(f'        {_q(key)}: [')
            out.append(_lines(list(map(str, value)), 12))
            out.append("        ],")
        elif isinstance(value, bool):
            out.append(f'        {_q(key)}: {value!r},')
        elif isinstance(value, int):
            out.append(f'        {_q(key)}: {value!r},')
        else:
            out.append(f'        {_q(key)}: {_q(str(value))},')
    out += [
        f'        "manifest_digest": {_q("sha256:" + digest)},',
        "    },",
        "}",
        "",
    ]
    return "\n".join(out)


def values_for(manifest: onboard_manifest.Manifest, target: str, host: str) -> dict:
    """Every placeholder the scaffolds may use, in one dict."""
    slug = manifest.slug
    release_root = manifest.release_root or ""
    data_paths = ", ".join(manifest.data_paths_all) or "nothing declared"
    if manifest.persists_state and release_root:
        persists = (
            f"it persists state: the release tree at `{release_root}` is captured as "
            f"`files`, because the build is not reproducible from the target"
        )
    else:
        persists = "nothing on the target is state; a rebuild reproduces it"
    return {
        "slug": slug,
        "name": manifest.name,
        "target": target,
        "host": host,
        "port": manifest.port or 0,
        "run_command": manifest.run_command or "",
        "build_command": manifest.build_command,
        "artifact_name": manifest.artifact.name,
        "unit_name": f"{slug}-site.service",
        "verify_path": manifest.verify_path,
        "verify_status": manifest.verify_status,
        "release_root": release_root,
        "data_paths": data_paths,
        "persists_sentence": persists,
        "static_root": STATIC_ROOT.format(slug=slug),
        "risk": surface.risk_of(target),
    }


def scaffold(shape: str, manifest: onboard_manifest.Manifest, target: str, host: str) -> str:
    """The deploy file a project is scaffolded with, replaced only by an explicit force."""
    path = TEMPLATES / f"{shape}.deploy.py"
    if not path.is_file():
        raise RenderError(f"no scaffold for shape {shape!r} at {path}")
    return render(path.read_text(), values_for(manifest, target, host))


def runbook(manifest: onboard_manifest.Manifest, target: str, host: str) -> str:
    """The runbook skeleton for the project's shape: the steps differ, the order does not."""
    path = TEMPLATES / f"runbook.{manifest.shape}.md"
    if not path.is_file():
        raise RenderError(f"no runbook skeleton for shape {manifest.shape!r} at {path}")
    return render(path.read_text(), values_for(manifest, target, host))


def skill(manifest: onboard_manifest.Manifest, target: str, host: str) -> str:
    """The project-side skill: a pointer to the fleet, never a copy of it."""
    text = (TEMPLATES / "fleet-deploy.SKILL.md").read_text()
    return render(text, values_for(manifest, target, host))