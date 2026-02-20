from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Dict, List

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QSequentialAnimationGroup,
    QSize,
    Signal,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QColorDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QGraphicsOpacityEffect,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QScrollArea,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.app_controller import AppController
from .console_widget import ConsoleWidget
from .rviz_widget import RvizWidget
from .terminal_widget import TerminalWidget


class ProgramTableWidget(QTableWidget):
    row_moved = Signal(int, int)

    def __init__(self, rows: int, columns: int, parent: QWidget | None = None) -> None:
        super().__init__(rows, columns, parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)

    def dropEvent(self, event) -> None:  # noqa: N802
        if event.source() is not self:
            super().dropEvent(event)
            return

        ranges = self.selectedRanges()
        if not ranges:
            super().dropEvent(event)
            return
        source_row = ranges[0].topRow()
        if source_row < 0:
            event.ignore()
            return

        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        idx = self.indexAt(pos)
        if idx.isValid():
            target_row = idx.row()
            rect = self.visualRect(idx)
            if pos.y() > rect.center().y():
                target_row += 1
        else:
            target_row = self.rowCount()

        if target_row > self.rowCount():
            target_row = self.rowCount()
        if target_row == source_row or target_row == source_row + 1:
            event.accept()
            return

        col_count = self.columnCount()
        row_items = [self.takeItem(source_row, c) for c in range(col_count)]
        self.removeRow(source_row)
        if target_row > source_row:
            target_row -= 1
        target_row = max(0, min(target_row, self.rowCount()))
        self.insertRow(target_row)
        for c, item in enumerate(row_items):
            if item is None:
                item = QTableWidgetItem("")
            self.setItem(target_row, c, item)

        self.selectRow(target_row)
        self.row_moved.emit(source_row, target_row)
        event.accept()


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.controller = controller
        self._last_alarm_count = 0
        self._last_stream_points_len = 0
        self._pause_state = False
        self._program_anchor_row = 0
        self._program_active_row = -1
        self._program_highlight_row = -1
        self._last_ui_state: Dict[str, str] = {}
        self._geom_before_fullscreen = None
        self._contact_value = "wx: gustephen010"
        self._contact_hold_ms = 800
        self._contact_press_tick_ms = 20
        self._contact_hide_delay_ms = 180
        self._contact_press_elapsed_ms = 0
        self._contact_progress = 0.0
        self._contact_pressing = False
        self._contact_copied = False
        self._contact_hover_chip = False
        self._contact_hover_popover = False
        self._contact_popover: QFrame | None = None
        self._contact_anim_group: QParallelAnimationGroup | None = None

        self._contact_press_timer = QTimer(self)
        self._contact_press_timer.setInterval(self._contact_press_tick_ms)
        self._contact_press_timer.timeout.connect(self._tick_contact_press)

        self._contact_hide_timer = QTimer(self)
        self._contact_hide_timer.setSingleShot(True)
        self._contact_hide_timer.timeout.connect(lambda: self._hide_contact_popover(force=True))

        self.setWindowTitle("Safety First Studio")
        self.resize(1280, 760)
        self.setMinimumSize(1080, 680)
        self._build_ui()
        self._load_theme()

        self._refresh_ports()
        self._pull_params_from_controller()
        self._fill_program_table(self.controller.program_runner.program)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_state)
        self.timer.start(150)

    def _wrap_scroll(self, page: QWidget) -> QScrollArea:
        area = QScrollArea(self)
        area.setWidgetResizable(True)
        area.setWidget(page)
        area.setFrameShape(QScrollArea.NoFrame)
        return area

    def _build_ui(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)
        self.setCentralWidget(central)

        root.addWidget(self._build_top_bar())

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._wrap_scroll(self._build_dashboard_tab()), "Dashboard")
        self.tabs.addTab(self._wrap_scroll(self._build_teach_tab()), "Teach")
        self.tabs.addTab(self._wrap_scroll(self._build_program_tab()), "Program")
        self.tabs.addTab(self._wrap_scroll(self._build_modes_tab()), "Modes")
        self.tabs.addTab(self._wrap_scroll(self._build_lighting_tab()), "Lighting")
        self.console_widget = ConsoleWidget(self.controller)
        self.tabs.addTab(self.console_widget, "Console")
        self.terminal_widget = TerminalWidget(self.controller)
        self.tabs.addTab(self._wrap_scroll(self.terminal_widget), "Terminal")
        self.rviz_widget = RvizWidget(self.controller)
        self.tabs.addTab(self._wrap_scroll(self.rviz_widget), "RViz")
        root.addWidget(self.tabs, 1)

    def _build_top_bar(self) -> QWidget:
        box = QGroupBox("Quick Control")
        box.setObjectName("quickControlBox")
        layout = QVBoxLayout(box)
        layout.setSpacing(10)

        row_main = QHBoxLayout()
        row_status = QHBoxLayout()

        self.port_combo = QComboBox()
        self.edt_urdf = QLineEdit()
        self.edt_urdf.setPlaceholderText("URDF path")
        self.edt_urdf.setReadOnly(True)
        self.edt_urdf.setMinimumWidth(340)
        self.edt_urdf.setText(str(self.controller.config["model"].get("urdf_path", "")))

        self.btn_home = QPushButton("!HOME")
        self.btn_refresh_ports = QPushButton("Refresh")
        self.btn_pick_urdf = QPushButton("Select URDF")
        self.btn_reload_urdf = QPushButton("Reload Model")
        self.btn_connect = QPushButton("Connect")
        self.btn_disconnect = QPushButton("Disconnect")
        self.btn_sync_start = QPushButton("Start Sync")
        self.btn_sync_stop = QPushButton("Stop Sync")
        self.lbl_sync = QLabel("Sync: OFF")
        self.btn_start = QPushButton("!START")
        self.btn_disable = QPushButton("!DISABLE")
        self.btn_estop = QPushButton("EMERGENCY STOP")
        self.btn_estop.setObjectName("estopButton")
        self.btn_fullscreen = QPushButton("Fullscreen")
        self.btn_fullscreen.clicked.connect(self._on_toggle_fullscreen)
        self.btn_sync_start.clicked.connect(self._on_sync_start_clicked)
        self.btn_sync_stop.clicked.connect(self._on_sync_stop_clicked)

        self.btn_toggle_advanced = QPushButton("Advanced")
        self.btn_toggle_advanced.setCheckable(True)
        self.btn_toggle_advanced.setChecked(False)

        self.lbl_top_status = QLabel("Disconnected")
        self.lbl_top_mode = QLabel("Mode: -")
        self.lbl_top_model = QLabel("Model: -")

        row_main.addWidget(QLabel("Port"))
        row_main.addWidget(self.port_combo)
        row_main.addWidget(self.btn_refresh_ports)
        row_main.addWidget(self.btn_connect)
        row_main.addWidget(self.btn_disconnect)
        row_main.addWidget(self.btn_start)
        row_main.addWidget(self.btn_disable)
        row_main.addWidget(self.btn_estop)
        row_main.addWidget(self.btn_toggle_advanced)
        row_main.addStretch(1)

        row_status.addWidget(self.lbl_top_status)
        row_status.addWidget(self.lbl_top_mode)
        row_status.addWidget(self.lbl_top_model)
        row_status.addWidget(self.lbl_sync)
        row_status.addStretch(1)

        self.advanced_panel = QFrame()
        self.advanced_panel.setObjectName("advancedTray")
        advanced_layout = QVBoxLayout(self.advanced_panel)
        advanced_layout.setContentsMargins(10, 8, 10, 8)
        advanced_layout.setSpacing(6)

        advanced_row = QHBoxLayout()
        advanced_row.setContentsMargins(0, 0, 0, 0)
        advanced_row.setSpacing(8)
        advanced_row.addWidget(QLabel("URDF"))
        advanced_row.addWidget(self.edt_urdf, 1)
        advanced_row.addWidget(self.btn_pick_urdf)
        advanced_row.addWidget(self.btn_reload_urdf)
        advanced_row.addWidget(self.btn_home)
        advanced_row.addWidget(self.btn_sync_start)
        advanced_row.addWidget(self.btn_sync_stop)
        advanced_row.addWidget(self.btn_fullscreen)

        contact_row = QHBoxLayout()
        contact_row.setContentsMargins(0, 0, 0, 0)
        contact_row.addStretch(1)
        self.lbl_contact_hint = QLabel("Contact Stephen")
        self.lbl_contact_hint.setObjectName("contactChip")
        self.lbl_contact_hint.setMinimumWidth(188)
        self.lbl_contact_hint.setMinimumHeight(30)
        self.lbl_contact_hint.setAlignment(Qt.AlignCenter)
        self.lbl_contact_hint.setCursor(Qt.PointingHandCursor)
        self.lbl_contact_hint.installEventFilter(self)
        contact_row.addWidget(self.lbl_contact_hint, 0)

        advanced_layout.addLayout(advanced_row)
        advanced_layout.addLayout(contact_row)
        self._build_contact_popover()
        self.advanced_panel.setVisible(False)
        self.btn_toggle_advanced.toggled.connect(self._on_advanced_toggled)

        layout.addLayout(row_main)
        layout.addLayout(row_status)
        layout.addWidget(self.advanced_panel)

        self.btn_home.clicked.connect(self._on_home_clicked)
        self.btn_refresh_ports.clicked.connect(self._refresh_ports)
        self.btn_pick_urdf.clicked.connect(self._on_pick_urdf)
        self.btn_reload_urdf.clicked.connect(self._on_reload_urdf)
        self.btn_connect.clicked.connect(self._on_connect_clicked)
        self.btn_disconnect.clicked.connect(self._on_disconnect_clicked)
        self.btn_start.clicked.connect(self._on_start_clicked)
        self.btn_disable.clicked.connect(self._on_disable_clicked)
        self.btn_estop.clicked.connect(self._on_estop_clicked)
        return box

    def _on_advanced_toggled(self, checked: bool) -> None:
        self.advanced_panel.setVisible(bool(checked))
        if not checked:
            self._hide_contact_popover(force=True)

    def _on_sync_start_clicked(self) -> None:
        try:
            self.controller.start_sync()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_sync_stop_clicked(self) -> None:
        try:
            self.controller.stop_sync()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_toggle_fullscreen(self) -> None:
        try:
            if not self.isFullScreen():
                self._geom_before_fullscreen = self.saveGeometry()
                self.showFullScreen()
                self.btn_fullscreen.setText("Exit Fullscreen")
            else:
                self.showNormal()
                if self._geom_before_fullscreen is not None:
                    self.restoreGeometry(self._geom_before_fullscreen)
                self.btn_fullscreen.setText("Fullscreen")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_home_clicked(self) -> None:
        try:
            self.controller.home_robot()
            self._show_info("HOME sent")
        except Exception as exc:
            self._show_error(str(exc))

    def _build_dashboard_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(10)

        joints_box = QGroupBox("Joints (deg)")
        joints_grid = QGridLayout(joints_box)
        self.joint_labels: List[QLabel] = []
        for i in range(6):
            lbl_name = QLabel(f"J{i + 1}")
            lbl_val = QLabel("0.000")
            lbl_val.setObjectName("jointValue")
            joints_grid.addWidget(lbl_name, i // 3, (i % 3) * 2)
            joints_grid.addWidget(lbl_val, i // 3, (i % 3) * 2 + 1)
            self.joint_labels.append(lbl_val)

        status_box = QGroupBox("Runtime")
        status_grid = QGridLayout(status_box)
        self.lbl_conn = QLabel("-")
        self.lbl_enabled = QLabel("-")
        self.lbl_mode = QLabel("-")
        self.lbl_txrx = QLabel("-")
        self.lbl_last_line = QLabel("-")
        self.lbl_currents = QLabel("-")
        status_grid.addWidget(QLabel("Connection"), 0, 0)
        status_grid.addWidget(self.lbl_conn, 0, 1)
        status_grid.addWidget(QLabel("Enabled"), 1, 0)
        status_grid.addWidget(self.lbl_enabled, 1, 1)
        status_grid.addWidget(QLabel("Mode"), 2, 0)
        status_grid.addWidget(self.lbl_mode, 2, 1)
        status_grid.addWidget(QLabel("TX/RX"), 3, 0)
        status_grid.addWidget(self.lbl_txrx, 3, 1)
        status_grid.addWidget(QLabel("Currents(A)"), 4, 0)
        status_grid.addWidget(self.lbl_currents, 4, 1)
        status_grid.addWidget(QLabel("Last line"), 5, 0)
        status_grid.addWidget(self.lbl_last_line, 5, 1)

        log_box = QGroupBox("Event Log")
        log_layout = QVBoxLayout(log_box)
        tools = QHBoxLayout()
        self.btn_clear_events = QPushButton("Clear Events")
        self.btn_clear_events.clicked.connect(self._on_clear_events)
        tools.addStretch(1)
        tools.addWidget(self.btn_clear_events)
        self.event_log = QPlainTextEdit()
        self.event_log.setReadOnly(True)
        self.event_log.setPlaceholderText("Runtime alarms and events...")
        self.event_log.setMaximumBlockCount(1000)
        log_layout.addLayout(tools)
        log_layout.addWidget(self.event_log)

        layout.addWidget(joints_box)
        layout.addWidget(status_box)
        layout.addWidget(log_box)
        layout.addStretch(1)
        return page

    def _build_teach_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        ctl = QGroupBox("Teach Controls")
        ctl_layout = QHBoxLayout(ctl)
        self.spn_angle_threshold = QDoubleSpinBox()
        self.spn_angle_threshold.setRange(0.1, 30.0)
        self.spn_angle_threshold.setSingleStep(0.1)
        self.spn_angle_threshold.setValue(1.0)
        self.spn_time_threshold = QDoubleSpinBox()
        self.spn_time_threshold.setRange(0.05, 30.0)
        self.spn_time_threshold.setSingleStep(0.1)
        self.spn_time_threshold.setValue(0.5)

        self.btn_record_start = QPushButton("Start Record")
        self.btn_record_stop = QPushButton("Stop Record")
        self.btn_record_play = QPushButton("Play Recorded")
        self.btn_teach_import_csv = QPushButton("Import CSV")
        self.btn_teach_import_yaml = QPushButton("Import YAML")
        self.btn_record_csv = QPushButton("Export CSV")
        self.btn_record_yaml = QPushButton("Export YAML Program")
        self.btn_clear_live_log = QPushButton("Clear Live Log")
        self.btn_clear_record_points = QPushButton("Clear Record Points")
        self.btn_delete_record_row = QPushButton("Delete Selected Row")

        ctl_layout.addWidget(QLabel("Angle threshold"))
        ctl_layout.addWidget(self.spn_angle_threshold)
        ctl_layout.addWidget(QLabel("Time threshold(s)"))
        ctl_layout.addWidget(self.spn_time_threshold)
        ctl_layout.addWidget(self.btn_record_start)
        ctl_layout.addWidget(self.btn_record_stop)
        ctl_layout.addWidget(self.btn_record_play)
        ctl_layout.addWidget(self.btn_teach_import_csv)
        ctl_layout.addWidget(self.btn_teach_import_yaml)
        ctl_layout.addWidget(self.btn_record_csv)
        ctl_layout.addWidget(self.btn_record_yaml)
        ctl_layout.addWidget(self.btn_clear_live_log)
        ctl_layout.addWidget(self.btn_clear_record_points)
        ctl_layout.addWidget(self.btn_delete_record_row)
        ctl_layout.addStretch(1)

        self.record_table = QTableWidget(0, 8)
        self.record_table.setHorizontalHeaderLabels(["t_s", "j1", "j2", "j3", "j4", "j5", "j6", "note"])
        self.record_table.horizontalHeader().setStretchLastSection(True)

        self.teach_live_log = QPlainTextEdit()
        self.teach_live_log.setReadOnly(True)
        self.teach_live_log.setMaximumBlockCount(2000)
        self.teach_live_log.setPlaceholderText("Live record stream (new points will appear here)...")
        layout.addWidget(self.teach_live_log)

        layout.addWidget(ctl)
        layout.addWidget(QLabel("Tip: recording works when connected; Start Record auto enables sync polling."))
        layout.addWidget(self.record_table)

        self.btn_record_start.clicked.connect(self._on_record_start)
        self.btn_record_stop.clicked.connect(self._on_record_stop)
        self.btn_record_play.clicked.connect(self._on_record_play)
        self.btn_teach_import_csv.clicked.connect(self._on_teach_import_csv)
        self.btn_teach_import_yaml.clicked.connect(self._on_teach_import_yaml)
        self.btn_record_csv.clicked.connect(self._on_record_export_csv)
        self.btn_record_yaml.clicked.connect(self._on_record_export_yaml)
        self.btn_clear_live_log.clicked.connect(self._on_clear_live_log)
        self.btn_clear_record_points.clicked.connect(self._on_clear_record_points)
        self.btn_delete_record_row.clicked.connect(self._on_record_delete_selected)
        return page

    def _build_program_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        ctl = QGroupBox("Program Controls")
        ctl_layout = QHBoxLayout(ctl)
        self.btn_program_import_yaml = QPushButton("Import YAML")
        self.btn_program_import_csv = QPushButton("Import CSV")
        self.btn_program_import_current = QPushButton("Import Current Joints")
        self.btn_program_save = QPushButton("Save YAML")
        self.btn_program_add = QPushButton("Add Step")
        self.btn_program_del = QPushButton("Delete Step")
        self.btn_program_play = QPushButton("Play")
        self.btn_program_pause = QPushButton("Pause")
        self.btn_program_stop = QPushButton("Stop")
        for w in [
            self.btn_program_import_yaml,
            self.btn_program_import_csv,
            self.btn_program_import_current,
            self.btn_program_save,
            self.btn_program_add,
            self.btn_program_del,
            self.btn_program_play,
            self.btn_program_pause,
            self.btn_program_stop,
        ]:
            ctl_layout.addWidget(w)
        ctl_layout.addStretch(1)

        cols = [
            "mode",
            "duration_s",
            "speed_deg_s",
            "j1",
            "j2",
            "j3",
            "j4",
            "j5",
            "j6",
            "kp(csv6)",
            "kd(csv6)",
            "comment",
        ]
        self.program_table = ProgramTableWidget(0, len(cols), self)
        self.program_table.setHorizontalHeaderLabels(cols)
        self.program_table.horizontalHeader().setStretchLastSection(True)
        self.program_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.program_table.setSelectionMode(QAbstractItemView.SingleSelection)

        layout.addWidget(ctl)
        layout.addWidget(self.program_table)

        self.btn_program_import_yaml.clicked.connect(self._on_program_import_yaml)
        self.btn_program_import_csv.clicked.connect(self._on_program_import_csv)
        self.btn_program_import_current.clicked.connect(self._on_program_import_current)
        self.btn_program_save.clicked.connect(self._on_program_save)
        self.btn_program_add.clicked.connect(self._on_program_add_row)
        self.btn_program_del.clicked.connect(self._on_program_del_row)
        self.btn_program_play.clicked.connect(self._on_program_play)
        self.btn_program_pause.clicked.connect(self._on_program_pause_resume)
        self.btn_program_stop.clicked.connect(self._on_program_stop)
        self.program_table.itemSelectionChanged.connect(self._on_program_selection_changed)
        self.program_table.row_moved.connect(self._on_program_row_moved)
        return page

    def _build_modes_tab(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)

        mode_box = QGroupBox("Mode Actions")
        mode_layout = QHBoxLayout(mode_box)
        self.btn_zero_start = QPushButton("Start Zero-G")
        self.btn_zero_stop = QPushButton("Stop Zero-G")
        self.btn_imp_start = QPushButton("Start Impedance")
        self.btn_imp_stop = QPushButton("Stop Impedance")
        self.btn_imp_capture = QPushButton("Capture q_ref")
        for w in [self.btn_zero_start, self.btn_zero_stop, self.btn_imp_start, self.btn_imp_stop, self.btn_imp_capture]:
            mode_layout.addWidget(w)
        mode_layout.addStretch(1)

        params = QGroupBox("Control Params")
        params_grid = QGridLayout(params)
        self.edit_k_tau2i = self._make_vec_editor()
        self.edit_i_bias = self._make_vec_editor()
        self.edit_kp = self._make_vec_editor()
        self.edit_kd = self._make_vec_editor()
        self.spn_current_limit = QDoubleSpinBox()
        self.spn_current_limit.setRange(0.1, 3.0)
        self.spn_current_limit.setSingleStep(0.05)
        self.spn_current_limit.setValue(1.5)
        self.btn_apply_params = QPushButton("Apply Params")
        self.chk_save_config = QCheckBox("Save into config")
        self.chk_save_config.setChecked(True)

        params_grid.addWidget(QLabel("k_tau2i"), 0, 0)
        params_grid.addLayout(self.edit_k_tau2i, 0, 1)
        params_grid.addWidget(QLabel("i_bias"), 1, 0)
        params_grid.addLayout(self.edit_i_bias, 1, 1)
        params_grid.addWidget(QLabel("Kp"), 2, 0)
        params_grid.addLayout(self.edit_kp, 2, 1)
        params_grid.addWidget(QLabel("Kd"), 3, 0)
        params_grid.addLayout(self.edit_kd, 3, 1)
        params_grid.addWidget(QLabel("Current limit(A)"), 4, 0)
        params_grid.addWidget(self.spn_current_limit, 4, 1)
        params_grid.addWidget(self.btn_apply_params, 5, 0)
        params_grid.addWidget(self.chk_save_config, 5, 1)

        debug_box = QGroupBox("Modes Debug Checklist")
        debug_grid = QGridLayout(debug_box)
        self.lbl_step1 = QLabel("WAIT")
        self.lbl_step2 = QLabel("WAIT")
        self.lbl_step3 = QLabel("WAIT")
        self.lbl_step4 = QLabel("WAIT")
        self.lbl_step5 = QLabel("WAIT")
        self.lbl_step6 = QLabel("WAIT")
        self.lbl_mode_summary = QLabel("-")
        self.btn_step1 = QPushButton("Connect")
        self.btn_step2 = QPushButton("Start Sync")
        self.btn_step3 = QPushButton("!START")
        self.btn_step4 = QPushButton("Reload Model")
        self.btn_step5 = QPushButton("Set CMDMODE 5")
        self.btn_step6 = QPushButton("Capture q_ref")

        debug_grid.addWidget(QLabel("Step1 Connected"), 0, 0)
        debug_grid.addWidget(self.lbl_step1, 0, 1)
        debug_grid.addWidget(self.btn_step1, 0, 2)
        debug_grid.addWidget(QLabel("Step2 Sync ON"), 1, 0)
        debug_grid.addWidget(self.lbl_step2, 1, 1)
        debug_grid.addWidget(self.btn_step2, 1, 2)
        debug_grid.addWidget(QLabel("Step3 Enabled"), 2, 0)
        debug_grid.addWidget(self.lbl_step3, 2, 1)
        debug_grid.addWidget(self.btn_step3, 2, 2)
        debug_grid.addWidget(QLabel("Step4 Model Loaded"), 3, 0)
        debug_grid.addWidget(self.lbl_step4, 3, 1)
        debug_grid.addWidget(self.btn_step4, 3, 2)
        debug_grid.addWidget(QLabel("Step5 CMDMODE=5"), 4, 0)
        debug_grid.addWidget(self.lbl_step5, 4, 1)
        debug_grid.addWidget(self.btn_step5, 4, 2)
        debug_grid.addWidget(QLabel("Step6 Loop Running"), 5, 0)
        debug_grid.addWidget(self.lbl_step6, 5, 1)
        debug_grid.addWidget(self.btn_step6, 5, 2)
        debug_grid.addWidget(QLabel("Current param summary"), 6, 0)
        debug_grid.addWidget(self.lbl_mode_summary, 6, 1, 1, 2)

        root.addWidget(mode_box)
        root.addWidget(params)
        root.addWidget(debug_box)
        root.addStretch(1)

        self.btn_zero_start.clicked.connect(self._on_zero_start)
        self.btn_zero_stop.clicked.connect(self._on_zero_stop)
        self.btn_imp_start.clicked.connect(self._on_imp_start)
        self.btn_imp_stop.clicked.connect(self._on_imp_stop)
        self.btn_imp_capture.clicked.connect(self._on_imp_capture)
        self.btn_apply_params.clicked.connect(self._on_apply_params)
        self.btn_step1.clicked.connect(self._on_connect_clicked)
        self.btn_step2.clicked.connect(self._on_sync_start_clicked)
        self.btn_step3.clicked.connect(self._on_start_clicked)
        self.btn_step4.clicked.connect(self._on_reload_urdf)
        self.btn_step5.clicked.connect(self._on_set_mode5)
        self.btn_step6.clicked.connect(self._on_imp_capture)
        return page

    def _build_lighting_tab(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)

        power_box = QGroupBox("RGB Power")
        power_row = QHBoxLayout(power_box)
        self.btn_rgb_on = QPushButton("RGB ON")
        self.btn_rgb_off = QPushButton("RGB OFF")
        self.btn_get_rgb = QPushButton("Query RGB")
        self.lbl_rgb_status = QLabel("RGB: -")
        for w in [self.btn_rgb_on, self.btn_rgb_off, self.btn_get_rgb, self.lbl_rgb_status]:
            power_row.addWidget(w)
        power_row.addStretch(1)

        mode_box = QGroupBox("RGB Mode")
        mode_row = QHBoxLayout(mode_box)
        self.cmb_rgb_mode = QComboBox()
        self.cmb_rgb_mode.addItems(
            [
                "0 RAINBOW",
                "1 FADE",
                "2 BLINK",
                "3 ALL_RED",
                "4 ALL_GREEN",
                "5 ALL_BLUE",
                "6 ALL_OFF",
                "7 ALL_WHITE",
                "8 CUSTOM",
            ]
        )
        self.btn_apply_rgb_mode = QPushButton("Apply Mode")
        mode_row.addWidget(QLabel("Mode"))
        mode_row.addWidget(self.cmb_rgb_mode)
        mode_row.addWidget(self.btn_apply_rgb_mode)
        mode_row.addStretch(1)

        color_box = QGroupBox("RGB Color")
        color_grid = QGridLayout(color_box)
        self.spn_rgb_r = QSpinBox()
        self.spn_rgb_g = QSpinBox()
        self.spn_rgb_b = QSpinBox()
        for spn in [self.spn_rgb_r, self.spn_rgb_g, self.spn_rgb_b]:
            spn.setRange(0, 255)
        self.btn_pick_color = QPushButton("Pick Color")
        self.btn_apply_rgb_color = QPushButton("Apply Color")
        self.rgb_preview = QFrame()
        self.rgb_preview.setObjectName("rgbPreview")
        self.rgb_preview.setFixedSize(70, 28)
        color_grid.addWidget(QLabel("R"), 0, 0)
        color_grid.addWidget(self.spn_rgb_r, 0, 1)
        color_grid.addWidget(QLabel("G"), 1, 0)
        color_grid.addWidget(self.spn_rgb_g, 1, 1)
        color_grid.addWidget(QLabel("B"), 2, 0)
        color_grid.addWidget(self.spn_rgb_b, 2, 1)
        color_grid.addWidget(self.btn_pick_color, 0, 2)
        color_grid.addWidget(self.btn_apply_rgb_color, 1, 2)
        color_grid.addWidget(QLabel("Preview"), 2, 2)
        color_grid.addWidget(self.rgb_preview, 2, 3)

        root.addWidget(power_box)
        root.addWidget(mode_box)
        root.addWidget(color_box)
        root.addStretch(1)

        self.btn_rgb_on.clicked.connect(self._on_rgb_on)
        self.btn_rgb_off.clicked.connect(self._on_rgb_off)
        self.btn_get_rgb.clicked.connect(self._on_get_rgb_status)
        self.btn_apply_rgb_mode.clicked.connect(self._on_apply_rgb_mode)
        self.btn_apply_rgb_color.clicked.connect(self._on_apply_rgb_color)
        self.btn_pick_color.clicked.connect(self._on_pick_rgb_color)
        self.spn_rgb_r.valueChanged.connect(self._update_rgb_preview)
        self.spn_rgb_g.valueChanged.connect(self._update_rgb_preview)
        self.spn_rgb_b.valueChanged.connect(self._update_rgb_preview)
        self._update_rgb_preview()
        return page

    def _make_vec_editor(self):
        layout = QHBoxLayout()
        edits: List[QDoubleSpinBox] = []
        for i in range(6):
            spn = QDoubleSpinBox()
            spn.setRange(-10.0, 10.0)
            spn.setSingleStep(0.01)
            spn.setDecimals(4)
            spn.setObjectName(f"vec_{i}")
            spn.setFixedWidth(100)
            layout.addWidget(spn)
            edits.append(spn)
        layout._spins = edits  # type: ignore[attr-defined]
        return layout

    def _vec_values(self, layout) -> List[float]:
        return [float(s.value()) for s in layout._spins]  # type: ignore[attr-defined]

    def _set_vec_values(self, layout, values: List[float]) -> None:
        vals = values if len(values) == 6 else [0] * 6
        for i, spn in enumerate(layout._spins):  # type: ignore[attr-defined]
            spn.setValue(float(vals[i]))

    def _load_theme(self) -> None:
        qss_path = Path(__file__).with_name("theme.qss")
        if qss_path.exists():
            self.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    def _build_contact_popover(self) -> None:
        if self._contact_popover is not None:
            return
        popover = QFrame(self)
        popover.setObjectName("contactPopover")
        popover.setFrameShape(QFrame.NoFrame)
        popover.setMinimumWidth(208)
        popover.setMaximumWidth(208)
        popover.hide()
        popover_layout = QVBoxLayout(popover)
        popover_layout.setContentsMargins(12, 10, 12, 10)
        popover_layout.setSpacing(6)

        self.lbl_contact_popover_title = QLabel("WeChat ID")
        self.lbl_contact_popover_title.setObjectName("contactPopoverTitle")
        self.lbl_contact_popover_title.setAlignment(Qt.AlignCenter)

        self.contact_copy_progress = QProgressBar(popover)
        self.contact_copy_progress.setObjectName("contactCopyProgress")
        self.contact_copy_progress.setRange(0, 100)
        self.contact_copy_progress.setValue(0)
        self.contact_copy_progress.setTextVisible(False)

        self.progress_container = QWidget(popover)
        self.progress_container.setObjectName("contactProgressContainer")
        self.progress_container.setMinimumHeight(10)
        progress_layout = QVBoxLayout(self.progress_container)
        progress_layout.setContentsMargins(0, 0, 0, 0)
        progress_layout.setSpacing(0)
        progress_layout.addWidget(self.contact_copy_progress)

        self.done_container = QWidget(popover)
        self.done_container.setObjectName("contactDoneContainer")
        self.done_container.setMinimumHeight(24)
        done_layout = QHBoxLayout(self.done_container)
        done_layout.setContentsMargins(0, 0, 0, 0)
        done_layout.setSpacing(0)

        self.lbl_contact_done_icon = QLabel("\u2713")
        self.lbl_contact_done_icon.setObjectName("contactDoneIcon")
        self.lbl_contact_done_icon.setAlignment(Qt.AlignCenter)
        self.lbl_contact_done_icon.setMinimumSize(18, 18)
        self.lbl_contact_done_icon.setMaximumSize(22, 22)
        self._contact_done_opacity = QGraphicsOpacityEffect(self.lbl_contact_done_icon)
        self.lbl_contact_done_icon.setGraphicsEffect(self._contact_done_opacity)
        self._contact_done_opacity.setOpacity(0.0)
        done_layout.addStretch(1)
        done_layout.addWidget(self.lbl_contact_done_icon, 0, Qt.AlignCenter)
        done_layout.addStretch(1)
        self.done_container.hide()

        popover_layout.addWidget(self.lbl_contact_popover_title)
        popover_layout.addWidget(self.progress_container)
        popover_layout.addWidget(self.done_container)

        self._contact_popover = popover
        self._contact_popover.installEventFilter(self)

    def _sync_contact_hover_flags(self) -> None:
        chip = getattr(self, "lbl_contact_hint", None)
        self._contact_hover_chip = bool(chip is not None and chip.underMouse())
        self._contact_hover_popover = bool(self._contact_popover is not None and self._contact_popover.underMouse())

    def _update_contact_popover_position(self) -> None:
        if self._contact_popover is None or not hasattr(self, "lbl_contact_hint"):
            return
        popover = self._contact_popover
        w = max(int(popover.minimumWidth()), int(popover.sizeHint().width()), int(popover.width()))
        h = max(int(popover.minimumHeight()), int(popover.sizeHint().height()), int(popover.height()))
        chip_top_left = self.lbl_contact_hint.mapTo(self, QPoint(0, 0))
        chip_rect = self.lbl_contact_hint.rect()
        chip_w = int(chip_rect.width())
        chip_h = int(chip_rect.height())
        chip_x = int(chip_top_left.x())
        chip_y = int(chip_top_left.y())
        chip_center_y = chip_y + (chip_h // 2)

        gap = 12
        margin = 8
        min_x = margin
        max_x = max(min_x, int(self.width()) - w - margin)
        x_left = chip_x - w - gap
        x_right = chip_x + chip_w + gap
        if x_left >= min_x:
            x = x_left
        elif x_right <= max_x:
            x = x_right
        else:
            left_space = chip_x - min_x
            right_space = int(self.width()) - margin - (chip_x + chip_w)
            x = min_x if left_space >= right_space else max_x
        x = max(min_x, min(x, max_x))

        min_y = margin
        max_y = max(min_y, int(self.height()) - h - margin)
        y = chip_center_y - (h // 2)
        y = max(min_y, min(y, max_y))
        popover.move(int(x), int(y))

    def _show_contact_popover(self) -> None:
        if self._contact_popover is None:
            self._build_contact_popover()
        if self._contact_popover is None:
            return
        popover = self._contact_popover
        self._contact_hide_timer.stop()
        popover.ensurePolished()
        popover.adjustSize()
        self._update_contact_popover_position()
        if not popover.isVisible():
            popover.show()
        popover.raise_()
        popover.ensurePolished()
        popover.adjustSize()
        self._update_contact_popover_position()

    def _hide_contact_popover(self, force: bool = False) -> None:
        if self._contact_popover is None:
            return
        if not force:
            self._sync_contact_hover_flags()
            if self._contact_pressing or self._contact_hover_chip or self._contact_hover_popover:
                self._contact_hide_timer.stop()
                return
            if not self._contact_hide_timer.isActive():
                self._contact_hide_timer.start(self._contact_hide_delay_ms)
            return

        self._contact_hide_timer.stop()
        self._cancel_contact_press(reset_ui=True)
        self._contact_copied = False
        self._contact_progress = 0.0
        self._contact_press_elapsed_ms = 0
        if hasattr(self, "contact_copy_progress"):
            self.contact_copy_progress.setValue(0)
        if hasattr(self, "progress_container"):
            self.progress_container.show()
        if hasattr(self, "done_container"):
            self.done_container.hide()
        if hasattr(self, "_contact_done_opacity"):
            self._contact_done_opacity.setOpacity(0.0)
        if hasattr(self, "lbl_contact_done_icon"):
            self.lbl_contact_done_icon.setMinimumSize(18, 18)
            self.lbl_contact_done_icon.setMaximumSize(22, 22)
        if self._contact_anim_group is not None:
            self._contact_anim_group.stop()
            self._contact_anim_group = None
        self._contact_popover.hide()

    def _start_contact_press(self) -> None:
        if self._contact_pressing:
            return
        self._show_contact_popover()
        self._contact_copied = False
        self._contact_progress = 0.0
        self._contact_press_elapsed_ms = 0
        self._contact_pressing = True
        if self._contact_anim_group is not None:
            self._contact_anim_group.stop()
            self._contact_anim_group = None
        if hasattr(self, "_contact_done_opacity"):
            self._contact_done_opacity.setOpacity(0.0)
        if hasattr(self, "progress_container"):
            self.progress_container.show()
        if hasattr(self, "done_container"):
            self.done_container.hide()
        if hasattr(self, "lbl_contact_done_icon"):
            self.lbl_contact_done_icon.setMinimumSize(18, 18)
            self.lbl_contact_done_icon.setMaximumSize(22, 22)
        if hasattr(self, "contact_copy_progress"):
            self.contact_copy_progress.setValue(0)
        self._contact_hide_timer.stop()
        self._contact_press_timer.start()

    def _tick_contact_press(self) -> None:
        if not self._contact_pressing:
            return
        self._contact_press_elapsed_ms += self._contact_press_tick_ms
        self._contact_progress = min(1.0, self._contact_press_elapsed_ms / float(self._contact_hold_ms))
        progress_pct = int(self._contact_progress * 100)
        if hasattr(self, "contact_copy_progress"):
            self.contact_copy_progress.setValue(progress_pct)
        if self._contact_progress >= 1.0:
            self._finish_contact_copy()
            return

    def _finish_contact_copy(self) -> None:
        self._contact_press_timer.stop()
        self._contact_pressing = False
        copied_ok = True
        try:
            QApplication.clipboard().setText(self._contact_value)
        except Exception:
            copied_ok = False

        if hasattr(self, "contact_copy_progress"):
            self.contact_copy_progress.setValue(100 if copied_ok else int(self._contact_progress * 100))
        if copied_ok:
            self._contact_copied = True
            if hasattr(self, "progress_container"):
                self.progress_container.hide()
            if hasattr(self, "done_container"):
                self.done_container.show()
            self._start_copy_done_animation()
        else:
            self._contact_copied = False
            if hasattr(self, "progress_container"):
                self.progress_container.show()
            if hasattr(self, "done_container"):
                self.done_container.hide()

    def _cancel_contact_press(self, reset_ui: bool = True) -> None:
        self._contact_press_timer.stop()
        self._contact_pressing = False
        self._contact_press_elapsed_ms = 0
        self._contact_progress = 0.0
        if reset_ui and not self._contact_copied:
            if hasattr(self, "contact_copy_progress"):
                self.contact_copy_progress.setValue(0)
            if hasattr(self, "progress_container"):
                self.progress_container.show()
            if hasattr(self, "done_container"):
                self.done_container.hide()
            if hasattr(self, "_contact_done_opacity"):
                self._contact_done_opacity.setOpacity(0.0)

    def _start_copy_done_animation(self) -> None:
        if not hasattr(self, "lbl_contact_done_icon") or not hasattr(self, "_contact_done_opacity"):
            return
        if self._contact_anim_group is not None:
            self._contact_anim_group.stop()
            self._contact_anim_group = None

        if hasattr(self, "done_container"):
            self.done_container.show()
        self._contact_done_opacity.setOpacity(0.0)
        self.lbl_contact_done_icon.setMinimumSize(18, 18)
        self.lbl_contact_done_icon.setMaximumSize(18, 18)

        fade = QPropertyAnimation(self._contact_done_opacity, b"opacity", self)
        fade.setDuration(180)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.OutCubic)

        grow_min = QPropertyAnimation(self.lbl_contact_done_icon, b"minimumSize", self)
        grow_min.setDuration(140)
        grow_min.setStartValue(QSize(18, 18))
        grow_min.setEndValue(QSize(24, 24))
        grow_min.setEasingCurve(QEasingCurve.OutCubic)

        shrink_min = QPropertyAnimation(self.lbl_contact_done_icon, b"minimumSize", self)
        shrink_min.setDuration(120)
        shrink_min.setStartValue(QSize(24, 24))
        shrink_min.setEndValue(QSize(22, 22))
        shrink_min.setEasingCurve(QEasingCurve.InOutCubic)

        grow_max = QPropertyAnimation(self.lbl_contact_done_icon, b"maximumSize", self)
        grow_max.setDuration(140)
        grow_max.setStartValue(QSize(18, 18))
        grow_max.setEndValue(QSize(24, 24))
        grow_max.setEasingCurve(QEasingCurve.OutCubic)

        shrink_max = QPropertyAnimation(self.lbl_contact_done_icon, b"maximumSize", self)
        shrink_max.setDuration(120)
        shrink_max.setStartValue(QSize(24, 24))
        shrink_max.setEndValue(QSize(22, 22))
        shrink_max.setEasingCurve(QEasingCurve.InOutCubic)

        seq_min = QSequentialAnimationGroup(self)
        seq_min.addAnimation(grow_min)
        seq_min.addAnimation(shrink_min)
        seq_max = QSequentialAnimationGroup(self)
        seq_max.addAnimation(grow_max)
        seq_max.addAnimation(shrink_max)

        self._contact_anim_group = QParallelAnimationGroup(self)
        self._contact_anim_group.addAnimation(fade)
        self._contact_anim_group.addAnimation(seq_min)
        self._contact_anim_group.addAnimation(seq_max)
        self._contact_anim_group.start()

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is getattr(self, "lbl_contact_hint", None):
            if event.type() == QEvent.Enter:
                self._contact_hover_chip = True
                self._show_contact_popover()
            elif event.type() == QEvent.Leave:
                self._contact_hover_chip = False
                if self._contact_pressing and not self._contact_copied:
                    self._cancel_contact_press(reset_ui=True)
                self._hide_contact_popover(force=False)
            elif event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self._start_contact_press()
                return True
            elif event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                if self._contact_pressing and not self._contact_copied:
                    self._cancel_contact_press(reset_ui=True)
                self._hide_contact_popover(force=False)
                return True
        elif obj is self._contact_popover:
            if event.type() == QEvent.Enter:
                self._contact_hover_popover = True
                self._contact_hide_timer.stop()
            elif event.type() == QEvent.Leave:
                self._contact_hover_popover = False
                self._hide_contact_popover(force=False)
        return super().eventFilter(obj, event)

    def _show_error(self, msg: str) -> None:
        try:
            self.controller.append_log("ERROR", "UI", msg)
        except Exception:
            pass
        QMessageBox.critical(self, "Error", msg)

    def _show_info(self, msg: str) -> None:
        try:
            self.controller.append_log("INFO", "UI", msg)
        except Exception:
            pass
        QMessageBox.information(self, "Info", msg)

    def _refresh_ports(self) -> None:
        current = self.port_combo.currentText()
        self.port_combo.clear()
        ports = self.controller.list_serial_ports()
        self.port_combo.addItems(ports)
        if current in ports:
            self.port_combo.setCurrentText(current)

    def _on_connect_clicked(self) -> None:
        if not self.port_combo.currentText().strip():
            self._show_error("No serial port selected")
            return
        try:
            self.controller.connect_serial(self.port_combo.currentText())
        except Exception as exc:
            self._show_error(str(exc))

    def _on_pick_urdf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select URDF", ".", "URDF (*.urdf)")
        if not path:
            return
        try:
            ok, message, resolved = self.controller.set_urdf_path(path)
            self.controller.save_config()
            self.edt_urdf.setText(path)
            if ok:
                self._show_info(f"Model loaded:\n{resolved}")
            else:
                self._show_error(f"Model load failed:\n{message}")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_reload_urdf(self) -> None:
        try:
            ok, message, resolved = self.controller.set_urdf_path(str(self.controller.config["model"].get("urdf_path", "")))
            self.edt_urdf.setText(str(self.controller.config["model"].get("urdf_path", "")))
            if ok:
                self._show_info(f"Model reloaded:\n{resolved}")
            else:
                self._show_error(f"Model load failed:\n{message}")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_disconnect_clicked(self) -> None:
        try:
            self.controller.disconnect_serial()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_start_clicked(self) -> None:
        try:
            self.controller.start_robot()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_disable_clicked(self) -> None:
        try:
            self.controller.disable_robot()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_estop_clicked(self) -> None:
        try:
            result = self.controller.emergency_stop()
            message = result.message
            reconnect_hint = ""
            if result.reconnect_policy == "auto":
                ok = self._try_reconnect_after_estop()
                reconnect_hint = "\nAuto reconnect: " + ("success" if ok else "failed")
            elif result.reconnect_policy == "ask":
                ret = QMessageBox.question(
                    self,
                    "Emergency Stop",
                    "Emergency stop sent.\nReconnect serial now?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.Yes,
                )
                if ret == QMessageBox.Yes:
                    ok = self._try_reconnect_after_estop()
                    reconnect_hint = "\nReconnect: " + ("success" if ok else "failed")
            self._show_info(message + reconnect_hint)
        except Exception as exc:
            self._show_error(str(exc))

    def _try_reconnect_after_estop(self) -> bool:
        port = self.port_combo.currentText().strip()
        if not port:
            port = str(self.controller.config.get("serial", {}).get("port", "")).strip()
        if not port:
            return False
        try:
            self.controller.connect_serial(port)
            return True
        except Exception:
            return False

    def _on_clear_events(self) -> None:
        self.controller.state.clear_alarms()
        self.event_log.clear()
        self._last_alarm_count = 0

    def _on_record_start(self) -> None:
        try:
            self.teach_live_log.clear()
            self._last_stream_points_len = 0
            self.controller.start_recording(self.spn_angle_threshold.value(), self.spn_time_threshold.value())
            self._show_info("Recording started. Sync polling is ensured automatically.")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_record_stop(self) -> None:
        self.controller.stop_recording()
        self._refresh_record_table()

    def _on_record_play(self) -> None:
        try:
            self.controller.play_recorded_points(auto_start_if_disabled=True)
            self._pause_state = False
            self.btn_program_pause.setText("Pause")
            self._show_info("Playing recorded points")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_record_export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save CSV", "teach_record.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            self.controller.export_record_csv(path)
            self._show_info(f"Saved: {path}")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_record_export_yaml(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save YAML Program", "teach_program.yaml", "YAML (*.yaml *.yml)")
        if not path:
            return
        try:
            self.controller.export_record_yaml(path)
            self._show_info(f"Saved: {path}")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_teach_import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Teach CSV", ".", "CSV (*.csv)")
        if not path:
            return
        try:
            count = self.controller.import_teach_file(path, replace=True)
            self._refresh_record_table()
            self._rebuild_teach_live_log()
            self._show_info(f"Imported {count} teach points from CSV")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_teach_import_yaml(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Teach YAML", ".", "YAML (*.yaml *.yml)")
        if not path:
            return
        try:
            count = self.controller.import_teach_file(path, replace=True)
            self._refresh_record_table()
            self._rebuild_teach_live_log()
            self._show_info(f"Imported {count} teach points from YAML")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_clear_live_log(self) -> None:
        self.teach_live_log.clear()
        self._last_stream_points_len = len(self.controller.get_record_points())

    def _on_clear_record_points(self) -> None:
        try:
            self.controller.clear_record_points()
            self.teach_live_log.clear()
            self._last_stream_points_len = 0
            self._refresh_record_table()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_record_delete_selected(self) -> None:
        row = self.record_table.currentRow()
        if row < 0:
            self._show_info("Select one recorded row first.")
            return
        points = self.controller.get_record_points()
        if not points:
            self._show_info("No recorded points to delete.")
            return
        start_idx = max(0, len(points) - 500)
        target_idx = start_idx + row
        try:
            ok = self.controller.delete_record_point(target_idx)
            if not ok:
                self._show_error("Delete failed: selected row is out of range.")
                return
            self._refresh_record_table()
            self._rebuild_teach_live_log()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_program_import_yaml(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Program YAML", "programs", "YAML (*.yaml *.yml)")
        if not path:
            return
        try:
            payload = self.controller.import_program_file(path)
            self._fill_program_table(payload)
        except Exception as exc:
            self._show_error(str(exc))

    def _on_program_import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Program CSV", ".", "CSV (*.csv)")
        if not path:
            return
        try:
            payload = self.controller.import_program_file(path)
            self._fill_program_table(payload)
            self._show_info("CSV imported as movej program")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_program_import_current(self) -> None:
        try:
            snap = self.controller.state.snapshot()
            age_s = time.monotonic() - float(snap.last_joint_update_s or 0.0)
            stale = snap.last_joint_update_s <= 0.0 or age_s > 1.2
            force_query = bool(snap.connected and stale)

            if (not snap.connected) and stale:
                self._show_error("No fresh joints available. Connect robot and start Sync first.")
                return

            joints = self.controller.get_current_joints(force_query=force_query)
            if len(joints) != 6:
                raise RuntimeError("Current joints is invalid, expected 6 values")

            row = self.program_table.currentRow()
            if row < 0:
                row = self.program_table.rowCount()
                self.program_table.insertRow(row)

            self._write_joints_to_program_row(row, joints)

            if stale or (not self.controller.is_syncing()):
                self._show_info("Current joints imported. Data may be stale; enable Sync for freshest pose.")
            else:
                self._show_info("Current joints imported to selected row")
        except Exception as exc:
            self._show_error(str(exc))

    def _ensure_program_row_items(self, row: int) -> None:
        defaults = ["", "", "", "", "", "", "", "", "", "", "", ""]
        for col in range(self.program_table.columnCount()):
            item = self.program_table.item(row, col)
            if item is None:
                self.program_table.setItem(row, col, QTableWidgetItem(defaults[col] if col < len(defaults) else ""))

    def _write_joints_to_program_row(self, row: int, joints: List[float]) -> None:
        if len(joints) != 6:
            raise RuntimeError("need exactly 6 joint values")
        self._ensure_program_row_items(row)

        mode_item = self.program_table.item(row, 0)
        if mode_item is not None and not mode_item.text().strip():
            mode_item.setText("movej")

        duration_item = self.program_table.item(row, 1)
        if duration_item is not None and not duration_item.text().strip():
            default_duration = float(self.controller.config.get("teach", {}).get("yaml_default_duration_s", 1.0))
            duration_item.setText(str(default_duration))

        speed_item = self.program_table.item(row, 2)
        if speed_item is not None and not speed_item.text().strip():
            default_speed = float(self.controller.config.get("teach", {}).get("yaml_default_speed_deg_s", 20.0))
            speed_item.setText(str(default_speed))

        for i, v in enumerate(joints):
            item = self.program_table.item(row, 3 + i)
            if item is None:
                item = QTableWidgetItem("")
                self.program_table.setItem(row, 3 + i, item)
            item.setText(f"{float(v):.3f}")

    def _on_program_save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save Program", "programs/program.yaml", "YAML (*.yaml *.yml)")
        if not path:
            return
        try:
            payload = self._program_from_table()
            self.controller.set_program(payload)
            self.controller.save_program_yaml(path)
            self._show_info(f"Saved: {path}")
        except Exception as exc:
            self._show_error(str(exc))

    def _on_program_add_row(self) -> None:
        row = self.program_table.rowCount()
        self.program_table.insertRow(row)
        defaults = ["movej", "1.0", "20.0", "0", "0", "0", "0", "0", "0", "", "", ""]
        for i, txt in enumerate(defaults):
            self.program_table.setItem(row, i, QTableWidgetItem(txt))
        if self.program_table.rowCount() == 1:
            self._program_anchor_row = 0
            self._program_active_row = 0
            self.program_table.selectRow(0)
        self._refresh_program_highlight(force=True)

    def _on_program_del_row(self) -> None:
        row = self.program_table.currentRow()
        if row >= 0:
            self.program_table.removeRow(row)
            rows = self.program_table.rowCount()
            if rows <= 0:
                self._program_anchor_row = -1
                self._program_active_row = -1
            else:
                if self._program_anchor_row > row:
                    self._program_anchor_row -= 1
                self._program_anchor_row = max(0, min(self._program_anchor_row, rows - 1))
                self._program_active_row = self._program_anchor_row
                self.program_table.selectRow(self._program_anchor_row)
            self._refresh_program_highlight(force=True)

    def _on_program_selection_changed(self) -> None:
        row = self.program_table.currentRow()
        if row < 0:
            return
        status = self.controller.get_program_status()
        if bool(status.get("running", False)):
            return
        self._program_anchor_row = row
        self._program_active_row = row
        self._refresh_program_highlight(force=True)

    @staticmethod
    def _remap_row_after_move(row: int, source_row: int, target_row: int) -> int:
        if row < 0:
            return row
        if row == source_row:
            return target_row
        if source_row < target_row:
            if source_row < row <= target_row:
                return row - 1
        else:
            if target_row <= row < source_row:
                return row + 1
        return row

    def _on_program_row_moved(self, source_row: int, target_row: int) -> None:
        self._program_anchor_row = self._remap_row_after_move(self._program_anchor_row, source_row, target_row)
        self._program_active_row = self._remap_row_after_move(self._program_active_row, source_row, target_row)
        if self._program_anchor_row < 0 and self.program_table.rowCount() > 0:
            self._program_anchor_row = 0
        self._refresh_program_highlight(force=True)

    def _on_program_play(self) -> None:
        try:
            status = self.controller.get_program_status()
            if bool(status.get("running", False)):
                if bool(status.get("paused", False)):
                    self.controller.resume_program()
                    self._pause_state = False
                    self.btn_program_pause.setText("Pause")
                    self._show_info("Program resumed")
                else:
                    self._show_info("Program already running")
                return

            if self.program_table.rowCount() <= 0:
                raise RuntimeError("Program is empty")
            payload = self._program_from_table()
            self.controller.set_program(payload)
            start_row = self.program_table.currentRow()
            if start_row < 0:
                start_row = self._program_anchor_row
            if start_row < 0:
                start_row = 0
            if start_row >= self.program_table.rowCount():
                start_row = self.program_table.rowCount() - 1
            self._program_anchor_row = start_row
            self._program_active_row = start_row
            self.controller.start_program(start_step_index=start_row)
            self._pause_state = False
            self.btn_program_pause.setText("Pause")
            self._refresh_program_highlight(force=True)
        except Exception as exc:
            self._show_error(str(exc))

    def _on_program_pause_resume(self) -> None:
        status = self.controller.get_program_status()
        if not bool(status.get("running", False)):
            return
        if bool(status.get("paused", False)):
            self.controller.resume_program()
            self._pause_state = False
            self.btn_program_pause.setText("Pause")
        else:
            self.controller.pause_program()
            self._pause_state = True
            self.btn_program_pause.setText("Resume")

    def _on_program_stop(self) -> None:
        self.controller.stop_program()
        self._pause_state = False
        self.btn_program_pause.setText("Pause")
        if self.program_table.rowCount() > 0:
            self._program_anchor_row = 0
            self._program_active_row = 0
            self.program_table.selectRow(0)
        else:
            self._program_anchor_row = -1
            self._program_active_row = -1
        self._refresh_program_highlight(force=True)

    def _on_zero_start(self) -> None:
        try:
            self._on_apply_params()
            self.controller.start_zero_gravity()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_zero_stop(self) -> None:
        self.controller.stop_zero_gravity()

    def _on_imp_start(self) -> None:
        try:
            self._on_apply_params()
            self.controller.start_impedance()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_imp_stop(self) -> None:
        self.controller.stop_impedance()

    def _on_imp_capture(self) -> None:
        self.controller.capture_impedance_ref()

    def _on_apply_params(self) -> None:
        try:
            self.controller.update_control_params(
                k_tau2i=self._vec_values(self.edit_k_tau2i),
                i_bias=self._vec_values(self.edit_i_bias),
                kp=self._vec_values(self.edit_kp),
                kd=self._vec_values(self.edit_kd),
                current_limit_a=self.spn_current_limit.value(),
            )
            if self.chk_save_config.isChecked():
                self.controller.save_config()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_set_mode5(self) -> None:
        try:
            self.controller.protocol.set_mode(5)
            self.controller.state.set_mode(5)
        except Exception as exc:
            self._show_error(str(exc))

    def _on_rgb_on(self) -> None:
        try:
            self.controller.set_rgb_enable(True)
        except Exception as exc:
            self._show_error(str(exc))

    def _on_rgb_off(self) -> None:
        try:
            self.controller.set_rgb_enable(False)
        except Exception as exc:
            self._show_error(str(exc))

    def _on_apply_rgb_mode(self) -> None:
        try:
            mode = int(self.cmb_rgb_mode.currentText().split()[0])
            self.controller.set_rgb_mode(mode)
        except Exception as exc:
            self._show_error(str(exc))

    def _on_pick_rgb_color(self) -> None:
        color = QColorDialog.getColor()
        if not color.isValid():
            return
        self.spn_rgb_r.setValue(color.red())
        self.spn_rgb_g.setValue(color.green())
        self.spn_rgb_b.setValue(color.blue())
        self._update_rgb_preview()

    def _on_apply_rgb_color(self) -> None:
        try:
            self.controller.set_rgb_color(
                int(self.spn_rgb_r.value()),
                int(self.spn_rgb_g.value()),
                int(self.spn_rgb_b.value()),
            )
            self._update_rgb_preview()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_get_rgb_status(self) -> None:
        try:
            line = self.controller.get_rgb_status()
            self.lbl_rgb_status.setText(f"RGB: {line}")
            m = re.search(r"COLOR\\s+(\\d+)\\s+(\\d+)\\s+(\\d+)", line)
            if m:
                self.spn_rgb_r.setValue(int(m.group(1)))
                self.spn_rgb_g.setValue(int(m.group(2)))
                self.spn_rgb_b.setValue(int(m.group(3)))
                self._update_rgb_preview()
        except Exception as exc:
            self._show_error(str(exc))

    def _update_rgb_preview(self) -> None:
        r = int(self.spn_rgb_r.value())
        g = int(self.spn_rgb_g.value())
        b = int(self.spn_rgb_b.value())
        self.rgb_preview.setStyleSheet(
            f"QFrame#rgbPreview {{ background: rgb({r}, {g}, {b}); border: 1px solid #c9d3e2; border-radius: 6px; }}"
        )

    def _pull_params_from_controller(self) -> None:
        c = self.controller.control
        self._set_vec_values(self.edit_k_tau2i, c.k_tau2i)
        self._set_vec_values(self.edit_i_bias, c.i_bias)
        self._set_vec_values(self.edit_kp, c.kp)
        self._set_vec_values(self.edit_kd, c.kd)
        self.spn_current_limit.setValue(float(c.current_limit_a))
        teach_cfg = self.controller.config.get("teach", {})
        angle_thr = float(teach_cfg.get("angle_threshold_deg", 1.0))
        time_thr = float(teach_cfg.get("time_threshold_s", 0.5))
        # Migrate historical defaults (2.0/5.0) to new defaults (1.0/0.5).
        if abs(angle_thr - 2.0) < 1e-6 and abs(time_thr - 5.0) < 1e-6:
            angle_thr = 1.0
            time_thr = 0.5
            self.controller.config["teach"]["angle_threshold_deg"] = angle_thr
            self.controller.config["teach"]["time_threshold_s"] = time_thr
        self.spn_angle_threshold.setValue(angle_thr)
        self.spn_time_threshold.setValue(time_thr)

    def _program_from_table(self) -> Dict:
        steps = []
        rows = self.program_table.rowCount()
        for r in range(rows):
            def val(c: int, default: str = "") -> str:
                item = self.program_table.item(r, c)
                return item.text().strip() if item else default

            mode = val(0, "movej").lower()
            step = {
                "mode": mode,
                "duration_s": float(val(1, "1.0")),
                "speed_deg_s": float(val(2, "20.0")),
                "comment": val(11, ""),
            }
            if mode in ("movej",):
                step["target_deg"] = [float(val(c, "0")) for c in range(3, 9)]
            kp_text = val(9, "")
            kd_text = val(10, "")
            if kp_text:
                step["kp"] = [float(x) for x in kp_text.split(",")]
            if kd_text:
                step["kd"] = [float(x) for x in kd_text.split(",")]
            steps.append(step)

        payload = {
            "name": "ui_program",
            "version": 1,
            "description": "edited in teacher console",
            "defaults": {"speed_deg_s": 20.0, "duration_s": 1.0},
            "steps": steps,
        }
        return payload

    def _fill_program_table(self, payload: Dict) -> None:
        self.program_table.setRowCount(0)
        for step in payload.get("steps", []):
            row = self.program_table.rowCount()
            self.program_table.insertRow(row)

            target = step.get("target_deg", [0, 0, 0, 0, 0, 0])
            kp = step.get("kp", [])
            kd = step.get("kd", [])
            vals = [
                str(step.get("mode", "movej")),
                str(step.get("duration_s", 1.0)),
                str(step.get("speed_deg_s", 20.0)),
                str(target[0] if len(target) > 0 else 0),
                str(target[1] if len(target) > 1 else 0),
                str(target[2] if len(target) > 2 else 0),
                str(target[3] if len(target) > 3 else 0),
                str(target[4] if len(target) > 4 else 0),
                str(target[5] if len(target) > 5 else 0),
                ",".join([str(v) for v in kp]) if kp else "",
                ",".join([str(v) for v in kd]) if kd else "",
                str(step.get("comment", "")),
            ]
            for i, txt in enumerate(vals):
                self.program_table.setItem(row, i, QTableWidgetItem(txt))
        rows = self.program_table.rowCount()
        if rows > 0:
            if self._program_anchor_row < 0 or self._program_anchor_row >= rows:
                self._program_anchor_row = 0
            self._program_active_row = self._program_anchor_row
            self.program_table.selectRow(self._program_anchor_row)
        else:
            self._program_anchor_row = -1
            self._program_active_row = -1
        self._refresh_program_highlight(force=True)

    def _set_program_row_highlight(self, row: int, color: QColor | None) -> None:
        if row < 0 or row >= self.program_table.rowCount():
            return
        for col in range(self.program_table.columnCount()):
            item = self.program_table.item(row, col)
            if item is None:
                continue
            if color is None:
                item.setData(Qt.BackgroundRole, None)
            else:
                item.setData(Qt.BackgroundRole, color)

    def _refresh_program_highlight(self, force: bool = False) -> None:
        rows = self.program_table.rowCount()
        if rows <= 0:
            if self._program_highlight_row >= 0:
                self._set_program_row_highlight(self._program_highlight_row, None)
            self._program_highlight_row = -1
            return

        status = self.controller.get_program_status()
        running = bool(status.get("running", False))
        paused = bool(status.get("paused", False))
        current_idx = int(status.get("current_step_index", -1))

        if running:
            target_row = current_idx
            if target_row >= 0:
                self._program_active_row = target_row
        elif self._program_anchor_row >= 0:
            target_row = self._program_anchor_row
        elif self._program_active_row >= 0:
            target_row = self._program_active_row
        else:
            target_row = 0

        target_row = max(0, min(target_row, rows - 1))
        if paused and self._program_active_row >= 0:
            target_row = max(0, min(self._program_active_row, rows - 1))

        if not force and target_row == self._program_highlight_row:
            return

        old_row = self._program_highlight_row
        if old_row >= 0 and old_row != target_row:
            self._set_program_row_highlight(old_row, None)

        self._set_program_row_highlight(target_row, QColor("#fff3bf"))
        self._program_highlight_row = target_row

    def _refresh_record_table(self) -> None:
        points = self.controller.get_record_points()
        self.record_table.setRowCount(0)
        for p in points[-500:]:
            row = self.record_table.rowCount()
            self.record_table.insertRow(row)
            vals = [f"{p.t_s:.3f}", *[f"{v:.3f}" for v in p.joints_deg], ""]
            for i, txt in enumerate(vals):
                self.record_table.setItem(row, i, QTableWidgetItem(txt))

    def _rebuild_teach_live_log(self) -> None:
        points = self.controller.get_record_points()
        self.teach_live_log.clear()
        for p in points:
            line = f"t={p.t_s:.3f}s, joints={', '.join(f'{v:.3f}' for v in p.joints_deg)}"
            self.teach_live_log.appendPlainText(line)
        self._last_stream_points_len = len(points)

    def _set_text_if_changed(self, key: str, widget: QLabel, text: str) -> None:
        if self._last_ui_state.get(key) == text:
            return
        widget.setText(text)
        self._last_ui_state[key] = text

    def _mark_step(self, label: QLabel, ok: bool, wait_text: str = "WAIT") -> None:
        label.setText("OK" if ok else wait_text)

    def _refresh_mode_debug(self, snap, model_status: Dict[str, object]) -> None:
        self._mark_step(self.lbl_step1, bool(snap.connected))
        self._mark_step(self.lbl_step2, self.controller.is_syncing())
        self._mark_step(self.lbl_step3, bool(snap.enabled))
        self._mark_step(self.lbl_step4, bool(model_status.get("loaded", False)))
        self._mark_step(self.lbl_step5, int(snap.mode) == 5)
        loop_running = any(abs(v) > 0.02 for v in snap.currents_a)
        self._mark_step(self.lbl_step6, loop_running)
        summary = (
            f"Kp2={self.edit_kp._spins[1].value():.3f}, "  # type: ignore[attr-defined]
            f"Kd2={self.edit_kd._spins[1].value():.3f}, "  # type: ignore[attr-defined]
            f"I_lim={self.spn_current_limit.value():.2f}A"
        )
        self._set_text_if_changed("mode_summary", self.lbl_mode_summary, summary)

    def _refresh_state(self) -> None:
        try:
            snap = self.controller.state.snapshot()
            model_status = self.controller.get_model_status()
            for i in range(6):
                self._set_text_if_changed(f"joint_{i}", self.joint_labels[i], f"{snap.joints_deg[i]:.3f}")

            self._set_text_if_changed("conn", self.lbl_conn, "Connected" if snap.connected else "Disconnected")
            self._set_text_if_changed("enabled", self.lbl_enabled, "ON" if snap.enabled else "OFF")
            mode_name_fn = getattr(self.controller, "cmdmode_name", None)
            if callable(mode_name_fn):
                mode_name = str(mode_name_fn(int(snap.mode)))
            else:
                mode_name = {1: "SEQ_POINT", 2: "INT_POINT", 3: "CONT_TRAJ", 4: "MOTOR_TUNE", 5: "COMP_CURRENT"}.get(
                    int(snap.mode), "UNKNOWN"
                )
            self._set_text_if_changed("mode", self.lbl_mode, f"{snap.mode} ({mode_name})")
            self._set_text_if_changed("txrx", self.lbl_txrx, f"{snap.tx_count}/{snap.rx_count}")
            self._set_text_if_changed("last_line", self.lbl_last_line, snap.last_line[:180])
            self._set_text_if_changed("currents", self.lbl_currents, ", ".join([f"{v:.2f}" for v in snap.currents_a]))

            self._set_text_if_changed("top_status", self.lbl_top_status, "Connected" if snap.connected else "Disconnected")
            self._set_text_if_changed("top_mode", self.lbl_top_mode, f"Mode: {snap.mode} ({mode_name})")
            model_loaded = bool(model_status.get("loaded", False))
            model_text = "Model: Loaded" if model_loaded else "Model: Failed"
            self._set_text_if_changed("top_model", self.lbl_top_model, model_text)
            model_tip = str(model_status.get("path", "")) if model_loaded else str(model_status.get("error", ""))
            self.lbl_top_model.setToolTip(model_tip)
            sync_text = "Sync: ON" if self.controller.is_syncing() else "Sync: OFF"
            self._set_text_if_changed("sync", self.lbl_sync, sync_text)

            if len(snap.alarms) < self._last_alarm_count:
                self.event_log.setPlainText("\n".join(snap.alarms[-500:]))
                self._last_alarm_count = len(snap.alarms)
            elif len(snap.alarms) > self._last_alarm_count:
                new_lines = snap.alarms[self._last_alarm_count :]
                for line in new_lines:
                    self.event_log.appendPlainText(line)
                self.event_log.verticalScrollBar().setValue(self.event_log.verticalScrollBar().maximum())
                self._last_alarm_count = len(snap.alarms)

            point_count = self.controller.get_record_point_count()
            if point_count < self._last_stream_points_len:
                self._last_stream_points_len = 0
            if point_count > self._last_stream_points_len:
                new_points = self.controller.get_record_points_slice(self._last_stream_points_len, point_count)
                for p in new_points:
                    line = f"t={p.t_s:.3f}s, joints={', '.join(f'{v:.3f}' for v in p.joints_deg)}"
                    self.teach_live_log.appendPlainText(line)
                self._last_stream_points_len = point_count

            prog_status = self.controller.get_program_status()
            if bool(prog_status.get("running", False)):
                if bool(prog_status.get("paused", False)):
                    self._pause_state = True
                    self.btn_program_pause.setText("Resume")
                else:
                    self._pause_state = False
                    self.btn_program_pause.setText("Pause")
            elif self._pause_state:
                self._pause_state = False
                self.btn_program_pause.setText("Pause")

            self._refresh_program_highlight()
            self._refresh_mode_debug(snap, model_status)
        except Exception as exc:
            msg = f"ui refresh: {exc}"
            if self._last_ui_state.get("refresh_error") != msg:
                self.controller.state.add_alarm(msg)
                self._last_ui_state["refresh_error"] = msg

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self._contact_press_timer.stop()
            self._contact_hide_timer.stop()
            self._hide_contact_popover(force=True)
        except Exception:
            pass
        try:
            self.console_widget.dispose()
        except Exception:
            pass
        try:
            self.terminal_widget.dispose()
        except Exception:
            pass
        try:
            self.rviz_widget.dispose()
        except Exception:
            pass
        try:
            self.controller.shutdown()
        except Exception:
            pass
        event.accept()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        try:
            if self._contact_popover is not None and self._contact_popover.isVisible():
                self._update_contact_popover_position()
        except Exception:
            pass
