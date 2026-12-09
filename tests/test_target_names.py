"""A target is named once, in `surface.TARGETS`.

`surface.py` is the declaration and this suite is allowed to name a target, so
both are exempt. Everywhere else, code that needs the name of a target asks the
declaration: `surface.prober_target()` for the target running the prober,
`surface.DATABASE_TARGET` for where a project's database goes, `surface.short_name`
for prose and messages.

The test reads the *AST*, not the text, and that is the whole difference between
this rule and a grep. A docstring or a comment naming a target is prose — it
explains something to a reader and cannot drift into behaviour — and the AST has
no comment in it at all. A string constant is code: it is a value the program
uses, and if it is a target's name then the declaration is not the only place
that name lives.

A script installed on a target would be a genuine exception — it runs with no
repository beside it and cannot import the declaration — and there are none today:
`deploy/scripts/` mentions a target only in messages, which are prose this rule
leaves alone. If one is ever added, it belongs on the list below with its reason,
not silently exempted.
"""

import ast
import pathlib
import tempfile
import unittest

import surface

REPO = pathlib.Path(__file__).resolve().parent.parent

# The declaration itself, the generated declarations, and this suite.
EXEMPT_FILES = {
    "surface.py",
    # The public replica's substitution map. A translation table has to spell the
    # names it translates, and `publish.py` is the one place in the repository where
    # a real hostname belongs as a value — every other module asks the declaration.
    "publish.py",
    # A design proposal's fixture generator and its checker: they render a mock and
    # assert against it, so they spell the names it draws — including the ones it
    # deliberately makes misbehave. Nothing here runs against the fleet, and the mock
    # goes when the proposal does. Both are under `docs/design/merge/`.
    "docs/design/merge/check.py",
    "docs/design/merge/make-data.py",
}
EXEMPT_DIRS = ("declarations", "tests")

# Vendored, generated and operator data — nothing here is the fleet's own code.
SKIP_DIRS = {".git", ".venv", ".spike", "node_modules", "__pycache__", "var", "dist"}


def _python_files() -> list[pathlib.Path]:
    """Every Python file that the rule applies to, as repository paths."""
    found = []
    for path in REPO.rglob("*.py"):
        relative = path.relative_to(REPO)
        if any(part in SKIP_DIRS for part in relative.parts):
            continue
        as_posix = relative.as_posix()
        if as_posix in EXEMPT_FILES:
            continue
        if relative.parts[0] in EXEMPT_DIRS:
            continue
        found.append(path)
    return sorted(found)


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """The `Constant` nodes that are docstrings, wherever they sit in the tree."""
    ids = set()
    definition = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(tree):
        if not isinstance(node, definition):
            continue
        body = getattr(node, "body", [])
        if not body:
            continue
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            ids.add(id(first.value))
    return ids


def offences(path: pathlib.Path) -> list[str]:
    """Every string constant in `path` that names a declared target."""
    text = path.read_text()
    tree = ast.parse(text, filename=str(path))
    docstrings = _docstring_nodes(tree)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in docstrings:
            continue
        for name in surface.TARGETS:
            if name in node.value:
                try:
                    relative = path.relative_to(REPO).as_posix()
                except ValueError:
                    relative = str(path)
                found.append(f"{relative}:{node.lineno} names {name}")
    return sorted(set(found))


class DeclaredNameLiteralsTest(unittest.TestCase):
    def test_no_code_names_a_target(self):
        found = [offence for path in _python_files() for offence in offences(path)]
        self.assertEqual([], found, "a target name is used as a value:\n" + "\n".join(found))

    def test_the_rule_bites(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "sample.py"
            path.write_text('PROBER = "dev.example.com"\n')
            self.assertEqual(1, len(offences(path)))

    def test_prose_is_not_a_literal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "sample.py"
            path.write_text(
                '"""A plan against staging.example fails from the Mac."""\n'
                "# the prober lives on dev.example.com\n"
                "prober = surface.prober_target()\n"
            )
            self.assertEqual([], offences(path))


class ShortNameTest(unittest.TestCase):
    def test_a_role_label_is_skipped(self):
        # `server.*` targets are told apart by their domain; "server" is a role.
        self.assertEqual("apps", surface.short_name("apps.example.com"))
        self.assertEqual("storefront", surface.short_name("storefront.example.com"))
        self.assertEqual("dev", surface.short_name("dev.example.com"))
        self.assertEqual("home", surface.short_name("home.example"))

    def test_a_whole_role_name_is_refused(self):
        with self.assertRaises(surface.InventoryError):
            surface.short_name("server")

    def test_declared_targets_have_unique_short_names(self):
        names = surface.target_short_names()
        self.assertEqual(sorted(surface.TARGETS), sorted(names))
        self.assertEqual(len(names), len(set(names.values())))

    def test_two_targets_with_one_short_name_are_refused(self):
        targets = {
            "server.one.example": {"risk": "internal", "provider": "local"},
            "one.example": {"risk": "internal", "provider": "local"},
        }
        with self.assertRaises(surface.InventoryError):
            surface.target_short_names(targets)


class ProberTest(unittest.TestCase):
    def test_the_declared_fleet_has_exactly_one_prober(self):
        self.assertIn(surface.prober_target(), surface.TARGETS)

    def test_none_is_refused(self):
        with self.assertRaises(surface.InventoryError):
            surface.prober_target({})

    def test_two_are_refused(self):
        targets = {"a": {"prober": True}, "b": {"prober": True}}
        with self.assertRaises(surface.InventoryError):
            surface.prober_target(targets)


class DatabasePolicyTest(unittest.TestCase):
    def test_every_name_the_policy_uses_is_declared(self):
        self.assertIn(surface.DATABASE_TARGET, surface.TARGETS)
        for name in surface.NO_NEW_DATABASE_TARGETS:
            self.assertIn(name, surface.TARGETS)

    def test_the_destination_does_not_refuse_what_it_receives(self):
        self.assertNotIn(surface.DATABASE_TARGET, surface.NO_NEW_DATABASE_TARGETS)


if __name__ == "__main__":
    unittest.main()
