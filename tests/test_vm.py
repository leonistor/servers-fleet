"""Guest builders: the scripts are pure, so they can be read and asserted.

Nothing here touches a host. `vm.py` builds one shell script per verb; these tests
check what those scripts say, which is the part that decides whether a guest is
disposable and whether the base can be damaged.
"""

import unittest

import surface
import vm

NAME, SPEC = vm.host_spec()


class Names(unittest.TestCase):
    def test_a_guest_is_a_vm_name(self):
        self.assertEqual(vm.check_name("vm-1"), "vm-1")
        self.assertEqual(vm.check_name("vm-etckeeper"), "vm-etckeeper")

    def test_anything_else_is_refused(self):
        for name in ("staging.example", "vm", "test1", "storefront.example.com"):
            with self.assertRaises(SystemExit, msg=name):
                vm.check_name(name)

    def test_shell_characters_are_refused(self):
        for name in ("vm-1;rm", "vm 1", "vm-$(id)", "vm/1"):
            with self.assertRaises(SystemExit, msg=name):
                vm.check_name(name)

    def test_the_host_comes_from_the_declaration(self):
        self.assertEqual(NAME, "staging.example")
        self.assertEqual(SPEC, surface.VIRT["staging.example"])


class CloudInit(unittest.TestCase):
    def test_the_key_is_included_and_sudo_is_passwordless(self):
        data = vm.user_data("vm-1", "ssh-ed25519 AAAAEXAMPLE operator@mac")

        self.assertIn("hostname: vm-1", data)
        self.assertIn("ssh-ed25519 AAAAEXAMPLE operator@mac", data)
        self.assertIn("ALL=(ALL) NOPASSWD:ALL", data)
        self.assertIn("ssh_pwauth: false", data)

    def test_meta_data_names_the_instance(self):
        self.assertIn("instance-id: vm-1", vm.meta_data("vm-1"))


class Creating(unittest.TestCase):
    def setUp(self):
        self.script = vm.new_script(SPEC, "vm-1", "ssh-ed25519 AAAAEXAMPLE operator@mac")

    def test_the_overlay_is_backed_by_the_base_and_never_replaces_it(self):
        self.assertIn(
            'qemu-img create -q -f qcow2 -F qcow2 -b "$base" "$overlay"', self.script)
        self.assertIn(f'base={SPEC["pool"]}/{SPEC["base_image"]}', self.script)
        self.assertIn(f'overlay={SPEC["pool"]}/vm-1.qcow2', self.script)
        # A guest that already exists must not be silently replaced, and a missing
        # base must stop the run rather than boot from nothing.
        self.assertIn('test ! -e "$overlay"', self.script)
        self.assertIn('test -f "$base"', self.script)

    def test_the_seed_is_built_beside_the_disk(self):
        self.assertIn("cloud-localds \"$seed\"", self.script)
        self.assertIn(f'seed={SPEC["pool"]}/vm-1-seed.iso', self.script)

    def test_the_guest_boots_uefi_without_a_console(self):
        # The genericcloud image does not boot under SeaBIOS: no writes, no traffic.
        for flag in ("--boot uefi", "--target q35", "--import", "--noautoconsole",
                     "--graphics none"):
            self.assertIn(flag, self.script)
        self.assertIn(f"--memory {SPEC['guest']['memory_mib']}", self.script)
        self.assertIn(f"--vcpus {SPEC['guest']['vcpus']}", self.script)
        self.assertIn(f"network network={SPEC['network']}", self.script)

    def test_an_unknown_os_variant_falls_back_instead_of_failing(self):
        self.assertIn('variant=debian13', self.script)
        self.assertIn('--os-variant "$variant"', self.script)
        self.assertIn("falling back to debian12", self.script)

    def test_the_address_is_read_from_the_lease_not_guessed(self):
        self.assertIn("net-dhcp-leases", self.script)
        self.assertIn("'$3 == mac {print $5; exit}'", self.script)


class Destroying(unittest.TestCase):
    def test_storage_goes_with_the_definition(self):
        script = vm.destroy_script(SPEC, "vm-1")

        self.assertIn("--remove-all-storage", script)
        self.assertIn(f"rm -f {SPEC['pool']}/vm-1-seed.iso", script)
        self.assertIn("virsh dominfo vm-1", script)

    def test_an_unknown_guest_is_an_error_not_a_no_op(self):
        script = vm.destroy_script(SPEC, "vm-2")

        self.assertIn("no such guest", script)
        self.assertIn("exit 1", script)


class Listing(unittest.TestCase):
    def test_only_test_bed_guests_are_listed(self):
        script = vm.list_script(SPEC)

        self.assertIn('case "$guest" in', script)
        self.assertIn(f"{surface.TEST_BED_PREFIX}*", script)


class Reachability(unittest.TestCase):
    def test_one_ssh_with_the_script_on_stdin(self):
        command = vm.ssh_command("staging.example")

        self.assertEqual(command[:2], ["ssh", "-o"])
        self.assertIn("BatchMode=yes", command)
        self.assertEqual(command[3], "staging.example")
        self.assertEqual(command[4], "sudo -n bash -s")


if __name__ == "__main__":
    unittest.main()
