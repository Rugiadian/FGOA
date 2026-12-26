"""Layout, Theme & Code Watcher Management Mixin for MainWindow.

Handles:
- Python code watcher and live auto-reload debounce
- Light/Dark theme toggling and global stylesheet updates
- Unity-style dock panel layout presets (Default 3-column, Tall, Tabbed, etc.) and custom layout saving
- Scenario preset persistence and manager dialog coordination
"""

import os
import sys
import json
from typing import Optional, List, Dict, Any

from PyQt5.QtCore import Qt, QTimer, QFileSystemWatcher, QProcess, QByteArray
from PyQt5.QtWidgets import QApplication, QMessageBox, QInputDialog, QDialog

from core.window_manager import WindowManager
from core.preset_manager import PresetManager
from ui.theme import get_stylesheet
from ui.preset_dialog import SavePresetDialog, PresetManagerDialog

TEMP_RELOAD_FILE = "_temp_reload_project.json"


class MainWindowLayoutThemeMixin:
    """Mixin managing dock layouts, theme modes, preset loading, and live code reloading."""

    # ==========================================
    # Code Watcher & Live Reload
    # ==========================================
    def _init_code_watcher(self):
        """Watches python source files for changes to support editing code while app runs."""
        self.code_watcher = QFileSystemWatcher(self)
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        main_py = os.path.join(base_dir, "main.py")
        if os.path.exists(main_py):
            self.code_watcher.addPath(main_py)

        for sub in ("ui", "core"):
            sub_dir = os.path.join(base_dir, sub)
            if os.path.isdir(sub_dir):
                for fname in os.listdir(sub_dir):
                    if fname.endswith(".py"):
                        self.code_watcher.addPath(os.path.join(sub_dir, fname))

        self.reload_timer = QTimer(self)
        self.reload_timer.setSingleShot(True)
        self.reload_timer.setInterval(600)  # 600ms debounce
        self.reload_timer.timeout.connect(self._on_code_changed_timeout)

        self.code_watcher.fileChanged.connect(self._on_code_file_changed)

    def _on_code_file_changed(self, path: str):
        if not path.endswith(".py"):
            return
        if getattr(self, "chk_hot_reload", None) and self.chk_hot_reload.isChecked():
            # Re-add path in case file was replaced atomically by editor
            if os.path.exists(path) and path not in self.code_watcher.files():
                self.code_watcher.addPath(path)
            self.reload_timer.start()

    def _on_code_changed_timeout(self):
        self.status_bar.showMessage("🔄 코드가 수정되어 프로그램을 자동 리로드합니다...", 3000)
        self._reload_application()

    def _reload_application(self):
        """Cleanly saves current project state and relaunches application."""
        try:
            with open(TEMP_RELOAD_FILE, "w", encoding="utf-8") as f:
                json.dump(self.project.to_dict(), f, indent=2, ensure_ascii=False)
        except Exception:
            pass

        self._save_app_config()

        # Launch detached new process
        QProcess.startDetached(sys.executable, sys.argv)
        self.close()

    def _on_open_crash_log(self):
        from core.logger import open_log_file
        open_log_file()

    # ==========================================
    # Theme Support
    # ==========================================
    def _toggle_theme(self):
        self.current_theme = "dark" if self.current_theme == "light" else "light"
        self._apply_theme()
        self._refresh_scenario_table()
        self._rerender_all_logs()
        self._save_app_config()

    def _update_theme_toggle_btn(self):
        if self.current_theme == "light":
            self.btn_theme_toggle.setText("🌙 다크 모드로 전환")
            self.btn_theme_toggle.setToolTip("클릭하여 다크 모드로 전환합니다.")
        else:
            self.btn_theme_toggle.setText("☀️ 라이트 모드로 전환")
            self.btn_theme_toggle.setToolTip("클릭하여 라이트 모드로 전환합니다.")

    def _apply_theme(self):
        stylesheet = get_stylesheet(self.current_theme)
        self.setStyleSheet(stylesheet)
        app = QApplication.instance()
        if app:
            app.setStyleSheet(stylesheet)
        if hasattr(self, "tbl_scenarios"):
            self.tbl_scenarios.current_theme = self.current_theme
        self._update_theme_toggle_btn()
        if hasattr(self, "lbl_authoring_res"):
            self._update_authoring_resolution_display()
        if self.target_hwnd:
            win_info = WindowManager.get_window_info(self.target_hwnd)
            self._update_target_label(win_info)
        else:
            self._update_target_label(None)
        if hasattr(self, "_update_playback_status"):
            self._update_playback_status(getattr(self, "_current_playback_state", "idle"))

    # ==========================================
    # Unity-Style Dynamic Layout Management
    # ==========================================
    def _init_layout_and_docks(self):
        """Initializes dock arrangement from last used layout preset and saved dock state."""
        # 1. Determine last used layout name (or configured default)
        last_layout = (
            getattr(self, "current_layout_name", None)
            or getattr(self, "default_layout_name", "기본 3열 (Default)")
        )
        self.current_layout_name = last_layout

        # 2. Apply last used layout structure first (or default fallback)
        try:
            self.apply_layout(last_layout, save_current=False)
        except Exception:
            self.apply_layout("기본 3열 (Default)", save_current=False)

        # 3. Restore fine-tuned dock geometry/splitter state if saved
        if getattr(self, "_saved_dock_state", None):
            restored = self._restore_dock_state_hex(self._saved_dock_state)
            if restored:
                self._sync_dock_position_state()

        # 3-B. 창이 실제로 표시되고 최종 크기(최대화 등)가 확정된 뒤 도크 비율을 다시 복원합니다.
        #      (표시 전 restoreState는 '일반 창 크기' 기준으로 배치되어, 최대화 시 여분 공간이
        #       도크마다 다르게 분배되면서 재실행할 때마다 비율이 틀어지는 문제가 있었습니다.)
        self._layout_restore_pending = bool(getattr(self, "_saved_dock_state", None))
        if self._layout_restore_pending and not hasattr(self, "_dock_restore_timer"):
            self._dock_restore_timer = QTimer(self)
            self._dock_restore_timer.setSingleShot(True)
            self._dock_restore_timer.setInterval(150)
            self._dock_restore_timer.timeout.connect(self._finish_deferred_dock_restore)

        # 4. Refresh layout combo to display exact active layout
        self._refresh_layout_combo(self.current_layout_name)

        # 5. Re-apply layout lock if enabled
        if hasattr(self, "set_layout_locked") and getattr(self, "_layout_locked", False):
            self.set_layout_locked(True, save=False)

    def _sync_dock_position_state(self):
        """Syncs playback/options position flags and buttons from the actual dock state."""
        if getattr(self, "dock_playback", None):
            if self.dock_playback.isFloating():
                self._playback_position = "float"
            else:
                area = self.dockWidgetArea(self.dock_playback)
                self._playback_position = "top" if area == Qt.TopDockWidgetArea else "bottom"
            if hasattr(self, "_update_playback_position_btn_ui"):
                self._update_playback_position_btn_ui()
        if getattr(self, "dock_options", None):
            if self.dock_options.isFloating():
                self._options_position = "float"
            else:
                area = self.dockWidgetArea(self.dock_options)
                self._options_position = "top" if area == Qt.TopDockWidgetArea else "bottom"
            if hasattr(self, "_update_options_position_btn_ui"):
                self._update_options_position_btn_ui()

    def _schedule_deferred_dock_restore(self):
        """(Re)starts the debounce timer that restores dock sizes once the window size settles."""
        timer = getattr(self, "_dock_restore_timer", None)
        if getattr(self, "_layout_restore_pending", False) and timer is not None:
            timer.start()

    def _cancel_deferred_dock_restore(self):
        self._layout_restore_pending = False
        timer = getattr(self, "_dock_restore_timer", None)
        if timer is not None:
            timer.stop()

    def _finish_deferred_dock_restore(self):
        """Re-applies the saved dock state after the window reached its final on-screen size."""
        if not getattr(self, "_layout_restore_pending", False):
            return
        state = getattr(self, "_saved_dock_state", None)
        if state and self._restore_dock_state_hex(state):
            self._sync_dock_position_state()
        self._layout_restore_pending = False

    def _restore_dock_state_hex(self, hex_state: str) -> bool:
        """restoreState wrapper: blocks saving of half-restored intermediate states."""
        self._in_dock_state_restore = True
        try:
            return bool(self.restoreState(QByteArray.fromHex(hex_state.encode())))
        except Exception:
            return False
        finally:
            self._in_dock_state_restore = False

    def _refresh_layout_combo(self, select_name: Optional[str] = None):
        """Populates the layout switcher dropdown with built-ins and custom layouts."""
        if not hasattr(self, "combo_layout"):
            return
        self.combo_layout.blockSignals(True)
        self.combo_layout.clear()

        builtins = [
            "기본 3열 (Default)",
            "인식 조건 / 액션 나란히 (Side-by-Side)",
            "와이드 (하단 콘솔)",
            "세로 분할 (Tall)",
            "2 by 3 (Unity 스타일)",
            "탭 묶음 (Tabbed)",
            "인스펙터 전면 (Inspector Focus)"
        ]
        for b in builtins:
            self.combo_layout.addItem(b)

        # Custom layouts if any
        if hasattr(self, "custom_layouts") and self.custom_layouts:
            self.combo_layout.insertSeparator(self.combo_layout.count())
            for c_name in sorted(self.custom_layouts.keys()):
                self.combo_layout.addItem(f"⭐ {c_name}")

        self.combo_layout.insertSeparator(self.combo_layout.count())
        self.combo_layout.addItem("🔄 기본 레이아웃으로 초기화")
        self.combo_layout.addItem("📌 현재 레이아웃을 기본값으로 지정")
        self.combo_layout.addItem("💾 현재 레이아웃 저장...")

        target = select_name or getattr(self, "current_layout_name", "기본 3열 (Default)")
        idx = self.combo_layout.findText(target)
        if idx >= 0:
            self.combo_layout.setCurrentIndex(idx)
        else:
            self.combo_layout.setCurrentIndex(0)
        self.combo_layout.blockSignals(False)

    def _on_layout_combo_changed(self, text: str):
        if not text:
            return
        if text == "💾 현재 레이아웃 저장...":
            self._on_save_custom_layout()
        elif text == "🔄 기본 레이아웃으로 초기화":
            self._on_reset_layout()
        elif text == "📌 현재 레이아웃을 기본값으로 지정":
            self._set_current_as_default_layout()
            self._refresh_layout_combo(self.current_layout_name)
        elif text.startswith("───"):
            idx = self.combo_layout.findText(self.current_layout_name)
            if idx >= 0:
                self.combo_layout.blockSignals(True)
                self.combo_layout.setCurrentIndex(idx)
                self.combo_layout.blockSignals(False)
        else:
            self.apply_layout(text)

    def apply_layout(self, layout_name: str, save_current: bool = True):
        """Applies requested dock layout preset with Unity-like docking behavior."""
        if save_current:
            # 사용자가 직접 레이아웃을 바꾸면 시작 시 예약된 지연 복원은 취소합니다.
            self._cancel_deferred_dock_restore()
        self.current_layout_name = layout_name
        if hasattr(self, "combo_layout"):
            self.combo_layout.blockSignals(True)
            idx = self.combo_layout.findText(layout_name)
            if idx >= 0:
                self.combo_layout.setCurrentIndex(idx)
            self.combo_layout.blockSignals(False)

        # Custom layout check
        pure_name = layout_name.replace("⭐ ", "")
        if hasattr(self, "custom_layouts") and pure_name in self.custom_layouts:
            try:
                hex_data = self.custom_layouts[pure_name]
                restored = self._restore_dock_state_hex(hex_data)
                if restored:
                    self._sync_dock_position_state()

                self.status_bar.showMessage(f"📐 사용자 레이아웃 '{pure_name}'이(가) 적용되었습니다.", 3000)
                if save_current and hasattr(self, "_save_app_config"):
                    self._save_app_config()
                return
            except Exception:
                pass

        # Ensure all docks are unfloated and shown
        all_docks = [self.dock_scenarios, self.dock_inspector, self.dock_log]
        if hasattr(self, "dock_actions"):
            all_docks.append(self.dock_actions)
        if hasattr(self, "dock_playback"):
            all_docks.append(self.dock_playback)
        if hasattr(self, "dock_options"):
            all_docks.append(self.dock_options)
        for dock in all_docks:
            dock.setFloating(False)
            dock.show()

        if layout_name == "기본 3열 (Default)":
            self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_scenarios)
            self.splitDockWidget(self.dock_scenarios, self.dock_inspector, Qt.Horizontal)
            self.splitDockWidget(self.dock_inspector, self.dock_log, Qt.Horizontal)
            if hasattr(self, "dock_actions"):
                self.splitDockWidget(self.dock_inspector, self.dock_actions, Qt.Vertical)
                self.resizeDocks([self.dock_scenarios, self.dock_inspector, self.dock_log], [420, 580, 280], Qt.Horizontal)
                self.resizeDocks([self.dock_inspector, self.dock_actions], [330, 290], Qt.Vertical)
            else:
                self.resizeDocks([self.dock_scenarios, self.dock_inspector, self.dock_log], [440, 580, 280], Qt.Horizontal)

        elif layout_name == "인식 조건 / 액션 나란히 (Side-by-Side)":
            self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_scenarios)
            self.splitDockWidget(self.dock_scenarios, self.dock_inspector, Qt.Horizontal)
            if hasattr(self, "dock_actions"):
                self.splitDockWidget(self.dock_inspector, self.dock_actions, Qt.Horizontal)
                self.splitDockWidget(self.dock_actions, self.dock_log, Qt.Horizontal)
                self.resizeDocks([self.dock_scenarios, self.dock_inspector, self.dock_actions, self.dock_log], [380, 420, 420, 260], Qt.Horizontal)
            else:
                self.splitDockWidget(self.dock_inspector, self.dock_log, Qt.Horizontal)

        elif layout_name == "와이드 (하단 콘솔)":
            self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_scenarios)
            self.splitDockWidget(self.dock_scenarios, self.dock_inspector, Qt.Horizontal)
            if hasattr(self, "dock_actions"):
                self.splitDockWidget(self.dock_inspector, self.dock_actions, Qt.Horizontal)
                self.addDockWidget(Qt.BottomDockWidgetArea, self.dock_log)

                self.resizeDocks([self.dock_scenarios, self.dock_inspector, self.dock_actions], [450, 480, 480], Qt.Horizontal)
                self.resizeDocks([self.dock_inspector, self.dock_log], [550, 200], Qt.Vertical)
            else:
                self.addDockWidget(Qt.BottomDockWidgetArea, self.dock_log)

                self.resizeDocks([self.dock_scenarios, self.dock_inspector], [500, 700], Qt.Horizontal)
                self.resizeDocks([self.dock_scenarios, self.dock_log], [550, 200], Qt.Vertical)

        elif layout_name in ("세로 분할 (Tall)", "2 by 3 (Unity 스타일)"):
            self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_scenarios)
            self.splitDockWidget(self.dock_scenarios, self.dock_log, Qt.Vertical)
            self.addDockWidget(Qt.RightDockWidgetArea, self.dock_inspector)
            if hasattr(self, "dock_actions"):
                self.splitDockWidget(self.dock_inspector, self.dock_actions, Qt.Vertical)
                self.resizeDocks([self.dock_scenarios, self.dock_inspector], [450, 750], Qt.Horizontal)
                self.resizeDocks([self.dock_scenarios, self.dock_log], [500, 280], Qt.Vertical)
                self.resizeDocks([self.dock_inspector, self.dock_actions], [360, 360], Qt.Vertical)
            else:
                self.resizeDocks([self.dock_scenarios, self.dock_inspector], [450, 750], Qt.Horizontal)
                self.resizeDocks([self.dock_scenarios, self.dock_log], [500, 280], Qt.Vertical)

        elif layout_name == "탭 묶음 (Tabbed)":
            self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_scenarios)
            self.addDockWidget(Qt.RightDockWidgetArea, self.dock_inspector)
            if hasattr(self, "dock_actions"):
                self.tabifyDockWidget(self.dock_inspector, self.dock_actions)
            self.tabifyDockWidget(self.dock_inspector, self.dock_log)
            self.dock_inspector.raise_()
            self.resizeDocks([self.dock_scenarios, self.dock_inspector], [450, 750], Qt.Horizontal)

        elif layout_name == "인스펙터 전면 (Inspector Focus)":
            self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_scenarios)
            self.addDockWidget(Qt.RightDockWidgetArea, self.dock_inspector)
            if hasattr(self, "dock_actions"):
                self.splitDockWidget(self.dock_inspector, self.dock_actions, Qt.Horizontal)
                self.tabifyDockWidget(self.dock_actions, self.dock_log)
                self.resizeDocks([self.dock_scenarios, self.dock_inspector], [280, 1050], Qt.Horizontal)
            else:
                self.tabifyDockWidget(self.dock_inspector, self.dock_log)
                self.dock_inspector.raise_()
                self.resizeDocks([self.dock_scenarios, self.dock_inspector], [320, 950], Qt.Horizontal)

        # Keep playback and options docks positioned at bottom, top, or floating
        if hasattr(self, "dock_playback"):
            if getattr(self, "_playback_position", "bottom") == "float":
                self.dock_playback.setFloating(True)
            else:
                p_area = Qt.TopDockWidgetArea if getattr(self, "_playback_position", "bottom") == "top" else Qt.BottomDockWidgetArea
                self.addDockWidget(p_area, self.dock_playback)

        if hasattr(self, "dock_options"):
            if getattr(self, "_options_position", "bottom") == "float":
                self.dock_options.setFloating(True)
            else:
                o_area = Qt.TopDockWidgetArea if getattr(self, "_options_position", "bottom") == "top" else Qt.BottomDockWidgetArea
                self.addDockWidget(o_area, self.dock_options)

        if hasattr(self, "dock_playback") and hasattr(self, "dock_options"):
            if getattr(self, "_playback_position", "bottom") in ("top", "bottom") and getattr(self, "_playback_position", "bottom") == getattr(self, "_options_position", "bottom"):
                self.splitDockWidget(self.dock_playback, self.dock_options, Qt.Horizontal)

        if hasattr(self, "set_layout_locked") and getattr(self, "_layout_locked", False):
            self.set_layout_locked(True, save=False)

        self.status_bar.showMessage(f"📐 레이아웃이 '{layout_name}'(으)로 변경되었습니다.", 3000)
        if save_current and hasattr(self, "_save_app_config"):
            self._save_app_config()

    def _on_save_custom_layout(self):
        """Saves current dock arrangement as a custom layout."""
        name, ok = QInputDialog.getText(
            self, "레이아웃 저장", "현재 패널 배치를 저장할 레이아웃 이름을 입력하세요:"
        )
        if ok and name.strip():
            clean_name = name.strip()
            state_hex = self.saveState().toHex().data().decode()
            if not hasattr(self, "custom_layouts"):
                self.custom_layouts = {}
            self.custom_layouts[clean_name] = state_hex
            self._refresh_layout_combo(f"⭐ {clean_name}")
            self.status_bar.showMessage(f"💾 사용자 레이아웃 '{clean_name}'이(가) 저장되었습니다.", 4000)
            if hasattr(self, "_save_app_config"):
                self._save_app_config()

    def _on_select_default_layout(self, layout_name: Optional[str] = None):
        """Applies designated default layout (or specified preset)."""
        target = layout_name or getattr(self, "default_layout_name", "기본 3열 (Default)")
        self.apply_layout(target, save_current=True)
        self.status_bar.showMessage(f"📐 기본 레이아웃 '{target}'이(가) 적용되었습니다.", 3000)
        self._append_log("INFO", f"📐 [레이아웃] 기본 레이아웃 '{target}' 적용 완료")

    def _set_current_as_default_layout(self):
        """Sets the currently active layout as the default startup layout."""
        target = getattr(self, "current_layout_name", "기본 3열 (Default)")
        self.default_layout_name = target
        if hasattr(self, "_save_app_config"):
            self._save_app_config()
        self.status_bar.showMessage(f"📌 기본 시작 레이아웃이 '{target}'(으)로 설정되었습니다.", 4000)
        self._append_log("INFO", f"📌 [레이아웃] 기본 시작 레이아웃을 '{target}'(으)로 설정했습니다.")

    def _on_reset_layout(self):
        """Resets layout to Default 3-column configuration."""
        self._on_select_default_layout("기본 3열 (Default)")

    # ==========================================
    # Scenario Preset Handlers
    # ==========================================
    def _on_save_preset(self):
        """Saves selected scenario(s) in table as a reusable preset."""
        selected_rows = [r.row() for r in self.tbl_scenarios.selectionModel().selectedRows()]
        if not selected_rows:
            curr = self.tbl_scenarios.currentRow()
            if 0 <= curr < len(self.project.scenarios):
                selected_rows = [curr]

        if not selected_rows:
            QMessageBox.warning(self, "선택 필요", "프리셋으로 저장할 시나리오를 1개 이상 선택해주세요.")
            return

        selected_scens = [
            self.project.scenarios[r]
            for r in sorted(selected_rows)
            if 0 <= r < len(self.project.scenarios)
        ]

        dlg = SavePresetDialog(selected_scens, parent=self)
        if dlg.exec_() == QDialog.Accepted and dlg.saved_filepath:
            self.status_bar.showMessage(f"💾 프리셋이 저장되었습니다: {os.path.basename(dlg.saved_filepath)}", 5000)

    def _on_open_preset_manager(self):
        """Opens preset manager dialog to browse, export, import, and load presets."""
        curr_row = self.tbl_scenarios.currentRow()
        dlg = PresetManagerDialog(current_selection_index=curr_row, parent=self)
        dlg.sig_scenarios_imported.connect(self._apply_imported_scenarios)
        dlg.exec_()

    def _on_quick_load_preset(self, preset_id: str):
        """Quick loads a starter preset by ID into the scenario sequence."""
        presets = PresetManager.list_presets()
        target_preset = None
        for p in presets:
            if p.get("id") == preset_id:
                target_preset = p
                break

        if not target_preset:
            QMessageBox.warning(self, "프리셋 없음", f"프리셋 '{preset_id}'을(를) 찾을 수 없습니다.")
            return

        scenarios = PresetManager.instantiate_preset_scenarios(target_preset)
        if not scenarios:
            return

        curr_row = self.tbl_scenarios.currentRow()
        mode = "after_selected" if curr_row >= 0 else "append"
        self._apply_imported_scenarios(scenarios, mode)
