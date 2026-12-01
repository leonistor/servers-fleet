"""pyinfra inventory, derived from the declared surface.

pyinfra treats every module-level list as a host group, so the declaration lives
in `surface.py` and only the host list appears here.
"""

from surface import TARGETS

hosts = [(name, {"ssh_user": target["ssh_user"]}) for name, target in TARGETS.items()]
