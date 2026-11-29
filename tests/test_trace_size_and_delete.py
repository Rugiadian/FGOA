"""
Unit tests for trace folder size display and non-interactive deletion.
"""
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PyQt5.QtWidgets import QApplication, QPushButton

from core.trace_logger import TraceLogger
from ui.main_window_parts.log_manager import MainWindowLogMixin
from ui.main_window_parts.playback_controller import MainWindowPlaybackMixin


# Ensure single QApplication instance for Qt-dependent tests
app = QApplication.instance() or QApplication([])


class DummyWindow(MainWindowLogMixin, MainWindowPlaybackMixin):
    """Minimal dummy window inheriting mixins for testing."""
    def __init__(self, trace_dir):
        self.trace_dir = trace_dir
        self.btn_delete_trace = QPushButton("🗑️ 추적 폴더 삭제")
        self.logs = []
        self._current_run_loop = 0
        self._last_loop_duration = 0.0

    def _append_log(self, level: str, msg: str):
        self.logs.append((level, msg))


class TestTraceSizeAndDelete(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="fgoa_test_trace_")

    def tearDown(self):
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_trace_dir_size_and_format_bytes(self):
        """Test calculation of trace directory size and byte formatting."""
        # Empty dir
        size = TraceLogger.get_trace_dir_size(self.temp_dir)
        self.assertEqual(size, 0)
        self.assertEqual(TraceLogger.format_bytes(0), "0.0 MB")
        self.assertEqual(TraceLogger.format_bytes(512 * 1024), "0.5 MB")
        self.assertEqual(TraceLogger.format_bytes(10 * 1024 * 1024), "10.0 MB")
        self.assertEqual(TraceLogger.format_bytes(int(1.5 * 1024 * 1024 * 1024)), "1.50 GB")

        # Create dummy files
        sub = os.path.join(self.temp_dir, "loop_1")
        os.makedirs(sub, exist_ok=True)
        file1 = os.path.join(sub, "test1.jpg")
        with open(file1, "wb") as f:
            f.write(b"x" * 2048)

        file2 = os.path.join(self.temp_dir, "test2.jpg")
        with open(file2, "wb") as f:
            f.write(b"y" * 1024)

        total_size = TraceLogger.get_trace_dir_size(self.temp_dir)
        self.assertEqual(total_size, 3072)

    def test_02_update_trace_folder_size_display(self):
        """Test update_trace_folder_size_display updates button label."""
        dummy = DummyWindow(self.temp_dir)
        with patch("ui.main_window_parts.log_manager.get_trace_dir", return_value=self.temp_dir):
            dummy.update_trace_folder_size_display()
            self.assertEqual(dummy.btn_delete_trace.text(), "🗑️ 추적 폴더 삭제 (0.0 MB)")

            # Write 2 MB file
            with open(os.path.join(self.temp_dir, "sample.bin"), "wb") as f:
                f.write(b"\0" * (2 * 1024 * 1024))

            dummy.update_trace_folder_size_display()
            self.assertEqual(dummy.btn_delete_trace.text(), "🗑️ 추적 폴더 삭제 (2.0 MB)")

    def test_03_delete_trace_logs_no_popup_and_logs_to_ui(self):
        """Test deleting trace folder does not show QMessageBox and appends log."""
        dummy = DummyWindow(self.temp_dir)
        # Create files to delete
        sub_dir = os.path.join(self.temp_dir, "scenario_loop_001")
        os.makedirs(sub_dir, exist_ok=True)
        with open(os.path.join(sub_dir, "trace_0001.jpg"), "wb") as f:
            f.write(b"dummy" * 500)

        with patch("ui.main_window_parts.log_manager.get_trace_dir", return_value=self.temp_dir), \
             patch("PyQt5.QtWidgets.QMessageBox.question") as mock_q, \
             patch("PyQt5.QtWidgets.QMessageBox.information") as mock_info:

            dummy.update_trace_folder_size_display()
            self.assertIn("MB", dummy.btn_delete_trace.text())

            # Trigger delete
            dummy._on_delete_trace_logs()

            # Ensure no popups were triggered
            mock_q.assert_not_called()
            mock_info.assert_not_called()

            # Check logs were added
            log_messages = [msg for level, msg in dummy.logs]
            self.assertTrue(any("일괄 정리를 시작합니다" in m for m in log_messages))
            self.assertTrue(any("일괄 삭제 완료" in m or "삭제 완료" in m for m in log_messages))

            # Check directory cleaned
            self.assertFalse(os.path.exists(sub_dir))
            # Button display refreshed to 0.0 MB
            self.assertEqual(dummy.btn_delete_trace.text(), "🗑️ 추적 폴더 삭제 (0.0 MB)")

    def test_04_loop_completed_refreshes_size_display(self):
        """Test that _on_loop_completed calls update_trace_folder_size_display."""
        dummy = DummyWindow(self.temp_dir)
        dummy.update_trace_folder_size_display = MagicMock()

        # Simulate 1 loop completed
        dummy._on_loop_completed(1, 5, 12.34)
        dummy.update_trace_folder_size_display.assert_called_once()


if __name__ == "__main__":
    unittest.main()
