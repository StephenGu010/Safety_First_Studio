from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional
import yaml

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget


def _workspace_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _resolve_path(raw: str, root: Path) -> Path:
    text = str(raw or "").strip()
    if not text:
        return root
    p = Path(text)
    if p.is_absolute():
        return p
    return (root / p).resolve()


def _apply_qss(app: QApplication, qss_path: Path) -> None:
    if not qss_path.exists():
        return
    app.setStyleSheet(qss_path.read_text(encoding="utf-8", errors="ignore"))


class _MockSerialClient:
    def __init__(self) -> None:
        self._listeners: Dict[int, Callable[[str], None]] = {}
        self._next = 1

    def register_listener(self, callback: Callable[[str], None]) -> int:
        token = self._next
        self._next += 1
        self._listeners[token] = callback
        return token

    def unregister_listener(self, token: int) -> None:
        self._listeners.pop(token, None)

    def emit_line(self, line: str) -> None:
        for cb in list(self._listeners.values()):
            try:
                cb(line)
            except Exception:
                pass


@dataclass
class _MockRvizState:
    bridge_running: bool = False
    rsp_running: bool = False
    rviz_running: bool = False
    last_error: str = ""
    last_error_source: str = ""


class MockController(QObject):
    def __init__(self, config_path: Path) -> None:
        super().__init__()
        self.config_path = str(config_path)
        self.serial_client = _MockSerialClient()
        self._terminal_cb: Optional[Callable[[str], None]] = None
        self._rviz_cb: Optional[Callable[[str], None]] = None
        self._rviz_state = _MockRvizState()
        self._mock_urdf = self._ensure_mock_urdf(config_path.parent.parent)

        self.config: Dict = {
            "serial": {"port": "COM_MOCK"},
            "model": {"urdf_path": str(self._mock_urdf)},
            "terminal": {
                "python_cmd": "python",
                "scripts_dir": str((config_path.parent.parent / "scripts").resolve()),
                "shell_cmd": "powershell",
            },
            "rviz": {
                "ros_setup_cmd": "source /opt/ros/humble/setup.bash",
                "workspace_setup_cmd": "",
                "rsp_cmd_template": "ros2 run robot_state_publisher robot_state_publisher",
                "rviz_cmd_template": "rviz2 -d '{rviz_config_path}'",
                "rviz_config_path": str((config_path.parent.parent / "ui_sandbox" / "prototypes" / "sandbox_main.ui").resolve()),
                "joint_names": ["joint1", "joint2", "joint3", "joint4", "joint5", "joint6"],
                "mode": "custom",
                "env_mode": "system_ros_subprocess",
                "python_cmd": "g:\\python311\\python.exe",
                "profile_dir": "rviz_profiles",
            },
        }

    @staticmethod
    def _ensure_mock_urdf(root: Path) -> Path:
        p = (root / "ui_sandbox" / "prototypes" / "mock_dummy.urdf").resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_text(
                """<?xml version=\"1.0\"?>
<robot name=\"mock_dummy\">
  <link name=\"base_link\"/>
  <link name=\"link1\"/>
  <joint name=\"joint1\" type=\"revolute\">
    <parent link=\"base_link\"/>
    <child link=\"link1\"/>
    <origin xyz=\"0 0 0\" rpy=\"0 0 0\"/>
    <axis xyz=\"0 0 1\"/>
    <limit lower=\"-3.14\" upper=\"3.14\" effort=\"10\" velocity=\"1\"/>
  </joint>
</robot>
""",
                encoding="utf-8",
            )
        return p

    def _ts(self) -> str:
        return datetime.now().strftime("%H:%M:%S.%f")[:-3]

    def save_config(self) -> None:
        try:
            Path(self.config_path).write_text(
                yaml.safe_dump(self.config, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
        except Exception:
            pass

    def get_resolved_urdf_path(self) -> str:
        return str(Path(self.config["model"].get("urdf_path", "")).expanduser().resolve())

    def send_manual_command(self, cmd: str, wait_reply: bool = False, timeout_s: float = 0.3) -> str:
        self.serial_client.emit_line(f"mock echo: {cmd}")
        if wait_reply:
            return f"ok MOCK ({timeout_s:.2f}s)"
        return ""

    def set_terminal_output_callback(self, callback: Optional[Callable[[str], None]]) -> None:
        self._terminal_cb = callback

    def send_terminal_shell_command(self, cmd: str) -> None:
        if self._terminal_cb:
            self._terminal_cb(f"[TERM][MOCK] executed: {cmd}")

    def send_terminal_ctrl_c(self) -> None:
        if self._terminal_cb:
            self._terminal_cb("[TERM][MOCK] Ctrl+C")

    def start_terminal_script(self, script_path: str, python_cmd: str = "", cwd: Optional[str] = None) -> None:
        if self._terminal_cb:
            self._terminal_cb(f"[TERM][MOCK] run script: {script_path}")
            self._terminal_cb(f"[TERM][MOCK] python: {python_cmd or 'python'} cwd={cwd or Path(script_path).parent}")

    def stop_terminal_script(self) -> bool:
        if self._terminal_cb:
            self._terminal_cb("[TERM][MOCK] script interrupted")
        return True

    def set_rviz_output_callback(self, callback: Optional[Callable[[str], None]]) -> None:
        self._rviz_cb = callback

    def detect_ros_environment(self) -> Dict[str, object]:
        return {
            "env_mode": "system_ros_subprocess",
            "detected_distro": "humble",
            "bridge_python_cmd": "g:\\python311\\python.exe",
            "selected_ros_setup_cmd": "source /opt/ros/humble/setup.bash",
            "can_launch": True,
            "candidates": [
                {
                    "distro": "humble",
                    "ros2_ok": True,
                    "rviz2_ok": True,
                    "rclpy_ok": True,
                    "bridge_python_cmd": "g:\\python311\\python.exe",
                }
            ],
        }

    def suggest_rviz_env_fixes(self, apply_session: bool = True, persist: bool = False) -> Dict[str, object]:
        detection = self.detect_ros_environment()
        applied = {"ros_setup_cmd": "source /opt/ros/humble/setup.bash", "python_cmd": "g:\\python311\\python.exe"}
        return {
            "detection": detection,
            "suggested_fields": dict(applied),
            "applied_session": dict(applied) if apply_session else {},
            "applied_persisted": dict(applied) if persist else {},
        }

    def run_rviz_preflight(self) -> Dict[str, object]:
        checks = [
            {
                "check_id": "mock.env",
                "name": "Mock environment",
                "ok": True,
                "detail": "preview mode",
                "hint": "",
                "severity": "info",
                "critical": False,
                "suggestion": "",
                "command": "",
            }
        ]
        return {
            "ok": True,
            "blocking_failed": False,
            "checks": checks,
            "joint_names": list(self.config["rviz"].get("joint_names", [])),
            "detection": self.detect_ros_environment(),
            "report_path": "",
            "bridge_python_cmd": "g:\\python311\\python.exe",
            "runtime_plan": {},
        }

    def auto_configure_rviz_from_urdf(self, overwrite: bool = True, backup: bool = True) -> Dict[str, object]:
        rviz_cfg = self.config.setdefault("rviz", {})
        rviz_cfg["mode"] = "auto"
        rviz_cfg["joint_names"] = ["joint1", "joint2", "joint3", "joint4", "joint5", "joint6"]
        return {
            "urdf_path": self.get_resolved_urdf_path(),
            "joint_names": list(rviz_cfg["joint_names"]),
            "generated_rviz_config_path": str(rviz_cfg.get("rviz_config_path", "")),
            "backup_profile_path": "",
            "applied_fields": ["mode", "joint_names"],
            "preflight_ok": True,
            "preflight_checks": self.run_rviz_preflight()["checks"],
        }

    def start_rviz_stack(self) -> Dict[str, object]:
        self._rviz_state.bridge_running = True
        self._rviz_state.rsp_running = True
        self._rviz_state.rviz_running = True
        if self._rviz_cb:
            self._rviz_cb("[RVIZ][MOCK] stack started")
        return {
            "urdf_path": self.get_resolved_urdf_path(),
            "runtime_urdf_path": self.get_resolved_urdf_path(),
            "joint_names": list(self.config["rviz"].get("joint_names", [])),
            "bridge_python_cmd": "g:\\python311\\python.exe",
            "rsp_params_file": "mock_rsp_params.yaml",
            "rsp_launch_mode": "params_file",
            "detection": self.detect_ros_environment(),
            "report_path": "",
        }

    def stop_rviz_stack(self) -> None:
        self._rviz_state.bridge_running = False
        self._rviz_state.rsp_running = False
        self._rviz_state.rviz_running = False
        if self._rviz_cb:
            self._rviz_cb("[RVIZ][MOCK] stack stopped")

    def get_rviz_status(self) -> Dict[str, object]:
        det = self.detect_ros_environment()
        return {
            "bridge_running": self._rviz_state.bridge_running,
            "rsp_running": self._rviz_state.rsp_running,
            "rviz_running": self._rviz_state.rviz_running,
            "last_error": self._rviz_state.last_error,
            "last_error_source": self._rviz_state.last_error_source,
            "joint_names": list(self.config["rviz"].get("joint_names", [])),
            "urdf_path": self.get_resolved_urdf_path(),
            "last_exit_codes": {},
            "last_commands": {},
            "last_log_tail": {},
            "env_mode": str(self.config["rviz"].get("env_mode", "system_ros_subprocess")),
            "detected_distro": det.get("detected_distro", ""),
            "bridge_python_cmd": det.get("bridge_python_cmd", ""),
            "selected_ros_setup_cmd": det.get("selected_ros_setup_cmd", ""),
            "session_overrides": {},
            "env_can_launch": True,
            "env_detection": det,
        }


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="UI preview helper for Safety First Studio")
    p.add_argument("--widget", choices=["console", "terminal", "rviz", "main"], required=True)
    p.add_argument("--qss", type=str, default="teacher_console/ui/theme.qss")
    p.add_argument("--config", type=str, default="config/robot_profile.yaml")
    return p


def _create_widget(widget_name: str, root: Path, config_path: Path) -> tuple[QWidget, Optional[Callable[[], None]]]:
    if widget_name == "console":
        from teacher_console.ui.console_widget import ConsoleWidget

        controller = MockController(config_path)
        return ConsoleWidget(controller), lambda: None
    if widget_name == "terminal":
        from teacher_console.ui.terminal_widget import TerminalWidget

        controller = MockController(config_path)
        return TerminalWidget(controller), lambda: None
    if widget_name == "rviz":
        from teacher_console.ui.rviz_widget import RvizWidget

        controller = MockController(config_path)
        return RvizWidget(controller), lambda: None

    from teacher_console.core.app_controller import AppController
    from teacher_console.ui.main_window import MainWindow

    controller = AppController(str(config_path))
    window = MainWindow(controller)
    return window, controller.shutdown


def main() -> int:
    args = _build_arg_parser().parse_args()
    root = _workspace_root()
    config_path = _resolve_path(args.config, root)
    qss_path = _resolve_path(args.qss, root)

    app = QApplication([])
    _apply_qss(app, qss_path)

    try:
        widget, closer = _create_widget(args.widget, root, config_path)
    except Exception as exc:
        QMessageBox.critical(None, "UI Preview Failed", f"{type(exc).__name__}: {exc}")
        return 2

    widget.setWindowTitle(f"SFS UI Preview - {args.widget}")
    widget.resize(1200, 760)
    widget.show()

    # Keep one light timer so mocked widgets can show periodic behavior if needed.
    tick = QTimer()
    tick.setInterval(1500)
    tick.timeout.connect(lambda: None)
    tick.start()

    code = app.exec()
    if closer:
        try:
            closer()
        except Exception:
            pass
    return code


if __name__ == "__main__":
    raise SystemExit(main())
