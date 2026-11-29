import unittest
from PyQt5.QtWidgets import QApplication, QHeaderView, QComboBox, QDoubleSpinBox, QLineEdit, QPushButton
from PyQt5.QtCore import Qt
from unittest.mock import patch
from core.models import Scenario, Action
from ui.inspector_widget import InspectorWidget
from ui.action_editor_dialog import SingleActionDialog

# Ensure QApplication exists
app = QApplication.instance()
if not app:
    app = QApplication([])

class TestInspectorActionTable(unittest.TestCase):
    def setUp(self):
        self.inspector = InspectorWidget()

    def test_table_headers_and_resize_mode(self):
        table = self.inspector.tbl_actions
        self.assertEqual(table.columnCount(), 5)
        
        headers = [table.horizontalHeaderItem(i).text() for i in range(5)]
        expected_headers = ["액션 유형", "좌표 / 키 / 텍스트 / 대기", "오프셋", "로그", "삭제"]
        self.assertEqual(headers, expected_headers)
        
        self.assertTrue(table.wordWrap(), "Table should have wordWrap enabled")
        
        hdr = table.horizontalHeader()
        for i in range(4):
            self.assertEqual(hdr.sectionResizeMode(i), QHeaderView.Interactive, f"Column {i} must be Interactive")
        self.assertEqual(hdr.sectionResizeMode(4), QHeaderView.Fixed, "Column 4 (삭제) must be Fixed")

    def test_refresh_actions_table_content_and_inline_widgets(self):
        scen = Scenario(name="테스트 시나리오")
        
        # 1. Left click (weak)
        act1 = Action(
            action_type="mouse_click",
            x=100, y=200,
            mouse_button="left",
            click_type="single",
            coord_anti_ban="weak",
            delay_seconds=0.0,
            custom_log="첫번째 클릭"
        )
        # 2. Right double click (strong)
        act2 = Action(
            action_type="mouse_click",
            x=300, y=400,
            mouse_button="right",
            click_type="double",
            coord_anti_ban="strong",
            delay_seconds=0.0
        )
        # 3. Mouse drag (none)
        act3 = Action(
            action_type="mouse_drag",
            x=10, y=20,
            end_x=100, end_y=200,
            drag_duration_ms=450,
            coord_anti_ban="none",
            delay_seconds=0.0,
            custom_log="드래그 이동"
        )
        # 4. Key combo
        act4 = Action(
            action_type="key_press",
            key="c",
            modifiers=["ctrl"],
            delay_seconds=0.0
        )
        # 5. Log message
        act5 = Action(
            action_type="log_message",
            log_text="시스템 상태 정상",
            delay_seconds=0.0
        )
        # 6. Delay action
        act6 = Action(
            action_type="delay",
            delay_seconds=1.5
        )

        scen.actions = [act1, act2, act3, act4, act5, act6]
        self.inspector.set_scenario(scen)
        
        table = self.inspector.tbl_actions
        self.assertEqual(table.rowCount(), 6)
        
        # Row 0: act1 (mouse_click)
        self.assertEqual(table.item(0, 0).text(), "🖱️ 좌클릭")
        self.assertEqual(table.item(0, 1).text(), "(100, 200)")
        self.assertEqual(table.item(0, 2).text(), "약")
        self.assertEqual(table.item(0, 3).text(), "첫번째 클릭")

        # Row 1: act2 (mouse_click double strong)
        self.assertEqual(table.item(1, 0).text(), "🖱️ 더블우클릭")
        self.assertEqual(table.item(1, 1).text(), "(300, 400)")
        self.assertEqual(table.item(1, 2).text(), "강")
        self.assertEqual(table.item(1, 3).text(), "-")

        # Row 2: act3 (mouse_drag)
        self.assertEqual(table.item(2, 0).text(), "↔️ 드래그(450ms)")
        self.assertEqual(table.item(2, 1).text(), "(10, 20) ➔ (100, 200)")
        self.assertEqual(table.item(2, 2).text(), "해제")
        self.assertEqual(table.item(2, 3).text(), "드래그 이동")

        # Row 3: act4 (key_press)
        self.assertEqual(table.item(3, 0).text(), "⌨️ 키 조합")
        self.assertEqual(table.item(3, 1).text(), "[ctrl+c]")
        self.assertEqual(table.item(3, 2).text(), "-")
        self.assertEqual(table.item(3, 3).text(), "-")

        # Row 4: act5 (log_message)
        self.assertEqual(table.item(4, 0).text(), "📋 로그")
        self.assertEqual(table.item(4, 1).text(), "")
        self.assertEqual(table.item(4, 2).text(), "-")
        self.assertEqual(table.item(4, 3).text(), "시스템 상태 정상")

        # Row 5: act6 (delay)
        self.assertEqual(table.item(5, 0).text(), "⏳ 대기")
        self.assertEqual(table.item(5, 1).text(), "1.5초")
        self.assertEqual(table.item(5, 2).text(), "-")
        self.assertEqual(table.item(5, 3).text(), "-")

    def test_inline_editing_updates_scenario(self):
        scen = Scenario(name="인라인 수정 테스트")
        act_click = Action(action_type="mouse_click", x=50, y=50, coord_anti_ban="weak", custom_log="")
        act_delay = Action(action_type="delay", delay_seconds=0.5)
        scen.actions = [act_click, act_delay]
        self.inspector.set_scenario(scen)
        
        table = self.inspector.tbl_actions
        cur_click = self.inspector.current_scenario.actions[0]
        cur_delay = self.inspector.current_scenario.actions[1]
        delegate = self.inspector.action_column_delegate

        # 1. Modify offset inline on click action (Col 2)
        editor_offset = delegate.createEditor(table, None, table.model().index(0, 2))
        self.assertIsInstance(editor_offset, QComboBox)
        delegate.setEditorData(editor_offset, table.model().index(0, 2))
        editor_offset.setCurrentIndex(editor_offset.findData("strong"))
        delegate.setModelData(editor_offset, table.model(), table.model().index(0, 2))
        self.assertEqual(cur_click.coord_anti_ban, "strong")
        self.assertEqual(table.item(0, 2).text(), "강")

        # 2. Modify delay inline on delay action (Col 1, verify NoButtons)
        from PyQt5.QtWidgets import QAbstractSpinBox
        editor_delay = delegate.createEditor(table, None, table.model().index(1, 1))
        self.assertIsInstance(editor_delay, QDoubleSpinBox)
        self.assertEqual(editor_delay.buttonSymbols(), QAbstractSpinBox.NoButtons)
        editor_delay.setValue(1.8)
        delegate.setModelData(editor_delay, table.model(), table.model().index(1, 1))
        self.assertAlmostEqual(cur_delay.delay_seconds, 1.8)
        self.assertEqual(table.item(1, 1).text(), "1.8초")

        # 3. Modify log inline (Col 3)
        editor_log = delegate.createEditor(table, None, table.model().index(0, 3))
        self.assertIsInstance(editor_log, QLineEdit)
        editor_log.setText("인라인 수정된 로그")
        delegate.setModelData(editor_log, table.model(), table.model().index(0, 3))
        self.assertEqual(cur_click.custom_log, "인라인 수정된 로그")
        self.assertEqual(table.item(0, 3).text(), "인라인 수정된 로그")

    def test_drag_and_drop_reorder(self):
        scen = Scenario(name="드래그 순서 테스트")
        act1 = Action(action_type="mouse_click", x=10, y=10, custom_log="1번")
        act2 = Action(action_type="key_press", key="Enter", custom_log="2번")
        act3 = Action(action_type="delay", delay_seconds=2.0, custom_log="3번")
        scen.actions = [act1, act2, act3]
        self.inspector.set_scenario(scen)

        # Move index 2 (act3) to index 0
        self.inspector._on_action_row_reordered(2, 0)
        self.assertEqual(len(self.inspector.current_scenario.actions), 3)
        self.assertEqual(self.inspector.current_scenario.actions[0].custom_log, "3번")
        self.assertEqual(self.inspector.current_scenario.actions[1].custom_log, "1번")
        self.assertEqual(self.inspector.current_scenario.actions[2].custom_log, "2번")

        # Ensure table rows and cells are completely preserved without disappearance
        self.assertEqual(self.inspector.tbl_actions.rowCount(), 3)
        self.assertEqual(self.inspector.tbl_actions.item(0, 3).text(), "3번")
        self.assertEqual(self.inspector.tbl_actions.item(1, 3).text(), "1번")
        self.assertEqual(self.inspector.tbl_actions.item(2, 3).text(), "2번")

    def test_single_action_dialog_features(self):
        act = Action(action_type="delay", delay_seconds=0.5, custom_log="")
        dlg = SingleActionDialog(action=act)
        
        # 1. Verify action type buttons exist and can be clicked
        self.assertIn("key_press", dlg.type_buttons)
        dlg.type_buttons["key_press"].click()
        self.assertEqual(dlg.action.action_type, "key_press")

        # 2. Switch back to delay to test delay buttons
        dlg.type_buttons["delay"].click()
        self.assertEqual(dlg.action.action_type, "delay")

        # Verify large delay adjustment buttons (+0.5, +1.0, -0.5, -1.0)
        dlg.spin_delay.setValue(1.0)
        dlg._adjust_delay(0.5)
        self.assertAlmostEqual(dlg.spin_delay.value(), 1.5)
        dlg._adjust_delay(1.0)
        self.assertAlmostEqual(dlg.spin_delay.value(), 2.5)
        dlg._adjust_delay(-0.5)
        self.assertAlmostEqual(dlg.spin_delay.value(), 2.0)
        dlg._adjust_delay(-1.0)
        self.assertAlmostEqual(dlg.spin_delay.value(), 1.0)

        # 3. Verify custom log always directly editable and auto-off when empty
        self.assertTrue(dlg.txt_custom_log.isEnabled())
        dlg.txt_custom_log.setText("  직접 입력한 로그  ")
        dlg._on_ok()
        self.assertEqual(dlg.action.custom_log, "직접 입력한 로그")

        # When empty, automatically off ("")
        dlg.txt_custom_log.setText("")
        dlg._on_ok()
        self.assertEqual(dlg.action.custom_log, "")

    def test_scenario_drag_and_drop_reorder(self):
        from ui.main_window import MainWindow
        win = MainWindow()
        s1 = Scenario(name="시나리오1")
        s2 = Scenario(name="시나리오2")
        s3 = Scenario(name="시나리오3")
        win.project.scenarios = [s1, s2, s3]
        win._refresh_scenario_table()

        # Reorder s3 to top
        win._on_scenario_row_reordered(2, 0)
        self.assertEqual(win.project.scenarios[0].name, "시나리오3")
        self.assertEqual(win.project.scenarios[1].name, "시나리오1")
        self.assertEqual(win.project.scenarios[2].name, "시나리오2")

    def test_delay_and_log_action_column_display_and_disabled(self):
        """Verify delay displays in col 1 as editable, log displays in col 3, click displays coords in col 1."""
        scen = Scenario(name="대기/로그 열 표시 테스트")
        act_delay = Action(action_type="delay", delay_seconds=3.0)
        act_log = Action(action_type="log_message", log_text="테스트 알림 로그")
        act_click = Action(action_type="mouse_click", x=123, y=456)
        scen.actions = [act_delay, act_log, act_click]

        self.inspector.set_scenario(scen)
        table = self.inspector.tbl_actions

        # Row 0: delay
        # Col 1 (좌표/키/텍스트/대기) must show delay and be editable
        self.assertEqual(table.item(0, 1).text(), "3.0초")
        self.assertTrue(bool(table.item(0, 1).flags() & Qt.ItemIsEditable))

        # Row 1: log_message
        # Col 1 must be empty string and uneditable
        self.assertEqual(table.item(1, 1).text(), "")
        self.assertFalse(bool(table.item(1, 1).flags() & Qt.ItemIsEditable))
        # Col 3 (로그) must show log text
        self.assertEqual(table.item(1, 3).text(), "테스트 알림 로그")

        # Row 2: mouse_click
        # Col 1 must display coordinates
        self.assertEqual(table.item(2, 1).text(), "(123, 456)")
        self.assertFalse(bool(table.item(2, 1).flags() & Qt.ItemIsEditable))

        # Verify double clicking col 1 on delay or log does NOT trigger SingleActionDialog
        with patch.object(self.inspector, "_on_edit_action") as mock_edit:
            self.inspector._on_action_cell_double_clicked(0, 1)
            self.inspector._on_action_cell_double_clicked(1, 1)
            mock_edit.assert_not_called()

            self.inspector._on_action_cell_double_clicked(2, 1)
            mock_edit.assert_called_once()

        # Verify inline editing on log updates both log_text and custom_log
        self.inspector._on_inline_log_changed(act_log, "인라인 수정 로그")
        self.assertEqual(act_log.log_text, "인라인 수정 로그")
        self.assertEqual(act_log.custom_log, "인라인 수정 로그")

    def test_dynamic_height_and_inspector_ui_enhancements(self):
        """Verify actions table dynamic height calculation and inspector button improvements."""
        scen = Scenario(name="EmptyScen", step_number=1)
        self.inspector.set_scenario(scen)
        table = self.inspector.tbl_actions

        # 1. Zero actions -> compact ideal height (header + frame only)
        self.assertEqual(table.rowCount(), 0)
        h0 = table.calculate_ideal_height()
        self.assertLessEqual(h0, 40)

        # 2. Add 2 actions -> height increases proportionally
        scen.actions = [
            Action(action_type="mouse_click", x=10, y=20),
            Action(action_type="delay", delay_seconds=1.0)
        ]
        self.inspector.set_scenario(scen)
        self.assertEqual(table.rowCount(), 2)
        h2 = table.calculate_ideal_height()
        self.assertGreater(h2, h0)

        # 3. Verify '연결 해제' was renamed to '인스턴스로 전환'
        self.assertEqual(self.inspector.btn_unlink_cond.text(), "🔓 인스턴스로 전환")
        self.assertEqual(self.inspector.btn_unlink_seq.text(), "🔓 인스턴스로 전환")

        # 4. Verify '모듈 관리' button is excluded from conditions and actions
        self.assertFalse(hasattr(self.inspector, "btn_manage_cond"))
        self.assertFalse(hasattr(self.inspector, "btn_manage_seq"))

    def test_inspector_action_enhancements_step2(self):
        """Verify Batch 2 Inspector UI enhancements:
        - txt_action_log removed from UI panel
        - btn_clear_seq removed, btn_clear_act exists
        - btn_del_pt removed from conditions
        - btn_edit_act and btn_del_act removed
        - btn_add_beep adds sound_beep action
        - row delete button (col 4) deletes action
        - linked sequence message format
        """
        # 1. Verification of removed buttons and widgets
        self.assertFalse(hasattr(self.inspector, "txt_action_log"))
        self.assertFalse(hasattr(self.inspector, "btn_clear_seq"))
        self.assertTrue(hasattr(self.inspector, "btn_clear_act"))
        self.assertEqual(self.inspector.btn_clear_act.text(), "🧹 전체 클리어")
        self.assertFalse(hasattr(self.inspector, "btn_del_pt"))
        self.assertFalse(hasattr(self.inspector, "btn_del_act"))
        self.assertFalse(hasattr(self.inspector, "btn_edit_act"))

        # 2. Beep button test
        self.assertTrue(hasattr(self.inspector, "btn_add_beep"))
        self.assertEqual(self.inspector.btn_add_beep.text(), "🔔+비프음")

        scen = Scenario(name="비프음 및 삭제 테스트", step_number=1)
        self.inspector.set_scenario(scen)
        self.inspector._on_quick_add_action("sound_beep")
        self.assertEqual(len(self.inspector.current_scenario.actions), 1)
        self.assertEqual(self.inspector.current_scenario.actions[0].action_type, "sound_beep")
        self.assertEqual(self.inspector.current_scenario.actions[0].beep_freq, 1000)
        self.assertEqual(self.inspector.current_scenario.actions[0].beep_duration_ms, 200)

        # 3. Row delete button test (col 4)
        self.assertEqual(self.inspector.tbl_actions.rowCount(), 1)
        btn_del = self.inspector.tbl_actions.cellWidget(0, 4)
        self.assertIsInstance(btn_del, QPushButton)
        self.assertEqual(btn_del.text(), "✕")
        self.inspector._on_delete_single_action(self.inspector.current_scenario.actions[0])
        self.assertEqual(len(self.inspector.current_scenario.actions), 0)
        self.assertEqual(self.inspector.tbl_actions.rowCount(), 0)

        # 4. Linked sequence message test
        from core.models import Project, ActionSequence
        project = Project(name="시퀀스링크테스트")
        seq = ActionSequence(id="seq_101", name="보스스킬연타", sequence_number=3)
        project.action_sequences.append(seq)
        
        s1 = Scenario(name="시나리오1", sequence_id="seq_101")
        s2 = Scenario(name="시나리오2", sequence_id="seq_101")
        project.scenarios = [s1, s2]
        
        self.inspector.set_scenario(s1, project=project)
        self.assertIn("이 시퀀스가 시나리오에 2번 연결중", self.inspector.lbl_seq_status.text())
        self.assertIn("[A3] '보스스킬연타'", self.inspector.lbl_seq_status.text())

if __name__ == "__main__":
    unittest.main()
