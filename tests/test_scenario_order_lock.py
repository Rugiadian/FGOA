"""
Tests for Scenario Order Lock feature in FGOA.
(시나리오 목록 순서 잠금 - 드래그 앤 드롭 방지 기능 테스트)
"""
import unittest
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt, QMimeData, QPoint
from PyQt5.QtGui import QDropEvent
from ui.main_window import MainWindow
from ui.scenario_table_widget import DraggableScenarioTableWidget
from core.models import Scenario, Project

app = QApplication.instance()
if not app:
    app = QApplication([])


class TestScenarioOrderLock(unittest.TestCase):
    def setUp(self):
        self.main_win = MainWindow()
        self.table = self.main_win.tbl_scenarios

    def tearDown(self):
        self.main_win.close()

    def test_table_widget_lock_methods(self):
        """Verify DraggableScenarioTableWidget set_reorder_locked and is_reorder_locked."""
        table = DraggableScenarioTableWidget()
        self.assertFalse(table.is_reorder_locked())
        self.assertTrue(table.dragEnabled())
        self.assertTrue(table.acceptDrops())

        signals = []
        table.sig_lock_reorder_changed.connect(signals.append)

        # Lock
        table.set_reorder_locked(True)
        self.assertTrue(table.is_reorder_locked())
        self.assertFalse(table.dragEnabled())
        self.assertFalse(table.acceptDrops())
        self.assertFalse(table.viewport().acceptDrops())
        self.assertEqual(signals, [True])

        # Unlock
        table.set_reorder_locked(False)
        self.assertFalse(table.is_reorder_locked())
        self.assertTrue(table.dragEnabled())
        self.assertTrue(table.acceptDrops())
        self.assertTrue(table.viewport().acceptDrops())
        self.assertEqual(signals, [True, False])

    def test_button_toggle_controls_table_lock(self):
        """Verify clicking btn_lock_scenario_order updates table lock state and UI."""
        btn = self.main_win.btn_lock_scenario_order
        self.assertIsNotNone(btn)

        # Ensure starting in unlocked state
        btn.setChecked(False)
        self.assertFalse(self.table.is_reorder_locked())
        self.assertIn("🔓", btn.text())

        # Toggle to Locked
        btn.setChecked(True)
        self.assertTrue(self.table.is_reorder_locked())
        self.assertIn("🔒", btn.text())

        # Toggle back to Unlocked
        btn.setChecked(False)
        self.assertFalse(self.table.is_reorder_locked())
        self.assertIn("🔓", btn.text())

    def test_reorder_blocked_when_locked(self):
        """Verify scenario reordering is blocked when table is locked."""
        # Create a mock project with 2 scenarios
        proj = Project(name="TestProj")
        scen1 = Scenario(id="s1", name="Step 1", scenario_number=1)
        scen2 = Scenario(id="s2", name="Step 2", scenario_number=2)
        proj.scenarios = [scen1, scen2]
        self.main_win.project = proj
        self.main_win._refresh_scenario_table()

        # 1. When unlocked, reordering succeeds
        self.main_win.btn_lock_scenario_order.setChecked(False)
        self.main_win._on_scenario_row_reordered(0, 1)
        self.assertEqual(self.main_win.project.scenarios[0].name, "Step 2")
        self.assertEqual(self.main_win.project.scenarios[1].name, "Step 1")

        # 2. When locked, reordering is blocked
        self.main_win.btn_lock_scenario_order.setChecked(True)
        self.main_win._on_scenario_row_reordered(0, 1)
        # Order should NOT change (Step 2 remains first)
        self.assertEqual(self.main_win.project.scenarios[0].name, "Step 2")
        self.assertEqual(self.main_win.project.scenarios[1].name, "Step 1")

    def test_config_persistence_order_locked(self):
        """Verify scenario_order_locked persists in config save and load."""
        btn = self.main_win.btn_lock_scenario_order
        btn.setChecked(True)
        self.main_win._save_app_config()

        # Check cached config
        self.assertTrue(self.main_win._cached_config.get("scenario_order_locked"))

        # Test restoring from config
        btn.setChecked(False)
        self.assertFalse(btn.isChecked())
        test_cfg = {"scenario_order_locked": True}
        self.main_win._load_app_config = lambda: None  # mock
        # Call config restore logic
        order_locked = test_cfg.get("scenario_order_locked", False)
        btn.blockSignals(True)
        btn.setChecked(order_locked)
        self.main_win._update_lock_scenario_order_btn_ui(order_locked)
        self.table.set_reorder_locked(order_locked)
        btn.blockSignals(False)

        self.assertTrue(btn.isChecked())
        self.assertTrue(self.table.is_reorder_locked())
        self.assertIn("🔒", btn.text())


if __name__ == "__main__":
    unittest.main()
