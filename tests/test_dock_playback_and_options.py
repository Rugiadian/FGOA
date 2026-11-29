"""
Unit tests for QDockWidget-based Playback and Execution Options panels in FGOA.
Verifies that Playback and Options panels behave identically to other dock widgets
(Hierarchy, Inspector, Actions, Log), supporting docking, floating, splitting, tabifying,
and layout state persistence.
"""
import os
import sys
import unittest
from PyQt5.QtWidgets import QApplication, QDockWidget, QMainWindow
from PyQt5.QtCore import Qt, QByteArray

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from ui.main_window import MainWindow

app = QApplication.instance()
if not app:
    app = QApplication([])


class TestDockPlaybackAndOptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def test_01_dock_widget_instances_and_features(self):
        """Verify dock_playback and dock_options are QDockWidgets with standard dock features."""
        # dock_playback
        self.assertTrue(hasattr(self.win, "dock_playback"))
        self.assertIsInstance(self.win.dock_playback, QDockWidget)
        self.assertEqual(self.win.dock_playback.objectName(), "DockPlayback")
        features_p = self.win.dock_playback.features()
        self.assertTrue(bool(features_p & QDockWidget.DockWidgetMovable))
        self.assertFalse(bool(features_p & QDockWidget.DockWidgetFloatable))
        self.assertTrue(bool(features_p & QDockWidget.DockWidgetClosable))

        # dock_options
        self.assertTrue(hasattr(self.win, "dock_options"))
        self.assertIsInstance(self.win.dock_options, QDockWidget)
        self.assertEqual(self.win.dock_options.objectName(), "DockOptions")
        features_o = self.win.dock_options.features()
        self.assertTrue(bool(features_o & QDockWidget.DockWidgetMovable))
        self.assertFalse(bool(features_o & QDockWidget.DockWidgetFloatable))
        self.assertTrue(bool(features_o & QDockWidget.DockWidgetClosable))

    def test_02_floating_and_docking(self):
        """Verify panels can detach (float) and redock just like other dock panels."""
        # Both float buttons and pos buttons removed per user request
        self.assertIsNone(self.win.btn_toggle_playback_pos)
        self.assertIsNone(self.win.btn_float_playback)
        self.assertIsNone(self.win.btn_float_options)

        # 1. Playback floating
        self.win.dock_playback.setFloating(True)
        self.assertTrue(self.win.dock_playback.isFloating())
        self.win.dock_playback.setFloating(False)
        self.assertFalse(self.win.dock_playback.isFloating())

        # 2. Options floating
        self.win.dock_options.setFloating(True)
        self.assertTrue(self.win.dock_options.isFloating())
        self.win.dock_options.setFloating(False)
        self.assertFalse(self.win.dock_options.isFloating())

    def test_03_dock_area_repositioning(self):
        """Verify dock widgets can be docked to Top, Bottom, Left, or Right dock widget areas."""
        # Dock playback to Top
        self.win.addDockWidget(Qt.TopDockWidgetArea, self.win.dock_playback)
        self.assertEqual(self.win.dockWidgetArea(self.win.dock_playback), Qt.TopDockWidgetArea)

        # Dock playback to Bottom
        self.win.addDockWidget(Qt.BottomDockWidgetArea, self.win.dock_playback)
        self.assertEqual(self.win.dockWidgetArea(self.win.dock_playback), Qt.BottomDockWidgetArea)

        # Dock options to Top
        self.win.addDockWidget(Qt.TopDockWidgetArea, self.win.dock_options)
        self.assertEqual(self.win.dockWidgetArea(self.win.dock_options), Qt.TopDockWidgetArea)

        # Dock options to Bottom
        self.win.addDockWidget(Qt.BottomDockWidgetArea, self.win.dock_options)
        self.assertEqual(self.win.dockWidgetArea(self.win.dock_options), Qt.BottomDockWidgetArea)

    def test_04_tabify_and_split_with_other_docks(self):
        """Verify dock_playback can be tabified or split with other docks like dock_options or dock_log."""
        # Tabify playback and options
        self.win.tabifyDockWidget(self.win.dock_playback, self.win.dock_options)
        tabbed_list = self.win.tabifiedDockWidgets(self.win.dock_playback)
        self.assertIn(self.win.dock_options, tabbed_list)

        # Split horizontally
        self.win.splitDockWidget(self.win.dock_playback, self.win.dock_options, Qt.Horizontal)
        self.assertFalse(self.win.dock_playback.isFloating())
        self.assertFalse(self.win.dock_options.isFloating())

    def test_05_layout_state_save_and_restore(self):
        """Verify saveState and restoreState preserve playback and options dock positions."""
        # Arrange in bottom with horizontal split
        self.win.addDockWidget(Qt.BottomDockWidgetArea, self.win.dock_playback)
        self.win.addDockWidget(Qt.BottomDockWidgetArea, self.win.dock_options)
        self.win.splitDockWidget(self.win.dock_playback, self.win.dock_options, Qt.Horizontal)

        saved_state = self.win.saveState()
        self.assertIsInstance(saved_state, QByteArray)
        self.assertGreater(len(saved_state), 0)

        # Change positions: float both
        self.win.dock_playback.setFloating(True)
        self.win.dock_options.setFloating(True)
        self.assertTrue(self.win.dock_playback.isFloating())
        self.assertTrue(self.win.dock_options.isFloating())

        # Restore
        success = self.win.restoreState(saved_state)
        self.assertTrue(success)
        self.assertFalse(self.win.dock_playback.isFloating())
        self.assertFalse(self.win.dock_options.isFloating())
        self.assertEqual(self.win.dockWidgetArea(self.win.dock_playback), Qt.BottomDockWidgetArea)
        self.assertEqual(self.win.dockWidgetArea(self.win.dock_options), Qt.BottomDockWidgetArea)

    def test_06_panels_menu_toggle_view_actions(self):
        """Verify panels menu toggle view actions are present and toggle dock visibility."""
        act_p = self.win.dock_playback.toggleViewAction()
        self.assertIsNotNone(act_p)
        act_o = self.win.dock_options.toggleViewAction()
        self.assertIsNotNone(act_o)

        # Check toggle visibility
        self.assertFalse(self.win.dock_playback.isHidden())
        self.win.dock_playback.hide()
        self.assertTrue(self.win.dock_playback.isHidden())
        self.win.dock_playback.show()
        self.assertFalse(self.win.dock_playback.isHidden())


if __name__ == "__main__":
    unittest.main()
