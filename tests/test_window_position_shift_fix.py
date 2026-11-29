import sys
import unittest
from unittest.mock import patch, MagicMock
from PyQt5.QtWidgets import QApplication, QWidget
from PyQt5.QtCore import Qt
import win32gui
import win32con

from core.input_controller import InputController


app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)


class TestWindowPositionShiftFix(unittest.TestCase):
    """
    Verifies that ensure_no_activate_style and remove_no_activate_style do not shift
    or displace target windows (e.g. Android emulators like MuMu, LDPlayer).
    Ensures SWP_FRAMECHANGED is never passed and defensive restoration is active.
    """

    def setUp(self):
        InputController._no_activate_styled_hwnds.clear()

    def tearDown(self):
        InputController._no_activate_styled_hwnds.clear()

    def test_swp_framechanged_is_not_passed(self):
        """Verify SWP_FRAMECHANGED (0x0020) is excluded from SetWindowPos flags to prevent WM_NCCALCSIZE margin shifts."""
        captured_flags = []

        def mock_set_pos(hwnd, insert_after, x, y, cx, cy, flags):
            captured_flags.append(flags)
            return 1

        with patch("core.input_controller.win32gui.IsWindow", return_value=True), \
             patch("core.input_controller.win32gui.GetAncestor", return_value=None), \
             patch("core.input_controller.win32gui.GetWindowLong", return_value=0), \
             patch("core.input_controller.win32gui.SetWindowLong") as mock_set_long, \
             patch("core.input_controller.win32gui.GetWindowRect", return_value=(100, 100, 500, 400)), \
             patch("core.input_controller.win32gui.SetWindowPos", side_effect=mock_set_pos):

            InputController.ensure_no_activate_style(99999)
            self.assertTrue(mock_set_long.called)
            self.assertTrue(len(captured_flags) > 0)
            for flag in captured_flags:
                self.assertEqual(flag & win32con.SWP_FRAMECHANGED, 0, "SWP_FRAMECHANGED must NOT be passed!")
                self.assertNotEqual(flag & win32con.SWP_NOMOVE, 0, "SWP_NOMOVE must be present!")
                self.assertNotEqual(flag & win32con.SWP_NOSIZE, 0, "SWP_NOSIZE must be present!")

        captured_flags.clear()
        with patch("core.input_controller.win32gui.IsWindow", return_value=True), \
             patch("core.input_controller.win32gui.GetAncestor", return_value=None), \
             patch("core.input_controller.win32gui.GetWindowLong", return_value=0x08000000), \
             patch("core.input_controller.win32gui.SetWindowLong") as mock_set_long, \
             patch("core.input_controller.win32gui.GetWindowRect", return_value=(100, 100, 500, 400)), \
             patch("core.input_controller.win32gui.SetWindowPos", side_effect=mock_set_pos), \
             patch("core.input_controller.ctypes.windll.user32.LockSetForegroundWindow"):

            InputController.remove_no_activate_style(99999)
            self.assertTrue(mock_set_long.called)
            self.assertTrue(len(captured_flags) > 0)
            for flag in captured_flags:
                self.assertEqual(flag & win32con.SWP_FRAMECHANGED, 0, "SWP_FRAMECHANGED must NOT be passed!")
                self.assertNotEqual(flag & win32con.SWP_NOMOVE, 0, "SWP_NOMOVE must be present!")
                self.assertNotEqual(flag & win32con.SWP_NOSIZE, 0, "SWP_NOSIZE must be present!")

    def test_defensive_restoration_if_shifted(self):
        """If target window shifted due to OS or emulator behavior, verify it is immediately restored to orig_rect."""
        calls = []

        def mock_set_pos(hwnd, insert_after, x, y, cx, cy, flags):
            calls.append((hwnd, x, y, cx, cy, flags))
            return 1

        # Simulate rect shift: initial is (100, 100, 500, 400), but after SetWindowLong it becomes (108, 100, 508, 400)
        rect_sequence = [(100, 100, 500, 400), (108, 100, 508, 400)]

        with patch("core.input_controller.win32gui.IsWindow", return_value=True), \
             patch("core.input_controller.win32gui.GetAncestor", return_value=None), \
             patch("core.input_controller.win32gui.GetWindowLong", return_value=0), \
             patch("core.input_controller.win32gui.SetWindowLong"), \
             patch("core.input_controller.win32gui.GetWindowRect", side_effect=rect_sequence), \
             patch("core.input_controller.win32gui.SetWindowPos", side_effect=mock_set_pos):

            InputController.ensure_no_activate_style(99999)
            # The second call must be the restoration call
            self.assertEqual(len(calls), 2)
            restore_call = calls[1]
            self.assertEqual(restore_call[1], 100, "X must be restored to orig_rect X (100)")
            self.assertEqual(restore_call[2], 100, "Y must be restored to orig_rect Y (100)")
            self.assertEqual(restore_call[3], 400, "Width must be restored to orig_rect W (400)")
            self.assertEqual(restore_call[4], 300, "Height must be restored to orig_rect H (300)")

    def test_repeated_ensure_and_remove_on_live_window(self):
        """Repeatedly calling ensure_no_activate_style and remove_no_activate_style on a live window preserves position."""
        win = QWidget()
        win.setWindowFlags(Qt.FramelessWindowHint)
        win.setGeometry(250, 250, 450, 350)
        win.show()
        QApplication.processEvents()

        hwnd = int(win.winId())
        initial_rect = win32gui.GetWindowRect(hwnd)

        for _ in range(5):
            InputController.ensure_no_activate_style(hwnd)
            QApplication.processEvents()
            self.assertEqual(win32gui.GetWindowRect(hwnd), initial_rect)

            InputController.remove_no_activate_style(hwnd)
            QApplication.processEvents()
            self.assertEqual(win32gui.GetWindowRect(hwnd), initial_rect)

        win.close()


if __name__ == "__main__":
    unittest.main()
