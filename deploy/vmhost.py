"""Install the virtualization stack and the pinned base image on the test-bed host.

What it installs: QEMU, libvirt and the tools that build a guest — `virtinst` for
`virt-install`, `cloud-image-utils` for `cloud-localds`, `genisoimage` for the
seed, and `libosinfo-bin` so `--os-variant` can name Debian 13 rather than guess.

What it makes active: `libvirtd`, and the `default` NAT network, both idempotently.
`operator` joins the `libvirt` group so the operator's own SSH session can drive the
daemon without root.

What it fetches: the base image declared in `surface.VIRT`, verified against the
declared sha512 before it is moved into the pool. The publisher's URL is a moving
`latest`, so the digest is the pin: a republished image fails here rather than
silently changing what a test bed is built from. A mismatched download is deleted,
never left as a half-verified base.

What it leaves untouched: `staging.example`'s staging deployments, its backup mirror,
and its firewall. No guest is created by this file and no port is admitted — the
stack listens on loopback and on libvirt's own bridge, and the guests live behind
NAT (BRIEF D23).
"""

from pyinfra import host
from pyinfra.operations import apt, files, server, systemd

import surface


def _spec() -> dict:
    if host.name not in surface.VIRT:
        raise SystemExit(
            f"{host.name} does not declare a test bed in surface.VIRT; "
            f"declared: {sorted(surface.VIRT)}"
        )
    return surface.VIRT[host.name]


def plan_summary() -> str:
    spec = _spec()
    risk = surface.risk_of(host.name)
    guest = spec["guest"]
    return (
        f"test-bed plan for {host.name} (risk {risk})\n"
        "  installs       qemu-system-x86, qemu-utils, libvirt-daemon-system,\n"
        "                 libvirt-clients, virtinst, cloud-image-utils, genisoimage,\n"
        "                 libosinfo-bin\n"
        "  enables        libvirtd; libvirt's `default` NAT network (idempotent)\n"
        f"  pool           {spec['pool']}\n"
        f"  base image     {spec['base_image']} from {spec['base_url']}\n"
        f"  pinned         sha512 {spec['base_sha512'][:16]}… (a mismatch refuses the run)\n"
        f"  guests         {guest['vcpus']} vCPU, {guest['memory_mib']} MiB, "
        f"{guest['disk_gib']} GiB, os-variant {spec['os_variant']}\n"
        "  untouched      staging deployments, the LAN mirror, ufw (no port is admitted),\n"
        "                 other targets, and every guest — this file creates none\n"
        "  verifies       libvirtd active, network default active, digest matches"
    )


print(plan_summary())

apt.packages(
    name="Install the virtualization stack",
    packages=[
        "qemu-system-x86",
        "qemu-utils",
        "libvirt-daemon-system",
        "libvirt-clients",
        "virtinst",
        "cloud-image-utils",
        "genisoimage",
        "libosinfo-bin",
        # The genericcloud image boots under OVMF only: SeaBIOS leaves it at a
        # firmware prompt with nothing on the disk and no packet on the wire.
        "ovmf",
    ],
    _sudo=True,
)

systemd.service(
    name="Enable and start libvirtd",
    service="libvirtd",
    running=True,
    enabled=True,
    _sudo=True,
)

# Membership is additive and idempotent: re-running must not duplicate the group
# entry, and a session that already has it must not be disturbed. The user is the
# one the declaration says connects, not a literal in this file.
_operator = surface.TARGETS[host.name]["ssh_user"]

server.shell(
    name="Add the operator to the libvirt group",
    commands=[
        f"if id -nG {_operator} | tr ' ' '\\n' | grep -qx libvirt; then "
        f"echo '{_operator} is already in libvirt'; "
        f"else usermod -aG libvirt {_operator} && echo 'added {_operator} to libvirt'; fi"
    ],
    _sudo=True,
)

files.directory(
    name="Create the image pool",
    path=_spec()["pool"],
    user="root",
    group="root",
    mode="0711",
    _sudo=True,
)

# One shell step so a failed or mismatched download cannot leave a partial base:
# the temp file is removed on any failure, and the move never runs without a
# verified digest.
server.shell(
    name="Fetch the base image and verify its digest",
    commands=[
        """
set -eu
pool="{pool}"
image="{pool}/{base}"
tmp="$image.part"
if [ -f "$image" ]; then
    echo "base image already present: $image"
else
    wget -q -O "$tmp" "{url}"
    if ! echo "{sha}  $tmp" | sha512sum -c - >/dev/null 2>&1; then
        echo "refusing the base image: digest does not match the declaration" >&2
        echo "expected {sha}" >&2
        echo "actual   $(sha512sum "$tmp" | cut -d' ' -f1)" >&2
        rm -f "$tmp"
        exit 1
    fi
    mv "$tmp" "$image"
    echo "base image verified and installed: $image"
fi
""".format(
            pool=_spec()["pool"],
            base=_spec()["base_image"],
            url=_spec()["base_url"],
            sha=_spec()["base_sha512"],
        )
    ],
    _sudo=True,
)

# libvirt ships `default` but neither starts nor autostarts it everywhere; both
# are idempotent, so a re-run plans no change.
server.shell(
    name="Make libvirt's default network active and persistent",
    commands=[
        "if virsh net-info default >/dev/null 2>&1; then "
        "virsh net-start default >/dev/null 2>&1 || true; "
        "virsh net-autostart default >/dev/null; "
        "echo 'default network active and autostarted'; "
        "else echo 'libvirt declares no default network; guests need one' >&2; exit 1; fi"
    ],
    _sudo=True,
)
