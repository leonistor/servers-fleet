"""Two rules from AGENTS.md, enforced against the deploy files themselves.

* Secrets never enter the repository, a diff, or an upload. The fleet places
  `/etc/fleet-backup/*` by hand and declares env files by path and mode only
  (`surface.ENV_FILES` for deployments, `surface.HOST_ENV_FILES` for host-scoped
  operational agents); a deploy file that writes one of those paths reverses
  the design, and `files.put` stages content in a shared temp file before the
  sudo move, so the reversal would also leak it.
* The declaration decides, never the deploy file. `deploy/backup.py` used to
  name `staging.example` beside `surface.TARGETS`; replacing the target meant editing
  two files.

Both are prose today and neither shows up in a `--dry` plan, so they are checked
here. The scan is source-level and dependency-free: it parses the deploy files,
skips docstrings (they discuss secrets without being one) and judges the code.
"""

import ast
import pathlib
import re
import unittest

import surface

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"

# Only these write a file's content on the target.
FILE_WRITERS = frozenset({"put", "template", "line", "block", "replace", "sync"})

# A destination *name* that cannot be a place to write through pyinfra.
SECRET_NAME = re.compile(r"SECRET|PASSWORD|CREDENTIAL|PASSWD|API_KEY|PRIVATE_KEY")

# Shapes that are a credential wherever they appear. Deliberately narrow: a false
# positive here is a deleted fixture, a false negative is a leaked key.
CREDENTIAL_SHAPES = (
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("s3-compatible key", re.compile(r"\bSCW[0-9A-Z]{12,}\b")),
    ("GitHub token", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b")),
    ("API key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)


def deploy_modules():
    """Every deploy file, parsed: `(relative path, tree)`."""
    modules = []
    for path in sorted(DEPLOY.rglob("*.py")):
        modules.append((str(path.relative_to(ROOT)), ast.parse(path.read_text(), filename=str(path))))
    return modules


def code_strings(tree):
    """Every string literal in code, docstrings excluded."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node


def secret_paths():
    """The paths the declaration calls secret, plus the two the runner reads.

    Both declarations count: `ENV_FILES`, keyed by deployment, and the host-scoped
    `HOST_ENV_FILES`, keyed by target, for operational agents (Gatus, the watchdog,
    the fleet pusher) whose credentials belong to the host rather than a route.
    """
    paths = {"/etc/fleet-backup/password", "/etc/fleet-backup/credentials"}
    declarations = (*surface.ENV_FILES.values(), *surface.HOST_ENV_FILES.values())
    for entries in declarations:
        paths.update(entry["path"] for entry in entries)
    return paths


def is_file_write(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in FILE_WRITERS
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "files")


class TheScanReachesTheDeployFiles(unittest.TestCase):
    def test_at_least_the_known_deploy_files_are_parsed(self):
        names = {path for path, _ in deploy_modules()}
        self.assertIn("deploy/backup.py", names)
        self.assertIn("deploy/caddy.py", names)


class HostnamesStayInTheDeclaration(unittest.TestCase):
    def test_no_deploy_file_names_a_target(self):
        for path, tree in deploy_modules():
            for node in code_strings(tree):
                if node.value in surface.TARGETS:
                    self.fail(
                        f"{path}:{node.lineno} names target {node.value!r}; a deploy file "
                        "branches on host.name, and surface.py names the host"
                    )


class TheScannerReadsBothDeclarations(unittest.TestCase):
    def test_host_and_deploy_env_paths_all_reach_the_scanner(self):
        # The write rule below is only as strong as its input: a host-scoped
        # path that never lands in `secret_paths()` is one a deploy file could
        # write unchallenged. This guards that, without re-checking any deploy
        # file.
        declared = [entry["path"] for entries in surface.ENV_FILES.values() for entry in entries]
        declared += [entry["path"] for entries in surface.HOST_ENV_FILES.values() for entry in entries]
        self.assertTrue(declared, "no env files declared; the scan has nothing to protect")
        missing = sorted(set(declared) - secret_paths())
        self.assertEqual(missing, [], f"secret_paths() omits declared env paths: {missing}")


class DeployFilesNeverWriteASecret(unittest.TestCase):
    def test_no_deploy_file_writes_a_declared_secret_path(self):
        paths = secret_paths()
        for path, tree in deploy_modules():
            for node in ast.walk(tree):
                if not is_file_write(node):
                    continue
                dest = next((kw.value for kw in node.keywords if kw.arg == "dest"), None)
                if dest is None:
                    continue
                if isinstance(dest, ast.Constant) and dest.value in paths:
                    self.fail(
                        f"{path}:{node.lineno} writes {dest.value!r}; the operator places it by "
                        "hand (docs/runbooks/backup-credentials.md)"
                    )
                if isinstance(dest, ast.Name) and SECRET_NAME.search(dest.id):
                    self.fail(
                        f"{path}:{node.lineno} writes {dest.id}, whose name says it is a secret; "
                        "secrets reach a target by hand, never through pyinfra"
                    )

    def test_no_deploy_file_contains_a_credential_shaped_literal(self):
        for path, tree in deploy_modules():
            for node in code_strings(tree):
                for label, pattern in CREDENTIAL_SHAPES:
                    if pattern.search(node.value):
                        self.fail(f"{path}:{node.lineno} contains a {label} literal")


if __name__ == "__main__":
    unittest.main()
