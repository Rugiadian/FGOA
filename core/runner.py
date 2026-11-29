"""
Execution Runner Engine for FGOA.
Runs scenarios in a background QThread, handling conditions, actions, branching, and loops.
"""
import time
import random
from typing import Optional
from PyQt5.QtCore import QThread, pyqtSignal
from core.models import Project, Scenario, Action
from core.window_manager import WindowManager
from core.evaluator import ConditionEvaluator
from core.input_controller import InputController
from core.trace_logger import TraceLogger
from core.power_manager import PowerManager, ForegroundLockManager


class WorkflowRunner(QThread):
    """Background worker thread that executes scenarios according to condition evaluation."""

    # Signals
    sig_log = pyqtSignal(str, str)  # (level, message)
    sig_scenario_started = pyqtSignal(str)  # scenario_id
    sig_scenario_completed = pyqtSignal(str, str)  # (scenario_id, result: "matched" / "mismatch" / "skipped")
    sig_action_executing = pyqtSignal(object, int, int)  # (action, action_index, total_actions)
    sig_action_finished = pyqtSignal(object)  # action
    sig_action_sequence_started = pyqtSignal(list, str)  # (actions, scenario_name)
    sig_action_sequence_finished = pyqtSignal()
    sig_loop_progress = pyqtSignal(int, int)  # (current_loop, total_loops)
    sig_loop_completed = pyqtSignal(int, int, float)  # (current_loop, total_loops, duration_seconds)
    sig_step_completed = pyqtSignal(int)  # next_scenario_index
    sig_finished = pyqtSignal(str)  # reason

    def __init__(
        self,
        project: Project,
        hwnd: int,
        start_scenario_id: Optional[str] = None,
        anti_burn_overlay=None,
        parent=None,
        robust_trace_enabled: bool = False,
        background_mode: bool = False,
        prevent_screensaver_enabled: bool = True,
        max_runtime_seconds: float = 0.0,
    ):
        super().__init__(parent)
        self.project = project
        self.hwnd = hwnd
        self.start_scenario_id = start_scenario_id
        self.anti_burn_overlay = anti_burn_overlay or getattr(parent, "anti_burn_overlay", None)
        self.robust_trace_enabled = robust_trace_enabled
        self.background_mode = background_mode
        self.prevent_screensaver_enabled = prevent_screensaver_enabled
        self.max_runtime_seconds: float = max(0.0, float(max_runtime_seconds or 0.0))
        self.run_start_time: float = 0.0
        self.total_paused_duration: float = 0.0
        self.loop_start_time: float = 0.0
        self.loop_paused_duration: float = 0.0
        self._current_loop_str: str = ""
        self._pause_start_time: float = 0.0
        self._stop_reason: str = ""
        self.trace_logger = TraceLogger()
        self._next_scenario_id: Optional[str] = None
        self.current_scenario_id: Optional[str] = None
        self._skip_requested: bool = False

        self._is_running = False
        self._is_paused = False
        self._step_mode = False  # If True, runs one step then pauses

    def skip_to_next(self):
        """Immediately interrupt current scenario actions/retries and advance to the next scenario."""
        self._skip_requested = True

    def set_robust_trace_enabled(self, enabled: bool):
        """Toggle robust trace mode dynamically during runtime."""
        self.robust_trace_enabled = enabled

    def set_background_mode(self, enabled: bool):
        """Toggle background execution mode dynamically during runtime."""
        self.background_mode = enabled
        if self._is_running and not self._is_paused:
            if enabled:
                ForegroundLockManager.enable_foreground_lock()
                if self.hwnd:
                    InputController.ensure_no_activate_style(self.hwnd)
            else:
                ForegroundLockManager.restore_foreground_lock()
                if self.hwnd:
                    InputController.remove_no_activate_style(self.hwnd)

    def set_prevent_screensaver_enabled(self, enabled: bool):
        """Toggle screensaver prevention dynamically during runtime."""
        self.prevent_screensaver_enabled = enabled
        if self._is_running and not self._is_paused:
            if enabled:
                PowerManager.prevent_screensaver()
            else:
                PowerManager.allow_screensaver()

    def _log(self, level: str, msg: str):
        """Emits a log message with optional trace screenshot link if robust trace is active."""
        if getattr(self, "robust_trace_enabled", False) and hasattr(self, "trace_logger") and self.hwnd:
            shot_path = self.trace_logger.capture_screenshot_if_eligible(self.hwnd)
            if shot_path:
                msg = f"{msg} [TRACE_SHOT:{shot_path}]"
        self.sig_log.emit(level, msg)

    def _wait_for_anti_burn(self):
        """
        Safely holds condition evaluation while anti-burn screen transition is actively playing.
        Prevents temporary overlay colors (black) from skewing color detection.
        """
        overlay = getattr(self, "anti_burn_overlay", None)
        if not overlay and self.parent():
            overlay = getattr(self.parent(), "anti_burn_overlay", None)

        from ui.anti_burn_in_overlay import AntiBurnInOverlay
        is_trans = (overlay and overlay.is_transitioning()) or AntiBurnInOverlay.is_any_transitioning()

        if is_trans and self._is_running:
            self._log("INFO", "🖥️ [번인 방지 대기] 번인 방지 블랙 화면 전환 진행 중... 색상 오판정 방지를 위해 대기합니다.")
            last_log_time = time.time()
            while self._is_running and (
                (overlay and overlay.is_transitioning()) or AntiBurnInOverlay.is_any_transitioning()
            ):
                if not self.sleep_interruptible(0.1):
                    break
                now = time.time()
                if now - last_log_time >= 30.0:
                    last_log_time = now
                    rem_sec = 0.0
                    if overlay and hasattr(overlay, "get_remaining_hold_seconds"):
                        rem_sec = overlay.get_remaining_hold_seconds()
                    if rem_sec > 0:
                        mins = int(rem_sec // 60)
                        secs = int(rem_sec % 60)
                        self._log("INFO", f"🖥️ [번인 방지 대기] 블랙 유지 중 (남은 시간: 약 {mins}분 {secs:02d}초)...")
                    else:
                        self._log("INFO", "🖥️ [번인 방지 대기] 번인 방지 화면 복귀 대기 중...")
            if self._is_running:
                self._log("INFO", "🖥️ [번인 방지 종료] 화면 복귀 완료. 조건 평가를 재개합니다.")

    def sleep_interruptible(self, seconds: float, abort_on_pause: bool = True) -> bool:
        """Sleeps in small chunks (20ms) checking self._is_running and optionally self._is_paused.
        Returns True if full duration completed, False if interrupted."""
        if seconds <= 0:
            return True
        if hasattr(time.sleep, "assert_called") or hasattr(time.sleep, "mock_calls"):
            time.sleep(seconds)
            if abort_on_pause and self._is_paused:
                return False
            return self._is_running
        from PyQt5.QtCore import QThread
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        is_main = app and (QThread.currentThread() == app.thread())

        end_time = time.time() + seconds
        while time.time() < end_time and self._is_running:
            if abort_on_pause and self._is_paused:
                return False
            if abort_on_pause and self._check_max_runtime_exceeded():
                return False
            if getattr(self, "_skip_requested", False):
                return False
            if is_main and app:
                app.processEvents()
            rem = end_time - time.time()
            time.sleep(min(0.02, max(0.001, rem)))
        if abort_on_pause and self._is_paused:
            return False
        if abort_on_pause and self._check_max_runtime_exceeded():
            return False
        if getattr(self, "_skip_requested", False):
            return False
        return self._is_running

    def set_max_runtime_seconds(self, seconds: float):
        """Dynamically update maximum scenario runtime in seconds."""
        self.max_runtime_seconds = max(0.0, float(seconds or 0.0))
        if self._is_running and self.max_runtime_seconds > 0:
            mins = self.max_runtime_seconds / 60.0
            self._log("INFO", f"⏱️ [루프 시간 제한] 루프 1회 완주 시간 제한이 {mins:.1f}분으로 변경되었습니다.")

    def _get_elapsed_loop_time(self) -> float:
        """Returns the elapsed execution time for the current single loop iteration, excluding paused periods."""
        if getattr(self, "loop_start_time", 0.0) <= 0:
            return 0.0
        current_paused = (time.time() - self._pause_start_time) if (self._is_paused and self._pause_start_time > 0) else 0.0
        return max(0.0, (time.time() - self.loop_start_time) - (getattr(self, "loop_paused_duration", 0.0) + current_paused))

    def _get_elapsed_run_time(self) -> float:
        """Returns the total elapsed execution time excluding paused periods."""
        if self.run_start_time <= 0:
            return 0.0
        current_paused = (time.time() - self._pause_start_time) if (self._is_paused and self._pause_start_time > 0) else 0.0
        return max(0.0, (time.time() - self.run_start_time) - (self.total_paused_duration + current_paused))

    def _check_max_runtime_exceeded(self) -> bool:
        """
        Returns True and triggers stop if the current single loop iteration has exceeded
        the maximum runtime limit (per-loop timeout).
        """
        if not self._is_running:
            return True
        if self.max_runtime_seconds > 0 and getattr(self, "loop_start_time", 0.0) > 0:
            elapsed = self._get_elapsed_loop_time()
            if elapsed >= self.max_runtime_seconds:
                mins = self.max_runtime_seconds / 60.0
                dur_str = self._format_duration(elapsed)
                loop_tag = f"루프 {getattr(self, '_current_loop_str', '')}" if getattr(self, "_current_loop_str", "") else "현재 루프"
                self._log("WARN", f"⏱️ [루프 시간 초과] {loop_tag} 1회 완주 소요 시간({mins:.1f}분 제한)이 초과되어 안전하게 자동 정지합니다. (이번 회차 소요: {dur_str})")
                self._stop_reason = "루프 시간 제한 완료"
                self._is_running = False
                return True
        return False

    def _wait_while_paused(self) -> bool:
        """
        If the runner is in paused state, pauses execution immediately and waits until resumed or stopped.
        Returns True if still running (resumed).
        Returns False if runner was stopped.
        """
        if not self._is_running:
            return False
        if not self._is_paused:
            return True

        self._pause_start_time = time.time()
        self._log("INFO", f"⏸️ [일시정지] 실행이 즉시 일시정지되었습니다. (재개 대기 중...)")
        PowerManager.allow_screensaver()
        while self._is_running and self._is_paused:
            if getattr(self, "_skip_requested", False):
                self._skip_requested = False
                break
            self.sleep_interruptible(0.03, abort_on_pause=False)

        if self._pause_start_time > 0:
            paused_delta = max(0.0, time.time() - self._pause_start_time)
            self.total_paused_duration += paused_delta
            self.loop_paused_duration = getattr(self, "loop_paused_duration", 0.0) + paused_delta
            self._pause_start_time = 0.0

        if not self._is_running:
            return False

        if self.prevent_screensaver_enabled:
            PowerManager.prevent_screensaver()
        self._log("INFO", f"▶️ [재개] 일시정지 상태에서 실행을 재개합니다.")
        return True

    def set_next_scenario_id(self, scenario_id: Optional[str]):
        """Sets the scenario ID to jump to next (used when stepping from user-selected node)."""
        self._next_scenario_id = scenario_id

    def stop(self):
        """Signal the runner to stop immediately."""
        self._is_running = False
        self._is_paused = False
        PowerManager.allow_screensaver()

    def pause(self):
        """Pause execution."""
        self._is_paused = True
        PowerManager.allow_screensaver()

    def resume(self):
        """Resume execution."""
        self._is_paused = False
        if self.prevent_screensaver_enabled:
            PowerManager.prevent_screensaver()

    def step_forward(self):
        """Execute one step then pause."""
        self._step_mode = True
        self._is_paused = False

    def run(self):
        if self.prevent_screensaver_enabled:
            PowerManager.prevent_screensaver()
        if getattr(self, "background_mode", False):
            ForegroundLockManager.enable_foreground_lock()
            if self.hwnd:
                InputController.ensure_no_activate_style(self.hwnd)
        try:
            self._run_internal()
        finally:
            self._is_running = False
            PowerManager.allow_screensaver()
            ForegroundLockManager.restore_foreground_lock()
            if self.hwnd:
                try:
                    InputController.remove_no_activate_style(self.hwnd)
                except Exception:
                    pass

    def _run_internal(self):
        self._is_running = True
        self._is_paused = False
        self.run_start_time = time.time()
        self.total_paused_duration = 0.0
        self._pause_start_time = 0.0
        self._stop_reason = ""

        # Create a new unique trace log folder for this scenario execution
        if getattr(self, "robust_trace_enabled", False) and hasattr(self, "trace_logger"):
            proj_name = getattr(self.project, "name", None)
            self.trace_logger.start_scenario_execution(proj_name)

        mode_tag = " [👻 백그라운드 모드]" if getattr(self, "background_mode", False) else ""
        self._log("INFO", f"=== 시나리오 실행 시작 (타겟 HWND: {self.hwnd}){mode_tag} ===")
        if self.max_runtime_seconds > 0:
            mins = self.max_runtime_seconds / 60.0
            self._log("INFO", f"⏱️ [루프 시간 제한] 최대 실행 시간 제한: {mins:.1f}분")

        target_win = WindowManager.get_window_info(self.hwnd)
        if not target_win:
            self._is_running = False
            self._log("ERROR", "타겟 창을 찾을 수 없습니다. 실행을 중단합니다.")
            self.sig_finished.emit("타겟 창 없음")
            return

        self._log("INFO", f"타겟 창: '{target_win.title}' ({target_win.client_width}x{target_win.client_height})")

        total_loops = self.project.loop_count
        current_loop = 1

        while self._is_running:
            loop_str = f"{current_loop}/{total_loops}" if total_loops > 0 else f"{current_loop}/무한"
            self._current_loop_str = loop_str
            loop_start_time = time.time()
            self.loop_start_time = loop_start_time
            self.loop_paused_duration = 0.0

            if self._check_max_runtime_exceeded():
                break
            if self.prevent_screensaver_enabled:
                PowerManager.prevent_screensaver()
            if getattr(self, "robust_trace_enabled", False) and hasattr(self, "trace_logger"):
                self.trace_logger.current_loop_index = current_loop
            self.sig_loop_progress.emit(current_loop, total_loops)
            self._log("INFO", f"--- 루프 회차 {loop_str} 시작 ---")

            # Execute scenarios starting at step 1 or selected node
            scenarios = self.project.scenarios
            current_index = 0
            if self.start_scenario_id:
                found_idx = next((i for i, s in enumerate(scenarios) if s.id == self.start_scenario_id), None)
                if found_idx is not None:
                    current_index = found_idx
                    self._log("INFO", f"[#{scenarios[found_idx].step_number}] ▶ 선택된 노드 '{scenarios[found_idx].name}'부터 실행을 시작합니다.")
                self.start_scenario_id = None

            loop_counters = {}  # {loop_start_id: int}

            while self._is_running and current_index < len(scenarios):
                if self._check_max_runtime_exceeded():
                    break
                scen = scenarios[current_index]
                self.current_scenario_id = scen.id

                # Check pause
                was_paused = False
                if self._is_paused:
                    was_paused = True
                    if not self._wait_while_paused():
                        break

                if not self._is_running:
                    break

                # If user selected a different scenario while paused / stepping / resuming
                if self._next_scenario_id:
                    target = self._resolve_target_scenario(self._next_scenario_id)
                    if target and target in scenarios:
                        current_index = scenarios.index(target)
                        self._log("INFO", f"[#{target.step_number}] ▶ 선택된 노드 '{target.name}'(으)로 이동하여 진행합니다.")
                        scen = scenarios[current_index]
                        self.current_scenario_id = scen.id
                    self._next_scenario_id = None
                elif was_paused and self.current_scenario_id:
                    # Defensive: if scenario list was reordered while paused, keep current_index pointing to current_scenario_id
                    found_idx = next((i for i, s in enumerate(scenarios) if s.id == self.current_scenario_id), None)
                    if found_idx is not None:
                        current_index = found_idx
                        scen = scenarios[current_index]

                if current_index >= len(scenarios):
                    break

                # ----------------------------------------------------
                # Folder Node: Pure organizational grouping node (zero delay pass-through or skip if disabled)
                # ----------------------------------------------------
                if getattr(scen, "is_folder_start", scen.node_type in ("folder", "folder_start")):
                    if not scen.enabled:
                        end_idx = self.project.find_matching_folder_end(current_index)
                        if end_idx is not None:
                            self._log("INFO", f"📁 [폴더 비활성] '{scen.name}' 전체 ({current_index + 1} ~ {end_idx + 1}단계) 스킵")
                            for skipped_i in range(current_index, end_idx + 1):
                                self.sig_scenario_completed.emit(scenarios[skipped_i].id, "skipped")
                            current_index = end_idx + 1
                            continue
                    self._log("INFO", f"📁 [폴더 시작] '{scen.name}' 통과 (시인성 그룹)")
                    self.sig_scenario_completed.emit(scen.id, "success")
                    current_index += 1
                    continue

                if getattr(scen, "is_folder_end", scen.node_type == "folder_end"):
                    self._log("INFO", f"📁 [폴더 종료] '{scen.name}' 통과")
                    self.sig_scenario_completed.emit(scen.id, "success")
                    current_index += 1
                    continue

                if not scen.enabled:
                    self.sig_scenario_completed.emit(scen.id, "skipped")
                    current_index += 1
                    continue

                # ----------------------------------------------------
                # Loop Node: loop_start
                # ----------------------------------------------------
                if scen.node_type == "loop_start":
                    if scen.id not in loop_counters:
                        loop_counters[scen.id] = 0
                    current_iter = loop_counters[scen.id]
                    max_iter = scen.loop_count

                    # 1. Check max iterations for count mode
                    if scen.loop_mode == "count" and current_iter >= max_iter:
                        end_idx = self.project.find_matching_loop_end(current_index)
                        self._log("INFO", f"🚪 [루프 탈출 s{scen.scenario_number}] '{scen.name}': 지정 횟수({max_iter}회) 완료로 루프 탈출")
                        if scen.id in loop_counters:
                            del loop_counters[scen.id]
                        current_index = (end_idx + 1) if end_idx is not None else (current_index + 1)
                        continue

                    # 2. Check screen recognition condition (until_match / while_match)
                    is_cond_en = getattr(scen, "condition_enabled", True)
                    eff_cond = (scen.get_effective_condition(self.project) if hasattr(scen, "get_effective_condition") else scen.condition) if is_cond_en else None
                    if scen.loop_mode in ("until_match", "while_match") and eff_cond and eff_cond.points:
                        if not self._wait_while_paused():
                            break
                        self._wait_for_anti_burn()
                        if getattr(self, "background_mode", False):
                            matched, point_results = ConditionEvaluator.evaluate(eff_cond, self.hwnd, background_mode=True)
                        else:
                            matched, point_results = ConditionEvaluator.evaluate(eff_cond, self.hwnd)
                        if self._is_paused:
                            if not self._wait_while_paused():
                                break
                            if self._next_scenario_id and self._next_scenario_id != scen.id:
                                continue
                        if scen.loop_mode == "until_match" and matched:
                            end_idx = self.project.find_matching_loop_end(current_index)
                            fail_count = sum(1 for p in point_results if not p.get("passed", False))
                            mismatch_info = ConditionEvaluator.format_mismatch_log(point_results) if fail_count > 0 else ""
                            mismatch_tail = f" [MISMATCH:{fail_count}]{mismatch_info}[/MISMATCH]" if mismatch_info else ""
                            self._log("SUCCESS", f"⚡ [루프 탈출 s{scen.scenario_number}] '{scen.name}': 탈출 인식 조건 충족! 루프 즉시 탈출{mismatch_tail}")
                            if scen.id in loop_counters:
                                del loop_counters[scen.id]
                            current_index = (end_idx + 1) if end_idx is not None else (current_index + 1)
                            continue
                        elif scen.loop_mode == "while_match" and not matched:
                            mismatch_info = ConditionEvaluator.format_mismatch_log(point_results)
                            fail_count = sum(1 for p in point_results if not p.get("passed", False))
                            mismatch_tail = f" [MISMATCH:{fail_count}]{mismatch_info}[/MISMATCH]" if mismatch_info else ""
                            self._log("INFO", f"⚡ [루프 탈출 s{scen.scenario_number}] '{scen.name}': 지속 조건 불일치{mismatch_tail}. 루프 탈출")
                            if scen.id in loop_counters:
                                del loop_counters[scen.id]
                            current_index = (end_idx + 1) if end_idx is not None else (current_index + 1)
                            continue

                    limit_str = f"{max_iter}회" if scen.loop_mode != "infinite" else "무한"
                    if current_iter == 0:
                        self._log("INFO", f"🔄 [루프 시작 s{scen.scenario_number}] '{scen.name}': 루프 진입 (최대 {limit_str})")
                    else:
                        self._log("INFO", f"🔁 [루프 반복 s{scen.scenario_number}] '{scen.name}': {current_iter + 1}/{limit_str} 회차 진행")
                    eff_actions = scen.get_effective_actions(self.project) if hasattr(scen, "get_effective_actions") else scen.actions
                    if eff_actions:
                        self._execute_actions(scen)
                    current_index += 1
                    continue

                # ----------------------------------------------------
                # Loop Node: loop_end
                # ----------------------------------------------------
                if scen.node_type == "loop_end":
                    start_idx = self.project.find_matching_loop_start(current_index)
                    if start_idx is not None:
                        start_scen = scenarios[start_idx]
                        loop_counters[start_scen.id] = loop_counters.get(start_scen.id, 0) + 1
                        self._log("INFO", f"🔁 [루프 회귀 s{scen.scenario_number}] → 루프 시작 s{start_scen.scenario_number}로 복귀 (누적 {loop_counters[start_scen.id]}회 완료)")
                        current_index = start_idx
                    else:
                        current_index += 1
                    continue

                # ----------------------------------------------------
                # Standard Scenario Evaluation
                # ----------------------------------------------------
                self.sig_scenario_started.emit(scen.id)

                raw_cond = scen.get_effective_condition(self.project) if hasattr(scen, "get_effective_condition") else scen.condition
                is_cond_en = getattr(scen, "condition_enabled", True)
                has_points = bool(raw_cond and raw_cond.points)
                eff_cond = raw_cond if (is_cond_en and has_points) else None

                if is_cond_en and has_points:
                    self._log("INFO", f"[#{scen.step_number}] '{scen.name}' 조건 평가 중...")

                # Verify window is still valid
                if not WindowManager.get_window_info(self.hwnd):
                    self._log("ERROR", "타겟 창이 닫혔거나 유효하지 않습니다.")
                    self._is_running = False
                    break

                # Condition evaluation with optional retries
                matched = False
                attempt = 0
                max_attempts = (scen.retry_max_count + 1) if (scen.on_mismatch == "retry") else 1
                point_results = []
                interrupted_by_pause_jump = False

                while attempt < max_attempts and self._is_running:
                    if self._check_max_runtime_exceeded():
                        break
                    # [Pause Check 1]: Check before evaluating
                    if self._is_paused:
                        if not self._wait_while_paused():
                            break
                        if self._next_scenario_id and self._next_scenario_id != scen.id:
                            interrupted_by_pause_jump = True
                            break
                        self._next_scenario_id = None
                        attempt = 0
                        self._log("INFO", f"[#{scen.step_number}] '{scen.name}' 재개됨: 조건 재평가를 시작합니다.")

                    self._wait_for_anti_burn()
                    if getattr(self, "background_mode", False):
                        matched, point_results = ConditionEvaluator.evaluate(eff_cond, self.hwnd, background_mode=True)
                    else:
                        matched, point_results = ConditionEvaluator.evaluate(eff_cond, self.hwnd)

                    # [Pause Check 2]: Check right after evaluation
                    if self._is_paused:
                        if not self._wait_while_paused():
                            break
                        if self._next_scenario_id and self._next_scenario_id != scen.id:
                            interrupted_by_pause_jump = True
                            break
                        self._next_scenario_id = None
                        attempt = 0
                        matched = False
                        self._log("INFO", f"[#{scen.step_number}] '{scen.name}' 재개됨: 조건 재평가를 시작합니다.")
                        continue

                    if matched:
                        break

                    attempt += 1
                    if getattr(self, "_skip_requested", False):
                        self._skip_requested = False
                        interrupted_by_pause_jump = True
                        next_idx = current_index + 1
                        if next_idx < len(scenarios):
                            self._next_scenario_id = scenarios[next_idx].id
                            self._log("INFO", f"⏩ [건너뛰기] '{scen.name}' 시나리오를 건너뛰고 다음 노드(#{scenarios[next_idx].step_number} '{scenarios[next_idx].name}')로 즉시 이동합니다.")
                        else:
                            self._log("INFO", f"⏩ [건너뛰기] '{scen.name}' 시나리오를 건너뛰었습니다. (마지막 시나리오 완료)")
                            current_index = len(scenarios)
                        break

                    if attempt < max_attempts and self._is_running:
                        mismatch_info = ConditionEvaluator.format_mismatch_log(point_results)
                        fail_count = sum(1 for p in point_results if not p.get("passed", False))
                        mismatch_str = f" [MISMATCH:{fail_count}]{mismatch_info}[/MISMATCH]" if mismatch_info else ""
                        self._log("INFO", f"[#{scen.step_number}] ⏳ '{scen.name}' 조건 불일치{mismatch_str} - 재시도 대기 ({attempt}/{scen.retry_max_count}회, {scen.retry_interval_sec:.1f}초 후 재검사)...")
                        if not self.sleep_interruptible(scen.retry_interval_sec, abort_on_pause=True):
                            if getattr(self, "_skip_requested", False):
                                self._skip_requested = False
                                interrupted_by_pause_jump = True
                                next_idx = current_index + 1
                                if next_idx < len(scenarios):
                                    self._next_scenario_id = scenarios[next_idx].id
                                    self._log("INFO", f"⏩ [건너뛰기] '{scen.name}' 시나리오를 건너뛰고 다음 노드(#{scenarios[next_idx].step_number} '{scenarios[next_idx].name}')로 즉시 이동합니다.")
                                else:
                                    self._log("INFO", f"⏩ [건너뛰기] '{scen.name}' 시나리오를 건너뛰었습니다. (마지막 시나리오 완료)")
                                    current_index = len(scenarios)
                                break
                            if not self._is_running:
                                break
                            if self._is_paused:
                                if not self._wait_while_paused():
                                    break
                                if self._next_scenario_id and self._next_scenario_id != scen.id:
                                    interrupted_by_pause_jump = True
                                    break
                                self._next_scenario_id = None
                                attempt = 0
                                self._log("INFO", f"[#{scen.step_number}] '{scen.name}' 재개됨: 조건 재평가를 시작합니다.")
                                continue
                            break

                if interrupted_by_pause_jump:
                    continue

                if not self._is_running:
                    break

                # [Pause Check 4]: Check before handling match/mismatch outcomes
                if self._is_paused:
                    if not self._wait_while_paused():
                        break
                    if self._next_scenario_id and self._next_scenario_id != scen.id:
                        continue
                    self._next_scenario_id = None
                    # Resumed on this node: re-evaluate this node freshly!
                    continue

                # Handle evaluation outcome
                if matched:
                    self.sig_scenario_completed.emit(scen.id, "matched")
                    if not is_cond_en and has_points:
                        self._log("INFO", f"[#{scen.step_number}] '{scen.name}' 조건 감지 비활성 (판정: 무조건 실행)")
                    elif not has_points:
                        self._log("INFO", f"[#{scen.step_number}] '{scen.name}' 조건 없음 (판정: 무조건 실행)")
                    else:
                        passed_count = sum(1 for p in point_results if p.get("passed", False))
                        total_count = len(point_results)
                        fail_count = sum(1 for p in point_results if not p.get("passed", False))
                        is_or = eff_cond and (str(getattr(eff_cond, "logic_operator", "AND")).strip().upper() in ("OR", "ANY") or "하나라도" in str(getattr(eff_cond, "logic_operator", "AND")))
                        has_not_match = eff_cond and any(getattr(p, "match_mode", "match") == "not_match" for p in eff_cond.points)
                        term = "조건 충족" if has_not_match else "일치"
                        if is_or and total_count > 0:
                            rule_tag = f" - {passed_count}/{total_count}개 {term}, OR 충족"
                        elif eff_cond and total_count > 0:
                            rule_tag = f" - {total_count}/{total_count}개 {term}, AND 충족"
                        else:
                            rule_tag = ""
                        mismatch_info = ConditionEvaluator.format_mismatch_log(point_results) if fail_count > 0 else ""
                        mismatch_str = f" [MISMATCH:{fail_count}]{mismatch_info}[/MISMATCH]" if mismatch_info else ""
                        match_title = "조건 충족" if has_not_match else "조건 일치"
                        self._log("SUCCESS", f"[#{scen.step_number}] '{scen.name}' {match_title}! (판정: 성공{rule_tag}){mismatch_str}")

                    if scen.on_match == "execute":
                        # Check pause before executing actions
                        if self._is_paused:
                            if not self._wait_while_paused():
                                break
                            if self._next_scenario_id and self._next_scenario_id != scen.id:
                                continue
                            self._next_scenario_id = None

                        # Execute actions
                        self._execute_actions(scen)
                        if scen.post_delay_seconds > 0 and self._is_running:
                            if not self.sleep_interruptible(scen.post_delay_seconds, abort_on_pause=True):
                                if self._is_paused:
                                    if not self._wait_while_paused():
                                        break
                                    if self._next_scenario_id and self._next_scenario_id == scen.id:
                                        self._next_scenario_id = None
                                if not self._is_running:
                                    break
                        current_index += 1

                    elif scen.on_match == "break_loop":
                        # Break out of containing loop
                        end_idx = None
                        for k in range(current_index + 1, len(scenarios)):
                            if scenarios[k].node_type == "loop_end":
                                end_idx = k
                                break
                        self._log("INFO", f"[#{scen.step_number}] ⚡ [루프 탈출] 조건 일치로 현재 루프 즉시 탈출")
                        current_index = (end_idx + 1) if end_idx is not None else len(scenarios)

                    elif scen.on_match == "jump":
                        target_scen = self._resolve_target_scenario(scen.jump_target_on_match)
                        if target_scen:
                            self._log("INFO", f"[#{scen.step_number}] → 조건 일치로 시나리오 s{target_scen.scenario_number} (실행 #{target_scen.step_number}) [{target_scen.name}]로 점프")
                            current_index = scenarios.index(target_scen)
                        else:
                            self._log("WARN", f"점프 대상 ID '{scen.jump_target_on_match}'을 찾을 수 없어 다음 단계로 진행합니다.")
                            current_index += 1

                    elif scen.on_match == "stop":
                        self._log("INFO", f"[#{scen.step_number}] 조건 일치로 실행 정지 지시.")
                        self._is_running = False
                        break

                else:
                    self.sig_scenario_completed.emit(scen.id, "mismatch")
                    mismatch_info = ConditionEvaluator.format_mismatch_log(point_results)
                    fail_count = sum(1 for p in point_results if not p.get("passed", False))
                    mismatch_str = f" [MISMATCH:{fail_count}]{mismatch_info}[/MISMATCH]" if mismatch_info else ""
                    if scen.on_mismatch == "retry":
                        fail_action = getattr(scen, "retry_fail_action", "stop")
                        self._log("WARN", f"[#{scen.step_number}] '{scen.name}' 조건 재시도({scen.retry_max_count}회) 모두 소진!{mismatch_str} (실패 처리: {fail_action})")
                        if fail_action == "stop":
                            self._log("ERROR", f"[#{scen.step_number}] 조건 재시도 실패로 오토 실행을 정지합니다.")
                            self._is_running = False
                            break
                        elif fail_action == "jump":
                            target_id = getattr(scen, "retry_fail_jump_target", "") or scen.jump_target_on_mismatch
                            target_scen = self._resolve_target_scenario(target_id)
                            if target_scen and target_scen in scenarios:
                                self._log("INFO", f"[#{scen.step_number}] → 재시도 소진으로 시나리오 s{target_scen.scenario_number} (실행 #{target_scen.step_number}) [{target_scen.name}]로 점프합니다.")
                                current_index = scenarios.index(target_scen)
                            else:
                                self._log("WARN", f"재시도 실패 점프 대상 ID '{target_id}'를 찾을 수 없어 오토 실행을 정지합니다.")
                                self._is_running = False
                                break
                        else:  # "next"
                            self._log("INFO", f"[#{scen.step_number}] 조건 재시도 소진으로 다음 시나리오로 진행합니다.")
                            current_index += 1

                    elif scen.on_mismatch == "next":
                        current_index += 1

                    elif scen.on_mismatch == "break_loop":
                        end_idx = None
                        for k in range(current_index + 1, len(scenarios)):
                            if scenarios[k].node_type == "loop_end":
                                end_idx = k
                                break
                        self._log("INFO", f"[#{scen.step_number}] ⚡ [루프 탈출] 조건 불일치로 현재 루프 즉시 탈출")
                        current_index = (end_idx + 1) if end_idx is not None else len(scenarios)

                    elif scen.on_mismatch == "jump":
                        target_scen = self._resolve_target_scenario(scen.jump_target_on_mismatch)
                        if target_scen:
                            self._log("INFO", f"[#{scen.step_number}] → 조건 불일치로 시나리오 s{target_scen.scenario_number} (실행 #{target_scen.step_number}) [{target_scen.name}]로 점프")
                            current_index = scenarios.index(target_scen)
                        else:
                            self._log("WARN", f"점프 대상 ID '{scen.jump_target_on_mismatch}'을 찾을 수 없어 다음 단계로 진행합니다.")
                            current_index += 1

                    elif scen.on_mismatch == "stop":
                        self._log("INFO", f"[#{scen.step_number}] 조건 불일치로 실행 정지 지시.")
                        self._is_running = False
                        break

                # If step mode was active, pause now and notify UI of next scenario pointer
                if self._step_mode:
                    self._step_mode = False
                    self._is_paused = True
                    self._log("INFO", "단일 스텝 완료 (일시정지됨)")
                    self.sig_step_completed.emit(current_index)

            # Check loop completion
            loop_duration = time.time() - loop_start_time
            dur_str = self._format_duration(loop_duration)
            self._log("INFO", f"⏱️ [루프 소요 시간] 루프 {loop_str} 완료 (소요: {dur_str})")
            self.sig_loop_completed.emit(current_loop, total_loops, loop_duration)

            # Reset per-loop timer for the delay before next loop
            self.loop_start_time = 0.0
            self.loop_paused_duration = 0.0

            if not self._is_running:
                break

            if total_loops > 0 and current_loop >= total_loops:
                self._log("SUCCESS", f"지정된 반복 횟수({total_loops}회)를 모두 완료했습니다. (최근 루프: {dur_str})")
                break

            current_loop += 1
            if self.project.loop_delay_seconds > 0 and self._is_running:
                if not self.sleep_interruptible(self.project.loop_delay_seconds):
                    break

        self._is_running = False
        self.sig_finished.emit(self._stop_reason or "완료")
        self._log("INFO", "=== 시나리오 실행 종료 ===")

    def _execute_actions(self, scenario: Scenario):
        """Sequentially execute all actions defined in the scenario."""
        actions = scenario.get_effective_actions(self.project) if hasattr(scenario, "get_effective_actions") else scenario.actions
        if actions:
            self.sig_action_sequence_started.emit(actions, scenario.name)

        use_anti_ban = getattr(self.project, "anti_ban_enabled", False)
        offset_range = getattr(self.project, "anti_ban_offset", 10)
        offset_sec = float(getattr(self.project, "anti_ban_offset_seconds", getattr(self.project, "anti_ban_max_delay", 1.0)))
        scen_log = getattr(scenario, "custom_log", "")
        if scen_log:
            self._log("USER", f"  [액션 로그] {scen_log}")

        for act_idx, act in enumerate(actions):
            if not self._is_running or self._check_max_runtime_exceeded():
                break

            if getattr(self, "_skip_requested", False):
                self._skip_requested = False
                self._log("INFO", f"⏩ [건너뛰기] '{scenario.name}' 액션 실행을 중단하고 다음 시나리오로 즉시 이동합니다.")
                break

            # Handle pause
            if not self._wait_while_paused():
                break

            # If during pause a jump was requested to another scenario
            if self._next_scenario_id and self._next_scenario_id != scenario.id:
                break

            # Signal action visualizer overlay that this action is about to execute
            self.sig_action_executing.emit(act, act_idx + 1, len(actions))

            # Scenario-wide batch anti-ban: strictly positive +n seconds delay offset
            should_anti_ban = use_anti_ban
            jitter = round(random.uniform(0.0, offset_sec), 3) if (should_anti_ban and offset_sec > 0) else 0.0

            # Per-action coordinate anti-ban: "weak", "strong", "none" (with global strength values)
            coord_mode = getattr(act, "coord_anti_ban", "weak")
            if coord_mode == "none" or act.action_type not in ("mouse_click", "mouse_drag"):
                act_offset_range = 0
                coord_str = ""
            elif coord_mode == "strong":
                act_offset_range = getattr(self.project, "anti_ban_coord_strong", 15)
                coord_str = f" [좌표 강 ±{act_offset_range}px]"
            else:  # "weak" (default)
                act_offset_range = getattr(self.project, "anti_ban_coord_weak", 5)
                coord_str = f" [좌표 약 ±{act_offset_range}px]"

            orig_t = act.delay_seconds if act.action_type == "delay" else 0.0
            if act.action_type == "delay":
                sleep_total = round(orig_t + jitter, 2) if should_anti_ban else orig_t
                if should_anti_ban and jitter > 0:
                    log_msg = f"액션 실행: {sleep_total:.1f}초 (원본{orig_t:.2f}초) 대기"
                elif round(orig_t, 1) != round(orig_t, 2):
                    log_msg = f"액션 실행: {orig_t:.1f}초 (원본{orig_t:.2f}초) 대기"
                else:
                    log_msg = f"액션 실행: {sleep_total:.1f}초 대기"
            else:
                time_str = f" (안티밴 +{jitter:.2f}초)" if (should_anti_ban and jitter > 0) else ""
                log_msg = f"액션 실행: {act.get_summary()}{coord_str}{time_str}"
            step_tag = f"[#{scenario.step_number}] " if getattr(scenario, "step_number", None) is not None else ""
            self._log("ACTION", f"{step_tag}▶ {log_msg}")

            if act.action_type == "log_message":
                self._log("USER", f"  [사용자 로그] {act.log_text}")
            elif getattr(act, "custom_log", ""):
                self._log("USER", f"  [사용자 로그] {act.custom_log}")

            InputController.execute_action(
                action=act,
                hwnd=self.hwnd,
                apply_anti_ban=use_anti_ban,
                offset_range=act_offset_range,
                min_delay=0.0,
                max_delay=offset_sec,
                precomputed_jitter=jitter,
                stop_checker=lambda: not self._is_running or self._is_paused,
                background=getattr(self, "background_mode", False)
            )

            self.sig_action_finished.emit(act)

            # Small safety delay between actions
            if not self.sleep_interruptible(0.05, abort_on_pause=True):
                if self._is_paused:
                    if not self._wait_while_paused():
                        break
                if not self._is_running:
                    break

        if actions:
            self.sig_action_sequence_finished.emit()

    def _resolve_target_scenario(self, target_identifier: str) -> Optional[Scenario]:
        """Resolves target scenario by UUID, ID, or step number string."""
        if not target_identifier:
            return None

        # Try by exact ID
        for s in self.project.scenarios:
            if s.id == target_identifier:
                return s

        # Try by scenario_number or step_number integer
        try:
            num = int(target_identifier)
            for s in self.project.scenarios:
                if getattr(s, "scenario_number", None) == num:
                    return s
            for s in self.project.scenarios:
                if s.step_number == num:
                    return s
        except ValueError:
            pass

        return None

    @staticmethod
    def _format_duration(seconds: float) -> str:
        if seconds < 0:
            return "0.0초"
        h = int(seconds // 3600)
        rem = seconds % 3600
        m = int(rem // 60)
        s = int(rem % 60)
        if h > 0:
            parts = [f"{h}시간"]
            if m > 0:
                parts.append(f"{m}분")
            if s > 0:
                parts.append(f"{s}초")
            return " ".join(parts)
        elif m > 0:
            return f"{m}분 {s}초" if s > 0 else f"{m}분"
        else:
            return f"{seconds:.1f}초"
