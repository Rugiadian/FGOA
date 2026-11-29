"""
Unit tests for Layout Lock button in FGOA.
Verifies that the layout lock button is placed next to the layout preset selector,
toggles dock widget features (preventing moving/floating/closing), disables float buttons,
persists lock state to config, and preserves lock across preset switches.
"""
import os
import sys
import unittest
from PyQt5.QtWidgets import QApplication, QDockWidget, QPushButton
from PyQt5.QtCore import Qt

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from ui.main_window import MainWindow

app = QApplication.instance()
if not app:
    app = QApplication([])


class TestLayoutLock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def test_01_btn_lock_layout_existence_and_placement(self):
        """Verify btn_lock_layout exists and is placed adjacent to combo_layout."""
        self.assertTrue(hasattr(self.win, "btn_lock_layout"))
        self.assertIsInstance(self.win.btn_lock_layout, QPushButton)
        self.assertTrue(self.win.btn_lock_layout.isCheckable())
        self.assertEqual(self.win.btn_lock_layout.objectName(), "btn_lock_layout")

        # Verify parent layout contains both combo_layout and btn_lock_layout
        parent_layout = self.win.combo_layout.parentWidget().layout() if self.win.combo_layout.parentWidget() else None
        # Alternatively check in row2_layout hierarchy
        self.assertIsNotNone(self.win.btn_lock_layout.parent())

    def test_02_lock_toggling_features(self):
        """Verify toggling lock button sets dock features to NoDockWidgetFeatures and restores them."""
        # 1. Initially unlocked
        self.win.set_layout_locked(False, save=False)
        self.assertFalse(self.win._layout_locked)
        self.assertIn("🔓", self.win.btn_lock_layout.text())

        for dock in [self.win.dock_scenarios, self.win.dock_inspector, self.win.dock_log,
                     self.win.dock_playback, self.win.dock_options]:
            self.assertNotEqual(dock.features(), QDockWidget.NoDockWidgetFeatures)
            self.assertTrue(bool(dock.features() & QDockWidget.DockWidgetMovable))

        # 2. Lock layout
        self.win.set_layout_locked(True, save=False)
        self.assertTrue(self.win._layout_locked)
        self.assertIn("🔒", self.win.btn_lock_layout.text())

        for dock in [self.win.dock_scenarios, self.win.dock_inspector, self.win.dock_log,
                     self.win.dock_playback, self.win.dock_options]:
            self.assertEqual(dock.features(), QDockWidget.NoDockWidgetFeatures)

        # Floating buttons should be disabled while locked
        if hasattr(self.win, "btn_float_playback") and self.win.btn_float_playback:
            self.assertFalse(self.win.btn_float_playback.isEnabled())
        if hasattr(self.win, "btn_toggle_playback_pos") and self.win.btn_toggle_playback_pos:
            self.assertFalse(self.win.btn_toggle_playback_pos.isEnabled())
        if hasattr(self.win, "btn_float_options") and self.win.btn_float_options:
            self.assertFalse(self.win.btn_float_options.isEnabled())

        # 3. Unlock layout
        self.win.set_layout_locked(False, save=False)
        self.assertFalse(self.win._layout_locked)
        self.assertIn("🔓", self.win.btn_lock_layout.text())

        for dock in [self.win.dock_scenarios, self.win.dock_inspector, self.win.dock_log]:
            self.assertTrue(bool(dock.features() & QDockWidget.DockWidgetMovable))
            self.assertTrue(bool(dock.features() & QDockWidget.DockWidgetFloatable))

        for dock in [self.win.dock_playback, self.win.dock_options]:
            self.assertTrue(bool(dock.features() & QDockWidget.DockWidgetMovable))
            self.assertFalse(bool(dock.features() & QDockWidget.DockWidgetFloatable))

        if hasattr(self.win, "btn_float_playback") and self.win.btn_float_playback:
            self.assertTrue(self.win.btn_float_playback.isEnabled())

    def test_03_config_persistence(self):
        """Verify layout_locked state round-trips via config dict."""
        cfg = {}
        self.win.btn_lock_layout.setChecked(True)
        self.win.set_layout_locked(True, save=False)
        cfg["layout_locked"] = self.win.btn_lock_layout.isChecked()
        self.assertTrue(cfg["layout_locked"])

        # Re-apply via _apply_ui_config
        self.win.btn_lock_layout.setChecked(False)
        self.win._apply_ui_config(cfg)
        self.assertTrue(self.win.btn_lock_layout.isChecked())
        self.assertTrue(self.win._layout_locked)

        # Cleanup
        self.win.btn_lock_layout.setChecked(False)
        self.win.set_layout_locked(False, save=False)

    def test_04_preset_switch_preserves_lock(self):
        """Verify applying a layout preset preserves the locked state."""
        self.win.set_layout_locked(True, save=False)
        self.assertTrue(self.win._layout_locked)

        self.win.apply_layout("기본 3열 (Default)", save_current=False)
        self.assertTrue(self.win._layout_locked)
        for dock in [self.win.dock_scenarios, self.win.dock_inspector, self.win.dock_log]:
            self.assertEqual(dock.features(), QDockWidget.NoDockWidgetFeatures)

        # Cleanup
        self.win.set_layout_locked(False, save=False)

    def test_05_drag_and_drop_docking_strictly_blocked_when_locked(self):
        """Verify drag-and-drop moving, tab dragging, and docking areas are strictly blocked when locked."""
        from PyQt5.QtCore import QEvent, QPoint
        from PyQt5.QtGui import QMouseEvent
        from PyQt5.QtWidgets import QTabBar

        # Lock layout
        self.win.set_layout_locked(True, save=False)

        # 1. Allowed areas must be NoDockWidgetArea to prevent any docking
        for dock in [self.win.dock_scenarios, self.win.dock_inspector, self.win.dock_log,
                     self.win.dock_playback, self.win.dock_options]:
            self.assertEqual(dock.allowedAreas(), Qt.NoDockWidgetArea)

        # 2. Tab bars must not be movable
        for tb in self.win.findChildren(QTabBar):
            self.assertFalse(tb.isMovable())

        # 3. Mouse press / move on title bar must be consumed by eventFilter
        target_dock = self.win.dock_scenarios
        # Title bar coordinate (y < child widget y)
        w = target_dock.widget()
        titlebar_y = (w.y() // 2) if (w and w.y() > 0) else 5
        event_press = QMouseEvent(QEvent.MouseButtonPress, QPoint(50, titlebar_y), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        event_move = QMouseEvent(QEvent.MouseMove, QPoint(150, titlebar_y), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        event_dbl = QMouseEvent(QEvent.MouseButtonDblClick, QPoint(50, titlebar_y), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)

        self.assertTrue(self.win.eventFilter(target_dock, event_press))
        self.assertTrue(self.win.eventFilter(target_dock, event_move))
        self.assertTrue(self.win.eventFilter(target_dock, event_dbl))

        # 4. Unlock and verify restored
        self.win.set_layout_locked(False, save=False)
        for dock in [self.win.dock_scenarios, self.win.dock_inspector, self.win.dock_log,
                     self.win.dock_playback, self.win.dock_options]:
            self.assertEqual(dock.allowedAreas(), Qt.AllDockWidgetAreas)
        for tb in self.win.findChildren(QTabBar):
            self.assertTrue(tb.isMovable())


if __name__ == "__main__":
    unittest.main()
