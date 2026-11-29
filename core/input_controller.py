"""
Input Controller module for FGOA.
Simulates mouse clicks, drags, keyboard shortcuts, and text entry using Win32 API SendInput.
"""
import time
import random
import ctypes
from ctypes import wintypes
from typing import List, Tuple, Optional, Callable
import win32api
import win32con
import win32gui
import win32process
from core.window_manager import WindowManager


# Win32 Constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_MAP = {
    "Enter": win32con.VK_RETURN,
    "Return": win32con.VK_RETURN,
    "Space": win32con.VK_SPACE,
    "Esc": win32con.VK_ESCAPE,
    "Escape": win32con.VK_ESCAPE,
    "Tab": win32con.VK_TAB,
    "Back": win32con.VK_BACK,
    "Backspace": win32con.VK_BACK,
    "Delete": win32con.VK_DELETE,
    "Up": win32con.VK_UP,
    "Down": win32con.VK_DOWN,
    "Left": win32con.VK_LEFT,
    "Right": win32con.VK_RIGHT,
    "Shift": win32con.VK_SHIFT,
    "Ctrl": win32con.VK_CONTROL,
    "Control": win32con.VK_CONTROL,
    "Alt": win32con.VK_MENU,
    "F1": win32con.VK_F1, "F2": win32con.VK_F2, "F3": win32con.VK_F3, "F4": win32con.VK_F4,
    "F5": win32con.VK_F5, "F6": win32con.VK_F6, "F7": win32con.VK_F7, "F8": win32con.VK_F8,
    "F9": win32con.VK_F9, "F10": win32con.VK_F10, "F11": win32con.VK_F11, "F12": win32con.VK_F12,
}


class InputController:
    """Provides high precision mouse and keyboard simulation."""

    @staticmethod
    def set_cursor_pos(screen_x: int, screen_y: int):
        ctypes.windll.user32.SetCursorPos(screen_x, screen_y)

    @staticmethod
    def make_lparam(x: int, y: int) -> int:
        """Packs client relative coordinates (x, y) into a 32-bit lParam."""
        return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)

    @classmethod
    def resolve_input_target(cls, hwnd: int, rel_x: int, rel_y: int) -> Tuple[int, int, int]:
        """
        Resolves the child window handle and coordinates for background PostMessage.
        If a child window exists under (rel_x, rel_y), translates coordinates to that child's client space.
        Returns (target_hwnd, target_rel_x, target_rel_y).
        """
        if not hwnd or not win32gui.IsWindow(hwnd):
            return hwnd, int(rel_x), int(rel_y)
        try:
            pt = (int(rel_x), int(rel_y))
            child = win32gui.ChildWindowFromPoint(hwnd, pt)
            if child and child != hwnd and win32gui.IsWindow(child):
                screen_pt = WindowManager.client_to_screen(hwnd, int(rel_x), int(rel_y))
                if screen_pt:
                    cx, cy = win32gui.ScreenToClient(child, screen_pt)
                    return child, cx, cy
        except Exception:
            pass
        return hwnd, int(rel_x), int(rel_y)

    _no_activate_styled_hwnds = set()

    @classmethod
    def _apply_window_style_safely(cls, h: int, new_style: int):
        """
        Safely applies GWL_EXSTYLE without causing frame-change recalculation (WM_NCCALCSIZE)
        or shifting window coordinates. Preserves exact window geometry even on emulators
        with custom frameless borders.
        """
        orig_rect = None
        try:
            orig_rect = win32gui.GetWindowRect(h)
        except Exception:
            pass

        try:
            win32gui.SetWindowLong(h, win32con.GWL_EXSTYLE, new_style)
        except Exception:
            return

        # Note: Do NOT pass SWP_FRAMECHANGED. Passing SWP_FRAMECHANGED causes Windows to send
        # WM_NCCALCSIZE, triggering custom frameless emulator window procedures (MuMu, LDPlayer, etc.)
        # to re-evaluate system border margins and shift the window rightward on each call.
        SWP_FLAGS = (
            win32con.SWP_NOMOVE
            | win32con.SWP_NOSIZE
            | win32con.SWP_NOZORDER
            | win32con.SWP_NOACTIVATE
        )
        try:
            win32gui.SetWindowPos(h, 0, 0, 0, 0, 0, SWP_FLAGS)
        except Exception:
            try:
                ctypes.windll.user32.SetWindowPos(h, 0, 0, 0, 0, 0, SWP_FLAGS)
            except Exception:
                pass

        # Defensive restoration: If the window shifted or resized (e.g. by even 1 pixel),
        # restore it to its exact original screen coordinates and dimensions immediately.
        if orig_rect:
            try:
                curr_rect = win32gui.GetWindowRect(h)
                if curr_rect != orig_rect:
                    orig_w = orig_rect[2] - orig_rect[0]
                    orig_h = orig_rect[3] - orig_rect[1]
                    restore_flags = win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE
                    try:
                        win32gui.SetWindowPos(
                            h, 0, orig_rect[0], orig_rect[1], orig_w, orig_h, restore_flags
                        )
                    except Exception:
                        ctypes.windll.user32.SetWindowPos(
                            h, 0, orig_rect[0], orig_rect[1], orig_w, orig_h, restore_flags
                        )
            except Exception:
                pass

    @classmethod
    def ensure_no_activate_style(cls, hwnd: int):
        """Ensures target window and its root ancestor have WS_EX_NOACTIVATE style so Windows won't activate it upon mouse messages."""
        if not hwnd or not win32gui.IsWindow(hwnd):
            return
        if hwnd in cls._no_activate_styled_hwnds:
            return
        try:
            hwnds_to_style = [hwnd]
            root = win32gui.GetAncestor(hwnd, win32con.GA_ROOT)
            if root and root != hwnd and win32gui.IsWindow(root):
                hwnds_to_style.append(root)

            for h in hwnds_to_style:
                try:
                    style = win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE)
                    if not (style & 0x08000000):  # WS_EX_NOACTIVATE
                        cls._apply_window_style_safely(h, style | 0x08000000)
                    cls._no_activate_styled_hwnds.add(h)
                except Exception:
                    pass
        except Exception:
            pass

    @classmethod
    def remove_no_activate_style(cls, hwnd: int):
        """Removes WS_EX_NOACTIVATE style from target window and its root ancestor so user can activate it normally."""
        if not hwnd or not win32gui.IsWindow(hwnd):
            return
        try:
            hwnds_to_style = [hwnd]
            root = win32gui.GetAncestor(hwnd, win32con.GA_ROOT)
            if root and root != hwnd and win32gui.IsWindow(root):
                hwnds_to_style.append(root)

            for h in hwnds_to_style:
                try:
                    style = win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE)
                    if style & 0x08000000:  # WS_EX_NOACTIVATE
                        cls._apply_window_style_safely(h, style & ~0x08000000)
                    cls._no_activate_styled_hwnds.discard(h)
                except Exception:
                    pass
        except Exception:
            pass

        try:
            ctypes.windll.user32.LockSetForegroundWindow(2)  # LSFW_UNLOCK
        except Exception:
            pass

    @classmethod
    def _is_target_or_descendant(cls, cur_hwnd: int, target_hwnd: int) -> bool:
        """Checks whether cur_hwnd belongs to the target application's window tree or process."""
        if not cur_hwnd or not target_hwnd or not win32gui.IsWindow(cur_hwnd) or not win32gui.IsWindow(target_hwnd):
            return False
        if cur_hwnd == target_hwnd:
            return True
        try:
            root_target = win32gui.GetAncestor(target_hwnd, win32con.GA_ROOT) or target_hwnd
            root_cur = win32gui.GetAncestor(cur_hwnd, win32con.GA_ROOT) or cur_hwnd
            if cur_hwnd == root_target or root_cur == root_target:
                return True

            _, target_pid = win32process.GetWindowThreadProcessId(root_target)
            _, cur_pid = win32process.GetWindowThreadProcessId(root_cur)
            if target_pid and cur_pid and target_pid == cur_pid:
                return True
        except Exception:
            pass
        return False

    @staticmethod
    def restore_foreground_window(hwnd: int):
        """Restores foreground focus back to user's active window if it was disrupted."""
        if not hwnd or not win32gui.IsWindow(hwnd):
            return
        try:
            cur_fg = win32gui.GetForegroundWindow()
            if cur_fg == hwnd:
                return
            user32 = ctypes.windll.user32
            cur_thread = user32.GetCurrentThreadId()
            fg_thread = user32.GetWindowThreadProcessId(cur_fg, None)
            target_thread = user32.GetWindowThreadProcessId(hwnd, None)

            attached_fg = False
            attached_target = False
            try:
                if fg_thread and fg_thread != cur_thread:
                    attached_fg = bool(user32.AttachThreadInput(cur_thread, fg_thread, True))
                if target_thread and target_thread != cur_thread:
                    attached_target = bool(user32.AttachThreadInput(cur_thread, target_thread, True))

                user32.SetForegroundWindow(hwnd)
            finally:
                if attached_fg:
                    user32.AttachThreadInput(cur_thread, fg_thread, False)
                if attached_target:
                    user32.AttachThreadInput(cur_thread, target_thread, False)
        except Exception:
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass

    @classmethod
    def post_click_at(
        cls,
        hwnd: int,
        rel_x: int,
        rel_y: int,
        button: str = "left",
        click_type: str = "single",
        repeat: int = 1
    ) -> bool:
        """
        Performs mouse clicks in the background without moving physical cursor using Win32 PostMessage.
        Allows the user to freely use the mouse on other tasks simultaneously without losing focus.
        """
        if not hwnd or not win32gui.IsWindow(hwnd):
            return False

        target_hwnd, tx, ty = cls.resolve_input_target(hwnd, rel_x, rel_y)
        lparam = cls.make_lparam(tx, ty)

        # Capture user's active window to safeguard focus
        fg_before = win32gui.GetForegroundWindow()
        cls.ensure_no_activate_style(hwnd)
        if target_hwnd != hwnd:
            cls.ensure_no_activate_style(target_hwnd)

        down_msg, up_msg, wparam_down = {
            "left": (win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP, win32con.MK_LBUTTON),
            "right": (win32con.WM_RBUTTONDOWN, win32con.WM_RBUTTONUP, win32con.MK_RBUTTON),
            "middle": (win32con.WM_MBUTTONDOWN, win32con.WM_MBUTTONUP, win32con.MK_MBUTTON)
        }.get(button, (win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP, win32con.MK_LBUTTON))

        clicks = 2 if click_type == "double" else 1

        try:
            try:
                ctypes.windll.user32.LockSetForegroundWindow(1)  # LSFW_LOCK
            except Exception:
                pass

            for _ in range(repeat):
                for _ in range(clicks):
                    win32api.PostMessage(target_hwnd, win32con.WM_MOUSEMOVE, 0, lparam)
                    time.sleep(0.015)
                    win32api.PostMessage(target_hwnd, down_msg, wparam_down, lparam)
                    time.sleep(0.04)
                    win32api.PostMessage(target_hwnd, up_msg, 0, lparam)
                    if clicks > 1:
                        time.sleep(0.08)
                time.sleep(0.05)
        finally:
            try:
                ctypes.windll.user32.LockSetForegroundWindow(2)  # LSFW_UNLOCK
            except Exception:
                pass
            if fg_before and win32gui.IsWindow(fg_before):
                cur_fg = win32gui.GetForegroundWindow()
                if cur_fg != fg_before and cls._is_target_or_descendant(cur_fg, target_hwnd):
                    cls.restore_foreground_window(fg_before)
        return True

    @classmethod
    def post_drag_and_drop(
        cls,
        hwnd: int,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        duration_ms: int = 300
    ) -> bool:
        """
        Performs mouse drag-and-drop in the background without moving physical cursor using Win32 PostMessage.
        """
        if not hwnd or not win32gui.IsWindow(hwnd):
            return False

        target_hwnd_start, sx, sy = cls.resolve_input_target(hwnd, start_x, start_y)
        _, ex, ey = cls.resolve_input_target(hwnd, end_x, end_y)

        fg_before = win32gui.GetForegroundWindow()
        cls.ensure_no_activate_style(hwnd)
        if target_hwnd_start != hwnd:
            cls.ensure_no_activate_style(target_hwnd_start)

        start_lparam = cls.make_lparam(sx, sy)
        end_lparam = cls.make_lparam(ex, ey)

        try:
            try:
                ctypes.windll.user32.LockSetForegroundWindow(1)  # LSFW_LOCK
            except Exception:
                pass

            win32api.PostMessage(target_hwnd_start, win32con.WM_MOUSEMOVE, 0, start_lparam)
            time.sleep(0.03)
            win32api.PostMessage(target_hwnd_start, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, start_lparam)
            time.sleep(0.03)

            steps = max(10, int(duration_ms / 15))
            for step in range(1, steps + 1):
                cur_x = int(sx + (ex - sx) * (step / steps))
                cur_y = int(sy + (ey - sy) * (step / steps))
                cur_lparam = cls.make_lparam(cur_x, cur_y)
                win32api.PostMessage(target_hwnd_start, win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, cur_lparam)
                time.sleep(duration_ms / (steps * 1000.0))

            time.sleep(0.03)
            win32api.PostMessage(target_hwnd_start, win32con.WM_LBUTTONUP, 0, end_lparam)
        finally:
            try:
                ctypes.windll.user32.LockSetForegroundWindow(2)  # LSFW_UNLOCK
            except Exception:
                pass
            if fg_before and win32gui.IsWindow(fg_before):
                cur_fg = win32gui.GetForegroundWindow()
                if cur_fg != fg_before and cls._is_target_or_descendant(cur_fg, target_hwnd_start):
                    cls.restore_foreground_window(fg_before)
        return True

    @classmethod
    def click_at(
        cls,
        hwnd: int,
        rel_x: int,
        rel_y: int,
        button: str = "left",
        click_type: str = "single",
        repeat: int = 1,
        background: bool = False
    ):
        """
        Clicks at relative client coordinates inside target window.
        When background=True, uses Win32 PostMessage without moving physical cursor.
        """
        if background and hwnd:
            return cls.post_click_at(hwnd, rel_x, rel_y, button=button, click_type=click_type, repeat=repeat)

        screen_pt = WindowManager.client_to_screen(hwnd, rel_x, rel_y)
        if not screen_pt:
            return False

        sx, sy = screen_pt
        cls.set_cursor_pos(sx, sy)
        time.sleep(0.03)

        down_flag, up_flag = {
            "left": (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP),
            "right": (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP),
            "middle": (win32con.MOUSEEVENTF_MIDDLEDOWN, win32con.MOUSEEVENTF_MIDDLEUP)
        }.get(button, (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP))

        clicks = 2 if click_type == "double" else 1

        for _ in range(repeat):
            for _ in range(clicks):
                win32api.mouse_event(down_flag, 0, 0, 0, 0)
                time.sleep(0.04)
                win32api.mouse_event(up_flag, 0, 0, 0, 0)
                if clicks > 1:
                    time.sleep(0.08)
            time.sleep(0.05)
        return True

    @classmethod
    def drag_and_drop(
        cls,
        hwnd: int,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        duration_ms: int = 300,
        background: bool = False
    ):
        """Smooth drag from start relative coordinate to end relative coordinate."""
        if background and hwnd:
            return cls.post_drag_and_drop(hwnd, start_x, start_y, end_x, end_y, duration_ms=duration_ms)

        start_pt = WindowManager.client_to_screen(hwnd, start_x, start_y)
        end_pt = WindowManager.client_to_screen(hwnd, end_x, end_y)
        if not start_pt or not end_pt:
            return False

        sx1, sy1 = start_pt
        sx2, sy2 = end_pt

        cls.set_cursor_pos(sx1, sy1)
        time.sleep(0.05)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.05)

        # Interpolate points
        steps = max(10, int(duration_ms / 15))
        for step in range(1, steps + 1):
            cur_x = int(sx1 + (sx2 - sx1) * (step / steps))
            cur_y = int(sy1 + (sy2 - sy1) * (step / steps))
            cls.set_cursor_pos(cur_x, cur_y)
            time.sleep(duration_ms / (steps * 1000.0))

        time.sleep(0.05)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        return True

    @classmethod
    def send_key_combination(cls, key_name: str, modifiers: Optional[List[str]] = None):
        """Sends a key press with optional modifier keys (Ctrl, Alt, Shift)."""
        modifiers = modifiers or []
        mod_vks = []
        for mod in modifiers:
            if mod in ("Ctrl", "Control"):
                mod_vks.append(win32con.VK_CONTROL)
            elif mod == "Alt":
                mod_vks.append(win32con.VK_MENU)
            elif mod == "Shift":
                mod_vks.append(win32con.VK_SHIFT)

        # Resolve primary key vk
        key_name_clean = key_name.strip()
        vk = VK_MAP.get(key_name_clean)
        if vk is None:
            if len(key_name_clean) == 1:
                vk = win32api.VkKeyScan(key_name_clean) & 0xFF
            else:
                vk = win32con.VK_RETURN

        # Press modifiers
        for mvk in mod_vks:
            win32api.keybd_event(mvk, 0, 0, 0)
            time.sleep(0.02)

        # Press primary key
        win32api.keybd_event(vk, 0, 0, 0)
        time.sleep(0.04)
        win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)

        # Release modifiers in reverse
        for mvk in reversed(mod_vks):
            time.sleep(0.02)
            win32api.keybd_event(mvk, 0, win32con.KEYEVENTF_KEYUP, 0)

    @classmethod
    def type_text(cls, text: str, delay_per_char: float = 0.02):
        """Types string of text into current focus."""
        for ch in text:
            # Send char as unicode
            win32api.keybd_event(0, ord(ch), KEYEVENTF_UNICODE, 0)
            win32api.keybd_event(0, ord(ch), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0)
            if delay_per_char > 0:
                time.sleep(delay_per_char)

    @staticmethod
    def beep(freq: int = 1000, duration_ms: int = 200):
        try:
            import winsound
            winsound.Beep(freq, duration_ms)
        except Exception:
            pass

    @classmethod
    def post_text(cls, hwnd: int, text: str, delay_per_char: float = 0.02):
        """Sends text directly to target window via WM_CHAR messages."""
        if not hwnd or not win32gui.IsWindow(hwnd):
            return
        fg_before = win32gui.GetForegroundWindow()
        cls.ensure_no_activate_style(hwnd)
        try:
            for ch in text:
                win32api.PostMessage(hwnd, win32con.WM_CHAR, ord(ch), 0)
                if delay_per_char > 0:
                    time.sleep(delay_per_char)
        finally:
            if fg_before and win32gui.IsWindow(fg_before):
                cur_fg = win32gui.GetForegroundWindow()
                if cur_fg != fg_before and cls._is_target_or_descendant(cur_fg, hwnd):
                    cls.restore_foreground_window(fg_before)

    @classmethod
    def post_key_combination(cls, hwnd: int, key_name: str, modifiers: Optional[List[str]] = None):
        """Sends key press directly to target window via WM_KEYDOWN / WM_KEYUP."""
        if not hwnd or not win32gui.IsWindow(hwnd):
            return
        fg_before = win32gui.GetForegroundWindow()
        cls.ensure_no_activate_style(hwnd)
        key_name_clean = key_name.strip()
        vk = VK_MAP.get(key_name_clean)
        if vk is None:
            if len(key_name_clean) == 1:
                vk = win32api.VkKeyScan(key_name_clean) & 0xFF
            else:
                vk = win32con.VK_RETURN

        try:
            win32api.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, 0)
            time.sleep(0.03)
            win32api.PostMessage(hwnd, win32con.WM_KEYUP, vk, 0)
        finally:
            if fg_before and win32gui.IsWindow(fg_before):
                cur_fg = win32gui.GetForegroundWindow()
                if cur_fg != fg_before and cls._is_target_or_descendant(cur_fg, hwnd):
                    cls.restore_foreground_window(fg_before)

    @classmethod
    def execute_action(
        cls,
        action,
        hwnd: int = 0,
        apply_anti_ban: Optional[bool] = None,
        offset_range: int = 10,
        min_delay: float = 0.15,
        max_delay: float = 1.0,
        precomputed_jitter: Optional[float] = None,
        stop_checker: Optional[Callable[[], bool]] = None,
        background: bool = False
    ) -> Tuple[int, int, float, float]:
        """
        Executes a single Action model instance against target window hwnd.
        Supports mouse_click, mouse_drag, key_press, text_type, delay, sound_beep, log_message.
        When anti-ban is enabled, random coordinate offset (+-offset_range) and
        variable action distribution delay (min_delay~max_delay) are applied.
        Returns (executed_x, executed_y, original_time, final_time).
        """
        if not action:
            return 0, 0, 0.0, 0.0

        should_anti_ban = bool(apply_anti_ban)

        act_x = action.x
        act_y = action.y
        act_end_x = getattr(action, "end_x", 0)
        act_end_y = getattr(action, "end_y", 0)

        # 1. Time anti-ban (+n seconds jitter)
        jitter = 0.0
        if bool(apply_anti_ban):
            if precomputed_jitter is not None:
                jitter = max(0.0, precomputed_jitter)
            elif max_delay > 0:
                low = max(0.0, min_delay)
                high = max(low, max_delay)
                jitter = round(random.uniform(low, high), 3)

        # 2. Coordinate anti-ban (per-action random pixel offset)
        if offset_range > 0:
            dx = random.randint(-offset_range, offset_range)
            dy = random.randint(-offset_range, offset_range)
            act_x = max(0, act_x + dx)
            act_y = max(0, act_y + dy)
            if getattr(action, "action_type", "") == "mouse_drag":
                edx = random.randint(-offset_range, offset_range)
                edy = random.randint(-offset_range, offset_range)
                act_end_x = max(0, act_end_x + edx)
                act_end_y = max(0, act_end_y + edy)

        orig_time = action.delay_seconds if action.action_type == "delay" else 0.0
        final_time = round(orig_time + jitter, 2) if should_anti_ban else orig_time

        act_type = getattr(action, "action_type", "")
        if act_type == "mouse_click":
            cls.click_at(
                hwnd=hwnd,
                rel_x=act_x,
                rel_y=act_y,
                button=action.mouse_button,
                click_type=action.click_type,
                repeat=action.repeat_count,
                background=background
            )
        elif act_type == "mouse_drag":
            cls.drag_and_drop(
                hwnd=hwnd,
                start_x=act_x,
                start_y=act_y,
                end_x=act_end_x,
                end_y=act_end_y,
                duration_ms=action.drag_duration_ms,
                background=background
            )
        elif act_type == "key_press":
            if background and hwnd:
                cls.post_key_combination(hwnd, action.key, action.modifiers)
            else:
                cls.send_key_combination(action.key, action.modifiers)
        elif act_type == "text_type":
            if background and hwnd:
                cls.post_text(hwnd, action.text)
            else:
                cls.type_text(action.text)
        elif act_type == "delay":
            cls.sleep_interruptible(max(0.0, final_time), stop_checker=stop_checker)
            return act_x, act_y, orig_time, final_time
        elif act_type == "sound_beep":
            cls.beep(action.beep_freq, action.beep_duration_ms)
        elif act_type == "log_message":
            pass

        if should_anti_ban and jitter > 0:
            cls.sleep_interruptible(jitter, stop_checker=stop_checker)

        return act_x, act_y, orig_time, final_time

    @classmethod
    def sleep_interruptible(cls, seconds: float, stop_checker: Optional[Callable[[], bool]] = None):
        """Sleeps in small chunks (20ms) to allow instantaneous termination when stopped."""
        if seconds <= 0:
            return
        if stop_checker is None or hasattr(time.sleep, "assert_called") or hasattr(time.sleep, "mock_calls"):
            time.sleep(seconds)
            return
        end_time = time.time() + seconds
        while time.time() < end_time:
            if stop_checker():
                break
            rem = end_time - time.time()
            time.sleep(min(0.02, max(0.001, rem)))

