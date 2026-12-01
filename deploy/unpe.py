"""Install demo-site's built site into the document root its route declares.

This is the fleet's first static deployment, and deliberately the concrete one: one
deployment, one host, one built tree. What it does *not* do is decide where the site
lives — `static_site.document_root()` reads that from `surface.ROUTES`, the same
declaration `deploy/caddy.py` renders from, so the upload and the proxy cannot
disagree about a path.

Order: refuse first, then install. Both refusals are parse-time and read-only — a
route that is not declared and a build that does not exist are answered before a
single operation runs, and neither leaves a half-installed tree behind.

`files.sync` uploads file by file with a checksum comparison and sweeps what the
build no longer contains (`delete=True`), so a re-run with an unchanged build is a
no-op. No rsync is needed on the target.

The route itself is applied by `deploy/caddy.py`; run that after this file.
"""

from pyinfra import host
from pyinfra.operations import files

import static_site

DEPLOYMENT = "demo-site"

root = static_site.document_root(host.name, DEPLOYMENT)
source = static_site.artifact()

files.sync(
    name="Install the built site into the declared document root",
    src=str(source),
    dest=root,
    user="root",
    group="root",
    mode="644",
    dir_mode="755",
    delete=True,
    add_deploy_dir=False,
    _sudo=True,
)
