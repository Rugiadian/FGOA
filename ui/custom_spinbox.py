"""
Custom SpinBox component for FGOA.
Solves the Qt limitation where QSpinBox with specialValueText (e.g. '무한 반복 (∞)')
ignores direct numeric keyboard input due to Qt's default QValidator.
"""
import re
from typing import Tuple, Optional
from PyQt5.QtWidgets import QSpinBox, QDoubleSpinBox, QComboBox, QAbstractScrollArea, QPushButton
from PyQt5.QtCore import Qt, QEvent, QTimer
from PyQt5.QtGui import QValidator, QKeyEvent


class CustomSpinBox(QSpinBox):
    """
    Enhanced QSpinBox that seamlessly accepts direct numeric typing and editing
    even when displaying specialValueText (such as '무한 반복 (∞)').
    Supports side-by-side horizontal [▲][▼] adjustment buttons.
    """
    def __init__(self, parent=None, horizontal_buttons=False):
        super().__init__(parent)
        self.btn_spin_up = None
        self.btn_spin_down = None
        self._horizontal_buttons = False
        if horizontal_buttons:
            self.enable_horizontal_buttons(True)
        # Install event filter on internal lineEdit to catch keyboard & mouse interactions
        le = self.lineEdit()
        if le:
            le.installEventFilter(self)

    def enable_horizontal_buttons(self, enable: bool = True):
        """Replaces tiny vertically-halved up/down buttons with side-by-side horizontal [▲][▼] buttons."""
        self._horizontal_buttons = enable
        if enable:
            self.setButtonSymbols(QSpinBox.NoButtons)
            if not getattr(self, "btn_spin_up", None):
                self.btn_spin_up = QPushButton("▲", self)
                self.btn_spin_up.setObjectName("btn_spin_up")
                self.btn_spin_up.setToolTip("값 증가 (위)")
                self.btn_spin_up.setFocusPolicy(Qt.NoFocus)
                self.btn_spin_up.setCursor(Qt.PointingHandCursor)
                self.btn_spin_up.setAutoRepeat(True)
                self.btn_spin_up.setAutoRepeatDelay(400)
                self.btn_spin_up.setAutoRepeatInterval(60)
                self.btn_spin_up.clicked.connect(self.stepUp)

            if not getattr(self, "btn_spin_down", None):
                self.btn_spin_down = QPushButton("▼", self)
                self.btn_spin_down.setObjectName("btn_spin_down")
                self.btn_spin_down.setToolTip("값 감소 (아래)")
                self.btn_spin_down.setFocusPolicy(Qt.NoFocus)
                self.btn_spin_down.setCursor(Qt.PointingHandCursor)
                self.btn_spin_down.setAutoRepeat(True)
                self.btn_spin_down.setAutoRepeatDelay(400)
                self.btn_spin_down.setAutoRepeatInterval(60)
                self.btn_spin_down.clicked.connect(self.stepDown)

            self.btn_spin_up.show()
            self.btn_spin_down.show()
            self._update_button_layout()
        else:
            self.setButtonSymbols(QSpinBox.UpDownArrows)
            if getattr(self, "btn_spin_up", None):
                self.btn_spin_up.hide()
            if getattr(self, "btn_spin_down", None):
                self.btn_spin_down.hide()
            if self.lineEdit():
                self.lineEdit().setContentsMargins(0, 0, 0, 0)

    def _update_button_layout(self):
        if not getattr(self, "btn_spin_up", None) or not getattr(self, "btn_spin_down", None):
            return
        btn_w = 22
        btn_h = max(18, self.height() - 6)
        y = (self.height() - btn_h) // 2
        # Arrange side-by-side: [▲ (위)] on left, [▼ (아래)] on right
        self.btn_spin_down.setGeometry(self.width() - btn_w - 3, y, btn_w, btn_h)
        self.btn_spin_up.setGeometry(self.width() - btn_w * 2 - 5, y, btn_w, btn_h)
        if self.lineEdit():
            self.lineEdit().setContentsMargins(0, 0, btn_w * 2 + 8, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "_horizontal_buttons", False):
            self._update_button_layout()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.EnabledChange:
            if getattr(self, "btn_spin_up", None):
                self.btn_spin_up.setEnabled(self.isEnabled())
            if getattr(self, "btn_spin_down", None):
                self.btn_spin_down.setEnabled(self.isEnabled())

    def eventFilter(self, obj, event):
        if obj == self.lineEdit():
            if event.type() == QEvent.KeyPress:
                if self._handle_key_input(event):
                    return True
            elif event.type() == QEvent.Wheel:
                forward_wheel_event_to_scroll_area(self, event)
                return True
            elif event.type() == QEvent.FocusIn:
                if self.specialValueText() and self.value() == self.minimum():
                    QTimer.singleShot(0, self.lineEdit().selectAll)
            elif event.type() == QEvent.MouseButtonRelease:
                if (
                    self.specialValueText()
                    and self.value() == self.minimum()
                    and not self.lineEdit().hasSelectedText()
                ):
                    QTimer.singleShot(0, self.lineEdit().selectAll)
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent):
        if self._handle_key_input(event):
            return
        super().keyPressEvent(event)

    def _handle_key_input(self, event: QKeyEvent) -> bool:
        """
        Intercepts keys when specialValueText is shown so that users can type
        digits or clear the field immediately without having to manually erase the special text.
        """
        key = event.key()
        text = event.text()
        sp_text = self.specialValueText()
        cur_text = self.lineEdit().text()

        # Handle Backspace / Delete when specialValueText is shown
        if key in (Qt.Key_Backspace, Qt.Key_Delete):
            if sp_text and (cur_text == sp_text or sp_text in cur_text):
                self.lineEdit().clear()
                return True

        # Handle numeric input (0-9) when specialValueText is shown
        if text and text.isdigit():
            if sp_text and (cur_text == sp_text or sp_text in cur_text or not cur_text.isdigit()):
                self.lineEdit().clear()
                self.lineEdit().insert(text)
                return True

        return False

    def validate(self, input_text: str, pos: int) -> Tuple[QValidator.State, str, int]:
        """
        Custom validation that permits specialValueText, its prefixes, empty string,
        and numeric strings within the allowed range.
        """
        sp_text = self.specialValueText()
        if sp_text:
            if input_text == sp_text:
                return (QValidator.Acceptable, input_text, pos)
            if not input_text or sp_text.startswith(input_text):
                return (QValidator.Intermediate, input_text, pos)

        stripped = input_text.strip()
        if not stripped:
            return (QValidator.Intermediate, input_text, pos)

        digits = re.sub(r'[^\d]', '', stripped)
        if digits:
            try:
                val = int(digits)
                if self.minimum() <= val <= self.maximum():
                    return (QValidator.Acceptable, input_text, pos)
                elif val < self.minimum():
                    return (QValidator.Intermediate, input_text, pos)
                else:
                    return (QValidator.Invalid, input_text, pos)
            except ValueError:
                return (QValidator.Invalid, input_text, pos)

        return (QValidator.Invalid, input_text, pos)

    def fixup(self, input_text: str) -> str:
        """
        Converts partial or empty input into a valid value upon editing finished.
        """
        sp_text = self.specialValueText()
        digits = re.sub(r'[^\d]', '', input_text)
        if digits:
            try:
                val = int(digits)
                val = max(self.minimum(), min(self.maximum(), val))
                if val == self.minimum() and sp_text:
                    return sp_text
                return str(val)
            except ValueError:
                pass

        if sp_text:
            return sp_text
        return str(self.minimum())

    def valueFromText(self, text: str) -> int:
        sp_text = self.specialValueText()
        if sp_text and text == sp_text:
            return self.minimum()
        digits = re.sub(r'[^\d]', '', text)
        if digits:
            try:
                val = int(digits)
                return max(self.minimum(), min(self.maximum(), val))
            except ValueError:
                pass
        return self.minimum()

    def textFromValue(self, val: int) -> str:
        if val == self.minimum() and self.specialValueText():
            return self.specialValueText()
        return str(val)

    def wheelEvent(self, event):
        """Forward mouse wheel events so parent scroll areas can scroll without modifying value."""
        forward_wheel_event_to_scroll_area(self, event)


def forward_wheel_event_to_scroll_area(widget, event):
    """
    Forwards mouse wheel events up to the nearest ancestor QAbstractScrollArea
    so that scrolling down/up scrolls the page/view instead of modifying the widget's value.
    """
    p = widget.parent()
    while p:
        if isinstance(p, QAbstractScrollArea):
            p.wheelEvent(event)
            return
        p = p.parent()
    event.ignore()


class NoWheelComboBox(QComboBox):
    """
    QComboBox that ignores mouse wheel events and forwards them to parent scroll areas.
    Prevents unintentional option changes when scrolling parent scroll areas.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        le = self.lineEdit()
        if le:
            le.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj == self.lineEdit() and event.type() == QEvent.Wheel:
            forward_wheel_event_to_scroll_area(self, event)
            return True
        return super().eventFilter(obj, event)

    def wheelEvent(self, event):
        forward_wheel_event_to_scroll_area(self, event)


class NoWheelSpinBox(CustomSpinBox):
    """
    Enhanced QSpinBox that ignores mouse wheel events and forwards to parent scroll area.
    """
    def wheelEvent(self, event):
        forward_wheel_event_to_scroll_area(self, event)


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    """
    QDoubleSpinBox that ignores mouse wheel events and forwards to parent scroll area.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        le = self.lineEdit()
        if le:
            le.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj == self.lineEdit() and event.type() == QEvent.Wheel:
            forward_wheel_event_to_scroll_area(self, event)
            return True
        return super().eventFilter(obj, event)

    def wheelEvent(self, event):
        forward_wheel_event_to_scroll_area(self, event)


# Alias for convenience
SeamlessSpinBox = CustomSpinBox
