"""Create, list and destroy disposable test-bed guests.

A guest is a copy-on-write overlay on the base image declared in `surface.VIRT`,
seeded by cloud-init with the operator's key, and booted with no console. It exists
to be used once and thrown away.

The work happens on the host that holds libvirt, so each verb is one `ssh` to that
host running a shell script: `qemu-img`, `cloud-localds` and `virt-install` are
installed there, not here (BRIEF D23).

    uv run python vm.py new vm-1      # create, boot, print the name and address
    uv run python vm.py list
    uv run python vm.py destroy vm-1
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys

import surface

DEFAULT_KEY = pathlib.Path.home() / ".ssh" / "id_ed25519.pub"
HOST_TAG = "fleet-test-bed"


def host_spec(host: str | None = None) -> tuple[str, dict]:
    """The one declared test-bed host, or the one named explicitly."""
    if host is None:
        if len(surface.VIRT) != 1:
            raise SystemExit(
                f"expected exactly one declared test-bed host; found {sorted(surface.VIRT)}"
            )
        name = next(iter(surface.VIRT))
    else:
        name = host
    if name not in surface.VIRT:
        raise SystemExit(f"{name} declares no test bed in surface.VIRT")
    return name, surface.VIRT[name]


NAME_PATTERN = re.compile(r"^" + surface.TEST_BED_PREFIX + r"[a-z0-9][a-z0-9-]*$")


def check_name(name: str) -> str:
    """A guest is a `vm-*` name — the same shape `risk_of` resolves to `scratch`.

    Lowercase letters, digits and dashes only, because the name is interpolated into
    shell scripts and into libvirt arguments: a name that cannot carry a shell
    metacharacter cannot be argued with.
    """
    if not NAME_PATTERN.match(name):
        raise SystemExit(
            f"guest names must match {NAME_PATTERN.pattern!r}; got {name!r}"
        )
    return name


def user_data(name: str, public_key: str) -> str:
    """cloud-init for a guest: the operator's key, sudo without a password, no console.

    The sudo rule matches the fleet's (BRIEF D1) on purpose — a deploy file applied
    to a guest must behave the way it does on a target, or the test proves nothing.
    """
    return "\n".join([
        "#cloud-config",
        f"hostname: {name}",
        "preserve_hostname: false",
        # A fresh cloud image ships without a package index, and a target that
        # cannot resolve `etckeeper` is not a target. A rebuilt target would hit
        # the same wall, which is why this is on in the bed.
        "package_update: true",
        "ssh_pwauth: false",
        "disable_root: true",
        "users:",
        "  - default",
        "  - name: operator",
        "    shell: /bin/bash",
        "    sudo: ALL=(ALL) NOPASSWD:ALL",
        "    lock_passwd: true",
        "    ssh_authorized_keys:",
        f"      - {public_key.strip()}",
        "",
    ])


def meta_data(name: str) -> str:
    return f"instance-id: {name}\nlocal-hostname: {name}\n"


def new_script(spec: dict, name: str, public_key: str) -> str:
    """The whole creation, as one script: overlay, seed, boot, then find the address.

    `set -eu` and the `test -f` guard mean a half-created guest fails loudly rather
    than booting from a base that is still being written.

    Two details are load-bearing and were found the hard way on the first guest:

    - **`--boot uefi --target q35`.** The Debian 13 genericcloud image does not
      boot under SeaBIOS: the overlay stayed at 200 KB, the guest burned CPU at a
      firmware prompt, and no packet was ever transmitted. Under OVMF it boots.
      `ovmf` is therefore a package `deploy/vmhost.py` installs.
    - **The seed is a cdrom.** cloud-init configures the network from the NoCloud
      seed; a guest created without it boots but never asks for a lease, which
      looks identical to a broken image.
    """
    pool = spec["pool"]
    base = f"{pool}/{spec['base_image']}"
    overlay = f"{pool}/{name}.qcow2"
    seed = f"{pool}/{name}-seed.iso"
    guest = spec["guest"]
    return f"""set -eu
pool={pool}
base={base}
overlay={overlay}
seed={seed}
test -f "$base" || {{ echo "base image missing: $base" >&2; exit 1; }}
test ! -e "$overlay" || {{ echo "guest already exists: $overlay" >&2; exit 1; }}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cat > "$work/user-data" <<'USERDATA'
{user_data(name, public_key).rstrip()}
USERDATA
cat > "$work/meta-data" <<'METADATA'
{meta_data(name).rstrip()}
METADATA
variant={spec['os_variant']}
if ! osinfo-query os --fields=short-id 2>/dev/null | grep -qx "$variant"; then
    echo "osinfo does not know $variant; falling back to debian12" >&2
    variant=debian12
fi
qemu-img create -q -f qcow2 -F qcow2 -b "$base" "$overlay"
cloud-localds "$seed" "$work/user-data" "$work/meta-data"
virt-install --name {name} --memory {guest['memory_mib']} --vcpus {guest['vcpus']} \\
  --cpu host-passthrough --disk path="$overlay",format=qcow2,bus=virtio \\
  --disk path="$seed",device=cdrom \
  --os-variant "$variant" --network network={spec['network']},model=virtio \\
  --boot uefi --target q35 --graphics none --import --noautoconsole --quiet
# The lease is what makes the guest addressable; wait for it rather than guess.
for _ in $(seq 1 60); do
    address=$(virsh net-dhcp-leases {spec['network']} 2>/dev/null \\
      | awk -v mac="$(virsh domiflist {name} | awk '/network/ {{print $5; exit}}')" \\
          '$3 == mac {{print $5; exit}}' | cut -d/ -f1)
    if [ -n "$address" ]; then
        echo "{name} $address"
        exit 0
    fi
    sleep 2
done
echo "{name} created; no DHCP lease yet - run vm.py list in a minute" >&2
"""


def list_script(spec: dict) -> str:
    return f"""set -eu
virsh list --all --name | sed '/^$/d' | while read -r guest; do
    case "$guest" in
        {surface.TEST_BED_PREFIX}*)
            state=$(virsh domstate "$guest" 2>/dev/null | head -1)
            address=$(virsh net-dhcp-leases {spec['network']} 2>/dev/null \\
              | awk -v mac="$(virsh domiflist "$guest" | awk '/network/ {{print $5; exit}}')" \\
                  '$3 == mac {{print $5; exit}}' | cut -d/ -f1)
            printf '%-20s %-12s %s\\n' "$guest" "$state" "${{address:--}}"
            ;;
    esac
done
"""


def destroy_script(spec: dict, name: str) -> str:
    """Both halves of a teardown: the definition and its storage.

    `--remove-all-storage` is the flag people forget, and a leftover overlay holds
    the base open. The seed ISO is not a libvirt volume, so it is removed here.
    """
    pool = spec["pool"]
    return f"""set -eu
if ! virsh dominfo {name} >/dev/null 2>&1; then
    echo "no such guest: {name}" >&2
    exit 1
fi
virsh destroy {name} >/dev/null 2>&1 || true
virsh undefine {name} --remove-all-storage --nvram >/dev/null 2>&1 \\
  || virsh undefine {name} --remove-all-storage >/dev/null
rm -f {pool}/{name}-seed.iso
echo "destroyed {name}"
"""


def ssh_command(host: str) -> list[str]:
    """One SSH, one script on stdin: sudo is passwordless for the operator (BRIEF D1)."""
    return ["ssh", "-o", "BatchMode=yes", host, "sudo -n bash -s"]


def run_remote(host: str, script: str) -> int:
    completed = subprocess.run(ssh_command(host), input=script, text=True)
    return completed.returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", help="the test-bed host (defaults to the declared one)")
    subparsers = parser.add_subparsers(dest="verb", required=True)

    new_parser = subparsers.add_parser("new", help="create and boot a guest")
    new_parser.add_argument("name")
    new_parser.add_argument("--key", default=str(DEFAULT_KEY), help="the public key to install")

    subparsers.add_parser("list", help="guests, their state and address")

    destroy_parser = subparsers.add_parser("destroy", help="delete a guest and its storage")
    destroy_parser.add_argument("name")

    arguments = parser.parse_args(argv)
    host, spec = host_spec(arguments.host)

    if arguments.verb == "new":
        check_name(arguments.name)
        key = pathlib.Path(arguments.key).expanduser()
        if not key.exists():
            raise SystemExit(f"no public key at {key}; pass --key")
        return run_remote(host, new_script(spec, arguments.name, key.read_text()))
    if arguments.verb == "list":
        return run_remote(host, list_script(spec))
    check_name(arguments.name)
    return run_remote(host, destroy_script(spec, arguments.name))


if __name__ == "__main__":
    sys.exit(main())
