"""
Tests for Scenario Table responsive layout, Toolbar FlowLayout, and 's' unique ID prefixes.
"""
import unittest
from PyQt5.QtWidgets import QApplication, QHeaderView, QWidget
from PyQt5.QtCore import QSize, QRect
from core.models import Project, Scenario, Action, Condition, ColorPoint
from ui.main_window import MainWindow, DraggableScenarioTableWidget
from ui.inspector_widget import InspectorWidget
from ui.widgets.flow_layout import FlowLayout

# Ensure QApplication exists
app = QApplication.instance()
if not app:
    app = QApplication([])


class TestScenarioTableFlowAndUID(unittest.TestCase):
    def setUp(self):
        self.main_win = MainWindow()
        self.inspector = self.main_win.inspector

    def test_scenario_table_headers_and_resize_modes(self):
        table = self.main_win.tbl_scenarios
        self.assertEqual(table.columnCount(), 6)

        expected_headers = ["스냅샷", "고유 ID", "활성", "시나리오 이름", "인식", "액션"]
        headers = [table.horizontalHeaderItem(i).text() for i in range(6)]
        self.assertEqual(headers, expected_headers)

        header = table.horizontalHeader()
        for i in range(6):
            self.assertEqual(header.sectionResizeMode(i), QHeaderView.Interactive, f"Column {i} must be Interactive")

    def test_scenario_table_dynamic_proportions(self):
        table = self.main_win.tbl_scenarios
        table.resize(800, 400)
        table.adjust_column_widths()

        header = table.horizontalHeader()
        # Compact columns: 0 (48 for snapshot), 1 (48), 2 (38)
        self.assertEqual(header.sectionSize(0), 48)
        self.assertEqual(header.sectionSize(1), 48)
        self.assertEqual(header.sectionSize(2), 38)

        # Dynamic columns: 3 (name), 4 (인식: C1..), 5 (액션: A1..)
        w3 = header.sectionSize(3)
        w4 = header.sectionSize(4)
        w5 = header.sectionSize(5)
        self.assertGreater(w3, 70)
        self.assertGreater(w4, 40)
        self.assertGreater(w5, 40)

    def test_scenario_module_compact_id_display(self):
        """Verify that '인식' and '액션' columns display compact node IDs (ex: C1, A1) or '-' for instant/empty."""
        from core.models import Condition, ActionSequence
        proj = Project()
        cond1 = Condition(id="c_101", name="보스인식", condition_number=34)
        seq1 = ActionSequence(id="s_202", name="궁극기연타", sequence_number=12)
        proj.conditions.append(cond1)
        proj.action_sequences.append(seq1)

        s_mod = Scenario(id="scen_mod", name="모듈조합", condition_id="c_101", sequence_id="s_202")
        s_inst = Scenario(id="scen_inst", name="인스턴트", condition_id=None, sequence_id=None)
        proj.scenarios = [s_mod, s_inst]

        self.main_win.project = proj
        self.main_win._refresh_scenario_table()

        table = self.main_win.tbl_scenarios
        self.assertEqual(table.rowCount(), 2)

        # Row 0 (모듈조합): '인식' must be 'C34', '액션' must be 'A12'
        self.assertEqual(table.item(0, 4).text(), "C34")
        self.assertEqual(table.item(0, 5).text(), "A12")

        # Row 1 (인스턴트): '인식' and '액션' must be '-'
        self.assertEqual(table.item(1, 4).text(), "-")
        self.assertEqual(table.item(1, 5).text(), "-")

    def test_scenario_name_double_click_rename(self):
        """Verify double-clicking scenario name column (col 3) prompts rename dialog and updates name."""
        from unittest.mock import patch
        from PyQt5.QtWidgets import QInputDialog
        scen = self.main_win.project.scenarios[0]

        with patch.object(QInputDialog, "getText", return_value=("전투 진입 루틴", True)):
            self.main_win._on_scenario_cell_double_clicked(0, 3)

        self.assertEqual(scen.name, "전투 진입 루틴")
        self.assertEqual(self.main_win.tbl_scenarios.item(0, 3).text(), "전투 진입 루틴")

    def test_inspector_condition_panel_scenario_node_info_removed(self):
        """Verify scenario node controls (header_card) are NOT in the condition panel layout."""
        self.assertFalse(self.inspector.header_card.isVisible())
        # Header card must not be part of upper_container layout
        upper_box = self.inspector.condition_card.parentWidget()
        if upper_box and upper_box.layout():
            layout_items = [upper_box.layout().itemAt(i).widget() for i in range(upper_box.layout().count()) if upper_box.layout().itemAt(i).widget()]
            self.assertNotIn(self.inspector.header_card, layout_items)

    def test_scenario_uid_s_prefix_formatting(self):
        proj = Project()
        s1 = Scenario(id="scen_1", name="첫번째 시나리오", scenario_number=1, step_number=1)
        s2 = Scenario(id="scen_2", name="두번째 시나리오", scenario_number=2, step_number=2)
        proj.scenarios = [s1, s2]

        self.main_win.project = proj
        self.main_win._refresh_scenario_table()

        table = self.main_win.tbl_scenarios
        self.assertEqual(table.rowCount(), 2)

        # Col 1: UID with 's' prefix
        item_s1 = table.item(0, 1)
        self.assertEqual(item_s1.text(), "s1")
        self.assertIn("s1", item_s1.toolTip())

        item_s2 = table.item(1, 1)
        self.assertEqual(item_s2.text(), "s2")
        self.assertIn("s2", item_s2.toolTip())

    def test_inspector_scenario_number_spinbox_prefix(self):
        scen = Scenario(id="scen_test", name="테스트", scenario_number=7)
        self.inspector.set_scenario(scen, target_hwnd=0, project=self.main_win.project)

        self.assertEqual(self.inspector.spin_scen_num.prefix(), "s")
        self.assertEqual(self.inspector.spin_scen_num.value(), 7)
        self.assertIn("고유 s7", self.inspector.lbl_inspector_status.text())

    def test_inspector_jump_target_combo_prefix(self):
        proj = Project()
        s1 = Scenario(id="scen_1", name="시나리오1", scenario_number=1, step_number=1)
        s2 = Scenario(id="scen_2", name="시나리오2", scenario_number=2, step_number=2)
        proj.scenarios = [s1, s2]

        self.inspector.set_scenario(s1, target_hwnd=0, project=proj)
        combo = self.inspector.combo_jump_match
        items = [combo.itemText(i) for i in range(combo.count())]
        self.assertTrue(any("고유 s2" in it for it in items), f"Expected '고유 s2' in combo items: {items}")

    def test_toolbar_flow_layout_wrapping(self):
        from PyQt5.QtWidgets import QPushButton
        container = QWidget()
        flow = FlowLayout(container, margin=0, spacing=4)
        for i in range(12):
            flow.addWidget(QPushButton(f"Button {i}"))

        # In narrow width (200px), height must be significantly greater than in wide width (800px)
        h_narrow = flow.heightForWidth(200)
        h_wide = flow.heightForWidth(800)
        self.assertGreater(h_narrow, h_wide, "FlowLayout should wrap items into more vertical rows when narrow")

    def test_scenario_node_snapshot_default_and_blank(self):
        import tempfile
        import os
        from PIL import Image

        # 1. Scenario with condition having reference image
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp_path = tmp.name
        img = Image.new("RGB", (100, 100), color=(255, 0, 0))
        img.save(tmp_path)

        try:
            cond = Condition(name="테스트조건", reference_image_path=tmp_path)
            scen_with_img = Scenario(name="조건이미지보유", condition=cond)
            self.assertEqual(scen_with_img.get_effective_reference_image(), tmp_path)

            # Test inspector snapshot loading
            self.inspector.set_scenario(scen_with_img, target_hwnd=0, project=self.main_win.project)
            self.assertEqual(self.inspector.lbl_node_snapshot.image_path, tmp_path)

            # 2. Scenario without reference image -> must be blank
            scen_blank = Scenario(name="이미지없음")
            self.assertIsNone(scen_blank.get_effective_reference_image())
            self.inspector.set_scenario(scen_blank, target_hwnd=0, project=self.main_win.project)
            self.assertIsNone(self.inspector.lbl_node_snapshot.image_path)
            self.assertEqual(self.inspector.lbl_node_snapshot.text(), "빈칸")

            # 3. Test scenario table row updating
            self.main_win.project.scenarios = [scen_with_img, scen_blank]
            self.main_win._refresh_scenario_table()

            # Row 0 has widget (snapshot thumbnail)
            self.assertIsNotNone(self.main_win.tbl_scenarios.cellWidget(0, 0))
            # Row 1 has empty item (blank)
            item_blank = self.main_win.tbl_scenarios.item(1, 0)
            self.assertIsNotNone(item_blank)
            self.assertEqual(item_blank.text(), "")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)


if __name__ == "__main__":
    unittest.main()
