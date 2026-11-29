import sys
import unittest
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt

from ui.main_window import MainWindow


app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)


class TestLastLayoutAndDefaultSelection(unittest.TestCase):
    """
    Verifies that:
    1. The last used layout preset/state is remembered in config and re-applied on launch.
    2. The default layout selector button and menu exist and apply presets properly.
    3. Setting current layout as default persists across configurations.
    """

    @classmethod
    def setUpClass(cls):
        cls.win = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def test_01_default_layout_button_exists_with_menu(self):
        """Verify btn_default_layout exists in Row 2 toolbar and has dropdown menu."""
        self.assertTrue(hasattr(self.win, "btn_default_layout"))
        btn = self.win.btn_default_layout
        self.assertIn("기본 레이아웃", btn.text())
        menu = btn.menu()
        self.assertIsNotNone(menu, "btn_default_layout must have an attached dropdown menu")

        action_texts = [act.text() for act in menu.actions()]
        self.assertTrue(any("기본 레이아웃 즉시 복원" in t or "기본 3열" in t for t in action_texts))
        self.assertTrue(any("와이드" in t for t in action_texts))
        self.assertTrue(any("현재 레이아웃을 기본값으로 지정" in t for t in action_texts))

    def test_02_select_default_layout_action(self):
        """Verify _on_select_default_layout applies default layout and updates combo."""
        # Switch to wide first
        self.win.apply_layout("와이드 (하단 콘솔)", save_current=True)
        self.assertEqual(self.win.current_layout_name, "와이드 (하단 콘솔)")
        self.assertEqual(self.win.combo_layout.currentText(), "와이드 (하단 콘솔)")

        # Call _on_select_default_layout
        self.win._on_select_default_layout("기본 3열 (Default)")
        self.assertEqual(self.win.current_layout_name, "기본 3열 (Default)")
        self.assertEqual(self.win.combo_layout.currentText(), "기본 3열 (Default)")

    def test_03_set_current_as_default_layout(self):
        """Verify _set_current_as_default_layout sets and persists default_layout_name."""
        self.win.apply_layout("세로 분할 (Tall)", save_current=True)
        self.win._set_current_as_default_layout()
        self.assertEqual(self.win.default_layout_name, "세로 분할 (Tall)")

        # Verify config saved it
        self.win._save_app_config()
        self.assertEqual(self.win._cached_config.get("default_layout_name"), "세로 분할 (Tall)")

        # Reset back to default 3 column
        self.win._on_select_default_layout("기본 3열 (Default)")
        self.win._set_current_as_default_layout()
        self.assertEqual(self.win.default_layout_name, "기본 3열 (Default)")

    def test_04_last_layout_remembered_and_reapplied_on_launch(self):
        """Verify that when a layout is applied, layout_name is saved and restored on next MainWindow init."""
        # Set layout to Tabbed
        target_preset = "탭 묶음 (Tabbed)"
        self.win.apply_layout(target_preset, save_current=True)
        self.assertEqual(self.win._cached_config.get("layout_name"), target_preset)

        # Simulate fresh load in a new window
        win2 = MainWindow()
        try:
            self.assertEqual(win2.current_layout_name, target_preset)
            self.assertEqual(win2.combo_layout.currentText(), target_preset)
        finally:
            win2.close()

        # Restore original window to Default 3-column
        self.win.apply_layout("기본 3열 (Default)", save_current=True)

    def test_05_combo_layout_items_contain_set_default(self):
        """Verify combo_layout has '현재 레이아웃을 기본값으로 지정' option."""
        combo = self.win.combo_layout
        items = [combo.itemText(i) for i in range(combo.count())]
        self.assertTrue(any("기본값으로 지정" in it for it in items))

    def test_06_playback_and_options_docks_layout_persistence(self):
        """Verify that dock_playback and dock_options positions and floating state persist on launch."""
        # Set playback to Top and float options
        self.win.set_playback_position("top")
        self.win.dock_options.setFloating(True)
        self.win._save_app_config()

        # Simulate launching a new window
        win_test = MainWindow()
        try:
            self.assertEqual(win_test.dockWidgetArea(win_test.dock_playback), Qt.TopDockWidgetArea)
            self.assertTrue(win_test.dock_options.isFloating())
            self.assertEqual(win_test._playback_position, "top")
            self.assertEqual(win_test._options_position, "float")
        finally:
            win_test.close()

        # Restore playback and options to bottom
        self.win.set_playback_position("bottom")
        self.win.set_options_position("bottom")
        self.win._save_app_config()


if __name__ == "__main__":
    unittest.main()
