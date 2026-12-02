import unittest

from mavlink import (build_set_command, check_ip, demo_answers, is_configured,
                     mavlink_settings, parse_current_ip)

SET_COMMAND = "sed -i 's/udp .*/udp {ip}:14550/' f.conf && awk '{print $1}' f.conf"


class SettingsTests(unittest.TestCase):
    def test_missing_section_gives_defaults(self):
        expected = {"read_command": "", "set_command": "", "port": 14550}
        self.assertEqual(mavlink_settings({}), expected)
        self.assertEqual(mavlink_settings({"mavlink": None}), expected)
        self.assertEqual(mavlink_settings("not a dict"), expected)

    def test_valid_section(self):
        section = {"read_command": " cat x ", "set_command": "echo {ip}", "port": 14551}
        self.assertEqual(mavlink_settings({"mavlink": section}),
                         {"read_command": "cat x", "set_command": "echo {ip}", "port": 14551})

    def test_wrong_command_types_become_empty(self):
        settings = mavlink_settings({"mavlink": {"read_command": 5, "set_command": ["x"]}})
        self.assertEqual((settings["read_command"], settings["set_command"]), ("", ""))

    def test_section_not_an_object(self):
        with self.assertRaisesRegex(ValueError, "must be an object"):
            mavlink_settings({"mavlink": "oops"})

    def test_set_command_without_ip_placeholder(self):
        with self.assertRaisesRegex(ValueError, r"\{ip\}"):
            mavlink_settings({"mavlink": {"set_command": "echo hello"}})

    def test_empty_set_command_is_allowed(self):
        self.assertEqual(mavlink_settings({"mavlink": {"set_command": ""}})["set_command"], "")

    def test_bad_ports(self):
        for port in (0, 65536, -1, "14550", 1.5, True, None):
            with self.subTest(port=port):
                with self.assertRaisesRegex(ValueError, "port"):
                    mavlink_settings({"mavlink": {"port": port}})

    def test_port_limits_accepted(self):
        for port in (1, 65535):
            self.assertEqual(mavlink_settings({"mavlink": {"port": port}})["port"], port)


class IsConfiguredTests(unittest.TestCase):
    def test_needs_both_commands(self):
        self.assertTrue(is_configured({"read_command": "a", "set_command": "b {ip}"}))
        self.assertFalse(is_configured({"read_command": "a", "set_command": ""}))
        self.assertFalse(is_configured({"read_command": "", "set_command": "b {ip}"}))
        self.assertFalse(is_configured({"read_command": "", "set_command": ""}))


class CheckIpTests(unittest.TestCase):
    def test_valid_and_stripped(self):
        self.assertEqual(check_ip("  192.168.1.20 \n"), "192.168.1.20")

    def test_invalid_values(self):
        for text in ("", "   ", "abc", "example.com", "999.1.1.1", "1.2.3", "1.2.3.4.5",
                     "::1", "fe80::1", "0.0.0.0", "255.255.255.255", "224.0.0.1",
                     "192.168.1.20; rm -rf /"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    check_ip(text)

    def test_message_mentions_example(self):
        with self.assertRaisesRegex(ValueError, "is not a valid IPv4 address, e.g. 192.168.1.20"):
            check_ip("hello")


class BuildSetCommandTests(unittest.TestCase):
    def test_replaces_every_placeholder_and_keeps_braces(self):
        settings = {"set_command": SET_COMMAND + " # {ip}"}
        command = build_set_command(settings, " 10.0.0.5 ")
        self.assertEqual(command.count("10.0.0.5"), 2)
        self.assertIn("{print $1}", command)
        self.assertNotIn("{ip}", command)

    def test_ip_is_checked(self):
        with self.assertRaises(ValueError):
            build_set_command({"set_command": "echo {ip}"}, "1.2.3.4; reboot")

    def test_quote_is_applied(self):
        # A valid IP needs no quotes, so the result is the plain address.
        self.assertEqual(build_set_command({"set_command": "echo {ip}"}, "10.0.0.5"),
                         "echo 10.0.0.5")


class ParseCurrentIpTests(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(parse_current_ip("udp out 192.168.1.20:14550"), "192.168.1.20")

    def test_noise_and_invalid_first(self):
        text = "Welcome v1.2\nversion 999.300.1.1 broken\nout=10.1.2.3:14550 other 8.8.8.8\n"
        self.assertEqual(parse_current_ip(text), "10.1.2.3")

    def test_none_found(self):
        for text in ("", None, "no address here", "1.2.3", "999.999.999.999"):
            with self.subTest(text=text):
                self.assertIsNone(parse_current_ip(text))


class DemoTests(unittest.TestCase):
    def test_demo_answer_can_be_parsed(self):
        self.assertEqual(parse_current_ip(demo_answers()), "192.168.1.20")


if __name__ == "__main__":
    unittest.main()


class ShippedCommandsTests(unittest.TestCase):
    """The commands.json that is shipped with the app."""

    def settings(self):
        import json
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "commands.json")
        with open(path, encoding="utf-8") as handle:
            return mavlink_settings(json.load(handle))

    def test_shipped_mavlink_section_is_configured(self):
        settings = self.settings()
        self.assertTrue(is_configured(settings))
        self.assertIn("{ip}", settings["set_command"])
        self.assertEqual(settings["port"], 14550)

    def test_build_set_command_for_the_shipped_file(self):
        command = build_set_command(self.settings(), " 10.0.0.7 ")
        self.assertTrue(command.startswith("sudo -S -p '' sh -c "))
        self.assertIn("/s/^Address=.*/Address=10.0.0.7/", command)
        self.assertNotIn("{ip}", command)
        self.assertIn("omniquadgui.bak", command)
        self.assertIn("systemctl restart mavlink-router", command)
