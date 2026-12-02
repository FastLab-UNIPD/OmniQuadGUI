import json
import csv
import os
from pathlib import Path
import shlex
import tempfile
import unittest
import unittest.mock
from unittest.mock import Mock

from diagnostics import (COMMANDS_FILE, export_csv, foxglove_file, load_foxglove_state,
                         save_foxglove_state, load_commands, load_config,
                         save_endpoint, topic_list_command, topic_names)


class DiagnosticTests(unittest.TestCase):
    def test_settings_keep_safe_defaults_for_invalid_values(self):
        path = Mock(spec=Path)
        empty = Mock(spec=Path)
        empty.read_text.return_value = "{}"
        for contents in ("null", "[1]", "{", '{"dry_run": 0}', '{"dry_run": "false"}'):
            with self.subTest(contents=contents):
                path.read_text.return_value = contents
                self.assertIs(load_config(path, empty)["dry_run"], True)
        path.read_text.return_value = '{"dry_run": false, "user": "operator"}'
        self.assertIs(load_config(path, empty)["dry_run"], False)
        self.assertEqual(load_config(path, empty)["user"], "operator")

    def test_ros_workspaces_default_empty_and_keep_only_text(self):
        path = Mock(spec=Path)
        empty = Mock(spec=Path)
        empty.read_text.return_value = "{}"
        path.read_text.return_value = "{}"
        self.assertEqual(load_config(path, empty)["ros_workspaces"], [])
        path.read_text.return_value = '{"ros_workspaces": "~/ws"}'
        self.assertEqual(load_config(path, empty)["ros_workspaces"], [])
        path.read_text.return_value = '{"ros_workspaces": ["~/ws", 3, " ", "../px4_ws"]}'
        self.assertEqual(load_config(path, empty)["ros_workspaces"], ["~/ws", "../px4_ws"])

    def temporary_file(self):
        fd, name = tempfile.mkstemp()
        os.close(fd)
        path = Path(name)
        self.addCleanup(path.unlink, missing_ok=True)
        return path

    def test_endpoint_only_overrides_connection_fields(self):
        path = self.temporary_file()
        save_endpoint("tester", "bench.local", path)
        self.assertEqual(json.loads(path.read_text()), {
            "ip": "bench.local", "user": "tester", "recent_ips": ["bench.local"]})
        path.write_text('{"user":"tester","ip":"bench.local","dry_run":false}')
        config = Mock(spec=Path)
        config.read_text.return_value = '{"user":"original","dry_run":true}'
        self.assertEqual(load_config(config, path)["user"], "tester")
        self.assertIs(load_config(config, path)["dry_run"], True)

    def test_recent_ips_keep_three_newest_first(self):
        path = self.temporary_file()
        for host in ("1.1.1.1", "2.2.2.2", "3.3.3.3", "4.4.4.4"):
            save_endpoint("rock", host, path)
        self.assertEqual(json.loads(path.read_text())["recent_ips"],
                         ["4.4.4.4", "3.3.3.3", "2.2.2.2"])

    def test_recent_ips_move_reused_ip_to_front_without_duplicates(self):
        path = self.temporary_file()
        for host in ("1.1.1.1", "2.2.2.2", "3.3.3.3", " 1.1.1.1 "):
            save_endpoint("rock", host, path)
        self.assertEqual(json.loads(path.read_text())["recent_ips"],
                         ["1.1.1.1", "3.3.3.3", "2.2.2.2"])

    def test_old_file_without_recent_ips_still_works(self):
        path = self.temporary_file()
        path.write_text('{"user": "tester", "ip": "old.local"}')
        empty = Mock(spec=Path)
        empty.read_text.return_value = "{}"
        # The old saved IP counts as the newest recent one.
        self.assertEqual(load_config(empty, path)["recent_ips"], ["old.local"])
        save_endpoint("tester", "new.local", path)
        self.assertEqual(json.loads(path.read_text())["recent_ips"],
                         ["new.local", "old.local"])

    def test_corrupt_recent_ips_are_ignored(self):
        path = self.temporary_file()
        empty = Mock(spec=Path)
        empty.read_text.return_value = "{}"
        for bad in ('"1.1.1.1"', "5", "null", "{}"):
            path.write_text('{"recent_ips": %s}' % bad)
            self.assertEqual(load_config(empty, path)["recent_ips"], [])
        path.write_text('{"recent_ips": ["1.1.1.1", 3, "", "  ", null, "2.2.2.2"]}')
        self.assertEqual(load_config(empty, path)["recent_ips"], ["1.1.1.1", "2.2.2.2"])
        save_endpoint("tester", "3.3.3.3", path)
        self.assertEqual(json.loads(path.read_text())["recent_ips"],
                         ["3.3.3.3", "1.1.1.1", "2.2.2.2"])

    def test_load_config_exposes_recent_ips_without_user_or_ip(self):
        path = self.temporary_file()
        path.write_text('{"recent_ips": ["5.5.5.5", "6.6.6.6"]}')
        config = Mock(spec=Path)
        config.read_text.return_value = '{"user":"original","ip":"9.9.9.9"}'
        settings = load_config(config, path)
        self.assertEqual(settings["recent_ips"], ["5.5.5.5", "6.6.6.6"])
        self.assertEqual(settings["ip"], "9.9.9.9")   # user/ip untouched

    def test_csv_round_trip_and_failed_export_preserves_previous_file(self):
        path = self.temporary_file()
        rows = [("bridge,one", "Up"), ("télémétrie", "=1+1")]
        export_csv(path, ["Container", "Status"], rows)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.reader(stream)), [
                ["Container", "Status"], ["bridge,one", "Up"], ["télémétrie", "'=1+1"]])
        def interrupted():
            yield rows[0]
            raise OSError("interrupted")
        before = path.read_bytes()
        with self.assertRaises(OSError):
            export_csv(path, ["Container", "Status"], interrupted())
        self.assertEqual(path.read_bytes(), before)

    def test_invalid_button_points_to_the_setting(self):
        path = Mock(spec=Path)
        path.read_text.return_value = json.dumps({"container_name": "test", "host_buttons": [{}]})
        with self.assertRaisesRegex(ValueError, r"host_buttons\[0\]"):
            load_commands(path)

    def test_configured_topic_command_is_one_bash_argument(self):
        config = json.loads(COMMANDS_FILE.read_text(encoding="utf-8"))
        command = topic_list_command(config)
        self.assertEqual(shlex.split(command), [
            "docker", "exec", "--", config["container_name"], "bash", "-ic", "ros2 topic list"])

    def test_only_unique_ros_names_are_returned(self):
        output = "bash: warning\n/Odometry\r\n /tf_static \n/Odometry\n/invalid name\n"
        self.assertEqual(topic_names(output), ["/Odometry", "/tf_static"])

    def test_foxglove_file_is_in_the_state_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
                self.assertEqual(foxglove_file(),
                                 Path(folder) / "OmniQuadGUI" / "foxglove.json")

    def test_foxglove_state_is_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "new" / "foxglove.json"      # folder is created
            save_foxglove_state(["/a", "/b", "/a", "", "bad"], "2026-12-01 10:00", ["/b"], ["/a", "/a", "x"],
                                 path=path)
            self.assertEqual(load_foxglove_state(path),
                             {"known_topics": ["/a", "/b"], "fetched": "2026-12-01 10:00",
                              "whitelist": ["/b"], "best_effort": ["/a"]})

    def test_foxglove_state_survives_missing_and_damaged_files(self):
        empty = {"known_topics": [], "fetched": "", "whitelist": [], "best_effort": []}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "foxglove.json"
            self.assertEqual(load_foxglove_state(path), empty)          # missing
            for text in ("{", "[1]", "null", '{"known_topics": "/a", "fetched": 5, "whitelist": {}}'):
                path.write_text(text, encoding="utf-8")
                self.assertEqual(load_foxglove_state(path), empty)
            path.write_text('{"known_topics": ["/a", 3, "", "x", "/a", "/b"], "fetched": "t"}',
                            encoding="utf-8")
            self.assertEqual(load_foxglove_state(path),
                             {"known_topics": ["/a", "/b"], "fetched": "t", "whitelist": [],
                              "best_effort": []})       # old file without the key


if __name__ == "__main__":
    unittest.main()
