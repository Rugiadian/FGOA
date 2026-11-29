import unittest
import time
from unittest.mock import MagicMock, patch
from PyQt5.QtWidgets import QApplication

from core.models import Project, Scenario, Action
from core.runner import WorkflowRunner


class TestMaxRuntimeAndIdleMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.project = Project(name="TestProj")
        # Add simple scenario
        scen = Scenario(id="scen_1", name="Step 1", step_number=1, actions=[
            Action(action_type="delay", delay_seconds=0.01)
        ])
        self.project.scenarios = [scen]
        self.project.loop_count = 0  # infinite loop

    def test_runner_initialization_with_max_runtime(self):
        runner = WorkflowRunner(self.project, hwnd=12345, max_runtime_seconds=120.0)
        self.assertEqual(runner.max_runtime_seconds, 120.0)
        self.assertEqual(runner.run_start_time, 0.0)
        self.assertEqual(runner.total_paused_duration, 0.0)

    def test_runner_set_max_runtime_dynamically(self):
        runner = WorkflowRunner(self.project, hwnd=12345, max_runtime_seconds=60.0)
        runner.set_max_runtime_seconds(300.0)
        self.assertEqual(runner.max_runtime_seconds, 300.0)
        runner.set_max_runtime_seconds(-10.0)
        self.assertEqual(runner.max_runtime_seconds, 0.0)

    def test_runner_elapsed_time_excluding_pause(self):
        runner = WorkflowRunner(self.project, hwnd=12345, max_runtime_seconds=10.0)
        base_time = 1000.0
        runner.loop_start_time = base_time
        runner.loop_paused_duration = 2.0

        with patch("time.time", return_value=base_time + 5.0):
            # 5s total - 2s paused = 3s elapsed
            self.assertAlmostEqual(runner._get_elapsed_loop_time(), 3.0, places=2)

        # While currently paused
        runner._is_paused = True
        runner._pause_start_time = base_time + 4.0
        with patch("time.time", return_value=base_time + 6.0):
            # 6s total - (2s previous paused + 2s current pause) = 2s elapsed
            self.assertAlmostEqual(runner._get_elapsed_loop_time(), 2.0, places=2)

    def test_runner_stops_when_single_loop_exceeds_limit(self):
        # 1 step has 0.15s delay, but loop limit is 0.05s -> single loop exceeds limit and stops
        scen = Scenario(id="scen_long", name="Long Step", step_number=1, post_delay_seconds=0.0, actions=[
            Action(action_type="delay", delay_seconds=0.15)
        ])
        self.project.scenarios = [scen]
        runner = WorkflowRunner(self.project, hwnd=12345, max_runtime_seconds=0.05)
        finished_reasons = []
        runner.sig_finished.connect(lambda r: finished_reasons.append(r))

        with patch("core.runner.WindowManager.get_window_info") as mock_win:
            mock_win.return_value = MagicMock(title="Mock Window", client_width=800, client_height=600)
            runner.start()
            runner.wait(3000)

        self.app.processEvents()
        self.assertFalse(runner.isRunning())
        self.assertTrue(len(finished_reasons) > 0)
        self.assertIn("시간 제한", finished_reasons[0])

    def test_runner_does_not_stop_if_each_loop_finishes_within_limit(self):
        """
        Verify user requirement: If loop limit is 0.15s, running 3 loops that each take ~0.02s
        must NOT stop due to timeout and must complete normally (time resets every loop iteration).
        """
        scen = Scenario(id="scen_fast", name="Fast Step", step_number=1, post_delay_seconds=0.01, actions=[
            Action(action_type="delay", delay_seconds=0.01)
        ])
        self.project.scenarios = [scen]
        self.project.loop_count = 3
        self.project.loop_delay_seconds = 0.0
        runner = WorkflowRunner(self.project, hwnd=12345, max_runtime_seconds=0.15)
        finished_reasons = []
        runner.sig_finished.connect(lambda r: finished_reasons.append(r))

        with patch("core.runner.WindowManager.get_window_info") as mock_win:
            mock_win.return_value = MagicMock(title="Mock Window", client_width=800, client_height=600)
            runner.start()
            runner.wait(4000)

        self.app.processEvents()
        self.assertFalse(runner.isRunning())
        self.assertTrue(len(finished_reasons) > 0)
        # Ended normally with "완료", not "시간 제한"
        self.assertEqual(finished_reasons[0], "완료")

    def test_sleep_interruptible_breaks_on_max_runtime_exceeded(self):
        runner = WorkflowRunner(self.project, hwnd=12345, max_runtime_seconds=0.05)
        runner._is_running = True
        runner.loop_start_time = time.time() - 0.1  # current loop already exceeded 0.05s

        res = runner.sleep_interruptible(1.0, abort_on_pause=True)
        self.assertFalse(res)
        self.assertFalse(runner._is_running)

    def test_idle_start_enables_anti_burn_and_screensaver(self):
        from ui.main_window import MainWindow

        win = MainWindow()
        # Ensure initial states
        win.chk_anti_burn.setChecked(False)
        win.btn_prevent_screensaver.setChecked(False)

        # Mock _on_start_all_execution to prevent actual playback launching
        with patch.object(win, "_on_start_all_execution") as mock_start_all:
            win._on_start_afk_execution()

            self.assertTrue(win.chk_anti_burn.isChecked())
            self.assertTrue(win.btn_prevent_screensaver.isChecked())
            mock_start_all.assert_called_once()

        win.close()

    def test_ui_max_runtime_controls_and_config(self):
        from ui.main_window import MainWindow

        with patch.object(MainWindow, "_load_app_config", return_value={}):
            win = MainWindow()

        # Verify widgets exist and placed in dock_playback
        self.assertTrue(hasattr(win, "chk_max_runtime"))
        self.assertTrue(hasattr(win, "spin_max_runtime_min"))
        self.assertTrue(hasattr(win, "btn_run_idle"))
        self.assertTrue(win.dock_playback.isAncestorOf(win.chk_max_runtime))
        self.assertTrue(win.dock_playback.isAncestorOf(win.spin_max_runtime_min))
        self.assertGreaterEqual(win.spin_max_runtime_min.minimumWidth(), 130)

        # Verify default values
        self.assertEqual(win.spin_max_runtime_min.value(), 20)
        self.assertFalse(win.chk_max_runtime.isChecked())

        # Test toggle log and state
        win.chk_max_runtime.setChecked(True)
        win.spin_max_runtime_min.setValue(45)

        # Test config save & load
        cfg = {}
        with patch("ui.main_window_parts.config_lifecycle.get_config_filepath", return_value="fgoa_config_test.json"), \
             patch("builtins.open", unittest.mock.mock_open()) as mock_file, \
             patch("json.dump") as mock_dump:
            win._save_app_config()
            self.assertTrue(mock_dump.called)
            saved_cfg = mock_dump.call_args[0][0]
            self.assertTrue(saved_cfg.get("max_runtime_enabled"))
            self.assertEqual(saved_cfg.get("max_runtime_minutes"), 45)

        # Test config apply
        test_cfg = {
            "max_runtime_enabled": True,
            "max_runtime_minutes": 30
        }
        win._apply_ui_config(test_cfg)
        self.assertTrue(win.chk_max_runtime.isChecked())
        self.assertEqual(win.spin_max_runtime_min.value(), 30)

        win.close()


if __name__ == "__main__":
    unittest.main()
