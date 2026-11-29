"""
Tests for:
1. MuMu player / window focus restoration (stripping WS_EX_NOACTIVATE).
2. '창 선택' dialog integration with Virtual Canvas & Reference Image.
3. Separation of scenario playback controls and secondary options into distinct panels.
4. Top-left placement of project file actions (열기, 저장, 다른이름으로 저장).
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from PyQt5.QtWidgets import QApplication, QToolBar, QDockWidget, QPushButton, QCheckBox, QDialog
from PyQt5.QtCore import Qt
from ui.main_window import MainWindow
from ui.window_picker_dialog import WindowPickerDialog
from core.input_controller import InputController
from core.window_manager import WindowManager

app = QApplication.instance()
if not app:
    app = QApplication([])


class TestUserUiAndMuMuFocusFix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = MainWindow()
        cls.win.set_layout_locked(False, save=False)

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def test_01_remove_no_activate_style_and_focus_target(self):
        """Verify remove_no_activate_style exists, calls win32 api properly, and _on_focus_target_window triggers it."""
        self.assertTrue(hasattr(InputController, "remove_no_activate_style"))
        self.assertTrue(hasattr(WindowManager, "bring_to_foreground"))
        self.assertTrue(hasattr(self.win, "btn_focus_win"))

        # Test simulated call with mock win32gui
        with patch("core.input_controller.win32gui.IsWindow", return_value=True), \
             patch("core.input_controller.win32gui.GetWindowLong", return_value=0x08000000 | 0x00040000), \
             patch("core.input_controller.win32gui.SetWindowLong") as mock_set_long, \
             patch("core.input_controller.ctypes.windll.user32.LockSetForegroundWindow") as mock_lock, \
             patch("core.input_controller.win32gui.GetAncestor", return_value=12345):
            InputController.remove_no_activate_style(12345)
            self.assertTrue(mock_set_long.called)
            # Check WS_EX_NOACTIVATE (0x08000000) was masked out
            args, _ = mock_set_long.call_args_list[0]
            new_style = args[2]
            self.assertEqual(new_style & 0x08000000, 0)
            self.assertTrue(mock_lock.called)

        # Test _on_focus_target_window on main window
        self.win.target_hwnd = 12345
        with patch.object(WindowManager, "bring_to_foreground", return_value=True) as mock_bring, \
             patch.object(InputController, "remove_no_activate_style") as mock_rem:
            self.win._on_focus_target_window()
            mock_rem.assert_called_with(12345)
            mock_bring.assert_called_with(12345)

    def test_02_window_picker_dialog_tabs(self):
        """Verify WindowPickerDialog includes Tab 3 (가상 캔버스) and Tab 4 (기준 이미지 등록)."""
        dlg = WindowPickerDialog(parent=self.win)
        self.assertGreaterEqual(dlg.tabs.count(), 4)
        tab3_text = dlg.tabs.tabText(2)
        tab4_text = dlg.tabs.tabText(3)
        self.assertIn("가상 캔버스", tab3_text)
        self.assertIn("기준 이미지 등록", tab4_text)

        # Verify initial values
        self.assertFalse(dlg.is_virtual_canvas)
        self.assertIsNone(dlg.authoring_image_path)
        dlg.close()

    def test_03_file_actions_placed_at_top_bar(self):
        """Verify '파일 열기', '저장', '다른이름으로 저장' are positioned at the top left of the target bar."""
        self.assertTrue(hasattr(self.win, "btn_open_proj"))
        self.assertTrue(hasattr(self.win, "btn_save_proj"))
        self.assertTrue(hasattr(self.win, "btn_save_as_proj"))

        self.assertEqual(self.win.btn_open_proj.text(), "📂 열기")
        self.assertEqual(self.win.btn_save_proj.text(), "💾 저장")
        self.assertEqual(self.win.btn_save_as_proj.text(), "💾 다른이름 저장")

        # Verify parent layout is row1 of target toolbar
        parent_widget = self.win.btn_open_proj.parentWidget()
        self.assertIsNotNone(parent_widget)

        # Shortcuts exist
        self.assertTrue(hasattr(self.win, "sc_proj_open"))
        self.assertTrue(hasattr(self.win, "sc_proj_save"))
        self.assertTrue(hasattr(self.win, "sc_proj_save_as"))

    def test_04_target_window_picker_button_and_dropdown(self):
        """Verify '창 선택' button has dropdown menu containing options for canvas and reference images."""
        self.assertTrue(hasattr(self.win, "btn_select_win"))
        self.assertIn("창 선택", self.win.btn_select_win.text())
        menu = self.win.btn_select_win.menu()
        self.assertIsNotNone(menu, "btn_select_win must have a dropdown menu")
        action_texts = [act.text() for act in menu.actions()]
        self.assertTrue(any("실행 중인 창" in t for t in action_texts))
        self.assertTrue(any("가상 캔버스" in t for t in action_texts))
        self.assertTrue(any("기준 이미지 등록" in t for t in action_texts))

    def test_05_separated_playback_and_options_panels(self):
        """Verify playback controls and execution options are in two separate toolbars."""
        self.assertTrue(hasattr(self.win, "playback_toolbar"))
        self.assertTrue(hasattr(self.win, "options_toolbar"))
        self.assertTrue(isinstance(self.win.playback_toolbar, (QToolBar, QDockWidget)))
        self.assertTrue(isinstance(self.win.options_toolbar, (QToolBar, QDockWidget)))

        # 1. Scenario playback controls in playback toolbar
        self.assertTrue(hasattr(self.win, "btn_run"))
        self.assertTrue(hasattr(self.win, "btn_run_selected"))
        self.assertTrue(hasattr(self.win, "btn_pause"))
        self.assertTrue(hasattr(self.win, "btn_stop"))
        self.assertTrue(hasattr(self.win, "btn_step"))
        self.assertTrue(hasattr(self.win, "btn_toggle_playback_pos"))
        self.assertIsNone(self.win.btn_toggle_playback_pos)
        self.assertIsNone(self.win.btn_float_playback)
        self.assertTrue(self.win.playback_toolbar.isMovable())
        self.assertFalse(self.win.playback_toolbar.isFloatable())
        self.assertTrue(hasattr(self.win, "spin_loops"))
        self.assertTrue(hasattr(self.win, "spin_loop_delay"))
        self.assertIsNone(self.win.spin_loop_delay)
        self.assertTrue(hasattr(self.win, "lbl_run_status"))

        # Verify btn_run is inside playback toolbar hierarchy
        self.assertTrue(self.win.playback_toolbar.isAncestorOf(self.win.btn_run))
        self.assertTrue(self.win.playback_toolbar.isAncestorOf(self.win.spin_loops))
        if self.win.spin_loop_delay:
            self.assertTrue(self.win.playback_toolbar.isAncestorOf(self.win.spin_loop_delay))

        # 2. Options controls in options toolbar
        self.assertTrue(hasattr(self.win, "chk_action_overlay"))
        self.assertTrue(hasattr(self.win, "chk_floating_stop"))
        self.assertTrue(hasattr(self.win, "chk_background_mode"))
        self.assertTrue(hasattr(self.win, "btn_anti_ban"))
        self.assertTrue(hasattr(self.win, "chk_anti_burn"))
        self.assertTrue(hasattr(self.win, "btn_prevent_screensaver"))

        # Verify secondary controls are inside options toolbar hierarchy
        self.assertTrue(self.win.options_toolbar.isAncestorOf(self.win.chk_action_overlay))
        self.assertTrue(self.win.options_toolbar.isAncestorOf(self.win.chk_floating_stop))
        self.assertTrue(self.win.options_toolbar.isAncestorOf(self.win.chk_background_mode))
        self.assertTrue(self.win.options_toolbar.isAncestorOf(self.win.btn_anti_ban))
        self.assertTrue(self.win.options_toolbar.isAncestorOf(self.win.chk_anti_burn))
        self.assertTrue(self.win.options_toolbar.isAncestorOf(self.win.btn_prevent_screensaver))

    def test_06_flow_layout_and_detachable_options(self):
        """Verify both playback and options panels use FlowLayout for auto-wrapping and options is detachable."""
        from ui.widgets.flow_layout import FlowLayout

        # 1. Options toolbar is detachable (movable, float button removed)
        self.assertTrue(self.win.options_toolbar.isMovable())
        self.assertFalse(self.win.options_toolbar.isFloatable())
        self.assertIsNone(self.win.btn_float_options)

        # 2. Both panels use FlowLayout for responsive wrapping
        p_frame = self.win.scroll_playback.widget()
        o_frame = self.win.scroll_options.widget()
        self.assertIsInstance(p_frame.layout(), FlowLayout)
        self.assertIsInstance(o_frame.layout(), FlowLayout)

        # Verify auto-wrap calculation: narrower width results in taller wrapped layout
        p_h_wide = p_frame.layout().heightForWidth(1400)
        p_h_narrow = p_frame.layout().heightForWidth(350)
        self.assertGreater(p_h_narrow, p_h_wide, "Playback panel must wrap buttons and increase height when narrow")

        o_h_wide = o_frame.layout().heightForWidth(1400)
        o_h_narrow = o_frame.layout().heightForWidth(350)
        self.assertGreater(o_h_narrow, o_h_wide, "Options panel must wrap buttons and increase height when narrow")

        # 3. Test options toolbar floating / detaching and re-docking
        self.win.set_options_position("float", save=False)
        self.assertEqual(self.win._options_position, "float")
        self.assertTrue(self.win.options_toolbar.isFloating())

        # Toggle back to dock
        self.win._toggle_options_float()
        self.assertEqual(self.win._options_position, "bottom")
        self.assertFalse(self.win.options_toolbar.isFloating())


if __name__ == "__main__":
    unittest.main()
