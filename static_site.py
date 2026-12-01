"""Where a static deployment's built site installs, and whether it is there.

Pure by design, like `caddyfile.py` and `backup_scope.py`: this module reads the
declaration and the local filesystem, and returns a path or raises. The deploy file
is the thin part that acts on the answer.

The document root is not a constant in the deploy file. It is the `file` upstream
of the route that names the deployment — the same value `caddyfile.render()` turns
into `root *`. Two copies of that path is how a deploy writes one place while the
proxy serves another, and the result is a 404 with no error in either log.

The artifact is the project's own build output. `dev` is not a build target (D16), so
`bun run build` runs on the workstation and this module only checks that it ran:
no `index.html` means no deploy, rather than an empty document root that Caddy
happily serves as an error page.
"""

from __future__ import annotations

import pathlib

import surface


class StaticSiteError(Exception):
    """The deploy cannot proceed without guessing: a missing route or artifact."""


# The project's build output, relative to the operator's home. `bun run build`
# writes it; `deploy/unpe.py` uploads it.
DEFAULT_ARTIFACT = "~/work/demo-site/demo-site-web/dist"


def document_root(target: str, deployment: str, routes=None) -> str:
    """The one `file` upstream the route for `deployment` gives this target."""
    routes = surface.ROUTES if routes is None else routes
    roots = {
        route["upstream"]["value"]
        for route in routes
        if route["target"] == target
        and route["deployment"] == deployment
        and route["upstream"]["kind"] == "file"
    }
    if not roots:
        raise StaticSiteError(
            f"{deployment!r} has no file upstream on {target!r} — declare the route "
            "in surface.ROUTES before deploying it there"
        )
    if len(roots) > 1:
        raise StaticSiteError(
            f"{deployment!r} has {len(roots)} file upstreams on {target!r} "
            f"({', '.join(sorted(roots))}); one deployment installs to one document root"
        )
    return roots.pop()


def artifact(path: str | pathlib.Path | None = None) -> pathlib.Path:
    """The built site, or a refusal naming the build that has not run."""
    root = pathlib.Path(DEFAULT_ARTIFACT if path is None else path).expanduser()
    if not (root / "index.html").is_file():
        raise StaticSiteError(
            f"the built site is missing: {root}/index.html — run `bun run build` in "
            f"{root.parent}"
        )
    return root
