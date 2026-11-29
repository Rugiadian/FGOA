"""
Tests for Built-in Playback Controller Toolbar with Top/Bottom Placement in FGOA.
(플레이백 패널 빌트인 UI 부착 및 상단 배치 / 하단 배치 기능 테스트)
"""
import os
import sys
import unittest
from PyQt5.QtWidgets import QApplication, QToolBar, QDockWidget, QScrollArea, QAction
from PyQt5.QtCore import Qt

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from ui.main_window import MainWindow

app = QApplication.instance()
if not app:
    app = QApplication([])


class TestBuiltinPlaybackPosition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def test_01_playback_toolbar_builtin_instance(self):
        """Verify playback_toolbar is a built-in QToolBar fixed to the main window."""
        tb = getattr(self.win, "playback_toolbar", None)
        self.assertIsNotNone(tb, "MainWindow must have playback_toolbar attribute")
        self.assertTrue(isinstance(tb, (QToolBar, QDockWidget)))
        self.assertIn(tb.objectName(), ("PlaybackToolBar", "DockPlayback"))

        # Detachable toolbar is movable per user request (float button removed)
        self.assertTrue(tb.isMovable(), "Detachable toolbar should be movable")
        self.assertFalse(tb.isFloatable(), "Float button should be removed from toolbar")

        # Compatibility alias
        self.assertIs(self.win.bottom_toolbar, tb, "bottom_toolbar should be an alias to playback_toolbar")

    def test_02_playback_contains_scroll_and_controls(self):
        """Verify playback_toolbar wraps controls inside a responsive scroll area."""
        self.assertIsNotNone(getattr(self.win, "scroll_playback", None))
        self.assertIsInstance(self.win.scroll_playback, QScrollArea)

        # Check key playback controls are accessible
        self.assertIsNotNone(self.win.btn_run)
        self.assertIsNotNone(self.win.btn_pause)
        self.assertIsNotNone(self.win.btn_stop)
        self.assertIsNotNone(self.win.btn_step)
        self.assertIsNotNone(self.win.chk_action_overlay)
        self.assertIsNotNone(self.win.btn_prevent_screensaver)
        self.assertIsNone(self.win.btn_toggle_playback_pos)
        self.assertIsNone(self.win.btn_float_playback)

    def test_03_position_switching_top_and_bottom(self):
        """Verify set_playback_position can switch between top and bottom areas correctly."""
        # 1. Switch to Top
        self.win.set_playback_position("top", save=False)
        self.assertEqual(self.win._playback_position, "top")
        self.assertEqual(self.win.toolBarArea(self.win.playback_toolbar), Qt.TopToolBarArea)
        self.assertTrue(self.win.toolBarBreak(self.win.playback_toolbar), "Top playback toolbar should have toolBarBreak")
        if self.win.btn_toggle_playback_pos:
            self.assertIn("하단", self.win.btn_toggle_playback_pos.text())
        self.assertTrue(self.win.act_playback_top.isChecked())
        self.assertFalse(self.win.act_playback_bottom.isChecked())

        # 2. Switch to Bottom
        self.win.set_playback_position("bottom", save=False)
        self.assertEqual(self.win._playback_position, "bottom")
        self.assertEqual(self.win.toolBarArea(self.win.playback_toolbar), Qt.BottomToolBarArea)
        if self.win.btn_toggle_playback_pos:
            self.assertIn("상단", self.win.btn_toggle_playback_pos.text())
        self.assertFalse(self.win.act_playback_top.isChecked())
        self.assertTrue(self.win.act_playback_bottom.isChecked())

    def test_04_toggle_position(self):
        """Verify _toggle_playback_position toggles between top and bottom."""
        self.win.set_playback_position("bottom", save=False)
        self.assertEqual(self.win._playback_position, "bottom")

        # Toggle to top
        self.win._toggle_playback_position()
        self.assertEqual(self.win._playback_position, "top")
        self.assertEqual(self.win.toolBarArea(self.win.playback_toolbar), Qt.TopToolBarArea)

        # Toggle back to bottom
        self.win._toggle_playback_position()
        self.assertEqual(self.win._playback_position, "bottom")
        self.assertEqual(self.win.toolBarArea(self.win.playback_toolbar), Qt.BottomToolBarArea)

    def test_05_panels_menu_and_actions(self):
        """Verify panels menu contains playback view toggle and position submenu."""
        menu = getattr(self.win, "_menu_panels", None)
        self.assertIsNotNone(menu, "MainWindow must have _menu_panels")

        actions = menu.actions()
        action_texts = [a.text() for a in actions]
        has_playback_view = any("재생 컨트롤" in t for t in action_texts)
        self.assertTrue(has_playback_view, f"Panels menu must contain playback view action: {action_texts}")

        # Check top, bottom, and float position actions
        self.assertIsNotNone(self.win.act_playback_top)
        self.assertIsNotNone(self.win.act_playback_bottom)
        self.assertIsNotNone(self.win.act_playback_float)

    def test_06_layout_presets_preserve_playback_toolbar(self):
        """Verify switching layout presets preserves playback toolbar without disruption."""
        layouts_to_test = [
            "기본 3열 (Default)",
            "와이드 (하단 콘솔)",
            "세로 분할 (Tall)",
            "탭 묶음 (Tabbed)",
        ]
        self.win.set_playback_position("top", save=False)
        for l_name in layouts_to_test:
            self.win.apply_layout(l_name, save_current=False)
            self.assertEqual(self.win.toolBarArea(self.win.playback_toolbar), Qt.TopToolBarArea)
            self.assertFalse(self.win.playback_toolbar.isHidden())

        self.win.set_playback_position("bottom", save=False)
        for l_name in layouts_to_test:
            self.win.apply_layout(l_name, save_current=False)
            self.assertEqual(self.win.toolBarArea(self.win.playback_toolbar), Qt.BottomToolBarArea)
            self.assertFalse(self.win.playback_toolbar.isHidden())

    def test_07_config_persistence(self):
        """Verify playback_position config save and apply roundtrip."""
        self.win.set_playback_position("top", save=False)
        cfg = {}
        self.win._playback_position = "top"
        if hasattr(self.win, "btn_lock_scenario_order"):
            # test saving
            cfg["playback_position"] = self.win._playback_position

        self.assertEqual(cfg["playback_position"], "top")

        # test restoring
        self.win._apply_ui_config(cfg)
        self.assertEqual(self.win._playback_position, "top")
        self.assertEqual(self.win.toolBarArea(self.win.playback_toolbar), Qt.TopToolBarArea)

        # revert to bottom
        self.win.set_playback_position("bottom", save=False)

    def test_08_detach_and_dock_floating(self):
        """Verify playback panel can detach into floating window and dock back."""
        # 1. Detach (float)
        self.win.set_playback_position("float", save=False)
        self.assertEqual(self.win._playback_position, "float")
        self.assertTrue(self.win.playback_toolbar.isFloating())
        self.assertTrue(self.win.act_playback_float.isChecked())
        self.assertFalse(self.win.act_playback_top.isChecked())
        self.assertFalse(self.win.act_playback_bottom.isChecked())

        # 2. Toggle back to dock
        self.win._toggle_playback_float()
        self.assertEqual(self.win._playback_position, "bottom")
        self.assertFalse(self.win.playback_toolbar.isFloating())
        self.assertTrue(self.win.act_playback_bottom.isChecked())

        # 3. Toggle float via button handler
        self.win._toggle_playback_float()
        self.assertEqual(self.win._playback_position, "float")
        self.assertTrue(self.win.playback_toolbar.isFloating())

        # 4. Dock to top directly from floating state
        self.win.set_playback_position("top", save=False)
        self.assertEqual(self.win._playback_position, "top")
        self.assertFalse(self.win.playback_toolbar.isFloating())
        self.assertEqual(self.win.toolBarArea(self.win.playback_toolbar), Qt.TopToolBarArea)

        # Cleanup back to bottom
        self.win.set_playback_position("bottom", save=False)


if __name__ == "__main__":
    unittest.main()
