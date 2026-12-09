"""Onboard a project into the fleet: render its declaration, scaffold its deploy, arm its skill.

    python3 onboard.py plan ~/work/darius/site-la-ade \
        --target dev.example.com --host proposal-site.dev.example.com

    python3 onboard.py check ~/work/darius/site-la-ade

`plan` writes only inside this repository and the project's two pointer files
(`fleet.toml`, the skill). It validates the declaration and prints the read-only
`--dry --diff` plan for the chosen target; it never applies anything, and nothing it
writes lets the project reach a host.

Why the split is where it is: the project declares what it knows — how it builds,
what it ships, how it starts — and the fleet declares where it goes. A manifest that
names a target, a hostname or a risk class is refused, so one value is never
declared twice. `onboard_manifest` holds the parsing and those refusals;
`onboard_render` holds the rendering; this file writes, validates and reports.

`check` reads the project and reports deploy artifacts it holds — a unit, a proxy
server block, a runbook section — because each of those is a copy that will drift
from the fleet's. It deletes nothing: the project repository is not this one's to
modify.
"""

from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys

import onboard_manifest
import onboard_render
import surface

REPO = pathlib.Path(__file__).resolve().parent

# Where a project skill is installed. `.agents/skills` is the directory both
# repositories already keep project skills in; the OpenCode fallback is for a
# project that does not have one yet.
SKILL_DIRS = (".agents/skills", ".opencode/skills")

# The interpreter and key the fleet's plans use on this target. A plan against
# `staging.example` fails from the Mac without the loopback tunnel; that is printed rather
# than treated as an error, because the declaration was already validated.
# The locked pyinfra, not whatever is on PATH: the plan must be the one the lock names.
PYINFRA = [
    "uv", "run", "pyinfra", "inventory.py", "--ssh-user", "operator",
    "--ssh-key", str(pathlib.Path.home() / ".ssh" / "id_ed25519"),
]

# What makes a README section a deploy runbook rather than a pointer: a step the
# fleet owns — a unit install, a proxy edit, a file copy onto a target.
FLEET_OWNED_STEPS = ("systemctl", "scp ", "rsync", "daemon-reload", "nginx",
                     "tar -czf", "/etc/systemd", "caddy")

# A target that may not carry a database of its own (D16) is declared in
# `surface.py`, not here — the rule names targets, and a target is named once.


class OnboardError(Exception):
    """The plan cannot be produced without guessing or writing over someone's file."""


def _write(path: pathlib.Path, text: str, *, force: bool) -> str:
    """Write a file once; report rather than overwrite a scaffold that exists."""
    if path.is_file():
        if path.read_text() == text:
            return "unchanged"
        if not force:
            raise OnboardError(
                f"{path} exists and differs; it is the operator's file now — "
                f"pass --force to replace it with the scaffold"
            )
        path.write_text(text)
        return "replaced"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return "wrote"


def _refuse_collisions(manifest: onboard_manifest.Manifest, target: str, host: str,
                       *, adopt: bool = False) -> None:
    """Everything that would make the declaration contradict itself, before writing."""
    if target not in surface.TARGETS:
        raise OnboardError(
            f"unknown target {target!r}; the declaration knows {sorted(surface.TARGETS)}"
        )
    declared_slug = (REPO / "declarations" / f"{manifest.slug}.py")
    if not adopt and manifest.slug in surface.DEPLOYMENTS and not declared_slug.is_file():
        raise OnboardError(
            f"deployment {manifest.slug!r} is already hand-written in surface.py; "
            f"rename the project's slug, retire the hand-written entry first, or pass "
            f"--adopt to move it onto a generated declaration (the two collide until "
            f"the hand-written one is deleted)"
        )
    others = [
        route["host"] for route in surface.ROUTES
        if route["host"] == host and route["deployment"] != manifest.slug
    ]
    if others:
        raise OnboardError(f"host {host!r} is already routed to another deployment")
    if manifest.database and target in surface.NO_NEW_DATABASE_TARGETS:
        raise OnboardError(
            f"{manifest.slug} declares a {manifest.database} database, and D16 keeps "
            f"anything with its own database off {target}; deploy it to "
            f"{surface.DATABASE_TARGET} instead"
        )


def _skill_dir(project: pathlib.Path) -> pathlib.Path:
    for relative in SKILL_DIRS:
        if (project / relative).is_dir():
            return project / relative
    return project / SKILL_DIRS[0]


def _validate() -> list[str]:
    """Validate in a fresh interpreter: the declaration changed on disk just now."""
    problems: list[str] = []
    for command in (
        [sys.executable, "surface.py", "--validate"],
        [sys.executable, "-m", "unittest", "tests.test_surface_declarations"],
    ):
        result = subprocess.run(command, cwd=REPO, capture_output=True, text=True)
        if result.returncode != 0:
            problems.append(f"{' '.join(command)} failed:\n{result.stderr.strip()}")
    return problems


def _plan(deploy_file: pathlib.Path, target: str) -> int | None:
    """Run the read-only plan; None when it could not run, which is not a failure."""
    command = [*PYINFRA, str(deploy_file), "--dry", "--diff", "--limit", target]
    result = subprocess.run(command, cwd=REPO, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"\nthe plan could not run on {target}; run it yourself:")
        print("  " + " ".join(command))
        if surface.is_local(target):
            name = surface.short_name(target)
            print(
                f"  {name} is reached through a loopback forward from this Mac:\n"
                f"  ssh -f -N -o ExitOnForwardFailure=yes -L 2222:127.0.0.1:22 {name}"
            )
        detail = (result.stderr or result.stdout).strip()
        if detail:
            print(f"  ({detail.splitlines()[-1]})")
        return None
    print(result.stdout)
    return result.returncode


def plan(project: pathlib.Path, target: str | None, host: str | None, *,
         force: bool, keep_scaffolds: bool = False, adopt: bool = False) -> int:
    project = project.expanduser().resolve()
    if not project.is_dir():
        raise OnboardError(f"no such project: {project}")
    manifest_path = project / onboard_manifest.MANIFEST_NAME
    skill_path = _skill_dir(project) / "fleet-deploy" / "SKILL.md"

    if not manifest_path.is_file():
        name = project.name
        starter = onboard_manifest.starter(name, name.replace("-", " ").title())
        _write(manifest_path, starter, force=False)
        print(f"wrote {manifest_path}")
        print(
            "\nFill it in — the one-line description, the build command, artifact "
            "members, and a [run] table if it starts a process — then run:\n"
            f"  python3 onboard.py plan {project} --target <target> --host <hostname>"
        )
        return 0

    manifest = onboard_manifest.read(manifest_path)
    if not target or not host:
        raise OnboardError(
            "--target and --host are required: the fleet declares where a project runs, "
            "and this command does not guess it"
        )
    _refuse_collisions(manifest, target, host, adopt=adopt)

    digest = onboard_manifest.digest(manifest_path)
    declaration_path = REPO / "declarations" / f"{manifest.slug}.py"
    deploy_path = REPO / "deploy" / f"{manifest.slug}.py"
    runbook_path = REPO / "docs" / "runbooks" / f"{manifest.slug}.md"

    rendered = onboard_render.declaration(manifest, target, host, digest)
    _write(declaration_path, rendered, force=True)
    print(f"declarations/{manifest.slug}.py")

    if keep_scaffolds:
        # Adopting a deployment that already has a hand-written deploy file and
        # runbook: the declaration and the skill are the point, and replacing a
        # 364-line deploy with a scaffold would be a regression dressed as a run.
        print(f"deploy/{manifest.slug}.py        kept (--keep-scaffolds)")
        print(f"docs/runbooks/{manifest.slug}.md  kept (--keep-scaffolds)")
    else:
        deploy_text = onboard_render.scaffold(manifest.shape, manifest, target, host)
        print(f"deploy/{manifest.slug}.py        {_write(deploy_path, deploy_text, force=force)}")
        runbook_text = onboard_render.runbook(manifest, target, host)
        print(f"docs/runbooks/{manifest.slug}.md  {_write(runbook_path, runbook_text, force=force)}")

    skill_text = onboard_render.skill(manifest, target, host)
    print(f"{skill_path}  {_write(skill_path, skill_text, force=force)}")

    problems = _validate()
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1
    print("surface.py --validate: valid")

    _plan(deploy_path, target)
    print(
        f"\nnext: apply with\n"
        f"  cd {REPO}\n"
        f"  FLEET_ARTIFACT={project} uv run python tasks.py run -- "
        f"uv run pyinfra inventory.py deploy/{manifest.slug}.py --limit {target} "
        f"--ssh-user operator --ssh-key ~/.ssh/id_ed25519\n"
        f"then deploy/caddy.py if the route is new. {target} is risk class "
        f"{surface.risk_of(target)}."
    )
    return 0


def check(project: pathlib.Path) -> int:
    """Report deploy artifacts the project holds, each with the fleet file that owns it."""
    project = project.expanduser().resolve()
    if not project.is_dir():
        raise OnboardError(f"no such project: {project}")
    slug = None
    manifest_path = project / onboard_manifest.MANIFEST_NAME
    if manifest_path.is_file():
        slug = onboard_manifest.read(manifest_path).slug
    owner = (
        f"docs/runbooks/{slug}.md" if slug
        else "docs/runbooks/<slug>.md — the slug comes from the project's fleet.toml"
    )

    findings: list[tuple[str, str, str]] = []
    for path in sorted(project.rglob("*")):
        if not path.is_file() or ".git" in path.parts or "node_modules" in path.parts:
            continue
        relative = path.relative_to(project)
        if path.suffix == ".service":
            findings.append(
                ("unit", str(relative), f"deploy/{slug or '<slug>'}.py renders the unit")
            )
            continue
        if path.suffix == ".conf":
            text = path.read_text(errors="ignore")
            if "server_name" in text or "proxy_pass" in text or "VirtualHost" in text:
                findings.append(
                    ("proxy block", str(relative),
                     "surface.ROUTES + caddyfile.py render the proxy")
                )
    # One readme, named once: on a case-insensitive filesystem `README.md` and
    # `readme.md` are the same file, and a second finding for it is noise.
    readme = next(
        (path for path in (project / name for name in ("README.md", "README",
                                                       "readme.md"))
         if path.is_file()),
        None,
    )
    # A section is a finding when it carries deploy *steps* the fleet owns, not when
    # it merely has the heading: the pointer a project should keep is a heading and a
    # link, and reporting that would train a reader to ignore the check.
    if readme is not None:
        lines = readme.read_text(errors="ignore").splitlines()
        heading = next(
            (index for index, line in enumerate(lines)
             if line.startswith("##") and "deploy" in line.lower()),
            None,
        )
        if heading is not None:
            section = []
            for line in lines[heading + 1:]:
                if line.startswith("## "):
                    break
                section.append(line)
            owned = [
                line.strip() for line in section
                if any(verb in line for verb in FLEET_OWNED_STEPS)
            ]
            if owned:
                findings.append(
                    (
                        "deploy steps",
                        f"{readme.name} ({lines[heading].strip('# ')}): {owned[0]}",
                        owner,
                    )
                )

    if not findings:
        print(f"{project}: no deploy artifacts — the project holds a pointer, not a copy")
        return 0
    for kind, where, replacement in findings:
        print(f"copy: {kind:14} {where}")
        print(f"      owned by the fleet: {replacement}")
    print(f"\n{len(findings)} copy/copies will drift; remove them and keep one line "
          f"pointing at {owner}")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    plan_cmd = commands.add_parser("plan", help="render the declaration, scaffolds and skill")
    plan_cmd.add_argument("project", type=pathlib.Path)
    plan_cmd.add_argument("--target")
    plan_cmd.add_argument("--host")
    plan_cmd.add_argument("--force", action="store_true",
                          help="replace scaffolds that already exist")
    plan_cmd.add_argument("--adopt", action="store_true",
                          help="move a hand-written deployment onto a generated "
                               "declaration; the two collide until the hand-written "
                               "entries are deleted")
    plan_cmd.add_argument("--keep-scaffolds", action="store_true",
                          help="render the declaration and skill only; write no deploy "
                               "file or runbook (an existing deployment keeps its own)")

    check_cmd = commands.add_parser("check", help="report copies of fleet-owned files")
    check_cmd.add_argument("project", type=pathlib.Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            return plan(args.project, args.target, args.host, force=args.force,
                        keep_scaffolds=args.keep_scaffolds, adopt=args.adopt)
        return check(args.project)
    except (OnboardError, onboard_manifest.ManifestError, onboard_render.RenderError) as error:
        print(f"onboard: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())