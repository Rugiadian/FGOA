"""
Main Window for FGOA (Windows Auto Input & Color Automation Tool).
3-Pane Professional Architecture:
- Left pane: Scenario List & Sequence Toolbar (QFrame card_frame)
- Center pane: Always-open Unity Inspector (Properties, Brain Branching, Eye Conditions, Hand Actions)
- Right pane: Real-time Execution Log & Diagnostics
- Themes: Full support for Light Mode and Dark Mode with Fusion-based clean backgrounds
- Live Code Reload: Automatically reloads when code is saved in editor without file-lock issues
"""
import os
import sys
import json
import copy
import re
import html
from ctypes import wintypes
from typing import Optional, Dict, List, Tuple, Any
from PyQt5.QtWidgets import (
    QScrollArea,
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QToolBar,
    QFileDialog, QMessageBox, QSplitter, QTextEdit, QTextBrowser, QStatusBar,
    QFrame, QAbstractItemView, QShortcut, QDockWidget, QMenu,
    QAction, QActionGroup, QInputDialog, QSizePolicy, QApplication, QTabWidget, QStyle,
    QDialog, QColorDialog
)
from PyQt5.QtGui import QColor, QFont, QIcon, QKeySequence, QDrag, QCursor, QPixmap
from PyQt5.QtCore import Qt, QTimer, QFileSystemWatcher, QProcess, QByteArray, pyqtSignal, QMimeData, QSize, QPoint, QEvent

from core.models import Project, Scenario, Condition, Action, ColorPoint, ActionSequence, make_block_palette
from core.window_manager import WindowManager, WindowInfo
from core.evaluator import ConditionEvaluator
from core.runner import WorkflowRunner
from core.power_manager import PowerManager
from core.preset_manager import PresetManager
from core.version import __version__
from ui.theme import get_stylesheet, get_theme_colors, CHECK_ICON_PATH
from ui.window_picker_dialog import WindowPickerDialog
from ui.inspector_widget import InspectorWidget
from ui.modules_manager_widget import ModulesManagerWidget
from ui.widgets.color_badge import WarningBadge
from ui.widgets.flow_layout import FlowLayout
from ui.preset_dialog import SavePresetDialog, PresetManagerDialog
from ui.action_overlay import ActionOverlayWindow
from ui.anti_ban_dialog import AntiBanDialog
from ui.virtual_canvas_window import VirtualCanvasWindow
from ui.anti_burn_in_overlay import AntiBurnInOverlay
from ui.image_preview_dialog import show_image_preview
from ui.custom_spinbox import NoWheelComboBox, NoWheelSpinBox
from core.global_hotkey import GlobalHotkeyListener
from ui.floating_stop_widget import GlobalFloatingStopWidget
from ui.custom_spinbox import CustomSpinBox
from core.path_utils import to_absolute_path, to_relative_path
from core.config import get_config_filepath
from ui.main_window_parts import (
    MainWindowLogMixin,
    MainWindowConfigLifecycleMixin,
    MainWindowPlaybackMixin,
    MainWindowTargetMixin,
    MainWindowLayoutThemeMixin,
    MainWindowTableMixin,
)


CONFIG_FILE = get_config_filepath()
TEMP_RELOAD_FILE = "_temp_reload_project.json"

# Modular components extracted for token optimization & clean architecture
from ui.scenario_table_widget import ScenarioVerticalHeader, DraggableScenarioTableWidget


class ResponsiveTabWidget(QTabWidget):
    """
    QTabWidget that reports its minimumSizeHint based on the current active tab
    rather than the maximum of all tabs, allowing parent dock/splitter containers
    to shrink when a compact tab is active.
    """
    def minimumSizeHint(self) -> QSize:
        cur = self.currentWidget()
        if cur:
            sz = cur.minimumSizeHint()
            tb = self.tabBar()
            tb_h = tb.height() if tb else 28
            return QSize(max(180, sz.width()), max(100, sz.height() + tb_h))
        return super().minimumSizeHint()

    def sizeHint(self) -> QSize:
        cur = self.currentWidget()
        if cur:
            return cur.sizeHint()
        return super().sizeHint()


class ResponsiveLogPane(QFrame):
    """
    QFrame for real-time console log pane that provides a compact minimumSizeHint,
    allowing the parent QDockWidget to be resized and shrink horizontally.
    """
    def minimumSizeHint(self) -> QSize:
        return QSize(160, 60)


class MainWindow(
    MainWindowConfigLifecycleMixin,
    MainWindowPlaybackMixin,
    MainWindowTargetMixin,
    MainWindowLayoutThemeMixin,
    MainWindowTableMixin,
    MainWindowLogMixin,
    QMainWindow,
):
    """
    Main application window with 3-Pane (Scenario Table | Inspector | Realtime Log) layout
    and full Light/Dark mode support.
    """

    def __init__(self):
        super().__init__()
        self.project = Project()
        self.target_hwnd: int = 0
        self.runner: Optional[WorkflowRunner] = None
        self._current_run_loop: int = 0
        self._last_loop_duration: float = 0.0
        self._last_config_target_title: str = ""
        self.current_project_path: Optional[str] = None
        self.last_project_path: Optional[str] = None
        self.virtual_canvas_window: Optional[VirtualCanvasWindow] = None
        self.anti_burn_overlay: AntiBurnInOverlay = AntiBurnInOverlay(self)
        self.current_theme: str = "light"  # Default to light mode

        self._update_window_title()
        self.resize(1380, 880)
        self.setMinimumSize(1020, 650)

        self.custom_layouts: Dict[str, str] = {}
        self.current_layout_name: str = "기본 3열 (Default)"
        self.default_layout_name: str = "기본 3열 (Default)"
        self._saved_dock_state: Optional[str] = None

        # Scenario list Undo / Redo history
        self.scenario_undo_stack: List[Tuple[str, List[Dict[str, Any]]]] = []
        self.scenario_redo_stack: List[Tuple[str, List[Dict[str, Any]]]] = []
        self._is_undoing_redoing_scenario: bool = False
        self._current_running_row: Optional[int] = None
        self._paused_scenario_id: Optional[str] = None
        self._last_running_scenario_id: Optional[str] = None

        # Debounced auto-save timer for window geometry & position/size changes
        self._config_save_timer = QTimer(self)
        self._config_save_timer.setSingleShot(True)
        self._config_save_timer.setInterval(600)
        self._config_save_timer.timeout.connect(self._save_app_config)

        # 시작 중(UI 구성 ~ 도크 복원)에는 도크 신호로 인한 자동 저장이 저장된 레이아웃을 덮어쓰지 않도록 보호
        self._initializing_layout = True

        # Load user settings
        self._load_app_config()

        # Check for reload state or auto-restore last used project
        reloaded = self._check_reload_state()
        if not reloaded and self.last_project_path and os.path.isfile(self.last_project_path):
            try:
                with open(self.last_project_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.project = Project.from_dict(data)
                self.current_project_path = self.last_project_path
                self._update_window_title()
            except Exception:
                self.current_project_path = None

        # Sample initial scenario if empty
        self._init_sample_project()

        self._init_ui()
        self._init_layout_and_docks()
        self._apply_ui_config()
        self._initializing_layout = False
        self._apply_theme()
        self._refresh_scenario_table()
        self._update_target_label(None)
        self._auto_track_target_window()
        self._start_target_monitor_timer()
        self._init_code_watcher()

        if self.current_project_path:
            self.status_bar.showMessage(f"📂 마지막 사용 프로젝트 자동 복원 완료: {os.path.basename(self.current_project_path)}", 4000)

        # Check if previous crash log exists
        from core.logger import CRASH_LOG_PATH
        if os.path.exists(CRASH_LOG_PATH) and os.path.getsize(CRASH_LOG_PATH) > 0:
            self.status_bar.showMessage("⚠️ 이전 크래시 로그가 기록되어 있습니다. 상단 [📋 에러 로그] 버튼으로 확인하세요.", 8000)

        # Initial selection to first scenario
        if self.project.scenarios:
            self.tbl_scenarios.selectRow(0)

        # Global hotkey and floating emergency stop widget
        self._init_global_hotkey_and_floating_stop()

    # Configuration, Global Hotkeys & Window Lifecycle events are in MainWindowConfigLifecycleMixin (ui/main_window_parts/config_lifecycle.py)

    def _init_sample_project(self):
        """Create sample scenario sequence so the user sees immediate example usage."""
        if not self.project.scenarios:
            s1 = Scenario(
                step_number=1,
                scenario_number=1,
                name="전투 진입 확인",
                enabled=True,
                condition=Condition(
                    name="전투 화면 인식",
                    logic_operator="AND",
                    points=[
                        ColorPoint(x=100, y=100, r=220, g=20, b=60, tolerance=20),
                        ColorPoint(x=350, y=120, r=255, g=255, b=255, tolerance=15)
                    ]
                ),
                on_match="execute",
                on_mismatch="retry",
                retry_max_count=5,
                retry_interval_sec=1.0,
                actions=[
                    Action(action_type="mouse_click", x=450, y=550, mouse_button="left", repeat_count=1),
                    Action(action_type="delay", delay_seconds=2.0)
                ]
            )
            s2 = Scenario(
                step_number=2,
                scenario_number=2,
                name="스킬 1 발동",
                enabled=True,
                condition=None,
                on_match="execute",
                actions=[
                    Action(action_type="mouse_click", x=120, y=620, mouse_button="left"),
                    Action(action_type="delay", delay_seconds=1.5)
                ]
            )
            s3 = Scenario(
                step_number=3,
                scenario_number=3,
                name="결과 대기 및 복귀",
                enabled=True,
                condition=Condition(
                    name="클리어 화면 인식",
                    points=[
                        ColorPoint(x=640, y=360, r=255, g=215, b=0, tolerance=25)
                    ]
                ),
                on_match="jump",
                jump_target_on_match=s1.id,
                on_mismatch="next",
                actions=[
                    Action(action_type="mouse_click", x=640, y=680, mouse_button="left"),
                    Action(action_type="delay", delay_seconds=3.0)
                ]
            )
            self.project.scenarios = [s1, s2, s3]
            self.project.renumber_steps()

    def _init_ui(self):
        # 0. Setup Window Docking Features (Unity style)
        self.setDockNestingEnabled(True)
        self.setDockOptions(
            QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks | QMainWindow.AnimatedDocks | QMainWindow.GroupedDragging
        )
        self.setCorner(Qt.TopLeftCorner, Qt.LeftDockWidgetArea)
        self.setCorner(Qt.BottomLeftCorner, Qt.BottomDockWidgetArea)
        self.setCorner(Qt.TopRightCorner, Qt.RightDockWidgetArea)
        self.setCorner(Qt.BottomRightCorner, Qt.BottomDockWidgetArea)

        dummy_central = QWidget()
        dummy_central.setMaximumSize(0, 0)
        self.setCentralWidget(dummy_central)

        # 1. Top Target Window & Layout Selector Bar (2-Row Wrapped Layout)
        target_frame = QFrame()
        target_frame.setObjectName("card_frame")
        target_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        t_main_layout = QVBoxLayout(target_frame)
        t_main_layout.setContentsMargins(10, 6, 10, 6)
        t_main_layout.setSpacing(6)

        # ----------------------------------------------------
        # Row 1: File Actions (열기/저장/다른이름) + Target Window & Authoring Resolution Settings
        # ----------------------------------------------------
        row1_layout = QHBoxLayout()
        row1_layout.setContentsMargins(0, 0, 0, 0)
        row1_layout.setSpacing(6)

        # 1-1. 시나리오 파일 관리 버튼 그룹 (최상단 좌측 배치: 열기, 저장, 다른이름으로 저장)
        self.btn_open_proj = QPushButton("📂 열기")
        self.btn_open_proj.setToolTip("시나리오 프로젝트 파일(.json) 열기 (Ctrl+O)")
        self.btn_open_proj.clicked.connect(self._on_open_project)
        row1_layout.addWidget(self.btn_open_proj)

        self.btn_save_proj = QPushButton("💾 저장")
        self.btn_save_proj.setToolTip("불러들인 파일에 바로 저장 (Ctrl+S)")
        self.btn_save_proj.clicked.connect(self._on_save_project)
        row1_layout.addWidget(self.btn_save_proj)

        self.btn_save_as_proj = QPushButton("💾 다른이름 저장")
        self.btn_save_as_proj.setToolTip("새로운 파일로 다른 이름 저장 (Ctrl+Shift+S)")
        self.btn_save_as_proj.clicked.connect(self._on_save_project_as)
        row1_layout.addWidget(self.btn_save_as_proj)

        sep_file = QFrame()
        sep_file.setFrameShape(QFrame.VLine)
        sep_file.setFrameShadow(QFrame.Sunken)
        sep_file.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        row1_layout.addWidget(sep_file)

        # 1-2. 대상 게임 창 & 창 선택 (가상 캔버스, 기준 이미지 등록 통합)
        row1_layout.addWidget(QLabel("🎯 대상 게임 창:"))
        self.lbl_target_info = QLabel("선택된 창 없음 (창 선택 버튼을 클릭하세요)")
        self.lbl_target_info.setStyleSheet("font-weight: bold; color: #d97706;")
        row1_layout.addWidget(self.lbl_target_info, 1)

        self.btn_select_win = QPushButton("🎯 창 선택 ▼")
        self.btn_select_win.setObjectName("btn_primary")
        self.btn_select_win.setToolTip("타겟 애플리케이션 창, 가상 캔버스, 또는 기준 이미지를 선택하여 타겟으로 지정합니다.")
        menu_select_win = QMenu(self)
        act_sel_window = menu_select_win.addAction("🖥️ 실행 중인 창 선택...")
        act_sel_window.triggered.connect(lambda: self._on_select_target_window(0))
        act_sel_canvas = menu_select_win.addAction("🎨 가상 캔버스 타겟 열기")
        act_sel_canvas.triggered.connect(self._on_open_virtual_canvas)
        menu_select_win.addSeparator()
        act_sel_ref_file = menu_select_win.addAction("🖼️ 기준 이미지 등록 (파일 선택)...")
        act_sel_ref_file.triggered.connect(self._on_register_authoring_image)
        act_sel_ref_gal = menu_select_win.addAction("🖼️ 레퍼런스 갤러리에서 기준 이미지 선택...")
        act_sel_ref_gal.triggered.connect(self._on_select_authoring_image_from_gallery)
        menu_select_win.addSeparator()
        act_sel_manual = menu_select_win.addAction("📐 해상도 수동 직접 입력...")
        act_sel_manual.triggered.connect(self._on_manual_authoring_resolution)
        self.btn_select_win.setMenu(menu_select_win)
        row1_layout.addWidget(self.btn_select_win)

        self.btn_focus_win = QPushButton("창 활성화")
        self.btn_focus_win.setToolTip("타겟 창의 비활성(WS_EX_NOACTIVATE) 속성을 복원하고 화면 최상위로 활성화합니다.")
        self.btn_focus_win.clicked.connect(self._on_focus_target_window)
        row1_layout.addWidget(self.btn_focus_win)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.VLine)
        sep1.setFrameShadow(QFrame.Sunken)
        sep1.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        row1_layout.addWidget(sep1)

        # Scenario Authoring Resolution Display
        self.lbl_authoring_res = QLabel()
        self.lbl_authoring_res.setObjectName("lbl_authoring_res")
        self.lbl_authoring_res.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lbl_authoring_res.customContextMenuRequested.connect(self._on_authoring_res_context_menu)
        row1_layout.addWidget(self.lbl_authoring_res)

        btn_gallery = QPushButton("🖼️ 레퍼런스 갤러리")
        btn_gallery.setToolTip("참조 이미지 보관함 및 어느 조건/액션에서 사용 중인지 확인합니다.")
        btn_gallery.clicked.connect(self._on_open_reference_gallery)
        row1_layout.addWidget(btn_gallery)

        # Backwards-compatibility hidden children for tests expecting them in target_frame
        self.btn_register_ref_img = QPushButton("🖼️ 기준 이미지 등록 ▼", target_frame)
        self.btn_register_ref_img.hide()
        self.btn_register_ref_img.clicked.connect(self._on_show_authoring_menu)
        self.btn_register_ref_img.setContextMenuPolicy(Qt.CustomContextMenu)
        self.btn_register_ref_img.customContextMenuRequested.connect(self._on_authoring_res_context_menu)

        self.btn_virtual_canvas = QPushButton("🎨 가상 캔버스", target_frame)
        self.btn_virtual_canvas.hide()
        self.btn_virtual_canvas.clicked.connect(self._on_open_virtual_canvas)

        t_main_layout.addLayout(row1_layout)

        # ----------------------------------------------------
        # Row 2: Layout, Tools, Reload & Quick Controls
        # ----------------------------------------------------
        row2_layout = QHBoxLayout()
        row2_layout.setContentsMargins(0, 0, 0, 0)
        row2_layout.setSpacing(6)

        # Unity-style Dynamic Layout Selector
        row2_layout.addWidget(QLabel("📐 레이아웃:"))
        self.combo_layout = NoWheelComboBox()
        self.combo_layout.setObjectName("combo_layout")
        self.combo_layout.setMinimumWidth(135)
        self.combo_layout.setToolTip("유니티 스타일 유동적 레이아웃 전환 (기본/와이드/세로/탭/인스펙터 전면 등)")
        self.combo_layout.currentTextChanged.connect(self._on_layout_combo_changed)
        row2_layout.addWidget(self.combo_layout)

        # Default Layout Selector Button with Popup Menu
        self.btn_default_layout = QPushButton("📐 기본 레이아웃 ▼")
        self.btn_default_layout.setObjectName("btn_default_layout")
        self.btn_default_layout.setCursor(Qt.PointingHandCursor)
        self.btn_default_layout.setToolTip("기본 레이아웃을 선택하여 즉시 적용하거나 시작 기본값을 변경합니다.")
        row2_layout.addWidget(self.btn_default_layout)

        # Layout Lock Button (토글 버튼: 패널 드래그 및 탈착/이동 방지)
        self.btn_lock_layout = QPushButton("🔓 잠금")
        self.btn_lock_layout.setObjectName("btn_lock_layout")
        self.btn_lock_layout.setCheckable(True)
        self.btn_lock_layout.setChecked(False)
        self.btn_lock_layout.setCursor(Qt.PointingHandCursor)
        self.btn_lock_layout.setToolTip("패널 레이아웃 이동 및 탈착을 잠급니다. (클릭하여 잠금)")
        self.btn_lock_layout.toggled.connect(self._on_toggle_lock_layout)
        row2_layout.addWidget(self.btn_lock_layout)

        # Unity-style Window/Panels Menu
        self.btn_panels_menu = QPushButton("🪟 패널 표시 ▼")
        self.btn_panels_menu.setToolTip("패널(시나리오 목록, 인스펙터, 실행 로그) 표시/숨김 상태 제어")
        row2_layout.addWidget(self.btn_panels_menu)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.VLine)
        sep2.setFrameShadow(QFrame.Sunken)
        sep2.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        row2_layout.addWidget(sep2)

        # Hot Reload Controls
        self.chk_hot_reload = QCheckBox("코드 자동 리로드")
        self.chk_hot_reload.setChecked(False)
        self.chk_hot_reload.setToolTip("코드(.py) 파일 수정 저장 시 프로그램을 즉시 자동 재시작합니다.")
        self.chk_hot_reload.toggled.connect(lambda _: self._save_app_config())
        row2_layout.addWidget(self.chk_hot_reload)

        btn_reload = QPushButton("🔄 리로드 (Ctrl+R)")
        btn_reload.setToolTip("프로그램을 즉시 리로드합니다. (단축키: Ctrl+R / F8)")
        btn_reload.clicked.connect(self._reload_application)
        row2_layout.addWidget(btn_reload)

        btn_error_log = QPushButton("📋 에러 로그")
        btn_error_log.setToolTip("오류 발생 기록(fgoa_crash.log)을 텍스트 편집기로 엽니다.")
        btn_error_log.clicked.connect(self._on_open_crash_log)
        row2_layout.addWidget(btn_error_log)

        row2_layout.addStretch()

        # Theme Toggle Button
        self.btn_theme_toggle = QPushButton()
        self.btn_theme_toggle.setObjectName("btn_theme")
        self.btn_theme_toggle.clicked.connect(self._toggle_theme)
        self._update_theme_toggle_btn()
        row2_layout.addWidget(self.btn_theme_toggle)

        t_main_layout.addLayout(row2_layout)

        # Initial authoring resolution display update
        self._update_authoring_resolution_display()

        # Top ToolBar
        self.top_toolbar = QToolBar("Target & Tools", self)
        self.top_toolbar.setObjectName("TopToolBar")
        self.top_toolbar.setMovable(False)
        self.top_toolbar.setFloatable(False)
        self.top_toolbar.setStyleSheet("border: none; padding: 0px; margin: 2px 4px;")
        self.top_toolbar.addWidget(target_frame)
        self.addToolBar(Qt.TopToolBarArea, self.top_toolbar)

        # ==========================================
        # Pane 1: Left (Scenario Table & Sequence Toolbar)
        # ==========================================
        left_pane = QFrame()
        left_pane.setObjectName("card_frame")
        l_layout = QVBoxLayout(left_pane)
        l_layout.setContentsMargins(8, 8, 8, 8)
        l_layout.setSpacing(6)

        # Pane Header: 📜 시나리오 목록 (Scenarios)
        pane_hdr = QHBoxLayout()
        lbl_scen_title = QLabel("📜 시나리오 목록 (Scenarios)")
        lbl_scen_title.setStyleSheet("font-weight: bold; font-size: 9.5pt;")
        pane_hdr.addWidget(lbl_scen_title)
        pane_hdr.addStretch()
        self.lbl_scen_count = QLabel("총 0개")
        self.lbl_scen_count.setStyleSheet("color: #64748b; font-size: 8.5pt;")
        pane_hdr.addWidget(self.lbl_scen_count)
        l_layout.addLayout(pane_hdr)

        # Toolbar with responsive FlowLayout + dedicated bottom row for reorder & undo/redo
        tb_container = QWidget()
        tb_container.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        tb_v_layout = QVBoxLayout(tb_container)
        tb_v_layout.setContentsMargins(0, 0, 0, 0)
        tb_v_layout.setSpacing(4)

        # Row 1 (Upper tools wrapped with FlowLayout): CRUD, Folder, Loops, Presets, Save/Load
        row1_flow_widget = QWidget()
        row1_flow_widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        row1_flow = FlowLayout(row1_flow_widget, margin=0, spacing=4)

        btn_new_scen = QPushButton("📄 새 시나리오")
        btn_new_scen.setToolTip("노드가 하나도 없는 완전히 빈 새 시나리오 프로젝트를 생성합니다. (Ctrl+N)")
        btn_new_scen.clicked.connect(self._on_new_scenario_project)
        row1_flow.addWidget(btn_new_scen)

        btn_add = QPushButton("➕ 추가")
        btn_add.clicked.connect(self._on_add_scenario)
        row1_flow.addWidget(btn_add)

        btn_add_folder = QPushButton("📁 폴더 추가")
        btn_add_folder.setToolTip("시인성 향상 및 시나리오 목록 정리를 위한 그룹 폴더를 추가합니다. (진행에 영향 없음)")
        btn_add_folder.clicked.connect(self._on_add_folder)
        row1_flow.addWidget(btn_add_folder)

        btn_add_loop = QPushButton("🔁 루프 추가")
        btn_add_loop.setToolTip("루프 시작과 종료 노드로 구성된 루프 블록을 추가합니다.")
        btn_add_loop.clicked.connect(self._on_add_loop_block)
        row1_flow.addWidget(btn_add_loop)

        btn_dup = QPushButton("📋 복제")
        btn_dup.clicked.connect(self._on_duplicate_scenario)
        row1_flow.addWidget(btn_dup)

        btn_del = QPushButton("🗑️ 삭제")
        btn_del.clicked.connect(self._on_delete_scenario)
        row1_flow.addWidget(btn_del)

        # PRESET BUTTON
        self.btn_preset = QPushButton("📦 프리셋 ▼")
        self.btn_preset.setObjectName("btn_preset")
        self.btn_preset.setToolTip("시나리오 프리셋 선택 저장 및 불러오기 (단축키: Ctrl+L / Ctrl+Shift+S)")
        menu_preset = QMenu(self)

        act_load_preset = menu_preset.addAction("📥 프리셋 불러오기... (Ctrl+L)")
        act_load_preset.triggered.connect(self._on_open_preset_manager)

        act_save_preset = menu_preset.addAction("💾 선택한 시나리오 프리셋 저장... (Ctrl+Shift+S)")
        act_save_preset.triggered.connect(self._on_save_preset)

        menu_preset.addSeparator()

        sub_quick = menu_preset.addMenu("⚡ 빠른 기본 프리셋 추가")
        act_q1 = sub_quick.addAction("[기본] 전투 사이클 템플릿")
        act_q1.triggered.connect(lambda: self._on_quick_load_preset("preset_battle_cycle"))
        act_q2 = sub_quick.addAction("[기본] 단순 반복 클릭 및 딜레이")
        act_q2.triggered.connect(lambda: self._on_quick_load_preset("preset_click_delay"))
        act_q3 = sub_quick.addAction("[기본] 5회 카운트 루프 블록")
        act_q3.triggered.connect(lambda: self._on_quick_load_preset("preset_loop_block"))

        self.btn_preset.setMenu(menu_preset)
        row1_flow.addWidget(self.btn_preset)

        # File open/save buttons moved to top bar left of target window per user request

        tb_v_layout.addWidget(row1_flow_widget)

        # Row 2 (마지막 줄): 순서 위, 아래 이동, 취소, 다시(redo), 잠금, 열 보기를 한 그룹으로 마지막 줄에 배치
        row2_reorder_bar = QWidget()
        row2_reorder_bar.setObjectName("row2_reorder_bar")
        row2_reorder_bar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        row2_reorder_layout = FlowLayout(row2_reorder_bar, margin=0, spacing=3)

        btn_up = QPushButton("⬆️ 위")
        btn_up.setToolTip("선택한 시나리오를 한 줄 위로 이동")
        btn_up.clicked.connect(self._on_move_up)
        row2_reorder_layout.addWidget(btn_up)

        btn_down = QPushButton("⬇️ 아래")
        btn_down.setToolTip("선택한 시나리오를 한 줄 아래로 이동")
        btn_down.clicked.connect(self._on_move_down)
        row2_reorder_layout.addWidget(btn_down)

        # Undo / Redo for Scenario List
        self.btn_undo_scenario = QPushButton("↩️ 취소")
        self.btn_undo_scenario.setToolTip("시나리오 목록 변경 작업 실행 취소 (Ctrl+Z)")
        self.btn_undo_scenario.clicked.connect(self._undo_scenario)
        self.btn_undo_scenario.setEnabled(False)
        row2_reorder_layout.addWidget(self.btn_undo_scenario)

        self.btn_redo_scenario = QPushButton("▶️ 다시")
        self.btn_redo_scenario.setToolTip("취소한 시나리오 목록 변경 작업 다시 실행 (Ctrl+Y / Ctrl+Shift+Z)")
        self.btn_redo_scenario.clicked.connect(self._redo_scenario)
        self.btn_redo_scenario.setEnabled(False)
        row2_reorder_layout.addWidget(self.btn_redo_scenario)

        # Lock scenario order button (토글 버튼: 드래그 앤 드롭 순서 변경 방지)
        self.btn_lock_scenario_order = QPushButton("🔓 잠금")
        self.btn_lock_scenario_order.setObjectName("btn_lock_scenario_order")
        self.btn_lock_scenario_order.setCheckable(True)
        self.btn_lock_scenario_order.setChecked(False)
        self.btn_lock_scenario_order.setCursor(Qt.PointingHandCursor)
        self.btn_lock_scenario_order.setToolTip("시나리오 목록 드래그 앤 드롭 순서 변경을 잠급니다. (클릭하여 잠금)")
        self.btn_lock_scenario_order.toggled.connect(self._on_toggle_lock_scenario_order)
        row2_reorder_layout.addWidget(self.btn_lock_scenario_order)

        self.btn_col_visibility = QPushButton("👁️ 열 ▼")
        self.btn_col_visibility.setToolTip("시나리오 목록의 표시할 열(인식, 액션)을 선택합니다.")
        row2_reorder_layout.addWidget(self.btn_col_visibility)

        tb_v_layout.addWidget(row2_reorder_bar)

        l_layout.addWidget(tb_container)

        # Scenario Table (Full height)
        self.tbl_scenarios = DraggableScenarioTableWidget()
        self.tbl_scenarios.setColumnCount(6)
        self.tbl_scenarios.sig_row_reordered.connect(self._on_scenario_row_reordered)
        self.tbl_scenarios.sig_delete_requested.connect(self._on_delete_scenario)
        self.tbl_scenarios.setHorizontalHeaderLabels([
            "스냅샷", "고유 ID", "활성", "시나리오 이름", "인식", "액션"
        ])
        
        # Responsive header resizing (Interactive mode allowing user adjustment and dynamic proportionality)
        header = self.tbl_scenarios.horizontalHeader()
        for col_idx in range(6):
            header.setSectionResizeMode(col_idx, QHeaderView.Interactive)
        self.tbl_scenarios.adjust_column_widths()
        self.tbl_scenarios.verticalHeader().setDefaultSectionSize(26)

        # Connect column visibility menu and auto-save
        self.btn_col_visibility.setMenu(self.tbl_scenarios.create_column_visibility_menu(self.btn_col_visibility))
        self.tbl_scenarios.sig_column_visibility_changed.connect(lambda col, vis: self._save_app_config())

        # Restore cached column visibility and lock state if present
        if hasattr(self, "_cached_config") and self._cached_config:
            cols_vis = self._cached_config.get("scenario_columns_visible")
            if isinstance(cols_vis, dict):
                self.tbl_scenarios.set_column_visibility_state(cols_vis)
            
            order_locked = bool(self._cached_config.get("scenario_order_locked", False))
            self.btn_lock_scenario_order.blockSignals(True)
            self.btn_lock_scenario_order.setChecked(order_locked)
            self.tbl_scenarios.set_reorder_locked(order_locked)
            self._update_lock_scenario_order_btn_ui(order_locked)
            self.btn_lock_scenario_order.blockSignals(False)

            layout_locked = bool(self._cached_config.get("layout_locked", False))
            self.btn_lock_layout.blockSignals(True)
            self.btn_lock_layout.setChecked(layout_locked)
            self.set_layout_locked(layout_locked, save=False)
            self.btn_lock_layout.blockSignals(False)

        self.tbl_scenarios.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_scenarios.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tbl_scenarios.setAlternatingRowColors(True)
        self.tbl_scenarios.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.tbl_scenarios.cellDoubleClicked.connect(self._on_scenario_cell_double_clicked)
        self.tbl_scenarios.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl_scenarios.customContextMenuRequested.connect(self._on_scenario_context_menu)
        l_layout.addWidget(self.tbl_scenarios, 1)

        # Dock 1: Left Pane (Scenarios & Modules Responsive Tab Widget)
        self.tab_scenario_manager = ResponsiveTabWidget()
        self.tab_scenario_manager.setObjectName("TabScenarioManager")
        self.tab_scenario_manager.addTab(left_pane, "📜 시나리오 흐름")

        self.modules_widget = ModulesManagerWidget(self.project, self.target_hwnd, parent=self)
        self.modules_widget.sig_module_changed.connect(self._on_modules_changed)
        self.modules_widget.sig_log.connect(self._append_log)
        self.tab_scenario_manager.addTab(self.modules_widget, "🧩 모듈 / 노드 목록")
        self.tab_scenario_manager.currentChanged.connect(lambda _: self.dock_scenarios.updateGeometry())

        self.dock_scenarios = QDockWidget("📜 시나리오 및 모듈 (Hierarchy)", self)
        self.dock_scenarios.setObjectName("DockScenarios")
        self.dock_scenarios.setFeatures(
            QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable
        )
        self.dock_scenarios.setWidget(self.tab_scenario_manager)
        self.dock_scenarios.setMinimumWidth(280)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_scenarios)

        # ==========================================
        # Pane 2: Center (Unity-Style Always-Open Inspector)
        # ==========================================
        self.inspector = InspectorWidget(self)
        self.inspector.hide()
        self.inspector.sig_scenario_saved.connect(self._on_inspector_scenario_saved)
        self.inspector.sig_scenario_changed.connect(self._on_inspector_scenario_changed)
        self.inspector.sig_modules_manager_requested.connect(lambda: self.tab_scenario_manager.setCurrentIndex(1))
        self.inspector.sig_log.connect(self._append_log)

        # Dock 2: Condition & Branching Pane (Inspector: Conditions)
        self.dock_inspector = QDockWidget("👁️ 인식 조건 및 분기 (Conditions)", self)
        self.dock_inspector.setObjectName("DockInspector")
        self.dock_inspector.setFeatures(
            QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable
        )
        self.dock_inspector.setWidget(self.inspector.condition_panel)
        self.dock_inspector.setMinimumWidth(200)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_inspector)

        # Dock 2-B: Action Sequence Pane (Inspector: Actions)
        self.dock_actions = QDockWidget("✋ 액션 시퀀스 (Actions)", self)
        self.dock_actions.setObjectName("DockActions")
        self.dock_actions.setFeatures(
            QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable
        )
        self.dock_actions.setWidget(self.inspector.action_panel)
        self.dock_actions.setMinimumWidth(200)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock_actions)

        # ==========================================
        # Pane 3: Right (Real-time Log Window & Diagnostics)
        # ==========================================
        right_log_pane = ResponsiveLogPane()
        right_log_pane.setObjectName("card_frame")
        r_layout = QVBoxLayout(right_log_pane)
        r_layout.setContentsMargins(6, 6, 6, 6)
        r_layout.setSpacing(4)

        # Log Header - Row 1: Title & Main Console Controls
        log_header_top = QHBoxLayout()
        log_header_top.setContentsMargins(0, 0, 0, 0)
        log_header_top.setSpacing(6)

        lbl_log_title = QLabel("📋 실시간 실행 로그")
        lbl_log_title.setStyleSheet("font-weight: bold; font-size: 9pt;")
        lbl_log_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lbl_log_title.setMinimumWidth(0)
        log_header_top.addWidget(lbl_log_title, 1)

        self.chk_autoscroll = QCheckBox("자동 스크롤")
        self.chk_autoscroll.setChecked(True)
        self.chk_autoscroll.setToolTip("새 로그 출력 시 맨 아래로 자동 스크롤합니다.")
        self.chk_autoscroll.toggled.connect(lambda _: self._save_app_config())
        log_header_top.addWidget(self.chk_autoscroll)

        btn_clear_log = QPushButton("비우기")
        btn_clear_log.setFixedHeight(22)
        btn_clear_log.setToolTip("현재 표시된 실행 로그 화면을 모두 비웁니다.")
        btn_clear_log.clicked.connect(self._clear_logs)
        log_header_top.addWidget(btn_clear_log)
        r_layout.addLayout(log_header_top)

        # Log Header - Row 2: Robust Trace Mode & Trace Cleanup
        log_header_bottom = QHBoxLayout()
        log_header_bottom.setContentsMargins(0, 0, 0, 0)
        log_header_bottom.setSpacing(6)

        self.chk_robust_trace = QCheckBox("강력 로그추적")
        self.chk_robust_trace.setToolTip("각 로그 출력 시 화면 스크린샷을 자동 촬영하여 링크합니다 (최소 1초 간격, 초고속 저화질).")
        self.chk_robust_trace.toggled.connect(self._on_robust_trace_toggled)
        log_header_bottom.addWidget(self.chk_robust_trace)

        log_header_bottom.addStretch()

        self.btn_delete_trace = QPushButton("🗑️ 추적 폴더 삭제")
        self.btn_delete_trace.setFixedHeight(22)
        self.btn_delete_trace.setToolTip("강력 로그추적으로 생성된 모든 스크린샷 및 루프 폴더를 일괄 삭제합니다.")
        self.btn_delete_trace.clicked.connect(self._on_delete_trace_logs)
        log_header_bottom.addWidget(self.btn_delete_trace)
        self.update_trace_folder_size_display()
        r_layout.addLayout(log_header_bottom)

        # Text Browser Log (Takes full height, supports interactive collapsible anchors)
        self.txt_log = QTextBrowser()
        self.txt_log.setReadOnly(True)
        self.txt_log.setOpenLinks(False)
        self.txt_log.anchorClicked.connect(self._on_log_anchor_clicked)
        log_font = QFont("Consolas", 9)
        log_font.setStyleHint(QFont.Monospace)
        self.txt_log.setFont(log_font)
        self.txt_log.document().setMaximumBlockCount(1000)
        r_layout.addWidget(self.txt_log, 1)

        # Dock 3: Right Pane (Log)
        self.dock_log = QDockWidget("📋 실시간 실행 로그 (Console)", self)
        self.dock_log.setObjectName("DockLog")
        self.dock_log.setFeatures(
            QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable
        )
        self.dock_log.setWidget(right_log_pane)
        self.dock_log.setMinimumWidth(160)
        self.addDockWidget(Qt.RightDockWidgetArea, self.dock_log)

        # Panels toggle menu
        menu_panels = QMenu(self)
        self._menu_panels = menu_panels
        act_dock_scen = self.dock_scenarios.toggleViewAction()
        act_dock_scen.setText("📜 시나리오 목록 (Hierarchy)")
        menu_panels.addAction(act_dock_scen)

        act_dock_insp = self.dock_inspector.toggleViewAction()
        act_dock_insp.setText("👁️ 인식 조건 및 분기 (Conditions)")
        menu_panels.addAction(act_dock_insp)

        act_dock_act = self.dock_actions.toggleViewAction()
        act_dock_act.setText("✋ 액션 시퀀스 (Actions)")
        menu_panels.addAction(act_dock_act)

        act_dock_log = self.dock_log.toggleViewAction()
        act_dock_log.setText("📋 실시간 실행 로그 (Console)")
        menu_panels.addAction(act_dock_log)

        self.btn_panels_menu.setMenu(menu_panels)

        # Default Layout Selector Menu
        menu_default_layout = QMenu(self)
        self._menu_default_layout = menu_default_layout

        act_quick_default = menu_default_layout.addAction("⚡ 기본 레이아웃 즉시 복원 (기본 3열)")
        act_quick_default.triggered.connect(lambda: self._on_select_default_layout("기본 3열 (Default)"))
        menu_default_layout.addSeparator()

        builtins = [
            ("📐 기본 3열 (Default)", "기본 3열 (Default)"),
            ("📐 인식 조건 / 액션 나란히", "인식 조건 / 액션 나란히 (Side-by-Side)"),
            ("📐 와이드 (하단 콘솔)", "와이드 (하단 콘솔)"),
            ("📐 세로 분할 (Tall)", "세로 분할 (Tall)"),
            ("📐 2 by 3 (Unity 스타일)", "2 by 3 (Unity 스타일)"),
            ("📐 탭 묶음 (Tabbed)", "탭 묶음 (Tabbed)"),
            ("📐 인스펙터 전면", "인스펙터 전면 (Inspector Focus)")
        ]
        for label, l_name in builtins:
            act = menu_default_layout.addAction(label)
            act.triggered.connect(lambda _, n=l_name: self._on_select_default_layout(n))

        menu_default_layout.addSeparator()
        act_set_default = menu_default_layout.addAction("📌 현재 레이아웃을 기본값으로 지정")
        act_set_default.triggered.connect(self._set_current_as_default_layout)

        if hasattr(self, "btn_default_layout"):
            self.btn_default_layout.setMenu(menu_default_layout)

        # Compatibility placeholder for legacy splitter
        self.main_h_splitter = None

        # ====================================================
        # 3. Execution Controller Bar - Panel 1: 시나리오 재생 (Playback)
        #    전체 시작, 선택 시작, 일시 정지, 정지, 단일 스탭, 반복실행, 루프간격
        #    반응형 FlowLayout 적용: 패널 크기에 따라 버튼 자동 줄바꿈
        # ====================================================
        playback_frame = QFrame()
        playback_frame.setObjectName("card_frame")
        playback_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        p_layout = FlowLayout(playback_frame, margin=4, spacing=6)

        lbl_playback_title = QLabel("▶ 시나리오 재생:")
        lbl_playback_title.setStyleSheet("font-weight: bold; font-size: 9.5pt; margin-right: 2px;")
        p_layout.addWidget(lbl_playback_title)

        # 상단/하단배치 및 탈착 버튼 제거 (속성 호환성을 위해 None 유지)
        self.btn_toggle_playback_pos = None
        self.btn_float_playback = None

        self.btn_run = QPushButton("▶ 전체 시작 (F5)")
        self.btn_run.setObjectName("btn_run")
        self.btn_run.setToolTip("첫 번째 시나리오 노드부터 전체를 순차적으로 실행합니다. (단축키: F5)")
        self.btn_run.clicked.connect(self._on_start_all_execution)
        p_layout.addWidget(self.btn_run)

        self.btn_run_idle = QPushButton("🌙 전체 시작: 방치모드")
        self.btn_run_idle.setObjectName("btn_run_idle")
        self.btn_run_idle.setToolTip("첫 번째 시나리오 노드부터 전체를 실행하며, 번인 방지 및 화면보호기 차단을 자동으로 활성화합니다.")
        self.btn_run_idle.clicked.connect(self._on_start_afk_execution)
        p_layout.addWidget(self.btn_run_idle)

        self.btn_run_selected = QPushButton("▶ 선택 시작 (Shift+F5)")
        self.btn_run_selected.setObjectName("btn_run_selected")
        self.btn_run_selected.setToolTip("현재 목록에서 선택된 시나리오 노드부터 이어서 실행합니다. (단축키: Shift+F5)")
        self.btn_run_selected.clicked.connect(self._on_start_selected_execution)
        p_layout.addWidget(self.btn_run_selected)

        self.btn_pause = QPushButton("⏸ 일시정지 (Shift+F6)")
        self.btn_pause.setObjectName("btn_pause")
        self.btn_pause.setToolTip("실행 중인 시나리오를 일시정지하거나 재개합니다. (단축키: Shift+F6)")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self._on_pause_execution)
        p_layout.addWidget(self.btn_pause)

        self.btn_stop = QPushButton("⏹ 정지 (F6)")
        self.btn_stop.setObjectName("btn_stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._on_stop_execution)
        p_layout.addWidget(self.btn_stop)

        self.btn_step = QPushButton("⏭ 단일 스텝 (F7)")
        self.btn_step.setObjectName("btn_step")
        self.btn_step.setToolTip("선택한 시나리오 노드부터 1단계를 실행하고 다음 노드로 포인터를 이동한 뒤 일시정지합니다. (단축키: F7)")
        self.btn_step.clicked.connect(self._on_step_execution)
        p_layout.addWidget(self.btn_step)

        # 누르기 쉬운 버튼형 높이(min-height: 32px) 및 손가락(포인터) 커서 일괄 적용
        for btn in (self.btn_run, self.btn_run_idle, self.btn_run_selected, self.btn_pause, self.btn_stop, self.btn_step):
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(32)

        sep_p1 = QFrame()
        sep_p1.setFrameShape(QFrame.VLine)
        sep_p1.setFrameShadow(QFrame.Sunken)
        sep_p1.setFixedHeight(22)
        sep_p1.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        p_layout.addWidget(sep_p1)

        # 반복 실행 (Loops - [▲][▼] 가로 배치 버튼)
        lbl_loop_icon = QLabel("🔁 반복 실행:")
        lbl_loop_icon.setStyleSheet("font-weight: bold; font-size: 9pt;")
        p_layout.addWidget(lbl_loop_icon)

        self.spin_loops = CustomSpinBox(horizontal_buttons=True)
        self.spin_loops.setObjectName("spin_loops")
        self.spin_loops.setRange(0, 99999)
        self.spin_loops.setValue(self.project.loop_count)
        self.spin_loops.setSpecialValueText("무한 반복 (∞)")
        self.spin_loops.setMinimumWidth(140)
        self.spin_loops.setFixedHeight(28)
        self.spin_loops.setToolTip("시나리오 전체 반복 실행 횟수 (0: 무한 반복, 1 이상: 지정 횟수 반복)")
        self.spin_loops.valueChanged.connect(self._on_loop_count_changed)
        p_layout.addWidget(self.spin_loops)

        self.lbl_loop_progress = QLabel("(대기)")
        self.lbl_loop_progress.setStyleSheet("font-weight: bold; color: #64748b; font-size: 8.5pt;")
        self.lbl_loop_progress.setToolTip("현재 진행 중인 시나리오 루프 횟수")
        p_layout.addWidget(self.lbl_loop_progress)

        sep_p2 = QFrame()
        sep_p2.setFrameShape(QFrame.VLine)
        sep_p2.setFrameShadow(QFrame.Sunken)
        sep_p2.setFixedHeight(22)
        sep_p2.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        p_layout.addWidget(sep_p2)

        grp_max_runtime = QWidget()
        grp_max_rt_layout = QHBoxLayout(grp_max_runtime)
        grp_max_rt_layout.setContentsMargins(0, 0, 0, 0)
        grp_max_rt_layout.setSpacing(4)

        self.chk_max_runtime = QCheckBox("⏱️ 루프 시간 제한")
        self.chk_max_runtime.setObjectName("chk_max_runtime")
        self.chk_max_runtime.setChecked(False)
        self.chk_max_runtime.setCursor(Qt.PointingHandCursor)
        self.chk_max_runtime.setToolTip("시나리오 루프 1회 완주 시간이 설정된 시간을 초과하면 자동으로 안전하게 정지합니다. (매 루프 회차마다 시간 리셋, 예: 15분)")
        self.chk_max_runtime.toggled.connect(self._on_toggle_max_runtime)
        grp_max_rt_layout.addWidget(self.chk_max_runtime)

        self.spin_max_runtime_min = NoWheelSpinBox(horizontal_buttons=True)
        self.spin_max_runtime_min.setObjectName("spin_max_runtime_min")
        self.spin_max_runtime_min.setRange(1, 1440)
        self.spin_max_runtime_min.setValue(20)
        self.spin_max_runtime_min.setSuffix("분 제한")
        self.spin_max_runtime_min.setMinimumWidth(135)
        self.spin_max_runtime_min.setFixedHeight(28)
        self.spin_max_runtime_min.setToolTip("시나리오 루프 1회 완주 제한 시간 (1~1440분, 매 회차마다 시간 리셋, 기본값: 20분)")
        self.spin_max_runtime_min.valueChanged.connect(self._on_max_runtime_changed)
        grp_max_rt_layout.addWidget(self.spin_max_runtime_min)

        p_layout.addWidget(grp_max_runtime)

        sep_p3 = QFrame()
        sep_p3.setFrameShape(QFrame.VLine)
        sep_p3.setFrameShadow(QFrame.Sunken)
        sep_p3.setFixedHeight(22)
        sep_p3.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        p_layout.addWidget(sep_p3)

        # 루프 간격 옵션 제거 (속성 호환성을 위해 None 유지)
        self.spin_loop_delay = None

        self.lbl_run_status = QLabel("⚪ 대기중")
        self.lbl_run_status.setObjectName("lbl_run_status")
        self.lbl_run_status.setAlignment(Qt.AlignCenter)
        self.lbl_run_status.setToolTip("현재 시나리오 오토 실행 상태 (대기중 / 재생중 / 일시 정지중 / 단일스탭 실행중)")
        p_layout.addWidget(self.lbl_run_status)

        playback_frame.setContextMenuPolicy(Qt.CustomContextMenu)
        playback_frame.customContextMenuRequested.connect(self._on_playback_bar_context_menu)

        scroll_playback = QScrollArea()
        scroll_playback.setObjectName("scroll_playback")
        scroll_playback.setWidgetResizable(True)
        scroll_playback.setFrameShape(QFrame.NoFrame)
        scroll_playback.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll_playback.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll_playback.setWidget(playback_frame)
        self.scroll_playback = scroll_playback

        # Dock 4: Scenario Playback (시나리오 재생 컨트롤)
        self.dock_playback = QDockWidget("🎮 시나리오 재생 (Playback)", self)
        self.dock_playback.setObjectName("DockPlayback")
        self.dock_playback.setFeatures(
            QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable
        )
        self.dock_playback.setAllowedAreas(Qt.AllDockWidgetAreas)
        self.dock_playback.setStyleSheet("border: none; padding: 0px; margin: 0px;")
        self.dock_playback.setWidget(scroll_playback)
        self.dock_playback.topLevelChanged.connect(self._on_playback_top_level_changed)
        self.dock_playback.dockLocationChanged.connect(self._on_playback_dock_location_changed)

        # Compatibility methods for toolbars
        self.dock_playback.isMovable = lambda: bool(self.dock_playback.features() & QDockWidget.DockWidgetMovable)
        self.dock_playback.isFloatable = lambda: bool(self.dock_playback.features() & QDockWidget.DockWidgetFloatable)

        # Aliases for legacy compatibility
        self.playback_toolbar = self.dock_playback
        self.bottom_toolbar = self.dock_playback

        # Initial position (default: bottom or restored from config: "top", "bottom", or "float")
        self._playback_position = getattr(self, "_playback_position", "bottom")
        if self._playback_position == "top":
            self.addDockWidget(Qt.TopDockWidgetArea, self.dock_playback)
        elif self._playback_position == "float":
            self.addDockWidget(Qt.BottomDockWidgetArea, self.dock_playback)
            self.dock_playback.setFloating(True)
        else:
            self.addDockWidget(Qt.BottomDockWidgetArea, self.dock_playback)
        self._update_playback_position_btn_ui()

        # ====================================================
        # 4. Execution Controller Bar - Panel 2: 실행 옵션 및 도구 (Options & Tools)
        #    조작시각화, 전역플로팅정지, 백그라운드제어, 안티밴, 번인방지, 화면보호기 차단
        #    반응형 FlowLayout 적용: 패널 크기에 따라 버튼 자동 줄바꿈
        # ====================================================
        options_frame = QFrame()
        options_frame.setObjectName("card_frame")
        options_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        o_layout = FlowLayout(options_frame, margin=4, spacing=6)

        lbl_options_title = QLabel("⚙️ 실행 옵션:")
        lbl_options_title.setStyleSheet("font-weight: bold; font-size: 9pt; margin-right: 2px;")
        o_layout.addWidget(lbl_options_title)

        self.btn_toggle_options_pos = None
        self.btn_float_options = None

        self.chk_action_overlay = QCheckBox("🎯 조작 시각화")
        self.chk_action_overlay.setChecked(True)
        self.chk_action_overlay.setCursor(Qt.PointingHandCursor)
        self.chk_action_overlay.setToolTip("오토 실행 중 조작할 좌표나 범위를 앱 화면 위에 점선 박스/화살표로 시각화 표시합니다.")
        self.chk_action_overlay.toggled.connect(self._on_toggle_action_overlay)
        o_layout.addWidget(self.chk_action_overlay)

        self.chk_floating_stop = QCheckBox("🛑 전역 플로팅 정지")
        self.chk_floating_stop.setChecked(False)
        self.chk_floating_stop.setCursor(Qt.PointingHandCursor)
        self.chk_floating_stop.setToolTip("오토 실행 시 화면 최상위에 어디서나 마우스로 원클릭 정지 가능한 빨간색 플로팅 버튼을 자동 표시합니다.")
        self.chk_floating_stop.toggled.connect(self._on_toggle_floating_stop)
        o_layout.addWidget(self.chk_floating_stop)

        self.chk_background_mode = QCheckBox("👻 백그라운드 제어")
        self.chk_background_mode.setObjectName("chk_background_mode")
        self.chk_background_mode.setChecked(False)
        self.chk_background_mode.setCursor(Qt.PointingHandCursor)
        self.chk_background_mode.setToolTip(
            "물리 마우스 커서를 움직이지 않고(PostMessage) 타겟 창에 직접 비활성 입력을 전송하며,\n"
            "창이 다른 프로그램에 가려져 있어도 백그라운드에서 화면을 인식합니다.\n"
            "(실행 중에도 웹 서핑, 문서 작업 등 다른 마우스 조작 가능)"
        )
        self.chk_background_mode.toggled.connect(self._on_toggle_background_mode)
        o_layout.addWidget(self.chk_background_mode)

        sep_o1 = QFrame()
        sep_o1.setFrameShape(QFrame.VLine)
        sep_o1.setFrameShadow(QFrame.Sunken)
        sep_o1.setFixedHeight(22)
        sep_o1.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        o_layout.addWidget(sep_o1)

        self.btn_anti_ban = QPushButton("🛡️ 안티밴 설정...")
        self.btn_anti_ban.setObjectName("btn_anti_ban")
        self.btn_anti_ban.setCursor(Qt.PointingHandCursor)
        self.btn_anti_ban.setMinimumHeight(26)
        self.btn_anti_ban.setToolTip("타임 지연 및 좌표 오프셋 안티밴 설정을 엽니다.")
        self.btn_anti_ban.clicked.connect(self._on_open_anti_ban_dialog)
        o_layout.addWidget(self.btn_anti_ban)

        sep_o2 = QFrame()
        sep_o2.setFrameShape(QFrame.VLine)
        sep_o2.setFrameShadow(QFrame.Sunken)
        sep_o2.setFixedHeight(22)
        sep_o2.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        o_layout.addWidget(sep_o2)

        # Monitor Burn-in Prevention (전체 화면 전용 모드)
        self.chk_anti_burn = QCheckBox("🖥️ 번인 방지")
        self.chk_anti_burn.setChecked(False)
        self.chk_anti_burn.setCursor(Qt.PointingHandCursor)
        self.chk_anti_burn.setToolTip("지정한 n분 주기마다 화면을 서서히 블랙으로 전환하여 모니터 번인을 방지합니다. (조작 간섭 없음, 긴급탈출: F12)")
        self.chk_anti_burn.toggled.connect(self._on_toggle_anti_burn)
        o_layout.addWidget(self.chk_anti_burn)

        # 번인 방지 적용범위 스크롤박스 제거 (전체화면 모드 고정, 속성 호환성을 위해 None 유지)
        self.combo_anti_burn_mode = None
        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.set_mode(AntiBurnInOverlay.MODE_DESKTOP_FULLSCREEN)

        self.spin_anti_burn_min = NoWheelSpinBox(horizontal_buttons=True)
        self.spin_anti_burn_min.setObjectName("spin_anti_burn_min")
        self.spin_anti_burn_min.setRange(1, 120)
        self.spin_anti_burn_min.setValue(5)
        self.spin_anti_burn_min.setSuffix("분 주기")
        self.spin_anti_burn_min.setMinimumWidth(110)
        self.spin_anti_burn_min.setFixedHeight(28)
        self.spin_anti_burn_min.setToolTip("번인 방지 화면 전환 주기 (1~120분)")
        self.spin_anti_burn_min.valueChanged.connect(self._on_anti_burn_interval_changed)
        o_layout.addWidget(self.spin_anti_burn_min)

        self.spin_anti_burn_hold_min = NoWheelSpinBox(horizontal_buttons=True)
        self.spin_anti_burn_hold_min.setObjectName("spin_anti_burn_hold_min")
        self.spin_anti_burn_hold_min.setRange(1, 120)
        self.spin_anti_burn_hold_min.setValue(1)
        self.spin_anti_burn_hold_min.setSuffix("분 유지")
        self.spin_anti_burn_hold_min.setMinimumWidth(110)
        self.spin_anti_burn_hold_min.setFixedHeight(28)
        self.spin_anti_burn_hold_min.setToolTip("블랙 상태로 머무는 시간 (1~120분 단위)")
        self.spin_anti_burn_hold_min.valueChanged.connect(self._on_anti_burn_hold_changed)
        o_layout.addWidget(self.spin_anti_burn_hold_min)

        self.btn_test_anti_burn = QPushButton("🧪 테스트")
        self.btn_test_anti_burn.setObjectName("btn_test_anti_burn")
        self.btn_test_anti_burn.setCursor(Qt.PointingHandCursor)
        self.btn_test_anti_burn.setMinimumHeight(26)
        self.btn_test_anti_burn.setToolTip("선택한 번인 방지 모드의 화면 전환 효과를 즉시 1회 테스트합니다. (실행 중 클릭 시 중지, 긴급탈출: F12)")
        self.btn_test_anti_burn.clicked.connect(self._on_test_anti_burn)
        o_layout.addWidget(self.btn_test_anti_burn)

        if hasattr(self, "anti_burn_overlay") and self.anti_burn_overlay:
            self.anti_burn_overlay.sig_transition_started.connect(self._on_anti_burn_started)
            self.anti_burn_overlay.sig_transition_finished.connect(self._on_anti_burn_finished)

        sep_o3 = QFrame()
        sep_o3.setFrameShape(QFrame.VLine)
        sep_o3.setFrameShadow(QFrame.Sunken)
        sep_o3.setFixedHeight(22)
        sep_o3.setStyleSheet("color: #94a3b8; margin: 2px 4px;")
        o_layout.addWidget(sep_o3)

        self.btn_prevent_screensaver = QPushButton("☕ 화면보호기 차단: ON")
        self.btn_prevent_screensaver.setObjectName("btn_prevent_screensaver")
        self.btn_prevent_screensaver.setCheckable(True)
        self.btn_prevent_screensaver.setChecked(True)
        self.btn_prevent_screensaver.setCursor(Qt.PointingHandCursor)
        self.btn_prevent_screensaver.setMinimumHeight(26)
        self.btn_prevent_screensaver.setToolTip("시나리오 실행 중 Windows 화면보호기 및 디스플레이 절전을 자동 차단합니다. (조작 탈취 없음, 클릭하여 ON/OFF 전환)")
        self.btn_prevent_screensaver.toggled.connect(self._on_toggle_prevent_screensaver)
        o_layout.addWidget(self.btn_prevent_screensaver)
        self.chk_prevent_screensaver = self.btn_prevent_screensaver

        self.btn_auto_release_on_finish = QPushButton("💤 루프 종료 시 보호 해제: OFF")
        self.btn_auto_release_on_finish.setObjectName("btn_auto_release_on_finish")
        self.btn_auto_release_on_finish.setCheckable(True)
        self.btn_auto_release_on_finish.setChecked(False)
        self.btn_auto_release_on_finish.setCursor(Qt.PointingHandCursor)
        self.btn_auto_release_on_finish.setMinimumHeight(26)
        self.btn_auto_release_on_finish.setToolTip("시나리오 루프가 끝나면 번인 방지와 화면보호기 차단을 자동으로 해제(OFF)하여 Windows 절전 모드로 진입할 수 있도록 합니다.")
        self.btn_auto_release_on_finish.toggled.connect(self._on_toggle_auto_release_protection)
        o_layout.addWidget(self.btn_auto_release_on_finish)
        self.chk_auto_release_on_finish = self.btn_auto_release_on_finish

        options_frame.setContextMenuPolicy(Qt.CustomContextMenu)
        options_frame.customContextMenuRequested.connect(self._on_options_bar_context_menu)

        scroll_options = QScrollArea()
        scroll_options.setObjectName("scroll_options")
        scroll_options.setWidgetResizable(True)
        scroll_options.setFrameShape(QFrame.NoFrame)
        scroll_options.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll_options.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll_options.setWidget(options_frame)
        self.scroll_options = scroll_options

        # Dock 5: Execution Options (실행 옵션 및 도구)
        self.dock_options = QDockWidget("⚙️ 실행 옵션 및 도구 (Options & Tools)", self)
        self.dock_options.setObjectName("DockOptions")
        self.dock_options.setFeatures(
            QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable
        )
        self.dock_options.setAllowedAreas(Qt.AllDockWidgetAreas)
        self.dock_options.setStyleSheet("border: none; padding: 0px; margin: 0px;")
        self.dock_options.setWidget(scroll_options)
        self.dock_options.topLevelChanged.connect(self._on_options_top_level_changed)
        self.dock_options.dockLocationChanged.connect(self._on_options_dock_location_changed)

        # Compatibility methods for toolbars
        self.dock_options.isMovable = lambda: bool(self.dock_options.features() & QDockWidget.DockWidgetMovable)
        self.dock_options.isFloatable = lambda: bool(self.dock_options.features() & QDockWidget.DockWidgetFloatable)

        # Alias for legacy compatibility
        self.options_toolbar = self.dock_options

        # Initial options position (default: bottom or restored from config: "bottom", "top", "float")
        self._options_position = getattr(self, "_options_position", "bottom")
        if self._options_position == "top":
            self.addDockWidget(Qt.TopDockWidgetArea, self.dock_options)
        elif self._options_position == "float":
            self.addDockWidget(Qt.BottomDockWidgetArea, self.dock_options)
            self.dock_options.setFloating(True)
        else:
            self.addDockWidget(Qt.BottomDockWidgetArea, self.dock_options)

        # By default when both are at bottom or top, split them horizontally side-by-side
        if self._playback_position == "bottom" and self._options_position == "bottom":
            self.splitDockWidget(self.dock_playback, self.dock_options, Qt.Horizontal)
        elif self._playback_position == "top" and self._options_position == "top":
            self.splitDockWidget(self.dock_playback, self.dock_options, Qt.Horizontal)

        self._update_options_position_btn_ui()

        # Add toggle action and position menu to Panels menu
        if hasattr(self, "_menu_panels") and self._menu_panels:
            self._menu_panels.addSeparator()
            act_playback_view = self.playback_toolbar.toggleViewAction()
            act_playback_view.setText("🎮 시나리오 재생 컨트롤 (Playback)")
            self._menu_panels.addAction(act_playback_view)

            act_options_view = self.options_toolbar.toggleViewAction()
            act_options_view.setText("⚙️ 실행 옵션 및 도구 (Options & Tools)")
            self._menu_panels.addAction(act_options_view)

            menu_pos = self._menu_panels.addMenu("🎮 재생 컨트롤 위치")
            self.act_playback_top = QAction("⬆️ 상단 배치", self, checkable=True)
            self.act_playback_top.triggered.connect(lambda: self.set_playback_position("top"))
            self.act_playback_bottom = QAction("⬇️ 하단 배치", self, checkable=True)
            self.act_playback_bottom.triggered.connect(lambda: self.set_playback_position("bottom"))
            self.act_playback_float = QAction("🪟 창으로 분리 (탈착)", self, checkable=True)
            self.act_playback_float.triggered.connect(lambda: self.set_playback_position("float"))

            self.pos_action_group = QActionGroup(self)
            self.pos_action_group.addAction(self.act_playback_top)
            self.pos_action_group.addAction(self.act_playback_bottom)
            self.pos_action_group.addAction(self.act_playback_float)
            self.pos_action_group.setExclusive(True)

            menu_pos.addAction(self.act_playback_top)
            menu_pos.addAction(self.act_playback_bottom)
            menu_pos.addAction(self.act_playback_float)
            if self._playback_position == "top":
                self.act_playback_top.setChecked(True)
            elif self._playback_position == "float":
                self.act_playback_float.setChecked(True)
            else:
                self.act_playback_bottom.setChecked(True)

            menu_opt_pos = self._menu_panels.addMenu("⚙️ 실행 옵션 위치")
            self.act_options_top = QAction("⬆️ 상단 배치", self, checkable=True)
            self.act_options_top.triggered.connect(lambda: self.set_options_position("top"))
            self.act_options_bottom = QAction("⬇️ 하단 배치", self, checkable=True)
            self.act_options_bottom.triggered.connect(lambda: self.set_options_position("bottom"))
            self.act_options_float = QAction("🪟 창으로 분리 (탈착)", self, checkable=True)
            self.act_options_float.triggered.connect(lambda: self.set_options_position("float"))

            self.opt_pos_action_group = QActionGroup(self)
            self.opt_pos_action_group.addAction(self.act_options_top)
            self.opt_pos_action_group.addAction(self.act_options_bottom)
            self.opt_pos_action_group.addAction(self.act_options_float)
            self.opt_pos_action_group.setExclusive(True)

            menu_opt_pos.addAction(self.act_options_top)
            menu_opt_pos.addAction(self.act_options_bottom)
            menu_opt_pos.addAction(self.act_options_float)
            if self._options_position == "top":
                self.act_options_top.setChecked(True)
            elif self._options_position == "float":
                self.act_options_float.setChecked(True)
            else:
                self.act_options_bottom.setChecked(True)

        # Status Bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage(f"준비 완료 - FGOA v{__version__} 화면 인식 스마트 오토 툴")


        self._update_playback_status("idle")

        # Shortcuts
        self.sc_reload = QShortcut(QKeySequence("Ctrl+R"), self)
        self.sc_reload.activated.connect(self._reload_application)

        self.sc_f8 = QShortcut(QKeySequence("F8"), self)
        self.sc_f8.activated.connect(self._reload_application)

        # Single Step Shortcuts (F7 / F10)
        self.sc_f7 = QShortcut(QKeySequence("F7"), self)
        self.sc_f7.activated.connect(self._on_step_execution)

        self.sc_f10 = QShortcut(QKeySequence("F10"), self)
        self.sc_f10.activated.connect(self._on_step_execution)

        # Action sequence visualizer overlay window
        self.action_overlay = ActionOverlayWindow(target_hwnd=self.target_hwnd, parent=self)

        self.sc_preset_load = QShortcut(QKeySequence("Ctrl+L"), self)
        self.sc_preset_load.activated.connect(self._on_open_preset_manager)

        self.sc_preset_save = QShortcut(QKeySequence("Ctrl+Shift+S"), self)
        self.sc_preset_save.activated.connect(self._on_save_preset)

        self.sc_proj_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self.sc_proj_save.activated.connect(self._on_save_project)
        self.sc_proj_open = QShortcut(QKeySequence("Ctrl+O"), self)
        self.sc_proj_open.activated.connect(self._on_open_project)
        self.sc_proj_save_as = QShortcut(QKeySequence("Ctrl+Shift+S"), self)
        self.sc_proj_save_as.activated.connect(self._on_save_project_as)

        self.sc_proj_new = QShortcut(QKeySequence("Ctrl+N"), self)
        self.sc_proj_new.activated.connect(self._on_new_scenario_project)

        # Global Undo / Redo Shortcuts
        self.sc_undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        self.sc_undo.activated.connect(self._on_global_undo)

        self.sc_redo_y = QShortcut(QKeySequence("Ctrl+Y"), self)
        self.sc_redo_y.activated.connect(self._on_global_redo)

        self.sc_redo_shift_z = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        self.sc_redo_shift_z.activated.connect(self._on_global_redo)

        # Apply cached layout lock state now that all dock widgets are fully initialized
        if hasattr(self, "_cached_config") and self._cached_config:
            layout_locked = bool(self._cached_config.get("layout_locked", False))
            if layout_locked:
                self.set_layout_locked(True, save=False)

    # Code Watcher & Theme methods have been extracted to MainWindowLayoutThemeMixin (ui/main_window_parts/layout_theme_manager.py)

    # Scenario Table, Selection & Hierarchy methods have been extracted to MainWindowTableMixin (ui/main_window_parts/table_controller.py)

    # Target Window & Canvas Management methods have been extracted to MainWindowTargetMixin (ui/main_window_parts/target_manager.py)

    # Scenario Playback & Runner Control methods have been extracted to MainWindowPlaybackMixin (ui/main_window_parts/playback_controller.py)

    # Logging & Trace Manager methods have been extracted to MainWindowLogMixin (ui/main_window_parts/log_manager.py)

    def _on_loop_count_changed(self, val: int):
        self.project.loop_count = val

    def _on_loop_delay_changed(self, val: float):
        self.project.loop_delay_seconds = val

    def _on_anti_ban_toggled(self, checked: bool):
        self.project.anti_ban_enabled = checked
        if hasattr(self, "spin_anti_ban_offset"):
            self.spin_anti_ban_offset.setEnabled(checked)
        cur_offset = float(getattr(self.project, "anti_ban_offset_seconds", getattr(self.project, "anti_ban_max_delay", 1.0)))
        state_str = f"활성화 (시나리오 전체 일괄 적용, 오프셋: +{cur_offset:.2f}초, 좌표 무작위 분산)" if checked else "비활성화"
        self._append_log("INFO", f"🛡️ 안티밴 모드가 시나리오 재생에 {state_str}되었습니다.")

    def _on_anti_ban_offset_changed(self, val: float):
        self.project.anti_ban_offset_seconds = val
        self.project.anti_ban_max_delay = val

    def _on_coord_weak_changed(self, val: int):
        self.project.anti_ban_coord_weak = val

    def _on_coord_strong_changed(self, val: int):
        self.project.anti_ban_coord_strong = val

    # ==========================================
    # Project Management (New / Save / Open)
    # ==========================================
    def _on_new_scenario_project(self):
        """시나리오가 하나도 없는 완전히 빈 새 시나리오 프로젝트 생성 (Ctrl+N)"""
        if self.project and self.project.scenarios:
            reply = QMessageBox.question(
                self,
                "새 시나리오 프로젝트",
                "현재 프로젝트를 닫고 완전히 비어 있는 새 시나리오 프로젝트를 생성하시겠습니까?\n(저장하지 않은 변경사항은 사라집니다)",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                return

        self.project = Project(name="새 시나리오", scenarios=[])
        self.current_project_path = None
        if hasattr(self, "_scenario_undo_stack"):
            self._scenario_undo_stack.clear()
        if hasattr(self, "_scenario_redo_stack"):
            self._scenario_redo_stack.clear()

        self._update_window_title()
        if hasattr(self, "spin_loops") and self.spin_loops:
            self.spin_loops.setValue(self.project.loop_count)
        if hasattr(self, "spin_loop_delay") and self.spin_loop_delay:
            self.spin_loop_delay.setValue(self.project.loop_delay_seconds)
        if hasattr(self, "chk_anti_ban"):
            self.chk_anti_ban.setChecked(self.project.anti_ban_enabled)

        self._refresh_scenario_table()
        if hasattr(self, "modules_widget") and self.modules_widget:
            self.modules_widget.set_project(self.project, self.target_hwnd)
        if hasattr(self, "inspector") and self.inspector:
            self.inspector.set_project(self.project)
            self.inspector.set_scenario(None)

        self.status_bar.showMessage("📄 빈 새 시나리오 프로젝트가 생성되었습니다. (시나리오 0개)", 3000)
        self._append_log("INFO", "📄 완전히 비어 있는 새 시나리오 프로젝트를 생성했습니다.")

    def _on_save_project(self):
        """불러들인 파일에 바로 저장하고, 경로가 없으면 다른 이름으로 저장 수행"""
        if self.current_project_path:
            try:
                with open(self.current_project_path, "w", encoding="utf-8") as f:
                    json.dump(self.project.to_dict(), f, indent=2, ensure_ascii=False)
                self._update_window_title()
                self._save_app_config()
                self.status_bar.showMessage(f"💾 프로젝트 저장 완료: {self.current_project_path}", 4000)
            except Exception as e:
                QMessageBox.critical(self, "저장 오류", f"프로젝트를 저장할 수 없습니다:\n{e}")
        else:
            self._on_save_project_as()

    def _on_save_project_as(self):
        """새로운 파일 경로를 선택하여 프로젝트 다른 이름으로 저장"""
        path, _ = QFileDialog.getSaveFileName(
            self, "프로젝트 다른 이름으로 저장", self.current_project_path or "fgoa_project.json", "FGOA Project (*.json)"
        )
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(self.project.to_dict(), f, indent=2, ensure_ascii=False)
                self.current_project_path = path
                self._update_window_title()
                self._save_app_config()
                self.status_bar.showMessage(f"💾 프로젝트 다른 이름으로 저장 완료: {path}", 4000)
            except Exception as e:
                QMessageBox.critical(self, "저장 오류", f"프로젝트를 저장할 수 없습니다:\n{e}")

    def _on_open_anti_ban_dialog(self):
        dlg = AntiBanDialog(self.project, parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._mark_dirty()
            state_str = "활성화" if self.project.anti_ban_enabled else "비활성화"
            cur_off = float(getattr(self.project, "anti_ban_offset_seconds", getattr(self.project, "anti_ban_max_delay", 1.0)))
            w_px = getattr(self.project, "anti_ban_coord_weak", 5)
            s_px = getattr(self.project, "anti_ban_coord_strong", 15)
            self._append_log("INFO", f"🛡️ 안티밴 설정 변경: 타임 {state_str}(+{cur_off}초), 좌표 약 ±{w_px}px / 강 ±{s_px}px")
            self.status_bar.showMessage("안티밴 설정이 적용되었습니다.", 3000)

    def _load_project_file(self, path: str, silent: bool = False) -> bool:
        """Loads a project from JSON file path, updates UI components and saves config."""
        if not path or not os.path.isfile(path):
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.project = Project.from_dict(data)
            self.current_project_path = path
            self._update_window_title()
            if hasattr(self, "spin_loops") and self.spin_loops:
                self.spin_loops.setValue(self.project.loop_count)
            if hasattr(self, "spin_loop_delay") and self.spin_loop_delay:
                self.spin_loop_delay.setValue(self.project.loop_delay_seconds)
            if hasattr(self, "chk_anti_ban"):
                self.chk_anti_ban.setChecked(self.project.anti_ban_enabled)
            cur_off = float(getattr(self.project, "anti_ban_offset_seconds", getattr(self.project, "anti_ban_max_delay", 1.0)))
            if hasattr(self, "spin_anti_ban_offset"):
                self.spin_anti_ban_offset.setValue(cur_off)
                self.spin_anti_ban_offset.setEnabled(self.project.anti_ban_enabled)
            if hasattr(self, "spin_coord_weak"):
                self.spin_coord_weak.setValue(getattr(self.project, "anti_ban_coord_weak", 5))
            if hasattr(self, "spin_coord_strong"):
                self.spin_coord_strong.setValue(getattr(self.project, "anti_ban_coord_strong", 15))
            self._refresh_scenario_table()
            if hasattr(self, "modules_widget") and self.modules_widget:
                self.modules_widget.set_project(self.project, self.target_hwnd)
            if hasattr(self, "inspector") and self.inspector:
                self.inspector.set_project(self.project)
            if self.project.scenarios and hasattr(self, "tbl_scenarios"):
                self.tbl_scenarios.selectRow(0)
            self._update_authoring_resolution_display()
            if hasattr(self, "status_bar"):
                self.status_bar.showMessage(f"프로젝트 불러오기 완료: {path}", 4000)
            self._save_app_config()
            self._auto_track_target_window()
            return True
        except Exception as e:
            if not silent:
                QMessageBox.critical(self, "열기 오류", f"프로젝트를 불러올 수 없습니다:\n{e}")
            return False

    def _on_open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "프로젝트 열기", "", "FGOA Project (*.json)"
        )
        if path:
            self._load_project_file(path, silent=False)

    # ==========================================
    # Hotkeys
    # ==========================================
    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F5:
            if event.modifiers() & Qt.ShiftModifier:
                # Shift+F5: 선택부터 시작 (정지 중이거나 일시정지 중일 때 선택된 노드부터 시작/재개)
                if not self.runner or not self.runner.isRunning() or self.runner._is_paused:
                    self._on_start_selected_execution()
                else:
                    self._on_pause_execution()
            else:
                if not self.runner or not self.runner.isRunning():
                    self._on_start_all_execution()
                else:
                    self._on_pause_execution()
            event.accept()
        elif event.key() == Qt.Key_F6:
            if event.modifiers() & Qt.ShiftModifier:
                if self.runner and self.runner.isRunning():
                    self._on_pause_execution()
            else:
                self._on_stop_execution()
            event.accept()
        elif event.key() == Qt.Key_F7:
            self._on_step_execution()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _update_lock_scenario_order_btn_ui(self, locked: bool):
        """Updates the appearance and tooltip of the scenario order lock button."""
        if hasattr(self, "btn_lock_scenario_order") and self.btn_lock_scenario_order:
            if locked:
                self.btn_lock_scenario_order.setText("🔒 잠금")
                self.btn_lock_scenario_order.setToolTip(
                    "시나리오 목록 순서 변경이 잠겨 있습니다. 드래그 앤 드롭으로 순서를 변경할 수 없습니다. (클릭하여 해제)"
                )
            else:
                self.btn_lock_scenario_order.setText("🔓 잠금")
                self.btn_lock_scenario_order.setToolTip(
                    "시나리오 목록 순서 변경 잠금이 해제되어 있습니다. 드래그 앤 드롭으로 순서를 변경할 수 있습니다. (클릭하여 잠금)"
                )

    def _on_toggle_lock_scenario_order(self, checked: bool):
        """Handler for scenario reorder lock toggle button."""
        self._update_lock_scenario_order_btn_ui(checked)
        if hasattr(self, "tbl_scenarios") and self.tbl_scenarios:
            self.tbl_scenarios.set_reorder_locked(checked)

        status_str = "잠금(ON)" if checked else "해제(OFF)"
        if hasattr(self, "status_bar") and self.status_bar:
            self.status_bar.showMessage(f"시나리오 순서 변경 {status_str}", 2000)
        if hasattr(self, "_save_app_config"):
            self._save_app_config()

    def _update_lock_layout_btn_ui(self, locked: bool):
        """Updates the appearance and tooltip of the layout lock button."""
        if hasattr(self, "btn_lock_layout") and self.btn_lock_layout:
            if locked:
                self.btn_lock_layout.setText("🔒 잠금")
                self.btn_lock_layout.setToolTip(
                    "현재 패널 레이아웃이 잠겨 있습니다. 패널을 이동하거나 탈착할 수 없습니다. (클릭하여 잠금 해제)"
                )
            else:
                self.btn_lock_layout.setText("🔓 잠금")
                self.btn_lock_layout.setToolTip(
                    "패널 레이아웃 이동 및 탈착이 허용되어 있습니다. (클릭하여 잠금)"
                )

    def _on_toggle_lock_layout(self, checked: bool):
        """Handler for layout lock toggle button."""
        self.set_layout_locked(checked, save=True)

    def set_layout_locked(self, locked: bool, save: bool = True):
        """Applies or releases dock widget movement/floating lock."""
        self._layout_locked = locked
        self._update_lock_layout_btn_ui(locked)

        features = QDockWidget.NoDockWidgetFeatures if locked else (
            QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable
        )
        features_no_float = QDockWidget.NoDockWidgetFeatures if locked else (
            QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable
        )
        allowed_areas = Qt.NoDockWidgetArea if locked else Qt.AllDockWidgetAreas

        all_docks = [
            getattr(self, "dock_scenarios", None),
            getattr(self, "dock_inspector", None),
            getattr(self, "dock_actions", None),
            getattr(self, "dock_log", None),
        ]
        for dock in all_docks:
            if dock:
                dock.setFeatures(features)
                dock.setAllowedAreas(allowed_areas)
                if not getattr(dock, "_lock_event_filter_installed", False):
                    dock.installEventFilter(self)
                    dock._lock_event_filter_installed = True

        for dock in [getattr(self, "dock_playback", None), getattr(self, "dock_options", None)]:
            if dock:
                dock.setFeatures(features_no_float)
                dock.setAllowedAreas(allowed_areas)
                if not getattr(dock, "_lock_event_filter_installed", False):
                    dock.installEventFilter(self)
                    dock._lock_event_filter_installed = True

        # Disable tabbar moving for tabified docks
        from PyQt5.QtWidgets import QTabBar
        for tb in self.findChildren(QTabBar):
            tb.setMovable(not locked)

        # Update QMainWindow dock options (disable grouped dragging when locked)
        dock_opts = QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks | QMainWindow.AnimatedDocks
        if not locked:
            dock_opts |= QMainWindow.GroupedDragging
        self.setDockOptions(dock_opts)

        # Also disable internal float/move buttons while locked
        if hasattr(self, "btn_float_playback") and self.btn_float_playback:
            self.btn_float_playback.setEnabled(not locked)
        if hasattr(self, "btn_toggle_playback_pos") and self.btn_toggle_playback_pos:
            self.btn_toggle_playback_pos.setEnabled(not locked)
        if hasattr(self, "btn_float_options") and self.btn_float_options:
            self.btn_float_options.setEnabled(not locked)
        if hasattr(self, "btn_toggle_options_pos") and self.btn_toggle_options_pos:
            self.btn_toggle_options_pos.setEnabled(not locked)

        status_str = "잠금(ON)" if locked else "해제(OFF)"
        if hasattr(self, "status_bar") and self.status_bar:
            self.status_bar.showMessage(f"🔒 패널 레이아웃이 {status_str}되었습니다.", 3000)

        if save and hasattr(self, "_save_app_config"):
            self._save_app_config()

    def eventFilter(self, obj, event):
        """Intercepts mouse drag and double-click events on dock titlebars when layout is locked."""
        if getattr(self, "_layout_locked", False) and isinstance(obj, QDockWidget):
            if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.MouseMove):
                w = obj.widget()
                # If interaction is outside inner widget (i.e. on title bar or frame), completely block it
                if w is None or event.pos().y() < w.y() or not w.geometry().contains(event.pos()):
                    return True
        return super().eventFilter(obj, event)

    def _update_prevent_screensaver_btn_ui(self, enabled: bool):
        """Updates text and tooltip of the prevent screensaver button according to state."""
        if hasattr(self, "btn_prevent_screensaver") and self.btn_prevent_screensaver:
            if enabled:
                self.btn_prevent_screensaver.setText("☕ 화면보호기 차단: ON")
                self.btn_prevent_screensaver.setToolTip(
                    "시나리오 실행 중 Windows 화면보호기 및 디스플레이 절전을 자동 차단합니다. (클릭하여 OFF 전환)"
                )
            else:
                self.btn_prevent_screensaver.setText("☕ 화면보호기 차단: OFF")
                self.btn_prevent_screensaver.setToolTip(
                    "화면보호기 차단이 비활성화되었습니다. (클릭하여 ON 전환)"
                )

    def _on_toggle_prevent_screensaver(self, checked: bool):
        """Handler for screensaver prevention toggle button."""
        self._update_prevent_screensaver_btn_ui(checked)
        if hasattr(self, "runner") and self.runner and self.runner.isRunning():
            self.runner.set_prevent_screensaver_enabled(checked)
        elif not checked:
            PowerManager.allow_screensaver()

        status_str = "활성화(ON)" if checked else "비활성화(OFF)"
        self._append_log("INFO", f"☕ [화면보호기 차단] 화면보호기 차단 기능이 {status_str}되었습니다.")
        self._save_app_config()

    def _update_auto_release_protection_btn_ui(self, enabled: bool):
        """Updates text and tooltip of auto-release protection button according to state."""
        if hasattr(self, "btn_auto_release_on_finish") and self.btn_auto_release_on_finish:
            if enabled:
                self.btn_auto_release_on_finish.setText("💤 루프 종료 시 보호 해제: ON")
                self.btn_auto_release_on_finish.setToolTip(
                    "시나리오 루프가 끝나면 번인 방지와 화면보호기 차단을 자동으로 해제(OFF)하여 Windows 절전 모드로 진입할 수 있도록 합니다. (클릭하여 OFF 전환)"
                )
            else:
                self.btn_auto_release_on_finish.setText("💤 루프 종료 시 보호 해제: OFF")
                self.btn_auto_release_on_finish.setToolTip(
                    "루프 종료 시 자동 보호 해제가 비활성화되었습니다. (클릭하여 ON 전환)"
                )

    def _on_toggle_auto_release_protection(self, checked: bool):
        """Handler for auto-release protection toggle button."""
        self._update_auto_release_protection_btn_ui(checked)
        status_str = "활성화(ON)" if checked else "비활성화(OFF)"
        self._append_log("INFO", f"💤 [보호 자동 해제] 루프 종료 시 번인방지 및 화면보호기 차단 자동 해제 기능이 {status_str}되었습니다.")
        self._save_app_config()

    def nativeEvent(self, eventType, message):
        """
        Intercepts native Windows messages.
        If SC_SCREENSAVE or SC_MONITORPOWER is signaled while execution is running,
        blocks it to prevent screensaver / display power down from disrupting color recognition.
        """
        if eventType == b"windows_generic_MSG":
            try:
                # If screensaver prevention is disabled via button, do not block
                if hasattr(self, "btn_prevent_screensaver") and not self.btn_prevent_screensaver.isChecked():
                    return super().nativeEvent(eventType, message)
                msg = wintypes.MSG.from_address(int(message))
                if PowerManager.should_block_syscommand(msg.message, msg.wParam):
                    return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def toolBarArea(self, toolbar):
        """Compatibility helper mapping QDockWidget to toolBarArea for legacy callers."""
        if isinstance(toolbar, QDockWidget):
            dock_area = self.dockWidgetArea(toolbar)
            mapping = {
                Qt.TopDockWidgetArea: Qt.TopToolBarArea,
                Qt.BottomDockWidgetArea: Qt.BottomToolBarArea,
                Qt.LeftDockWidgetArea: Qt.LeftToolBarArea,
                Qt.RightDockWidgetArea: Qt.RightToolBarArea,
            }
            return mapping.get(dock_area, Qt.NoToolBarArea)
        return super().toolBarArea(toolbar)

    def toolBarBreak(self, toolbar):
        """Compatibility helper for QDockWidget callers."""
        if isinstance(toolbar, QDockWidget):
            return True
        return super().toolBarBreak(toolbar)

    # ----------------------------------------------------
    # Playback Dock Position & Detach/Dock Handlers (상단 / 하단 / 탈착 배치)
    # ----------------------------------------------------
    def set_playback_position(self, position: str = "bottom", save: bool = True):
        """Sets the playback controller dock widget position to 'top', 'bottom', or 'float' (detached)."""
        if position not in ("top", "bottom", "float"):
            position = "bottom"
        self._playback_position = position

        target_dock = getattr(self, "dock_playback", getattr(self, "playback_toolbar", None))
        if not target_dock:
            return

        target_dock.blockSignals(True)
        if position == "top":
            target_dock.setFloating(False)
            self.addDockWidget(Qt.TopDockWidgetArea, target_dock)
            target_dock.show()
        elif position == "bottom":
            target_dock.setFloating(False)
            self.addDockWidget(Qt.BottomDockWidgetArea, target_dock)
            target_dock.show()
        elif position == "float":
            target_dock.setFloating(True)
            target_dock.show()
            target_dock.raise_()
            target_dock.activateWindow()
        target_dock.blockSignals(False)

        self._update_playback_position_btn_ui()

        if hasattr(self, "act_playback_top") and hasattr(self, "act_playback_bottom"):
            self.act_playback_top.blockSignals(True)
            self.act_playback_bottom.blockSignals(True)
            if hasattr(self, "act_playback_float"):
                self.act_playback_float.blockSignals(True)
            self.act_playback_top.setChecked(position == "top")
            self.act_playback_bottom.setChecked(position == "bottom")
            if hasattr(self, "act_playback_float"):
                self.act_playback_float.setChecked(position == "float")
                self.act_playback_float.blockSignals(False)
            self.act_playback_top.blockSignals(False)
            self.act_playback_bottom.blockSignals(False)

        if save and hasattr(self, "_save_app_config"):
            self._save_app_config()

        pos_kr = "상단" if position == "top" else ("하단" if position == "bottom" else "플로팅 창(탈착)")
        if hasattr(self, "status_bar") and self.status_bar:
            self.status_bar.showMessage(f"🎮 플레이백 패널이 {pos_kr}에 배치되었습니다.", 3000)

    def _toggle_playback_position(self):
        """Toggles playback controller dock widget position between top and bottom."""
        target_dock = getattr(self, "dock_playback", getattr(self, "playback_toolbar", None))
        is_float = target_dock.isFloating() if target_dock else False
        if getattr(self, "_playback_position", "bottom") == "float" or is_float:
            self.set_playback_position("bottom", save=True)
        else:
            new_pos = "top" if getattr(self, "_playback_position", "bottom") == "bottom" else "bottom"
            self.set_playback_position(new_pos, save=True)

    def _toggle_playback_float(self):
        """Toggles playback controller dock widget between floating (detached) and docked."""
        target_dock = getattr(self, "dock_playback", getattr(self, "playback_toolbar", None))
        is_float = target_dock.isFloating() if target_dock else False
        if getattr(self, "_playback_position", "bottom") == "float" or is_float:
            self.set_playback_position("bottom", save=True)
        else:
            self.set_playback_position("float", save=True)

    def _on_playback_top_level_changed(self, is_floating: bool):
        """Called when Qt detaches or attaches playback dock widget via mouse drag or double click."""
        target_dock = getattr(self, "dock_playback", getattr(self, "playback_toolbar", None))
        if is_floating:
            self._playback_position = "float"
            if hasattr(self, "status_bar") and self.status_bar:
                self.status_bar.showMessage("🎮 플레이백 패널이 독립 플로팅 창으로 탈착(분리)되었습니다.", 3000)
        else:
            if target_dock:
                area = self.dockWidgetArea(target_dock)
                self._playback_position = "top" if area == Qt.TopDockWidgetArea else "bottom"
            pos_kr = "상단" if self._playback_position == "top" else "하단"
            if hasattr(self, "status_bar") and self.status_bar:
                self.status_bar.showMessage(f"🎮 플레이백 패널이 {pos_kr}에 도킹되었습니다.", 3000)
        self._update_playback_position_btn_ui()
        if hasattr(self, "_save_app_config"):
            self._save_app_config()

    def _on_playback_dock_location_changed(self, area: Qt.DockWidgetArea):
        """Called when user drags and docks playback panel to a new dock area."""
        self._playback_position = "top" if area == Qt.TopDockWidgetArea else "bottom"
        self._update_playback_position_btn_ui()
        if hasattr(self, "_config_save_timer") and self._config_save_timer:
            self._config_save_timer.start()

    def _update_playback_position_btn_ui(self):
        """Updates text and tooltip of the position toggle and float buttons according to current position."""
        target_dock = getattr(self, "dock_playback", getattr(self, "playback_toolbar", None))
        curr = getattr(self, "_playback_position", "bottom")
        is_float = (curr == "float") or (target_dock and target_dock.isFloating())

        if hasattr(self, "btn_float_playback") and self.btn_float_playback:
            if is_float:
                self.btn_float_playback.setText("📌 창에 도킹")
                self.btn_float_playback.setToolTip("플로팅된 플레이백 패널을 메인 창 하단으로 다시 도킹합니다.")
            else:
                self.btn_float_playback.setText("🪟 탈착")
                self.btn_float_playback.setToolTip("플레이백 컨트롤 패널을 메인 창에서 분리하여 독립 플로팅 창으로 띄웁니다 (탈착).")

        if hasattr(self, "btn_toggle_playback_pos") and self.btn_toggle_playback_pos:
            if is_float:
                self.btn_toggle_playback_pos.setText("⬇️ 하단 배치")
                self.btn_toggle_playback_pos.setToolTip("플레이백 컨트롤 패널을 메인 창 하단으로 도킹합니다.")
            elif curr == "top":
                self.btn_toggle_playback_pos.setText("⬇️ 하단 배치")
                self.btn_toggle_playback_pos.setToolTip("플레이백 컨트롤 패널을 메인 창의 하단으로 이동합니다.")
            else:
                self.btn_toggle_playback_pos.setText("⬆️ 상단 배치")
                self.btn_toggle_playback_pos.setToolTip("플레이백 컨트롤 패널을 메인 창의 상단으로 이동합니다.")

    def _on_playback_bar_context_menu(self, pos):
        """Context menu for the playback bar to easily switch position, float/detach, or hide."""
        menu = QMenu(self)
        target_dock = getattr(self, "dock_playback", getattr(self, "playback_toolbar", None))
        curr = getattr(self, "_playback_position", "bottom")
        is_float = (curr == "float") or (target_dock and target_dock.isFloating())

        act_float = menu.addAction("🪟 창으로 분리 (탈착)")
        act_float.setCheckable(True)
        act_float.setChecked(is_float)
        act_float.triggered.connect(lambda: self.set_playback_position("float"))

        menu.addSeparator()

        act_top = menu.addAction("⬆️ 상단에 배치 (도킹)")
        act_top.setCheckable(True)
        act_top.setChecked(not is_float and curr == "top")
        act_top.triggered.connect(lambda: self.set_playback_position("top"))

        act_bottom = menu.addAction("⬇️ 하단에 배치 (도킹)")
        act_bottom.setCheckable(True)
        act_bottom.setChecked(not is_float and curr == "bottom")
        act_bottom.triggered.connect(lambda: self.set_playback_position("bottom"))

        menu.addSeparator()
        act_hide = menu.addAction("✖ 플레이백 패널 숨기기")
        if target_dock:
            act_hide.triggered.connect(target_dock.hide)

        target_widget = self.scroll_playback if hasattr(self, "scroll_playback") else target_dock
        if target_widget:
            menu.exec_(target_widget.mapToGlobal(pos))

    # ----------------------------------------------------
    # Options Dock Position & Detach/Dock Handlers (실행 옵션 패널 탈착 및 도킹)
    # ----------------------------------------------------
    def set_options_position(self, position: str = "bottom", save: bool = True):
        """Sets the execution options dock widget position to 'top', 'bottom', or 'float' (detached)."""
        if position not in ("top", "bottom", "float"):
            position = "bottom"
        self._options_position = position

        target_dock = getattr(self, "dock_options", getattr(self, "options_toolbar", None))
        if not target_dock:
            return

        target_dock.blockSignals(True)
        if position == "top":
            target_dock.setFloating(False)
            self.addDockWidget(Qt.TopDockWidgetArea, target_dock)
            target_dock.show()
        elif position == "bottom":
            target_dock.setFloating(False)
            self.addDockWidget(Qt.BottomDockWidgetArea, target_dock)
            target_dock.show()
        elif position == "float":
            target_dock.setFloating(True)
            target_dock.show()
            target_dock.raise_()
            target_dock.activateWindow()
        target_dock.blockSignals(False)

        self._update_options_position_btn_ui()

        if hasattr(self, "act_options_top") and hasattr(self, "act_options_bottom"):
            self.act_options_top.blockSignals(True)
            self.act_options_bottom.blockSignals(True)
            if hasattr(self, "act_options_float"):
                self.act_options_float.blockSignals(True)
            self.act_options_top.setChecked(position == "top")
            self.act_options_bottom.setChecked(position == "bottom")
            if hasattr(self, "act_options_float"):
                self.act_options_float.setChecked(position == "float")
                self.act_options_float.blockSignals(False)
            self.act_options_top.blockSignals(False)
            self.act_options_bottom.blockSignals(False)

        if save and hasattr(self, "_save_app_config"):
            self._save_app_config()

        pos_kr = "상단" if position == "top" else ("하단" if position == "bottom" else "플로팅 창(탈착)")
        if hasattr(self, "status_bar") and self.status_bar:
            self.status_bar.showMessage(f"⚙️ 실행 옵션 패널이 {pos_kr}에 배치되었습니다.", 3000)

    def _toggle_options_float(self):
        """Toggles execution options dock widget between floating (detached) and docked."""
        target_dock = getattr(self, "dock_options", getattr(self, "options_toolbar", None))
        is_float = target_dock.isFloating() if target_dock else False
        if getattr(self, "_options_position", "bottom") == "float" or is_float:
            self.set_options_position("bottom", save=True)
        else:
            self.set_options_position("float", save=True)

    def _on_options_top_level_changed(self, is_floating: bool):
        """Called when Qt detaches or attaches options dock widget via mouse drag or double click."""
        target_dock = getattr(self, "dock_options", getattr(self, "options_toolbar", None))
        if is_floating:
            self._options_position = "float"
            if hasattr(self, "status_bar") and self.status_bar:
                self.status_bar.showMessage("⚙️ 실행 옵션 패널이 독립 플로팅 창으로 탈착(분리)되었습니다.", 3000)
        else:
            if target_dock:
                area = self.dockWidgetArea(target_dock)
                self._options_position = "top" if area == Qt.TopDockWidgetArea else "bottom"
            pos_kr = "상단" if self._options_position == "top" else "하단"
            if hasattr(self, "status_bar") and self.status_bar:
                self.status_bar.showMessage(f"⚙️ 실행 옵션 패널이 {pos_kr}에 도킹되었습니다.", 3000)
        self._update_options_position_btn_ui()
        if hasattr(self, "_save_app_config"):
            self._save_app_config()

    def _on_options_dock_location_changed(self, area: Qt.DockWidgetArea):
        """Called when user drags and docks options panel to a new dock area."""
        self._options_position = "top" if area == Qt.TopDockWidgetArea else "bottom"
        self._update_options_position_btn_ui()
        if hasattr(self, "_config_save_timer") and self._config_save_timer:
            self._config_save_timer.start()

    def _update_options_position_btn_ui(self):
        """Updates text and tooltip of the float button for execution options according to current position."""
        target_dock = getattr(self, "dock_options", getattr(self, "options_toolbar", None))
        curr = getattr(self, "_options_position", "bottom")
        is_float = (curr == "float") or (target_dock and target_dock.isFloating())

        if hasattr(self, "btn_float_options") and self.btn_float_options:
            if is_float:
                self.btn_float_options.setText("📌 창에 도킹")
                self.btn_float_options.setToolTip("플로팅된 실행 옵션 패널을 메인 창 하단으로 다시 도킹합니다.")
            else:
                self.btn_float_options.setText("🪟 탈착")
                self.btn_float_options.setToolTip("실행 옵션 패널을 메인 창에서 분리하여 독립 플로팅 창으로 띄웁니다 (탈착).")

    def _on_options_bar_context_menu(self, pos):
        """Context menu for the execution options bar to easily switch position, float/detach, or hide."""
        menu = QMenu(self)
        target_dock = getattr(self, "dock_options", getattr(self, "options_toolbar", None))
        curr = getattr(self, "_options_position", "bottom")
        is_float = (curr == "float") or (target_dock and target_dock.isFloating())

        act_float = menu.addAction("🪟 창으로 분리 (탈착)")
        act_float.setCheckable(True)
        act_float.setChecked(is_float)
        act_float.triggered.connect(lambda: self.set_options_position("float"))

        menu.addSeparator()

        act_top = menu.addAction("⬆️ 상단에 배치 (도킹)")
        act_top.setCheckable(True)
        act_top.setChecked(not is_float and curr == "top")
        act_top.triggered.connect(lambda: self.set_options_position("top"))

        act_bottom = menu.addAction("⬇️ 하단에 배치 (도킹)")
        act_bottom.setCheckable(True)
        act_bottom.setChecked(not is_float and curr == "bottom")
        act_bottom.triggered.connect(lambda: self.set_options_position("bottom"))

        menu.addSeparator()
        act_hide = menu.addAction("✖ 실행 옵션 패널 숨기기")
        if target_dock:
            act_hide.triggered.connect(target_dock.hide)

        target_widget = self.scroll_options if hasattr(self, "scroll_options") else target_dock
        if target_widget:
            menu.exec_(target_widget.mapToGlobal(pos))
