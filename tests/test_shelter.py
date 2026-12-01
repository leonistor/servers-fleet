"""Tests for the firewall policy and the unit that supervises the customer site.

Offline and pure: the unit text and the policy are data, so they are asserted as
data. Nothing here installs, enables or restarts anything.
"""

import unittest

import shelter
import surface


class Firewall(unittest.TestCase):
    def test_only_ssh_and_the_proxy_are_admitted(self):
        self.assertEqual(set(shelter.ADMITTED), {"22/tcp", "80/tcp", "443/tcp"})

    def test_the_jail_watches_ssh(self):
        self.assertIn("[sshd]", shelter.JAIL_TEXT)
        self.assertIn("enabled = true", shelter.JAIL_TEXT)
        # journald, because that is where sshd writes on these targets.
        self.assertIn("backend = systemd", shelter.JAIL_TEXT)

    def test_llmnr_is_turned_off(self):
        self.assertIn("LLMNR=no", shelter.RESOLVED_TEXT)

    def test_a_lan_service_is_admitted_from_its_network_not_from_anywhere(self):
        permits = [{"protocol": "tcp", "port": 445,
                    "network": "10.20.30.0/24", "reason": "Time Machine"}]
        self.assertEqual(
            shelter.lan_rules(permits),
            ["ufw allow from 10.20.30.0/24 to any port 445 proto tcp"],
        )

    def test_a_port_less_permit_renders_no_rule(self):
        # `port: None` describes an ephemeral listener; `ufw` can only admit a
        # port that exists, so the wildcard is the exposure scan's and not a rule.
        permits = [
            {"protocol": "tcp", "port": 445, "network": "10.20.30.0/24", "reason": "SMB"},
            {"protocol": "udp", "port": None, "network": "10.20.30.0/24",
             "reason": "avahi's ephemeral socket"},
            {"protocol": "udp", "port": 5353, "network": "10.20.30.0/24", "reason": "mDNS"},
        ]
        self.assertEqual(
            shelter.lan_rules(permits),
            [
                "ufw allow from 10.20.30.0/24 to any port 445 proto tcp",
                "ufw allow from 10.20.30.0/24 to any port 5353 proto udp",
            ],
        )

    def test_the_declared_holder_gets_a_rule_for_every_named_port_and_no_wildcard(self):
        # The real declaration carries four permits, one of them port-less: three
        # rules, and no rule that a later `ufw` run could read as a stray port.
        rules = shelter.lan_rules(surface.lan_permits("vault.example"))
        self.assertEqual(len(rules), 3)
        for port in (445, 139, 5353):
            self.assertTrue(any(f"port {port}" in rule for rule in rules), port)
        self.assertFalse(any("port None" in rule for rule in rules))

    def test_a_target_with_no_lan_service_gets_no_rule(self):
        self.assertEqual(shelter.lan_rules([]), [])


class Unit(unittest.TestCase):
    def test_it_runs_the_app_the_way_the_app_declares(self):
        text = shelter.unit_text()
        self.assertIn(f"WorkingDirectory={shelter.APP_DIR}", text)
        self.assertIn(f"ExecStart={shelter.BUN} run prod", text)
        self.assertIn("User=operator", text)

    def test_stopping_it_stops_both_listeners(self):
        # `bun run --parallel` forks the web and admin children; without
        # control-group only the parent would be signalled and the ports would stay
        # held.
        self.assertIn("KillMode=control-group", shelter.unit_text())

    def test_it_comes_back(self):
        text = shelter.unit_text()
        self.assertIn("Restart=always", text)
        self.assertIn("WantedBy=multi-user.target", text)

    def test_the_web_listener_binds_loopback(self):
        # The admin's address is the app's own `-H` flag; `next start` ignores HOST.
        self.assertIn("Environment=HOST=127.0.0.1", shelter.unit_text())

    def test_it_waits_for_the_network(self):
        self.assertIn("After=network-online.target", shelter.unit_text())


if __name__ == "__main__":
    unittest.main()
