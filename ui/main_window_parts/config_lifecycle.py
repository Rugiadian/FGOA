"""
Config & Lifecycle Management Mixin for MainWindow.
Handles window geometry persistence, app settings load/save (fgoa_config.json),
global hotkeys (F6/Shift+F6/F12), anti-burn lifecycle handlers, and window events.
"""
import os
import json
from typing import Optional, Dict, Any

from PyQt5.QtCore import QByteArray, QPoint, Qt
from PyQt5.QtWidgets import QApplication

from core.version import __version__
from core.config import get_config_filepath
from core.models import Project
from core.global_hotkey import GlobalHotkeyListener
from core.power_manager import PowerManager
from ui.floating_stop_widget import GlobalFloatingStopWidget
from ui.anti_burn_in_overlay import AntiBurnInOverlay

TEMP_RELOAD_FILE = "_temp_reload_project.json"


class MainWindowConfigLifecycleMixin:
    """Mixin providing configuration persistence, hotkeys, anti-burn and lifecycle events."""

    def _init_global_hotkey_and_floating_stop(self):
        """Initializes global F6 keyboard listener and always-on-top floating emergency stop widget."""
        self.global_hotkey = GlobalHotkeyListener(None)
        self.global_hotkey.sig_stop_hotkey.connect(self._on_global_hotkey_stop)
        self.global_hotkey.sig_pause_hotkey.connect(self._on_global_hotkey_pause)
        self.global_hotkey.sig_anti_burn_escape.connect(self._on_anti_burn_emergency_escape)
        self.global_hotkey.start()
        self.destroyed.connect(self._cleanup_global_hotkey)

        self.floating_stop = GlobalFloatingStopWidget(None)
        self.floating_stop.sig_stop_requested.connect(self._on_stop_execution)
        self.floating_stop.sig_pause_requested.connect(self._on_pause_execution)

    def _cleanup_global_hotkey(self):
        if hasattr(self, "global_hotkey") and self.global_hotkey:
            try:
                self.global_hotkey.stop_listening()
            except Exception:
                pass

    def _on_global_hotkey_stop(self):
        """Global F6 / Pause hotkey handler (operates system-wide even when FGOA is not focused)."""
        if hasattr(self, "runner") and self.runner and self.runner.isRunning():
            self._append_log("WARN", "🛑 [전역 단축키] F6 긴급 정지가 수신되었습니다.")
            self._on_stop_execution()

    def _on_global_hotkey_pause(self):
        """Global Shift+F6 hotkey handler (toggles pause/resume system-wide)."""
        if hasattr(self, "runner") and self.runner and self.runner.isRunning():
            is_paused = getattr(self.runner, "_is_paused", False)
            state_desc = "재개" if is_paused else "일시정지"
            self._append_log("INFO", f"⏸ [전역 단축키] Shift+F6 {state_desc}가 수신되었습니다.")
            self._on_pause_execution()

    def _on_anti_burn_emergency_escape(self):
        """Global F12 emergency escape handler: immediately aborts anti-burn overlay."""
        aborted = AntiBurnInOverlay.escape_all()
        if aborted:
            self._append_log("WARN", "🚨 [번인 긴급탈출] F12 단축키가 감지되어 번인 방지 화면이 즉시 강제 해제되었습니다.")

    def _update_window_title(self):
        """Update window title with application version and current project filename."""
        title = f"FGOA v{__version__} - 화면 인식 스마트 윈도우 오토 툴"
        if getattr(self, "current_project_path", None):
            proj_name = os.path.basename(self.current_project_path)
            title = f"{title} [{proj_name}]"
        self.setWindowTitle(title)

    def _mark_dirty(self):
        """Marks the current project or inspector as modified and updates state."""
        if hasattr(self, "inspector") and self.inspector:
            self.inspector._mark_dirty()
        self._update_window_title()

    def _check_reload_state(self) -> bool:
        """Restore project state if reloading after code modification."""
        if os.path.exists(TEMP_RELOAD_FILE):
            try:
                with open(TEMP_RELOAD_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.project = Project.from_dict(data)
                os.remove(TEMP_RELOAD_FILE)
                return True
            except Exception:
                pass
        return False

    def _load_app_config(self):
        cfg_file = get_config_filepath()
        if os.path.exists(cfg_file):
            try:
                with open(cfg_file, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    self._cached_config = cfg
                    self.current_theme = cfg.get("theme", "light")
                    self.current_layout_name = cfg.get("layout_name", "기본 3열 (Default)")
                    self.default_layout_name = cfg.get("default_layout_name", "기본 3열 (Default)")
                    self.custom_layouts = cfg.get("custom_layouts", {})
                    self._saved_dock_state = cfg.get("dock_layout_state", None)
                    self.last_project_path = cfg.get("last_project_path", None)
                    self._playback_position = cfg.get("playback_position", "bottom")
                    self._options_position = cfg.get("options_position", "bottom")
                    self._last_config_target_title = cfg.get("last_target_title", "")
                    if hasattr(self, "project") and hasattr(self.project, "target_client_width"):
                        self.project.target_client_width = cfg.get("last_target_width", 1600)
                        self.project.target_client_height = cfg.get("last_target_height", 900)
                        self.project.target_window_title = self._last_config_target_title

                    # If UI controls are already initialized, apply them immediately
                    self._apply_ui_config(cfg)

                    # Restore window geometry (exact position, size, maximized state, screen)
                    geom_hex = cfg.get("window_geometry")
                    restored = False
                    if geom_hex:
                        try:
                            restored = self.restoreGeometry(QByteArray.fromHex(geom_hex.encode()))
                        except Exception:
                            restored = False
                    if not restored:
                        w = cfg.get("window_width")
                        h = cfg.get("window_height")
                        x = cfg.get("window_x")
                        y = cfg.get("window_y")
                        if w and h:
                            self.resize(max(1020, int(w)), max(650, int(h)))
                        if x is not None and y is not None:
                            try:
                                screens = QApplication.screens()
                                on_screen = any(s.geometry().contains(QPoint(int(x), int(y))) for s in screens)
                                if on_screen:
                                    self.move(int(x), int(y))
                            except Exception:
                                self.move(int(x), int(y))
                        if cfg.get("window_is_maximized", False):
                            self.showMaximized()
            except Exception:
                pass

    def _apply_ui_config(self, cfg: Optional[Dict[str, Any]] = None):
        """Applies loaded user configuration to UI widgets and overlays safely without trigger cascades."""
        if cfg is None:
            cfg = getattr(self, "_cached_config", None)
        if not cfg:
            return

        # 1. Anti-burn in settings (번인 방지: 전체 화면 모드 전용)
        burn_mode = 2
        burn_interval = cfg.get("anti_burn_interval_min", 5)
        burn_hold = cfg.get("anti_burn_hold_min", 1)
        burn_enabled = cfg.get("anti_burn_enabled", False)

        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.set_mode(2)

        if hasattr(self, "combo_anti_burn_mode") and self.combo_anti_burn_mode:
            idx = self.combo_anti_burn_mode.findData(burn_mode)
            if idx >= 0:
                self.combo_anti_burn_mode.blockSignals(True)
                self.combo_anti_burn_mode.setCurrentIndex(idx)
                self.combo_anti_burn_mode.blockSignals(False)

        if hasattr(self, "spin_anti_burn_min") and self.spin_anti_burn_min:
            self.spin_anti_burn_min.blockSignals(True)
            self.spin_anti_burn_min.setValue(burn_interval)
            self.spin_anti_burn_min.blockSignals(False)

        if hasattr(self, "spin_anti_burn_hold_min") and self.spin_anti_burn_hold_min:
            self.spin_anti_burn_hold_min.blockSignals(True)
            self.spin_anti_burn_hold_min.setValue(burn_hold)
            self.spin_anti_burn_hold_min.blockSignals(False)

        if hasattr(self, "chk_anti_burn") and self.chk_anti_burn:
            self.chk_anti_burn.blockSignals(True)
            self.chk_anti_burn.setChecked(burn_enabled)
            self.chk_anti_burn.blockSignals(False)

        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.set_mode(burn_mode)
            self.anti_burn_overlay.set_interval_minutes(burn_interval)
            self.anti_burn_overlay.set_hold_minutes(burn_hold)
            self.anti_burn_overlay.set_enabled(burn_enabled)

        # 2. Action Overlay (조작 시각화)
        action_overlay_enabled = cfg.get("action_overlay_enabled", True)
        if hasattr(self, "chk_action_overlay") and self.chk_action_overlay:
            self.chk_action_overlay.blockSignals(True)
            self.chk_action_overlay.setChecked(action_overlay_enabled)
            self.chk_action_overlay.blockSignals(False)
        if hasattr(self, "action_overlay") and self.action_overlay:
            self.action_overlay.is_overlay_enabled = action_overlay_enabled

        # 3. Global Floating Stop (전역 플로팅 정지)
        floating_stop_enabled = cfg.get("floating_stop_enabled", False)
        if hasattr(self, "chk_floating_stop") and self.chk_floating_stop:
            self.chk_floating_stop.blockSignals(True)
            self.chk_floating_stop.setChecked(floating_stop_enabled)
            self.chk_floating_stop.blockSignals(False)

        # Background mode (백그라운드 제어)
        background_mode_enabled = cfg.get("background_mode_enabled", False)
        if hasattr(self, "chk_background_mode") and self.chk_background_mode:
            self.chk_background_mode.blockSignals(True)
            self.chk_background_mode.setChecked(background_mode_enabled)
            self.chk_background_mode.blockSignals(False)

        # 4. Hot Reload (코드 자동 리로드)
        hot_reload_enabled = cfg.get("hot_reload_enabled", False)
        if hasattr(self, "chk_hot_reload") and self.chk_hot_reload:
            self.chk_hot_reload.blockSignals(True)
            self.chk_hot_reload.setChecked(hot_reload_enabled)
            self.chk_hot_reload.blockSignals(False)

        # 5. Log Autoscroll (자동 스크롤)
        autoscroll_enabled = cfg.get("autoscroll_enabled", True)
        if hasattr(self, "chk_autoscroll") and self.chk_autoscroll:
            self.chk_autoscroll.blockSignals(True)
            self.chk_autoscroll.setChecked(autoscroll_enabled)
            self.chk_autoscroll.blockSignals(False)

        # 5-1. Robust Trace Mode (강력 로그추적)
        robust_trace_en = cfg.get("robust_trace_enabled", False)
        if hasattr(self, "chk_robust_trace") and self.chk_robust_trace:
            self.chk_robust_trace.blockSignals(True)
            self.chk_robust_trace.setChecked(robust_trace_en)
            self.chk_robust_trace.blockSignals(False)

        # 5-2. Prevent Screensaver Mode (화면보호기 차단)
        prevent_ss_en = cfg.get("prevent_screensaver_enabled", True)
        if hasattr(self, "btn_prevent_screensaver") and self.btn_prevent_screensaver:
            self.btn_prevent_screensaver.blockSignals(True)
            self.btn_prevent_screensaver.setChecked(prevent_ss_en)
            if hasattr(self, "_update_prevent_screensaver_btn_ui"):
                self._update_prevent_screensaver_btn_ui(prevent_ss_en)
            self.btn_prevent_screensaver.blockSignals(False)

        # 5-3. Auto Release Protection on Finish (루프 종료 시 번인/화면보호기 해제)
        auto_release_en = cfg.get("auto_release_protection_on_finish", False)
        if hasattr(self, "btn_auto_release_on_finish") and self.btn_auto_release_on_finish:
            self.btn_auto_release_on_finish.blockSignals(True)
            self.btn_auto_release_on_finish.setChecked(auto_release_en)
            if hasattr(self, "_update_auto_release_protection_btn_ui"):
                self._update_auto_release_protection_btn_ui(auto_release_en)
            self.btn_auto_release_on_finish.blockSignals(False)

        # 5-4. Maximum Runtime Limit (루프 최대 실행 시간 제한)
        max_rt_en = cfg.get("max_runtime_enabled", False)
        max_rt_min = cfg.get("max_runtime_minutes", 20)
        if hasattr(self, "chk_max_runtime") and self.chk_max_runtime:
            self.chk_max_runtime.blockSignals(True)
            self.chk_max_runtime.setChecked(max_rt_en)
            self.chk_max_runtime.blockSignals(False)
        if hasattr(self, "spin_max_runtime_min") and self.spin_max_runtime_min:
            self.spin_max_runtime_min.blockSignals(True)
            self.spin_max_runtime_min.setValue(max(1, int(max_rt_min)))
            self.spin_max_runtime_min.blockSignals(False)

        # 6. Scenario Table Column Visibility (시나리오 테이블 열 표시 여부)
        cols_vis = cfg.get("scenario_columns_visible")
        if isinstance(cols_vis, dict) and hasattr(self, "tbl_scenarios") and self.tbl_scenarios:
            self.tbl_scenarios.set_column_visibility_state(cols_vis)

        # 7. Scenario Order Lock (시나리오 순서 드래그 앤 드롭 잠금)
        order_locked = cfg.get("scenario_order_locked", False)
        if hasattr(self, "btn_lock_scenario_order") and self.btn_lock_scenario_order:
            self.btn_lock_scenario_order.blockSignals(True)
            self.btn_lock_scenario_order.setChecked(order_locked)
            if hasattr(self, "_update_lock_scenario_order_btn_ui"):
                self._update_lock_scenario_order_btn_ui(order_locked)
            if hasattr(self, "tbl_scenarios") and self.tbl_scenarios:
                self.tbl_scenarios.set_reorder_locked(order_locked)
            self.btn_lock_scenario_order.blockSignals(False)

        # 7-B. Layout Lock State
        layout_locked = bool(cfg.get("layout_locked", False))
        if hasattr(self, "btn_lock_layout") and self.btn_lock_layout:
            self.btn_lock_layout.blockSignals(True)
            self.btn_lock_layout.setChecked(layout_locked)
            self.btn_lock_layout.blockSignals(False)
        if hasattr(self, "set_layout_locked"):
            self.set_layout_locked(layout_locked, save=False)

        # 8 & 9. Playback & Options Toolbar Position (플레이백 및 실행 옵션 패널 상단/하단/탈착 배치)
        # 만약 저장된 도크 레이아웃 상태가 성공적으로 복원되었다면, addDockWidget을 다시 호출하여
        # 복원된 기하학적 형태(geometry)와 스플리터 비율을 파괴하지 않고, 실제 도크 상태로부터 버튼 UI만 동기화합니다.
        if getattr(self, "_saved_dock_state", None):
            if hasattr(self, "_sync_dock_position_state"):
                self._sync_dock_position_state()
        else:
            playback_pos = cfg.get("playback_position", "bottom")
            if hasattr(self, "set_playback_position"):
                self.set_playback_position(playback_pos, save=False)

            options_pos = cfg.get("options_position", "bottom")
            if hasattr(self, "set_options_position"):
                self.set_options_position(options_pos, save=False)

    def _save_app_config(self):
        try:
            cfg_file = get_config_filepath()
            cfg = {}
            if os.path.exists(cfg_file):
                try:
                    with open(cfg_file, "r", encoding="utf-8") as f:
                        cfg = json.load(f)
                except Exception:
                    pass

            is_maximized = self.isMaximized()
            if is_maximized:
                norm_geo = self.normalGeometry()
                win_x = norm_geo.x()
                win_y = norm_geo.y()
                win_w = norm_geo.width()
                win_h = norm_geo.height()
            else:
                win_x = self.x()
                win_y = self.y()
                win_w = self.width()
                win_h = self.height()

            cfg.update({
                "theme": getattr(self, "current_theme", "light"),
                "window_x": win_x,
                "window_y": win_y,
                "window_width": win_w,
                "window_height": win_h,
                "window_is_maximized": is_maximized,
                "window_geometry": self.saveGeometry().toHex().data().decode(),
                "last_target_title": (getattr(self.project, "target_window_title", "") if hasattr(self, "project") else "") or getattr(self, "_last_config_target_title", ""),
                "last_target_width": getattr(self.project, "target_client_width", 1600) if hasattr(self, "project") else 1600,
                "last_target_height": getattr(self.project, "target_client_height", 900) if hasattr(self, "project") else 900,
                "layout_name": getattr(self, "current_layout_name", "기본 3열 (Default)"),
                "default_layout_name": getattr(self, "default_layout_name", "기본 3열 (Default)"),
                "custom_layouts": getattr(self, "custom_layouts", {}),
                "last_project_path": getattr(self, "current_project_path", None),
            })

            # Save UI controls state safely (only overwrite if widget exists to avoid erasing loaded configs)
            if hasattr(self, "chk_anti_burn") and self.chk_anti_burn:
                cfg["anti_burn_enabled"] = self.chk_anti_burn.isChecked()
            cfg["anti_burn_mode"] = 2
            if hasattr(self, "spin_anti_burn_min") and self.spin_anti_burn_min:
                cfg["anti_burn_interval_min"] = self.spin_anti_burn_min.value()
            if hasattr(self, "spin_anti_burn_hold_min") and self.spin_anti_burn_hold_min:
                cfg["anti_burn_hold_min"] = self.spin_anti_burn_hold_min.value()
            if hasattr(self, "chk_action_overlay") and self.chk_action_overlay:
                cfg["action_overlay_enabled"] = self.chk_action_overlay.isChecked()
            if hasattr(self, "chk_floating_stop") and self.chk_floating_stop:
                cfg["floating_stop_enabled"] = self.chk_floating_stop.isChecked()
            if hasattr(self, "chk_background_mode") and self.chk_background_mode:
                cfg["background_mode_enabled"] = self.chk_background_mode.isChecked()
            if hasattr(self, "chk_hot_reload") and self.chk_hot_reload:
                cfg["hot_reload_enabled"] = self.chk_hot_reload.isChecked()
            if hasattr(self, "chk_autoscroll") and self.chk_autoscroll:
                cfg["autoscroll_enabled"] = self.chk_autoscroll.isChecked()
            if hasattr(self, "chk_robust_trace") and self.chk_robust_trace:
                cfg["robust_trace_enabled"] = self.chk_robust_trace.isChecked()
            if hasattr(self, "btn_prevent_screensaver") and self.btn_prevent_screensaver:
                cfg["prevent_screensaver_enabled"] = self.btn_prevent_screensaver.isChecked()
            if hasattr(self, "btn_auto_release_on_finish") and self.btn_auto_release_on_finish:
                cfg["auto_release_protection_on_finish"] = self.btn_auto_release_on_finish.isChecked()
            if hasattr(self, "chk_max_runtime") and self.chk_max_runtime:
                cfg["max_runtime_enabled"] = self.chk_max_runtime.isChecked()
            if hasattr(self, "spin_max_runtime_min") and self.spin_max_runtime_min:
                cfg["max_runtime_minutes"] = self.spin_max_runtime_min.value()
            if hasattr(self, "tbl_scenarios") and self.tbl_scenarios:
                cfg["scenario_columns_visible"] = self.tbl_scenarios.get_column_visibility_state()
            if hasattr(self, "btn_lock_scenario_order") and self.btn_lock_scenario_order:
                cfg["scenario_order_locked"] = self.btn_lock_scenario_order.isChecked()
            if hasattr(self, "btn_lock_layout") and self.btn_lock_layout:
                cfg["layout_locked"] = self.btn_lock_layout.isChecked()
            # Sync actual current dock placement for playback & options
            if hasattr(self, "dock_playback") and self.dock_playback:
                if self.dock_playback.isFloating():
                    self._playback_position = "float"
                else:
                    area = self.dockWidgetArea(self.dock_playback)
                    self._playback_position = "top" if area == Qt.TopDockWidgetArea else "bottom"
            if hasattr(self, "_playback_position"):
                cfg["playback_position"] = self._playback_position

            if hasattr(self, "dock_options") and self.dock_options:
                if self.dock_options.isFloating():
                    self._options_position = "float"
                else:
                    area = self.dockWidgetArea(self.dock_options)
                    self._options_position = "top" if area == Qt.TopDockWidgetArea else "bottom"
            if hasattr(self, "_options_position"):
                cfg["options_position"] = self._options_position

            self._cached_config = cfg

            preserve_saved_state = (
                getattr(self, "_initializing_layout", False)
                or getattr(self, "_in_dock_state_restore", False)
            ) or (
                getattr(self, "_layout_restore_pending", False) and self.isVisible()
            )
            if preserve_saved_state and getattr(self, "_saved_dock_state", None):
                # 시작 직후 도크 비율 복원이 끝나기 전에는 (창 크기가 확정되지 않아) 틀어진 중간 상태가
                # 저장되지 않도록, 마지막으로 저장된 레이아웃을 그대로 유지합니다.
                cfg["dock_layout_state"] = self._saved_dock_state
            elif hasattr(self, "saveState"):
                try:
                    cfg["dock_layout_state"] = self.saveState().toHex().data().decode()
                    self._saved_dock_state = cfg["dock_layout_state"]
                except Exception:
                    pass
            from ui.coordinate_picker_dialog import CoordinatePickerDialog
            last_img = CoordinatePickerDialog.get_last_used_image_path()
            if last_img:
                cfg["last_picker_image_path"] = last_img
            with open(cfg_file, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def closeEvent(self, event):
        PowerManager.allow_screensaver()
        if hasattr(self, "runner") and self.runner and self.runner.isRunning():
            try:
                self.runner.stop()
                self.runner.wait(1000)
            except Exception:
                pass
        if hasattr(self, "_config_save_timer") and self._config_save_timer:
            self._config_save_timer.stop()
        if hasattr(self, "global_hotkey") and self.global_hotkey:
            try:
                self.global_hotkey.stop_listening()
            except Exception:
                pass
        if hasattr(self, "floating_stop") and self.floating_stop:
            try:
                self.floating_stop.close()
            except Exception:
                pass
        if hasattr(self, "action_overlay") and self.action_overlay:
            try:
                self.action_overlay.close()
            except Exception:
                pass
        if hasattr(self, "virtual_canvas_window") and self.virtual_canvas_window:
            try:
                self.virtual_canvas_window.close()
            except Exception:
                pass
        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            try:
                self.anti_burn_overlay.cleanup()
            except Exception:
                pass
        self._save_app_config()
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "_schedule_deferred_dock_restore"):
            self._schedule_deferred_dock_restore()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.update_geometry()
        if getattr(self, "_layout_restore_pending", False) and self.isVisible():
            # 창 크기가 아직 정착 중(최대화 적용 등)이면 복원 타이머를 다시 미룹니다.
            self._schedule_deferred_dock_restore()
        if hasattr(self, "_config_save_timer") and self._config_save_timer:
            self._config_save_timer.start()

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "_config_save_timer") and self._config_save_timer:
            self._config_save_timer.start()

    def _on_toggle_anti_burn(self, checked: bool):
        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.set_enabled(checked)
            self._save_app_config()
            mins = self.spin_anti_burn_min.value() if hasattr(self, "spin_anti_burn_min") else 5
            hold_mins = self.spin_anti_burn_hold_min.value() if hasattr(self, "spin_anti_burn_hold_min") else 1
            if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
                self.anti_burn_overlay.set_mode(2)
            mode_name = "데스크탑 전체 화면"
            if checked:
                self._append_log("INFO", f"🖥️ [모니터 번인 방지] {mode_name} {mins}분 주기 / {hold_mins}분 블랙 유지 화면 전환 활성화 (조작 간섭 없음)")
            else:
                self._append_log("INFO", "🖥️ [모니터 번인 방지] 비활성화됨")

    def _on_anti_burn_mode_changed(self, index: int):
        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.set_mode(2)
        self._save_app_config()

    def _on_test_anti_burn(self):
        if not hasattr(self, "anti_burn_overlay") or not self.anti_burn_overlay:
            return
        if self.anti_burn_overlay.is_transitioning():
            self.anti_burn_overlay.stop_transition()
            self._append_log("INFO", "🖥️ [모니터 번인 방지] 번인 방지 테스트 중지됨")
        else:
            if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
                self.anti_burn_overlay.set_mode(2)
            mode_name = "데스크탑 전체 화면"
            hold_mins = self.spin_anti_burn_hold_min.value() if hasattr(self, "spin_anti_burn_hold_min") else 1
            self._append_log("INFO", f"🖥️ [모니터 번인 방지] {mode_name} 블랙 화면 전환 효과 테스트 시작 ({hold_mins}분 유지, 조작 간섭 없음)")
            self.anti_burn_overlay.start_transition()

    def _on_anti_burn_started(self):
        if hasattr(self, "btn_test_anti_burn") and self.btn_test_anti_burn:
            self.btn_test_anti_burn.setText("⏹ 중지")

    def _on_anti_burn_finished(self):
        if hasattr(self, "btn_test_anti_burn") and self.btn_test_anti_burn:
            self.btn_test_anti_burn.setText("🧪 테스트")

    def _on_anti_burn_interval_changed(self, val: int):
        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.set_interval_minutes(val)
            self._save_app_config()

    def _on_anti_burn_hold_changed(self, val: int):
        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.set_hold_minutes(val)
            self._save_app_config()

    def _on_toggle_max_runtime(self, checked: bool):
        mins = self.spin_max_runtime_min.value() if hasattr(self, "spin_max_runtime_min") else 20
        status_str = f"활성화 (제한: {mins}분)" if checked else "비활성화"
        self._append_log("INFO", f"⏱️ [루프 시간 제한] 시나리오 최대 실행 시간 제한이 {status_str}되었습니다.")
        if hasattr(self, "runner") and self.runner and self.runner.isRunning():
            seconds = (mins * 60.0) if checked else 0.0
            self.runner.set_max_runtime_seconds(seconds)
        if hasattr(self, "_save_app_config"):
            self._save_app_config()

    def _on_max_runtime_changed(self, val: int):
        if hasattr(self, "chk_max_runtime") and self.chk_max_runtime and self.chk_max_runtime.isChecked():
            if hasattr(self, "runner") and self.runner and self.runner.isRunning():
                self.runner.set_max_runtime_seconds(val * 60.0)
        if hasattr(self, "_save_app_config"):
            self._save_app_config()

    def __del__(self):
        if hasattr(self, "global_hotkey") and self.global_hotkey:
            try:
                self.global_hotkey.stop_listening()
            except Exception:
                pass
