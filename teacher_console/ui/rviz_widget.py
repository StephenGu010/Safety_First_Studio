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

        self.edt_ros_setup = QLineEdit()
        self.edt_ws_setup = QLineEdit()
        self.edt_rsp_cmd = QLineEdit()
        self.edt_rviz_cmd = QLineEdit()
        self.edt_rviz_cfg = QLineEdit()
        self.btn_pick_rviz_cfg = QPushButton("Browse RViz Config")
        self.lbl_urdf = QLabel("-")
        self.edt_joint_names = QLineEdit()
        self.edt_joint_names.setPlaceholderText("joint1,joint2,joint3,joint4,joint5,joint6")

        cfg_grid.addWidget(QLabel("ROS setup"), 0, 0)
        cfg_grid.addWidget(self.edt_ros_setup, 0, 1, 1, 2)
        cfg_grid.addWidget(QLabel("Workspace setup"), 1, 0)
        cfg_grid.addWidget(self.edt_ws_setup, 1, 1, 1, 2)
        cfg_grid.addWidget(QLabel("RSP command"), 2, 0)
        cfg_grid.addWidget(self.edt_rsp_cmd, 2, 1, 1, 2)
        cfg_grid.addWidget(QLabel("RViz command"), 3, 0)
        cfg_grid.addWidget(self.edt_rviz_cmd, 3, 1, 1, 2)
        cfg_grid.addWidget(QLabel("RViz config path"), 4, 0)
        cfg_grid.addWidget(self.edt_rviz_cfg, 4, 1)
        cfg_grid.addWidget(self.btn_pick_rviz_cfg, 4, 2)
        cfg_grid.addWidget(QLabel("URDF"), 5, 0)
        cfg_grid.addWidget(self.lbl_urdf, 5, 1, 1, 2)
        cfg_grid.addWidget(QLabel("Joint names"), 6, 0)
        cfg_grid.addWidget(self.edt_joint_names, 6, 1, 1, 2)

        ctl_box = QGroupBox("RViz Controls")
        ctl_row = QHBoxLayout(ctl_box)
        self.btn_auto_cfg = QPushButton("Auto Configure from URDF")
        self.btn_start = QPushButton("Start RViz Stack")
        self.btn_stop = QPushButton("Stop RViz Stack")
        self.btn_save_cfg = QPushButton("Save Config")
        self.btn_preflight = QPushButton("Preflight Check")
        self.btn_save_profile = QPushButton("Save Profile As...")
        self.btn_load_profile = QPushButton("Load Profile...")
        self.lbl_mode = QLabel("Config Mode: CUSTOM")
        self.lbl_bridge = QLabel("Bridge: OFF")
        self.lbl_rsp = QLabel("RSP: OFF")
        self.lbl_rviz = QLabel("RViz: OFF")
        ctl_row.addWidget(self.btn_auto_cfg)
        ctl_row.addWidget(self.btn_start)
        ctl_row.addWidget(self.btn_stop)
        ctl_row.addWidget(self.btn_save_cfg)
        ctl_row.addWidget(self.btn_preflight)
        ctl_row.addWidget(self.btn_save_profile)
        ctl_row.addWidget(self.btn_load_profile)
        ctl_row.addStretch(1)
        ctl_row.addWidget(self.lbl_mode)
        ctl_row.addWidget(self.lbl_bridge)
        ctl_row.addWidget(self.lbl_rsp)
        ctl_row.addWidget(self.lbl_rviz)

        self.lbl_error_summary = QLabel("Last error: -")
        self.lbl_error_summary.setObjectName("rvizErrorSummary")

        log_box = QGroupBox("RViz Log")
        log_layout = QVBoxLayout(log_box)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("rvizLog")
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Runtime logs from bridge / robot_state_publisher / rviz...")
        self.log_view.setMaximumBlockCount(25000)
        log_layout.addWidget(self.log_view)

        root.addWidget(cfg_box)
        root.addWidget(ctl_box)
        root.addWidget(self.lbl_error_summary)
        root.addWidget(log_box, 1)

        self.btn_pick_rviz_cfg.clicked.connect(self._on_pick_rviz_config)
        self.btn_save_cfg.clicked.connect(self._on_save_config)
        self.btn_start.clicked.connect(self._on_start_stack)
        self.btn_stop.clicked.connect(self._on_stop_stack)
        self.btn_preflight.clicked.connect(self._on_preflight)
        self.btn_save_profile.clicked.connect(self._on_save_profile)
        self.btn_load_profile.clicked.connect(self._on_load_profile)
        self.btn_auto_cfg.clicked.connect(self._on_auto_config)

        for edt in (
            self.edt_ros_setup,
            self.edt_ws_setup,
            self.edt_rsp_cmd,
            self.edt_rviz_cmd,
            self.edt_rviz_cfg,
            self.edt_joint_names,
        ):
            edt.textEdited.connect(self._on_manual_field_edited)

    def _timestamp(self) -> str:
        return datetime.now().strftime("%H:%M:%S.%f")[:-3]

    def _append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line)
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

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

    def _on_manual_field_edited(self, _text: str) -> None:
        self._mark_custom()

    def _load_from_config(self) -> None:
        rviz_cfg = self.controller.config.get("rviz", {})

        self._suspend_mark_custom = True
        try:
            self.edt_ros_setup.setText(str(rviz_cfg.get("ros_setup_cmd", "")))
            self.edt_ws_setup.setText(str(rviz_cfg.get("workspace_setup_cmd", "")))
            self.edt_rsp_cmd.setText(str(rviz_cfg.get("rsp_cmd_template", "")))
            self.edt_rviz_cmd.setText(str(rviz_cfg.get("rviz_cmd_template", "")))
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
        finally:
            self._suspend_mark_custom = False

    def _parse_joint_names(self) -> list[str]:
        raw = self.edt_joint_names.text().strip()
        if not raw:
            return []
        names = [v.strip() for v in raw.replace(";", ",").split(",") if v.strip()]
        return names

    def _apply_to_config(self, save: bool, mark_custom: bool = False) -> None:
        rviz_cfg = self.controller.config.setdefault("rviz", {})
        rviz_cfg["ros_setup_cmd"] = self.edt_ros_setup.text().strip()
        rviz_cfg["workspace_setup_cmd"] = self.edt_ws_setup.text().strip()
        rviz_cfg["rsp_cmd_template"] = self.edt_rsp_cmd.text().strip()
        rviz_cfg["rviz_cmd_template"] = self.edt_rviz_cmd.text().strip()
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
                    "rsp_cmd_template": self.edt_rsp_cmd.text().strip(),
                    "rviz_cmd_template": self.edt_rviz_cmd.text().strip(),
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
                self.edt_rsp_cmd.setText(str(rviz.get("rsp_cmd_template", "")))
                self.edt_rviz_cmd.setText(str(rviz.get("rviz_cmd_template", "")))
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
            name = str(chk.get("name", "check"))
            detail = str(chk.get("detail", ""))
            hint = str(chk.get("hint", "")).strip()
            suffix = f" | hint: {hint}" if hint else ""
            self.output_line.emit(f"{self._timestamp()} [{'OK' if ok else 'FAIL'}] {name}: {detail}{suffix}")

    def _on_preflight(self) -> None:
        try:
            self._apply_to_config(save=False)
            result = self.controller.run_rviz_preflight()
            checks = result.get("checks", [])
            self._render_preflight_checks(checks)
            if bool(result.get("ok", False)):
                QMessageBox.information(self, "Preflight", "RViz preflight passed")
            else:
                QMessageBox.warning(self, "Preflight", "RViz preflight has failures. See RViz Log.")
        except Exception as exc:
            QMessageBox.critical(self, "Preflight Failed", str(exc))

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

            err = str(status.get("last_error", "")).strip()
            src = str(status.get("last_error_source", "")).strip()
            if err:
                self.lbl_error_summary.setText(f"Last error ({src or 'runtime'}): {err}")
                self.lbl_error_summary.setToolTip(err)
            else:
                self.lbl_error_summary.setText("Last error: -")
                self.lbl_error_summary.setToolTip("")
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
