"""
Playback & Execution Controller Mixin for MainWindow.
Handles scenario execution (start all / start selected / step / pause / resume / stop),
WorkflowRunner lifecycle and signal handlers, and visual action overlays.
"""
from typing import Optional, List
from PyQt5.QtWidgets import QMessageBox
from core.runner import WorkflowRunner
from core.window_manager import WindowManager


class MainWindowPlaybackMixin:
    """Mixin providing scenario playback and execution control to MainWindow."""

    # ==========================================
    # Execution Engine Control
    # ==========================================
    def _on_start_all_execution(self):
        """첫 번째 시나리오 노드부터 전체를 순차적으로 실행"""
        self._on_start_execution(start_scenario_id=None)

    def _on_start_afk_execution(self):
        """번인 방지와 화면보호기 차단을 활성화한 후 첫 번째 시나리오 노드부터 전체 실행을 시작 (방치모드)"""
        if hasattr(self, "chk_anti_burn") and self.chk_anti_burn:
            if not self.chk_anti_burn.isChecked():
                self.chk_anti_burn.setChecked(True)
        if hasattr(self, "btn_prevent_screensaver") and self.btn_prevent_screensaver:
            if not self.btn_prevent_screensaver.isChecked():
                self.btn_prevent_screensaver.setChecked(True)
        self._append_log("INFO", "🌙 [방치모드] 번인 방지 및 화면보호기 차단을 활성화하고 전체 실행을 시작합니다.")
        self._on_start_all_execution()

    def _on_start_selected_execution(self):
        """현재 목록에서 선택된 시나리오 노드부터 실행"""
        selected_indexes = self.tbl_scenarios.selectedIndexes()
        selected_scen_id = None
        if selected_indexes:
            row = selected_indexes[0].row()
            if 0 <= row < len(self.project.scenarios):
                selected_scen_id = self.project.scenarios[row].id
        self._on_start_execution(start_scenario_id=selected_scen_id)

    def _update_playback_status(self, state: str, reason: str = ""):
        """
        Updates the playback status display in both the playback toolbar and the bottom-right status bar.
        States:
          - 'idle' / 'stopped' / 'finished': '⚪ 대기중'
          - 'running': '▶ 재생중'
          - 'paused': '⏸ 일시 정지중'
          - 'stepping': '⏭ 단일스탭 실행중'
        """
        self._current_playback_state = state
        is_dark = getattr(self, "current_theme", "light") == "dark"

        if state == "running":
            text = "▶ 재생중"
            color = "#4ade80" if is_dark else "#15803d"
            bg = "#064e3b" if is_dark else "#dcfce7"
            border = "#059669" if is_dark else "#86efac"
        elif state == "paused":
            text = "⏸ 일시 정지중"
            color = "#fb923c" if is_dark else "#c2410c"
            bg = "#7c2d12" if is_dark else "#ffedd5"
            border = "#ea580c" if is_dark else "#fed7aa"
        elif state == "stepping":
            text = "⏭ 단일스탭 실행중"
            color = "#38bdf8" if is_dark else "#0369a1"
            bg = "#0c4a6e" if is_dark else "#e0f2fe"
            border = "#0284c7" if is_dark else "#bae6fd"
        else:
            # Idle / Stopped / Finished
            text = f"⚪ 대기중 ({reason})" if reason else "⚪ 대기중"
            color = "#94a3b8" if is_dark else "#64748b"
            bg = "#1e293b" if is_dark else "#f1f5f9"
            border = "#334155" if is_dark else "#cbd5e1"

        badge_style = f"""
            QLabel {{
                background-color: {bg};
                color: {color};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 3px 12px;
                font-weight: bold;
                font-size: 9.5pt;
            }}
        """

        if hasattr(self, "lbl_run_status") and self.lbl_run_status:
            self.lbl_run_status.setText(text)
            self.lbl_run_status.setStyleSheet(badge_style)

    def _set_paused_state(self, scenario_id: Optional[str]):
        """Records paused scenario ID and visually marks it in header and scenario list."""
        self._paused_scenario_id = scenario_id
        if hasattr(self, "project") and self.project and scenario_id:
            p_idx = next((i for i, s in enumerate(self.project.scenarios) if s.id == scenario_id), None)
            if p_idx is not None:
                self._highlight_running_row_header(p_idx)
                if hasattr(self, "tbl_scenarios") and self.tbl_scenarios:
                    it = self.tbl_scenarios.item(p_idx, 0)
                    if it:
                        self.tbl_scenarios.scrollToItem(it)
        if hasattr(self, "_refresh_scenario_table"):
            self._refresh_scenario_table()

    def _clear_paused_state(self):
        """Clears paused scenario ID and removes paused visual markers."""
        self._paused_scenario_id = None
        if hasattr(self, "_refresh_scenario_table"):
            self._refresh_scenario_table()

    def _on_start_execution(self, start_scenario_id: Optional[str] = None):
        if not getattr(self, "target_hwnd", 0) or not WindowManager.get_window_info(self.target_hwnd):
            # Target window not selected or closed: Auto-launch virtual canvas window
            if hasattr(self, "_on_open_virtual_canvas"):
                self._on_open_virtual_canvas()
            self._append_log("INFO", "🚀 타깃 앱이 설정되어 있지 않아 가상 캔버스를 띄우고 실행을 시작합니다.")

        if hasattr(self, "runner") and self.runner and self.runner.isRunning():
            if self.runner._is_paused:
                target_id = start_scenario_id or getattr(self, "_paused_scenario_id", None)
                if target_id and target_id != getattr(self.runner, "current_scenario_id", None):
                    self.runner.set_next_scenario_id(target_id)
                elif not start_scenario_id:
                    self.runner.set_next_scenario_id(None)
                self.runner.resume()
                self._clear_paused_state()
                if hasattr(self, "btn_run_idle") and self.btn_run_idle:
                    self.btn_run_idle.setEnabled(False)
                if hasattr(self, "btn_run_selected"):
                    self.btn_run_selected.setEnabled(False)
                self._update_playback_status("running")
                self.btn_pause.setText("⏸ 일시정지 (Shift+F6)")
                if hasattr(self, "floating_stop") and self.floating_stop:
                    self.floating_stop.set_paused_state(False)
                return
            else:
                self.runner.stop()
                self.runner.wait(100)

        # If starting execution with a paused scenario remembered and no specific start_scenario_id
        if start_scenario_id is None and getattr(self, "_paused_scenario_id", None):
            start_scenario_id = self._paused_scenario_id
        self._clear_paused_state()

        bg_en = bool(getattr(self, "chk_background_mode", None) and self.chk_background_mode.isChecked())
        prevent_ss = bool(getattr(self, "btn_prevent_screensaver", None) and self.btn_prevent_screensaver.isChecked()) if hasattr(self, "btn_prevent_screensaver") else True
        max_rt_en = bool(getattr(self, "chk_max_runtime", None) and self.chk_max_runtime.isChecked())
        max_rt_min = int(self.spin_max_runtime_min.value()) if hasattr(self, "spin_max_runtime_min") else 20
        max_runtime_seconds = (max_rt_min * 60.0) if max_rt_en else 0.0

        self.runner = WorkflowRunner(
            self.project,
            self.target_hwnd,
            start_scenario_id=start_scenario_id,
            anti_burn_overlay=getattr(self, "anti_burn_overlay", None),
            parent=self,
            robust_trace_enabled=getattr(self, "chk_robust_trace", None) and self.chk_robust_trace.isChecked(),
            background_mode=bg_en,
            prevent_screensaver_enabled=prevent_ss,
            max_runtime_seconds=max_runtime_seconds,
        )
        self.runner.sig_log.connect(self._append_log)
        self.runner.sig_scenario_started.connect(self._on_scenario_started)
        self.runner.sig_scenario_completed.connect(self._on_scenario_completed)
        self.runner.sig_action_executing.connect(self._on_action_executing_visual)
        self.runner.sig_action_finished.connect(self._on_action_finished_visual)
        self.runner.sig_action_sequence_started.connect(self._on_action_sequence_started_visual)
        self.runner.sig_action_sequence_finished.connect(self._on_action_sequence_finished_visual)
        self.runner.sig_loop_progress.connect(self._on_loop_progress)
        self.runner.sig_loop_completed.connect(self._on_loop_completed)
        self.runner.sig_step_completed.connect(self._on_step_completed)
        self.runner.sig_finished.connect(self._on_runner_finished)

        self._current_run_loop = 0
        self._last_loop_duration = 0.0
        if hasattr(self, "lbl_loop_progress"):
            self.lbl_loop_progress.setText("(준비 중...)")
            self.lbl_loop_progress.setStyleSheet("font-weight: bold; color: #16a34a; font-size: 8.5pt;")

        self.btn_run.setEnabled(False)
        if hasattr(self, "btn_run_idle") and self.btn_run_idle:
            self.btn_run_idle.setEnabled(False)
        if hasattr(self, "btn_run_selected"):
            self.btn_run_selected.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_stop.setEnabled(True)
        self._update_playback_status("running")

        if hasattr(self, "chk_floating_stop") and self.chk_floating_stop.isChecked():
            if hasattr(self, "floating_stop") and self.floating_stop:
                self.floating_stop.show()
                self.floating_stop.raise_()

        self.runner.start()

    def _on_pause_execution(self):
        if hasattr(self, "runner") and self.runner and self.runner.isRunning():
            if self.runner._is_paused:
                # Resuming execution from paused node
                target_id = getattr(self, "_paused_scenario_id", None) or getattr(self.runner, "current_scenario_id", None)
                if target_id and target_id != getattr(self.runner, "current_scenario_id", None):
                    self.runner.set_next_scenario_id(target_id)
                else:
                    self.runner.set_next_scenario_id(None)
                self.runner.resume()
                self._clear_paused_state()
                if hasattr(self, "btn_run_idle") and self.btn_run_idle:
                    self.btn_run_idle.setEnabled(False)
                if hasattr(self, "btn_run_selected"):
                    self.btn_run_selected.setEnabled(False)
                self.btn_pause.setText("⏸ 일시정지 (Shift+F6)")
                self._update_playback_status("running")
                if hasattr(self, "floating_stop") and self.floating_stop:
                    self.floating_stop.set_paused_state(False)
            else:
                # Pausing execution and recording paused node
                self.runner.pause()
                paused_id = getattr(self.runner, "current_scenario_id", None) or getattr(self, "_last_running_scenario_id", None)
                self._set_paused_state(paused_id)
                if hasattr(self, "btn_run_selected"):
                    self.btn_run_selected.setEnabled(True)
                self.btn_pause.setText("▶ 재개 (Shift+F6)")
                self._update_playback_status("paused")
                if hasattr(self, "floating_stop") and self.floating_stop:
                    self.floating_stop.set_paused_state(True)

    def _on_stop_execution(self):
        if hasattr(self, "runner") and self.runner:
            self.runner.stop()
            self.runner.wait(500)
        self._clear_paused_state()
        self._last_running_scenario_id = None
        self.btn_run.setEnabled(True)
        if hasattr(self, "btn_run_idle") and self.btn_run_idle:
            self.btn_run_idle.setEnabled(True)
        if hasattr(self, "btn_run_selected"):
            self.btn_run_selected.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.btn_pause.setText("⏸ 일시정지 (Shift+F6)")
        self._update_playback_status("stopped")
        self._highlight_running_row_header(None)
        if hasattr(self, "floating_stop") and self.floating_stop:
            self.floating_stop.hide()
        if hasattr(self, "action_overlay") and self.action_overlay:
            self.action_overlay.clear_action()
        if hasattr(self, "lbl_loop_progress"):
            dur_str = f" | 최근 루프: {WorkflowRunner._format_duration(self._last_loop_duration)}" if self._last_loop_duration > 0 else ""
            if self._current_run_loop > 0:
                self.lbl_loop_progress.setText(f"({self._current_run_loop}회차 정지{dur_str})")
                self.lbl_loop_progress.setStyleSheet("font-weight: bold; color: #dc2626; font-size: 8.5pt;")
            else:
                self.lbl_loop_progress.setText("(대기)")
                self.lbl_loop_progress.setStyleSheet("font-weight: bold; color: #64748b; font-size: 8.5pt;")
        if hasattr(self, "status_bar") and self.status_bar:
            self.status_bar.showMessage("시나리오 실행이 즉시 정지되었습니다.", 3000)

    def _on_step_execution(self):
        if not getattr(self, "target_hwnd", 0):
            QMessageBox.warning(self, "타겟 창 필요", "타겟 창을 먼저 선택해주세요.")
            return

        # Find selected scenario node (start from selected node, not from beginning)
        selected_indexes = self.tbl_scenarios.selectedIndexes()
        selected_scen_id = None
        if selected_indexes:
            row = selected_indexes[0].row()
            if 0 <= row < len(self.project.scenarios):
                selected_scen_id = self.project.scenarios[row].id

        if not hasattr(self, "runner") or not self.runner or not self.runner.isRunning():
            self._on_start_execution(start_scenario_id=selected_scen_id)
            if hasattr(self, "runner") and self.runner:
                self.runner.step_forward()
                self._update_playback_status("stepping")
        else:
            if selected_scen_id:
                self.runner.set_next_scenario_id(selected_scen_id)
            self.runner.step_forward()
            self._update_playback_status("stepping")

    def _on_step_completed(self, next_index: int):
        """단일 스텝 실행 완료 시 다음 노드로 포인터(헤더 번호) 이동 및 하이라이트 갱신"""
        if 0 <= next_index < len(self.project.scenarios):
            next_scen = self.project.scenarios[next_index]
            self._set_paused_state(next_scen.id)
            self.tbl_scenarios.blockSignals(True)
            self.tbl_scenarios.setCurrentCell(next_index, 0)
            self.tbl_scenarios.clearSelection()
            self.tbl_scenarios.blockSignals(False)
            it = self.tbl_scenarios.item(next_index, 0)
            if it:
                self.tbl_scenarios.scrollToItem(it)
            self._highlight_running_row_header(next_index)
        else:
            self._highlight_running_row_header(None)
        self.btn_pause.setText("▶ 재개 (Shift+F6)")
        self.btn_pause.setEnabled(True)
        if hasattr(self, "btn_run_selected"):
            self.btn_run_selected.setEnabled(True)
        self._update_playback_status("paused")

    def _highlight_running_row_header(self, row: Optional[int]):
        """시나리오 목록 표의 행 넘버링(세로 헤더) 셀 컬러로 현재 진행 중인 노드 강조 표기"""
        self._current_running_row = row
        idx = row if row is not None else -1
        if hasattr(self.tbl_scenarios, "set_highlight_row"):
            self.tbl_scenarios.set_highlight_row(idx)

    def _on_action_sequence_started_visual(self, actions: list, scenario_name: str):
        """전체 액션 시퀀스의 모든 포인트들을 오버레이 화면상에 동시 시각화"""
        is_bg = getattr(self, "chk_background_mode", None) and self.chk_background_mode.isChecked()
        if is_bg:
            return  # 백그라운드 모드 시 사용자의 채팅/작업 포커스 방해를 원천 차단하기 위해 오버레이 팝업 억제
        if hasattr(self, "action_overlay") and self.action_overlay and hasattr(self, "chk_action_overlay") and self.chk_action_overlay.isChecked():
            self.action_overlay.set_target_hwnd(self.target_hwnd)
            self.action_overlay.show_sequence(actions, 1, scenario_name)

    def _on_action_sequence_finished_visual(self):
        """액션 시퀀스 완료 시 오버레이 화면 서서히 정리"""
        if hasattr(self, "action_overlay") and self.action_overlay:
            self.action_overlay.hide_action_delayed(500)

    def _on_action_executing_visual(self, action, index, total):
        # 1. Action overlay for click/drag coordinates on target screen (completely click-through)
        is_bg = getattr(self, "chk_background_mode", None) and self.chk_background_mode.isChecked()
        if not is_bg and hasattr(self, "action_overlay") and self.action_overlay and hasattr(self, "chk_action_overlay") and self.chk_action_overlay.isChecked():
            self.action_overlay.set_target_hwnd(self.target_hwnd)
            self.action_overlay.set_current_action_index(index, action)

        # 2. Virtual canvas target visual click effect
        if hasattr(self, "virtual_canvas_window") and self.virtual_canvas_window and self.virtual_canvas_window.isVisible():
            if hasattr(action, "action_type") and action.action_type in ("mouse_click", "mouse_drag"):
                cx = getattr(action, "x", getattr(action, "start_x", 0))
                cy = getattr(action, "y", getattr(action, "start_y", 0))
                self.virtual_canvas_window.trigger_click_effect(cx, cy)

    def _on_action_finished_visual(self, action):
        pass

    def _on_toggle_action_overlay(self, checked: bool):
        if hasattr(self, "action_overlay") and self.action_overlay:
            self.action_overlay.is_overlay_enabled = checked
            if not checked:
                self.action_overlay.clear_action()
        if hasattr(self, "_save_app_config"):
            self._save_app_config()

    def _on_toggle_floating_stop(self, checked: bool):
        if hasattr(self, "floating_stop") and self.floating_stop:
            if hasattr(self, "runner") and self.runner and self.runner.isRunning() and checked:
                self.floating_stop.show()
                self.floating_stop.raise_()
            elif not checked:
                self.floating_stop.hide()
        if hasattr(self, "_save_app_config"):
            self._save_app_config()

    def _on_toggle_background_mode(self, checked: bool):
        if hasattr(self, "runner") and self.runner and self.runner.isRunning():
            self.runner.set_background_mode(checked)
        if checked and hasattr(self, "action_overlay") and self.action_overlay:
            self.action_overlay.clear_action()
        status_text = "활성화 (마우스 독립 조작 가능, 비활성 PostMessage/PrintWindow)" if checked else "비활성화 (물리 마우스 조작 모드)"
        self._append_log("INFO", f"👻 백그라운드 제어 모드 {status_text}")
        if hasattr(self, "_save_app_config"):
            self._save_app_config()

    def _on_scenario_started(self, scenario_id: str):
        self._last_running_scenario_id = scenario_id
        for row, s in enumerate(self.project.scenarios):
            if s.id == scenario_id:
                # 행 선택(드래그 모양)을 유발하지 않고 스크롤 이동 및 헤더 녹색 하이라이트만 적용
                self.tbl_scenarios.blockSignals(True)
                self.tbl_scenarios.setCurrentCell(row, 0)
                self.tbl_scenarios.clearSelection()
                self.tbl_scenarios.blockSignals(False)
                it = self.tbl_scenarios.item(row, 0)
                if it:
                    self.tbl_scenarios.scrollToItem(it)
                self._highlight_running_row_header(row)
                if hasattr(self, "floating_stop") and self.floating_stop:
                    self.floating_stop.set_status(f"s{s.scenario_number} [{s.name}]")
                break

    def _on_scenario_completed(self, scenario_id: str, result: str):
        pass

    def _on_runner_finished(self, reason: str):
        self._clear_paused_state()
        self._last_running_scenario_id = None
        self.btn_run.setEnabled(True)
        if hasattr(self, "btn_run_idle") and self.btn_run_idle:
            self.btn_run_idle.setEnabled(True)
        if hasattr(self, "btn_run_selected"):
            self.btn_run_selected.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.btn_pause.setText("⏸ 일시정지 (Shift+F6)")
        self._update_playback_status("idle", reason=reason)
        self._highlight_running_row_header(None)
        if hasattr(self, "floating_stop") and self.floating_stop:
            self.floating_stop.hide()
        if hasattr(self, "action_overlay") and self.action_overlay:
            self.action_overlay.clear_action()
        if hasattr(self, "lbl_loop_progress"):
            dur_str = f" | 최근 루프: {WorkflowRunner._format_duration(self._last_loop_duration)}" if self._last_loop_duration > 0 else ""
            if self._current_run_loop > 0:
                self.lbl_loop_progress.setText(f"(총 {self._current_run_loop}회 완료{dur_str})")
                self.lbl_loop_progress.setStyleSheet("font-weight: bold; color: #2563eb; font-size: 8.5pt;")
            else:
                self.lbl_loop_progress.setText("(대기)")
                self.lbl_loop_progress.setStyleSheet("font-weight: bold; color: #64748b; font-size: 8.5pt;")

        # Auto-release burn-in and screensaver prevention if option is enabled and runner finished loops
        self._check_and_apply_auto_release_protection(reason)

        if hasattr(self, "update_trace_folder_size_display"):
            self.update_trace_folder_size_display()

    def _check_and_apply_auto_release_protection(self, reason: str):
        """
        If auto-release on loop finish is enabled and execution ended normally (finished loops),
        automatically unchecks and disables monitor burn-in prevention and screensaver prevention.
        """
        is_enabled = bool(
            hasattr(self, "btn_auto_release_on_finish")
            and self.btn_auto_release_on_finish
            and self.btn_auto_release_on_finish.isChecked()
        )
        if not is_enabled:
            return

        # Trigger only when loops finish normally (not when user clicks Stop)
        if reason == "완료" or "완료" in str(reason):
            released_items = []
            if hasattr(self, "chk_anti_burn") and self.chk_anti_burn and self.chk_anti_burn.isChecked():
                self.chk_anti_burn.setChecked(False)
                released_items.append("번인 방지(OFF)")
            if hasattr(self, "btn_prevent_screensaver") and self.btn_prevent_screensaver and self.btn_prevent_screensaver.isChecked():
                self.btn_prevent_screensaver.setChecked(False)
                released_items.append("화면보호기 차단(OFF)")

            if released_items:
                items_str = ", ".join(released_items)
                self._append_log("SUCCESS", f"💤 [보호 자동 해제] 시나리오 루프가 완료되어 {items_str} 설정이 자동 해제되었습니다.")
            else:
                self._append_log("INFO", "💤 [보호 자동 해제] 시나리오 루프가 완료되었습니다 (이미 보호 기능이 OFF 상태입니다).")

    def _on_loop_completed(self, completed_loop: int, total_loops: int, duration: float):
        self._last_loop_duration = duration
        dur_str = WorkflowRunner._format_duration(duration)
        if hasattr(self, "lbl_loop_progress"):
            if total_loops > 0:
                self.lbl_loop_progress.setText(f"({completed_loop} / {total_loops}회 완료 | 소요: {dur_str})")
            else:
                self.lbl_loop_progress.setText(f"({completed_loop}회 완료 | 소요: {dur_str})")
            self.lbl_loop_progress.setStyleSheet("font-weight: bold; color: #16a34a; font-size: 8.5pt;")

        # 전체 시나리오 한번 돌 때만 추적 폴더 용량 체크 갱신
        if hasattr(self, "update_trace_folder_size_display"):
            self.update_trace_folder_size_display()

    def _on_loop_progress(self, current_loop: int, total_loops: int):
        self._current_run_loop = current_loop
        dur_str = f" | 이전 루프: {WorkflowRunner._format_duration(self._last_loop_duration)}" if self._last_loop_duration > 0 else ""
        if hasattr(self, "lbl_loop_progress"):
            if total_loops > 0:
                self.lbl_loop_progress.setText(f"({current_loop} / {total_loops}회 진행 중{dur_str})")
            else:
                self.lbl_loop_progress.setText(f"({current_loop}회 진행 중{dur_str})")
            self.lbl_loop_progress.setStyleSheet("font-weight: bold; color: #16a34a; font-size: 8.5pt;")
