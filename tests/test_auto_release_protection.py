import sys
import unittest
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt

from core.models import Project, Scenario
from ui.main_window import MainWindow


app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)


class TestAutoReleaseProtection(unittest.TestCase):
    """
    Verifies that the auto-release protection button in the execution options panel:
    1. Exists and is checkable with appropriate text/tooltip.
    2. Saves and loads state via config persistence.
    3. Automatically releases (unchecks) burn-in prevention and screensaver prevention
       when the scenario loop completes normally (reason='완료').
    4. Does not release protection if manual stop occurred or if the option is disabled.
    """

    @classmethod
    def setUpClass(cls):
        cls.win = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def test_01_button_exists_in_options_panel(self):
        """Verify btn_auto_release_on_finish is present in execution options panel and checkable."""
        self.assertTrue(hasattr(self.win, "btn_auto_release_on_finish"))
        self.assertTrue(hasattr(self.win, "chk_auto_release_on_finish"))
        btn = self.win.btn_auto_release_on_finish
        self.assertTrue(btn.isCheckable())
        self.assertIn("루프 종료 시 보호 해제", btn.text())
        self.assertTrue(self.win.options_toolbar.isAncestorOf(btn))

    def test_02_toggle_text_update(self):
        """Verify toggling button updates label between ON and OFF."""
        btn = self.win.btn_auto_release_on_finish
        btn.setChecked(True)
        self.assertIn("ON", btn.text())
        btn.setChecked(False)
        self.assertIn("OFF", btn.text())

    def test_03_config_persistence(self):
        """Verify auto_release_protection_on_finish config persistence."""
        btn = self.win.btn_auto_release_on_finish
        btn.setChecked(True)
        self.win._save_app_config()
        self.assertTrue(self.win._cached_config.get("auto_release_protection_on_finish", False))

        btn.setChecked(False)
        self.win._save_app_config()
        self.assertFalse(self.win._cached_config.get("auto_release_protection_on_finish", True))

    def test_04_auto_release_on_loop_completed(self):
        """When enabled, completing scenario loop (reason='완료') automatically releases burn-in & screensaver protection."""
        # Enable auto-release option
        self.win.btn_auto_release_on_finish.setChecked(True)

        # Turn ON both protections
        self.win.chk_anti_burn.setChecked(True)
        self.win.btn_prevent_screensaver.setChecked(True)
        self.assertTrue(self.win.chk_anti_burn.isChecked())
        self.assertTrue(self.win.btn_prevent_screensaver.isChecked())

        # Simulate runner finished with "완료"
        self.win._on_runner_finished("완료")

        # Both protections should now be automatically turned OFF
        self.assertFalse(self.win.chk_anti_burn.isChecked())
        self.assertFalse(self.win.btn_prevent_screensaver.isChecked())
        self.assertIn("OFF", self.win.btn_prevent_screensaver.text())

    def test_05_no_release_on_manual_stop(self):
        """When user manually clicks Stop (reason='정지됨'), protections should NOT be released."""
        self.win.btn_auto_release_on_finish.setChecked(True)
        self.win.chk_anti_burn.setChecked(True)
        self.win.btn_prevent_screensaver.setChecked(True)

        # Simulate manual stop
        self.win._on_runner_finished("정지됨")

        # Protections should remain ON
        self.assertTrue(self.win.chk_anti_burn.isChecked())
        self.assertTrue(self.win.btn_prevent_screensaver.isChecked())

    def test_06_no_release_when_option_disabled(self):
        """When auto-release option is OFF, completing loop should NOT release protections."""
        self.win.btn_auto_release_on_finish.setChecked(False)
        self.win.chk_anti_burn.setChecked(True)
        self.win.btn_prevent_screensaver.setChecked(True)

        self.win._on_runner_finished("완료")

        self.assertTrue(self.win.chk_anti_burn.isChecked())
        self.assertTrue(self.win.btn_prevent_screensaver.isChecked())


if __name__ == "__main__":
    unittest.main()
