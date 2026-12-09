"""The upgrade policy: two rendered drop-ins, and the scripts that check them.

`upgrade_policy.py` renders the text and emits the two read-only scripts;
`deploy/upgrade_policy.py` is the thin file that declares the operations, and the
AST test below reads it for exactly that. Everything else here is a script run in
full against stub `apt-config`, `systemctl` and `unattended-upgrade` executables
on a private `PATH`: the read-back is the artefact the fleet depends on, and a
test of a Python re-implementation would prove nothing about the script that runs
on a target. No target is contacted and nothing outside a temporary directory is
touched.
"""

import ast
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

import upgrade_policy

DEPLOY_FILE = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "upgrade_policy.py"

# The design's decision 4 body, typed out again on purpose: this literal is the
# independent side of the comparison, so a change to the renderer, to a constant
# or to a value fails here rather than on a target.
EXPECTED_APT_DROPIN = """\
// Managed by this repository (deploy/upgrade_policy.py). Do not edit by hand.
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";

#clear Unattended-Upgrade::Allowed-Origins;
#clear Unattended-Upgrade::Origins-Pattern;
#clear Unattended-Upgrade::Package-Blacklist;
Unattended-Upgrade::Origins-Pattern {
        "origin=Debian,codename=${distro_codename},label=Debian";
        "origin=Debian,codename=${distro_codename}-security,label=Debian-Security";
};
Unattended-Upgrade::Package-Blacklist {
};

Unattended-Upgrade::Remove-Unused-Kernel-Packages "false";
Unattended-Upgrade::Remove-Unused-Dependencies "false";
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
Unattended-Upgrade::SyslogEnable "true";
"""

# The packaged files, named by basename because that is how apt reads the
# directory: later sorts last and its scalars win.
PACKAGED = ("20auto-upgrades", "50unattended-upgrades", "99cloud-a")

# What a converged cloud target's dump looks like: the keys this module sets, the
# cleared list apt prints as an empty string, and three keys this module must
# leave alone (two from the provider's file, one packaged). `Allowed-Origins` is
# absent rather than empty here, which is the other way apt can report a list
# that holds nothing.
CONVERGED_DUMP = """\
APT::Architecture "amd64";
APT::Periodic::AutocleanInterval "7";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::Update-Package-Lists "1";
Acquire::Languages "none";
Acquire::PDiffs "true";
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
Unattended-Upgrade::Mail "root";
Unattended-Upgrade::Origins-Pattern "";
Unattended-Upgrade::Origins-Pattern:: "origin=Debian,codename=${distro_codename},label=Debian";
Unattended-Upgrade::Origins-Pattern:: "origin=Debian,codename=${distro_codename}-security,label=Debian-Security";
Unattended-Upgrade::Package-Blacklist "";
Unattended-Upgrade::Remove-Unused-Dependencies "false";
Unattended-Upgrade::Remove-Unused-Kernel-Packages "false";
Unattended-Upgrade::SyslogEnable "true";
"""

# A shape no read-only script may contain. `>&2` and `>/dev/null` are not in it,
# because a diagnostic and a discarded stream are not writes.
WRITE_SHAPES = (
    "> ",
    ">>",
    "sed -i",
    "tee ",
    "apt-get",
    "apt install",
    "systemctl enable",
    "systemctl start",
    "systemctl restart",
    "rm -",
    "mv ",
    "cp ",
    "mkdir",
    "touch ",
)


def _stub(directory, name, body):
    """One executable on the private PATH the scripts are run with."""
    path = pathlib.Path(directory, name)
    path.write_text(body)
    path.chmod(0o755)
    return path


def _run(script, fixture=None, systemctl_state="enabled", binary=True):
    """Run a rendered script the way a target would, with stub tools on PATH."""
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = pathlib.Path(tmp, "bin")
        bin_dir.mkdir()
        _stub(bin_dir, "apt-config", '#!/bin/sh\nexec cat "$FIXTURE"\n')
        _stub(
            bin_dir,
            "systemctl",
            "#!/bin/sh\n"
            'case "$1" in\n'
            'is-enabled) shift; for unit in "$@"; do echo "${SYSTEMCTL_STATE:-enabled}"; done ;;\n'
            "*) exit 0 ;;\n"
            "esac\n",
        )
        if binary:
            _stub(bin_dir, "unattended-upgrade", "#!/bin/sh\nexit 0\n")
        dump_file = pathlib.Path(tmp, "dump")
        dump_file.write_text(CONVERGED_DUMP if fixture is None else fixture)
        env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "FIXTURE": str(dump_file),
            "SYSTEMCTL_STATE": systemctl_state,
        }
        return subprocess.run(["sh", "-c", script], capture_output=True, text=True, env=env)


def _calls(tree, module, attribute):
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == attribute
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == module
    ]


def _dest(call):
    """The `dest=` of a render call, resolved through the module's constants.

    The deploy file passes `upgrade_policy.APT_DROPIN`, not a literal, so the
    test reads the value the module actually holds.
    """
    node = next(kw.value for kw in call.keywords if kw.arg == "dest")
    if isinstance(node, ast.Attribute):
        # `upgrade_policy.APT_DROPIN` in the deploy file.
        return getattr(upgrade_policy, node.attr)
    if isinstance(node, ast.Name):
        return getattr(upgrade_policy, node.id)
    return node.value


class TheDropIns(unittest.TestCase):
    def test_the_apt_dropin_is_the_design_body_verbatim(self):
        self.assertEqual(upgrade_policy.apt_dropin(), EXPECTED_APT_DROPIN)

    def test_the_needrestart_dropin_sets_the_restart_mode(self):
        body = upgrade_policy.needrestart_dropin()
        # 'a' restarts the affected service; the listing modes leave the old
        # image in a running process until someone logs in.
        self.assertIn("$nrconf{restart} = 'a';\n", body)
        # Same managed-file header as the apt drop-in, so an edited copy on a target
        # says where it came from.
        self.assertTrue(body.startswith("# "))
        self.assertIn("Managed by this repository (deploy/upgrade_policy.py)", body)

    def test_the_dropin_sorts_after_the_packaged_files(self):
        name = os.path.basename(upgrade_policy.APT_DROPIN)
        # apt reads apt.conf.d in lexical order and a later file's scalars win.
        self.assertEqual(
            sorted([*PACKAGED[:2], name]),
            ["20auto-upgrades", "50unattended-upgrades", name],
        )
        self.assertEqual(name, "52fleet-unattended-upgrades")

    def test_no_managed_key_is_one_the_provider_owns(self):
        # `99cloud-a` sorts after this file and sets only Acquire keys, so this
        # module must manage none of them: the spec's "a key the provider manages
        # is not silently overridden" is otherwise a promise nobody checks.
        self.assertEqual(
            [key for key in upgrade_policy.MANAGED_KEYS if key.startswith("Acquire::")], []
        )


class NothingPackagedIsWritten(unittest.TestCase):
    def test_only_the_two_dropins_are_written(self):
        self.assertEqual(
            upgrade_policy.WRITTEN_PATHS,
            (upgrade_policy.APT_DROPIN, upgrade_policy.NEEDRESTART_DROPIN),
        )
        for path in upgrade_policy.WRITTEN_PATHS:
            for packaged in PACKAGED:
                self.assertNotIn(packaged, path)

        dests = [
            _dest(call) for call in _calls(ast.parse(DEPLOY_FILE.read_text()), "files", "put")
        ]
        self.assertEqual(dests, list(upgrade_policy.WRITTEN_PATHS))

    def test_the_plan_names_the_packages_the_paths_the_check_and_the_leftovers(self):
        summary = upgrade_policy.plan_summary("staging.example")
        for package in upgrade_policy.PACKAGES:
            self.assertIn(package, summary)
        for path in upgrade_policy.WRITTEN_PATHS:
            self.assertIn(path, summary)
        self.assertIn("apt-config dump", summary)
        for packaged in PACKAGED:
            self.assertIn(packaged, summary)
        # The two things this file must never do to a customer target.
        self.assertIn("no reboot", summary)
        self.assertIn("no package removal", summary)


@unittest.skipUnless(shutil.which("sh"), "no POSIX shell to run the scripts with")
class TheReadBack(unittest.TestCase):
    def test_a_converged_host_passes(self):
        result = _run(upgrade_policy.check_command())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("managed values match", result.stdout)

    def test_a_differing_value_fails_with_both_sides(self):
        drift = CONVERGED_DUMP.replace(
            'Unattended-Upgrade::Automatic-Reboot "false"',
            'Unattended-Upgrade::Automatic-Reboot "true"',
        )
        result = _run(upgrade_policy.check_command(), fixture=drift)
        self.assertEqual(result.returncode, 1)
        self.assertIn("differs from the declaration", result.stderr)
        # Both sides, so the operator can see what the target says and the file says.
        self.assertIn("--- expected", result.stderr)
        self.assertIn("--- effective", result.stderr)
        self.assertIn("Unattended-Upgrade::Automatic-Reboot::false", result.stderr)
        self.assertIn("Unattended-Upgrade::Automatic-Reboot::true", result.stderr)

    def test_a_named_list_entry_normalises_to_the_key_prefix(self):
        # `Key:: "value";` is how apt dumps an entry of a named list. The same
        # entry must land on the expected side as `Key::value`, so the accepted
        # case is a pass...
        self.assertEqual(_run(upgrade_policy.check_command()).returncode, 0)

        # ...and a different entry must fail naming the key-prefixed form, which
        # is only printed if the normalisation ran on both sides.
        other = CONVERGED_DUMP.replace(
            "origin=Debian,codename=${distro_codename}-security,label=Debian-Security",
            "origin=Debian,codename=bookworm-security,label=Debian-Security",
        )
        result = _run(upgrade_policy.check_command(), fixture=other)
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "Unattended-Upgrade::Origins-Pattern::origin=Debian,"
            "codename=bookworm-security",
            result.stderr,
        )
        self.assertIn(
            "Unattended-Upgrade::Origins-Pattern::origin=Debian,"
            "codename=${distro_codename}-security",
            result.stderr,
        )

    def test_a_lost_key_fails_rather_than_passing_silently(self):
        result = _run(
            upgrade_policy.check_command(),
            fixture=CONVERGED_DUMP.replace('Unattended-Upgrade::SyslogEnable "true";\n', ""),
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unattended-Upgrade::SyslogEnable::true", result.stderr)

    def test_an_origin_added_by_a_later_dropin_fails(self):
        # `#clear` neutralises the inherited origin list; a later-sorting file
        # that re-adds one would widen what upgrades itself, so the check must
        # see it as an extra line rather than as an absence.
        widened = CONVERGED_DUMP.replace(
            'Acquire::PDiffs "true";\n',
            'Acquire::PDiffs "true";\n'
            'Unattended-Upgrade::Allowed-Origins:: '
            '"origin=Debian,codename=bookworm,label=Debian-Security";\n',
        )
        result = _run(upgrade_policy.check_command(), fixture=widened)
        self.assertEqual(result.returncode, 1)
        self.assertIn("--- expected", result.stderr)
        self.assertIn("--- effective", result.stderr)
        # The declared state is the bare key: nothing allowed beyond the pattern.
        self.assertIn("Unattended-Upgrade::Allowed-Origins::\n", result.stderr)
        self.assertIn(
            "Unattended-Upgrade::Allowed-Origins::origin=Debian,codename=bookworm,"
            "label=Debian-Security",
            result.stderr,
        )

    def test_a_blacklisted_package_fails(self):
        # A value on Package-Blacklist is a package held back from security
        # updates; the declared state is an empty block, so this must fail.
        held = CONVERGED_DUMP.replace(
            'Unattended-Upgrade::Package-Blacklist "";',
            'Unattended-Upgrade::Package-Blacklist:: "caddy";',
        )
        result = _run(upgrade_policy.check_command(), fixture=held)
        self.assertEqual(result.returncode, 1)
        self.assertIn("--- expected", result.stderr)
        self.assertIn("Unattended-Upgrade::Package-Blacklist::\n", result.stderr)
        self.assertIn("Unattended-Upgrade::Package-Blacklist::caddy", result.stderr)

    def test_the_empty_representation_does_not_matter(self):
        # apt may print an empty list as `Key "";` or not at all; the marker the
        # comparison needs is synthesised from the absence of a value, so all
        # three shapes of the same converged state pass.
        variants = {
            "both absent": CONVERGED_DUMP.replace(
                'Unattended-Upgrade::Package-Blacklist "";\n', ""
            ),
            "blacklist empty string": CONVERGED_DUMP,
            "both empty strings": CONVERGED_DUMP.replace(
                'Acquire::PDiffs "true";\n',
                'Acquire::PDiffs "true";\nUnattended-Upgrade::Allowed-Origins "";\n',
            ),
        }
        for label, fixture in variants.items():
            with self.subTest(label):
                result = _run(upgrade_policy.check_command(), fixture=fixture)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_policy_that_cannot_run_is_refused(self):
        cases = {
            "Periodic::Enable 0": (
                CONVERGED_DUMP + 'APT::Periodic::Enable "0";\n',
                "enabled",
                True,
                "APT::Periodic::Enable is 0",
            ),
            "no binary": (CONVERGED_DUMP, "enabled", False, "is not on PATH"),
            "timer disabled": (CONVERGED_DUMP, "masked", True, "apt-daily.timer is masked"),
        }
        for label, (fixture, state, binary, message) in cases.items():
            with self.subTest(label):
                result = _run(
                    upgrade_policy.check_command(),
                    fixture=fixture,
                    systemctl_state=state,
                    binary=binary,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)


@unittest.skipUnless(shutil.which("sh"), "no POSIX shell to run the scripts with")
class TheWriteGuard(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _guard(self, *paths):
        return subprocess.run(
            ["sh", "-c", upgrade_policy.guard_command([str(path) for path in paths])],
            capture_output=True,
            text=True,
        )

    def test_a_regular_file_and_an_absent_path_are_accepted(self):
        regular = self.dir / "regular"
        regular.write_text("policy\n")
        result = self._guard(regular, self.dir / "absent")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_path_that_is_not_a_regular_file_is_refused(self):
        regular = self.dir / "regular"
        regular.write_text("policy\n")
        link = self.dir / "link"
        link.symlink_to(regular)
        directory = self.dir / "directory"
        directory.mkdir()
        fifo = self.dir / "fifo"
        os.mkfifo(fifo)

        expectations = {
            link: "is a symlink",
            directory: "is not a regular file",
            fifo: "is not a regular file",
        }
        for path, message in expectations.items():
            with self.subTest(path.name):
                result = self._guard(regular, path)
                self.assertEqual(result.returncode, 1)
                # The failing path is named, because a plan stops here and the
                # operator has to know which one.
                self.assertIn(str(path), result.stderr)
                self.assertIn(message, result.stderr)


class AConvergedRunMutatesNothing(unittest.TestCase):
    def test_the_declarations_reconcile_and_the_scripts_only_read(self):
        tree = ast.parse(DEPLOY_FILE.read_text())
        # Exactly three state-reconciling operations: a package set and two files
        # whose content is compared. On a converged host each reports no change.
        self.assertEqual(len(_calls(tree, "apt", "packages")), 1)
        self.assertEqual(len(_calls(tree, "files", "put")), 2)
        # Everything else is a read, and a read that cannot write.
        for script in (upgrade_policy.guard_command(), upgrade_policy.check_command()):
            for shape in WRITE_SHAPES:
                self.assertNotIn(shape, script, f"{shape!r} in a read-only script")
        self.assertEqual(len(_calls(tree, "server", "shell")), 2)

    def test_the_check_reads_the_keys_the_dropin_writes(self):
        # One source of truth: the expected side of the comparison is rendered
        # from the same constants as the drop-in, so a drifted constant cannot
        # pass its own check.
        expected = "\n".join(upgrade_policy.expected_lines())
        self.assertIn(expected, upgrade_policy.check_command())
        for key, value in upgrade_policy.PERIODIC + upgrade_policy.UNATTENDED:
            self.assertIn(f'{key} "{value}";', upgrade_policy.apt_dropin())
            self.assertIn(f"{key}::{value}", expected)
        for key in upgrade_policy.EMPTY_KEYS:
            self.assertIn(f"{key}::", expected)


if __name__ == "__main__":
    unittest.main()
