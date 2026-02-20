from __future__ import annotations

from datetime import datetime
from pathlib import Path
import threading
from typing import Callable

import yaml
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.app_controller import AppController
from .gen.ui_rviz_widget import Ui_RvizWidget


class RvizWidget(QWidget):
    output_line = Signal(str)
    task_finished = Signal(int, str, object, str)
    _UI_CONTRACT = {
        "edt_ros_setup": QLineEdit,
        "edt_ws_setup": QLineEdit,
        "edt_rsp_cmd": QLineEdit,
        "edt_rviz_cmd": QLineEdit,
        "edt_rviz_cfg": QLineEdit,
        "btn_pick_rviz_cfg": QPushButton,
        "lbl_urdf": QLabel,
        "edt_joint_names": QLineEdit,
        "cmb_stack_mode": QComboBox,
        "btn_auto_cfg": QPushButton,
        "btn_calibrate_offsets": QPushButton,
        "btn_diag_env": QPushButton,
        "btn_apply_suggestions": QPushButton,
        "btn_preflight": QPushButton,
        "btn_start": QPushButton,
        "btn_stop": QPushButton,
        "btn_save_cfg": QPushButton,
        "btn_save_profile": QPushButton,
        "btn_load_profile": QPushButton,
        "lbl_mode": QLabel,
        "lbl_env_mode": QLabel,
        "lbl_distro": QLabel,
        "lbl_bridge_py": QLabel,
        "lbl_bridge": QLabel,
        "lbl_rsp": QLabel,
        "lbl_rviz": QLabel,
        "err_view": QPlainTextEdit,
        "log_view": QPlainTextEdit,
    }

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._suspend_mark_custom = False
        self._legacy_layout_used = False
        self._rviz_task_running = False
        self._pending_task_name = ""
        self._task_seq = 0
        self._ignored_task_seq = 0
        self._disposed = False
        self._task_handlers: dict[int, Callable[[object], None]] = {}
        self._build_ui()
        self._apply_editor_heights_from_config()
        self._load_from_config()
        self.output_line.connect(self._append_log)
        self.task_finished.connect(self._on_task_finished)
        self.controller.set_rviz_output_callback(self._on_runtime_output)

        self._timer = QTimer(self)
        perf_cfg = self.controller.config.get("rviz", {}).get("perf", {})
        refresh_ms = int(float((perf_cfg or {}).get("ui_status_refresh_ms", 1000)))
        self._timer.setInterval(max(250, min(refresh_ms, 5000)))
        self._timer.timeout.connect(self.refresh_status)
        self._timer.start()

    def _build_ui(self) -> None:
        allow_legacy = bool(self.controller.config.get("ui", {}).get("dev_allow_legacy_rviz_build", False))
        try:
            self._build_ui_generated()
            self._connect_signals()
        except Exception as exc:
            msg = f"Generated RViz UI init failed: {exc}"
            try:
                self.controller.append_log("ERROR", "UI", msg)
            except Exception:
                pass
            if not allow_legacy:
                raise RuntimeError(
                    f"{msg}. Fix .ui/.gen mismatch or set ui.dev_allow_legacy_rviz_build=true for temporary fallback."
                ) from exc
            self._build_ui_legacy()
            self._legacy_layout_used = True
            try:
                self.controller.append_log("WARN", "UI", "Using legacy RViz layout fallback")
            except Exception:
                pass

    def _build_ui_generated(self) -> None:
        self.ui = Ui_RvizWidget()
        self.ui.setupUi(self)
        try:
            self.ui.cfg_grid.setColumnStretch(0, 0)
            self.ui.cfg_grid.setColumnStretch(1, 2)
            self.ui.cfg_grid.setColumnStretch(2, 2)
            self.ui.cfg_grid.setColumnStretch(3, 2)
            self.ui.cfg_grid.setColumnStretch(4, 0)
        except Exception:
            pass
        self._bind_generated_widgets()
        self._apply_generated_style_names()
        self._validate_ui_contract()

    def _bind_generated_widgets(self) -> None:
        for name in self._UI_CONTRACT:
            setattr(self, name, getattr(self.ui, name))

    def _apply_generated_style_names(self) -> None:
        self.edt_rsp_cmd.setObjectName("rvizCmdEditor")
        self.edt_rviz_cmd.setObjectName("rvizCmdEditor")
        self.err_view.setObjectName("rvizErrorSummaryView")
        self.log_view.setObjectName("rvizLog")
        for lbl in (self.lbl_mode, self.lbl_env_mode, self.lbl_distro, self.lbl_bridge_py):
            lbl.setWordWrap(True)

    def _validate_ui_contract(self) -> None:
        missing: list[str] = []
        invalid: list[str] = []
        for name, expected_type in self._UI_CONTRACT.items():
            obj = getattr(self, name, None)
            if obj is None:
                missing.append(name)
                continue
            if not isinstance(obj, expected_type):
                invalid.append(f"{name} (expect {expected_type.__name__}, got {type(obj).__name__})")

        if missing or invalid:
            parts: list[str] = []
            if missing:
                parts.append(f"missing: {', '.join(missing)}")
            if invalid:
                parts.append(f"type mismatch: {', '.join(invalid)}")
            raise RuntimeError("; ".join(parts))

    def _connect_signals(self) -> None:
        self.btn_pick_rviz_cfg.clicked.connect(self._on_pick_rviz_config)
        self.btn_save_cfg.clicked.connect(self._on_save_config)
        self.btn_start.clicked.connect(self._on_start_stack)
        self.btn_stop.clicked.connect(self._on_stop_stack)
        self.btn_preflight.clicked.connect(self._on_preflight)
        self.btn_save_profile.clicked.connect(self._on_save_profile)
        self.btn_load_profile.clicked.connect(self._on_load_profile)
        self.btn_auto_cfg.clicked.connect(self._on_auto_config)
        self.btn_calibrate_offsets.clicked.connect(self._on_calibrate_offsets)
        self.btn_diag_env.clicked.connect(self._on_diagnose_env)
        self.btn_apply_suggestions.clicked.connect(self._on_apply_suggestions)
        self.cmb_stack_mode.currentIndexChanged.connect(self._on_stack_mode_changed)

        self.edt_ros_setup.textEdited.connect(self._on_manual_field_edited)
        self.edt_ws_setup.textEdited.connect(self._on_manual_field_edited)
        self.edt_rviz_cfg.textEdited.connect(self._on_manual_field_edited)
        self.edt_joint_names.textEdited.connect(self._on_manual_field_edited)
        self.edt_rsp_cmd.textEdited.connect(self._on_manual_field_edited)
        self.edt_rviz_cmd.textEdited.connect(self._on_manual_field_edited)

    def _apply_editor_heights_from_config(self) -> None:
        rviz_cfg = self.controller.config.get("rviz", {})
        single_line_mode = bool(rviz_cfg.get("ui_cmd_single_line", True))
        joint_h = max(28, int(self.edt_joint_names.sizeHint().height()))
        same_h = joint_h if single_line_mode else max(28, min(int(float(rviz_cfg.get("ui_rsp_cmd_height", joint_h))), 80))

        for edt in (self.edt_rsp_cmd, self.edt_rviz_cmd):
            edt.setMinimumHeight(same_h)
            edt.setMaximumHeight(same_h)
            edt.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _ui_async_enabled(self) -> bool:
        return bool(self.controller.config.get("rviz", {}).get("ui_async_tasks", True))

    def _set_control_buttons_enabled(self, enabled: bool) -> None:
        for btn in (
            self.btn_auto_cfg,
            self.btn_calibrate_offsets,
            self.btn_diag_env,
            self.btn_apply_suggestions,
            self.btn_preflight,
            self.btn_start,
            self.btn_stop,
            self.btn_save_cfg,
            self.btn_save_profile,
            self.btn_load_profile,
            self.btn_pick_rviz_cfg,
        ):
            btn.setEnabled(enabled)

    def _set_task_busy(self, busy: bool, task_name: str = "") -> None:
        self._rviz_task_running = bool(busy)
        self._pending_task_name = task_name if busy else ""
        self._set_control_buttons_enabled(not busy)
        if busy:
            self._set_summary_text(f"Running task: {task_name}\nPlease wait...", severity="normal")

    def _start_async_task(
        self,
        task_name: str,
        worker: Callable[[], object],
        on_success: Callable[[object], None],
    ) -> None:
        if self._rviz_task_running:
            QMessageBox.information(self, "Task Busy", f"{self._pending_task_name} is running. Please wait.")
            return

        if not self._ui_async_enabled():
            try:
                self._set_task_busy(True, task_name)
                payload = worker()
                on_success(payload)
            except Exception as exc:
                QMessageBox.critical(self, f"{task_name} Failed", str(exc))
            finally:
                self._set_task_busy(False)
            return

        self._task_seq += 1
        seq = self._task_seq
        self._task_handlers[seq] = on_success
        self._set_task_busy(True, task_name)
        self.output_line.emit(f"{self._timestamp()} [TASK] {task_name} started")

        def _runner() -> None:
            payload: object = None
            err = ""
            try:
                payload = worker()
            except Exception as exc:
                err = str(exc)
            self.task_finished.emit(seq, task_name, payload, err)

        threading.Thread(target=_runner, daemon=True).start()

    def _on_task_finished(self, seq: int, task_name: str, payload: object, err: str) -> None:
        handler = self._task_handlers.pop(seq, None)
        if self._disposed or seq <= self._ignored_task_seq:
            if seq == self._task_seq:
                self._set_task_busy(False)
            return
        if seq != self._task_seq:
            return

        self._set_task_busy(False)
        if err:
            self.output_line.emit(f"{self._timestamp()} [TASK][ERR] {task_name}: {err}")
            QMessageBox.critical(self, f"{task_name} Failed", err)
            return

        try:
            if handler:
                handler(payload)
            self.output_line.emit(f"{self._timestamp()} [TASK] {task_name} finished")
        except Exception as exc:
            QMessageBox.critical(self, f"{task_name} Failed", str(exc))

    def _build_ui_legacy(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        cfg_box = QGroupBox("RViz Runtime Config")
        cfg_grid = QGridLayout(cfg_box)
        cfg_grid.setHorizontalSpacing(8)
        cfg_grid.setVerticalSpacing(8)

        self.edt_ros_setup = QLineEdit()
        self.edt_ws_setup = QLineEdit()
        self.edt_rsp_cmd = QLineEdit()
        self.edt_rsp_cmd.setObjectName("rvizCmdEditor")
        self.edt_rviz_cmd = QLineEdit()
        self.edt_rviz_cmd.setObjectName("rvizCmdEditor")
        self.edt_rviz_cfg = QLineEdit()
        self.btn_pick_rviz_cfg = QPushButton("Browse RViz Config")
        self.lbl_urdf = QLabel("-")
        self.lbl_urdf.setWordWrap(True)
        self.edt_joint_names = QLineEdit()
        self.edt_joint_names.setPlaceholderText("joint1,joint2,joint3,joint4,joint5,joint6")

        cfg_grid.addWidget(QLabel("ROS setup"), 0, 0)
        cfg_grid.addWidget(self.edt_ros_setup, 0, 1, 1, 3)
        cfg_grid.addWidget(QLabel("Workspace setup"), 1, 0)
        cfg_grid.addWidget(self.edt_ws_setup, 1, 1, 1, 3)
        cfg_grid.addWidget(QLabel("RSP command"), 2, 0)
        cfg_grid.addWidget(self.edt_rsp_cmd, 2, 1, 1, 3)
        cfg_grid.addWidget(QLabel("RViz command"), 3, 0)
        cfg_grid.addWidget(self.edt_rviz_cmd, 3, 1, 1, 3)
        cfg_grid.addWidget(QLabel("RViz config path"), 4, 0)
        cfg_grid.addWidget(self.edt_rviz_cfg, 4, 1, 1, 2)
        cfg_grid.addWidget(self.btn_pick_rviz_cfg, 4, 3)
        cfg_grid.addWidget(QLabel("URDF"), 5, 0)
        cfg_grid.addWidget(self.lbl_urdf, 5, 1, 1, 3)
        cfg_grid.addWidget(QLabel("Joint names"), 6, 0)
        cfg_grid.addWidget(self.edt_joint_names, 6, 1, 1, 3)

        ctl_box = QGroupBox("RViz Controls")
        ctl_root = QVBoxLayout(ctl_box)
        ctl_root.setSpacing(8)

        row_top = QHBoxLayout()
        row_bottom = QHBoxLayout()
        row_status = QHBoxLayout()

        self.btn_auto_cfg = QPushButton("Auto Configure from URDF")
        self.btn_calibrate_offsets = QPushButton("Calibrate 6-DOF Offsets")
        self.btn_diag_env = QPushButton("Diagnose ROS Env")
        self.btn_apply_suggestions = QPushButton("Apply Suggestions (Session)")
        self.btn_preflight = QPushButton("Preflight Check")
        self.cmb_stack_mode = QComboBox()
        self.cmb_stack_mode.addItems(["Auto", "RViz", "MoveIt"])
        self.btn_start = QPushButton("Start RViz Stack")
        self.btn_stop = QPushButton("Stop RViz Stack")
        self.btn_save_cfg = QPushButton("Save Config")
        self.btn_save_profile = QPushButton("Save Profile As...")
        self.btn_load_profile = QPushButton("Load Profile...")

        row_top.addWidget(QLabel("Stack Mode"))
        row_top.addWidget(self.cmb_stack_mode)
        for w in (
            self.btn_auto_cfg,
            self.btn_calibrate_offsets,
            self.btn_diag_env,
            self.btn_apply_suggestions,
            self.btn_preflight,
        ):
            row_top.addWidget(w)
        row_top.addStretch(1)

        for w in (self.btn_start, self.btn_stop, self.btn_save_cfg, self.btn_save_profile, self.btn_load_profile):
            row_bottom.addWidget(w)
        row_bottom.addStretch(1)

        self.lbl_mode = QLabel("Config Mode: CUSTOM")
        self.lbl_env_mode = QLabel("Env Mode: -")
        self.lbl_distro = QLabel("Detected Distro: -")
        self.lbl_bridge_py = QLabel("Bridge Python: -")
        self.lbl_bridge = QLabel("Bridge: OFF")
        self.lbl_rsp = QLabel("RSP: OFF")
        self.lbl_rviz = QLabel("RViz: OFF")
        for lbl in (self.lbl_mode, self.lbl_env_mode, self.lbl_distro, self.lbl_bridge_py):
            lbl.setWordWrap(True)
        for w in (
            self.lbl_mode,
            self.lbl_env_mode,
            self.lbl_distro,
            self.lbl_bridge_py,
            self.lbl_bridge,
            self.lbl_rsp,
            self.lbl_rviz,
        ):
            row_status.addWidget(w)
        row_status.addStretch(1)

        ctl_root.addLayout(row_top)
        ctl_root.addLayout(row_bottom)
        ctl_root.addLayout(row_status)

        summary_box = QGroupBox("Blocking / Warning Summary")
        summary_layout = QVBoxLayout(summary_box)
        self.err_view = QPlainTextEdit()
        self.err_view.setObjectName("rvizErrorSummaryView")
        self.err_view.setReadOnly(True)
        self.err_view.setMaximumBlockCount(300)
        self.err_view.setMinimumHeight(110)
        self.err_view.setPlaceholderText("Latest preflight/runtime errors and suggested actions...")
        summary_layout.addWidget(self.err_view)

        log_box = QGroupBox("RViz Log")
        log_layout = QVBoxLayout(log_box)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("rvizLog")
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Runtime logs from bridge / robot_state_publisher / rviz...")
        self.log_view.setMaximumBlockCount(25000)
        self.log_view.setMinimumHeight(280)
        log_layout.addWidget(self.log_view)

        root.addWidget(cfg_box)
        root.addWidget(ctl_box)
        root.addWidget(summary_box)
        root.addWidget(log_box, 1)

        self._connect_signals()

    def _timestamp(self) -> str:
        return datetime.now().strftime("%H:%M:%S.%f")[:-3]

    @staticmethod
    def _format_deg_vec(values: list[float], digits: int = 3) -> str:
        return ",".join([f"{float(v):.{digits}f}" for v in values[:6]])

    @staticmethod
    def _parse_deg_vec6(text: str, field_name: str) -> list[float]:
        chunks = [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]
        if len(chunks) != 6:
            raise ValueError(f"{field_name} requires 6 values, got {len(chunks)}")
        vals: list[float] = []
        for idx, raw in enumerate(chunks):
            try:
                vals.append(float(raw))
            except Exception as exc:
                raise ValueError(f"{field_name}[{idx}] is invalid: {raw!r}") from exc
        return vals

    def _append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line)
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _append_summary(self, line: str) -> None:
        self.err_view.appendPlainText(line)
        bar = self.err_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _set_summary_text(self, text: str, severity: str = "normal") -> None:
        normalized = str(severity).strip().lower()
        if normalized not in ("normal", "warning", "error"):
            normalized = "normal"
        self.err_view.setProperty("summarySeverity", normalized)
        style = self.err_view.style()
        if style is not None:
            style.unpolish(self.err_view)
            style.polish(self.err_view)
        self.err_view.setPlainText(text.strip() if text.strip() else "Last error: -")

    def _on_runtime_output(self, line: str) -> None:
        self.output_line.emit(f"{self._timestamp()} {line}")

    def _set_mode(self, mode: str, save: bool = False) -> None:
        normalized = str(mode).strip().lower()
        if normalized not in ("auto", "custom"):
            normalized = "custom"
        rviz_cfg = self.controller.config.setdefault("rviz", {})
        rviz_cfg["mode"] = normalized
        self._update_mode_label()
        if save:
            self.controller.save_config()

    def _current_stack_mode(self) -> str:
        text = self.cmb_stack_mode.currentText().strip().lower()
        if text not in ("auto", "rviz", "moveit"):
            return "auto"
        return text

    def _set_stack_mode(self, mode: str, save: bool = False) -> None:
        normalized = str(mode).strip().lower()
        if normalized not in ("auto", "rviz", "moveit"):
            normalized = "auto"
        idx_map = {"auto": 0, "rviz": 1, "moveit": 2}
        self.cmb_stack_mode.setCurrentIndex(idx_map[normalized])
        rviz_cfg = self.controller.config.setdefault("rviz", {})
        rviz_cfg["stack_mode"] = normalized
        self._update_mode_label()
        if save:
            self.controller.save_config()

    def _update_mode_label(self) -> None:
        cfg_mode = str(self.controller.config.get("rviz", {}).get("mode", "custom")).strip().upper() or "CUSTOM"
        stack_mode = self._current_stack_mode().upper()
        self.lbl_mode.setText(f"Config Mode: {cfg_mode} | Stack: {stack_mode}")

    def _mark_custom(self) -> None:
        if self._suspend_mark_custom:
            return
        self._set_mode("custom", save=False)

    def _on_manual_field_edited(self, *_args) -> None:
        self._mark_custom()

    def _on_stack_mode_changed(self, *_args) -> None:
        if self._suspend_mark_custom:
            return
        rviz_cfg = self.controller.config.get("rviz", {})
        mode = self._current_stack_mode()
        self._suspend_mark_custom = True
        try:
            if mode == "moveit":
                cmd = str(rviz_cfg.get("moveit_cmd_template", "")).strip() or self.edt_rviz_cmd.text().strip()
            else:
                cmd = str(rviz_cfg.get("rviz_cmd_template", "")).strip() or self.edt_rviz_cmd.text().strip()
            self.edt_rviz_cmd.setText(cmd)
        finally:
            self._suspend_mark_custom = False
        self._mark_custom()

    def _set_env_labels(
        self,
        env_mode: str = "",
        detected_distro: str = "",
        bridge_python_cmd: str = "",
    ) -> None:
        mode_text = str(env_mode or "-").strip() or "-"
        distro_text = str(detected_distro or "-").strip() or "-"
        py_text = str(bridge_python_cmd or "-").strip() or "-"
        py_show = py_text if len(py_text) <= 56 else f"...{py_text[-53:]}"
        self.lbl_env_mode.setText(f"Env Mode: {mode_text}")
        self.lbl_distro.setText(f"Detected Distro: {distro_text}")
        self.lbl_bridge_py.setText(f"Bridge Python: {py_show}")
        self.lbl_bridge_py.setToolTip(py_text)

    def _render_env_detection(self, detection: dict) -> None:
        if not isinstance(detection, dict):
            return
        env_mode = str(detection.get("env_mode", "")).strip()
        distro = str(detection.get("detected_distro", "")).strip()
        bridge_python = str(detection.get("bridge_python_cmd", "")).strip()
        self._set_env_labels(env_mode=env_mode, detected_distro=distro, bridge_python_cmd=bridge_python)

        selected_setup = str(detection.get("selected_ros_setup_cmd", "")).strip()
        can_launch = bool(detection.get("can_launch", False))
        self.output_line.emit(f"{self._timestamp()} [ENV] can_launch={can_launch} setup={selected_setup or '-'}")
        candidates = detection.get("candidates", [])
        if isinstance(candidates, list):
            for row in candidates:
                if not isinstance(row, dict):
                    continue
                line = (
                    f"{self._timestamp()} [ENV] cand distro={row.get('distro', '-') or '-'} "
                    f"ros2={bool(row.get('ros2_ok', False))} "
                    f"rviz2={bool(row.get('rviz2_ok', False))} "
                    f"rclpy={bool(row.get('rclpy_ok', False))} "
                    f"py={row.get('bridge_python_cmd', '-')}"
                )
                self.output_line.emit(line)

    def _load_from_config(self) -> None:
        rviz_cfg = self.controller.config.get("rviz", {})
        self._apply_editor_heights_from_config()

        self._suspend_mark_custom = True
        try:
            self.edt_ros_setup.setText(str(rviz_cfg.get("ros_setup_cmd", "")))
            self.edt_ws_setup.setText(str(rviz_cfg.get("workspace_setup_cmd", "")))
            self.edt_rsp_cmd.setText(str(rviz_cfg.get("rsp_cmd_template", "")))
            stack_mode = str(rviz_cfg.get("stack_mode", "auto")).strip().lower() or "auto"
            moveit_cmd = str(rviz_cfg.get("moveit_cmd_template", "")).strip()
            rviz_cmd = str(rviz_cfg.get("rviz_cmd_template", "")).strip()
            cmd_text = moveit_cmd if (stack_mode == "moveit" and moveit_cmd) else rviz_cmd
            self.edt_rviz_cmd.setText(cmd_text)
            self.edt_rviz_cfg.setText(str(rviz_cfg.get("rviz_config_path", "")))

            model_cfg = self.controller.config.get("model", {})
            raw_urdf = str(model_cfg.get("urdf_path", ""))
            resolved = self.controller.get_resolved_urdf_path() if raw_urdf else ""
            self.lbl_urdf.setText(resolved or "(not set)")

            names = rviz_cfg.get("joint_names", [])
            if isinstance(names, list) and names:
                self.edt_joint_names.setText(",".join([str(v).strip() for v in names if str(v).strip()]))
            else:
                self.edt_joint_names.setText("")

            mode = str(rviz_cfg.get("mode", "custom"))
            self._set_mode(mode, save=False)
            self._set_stack_mode(stack_mode, save=False)
            self._set_env_labels(
                env_mode=str(rviz_cfg.get("env_mode", "system_ros_subprocess")),
                detected_distro="-",
                bridge_python_cmd=str(rviz_cfg.get("python_cmd", "auto")),
            )
            self._set_summary_text("Last error: -")
        finally:
            self._suspend_mark_custom = False

    def _parse_joint_names(self) -> list[str]:
        raw = self.edt_joint_names.text().strip()
        if not raw:
            return []
        return [v.strip() for v in raw.replace(";", ",").split(",") if v.strip()]

    def _apply_to_config(self, save: bool, mark_custom: bool = False) -> None:
        rviz_cfg = self.controller.config.setdefault("rviz", {})
        rviz_cfg["ros_setup_cmd"] = self.edt_ros_setup.text().strip()
        rviz_cfg["workspace_setup_cmd"] = self.edt_ws_setup.text().strip()
        rviz_cfg["rsp_cmd_template"] = self.edt_rsp_cmd.text().strip()
        stack_mode = self._current_stack_mode()
        cmd_text = self.edt_rviz_cmd.text().strip()
        rviz_cfg["stack_mode"] = stack_mode
        if stack_mode == "moveit":
            rviz_cfg["moveit_cmd_template"] = cmd_text
        else:
            rviz_cfg["rviz_cmd_template"] = cmd_text
        rviz_cfg["rviz_config_path"] = self.edt_rviz_cfg.text().strip()
        rviz_cfg["joint_names"] = self._parse_joint_names()
        if mark_custom:
            rviz_cfg["mode"] = "custom"
            self._update_mode_label()
        if save:
            self.controller.save_config()

    def _on_pick_rviz_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select RViz Config", ".", "RViz (*.rviz)")
        if not path:
            return
        self.edt_rviz_cfg.setText(path)
        self._mark_custom()

    def _on_save_config(self) -> None:
        try:
            self._apply_to_config(save=True, mark_custom=True)
            QMessageBox.information(self, "Info", "RViz config saved")
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))

    def _on_save_profile(self) -> None:
        try:
            self._apply_to_config(save=False)
            profile_dir = str(self.controller.config.get("rviz", {}).get("profile_dir", "rviz_profiles")).strip() or "rviz_profiles"
            root = Path(self.controller.config_path).resolve().parent.parent
            dst_dir = (root / profile_dir).resolve()
            dst_dir.mkdir(parents=True, exist_ok=True)
            path, _ = QFileDialog.getSaveFileName(self, "Save RViz Profile", str(dst_dir / "profile.yaml"), "YAML (*.yaml *.yml)")
            if not path:
                return
            payload = {
                "rviz": {
                    "ros_setup_cmd": self.edt_ros_setup.text().strip(),
                    "workspace_setup_cmd": self.edt_ws_setup.text().strip(),
                    "rsp_cmd_template": self.edt_rsp_cmd.text().strip(),
                    "rviz_cmd_template": self.edt_rviz_cmd.text().strip(),
                    "moveit_cmd_template": self.edt_rviz_cmd.text().strip(),
                    "rviz_config_path": self.edt_rviz_cfg.text().strip(),
                    "joint_names": self._parse_joint_names(),
                    "mode": str(self.controller.config.get("rviz", {}).get("mode", "custom")),
                    "stack_mode": self._current_stack_mode(),
                },
                "model": {
                    "urdf_path": str(self.controller.config.get("model", {}).get("urdf_path", "")),
                },
            }
            Path(path).write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
            self.output_line.emit(f"{self._timestamp()} [UI] profile saved: {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Save Profile Failed", str(exc))

    def _on_load_profile(self) -> None:
        try:
            profile_dir = str(self.controller.config.get("rviz", {}).get("profile_dir", "rviz_profiles")).strip() or "rviz_profiles"
            root = Path(self.controller.config_path).resolve().parent.parent
            src_dir = (root / profile_dir).resolve()
            path, _ = QFileDialog.getOpenFileName(self, "Load RViz Profile", str(src_dir), "YAML (*.yaml *.yml)")
            if not path:
                return
            data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
            rviz = data.get("rviz", {}) if isinstance(data, dict) else {}
            if not isinstance(rviz, dict):
                raise ValueError("profile rviz section is invalid")

            self._suspend_mark_custom = True
            try:
                self.edt_ros_setup.setText(str(rviz.get("ros_setup_cmd", "")))
                self.edt_ws_setup.setText(str(rviz.get("workspace_setup_cmd", "")))
                self.edt_rsp_cmd.setText(str(rviz.get("rsp_cmd_template", "")))
                stack_mode = str(rviz.get("stack_mode", "auto")).strip().lower() or "auto"
                moveit_cmd = str(rviz.get("moveit_cmd_template", "")).strip()
                rviz_cmd = str(rviz.get("rviz_cmd_template", "")).strip()
                cmd_text = moveit_cmd if (stack_mode == "moveit" and moveit_cmd) else rviz_cmd
                self.edt_rviz_cmd.setText(cmd_text)
                self.edt_rviz_cfg.setText(str(rviz.get("rviz_config_path", "")))
                names = rviz.get("joint_names", [])
                if isinstance(names, list):
                    self.edt_joint_names.setText(",".join([str(v).strip() for v in names if str(v).strip()]))
                mode = str(rviz.get("mode", "custom"))
                self._set_mode(mode, save=False)
                self._set_stack_mode(stack_mode, save=False)
            finally:
                self._suspend_mark_custom = False

            self._apply_to_config(save=False)
            self.output_line.emit(f"{self._timestamp()} [UI] profile loaded: {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Load Profile Failed", str(exc))

    def _render_preflight_checks(self, checks: list[dict]) -> None:
        for chk in checks:
            ok = bool(chk.get("ok", False))
            check_id = str(chk.get("check_id", "")).strip()
            name = str(chk.get("name", "check"))
            detail = str(chk.get("detail", ""))
            hint = str(chk.get("hint", "")).strip()
            severity = str(chk.get("severity", "error")).strip().lower()
            critical = bool(chk.get("critical", False))
            cmd = str(chk.get("command", "")).strip()
            suggestion = str(chk.get("suggestion", "")).strip()
            suffix = f" | hint: {hint}" if hint else ""
            if cmd:
                suffix += f" | cmd: {cmd}"
            if suggestion:
                suffix += f" | suggestion: {suggestion}"
            head = "OK" if ok else "FAIL"
            level = severity.upper()
            blocker = "BLOCK" if critical else "WARN"
            prefix_id = f"[{check_id}] " if check_id else ""
            self.output_line.emit(
                f"{self._timestamp()} [{head}][{level}][{blocker}] {prefix_id}{name}: {detail}{suffix}"
            )

    def _render_preflight_summary(self, checks: list[dict]) -> None:
        failed: list[str] = []
        warned: list[str] = []
        for chk in checks:
            if bool(chk.get("ok", False)):
                continue
            check_id = str(chk.get("check_id", "")).strip()
            name = str(chk.get("name", "check"))
            detail = str(chk.get("detail", "")).strip()
            hint = str(chk.get("hint", "")).strip()
            cmd = str(chk.get("command", "")).strip()
            suggestion = str(chk.get("suggestion", "")).strip()
            prefix = f"[{check_id}] " if check_id else ""
            tail = f" -> {detail}" if detail else ""
            if hint:
                tail += f" | hint: {hint}"
            if suggestion:
                tail += f" | suggestion: {suggestion}"
            if cmd:
                tail += f" | cmd: {cmd}"
            line = f"{prefix}{name}{tail}"
            if bool(chk.get("critical", False)):
                failed.append(line)
            else:
                warned.append(line)

        lines: list[str] = []
        if failed:
            lines.append("Blocking Errors:")
            lines.extend([f"- {v}" for v in failed])
        if warned:
            if lines:
                lines.append("")
            lines.append("Warnings:")
            lines.extend([f"- {v}" for v in warned])
        if failed:
            severity = "error"
        elif warned:
            severity = "warning"
        else:
            severity = "normal"
        self._set_summary_text("\n".join(lines) if lines else "Last error: -", severity=severity)

    def _on_preflight(self) -> None:
        try:
            self._apply_to_config(save=False)
        except Exception as exc:
            QMessageBox.critical(self, "Preflight Failed", str(exc))
            return
        self._start_async_task("Preflight Check", self.controller.run_rviz_preflight, self._handle_preflight_result)

    def _handle_preflight_result(self, payload: object) -> None:
        result = payload if isinstance(payload, dict) else {}
        checks = result.get("checks", [])
        self._render_preflight_checks(checks if isinstance(checks, list) else [])
        self._render_preflight_summary(checks if isinstance(checks, list) else [])
        detection = result.get("detection", {})
        if isinstance(detection, dict):
            self._render_env_detection(detection)
        report_path = str(result.get("report_path", "")).strip()
        if report_path:
            self.output_line.emit(f"{self._timestamp()} [PRE] report: {report_path}")
        if bool(result.get("blocking_failed", False)):
            QMessageBox.warning(self, "Preflight", "RViz preflight has blocking failures. See RViz Log.")
        elif bool(result.get("ok", False)):
            QMessageBox.information(self, "Preflight", "RViz preflight passed")
        else:
            QMessageBox.information(self, "Preflight", "RViz preflight passed for startup, but there are warnings.")

    def _on_diagnose_env(self) -> None:
        try:
            self._apply_to_config(save=False)
        except Exception as exc:
            QMessageBox.critical(self, "Diagnose ROS Env Failed", str(exc))
            return
        self._start_async_task("Diagnose ROS Env", self.controller.detect_ros_environment, self._handle_diagnose_result)

    def _handle_diagnose_result(self, payload: object) -> None:
        detection = payload if isinstance(payload, dict) else {}
        self._render_env_detection(detection)
        can_launch = bool(detection.get("can_launch", False))
        if can_launch:
            QMessageBox.information(self, "Diagnose ROS Env", "ROS environment is ready for RViz startup.")
        else:
            QMessageBox.warning(self, "Diagnose ROS Env", "ROS environment is not ready. Check RViz Log for details.")

    def _on_apply_suggestions(self) -> None:
        try:
            self._apply_to_config(save=False)
        except Exception as exc:
            QMessageBox.critical(self, "Apply Suggestions Failed", str(exc))
            return
        self._start_async_task(
            "Apply Suggestions (Session)",
            lambda: self.controller.suggest_rviz_env_fixes(apply_session=True, persist=False),
            self._handle_apply_suggestions_result,
        )

    def _handle_apply_suggestions_result(self, payload: object) -> None:
        data = payload if isinstance(payload, dict) else {}
        detection = data.get("detection", {})
        if isinstance(detection, dict):
            self._render_env_detection(detection)
        applied = data.get("applied_session", {})
        if isinstance(applied, dict):
            ros_setup = str(applied.get("ros_setup_cmd", "")).strip()
            if ros_setup:
                self.edt_ros_setup.setText(ros_setup)
            bridge_python = str(applied.get("python_cmd", "")).strip()
            if bridge_python:
                self._set_env_labels(
                    env_mode=str(applied.get("env_mode", self.lbl_env_mode.text().replace("Env Mode: ", ""))),
                    detected_distro=str(detection.get("detected_distro", "")),
                    bridge_python_cmd=bridge_python,
                )
            self.output_line.emit(f"{self._timestamp()} [ENV] session overrides applied: {applied}")
        QMessageBox.information(
            self,
            "Apply Suggestions",
            "Session suggestions applied. They are NOT persisted until you click Save Config.",
        )

    def _on_auto_config(self) -> None:
        def _worker() -> dict:
            data = self.controller.auto_configure_rviz_from_urdf(overwrite=True, backup=True)
            data["detection"] = self.controller.detect_ros_environment()
            return data

        self._start_async_task("Auto Configure from URDF", _worker, self._handle_auto_config_result)

    def _on_calibrate_offsets(self) -> None:
        if self._rviz_task_running:
            QMessageBox.information(self, "Task Busy", f"{self._pending_task_name} is running. Please wait.")
            return

        snap = self.controller.state.snapshot()
        if not bool(snap.connected):
            QMessageBox.warning(self, "Calibration", "Serial is not connected. Connect robot and start sync first.")
            return

        measured = self.controller.get_current_joints(force_query=True)
        measured_text = self._format_deg_vec(measured, digits=3)
        model_cfg = self.controller.config.get("model", {})
        default_target = model_cfg.get("calibration_reference_pose_deg", [0, -74, 92, 0, 0, 0])

        dlg = QDialog(self)
        dlg.setWindowTitle("Calibrate 6-DOF Offsets")
        dlg.resize(860, 300)
        root = QVBoxLayout(dlg)

        grid = QGridLayout()
        lbl_measured = QLabel("Measured (serial deg)")
        lbl_target = QLabel("Target (URDF deg)")
        lbl_offsets = QLabel("Computed Offsets")
        lbl_residual = QLabel("Residual (predicted-target)")

        edt_measured = QLineEdit(measured_text)
        edt_measured.setReadOnly(True)
        edt_target = QLineEdit(self._format_deg_vec(default_target, digits=3))
        edt_offsets = QLineEdit("")
        edt_offsets.setReadOnly(True)
        edt_residual = QLineEdit("")
        edt_residual.setReadOnly(True)

        grid.addWidget(lbl_measured, 0, 0)
        grid.addWidget(edt_measured, 0, 1)
        grid.addWidget(lbl_target, 1, 0)
        grid.addWidget(edt_target, 1, 1)
        grid.addWidget(lbl_offsets, 2, 0)
        grid.addWidget(edt_offsets, 2, 1)
        grid.addWidget(lbl_residual, 3, 0)
        grid.addWidget(edt_residual, 3, 1)
        root.addLayout(grid)

        row = QHBoxLayout()
        lbl_status = QLabel("")
        lbl_status.setWordWrap(True)
        btn_recompute = QPushButton("Recompute")
        row.addWidget(lbl_status, 1)
        row.addWidget(btn_recompute)
        root.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btn_apply = buttons.button(QDialogButtonBox.StandardButton.Ok)
        btn_apply.setText("Apply & Save")
        btn_apply.setEnabled(False)
        buttons.rejected.connect(dlg.reject)
        buttons.accepted.connect(dlg.accept)
        root.addWidget(buttons)

        result_holder: dict = {}
        tol = float(model_cfg.get("calibration_tolerance_deg", 2.0))

        def _recompute() -> None:
            nonlocal result_holder
            try:
                target = self._parse_deg_vec6(edt_target.text(), "Target (URDF deg)")
                result = self.controller.compute_model_offsets_from_reference(target, measured)
                offsets = [float(v) for v in result.get("computed_offset_deg", [])]
                residual = [float(v) for v in result.get("residual_deg", [])]
                if len(offsets) != 6 or len(residual) != 6:
                    raise RuntimeError("controller returned invalid calibration vectors")
                result_holder = dict(result)
                edt_offsets.setText(self._format_deg_vec(offsets, digits=4))
                edt_residual.setText(self._format_deg_vec(residual, digits=4))
                peak = max(abs(v) for v in residual)
                mapping_ok = bool(result.get("mapping_valid", True))
                state = "PASS" if peak <= tol else "CHECK"
                mapping_text = "mapping=ok" if mapping_ok else "mapping=fallback(identity)"
                lbl_status.setText(f"Residual max={peak:.3f} deg (tol={tol:.3f}) [{state}] {mapping_text}")
                btn_apply.setEnabled(True)
            except Exception as exc:
                result_holder = {}
                edt_offsets.setText("")
                edt_residual.setText("")
                lbl_status.setText(str(exc))
                btn_apply.setEnabled(False)

        btn_recompute.clicked.connect(_recompute)
        edt_target.textChanged.connect(lambda _t: _recompute())
        _recompute()

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if not result_holder:
            QMessageBox.critical(self, "Calibration Failed", "No valid calibration result to apply.")
            return

        apply_ret = self.controller.apply_model_calibration(
            [float(v) for v in result_holder.get("computed_offset_deg", [])],
            persist=True,
        )
        self.controller.publish_current_joints_to_rviz(force_query=True)
        applied = [float(v) for v in apply_ret.get("offset_deg", [])]
        residual = [float(v) for v in result_holder.get("residual_deg", [])]
        peak = max(abs(v) for v in residual) if residual else 0.0

        summary_lines = [
            "Calibration applied.",
            f"Offset deg: {self._format_deg_vec(applied, digits=4)}",
            f"Residual deg: {self._format_deg_vec(residual, digits=4)}",
            f"Residual max={peak:.3f} deg (tol={tol:.3f})",
        ]
        self._set_summary_text(
            "\n".join(summary_lines),
            severity="normal" if peak <= tol else "warning",
        )
        self.output_line.emit(f"{self._timestamp()} [CALIB] offsets applied: {self._format_deg_vec(applied, 4)}")
        if peak <= tol:
            QMessageBox.information(self, "Calibration", "Calibration applied successfully.")
        else:
            QMessageBox.warning(
                self,
                "Calibration",
                "Calibration applied, but residual is above tolerance. Check reference pose and mapping.",
            )

    def _handle_auto_config_result(self, payload: object) -> None:
        data = payload if isinstance(payload, dict) else {}
        self._load_from_config()
        self.output_line.emit(f"{self._timestamp()} [UI] rviz auto-config success")
        self.output_line.emit(f"{self._timestamp()} [UI] urdf: {data.get('urdf_path', '-')}")
        self.output_line.emit(f"{self._timestamp()} [UI] generated rviz: {data.get('generated_rviz_config_path', '-')}")
        backup_path = str(data.get("backup_profile_path", "")).strip()
        if backup_path:
            self.output_line.emit(f"{self._timestamp()} [UI] backup profile: {backup_path}")
        checks = data.get("preflight_checks", [])
        if isinstance(checks, list) and checks:
            self._render_preflight_checks(checks)
            self._render_preflight_summary(checks)
        detection = data.get("detection", {})
        if isinstance(detection, dict):
            self._render_env_detection(detection)
        if bool(data.get("preflight_ok", True)):
            QMessageBox.information(self, "Auto Configure", "Auto configure completed. You can Start RViz Stack now.")
        else:
            QMessageBox.warning(self, "Auto Configure", "Auto configure completed but preflight has failures. Check RViz Log.")

    def _on_start_stack(self) -> None:
        try:
            self._apply_to_config(save=False)
        except Exception as exc:
            QMessageBox.critical(self, "Start RViz Failed", str(exc))
            return
        self._start_async_task("Start RViz Stack", self.controller.start_rviz_stack, self._handle_start_stack_result)

    def _handle_start_stack_result(self, payload: object) -> None:
        data = payload if isinstance(payload, dict) else {}
        joint_names = data.get("joint_names", [])
        self.edt_joint_names.setText(",".join([str(v) for v in joint_names]))
        self.lbl_urdf.setText(str(data.get("urdf_path", "-")))
        detection = data.get("detection", {})
        if isinstance(detection, dict):
            self._render_env_detection(detection)
        report_path = str(data.get("report_path", "")).strip()
        if report_path:
            self.output_line.emit(f"{self._timestamp()} [START] preflight report: {report_path}")
        bridge_python_cmd = str(data.get("bridge_python_cmd", "")).strip()
        if bridge_python_cmd:
            self._set_env_labels(
                env_mode=self.lbl_env_mode.text().replace("Env Mode: ", ""),
                detected_distro=self.lbl_distro.text().replace("Detected Distro: ", ""),
                bridge_python_cmd=bridge_python_cmd,
            )
        runtime_urdf_path = str(data.get("runtime_urdf_path", "")).strip()
        rsp_params_file = str(data.get("rsp_params_file", "")).strip()
        stack_mode = str(data.get("stack_mode", self._current_stack_mode())).strip().lower() or "auto"
        self._set_stack_mode(stack_mode, save=False)
        details = [
            f"stack mode: {stack_mode}",
            f"runtime urdf: {runtime_urdf_path or '-'}",
            f"rsp params: {rsp_params_file or '-'}",
            f"moveit cmd: {str(data.get('moveit_cmd', '')).strip() or '-'}",
        ]
        self._set_summary_text("RViz stack started.\n" + "\n".join(details), severity="normal")
        self.output_line.emit(f"{self._timestamp()} [UI] rviz stack started")
        self.refresh_status()

    def _on_stop_stack(self) -> None:
        try:
            self.controller.stop_rviz_stack()
            self.output_line.emit(f"{self._timestamp()} [UI] rviz stack stopped")
            self.refresh_status()
        except Exception as exc:
            QMessageBox.critical(self, "Stop RViz Failed", str(exc))

    def refresh_status(self) -> None:
        try:
            status = self.controller.get_rviz_status()
            self.lbl_bridge.setText("Bridge: ON" if status.get("bridge_running", False) else "Bridge: OFF")
            rsp_state = "ON" if status.get("rsp_running", False) else "OFF"
            traj_state = "ON" if status.get("traj_bridge_running", False) else "OFF"
            rviz_state = "ON" if status.get("rviz_running", False) else "OFF"
            moveit_state = "ON" if status.get("moveit_running", False) else "OFF"
            self.lbl_rsp.setText(f"RSP: {rsp_state} | Traj: {traj_state}")
            self.lbl_rviz.setText(f"RViz: {rviz_state} | MoveIt: {moveit_state}")
            self._set_env_labels(
                env_mode=str(status.get("env_mode", "system_ros_subprocess")),
                detected_distro=str(status.get("detected_distro", "")),
                bridge_python_cmd=str(status.get("bridge_python_cmd", "")),
            )

            err = str(status.get("last_error", "")).strip()
            src = str(status.get("last_error_source", "")).strip()
            if err:
                last_tail = status.get("last_log_tail", {})
                tail_text = ""
                if isinstance(last_tail, dict):
                    tail_text = str(last_tail.get(src, "")).strip()
                lines = [f"Blocking Error ({src or 'runtime'}): {err}"]
                if tail_text:
                    lines.append("")
                    lines.append("Tail:")
                    lines.append(tail_text[-500:])
                self._set_summary_text("\n".join(lines), severity="error")
            elif self.err_view.toPlainText().strip().startswith("Blocking Error"):
                self._set_summary_text("Last error: -", severity="normal")
        except Exception:
            pass

    def dispose(self) -> None:
        self._disposed = True
        self._ignored_task_seq = self._task_seq
        self._task_handlers.clear()
        try:
            self._timer.stop()
        except Exception:
            pass
        try:
            self.controller.set_rviz_output_callback(None)
        except Exception:
            pass
