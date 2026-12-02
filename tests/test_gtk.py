import os
import sys
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(sys.platform.startswith("linux") and os.getenv("DISPLAY"), "GTK display required")
class GtkDemoTests(unittest.TestCase):
    @staticmethod
    def close_app(app):
        if not app.closed:
            with patch("gtk_app.Gtk.main_quit"):
                app.on_main_window_closed(app.main_window, None)
        app.main_window.destroy()

    def test_external_stop_invalidates_shell_and_pending_topics(self):
        from gtk_app import OmniQuadApp
        app = OmniQuadApp(demo=True)
        self.addCleanup(self.close_app, app)
        app.on_enter_container(None)
        with patch.object(app, "run_ssh_background") as remote:
            app.on_list_topics(None)
            receive = remote.call_args.args[1]
        app.on_containers_result(True, 0, "other|Up\n")
        receive(True, 0, "/obsolete\n")
        self.assertFalse(app.inside_container_shell)
        self.assertFalse(app.list_topics_button.get_sensitive())
        self.assertFalse(app.enter_container_button.get_sensitive())
        self.assertFalse(app.topics_listbox.get_children())

    def test_shutdown_requires_a_successful_check_and_explicit_live_setting(self):
        from gtk_app import OmniQuadApp
        app = OmniQuadApp(demo=True)
        self.addCleanup(self.close_app, app)
        with patch.object(app, "run_shutdown_ssh") as shutdown, patch.object(app, "show_loud_warning") as warning:
            app.config["dry_run"] = False
            app.shutdown_verify_done(False, 1, "")
            app.shutdown_verify_done(True, 0, app.commands["container_name"])
            self.assertEqual(warning.call_count, 2)
            shutdown.assert_not_called()
            app.config["dry_run"] = True
            app.shutdown_verify_done(True, 0, "")
            shutdown.assert_not_called()

    def test_bridge_label_and_toggle_follow_the_container_state(self):
        from gtk_app import GLib, OmniQuadApp
        app = OmniQuadApp(demo=True)
        self.addCleanup(self.close_app, app)
        context = GLib.MainContext.default()

        def until(predicate):
            deadline = time.monotonic() + 3
            while not predicate() and time.monotonic() < deadline:
                context.iteration(False)
                time.sleep(0.002)
            self.assertTrue(predicate())

        def label_state():
            classes = app.bridge_status.get_style_context().list_classes()
            return [name for name in classes if name.startswith("oq-bridge-")]

        # Demo bridge runs: green label, the toggle offers "Stop".
        until(lambda: app.container_running is True and app.controls.get_sensitive())
        self.assertEqual(label_state(), ["oq-bridge-running"])
        self.assertEqual(app.bridge_toggle.get_visible_child_name(), "stop")
        # Stop it with the toggle (full safe sequence): red label, "Start".
        app.stop_bridge_button.clicked()
        until(lambda: app.container_running is False and app.controls.get_sensitive())
        self.assertEqual(label_state(), ["oq-bridge-stopped"])
        self.assertEqual(app.bridge_toggle.get_visible_child_name(), "start")
        self.assertTrue(app.start_bridge_button.get_sensitive())
        # A failed check: unknown state, and Start is not allowed blind.
        app.on_containers_result(False, 1, "boom")
        self.assertEqual(label_state(), ["oq-bridge-unknown"])
        self.assertFalse(app.start_bridge_button.get_sensitive())
        # The refresh button checks again (demo answer: still stopped).
        app.bridge_status.refresh_button.clicked()
        until(lambda: app.container_running is False)

    def test_local_bridge_card_works_without_the_drone(self):
        from gtk_app import GLib, OmniQuadApp
        from local_bridge import LocalBridge
        bridge = LocalBridge("fake_bridge", "sleep 30")
        bridge.ros_setup = ""
        self.addCleanup(bridge.stop, True)
        app = OmniQuadApp(demo=True, local_bridge=bridge)
        self.addCleanup(self.close_app, app)
        context = GLib.MainContext.default()

        def until(predicate):
            deadline = time.monotonic() + 8
            while not predicate() and time.monotonic() < deadline:
                context.iteration(False)
                time.sleep(0.002)
            self.assertTrue(predicate())

        self.assertEqual(app.local_toggle.get_visible_child_name(), "start")
        # Even with every DRONE control switched off, the local card works.
        app.set_drone_buttons_enabled(False)
        self.assertFalse(app.controls.get_sensitive())
        self.assertTrue(app.start_local_button.is_sensitive())
        app.start_local_button.clicked()
        until(lambda: bridge.is_running())
        self.assertEqual(app.local_toggle.get_visible_child_name(), "stop")
        app.stop_local_button.clicked()
        until(lambda: not bridge.is_running()
              and app.local_toggle.get_visible_child_name() == "start")
        self.assertIn("[foxglove] fake_bridge stopped.", app.log_buffer.get_text(
            *app.log_buffer.get_bounds(), False))

    def test_a_bridge_started_before_the_window_shows_stop(self):
        # The real startup order: main() starts the bridge, THEN the
        # window is built.  The card must offer "Stop" right away.
        from gtk_app import OmniQuadApp
        from local_bridge import LocalBridge
        bridge = LocalBridge("fake_bridge", "sleep 30")
        bridge.ros_setup = ""
        self.addCleanup(bridge.stop, True)
        bridge.start()
        app = OmniQuadApp(demo=True, local_bridge=bridge)
        self.addCleanup(self.close_app, app)
        self.assertEqual(app.local_toggle.get_visible_child_name(), "stop")
        self.assertIn("[foxglove] $ sleep 30", app.log_buffer.get_text(
            *app.log_buffer.get_bounds(), False))

    def test_refresh_checks_the_local_bridge(self):
        from gtk_app import GLib, OmniQuadApp
        from local_bridge import LocalBridge
        bridge = LocalBridge("fake_bridge", "sleep 30")
        bridge.ros_setup = ""
        self.addCleanup(bridge.stop, True)
        app = OmniQuadApp(demo=True, local_bridge=bridge)
        self.addCleanup(self.close_app, app)
        context = GLib.MainContext.default()

        def log():
            return app.log_buffer.get_text(*app.log_buffer.get_bounds(), False)

        def refresh_until(text):
            app.local_bridge_status.refresh_button.clicked()
            deadline = time.monotonic() + 8
            while text not in log() and time.monotonic() < deadline:
                context.iteration(False)
                time.sleep(0.002)
            self.assertIn(text, log())

        self.assertIsNotNone(app.local_bridge_status.refresh_button)
        refresh_until("[foxglove] fake_bridge is not running.")
        self.assertEqual(app.local_bridge_status.state_label.get_text(), "NOT RUNNING")
        bridge.start()
        refresh_until("[foxglove] fake_bridge is running (PID %d)." % bridge.process.pid)
        self.assertTrue(app.local_bridge_status.state_label.get_text().startswith("RUNNING ·"))
        # The rotor is gone again: the refresh button is back.
        self.assertEqual(app.local_bridge_status.action.get_visible_child_name(), "refresh")

    def test_login_ip_field_suggests_recent_ips(self):
        import json
        import tempfile
        import gtk_app
        # A temporary state folder: the real connection.json is never touched.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        state = os.path.join(folder.name, "OmniQuadGUI")
        os.makedirs(state)
        with open(os.path.join(state, "connection.json"), "w") as stream:
            json.dump({"user": "rock", "ip": "10.0.0.1",
                       "recent_ips": ["10.0.0.1", "10.0.0.2", "10.0.0.3"]}, stream)
        with patch.dict(os.environ, {"XDG_STATE_HOME": folder.name}), \
                patch("gtk_app.create_local_bridge"):
            app = gtk_app.OmniQuadApp(demo=False)
        # Closing the window must not call Gtk.main_quit (no main loop runs here).
        app.start_window.disconnect_by_func(gtk_app.Gtk.main_quit)
        self.addCleanup(app.start_window.destroy)
        # The field starts with the last used IP and offers all three.
        self.assertEqual(app.ip_entry.get_text(), "10.0.0.1")
        self.assertEqual([row[0] for row in app.ip_store],
                         ["10.0.0.1", "10.0.0.2", "10.0.0.3"])
        completion = app.ip_entry.get_completion()
        self.assertIs(completion.get_model(), app.ip_store)
        self.assertEqual(completion.get_minimum_key_length(), 0)
        # Emptying the field shows the suggestions; typing text does not.
        with patch.object(app, "show_ip_suggestions") as show:
            app.ip_entry.set_text("10.0")
            show.assert_not_called()
            app.ip_entry.set_text("")
            show.assert_called_once()

    def test_reconnect_opens_a_fresh_login(self):
        import gtk_app
        sessions = []
        real_app = gtk_app.OmniQuadApp

        def create(demo, **kwargs):
            app = real_app(demo=demo, **kwargs)
            sessions.append(app)
            def interact():
                if demo:
                    app.on_ssh_child_exited(app.terminal, 0)
                    app.reconnect_button.clicked()
                else:
                    app.start_window.close()
                return False
            gtk_app.GLib.idle_add(interact)
            return app

        # Never launch the real Foxglove bridge from a test.
        with patch("gtk_app.OmniQuadApp", side_effect=create), \
                patch("gtk_app.LocalBridge.start") as start_bridge:
            gtk_app.main(demo=True)
        start_bridge.assert_called_once()   # once per program, not per window
        self.assertEqual(len(sessions), 2)
        self.assertTrue(sessions[0].closed)
        self.assertFalse(sessions[1].demo_mode)
        self.assertEqual(sessions[1].password, "")

    @unittest.skipUnless(os.getenv("OMNIQUAD_TEST_SSH_CONFIG"), "requires isolated loopback SSH fixture")
    def test_real_ssh_login_and_multiplexed_command(self):
        from gtk_app import GLib, OmniQuadApp
        app = OmniQuadApp()
        app.user_entry.set_text("root")
        app.ip_entry.set_text("omni-loopback")
        app.password_entry.set_text("unused-with-test-key")
        context = GLib.MainContext.default()

        def wait_for(predicate):
            deadline = time.monotonic() + 18
            while not predicate() and time.monotonic() < deadline:
                context.iteration(False)
                time.sleep(0.005)
            self.assertTrue(predicate(), app.status_label.get_text())

        app.connect_button.clicked()
        wait_for(lambda: app.main_window is not None and app.controls.get_sensitive())
        self.assertTrue(os.path.exists(app.control_socket))
        self.addCleanup(self.close_app, app)
        answer = []
        command = "printf '%s' \"$SSH_CONNECTION\""
        app.run_ssh_background(command, lambda *args: answer.append(args))
        wait_for(lambda: bool(answer))
        self.assertEqual(answer[0][:2], (True, 0))
        self.assertEqual(answer[0][2].split()[0], "127.0.0.1")
        app.run_ssh_background(command, lambda *args: answer.append(args))
        wait_for(lambda: len(answer) == 2)
        self.assertEqual(answer[0], answer[1])
        app.type_in_terminal("exit")
        wait_for(lambda: app.session_ended)
        self.assertTrue(app.reconnect_button.get_visible())
        with patch("gtk_app.Gtk.main_quit"):
            app.on_main_window_closed(app.main_window, None)
        self.assertFalse(os.path.exists(app.ssh_tmp_dir))

    def test_demo_refresh_selection_and_disconnect(self):
        from gtk_app import GLib, Gtk, OmniQuadApp
        context = GLib.MainContext.default()

        def until(predicate):
            deadline = time.monotonic() + 3
            while not predicate() and time.monotonic() < deadline:
                context.iteration(False)
                time.sleep(0.002)
            self.assertTrue(predicate())

        with patch("gtk_app.subprocess.run", side_effect=AssertionError("unexpected SSH")):
            app = OmniQuadApp()
            app.user_entry.set_text(app.config["demo_user"])
            app.password_entry.set_text(app.config["demo_password"])
            app.connect_button.clicked()
            self.addCleanup(self.close_app, app)
            until(lambda: app.container_running is True)
            app.enter_container_button.clicked()
            app.list_topics_button.clicked()
            self.assertFalse(app.list_topics_button.get_sensitive())
            until(lambda: len(app.topics_listbox.get_children()) == 4)
            self.assertFalse(app.echo_selected_button.get_sensitive())
            app.topics_listbox.select_row(app.topics_listbox.get_row_at_index(0))
            self.assertEqual(app.selected_topic, "/Odometry")
            self.assertTrue(app.echo_selected_button.get_sensitive())
            app.topic_filter.set_text("LiVoX")
            self.assertEqual(app.selected_topic, "")
            visible = [row.get_child().get_text() for row in app.topics_listbox.get_children()
                       if row.get_child_visible()]
            self.assertEqual(visible, ["/livox/imu", "/livox/lidar"])
            with patch("gtk_app.Gtk.FileChooserDialog") as chooser, patch("gtk_app.export_csv") as export:
                chooser.return_value.run.return_value = Gtk.ResponseType.ACCEPT
                chooser.return_value.get_filename.return_value = "demo.csv"
                app.on_export_csv(None, "topics")
                export.assert_called_once_with("demo.csv", ("Topic",), [("/livox/imu",), ("/livox/lidar",)])
            app.topic_filter.set_text("")
            app.list_topics_button.clicked()
            until(lambda: not app.topics_request)
            self.assertFalse(app.echo_selected_button.get_sensitive())
            app.on_leave_container(None)
            until(lambda: not app.inside_container_shell)
            self.assertFalse(app.topics_listbox.get_children())
            app.on_ssh_child_exited(app.terminal, 0)
            app.set_drone_buttons_enabled(True)
            self.assertFalse(app.controls.get_sensitive())
            self.assertTrue(app.reconnect_button.get_visible())
            with patch("gtk_app.MAX_LOG_LINES", 3), patch("gtk_app.MAX_LOG_CHARS", 30):
                app.append_log("old\n" * 15 + "latest")
                buffer = app.log_buffer
                self.assertLessEqual(buffer.get_line_count(), 3)
                self.assertLessEqual(buffer.get_char_count(), 30)
                self.assertTrue(buffer.get_text(*buffer.get_bounds(), False).endswith("latest\n"))


class FakeBridge:
    """Stands in for LocalBridge: same API, never starts a program."""

    def __init__(self, whitelist=(), best_effort=()):
        self.name = "fake_bridge"
        self.best_effort_topics = list(best_effort)
        self.ros_setup = ""
        self.workspace_setups = []
        self.topic_whitelist = list(whitelist)
        self.recent_lines = []
        self.on_output = None
        self.on_state_changed = None
        self.stopping = False
        self.restarts = 0

    def is_running(self):
        return False

    def start(self):
        pass

    def stop(self, wait=False):
        pass

    def set_topic_whitelist(self, topics):
        self.topic_whitelist = list(topics)

    def set_best_effort_topics(self, topics):
        self.best_effort_topics = list(topics)

    def restart(self):
        self.restarts += 1


@unittest.skipUnless(sys.platform.startswith("linux") and os.getenv("DISPLAY"), "GTK display required")
class GtkTabsAndWhitelistTests(unittest.TestCase):
    def make_app(self, whitelist=(), known=("/Odometry", "/tf"), fetched="01 Jan 2026 10:00",
                 mavlink=None, best_effort=()):
        """A demo window with a fake bridge and a temporary state folder."""
        import tempfile
        from diagnostics import save_foxglove_state
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.dict(os.environ, {"XDG_STATE_HOME": folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        save_foxglove_state(list(known), fetched, list(whitelist), list(best_effort))
        import gtk_app
        from gtk_app import OmniQuadApp
        self.bridge = FakeBridge(whitelist, best_effort)
        commands = gtk_app.load_commands()
        if mavlink is not None:
            commands["mavlink"] = mavlink       # the real file has empty commands
        with patch("gtk_app.load_commands", return_value=commands):
            app = OmniQuadApp(demo=True, local_bridge=self.bridge)
        self.addCleanup(GtkDemoTests.close_app, app)
        return app

    @staticmethod
    def log(app):
        return app.log_buffer.get_text(*app.log_buffer.get_bounds(), False)

    @staticmethod
    def labels(app):
        return [check.get_label() for check in app.topic_checks.values()]

    def test_three_pages_and_drone_controls_stay_disabled_without_connection(self):
        app = self.make_app()
        names = [app.right_stack.child_get_property(child, "name") for child in app.right_stack.get_children()]
        self.assertEqual(names, ["drone", "foxglove", "mavlink"])
        app.set_drone_buttons_enabled(False)
        self.assertFalse(app.controls.get_sensitive())
        # The Foxglove page is not part of the drone controls.
        self.assertTrue(app.refresh_topics_button.get_sensitive())
        self.assertTrue(app.start_local_button.get_sensitive())

    def test_foxglove_tab_dot_follows_the_bridge_state(self):
        app = self.make_app()
        self.assertEqual(app.foxglove_dot_state, "stopped")
        self.assertEqual(app.foxglove_dot.get_tooltip_text(), "Foxglove bridge: stopped")
        # Bridge starts: the card updates, and so does the dot.
        self.bridge.is_running = lambda: True
        app.update_local_bridge_widgets()
        self.assertEqual(app.foxglove_dot_state, "running")
        self.assertEqual(app.foxglove_dot.get_tooltip_text(), "Foxglove bridge: running")
        # Stop in progress: amber.
        self.bridge.stopping = True
        app.update_local_bridge_widgets()
        self.assertEqual(app.foxglove_dot_state, "stopping")
        # Ended.
        self.bridge.stopping = False
        self.bridge.is_running = lambda: False
        app.update_local_bridge_widgets()
        self.assertEqual(app.foxglove_dot_state, "stopped")

    def test_tab_buttons_switch_the_pages(self):
        app = self.make_app()
        self.assertEqual(app.right_stack.get_visible_child_name(), "drone")
        app.tab_buttons["foxglove"].set_active(True)
        self.assertEqual(app.right_stack.get_visible_child_name(), "foxglove")
        app.tab_buttons["mavlink"].clicked()
        self.assertEqual(app.right_stack.get_visible_child_name(), "mavlink")
        # Changing the page from code moves the pressed button too.
        app.right_stack.set_visible_child_name("drone")
        self.assertTrue(app.tab_buttons["drone"].get_active())

    def test_no_dot_without_a_local_bridge_section(self):
        import gtk_app
        from gtk_app import OmniQuadApp
        commands = gtk_app.load_commands()
        commands.pop("local_bridge", None)
        with patch("gtk_app.load_commands", return_value=commands):
            app = OmniQuadApp(demo=True)
        self.addCleanup(GtkDemoTests.close_app, app)
        self.assertIsNone(app.local_bridge)
        self.assertIsNone(app.foxglove_dot)
        app.update_foxglove_tab_dot()          # must not fail
        app.tab_buttons["foxglove"].set_active(True)
        self.assertEqual(app.right_stack.get_visible_child_name(), "foxglove")

    def test_whitelist_card_shows_saved_topics_with_checks(self):
        app = self.make_app(whitelist=["/tf", "/gone"])
        self.assertEqual(app.fetched_label.get_text(), "Last fetched: 01 Jan 2026 10:00")
        self.assertEqual(self.labels(app), ["/Odometry", "/tf", "/gone (not seen in last fetch)"])
        self.assertEqual(app.checked_topics(), ["/tf", "/gone"])
        self.assertFalse(app.apply_whitelist_button.get_sensitive())

    def test_filter_select_all_and_clear(self):
        app = self.make_app(known=("/livox/imu", "/livox/lidar", "/tf"))
        app.whitelist_filter.set_text("LiVoX")
        app.on_whitelist_select_all(None)
        self.assertEqual(app.checked_topics(), ["/livox/imu", "/livox/lidar"])
        self.assertTrue(app.apply_whitelist_button.get_sensitive())
        app.on_whitelist_clear(None)
        self.assertEqual(app.checked_topics(), [])
        self.assertFalse(app.apply_whitelist_button.get_sensitive())

    def test_apply_is_sensitive_only_when_the_checks_changed(self):
        app = self.make_app(whitelist=["/tf"])
        self.assertFalse(app.apply_whitelist_button.get_sensitive())
        app.topic_checks["/Odometry"].set_active(True)
        self.assertTrue(app.apply_whitelist_button.get_sensitive())
        app.topic_checks["/Odometry"].set_active(False)
        self.assertFalse(app.apply_whitelist_button.get_sensitive())

    def test_apply_saves_updates_the_bridge_and_restarts_it(self):
        from diagnostics import load_foxglove_state
        app = self.make_app()
        # Clicking a check box alone saves nothing.
        app.topic_checks["/tf"].set_active(True)
        self.assertEqual(load_foxglove_state()["whitelist"], [])
        app.apply_whitelist_button.clicked()
        self.assertEqual(self.bridge.topic_whitelist, ["/tf"])
        self.assertEqual(self.bridge.restarts, 1)
        self.assertEqual(load_foxglove_state()["whitelist"], ["/tf"])
        self.assertIn("Foxglove bridge restarting with 1 whitelisted topic", self.log(app))
        self.assertFalse(app.apply_whitelist_button.get_sensitive())
        # Nothing checked: all topics.
        app.on_whitelist_clear(None)
        app.apply_whitelist_button.clicked()
        self.assertEqual(self.bridge.topic_whitelist, [])
        self.assertIn("Foxglove bridge restarting with all topics", self.log(app))

    def test_best_effort_boxes_exist_restore_and_are_applied(self):
        from diagnostics import load_foxglove_state
        app = self.make_app(best_effort=["/tf"])
        # One independent "Best effort" box per topic; the saved tick is restored.
        self.assertEqual(list(app.best_checks), ["/Odometry", "/tf"])
        self.assertEqual(app.best_effort_topics_ticked(), ["/tf"])
        self.assertEqual(app.checked_topics(), [])
        self.assertFalse(app.apply_whitelist_button.get_sensitive())
        # Ticking one makes Apply usable (even though the whitelist is unchanged).
        app.best_checks["/Odometry"].set_active(True)
        self.assertTrue(app.apply_whitelist_button.get_sensitive())
        self.assertEqual(load_foxglove_state()["best_effort"], ["/tf"])   # nothing saved yet
        app.apply_whitelist_button.clicked()
        self.assertEqual(self.bridge.best_effort_topics, ["/Odometry", "/tf"])
        self.assertEqual(self.bridge.topic_whitelist, [])
        self.assertEqual(self.bridge.restarts, 1)
        self.assertEqual(load_foxglove_state()["best_effort"], ["/Odometry", "/tf"])
        self.assertIn("Best effort topics: /Odometry, /tf", self.log(app))
        self.assertFalse(app.apply_whitelist_button.get_sensitive())
        # Unticking both and applying clears the list.
        for check in app.best_checks.values():
            check.set_active(False)
        app.apply_whitelist_button.clicked()
        self.assertEqual(self.bridge.best_effort_topics, [])

    def wait_for(self, predicate):
        from gtk_app import GLib
        context = GLib.MainContext.default()
        deadline = time.monotonic() + 3
        while not predicate() and time.monotonic() < deadline:
            context.iteration(False)
            time.sleep(0.002)
        self.assertTrue(predicate())

    def test_refresh_success_keeps_unapplied_checks_and_saves(self):
        from diagnostics import load_foxglove_state
        app = self.make_app(whitelist=["/tf"])
        app.topic_checks["/Odometry"].set_active(True)       # not applied yet
        with patch.object(app, "run_local_topic_list",
                          return_value=(True, "/Odometry\n/scan\n")) as runner:
            app.refresh_topics_button.clicked()
            self.assertFalse(app.refresh_topics_button.get_sensitive())
            self.wait_for(lambda: app.whitelist_request is None)
        runner.assert_called_once_with(self.bridge)
        self.assertEqual(self.labels(app), ["/Odometry", "/scan", "/tf (not seen in last fetch)"])
        self.assertEqual(app.checked_topics(), ["/Odometry", "/tf"])
        self.assertTrue(app.apply_whitelist_button.get_sensitive())
        self.assertTrue(app.refresh_topics_button.get_sensitive())
        saved = load_foxglove_state()
        self.assertEqual(saved["known_topics"], ["/Odometry", "/scan"])
        self.assertEqual(saved["whitelist"], ["/tf"])         # unchanged
        self.assertNotEqual(saved["fetched"], "01 Jan 2026 10:00")
        self.assertEqual(app.fetched_label.get_text(), "Last fetched: " + saved["fetched"])

    def test_refresh_failure_keeps_the_old_list(self):
        app = self.make_app()
        with patch.object(app, "run_local_topic_list", return_value=(False, "boom")):
            app.refresh_topics_button.clicked()
            self.wait_for(lambda: app.whitelist_request is None)
        self.assertEqual(self.labels(app), ["/Odometry", "/tf"])
        self.assertIn("No topics found. Is the drone on the same network", self.log(app))
        self.assertTrue(app.refresh_topics_button.get_sensitive())
        # Success without any topic name counts as a failure too.
        with patch.object(app, "run_local_topic_list", return_value=(True, "warning only\n")):
            app.refresh_topics_button.clicked()
            self.wait_for(lambda: app.whitelist_request is None)
        self.assertEqual(self.labels(app), ["/Odometry", "/tf"])

    def test_stale_refresh_result_is_ignored(self):
        app = self.make_app()
        app.whitelist_request = object()       # a newer refresh is running
        app.on_whitelist_topics_fetched(object(), True, "/new\n")
        self.assertEqual(self.labels(app), ["/Odometry", "/tf"])

    def test_demo_refresh_uses_a_fake_topic_list(self):
        app = self.make_app()
        with patch("gtk_app.subprocess.run", side_effect=AssertionError("no ros2 in demo")):
            app.refresh_topics_button.clicked()
            self.wait_for(lambda: app.whitelist_request is None)
        self.assertIn("/livox/lidar", self.labels(app))

    # ---- MAVLink tab ----
    MAVLINK = {"read_command": "cat /tmp/mavlink_out",
               "set_command": "echo {ip} > /tmp/mavlink_out", "port": 14550}

    def test_mavlink_not_configured(self):
        app = self.make_app(mavlink={"read_command": "", "set_command": "", "port": 14550})
        self.assertTrue(app.mavlink_unconfigured_label.get_visible())
        app.set_drone_buttons_enabled(True)
        self.assertFalse(app.mavlink_card.get_sensitive())
        self.assertTrue(app.controls.get_sensitive())      # does not block the group

    def test_mavlink_controls_follow_the_connection(self):
        app = self.make_app(mavlink=self.MAVLINK)
        self.assertFalse(app.mavlink_unconfigured_label.get_visible())
        app.set_drone_buttons_enabled(False)
        self.assertFalse(app.mavlink_card.get_sensitive())
        self.assertFalse(app.controls.get_sensitive())
        self.wait_for(lambda: app.container_running is True and app.controls.get_sensitive())
        self.assertTrue(app.mavlink_card.get_sensitive())
        app.on_ssh_child_exited(app.terminal, 0)
        self.assertFalse(app.mavlink_card.get_sensitive())

    def test_mavlink_demo_refresh_shows_the_example_ip(self):
        app = self.make_app(mavlink=self.MAVLINK)
        self.assertEqual(app.mavlink_current_label.get_text(), "Current output IP: unknown")
        app.mavlink_refresh_button.clicked()
        self.wait_for(lambda: app.mavlink_request is None)
        self.assertEqual(app.mavlink_current_label.get_text(), "Current output IP: 192.168.1.20")

    def test_mavlink_failed_read_says_unknown(self):
        app = self.make_app(mavlink=self.MAVLINK)
        with patch.object(app, "run_ssh_background",
                          side_effect=lambda cmd, done, **kw: done(False, 1, "")):
            app.mavlink_refresh_button.clicked()
        self.assertEqual(app.mavlink_current_label.get_text(), "Current output IP: unknown")
        self.assertIn("Could not read the MAVLink output IP", self.log(app))

    def test_mavlink_invalid_ip_shows_an_inline_error_and_runs_nothing(self):
        app = self.make_app(mavlink=self.MAVLINK)
        with patch.object(app, "run_ssh_background") as remote:
            app.mavlink_entry.set_text("999.1.1.1")
            app.mavlink_apply_button.clicked()
            remote.assert_not_called()
        self.assertTrue(app.mavlink_error_label.get_visible())
        self.assertIn("not a valid IPv4 address", app.mavlink_error_label.get_text())
        self.assertFalse(app.mavlink_confirm_box.get_visible())
        app.mavlink_entry.set_text("192.168.1.5")           # typing clears the error
        self.assertFalse(app.mavlink_error_label.get_visible())

    def test_mavlink_confirm_runs_the_set_command_then_refreshes(self):
        app = self.make_app(mavlink=self.MAVLINK)
        calls = []
        with patch.object(app, "run_ssh_background",
                          side_effect=lambda cmd, done, **kw: (calls.append(cmd), done(True, 0, "udp out 10.0.0.7:14550"))):
            app.mavlink_entry.set_text(" 10.0.0.7 ")
            app.mavlink_apply_button.clicked()
            # Nothing runs before the confirmation.
            self.assertEqual(calls, [])
            self.assertTrue(app.mavlink_confirm_box.get_visible())
            self.assertFalse(app.mavlink_apply_button.get_visible())
            self.assertIn("Do not change this during a flight", app.mavlink_confirm_text.get_text())
            app.on_mavlink_confirm(None)
        self.assertEqual(calls, ["echo 10.0.0.7 > /tmp/mavlink_out", "cat /tmp/mavlink_out"])
        self.assertIn("MAVLink output IP set to 10.0.0.7.", self.log(app))
        self.assertEqual(app.mavlink_current_label.get_text(), "Current output IP: 10.0.0.7")
        self.assertTrue(app.mavlink_apply_button.get_visible())
        self.assertFalse(app.mavlink_confirm_box.get_visible())

    def real_mode(self, app):
        """Pretend this is NOT the demo, so the real code path runs (ssh is faked)."""
        app.demo_mode = False
        app.password = "secret-pw"
        app.config["dry_run"] = False

    def confirm_ip(self, app, ip, fake):
        """Type an IP, click Apply, then confirm, with run_ssh_background faked."""
        with patch.object(app, "run_ssh_background", side_effect=fake):
            app.mavlink_entry.set_text(ip)
            app.mavlink_apply_button.clicked()
            app.on_mavlink_confirm(None)

    def test_mavlink_shipped_config_is_used_and_password_goes_on_stdin(self):
        app = self.make_app()           # the real commands.json
        self.assertFalse(app.mavlink_unconfigured_label.get_visible())
        self.real_mode(app)
        calls = []

        def fake(cmd, done, timeout_seconds=120, input_text=None):
            calls.append((cmd, input_text))
            done(True, 0, "10.0.0.7\n")
        self.confirm_ip(app, "10.0.0.7", fake)
        set_cmd, set_input = calls[0]
        self.assertTrue(set_cmd.startswith("sudo -S -p ''"))
        self.assertIn("Address=10.0.0.7/", set_cmd)
        self.assertEqual(set_input, "secret-pw\n")
        self.assertNotIn("secret-pw", set_cmd)
        self.assertNotIn("secret-pw", self.log(app))
        # The read afterwards needs no password.
        self.assertIsNone(calls[1][1])
        self.assertNotIn("did not take effect", self.log(app))

    def test_mavlink_dry_run_logs_and_runs_nothing(self):
        app = self.make_app()
        self.real_mode(app)
        app.config["dry_run"] = True
        with patch.object(app, "run_ssh_background") as remote:
            app.mavlink_entry.set_text("10.0.0.7")
            app.mavlink_apply_button.clicked()
            app.on_mavlink_confirm(None)
            remote.assert_not_called()
        self.assertIn("DRY RUN: would now run", self.log(app))
        self.assertIn("Address=10.0.0.7/", self.log(app))
        self.assertNotIn("secret-pw", self.log(app))

    def test_mavlink_warns_when_the_ip_did_not_change(self):
        app = self.make_app()
        self.real_mode(app)
        answers = iter([(True, 0, ""), (True, 0, "192.168.1.20\n")])

        def fake(cmd, done, **kw):
            done(*next(answers))
        self.confirm_ip(app, "10.0.0.7", fake)
        self.assertIn("The drone still reports 192.168.1.20: the change did not take effect",
                      self.log(app))

    def test_mavlink_wrong_sudo_password_message(self):
        app = self.make_app()
        self.real_mode(app)
        self.confirm_ip(app, "10.0.0.7", lambda cmd, done, **kw: done(
            False, 1, "sudo: 1 incorrect password attempt\n"))
        self.assertIn("The drone refused the password for sudo", self.log(app))

    def test_mavlink_cancel_runs_nothing(self):
        app = self.make_app(mavlink=self.MAVLINK)
        with patch.object(app, "run_ssh_background") as remote:
            app.mavlink_entry.set_text("10.0.0.7")
            app.mavlink_apply_button.clicked()
            app.on_mavlink_cancel(None)
            remote.assert_not_called()
        self.assertTrue(app.mavlink_apply_button.get_visible())

    def test_mavlink_demo_apply_changes_the_pretend_ip(self):
        app = self.make_app(mavlink=self.MAVLINK)
        app.mavlink_entry.set_text("10.0.0.7")
        app.mavlink_apply_button.clicked()
        app.on_mavlink_confirm(None)
        self.wait_for(lambda: app.mavlink_current_label.get_text().endswith("10.0.0.7"))

    def test_mavlink_use_this_pcs_ip_only_fills_the_entry(self):
        app = self.make_app(mavlink=self.MAVLINK)
        with patch("gtk_app.local_ip_towards", return_value="192.168.1.40"), \
                patch.object(app, "run_ssh_background") as remote:
            app.mavlink_pc_button.clicked()
            self.wait_for(lambda: app.mavlink_entry.get_text() == "192.168.1.40")
            remote.assert_not_called()
        self.assertFalse(app.mavlink_confirm_box.get_visible())
