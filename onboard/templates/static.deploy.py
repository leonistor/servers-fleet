"""Deploy @@name@@: the build's files into the document root its route declares.

Generated for @@name@@ by `onboard.py` from the project's `fleet.toml`. From here on
this is the operator's file: edit it, and change the declaration rather than the
values this file derives from it. Every value that was filled in at generation time
came from the manifest; the rest is this file's own reasoning.

What it does *not* do is decide where the site lives: `project_site.document_root()`
reads the `file` upstream of the `@@slug@@` route in `surface.ROUTES`, the same value
`caddyfile.render()` turns into `root *`. Two copies of that path is how a deploy
writes one place while the proxy serves another, and the result is a 404 with no
error in either log.

Order: refuse first, then install. Both refusals are parse-time and read-only — the
wrong host, and a build that did not run, are answered before a single operation is
built, and neither leaves a half-installed tree behind.

`files.sync` uploads file by file with a checksum comparison and sweeps what the
build no longer contains (`delete=True`), so a re-run with an unchanged build is a
no-op. No rsync is needed on the target.

Nothing here proves the site is served: the route is applied by `deploy/caddy.py`,
and the prober is what watches the name. Applied after this file when the route is
new — nothing is publicly reachable until the proxy is rendered.

`@@name@@` is built on the workstation with `@@build_command@@` (`dev` is not a build
host, D16); `FLEET_ARTIFACT` points this file at the build.
"""

from pyinfra import host
from pyinfra.operations import files

import project_site

# The declaration decides the target and the document root; neither is written here.
SLUG = "@@slug@@"
TARGET = project_site.target(SLUG)

if host.name != TARGET:
    raise SystemExit(
        f"@@slug@@ deploys only on {TARGET}, the target its route declares (this run "
        f"is on {host.name}); run with --limit {TARGET}"
    )

# The build, and the document root the route serves. Both refusals happen here, at
# parse time: an empty document root is served by Caddy as an error page, so a build
# that never ran has to stop the deploy before the upload.
ARTIFACT = project_site.artifact_root(SLUG)
SOURCE = ARTIFACT / "@@artifact_name@@"
DEST = project_site.document_root(SLUG)
print(f"@@slug@@: installing {SOURCE} into {DEST}")

# A static site has no unit, so the ownership is Caddy's own: root owns the tree and
# the proxy reads it. The build is content the target recreates, which is why it is not
# captured by the backup scope.
files.sync(
    name="Install the built site into the declared document root",
    src=str(SOURCE),
    dest=DEST,
    user="root",
    group="root",
    mode="644",
    dir_mode="755",
    delete=True,
    add_deploy_dir=False,
    _sudo=True,
)