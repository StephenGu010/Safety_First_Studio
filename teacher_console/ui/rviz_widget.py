from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.app_controller import AppController


class RvizWidget(QWidget):
    output_line = Signal(str)

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._suspend_mark_custom = False
        self._build_ui()
        self._load_from_config()
        self.output_line.connect(self._append_log)
        self.controller.set_rviz_output_callback(self._on_runtime_output)

        self._timer = QTimer(self)
        self._timer.setInterval(600)
        self._timer.timeout.connect(self.refresh_status)
        self._timer.start()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        cfg_box = QGroupBox("RViz Runtime Config")
        cfg_grid = QGridLayout(cfg_box)
        cfg_grid.setHorizontalSpacing(8)
        cfg_grid.setVerticalSpacing(8)

        self.edt_ros_setup = QLineEdit()
        self.edt_ws_setup = QLineEdit()
        self.edt_rsp_cmd = QPlainTextEdit()
        self.edt_rsp_cmd.setObjectName("rvizCmdEditor")
        self.edt_rsp_cmd.setFixedHeight(72)
        self.edt_rviz_cmd = QPlainTextEdit()
        self.edt_rviz_cmd.setObjectName("rvizCmdEditor")
        self.edt_rviz_cmd.setFixedHeight(58)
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
        self.btn_diag_env = QPushButton("Diagnose ROS Env")
        self.btn_apply_suggestions = QPushButton("Apply Suggestions (Session)")
        self.btn_preflight = QPushButton("Preflight Check")
        self.btn_start = QPushButton("Start RViz Stack")
        self.btn_stop = QPushButton("Stop RViz Stack")
        self.btn_save_cfg = QPushButton("Save Config")
        self.btn_save_profile = QPushButton("Save Profile As...")
        self.btn_load_profile = QPushButton("Load Profile...")

        for w in (self.btn_auto_cfg, self.btn_diag_env, self.btn_apply_suggestions, self.btn_preflight):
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

        self.btn_pick_rviz_cfg.clicked.connect(self._on_pick_rviz_config)
        self.btn_save_cfg.clicked.connect(self._on_save_config)
        self.btn_start.clicked.connect(self._on_start_stack)
        self.btn_stop.clicked.connect(self._on_stop_stack)
        self.btn_preflight.clicked.connect(self._on_preflight)
        self.btn_save_profile.clicked.connect(self._on_save_profile)
        self.btn_load_profile.clicked.connect(self._on_load_profile)
        self.btn_auto_cfg.clicked.connect(self._on_auto_config)
        self.btn_diag_env.clicked.connect(self._on_diagnose_env)
        self.btn_apply_suggestions.clicked.connect(self._on_apply_suggestions)

        self.edt_ros_setup.textEdited.connect(self._on_manual_field_edited)
        self.edt_ws_setup.textEdited.connect(self._on_manual_field_edited)
        self.edt_rviz_cfg.textEdited.connect(self._on_manual_field_edited)
        self.edt_joint_names.textEdited.connect(self._on_manual_field_edited)
        self.edt_rsp_cmd.textChanged.connect(self._on_manual_field_edited)
        self.edt_rviz_cmd.textChanged.connect(self._on_manual_field_edited)

    def _timestamp(self) -> str:
        return datetime.now().strftime("%H:%M:%S.%f")[:-3]

    def _append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line)
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _append_summary(self, line: str) -> None:
        self.err_view.appendPlainText(line)
        bar = self.err_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _set_summary_text(self, text: str) -> None:
        self.err_view.setPlainText(text.strip() if text.strip() else "Last error: -")

    def _on_runtime_output(self, line: str) -> None:
        self.output_line.emit(f"{self._timestamp()} {line}")

    def _set_mode(self, mode: str, save: bool = False) -> None:
        normalized = str(mode).strip().lower()
        if normalized not in ("auto", "custom"):
            normalized = "custom"
        rviz_cfg = self.controller.config.setdefault("rviz", {})
        rviz_cfg["mode"] = normalized
        self.lbl_mode.setText(f"Config Mode: {normalized.upper()}")
        if save:
            self.controller.save_config()

    def _mark_custom(self) -> None:
        if self._suspend_mark_custom:
            return
        self._set_mode("custom", save=False)

    def _on_manual_field_edited(self, *_args) -> None:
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
        self.lbl_env_mode.setText(f"Env Mode: {mode_text}")
        self.lbl_distro.setText(f"Detected Distro: {distro_text}")
        self.lbl_bridge_py.setText(f"Bridge Python: {py_text}")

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

        self._suspend_mark_custom = True
        try:
            self.edt_ros_setup.setText(str(rviz_cfg.get("ros_setup_cmd", "")))
            self.edt_ws_setup.setText(str(rviz_cfg.get("workspace_setup_cmd", "")))
            self.edt_rsp_cmd.setPlainText(str(rviz_cfg.get("rsp_cmd_template", "")))
            self.edt_rviz_cmd.setPlainText(str(rviz_cfg.get("rviz_cmd_template", "")))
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
        rviz_cfg["rsp_cmd_template"] = self.edt_rsp_cmd.toPlainText().strip()
        rviz_cfg["rviz_cmd_template"] = self.edt_rviz_cmd.toPlainText().strip()
        rviz_cfg["rviz_config_path"] = self.edt_rviz_cfg.text().strip()
        rviz_cfg["joint_names"] = self._parse_joint_names()
        if mark_custom:
            rviz_cfg["mode"] = "custom"
            self.lbl_mode.setText("Config Mode: CUSTOM")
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
                    "rsp_cmd_template": self.edt_rsp_cmd.toPlainText().strip(),
                    "rviz_cmd_template": self.edt_rviz_cmd.toPlainText().strip(),
                    "rviz_config_path": self.edt_rviz_cfg.text().strip(),
                    "joint_names": self._parse_joint_names(),
                    "mode": str(self.controller.config.get("rviz", {}).get("mode", "custom")),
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
                self.edt_rsp_cmd.setPlainText(str(rviz.get("rsp_cmd_template", "")))
                self.edt_rviz_cmd.setPlainText(str(rviz.get("rviz_cmd_template", "")))
                self.edt_rviz_cfg.setText(str(rviz.get("rviz_config_path", "")))
                names = rviz.get("joint_names", [])
                if isinstance(names, list):
                    self.edt_joint_names.setText(",".join([str(v).strip() for v in names if str(v).strip()]))
                mode = str(rviz.get("mode", "custom"))
                self._set_mode(mode, save=False)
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
        self._set_summary_text("\n".join(lines) if lines else "Last error: -")

    def _on_preflight(self) -> None:
        try:
            self._apply_to_config(save=False)
            result = self.controller.run_rviz_preflight()
            checks = result.get("checks", [])
            self._render_preflight_checks(checks)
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
        except Exception as exc:
            QMessageBox.critical(self, "Preflight Failed", str(exc))

    def _on_diagnose_env(self) -> None:
        try:
            self._apply_to_config(save=False)
            detection = self.controller.detect_ros_environment()
            self._render_env_detection(detection)
            can_launch = bool(detection.get("can_launch", False))
            if can_launch:
                QMessageBox.information(self, "Diagnose ROS Env", "ROS environment is ready for RViz startup.")
            else:
                QMessageBox.warning(self, "Diagnose ROS Env", "ROS environment is not ready. Check RViz Log for details.")
        except Exception as exc:
            QMessageBox.critical(self, "Diagnose ROS Env Failed", str(exc))

    def _on_apply_suggestions(self) -> None:
        try:
            self._apply_to_config(save=False)
            payload = self.controller.suggest_rviz_env_fixes(apply_session=True, persist=False)
            detection = payload.get("detection", {})
            if isinstance(detection, dict):
                self._render_env_detection(detection)
            applied = payload.get("applied_session", {})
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
        except Exception as exc:
            QMessageBox.critical(self, "Apply Suggestions Failed", str(exc))

    def _on_auto_config(self) -> None:
        try:
            payload = self.controller.auto_configure_rviz_from_urdf(overwrite=True, backup=True)
            self._load_from_config()
            self.output_line.emit(f"{self._timestamp()} [UI] rviz auto-config success")
            self.output_line.emit(f"{self._timestamp()} [UI] urdf: {payload.get('urdf_path', '-')}")
            self.output_line.emit(f"{self._timestamp()} [UI] generated rviz: {payload.get('generated_rviz_config_path', '-')}")
            backup_path = str(payload.get("backup_profile_path", "")).strip()
            if backup_path:
                self.output_line.emit(f"{self._timestamp()} [UI] backup profile: {backup_path}")
            checks = payload.get("preflight_checks", [])
            if isinstance(checks, list) and checks:
                self._render_preflight_checks(checks)
                self._render_preflight_summary(checks)
            detection = self.controller.detect_ros_environment()
            self._render_env_detection(detection)
            if bool(payload.get("preflight_ok", True)):
                QMessageBox.information(self, "Auto Configure", "Auto configure completed. You can Start RViz Stack now.")
            else:
                QMessageBox.warning(self, "Auto Configure", "Auto configure completed but preflight has failures. Check RViz Log.")
        except Exception as exc:
            QMessageBox.critical(self, "Auto Configure Failed", str(exc))

    def _on_start_stack(self) -> None:
        try:
            self._apply_to_config(save=False)
            rviz_cfg_path = self.edt_rviz_cfg.text().strip()
            if not rviz_cfg_path:
                raise RuntimeError("RViz config path is required")
            if not Path(rviz_cfg_path).expanduser().exists():
                raise FileNotFoundError(f"rviz config not found: {rviz_cfg_path}")
            payload = self.controller.start_rviz_stack()
            joint_names = payload.get("joint_names", [])
            self.edt_joint_names.setText(",".join([str(v) for v in joint_names]))
            self.lbl_urdf.setText(str(payload.get("urdf_path", "-")))
            detection = payload.get("detection", {})
            if isinstance(detection, dict):
                self._render_env_detection(detection)
            report_path = str(payload.get("report_path", "")).strip()
            if report_path:
                self.output_line.emit(f"{self._timestamp()} [START] preflight report: {report_path}")
            bridge_python_cmd = str(payload.get("bridge_python_cmd", "")).strip()
            if bridge_python_cmd:
                self._set_env_labels(
                    env_mode=self.lbl_env_mode.text().replace("Env Mode: ", ""),
                    detected_distro=self.lbl_distro.text().replace("Detected Distro: ", ""),
                    bridge_python_cmd=bridge_python_cmd,
                )
            runtime_urdf_path = str(payload.get("runtime_urdf_path", "")).strip()
            rsp_params_file = str(payload.get("rsp_params_file", "")).strip()
            details = [f"runtime urdf: {runtime_urdf_path or '-'}", f"rsp params: {rsp_params_file or '-'}"]
            self._set_summary_text("RViz stack started.\n" + "\n".join(details))
            self.output_line.emit(f"{self._timestamp()} [UI] rviz stack started")
            self.refresh_status()
        except Exception as exc:
            QMessageBox.critical(self, "Start RViz Failed", str(exc))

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
            self.lbl_rsp.setText("RSP: ON" if status.get("rsp_running", False) else "RSP: OFF")
            self.lbl_rviz.setText("RViz: ON" if status.get("rviz_running", False) else "RViz: OFF")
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
                self._set_summary_text("\n".join(lines))
            elif self.err_view.toPlainText().strip().startswith("Blocking Error"):
                self._set_summary_text("Last error: -")
        except Exception:
            pass

    def dispose(self) -> None:
        try:
            self._timer.stop()
        except Exception:
            pass
        try:
            self.controller.set_rviz_output_callback(None)
        except Exception:
            pass
