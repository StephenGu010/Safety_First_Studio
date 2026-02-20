from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import os
import re
import shlex
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

import serial
import yaml
from serial.tools import list_ports

from .control_loops import ImpedanceLoop, JointPoller, ZeroGravityLoop
from .model_pinocchio import ModelMapping, PinocchioModel
from .program_runner import ProgramRunner
from .robot_protocol import RobotProtocol
from .rviz_runtime import RvizRuntime
from .serial_client import SerialClient
from .state_store import StateStore
from .terminal_runtime import TerminalRuntime
from .teach_recorder import TeachRecorder
from .urdf_utils import extract_revolute_joint_names, fallback_joint_names
from .urdf_resource_resolver import prepare_urdf_for_rviz_runtime
from .runtime_logger import RuntimeLogger
from .ros_env_detector import RosEnvDetector

_RVIZ_BUILDER_FALLBACK = False
_RVIZ_BUILDER_IMPORT_ERROR = ""

try:
    from .rviz_profile_builder import write_default_rviz
except ImportError as exc:
    _RVIZ_BUILDER_FALLBACK = True
    _RVIZ_BUILDER_IMPORT_ERROR = str(exc)

    def write_default_rviz(path: str, fixed_frame: str = "base_link") -> str:
        frame = str(fixed_frame).strip() or "base_link"
        target = Path(path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        content = (
            "Panels:\n"
            "  - Class: rviz_common/Displays\n"
            "    Name: Displays\n"
            "Visualization Manager:\n"
            "  Displays:\n"
            "    - Class: rviz_default_plugins/Grid\n"
            "      Name: Grid\n"
            "      Enabled: true\n"
            "      Plane: XY\n"
            "      Value: true\n"
            "    - Class: rviz_default_plugins/RobotModel\n"
            "      Name: RobotModel\n"
            "      Enabled: true\n"
            "      Description Topic:\n"
            "        Value: /robot_description\n"
            "      Value: true\n"
            "  Global Options:\n"
            f"    Fixed Frame: {frame}\n"
            "  Tools:\n"
            "    - Class: rviz_default_plugins/Interact\n"
            "    - Class: rviz_default_plugins/MoveCamera\n"
            "    - Class: rviz_default_plugins/Select\n"
        )
        target.write_text(content, encoding="utf-8")
        return str(target)


def _vec6(values: Iterable[float], default: float = 0.0) -> List[float]:
    vals = list(values)
    if len(vals) != 6:
        return [float(default)] * 6
    return [float(v) for v in vals]


def _vec6_strict(values: Iterable[float], field_name: str) -> List[float]:
    vals = list(values)
    if len(vals) != 6:
        raise ValueError(f"{field_name} must contain 6 values, got {len(vals)}")
    out: List[float] = []
    for idx, raw in enumerate(vals):
        try:
            out.append(float(raw))
        except Exception as exc:
            raise ValueError(f"{field_name}[{idx}] is not a number: {raw!r}") from exc
    return out


@dataclass
class ControlParams:
    k_tau2i: List[float]
    i_bias: List[float]
    kp: List[float]
    kd: List[float]
    current_limit_a: float


@dataclass
class EmergencyStopResult:
    script_interrupted: bool
    used_temp_serial: bool
    temp_serial_ok: bool
    reconnect_policy: str
    message: str


class AppController:
    def __init__(self, config_path: str) -> None:
        self.config_path = config_path
        self.config = self._load_config(config_path)
        self.logger = RuntimeLogger(Path(config_path).resolve().parent.parent, self.config.get("logging", {}))
        self.state = StateStore()
        if _RVIZ_BUILDER_FALLBACK:
            self.append_log(
                "WARN",
                "RVIZ",
                f"rviz_profile_builder import failed, using fallback writer: {_RVIZ_BUILDER_IMPORT_ERROR}",
            )
        self.model_error = "model not loaded"
        self.model_meta: Dict[str, object] = {
            "loaded": False,
            "path": "",
            "error": self.model_error,
            "nq": 0,
            "nv": 0,
        }

        self.serial_client = SerialClient(auto_reconnect=True)
        self.serial_client.on_connect = self._on_serial_connect
        self.serial_client.on_disconnect = self._on_serial_disconnect
        self.serial_client.on_rx = self._on_serial_rx
        self.serial_client.on_tx = self.state.mark_tx

        self.protocol = RobotProtocol(self.serial_client)
        self.poller = JointPoller(
            self.protocol,
            self.state,
            hz=float(self.config["runtime"]["poll_hz"]),
            timeout_s=float(self.config["runtime"]["poll_timeout_s"]),
            alarm_throttle_s=float(self.config["runtime"]["alarm_throttle_s"]),
            mode5_hz=float(self.config["runtime"]["poll_hz_mode5"]),
        )
        self.recorder = TeachRecorder(self.state, sample_hz=float(self.config["runtime"]["record_hz"]))

        self.model: Optional[PinocchioModel] = None
        self.zero_loop: Optional[ZeroGravityLoop] = None
        self.imp_loop: Optional[ImpedanceLoop] = None
        self.control = self._control_params_from_config()
        self._load_model_from_config()

        self.program_runner = ProgramRunner(
            protocol=self.protocol,
            state=self.state,
            on_start_zerog=self._program_start_zerog,
            on_stop_zerog=self.stop_zero_gravity,
            on_start_impedance=self._program_start_impedance,
            on_stop_impedance=self.stop_impedance,
        )
        terminal_cfg = self.config.get("terminal", {})
        self.terminal_runtime = TerminalRuntime(
            shell_cmd=str(terminal_cfg.get("shell_cmd", "/bin/bash")),
            clean_ansi=bool(terminal_cfg.get("clean_ansi", True)),
            disable_bracketed_paste=bool(terminal_cfg.get("disable_bracketed_paste", True)),
            simplified_prompt=bool(terminal_cfg.get("simplified_prompt", True)),
            prompt_text=str(terminal_cfg.get("prompt_text", "sfs$ ")),
        )
        self.rviz_runtime = RvizRuntime()
        self.ros_env_detector = RosEnvDetector()
        self._rviz_session_overrides: Dict[str, object] = {}
        self._rviz_last_env_detection: Dict[str, object] = {}
        self._rviz_runtime_active = False
        self._rviz_perf_backup = {
            "poll_hz": float(self.config["runtime"].get("poll_hz", 50.0)),
            "poll_hz_mode5": float(self.config["runtime"].get("poll_hz_mode5", 30.0)),
            "publish_hz": float(self.config["rviz"].get("publish_hz", 30.0)),
        }
        self._control_owner = ""
        self._control_lock = threading.RLock()
        self._traj_cancel_evt = threading.Event()
        self._traj_exec_thread: Optional[threading.Thread] = None
        self._traj_current_goal_id = ""
        self._terminal_output_callback: Optional[Callable[[str], None]] = None
        self._rviz_output_callback: Optional[Callable[[str], None]] = None
        self.terminal_runtime.set_output_callback(self._on_terminal_runtime_output)
        self.terminal_runtime.set_raw_output_callback(self._on_terminal_runtime_raw_output)
        self.rviz_runtime.set_output_callback(self._on_rviz_runtime_output)
        self.rviz_runtime.set_traj_event_callback(self._on_rviz_traj_event)
        self._load_default_program_if_exists()

    @staticmethod
    def cmdmode_name(mode: int) -> str:
        names = {
            1: "SEQ_POINT",
            2: "INT_POINT",
            3: "CONT_TRAJ",
            4: "MOTOR_TUNE",
            5: "COMP_CURRENT",
        }
        return names.get(int(mode), "UNKNOWN")

    @staticmethod
    def _load_config(path: str) -> Dict:
        with open(path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}

        cfg.setdefault("serial", {})
        cfg["serial"].setdefault("port", "/dev/ttyACM0")
        cfg["serial"].setdefault("baudrate", 115200)
        cfg["serial"].setdefault("timeout_s", 0.05)

        cfg.setdefault("model", {})
        cfg["model"].setdefault("urdf_path", "")
        cfg["model"].setdefault("joint_map", [0, 1, 2, 3, 4, 5])
        cfg["model"].setdefault("joint_sign", [1, 1, 1, 1, 1, 1])
        cfg["model"].setdefault("joint_offset_deg", [0, 0, 0, 0, 0, 0])
        cfg["model"].setdefault("calibration_reference_pose_deg", [0, -74, 92, 0, 0, 0])
        cfg["model"].setdefault("calibration_tolerance_deg", 2.0)

        cfg.setdefault("control", {})
        cfg["control"].setdefault("k_tau2i", [0.0, 0.35, 0.3, 0.1, 0.1, 0.1])
        cfg["control"].setdefault("i_bias", [0, 0, 0, 0, 0, 0])
        cfg["control"].setdefault("kp", [0.04, 0.08, 0.08, 0.03, 0.03, 0.02])
        cfg["control"].setdefault("kd", [0.002, 0.004, 0.004, 0.002, 0.002, 0.0015])
        cfg["control"].setdefault("current_limit_a", 1.5)

        cfg.setdefault("teach", {})
        cfg["teach"].setdefault("angle_threshold_deg", 1.0)
        cfg["teach"].setdefault("time_threshold_s", 0.5)
        cfg["teach"].setdefault("yaml_default_speed_deg_s", 20.0)
        cfg["teach"].setdefault("yaml_default_duration_s", 1.0)

        cfg.setdefault("runtime", {})
        cfg["runtime"].setdefault("poll_hz", 50.0)
        cfg["runtime"].setdefault("control_hz", 50.0)
        cfg["runtime"].setdefault("record_hz", 20.0)
        cfg["runtime"].setdefault("poll_timeout_s", 0.12)
        cfg["runtime"].setdefault("alarm_throttle_s", 1.0)
        cfg["runtime"].setdefault("poll_hz_mode5", 30.0)
        cfg["runtime"].setdefault("home_timeout_s", 12.0)
        cfg["runtime"].setdefault("auto_sync_on_connect", True)

        cfg.setdefault("terminal", {})
        cfg["terminal"].setdefault("python_cmd", "python3")
        cfg["terminal"].setdefault("shell_cmd", "/bin/bash")
        cfg["terminal"].setdefault("scripts_dir", "scripts")
        cfg["terminal"].setdefault("stop_timeout_s", 1.5)
        cfg["terminal"].setdefault("post_estop_reconnect", "ask")
        cfg["terminal"].setdefault("clean_ansi", True)
        cfg["terminal"].setdefault("disable_bracketed_paste", True)
        cfg["terminal"].setdefault("simplified_prompt", True)
        cfg["terminal"].setdefault("prompt_text", "sfs$ ")

        cfg.setdefault("rviz", {})
        cfg["rviz"].setdefault("ros_setup_cmd", "source /opt/ros/humble/setup.bash")
        cfg["rviz"].setdefault("workspace_setup_cmd", "")
        cfg["rviz"].setdefault("joint_topic", "/joint_states")
        cfg["rviz"].setdefault("frame_id", "base_link")
        cfg["rviz"].setdefault("publish_hz", 30.0)
        cfg["rviz"].setdefault("rviz_config_path", "")
        cfg["rviz"].setdefault(
            "rsp_cmd_template",
            "ros2 run robot_state_publisher robot_state_publisher --ros-args -p robot_description:=\"$(cat '{urdf_path}')\"",
        )
        cfg["rviz"].setdefault("rviz_cmd_template", "rviz2 -d '{rviz_config_path}'")
        cfg["rviz"].setdefault("joint_names", [])
        cfg["rviz"].setdefault("require_config_file", True)
        cfg["rviz"].setdefault("profile_dir", "rviz_profiles")
        cfg["rviz"].setdefault("preflight_timeout_s", 5.0)
        cfg["rviz"].setdefault("mode", "custom")
        cfg["rviz"].setdefault("auto_profile_name", "auto_generated.rviz")
        cfg["rviz"].setdefault("auto_backup_prefix", "backup_before_auto")
        cfg["rviz"].setdefault("auto_fixed_frame", "base_link")
        cfg["rviz"].setdefault("auto_run_preflight", True)
        cfg["rviz"].setdefault("env_mode", "system_ros_subprocess")
        cfg["rviz"].setdefault("python_cmd", "auto")
        cfg["rviz"].setdefault("auto_detect_ros", True)
        cfg["rviz"].setdefault("preferred_distro", "humble")
        cfg["rviz"].setdefault("preflight_block_policy", "critical_only")
        cfg["rviz"].setdefault("urdf_resource_mode", "auto_fallback")
        cfg["rviz"].setdefault("rsp_launch_mode", "params_file")
        cfg["rviz"].setdefault("temp_runtime_dir", ".runtime/rviz")
        cfg["rviz"].setdefault("preflight_rsp_probe_timeout_s", 2.5)
        cfg["rviz"].setdefault("session_overrides", {})
        cfg["rviz"].setdefault("ui_rsp_cmd_height", 36)
        cfg["rviz"].setdefault("ui_rviz_cmd_height", 36)
        cfg["rviz"].setdefault("ui_async_tasks", True)
        cfg["rviz"].setdefault("default_urdf_profile", "URDFDummy4")
        cfg["rviz"].setdefault("stack_mode", "auto")
        cfg["rviz"].setdefault("ui_cmd_single_line", True)
        cfg["rviz"].setdefault("use_internal_rsp", "auto")
        cfg["rviz"].setdefault("use_internal_rviz", True)
        cfg["rviz"].setdefault("moveit_cmd_template", "")
        cfg["rviz"].setdefault("moveit_action_name", "/follow_joint_trajectory")
        cfg["rviz"].setdefault("moveit_require_enabled", True)
        cfg["rviz"].setdefault("moveit_preempt_conflicts", False)
        cfg["rviz"].setdefault("perf", {})
        cfg["rviz"]["perf"].setdefault("publish_hz_when_rviz", 15)
        cfg["rviz"]["perf"].setdefault("poll_hz_when_rviz", 20)
        cfg["rviz"]["perf"].setdefault("ui_status_refresh_ms", 1000)
        cfg["rviz"]["perf"].setdefault("log_lines_per_sec", 30)

        cfg.setdefault("logging", {})
        cfg["logging"].setdefault("enable", True)
        cfg["logging"].setdefault("dir", "logs")
        cfg["logging"].setdefault("file_prefix", "safety_first_studio")
        cfg["logging"].setdefault("max_files", 10)

        cfg.setdefault("ui", {})
        cfg["ui"].setdefault("startup_window", "maximized")
        cfg["ui"].setdefault("dev_allow_legacy_rviz_build", False)
        return cfg

    def save_config(self) -> None:
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(self.config, f, sort_keys=False, allow_unicode=False)

    def _control_params_from_config(self) -> ControlParams:
        c = self.config["control"]
        return ControlParams(
            k_tau2i=_vec6(c.get("k_tau2i", []), 0.0),
            i_bias=_vec6(c.get("i_bias", []), 0.0),
            kp=_vec6(c.get("kp", []), 0.0),
            kd=_vec6(c.get("kd", []), 0.0),
            current_limit_a=float(c.get("current_limit_a", 1.5)),
        )

    def update_control_params(
        self,
        k_tau2i: Iterable[float],
        i_bias: Iterable[float],
        kp: Iterable[float],
        kd: Iterable[float],
        current_limit_a: float,
    ) -> None:
        self.control = ControlParams(
            k_tau2i=_vec6(k_tau2i),
            i_bias=_vec6(i_bias),
            kp=_vec6(kp),
            kd=_vec6(kd),
            current_limit_a=float(current_limit_a),
        )
        self.config["control"]["k_tau2i"] = list(self.control.k_tau2i)
        self.config["control"]["i_bias"] = list(self.control.i_bias)
        self.config["control"]["kp"] = list(self.control.kp)
        self.config["control"]["kd"] = list(self.control.kd)
        self.config["control"]["current_limit_a"] = float(self.control.current_limit_a)

        if self.zero_loop:
            self.zero_loop.set_params(self.control.k_tau2i, self.control.i_bias, self.control.current_limit_a)
        if self.imp_loop:
            self.imp_loop.set_params(
                self.control.k_tau2i,
                self.control.i_bias,
                self.control.kp,
                self.control.kd,
                self.control.current_limit_a,
            )

    def _resolve_urdf_path(self, raw_path: str) -> str:
        text = str(raw_path or "").strip()
        if not text:
            return ""
        resolved = os.path.expandvars(os.path.expanduser(text))
        if not os.path.isabs(resolved):
            cfg_dir = os.path.dirname(os.path.abspath(self.config_path))
            resolved = os.path.join(cfg_dir, resolved)
        return os.path.abspath(resolved)

    def load_model_from_path(self, urdf_path: str) -> tuple[bool, str, str]:
        resolved_path = self._resolve_urdf_path(urdf_path)
        self.config["model"]["urdf_path"] = urdf_path

        if not resolved_path:
            self.model = None
            self.model_error = "urdf_path is empty"
            self.model_meta = {
                "loaded": False,
                "path": "",
                "error": self.model_error,
                "nq": 0,
                "nv": 0,
            }
            self.state.add_alarm(f"model: {self.model_error}")
            return False, self.model_error, resolved_path

        if not os.path.exists(resolved_path):
            self.model = None
            self.model_error = f"urdf file not found: {resolved_path}"
            self.model_meta = {
                "loaded": False,
                "path": resolved_path,
                "error": self.model_error,
                "nq": 0,
                "nv": 0,
            }
            self.state.add_alarm(f"model: {self.model_error}")
            return False, self.model_error, resolved_path

        mapping = ModelMapping(
            joint_map=[int(v) for v in self.config["model"].get("joint_map", [0, 1, 2, 3, 4, 5])],
            joint_sign=[float(v) for v in self.config["model"].get("joint_sign", [1, 1, 1, 1, 1, 1])],
            joint_offset_deg=[float(v) for v in self.config["model"].get("joint_offset_deg", [0, 0, 0, 0, 0, 0])],
        )

        try:
            self.model = PinocchioModel(urdf_path=resolved_path, mapping=mapping)
            self.model_error = ""
            self.model_meta = {
                "loaded": True,
                "path": resolved_path,
                "error": "",
                "nq": int(self.model.model.nq),
                "nv": int(self.model.model.nv),
            }
            self.state.add_alarm(
                f"model loaded: {resolved_path} (nq={self.model.model.nq}, nv={self.model.model.nv})"
            )
            return True, "ok", resolved_path
        except Exception as exc:
            self.model = None
            self.model_error = str(exc)
            self.model_meta = {
                "loaded": False,
                "path": resolved_path,
                "error": self.model_error,
                "nq": 0,
                "nv": 0,
            }
            self.state.add_alarm(f"model load failed: {self.model_error}")
            return False, self.model_error, resolved_path

    def _load_model_from_config(self) -> None:
        self.load_model_from_path(str(self.config["model"].get("urdf_path", "")))

    def _load_default_program_if_exists(self) -> None:
        root = Path(self.config_path).resolve().parent.parent
        default_path = root / "programs" / "default_demo.yaml"
        if default_path.exists():
            try:
                self.program_runner.load_yaml(str(default_path))
            except Exception as exc:
                self.state.add_alarm(f"default program load failed: {exc}")

    def set_urdf_path(self, urdf_path: str) -> tuple[bool, str, str]:
        return self.load_model_from_path(urdf_path)

    def get_model_status(self) -> Dict[str, object]:
        return dict(self.model_meta)

    def list_serial_ports(self) -> List[str]:
        return sorted([p.device for p in list_ports.comports()])

    def get_resolved_urdf_path(self) -> str:
        return self._resolve_urdf_path(str(self.config["model"].get("urdf_path", "")))

    def append_log(self, level: str, source: str, message: str) -> None:
        line = self.logger.log(level, source, message)
        lv = str(level).upper()
        if lv in ("ERROR", "WARN", "WARNING"):
            self.state.add_alarm(line)

    def get_log_file_path(self) -> str:
        return self.logger.log_file_path()

    def _on_terminal_runtime_output(self, line: str) -> None:
        self.append_log("INFO", "TERM", line)
        cb = self._terminal_output_callback
        if cb:
            try:
                cb(line)
            except Exception:
                pass

    def _on_terminal_runtime_raw_output(self, line: str) -> None:
        self.append_log("DEBUG", "TERM_RAW", line)

    def _on_rviz_runtime_output(self, line: str) -> None:
        self.append_log("INFO", "RVIZ", line)
        cb = self._rviz_output_callback
        if cb:
            try:
                cb(line)
            except Exception:
                pass

    def set_terminal_output_callback(self, callback: Optional[Callable[[str], None]]) -> None:
        self._terminal_output_callback = callback

    def send_terminal_shell_command(self, cmd: str) -> None:
        self.terminal_runtime.send_shell_command(cmd)

    def send_terminal_ctrl_c(self) -> None:
        self.terminal_runtime.send_shell_ctrl_c()

    def start_terminal_script(self, script_path: str, python_cmd: str = "", cwd: Optional[str] = None) -> None:
        if self.serial_client.is_connected():
            self.disconnect_serial()
            self.state.add_alarm("terminal: serial disconnected for script ownership")
        terminal_cfg = self.config.get("terminal", {})
        run_python_cmd = python_cmd.strip() if python_cmd.strip() else str(terminal_cfg.get("python_cmd", "python3"))
        env_extra = {
            "DUMMY_SERIAL_PORT": str(self.config["serial"].get("port", "")),
            "DUMMY_CONFIG_PATH": str(Path(self.config_path).resolve()),
            "DUMMY_SCRIPT_PATH": str(Path(script_path).resolve()),
        }
        self.terminal_runtime.run_python_script(
            script_path=script_path,
            python_cmd=run_python_cmd,
            cwd=cwd,
            env_extra=env_extra,
        )
        self.state.add_alarm(f"terminal script started: {script_path}")

    def stop_terminal_script(self) -> bool:
        timeout_s = float(self.config.get("terminal", {}).get("stop_timeout_s", 1.5))
        interrupted = self.terminal_runtime.stop_script_soft_then_hard(timeout_s=timeout_s)
        if interrupted:
            self.state.add_alarm("terminal script interrupted")
        return interrupted

    def set_rviz_output_callback(self, callback: Optional[Callable[[str], None]]) -> None:
        self._rviz_output_callback = callback

    def _merged_rviz_config(self) -> Dict[str, object]:
        merged = dict(self.config.setdefault("rviz", {}))
        for key, value in self._rviz_session_overrides.items():
            merged[str(key)] = value
        return merged

    def get_rviz_effective_config(self) -> Dict[str, object]:
        return dict(self._merged_rviz_config())

    def acquire_control(self, owner: str) -> bool:
        name = str(owner).strip()
        if not name:
            return False
        with self._control_lock:
            if self._control_owner in ("", name):
                self._control_owner = name
                return True
            if name == "moveit_execute" and bool(self.config.get("rviz", {}).get("moveit_preempt_conflicts", False)):
                self.append_log("WARN", "CTRL", f"preempt control owner '{self._control_owner}' -> '{name}'")
                self._control_owner = name
                return True
            return False

    def release_control(self, owner: str) -> None:
        name = str(owner).strip()
        with self._control_lock:
            if self._control_owner == name:
                self._control_owner = ""

    def get_control_owner(self) -> str:
        with self._control_lock:
            return str(self._control_owner)

    def set_rviz_runtime_active(self, active: bool) -> None:
        is_active = bool(active)
        if self._rviz_runtime_active == is_active:
            return
        rviz_cfg = self.config.get("rviz", {})
        perf_cfg = rviz_cfg.get("perf", {}) if isinstance(rviz_cfg.get("perf", {}), dict) else {}
        if is_active:
            self._rviz_perf_backup = {
                "poll_hz": float(self.poller.base_hz),
                "poll_hz_mode5": float(self.poller.mode5_hz),
                "publish_hz": float(rviz_cfg.get("publish_hz", 30.0)),
            }
            poll_hz = float(perf_cfg.get("poll_hz_when_rviz", self.poller.base_hz))
            publish_hz = float(perf_cfg.get("publish_hz_when_rviz", rviz_cfg.get("publish_hz", 30.0)))
            self.poller.base_hz = max(1.0, poll_hz)
            rviz_cfg["publish_hz"] = max(1.0, publish_hz)
            self._rviz_runtime_active = True
            self.append_log(
                "INFO",
                "RVIZ",
                f"rviz runtime active: poll_hz={self.poller.base_hz:.1f}, publish_hz={float(rviz_cfg['publish_hz']):.1f}",
            )
        else:
            self.poller.base_hz = float(self._rviz_perf_backup.get("poll_hz", self.poller.base_hz))
            self.poller.mode5_hz = float(self._rviz_perf_backup.get("poll_hz_mode5", self.poller.mode5_hz))
            rviz_cfg["publish_hz"] = float(self._rviz_perf_backup.get("publish_hz", rviz_cfg.get("publish_hz", 30.0)))
            self._rviz_runtime_active = False
            self.append_log(
                "INFO",
                "RVIZ",
                f"rviz runtime inactive: poll_hz={self.poller.base_hz:.1f}, publish_hz={float(rviz_cfg['publish_hz']):.1f}",
            )

    @staticmethod
    def _resolve_stack_mode(rviz_cfg: Dict[str, object]) -> str:
        mode = str(rviz_cfg.get("stack_mode", "auto")).strip().lower() or "auto"
        if mode in ("rviz", "moveit"):
            return mode
        moveit_cmd = str(rviz_cfg.get("moveit_cmd_template", "")).strip()
        rviz_cmd = str(rviz_cfg.get("rviz_cmd_template", "")).strip()
        sample = (moveit_cmd or rviz_cmd).lower()
        tokens = ("moveit", "move_group", "demo.launch", "planning_execution")
        return "moveit" if any(t in sample for t in tokens) else "rviz"

    @staticmethod
    def _coerce_auto_bool(value: object, auto_default: bool) -> bool:
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off"):
            return False
        return bool(auto_default)

    def detect_ros_environment(self) -> Dict[str, object]:
        rviz_cfg = self._merged_rviz_config()
        timeout_s = float(rviz_cfg.get("preflight_timeout_s", 5.0))
        detection = self.ros_env_detector.detect(
            ros_setup_cmd=str(rviz_cfg.get("ros_setup_cmd", "")).strip(),
            workspace_setup_cmd=str(rviz_cfg.get("workspace_setup_cmd", "")).strip(),
            preferred_distro=str(rviz_cfg.get("preferred_distro", "humble")).strip() or "humble",
            auto_detect=bool(rviz_cfg.get("auto_detect_ros", True)),
            timeout_s=timeout_s,
        )
        detection["env_mode"] = str(rviz_cfg.get("env_mode", "system_ros_subprocess")).strip() or "system_ros_subprocess"
        self._rviz_last_env_detection = dict(detection)
        return detection

    def suggest_rviz_env_fixes(self, apply_session: bool = True, persist: bool = False) -> Dict[str, object]:
        rviz_cfg = self.config.setdefault("rviz", {})
        detection = self.detect_ros_environment()
        suggested_fields: Dict[str, object] = {}

        selected_setup = str(detection.get("selected_ros_setup_cmd", "")).strip()
        if selected_setup:
            suggested_fields["ros_setup_cmd"] = selected_setup

        bridge_python = str(detection.get("bridge_python_cmd", "")).strip()
        if bridge_python:
            suggested_fields["python_cmd"] = bridge_python

        suggested_fields["env_mode"] = "system_ros_subprocess"

        applied_session: Dict[str, object] = {}
        if apply_session:
            for key, value in suggested_fields.items():
                self._rviz_session_overrides[str(key)] = value
                applied_session[str(key)] = value

        applied_persisted: Dict[str, object] = {}
        if persist:
            for key, value in suggested_fields.items():
                rviz_cfg[str(key)] = value
                applied_persisted[str(key)] = value
            self.save_config()

        self.append_log(
            "INFO",
            "RVIZ_ENV",
            f"rviz env suggestions generated; session={bool(apply_session)} persist={bool(persist)}",
        )
        if applied_session:
            self.append_log("INFO", "RVIZ_ENV", f"session overrides applied: {applied_session}")
        if applied_persisted:
            self.append_log("INFO", "RVIZ_ENV", f"config persisted: {applied_persisted}")

        return {
            "detection": detection,
            "suggested_fields": suggested_fields,
            "applied_session": applied_session,
            "applied_persisted": applied_persisted,
        }

    def _build_rviz_setup_prefix(self, cfg: Dict) -> str:
        cmds: List[str] = []
        ros_setup = str(cfg.get("ros_setup_cmd", "")).strip()
        ws_setup = str(cfg.get("workspace_setup_cmd", "")).strip()
        if ros_setup:
            cmds.append(ros_setup)
        if ws_setup:
            cmds.append(ws_setup)
        project_root = str(Path(self.config_path).resolve().parent.parent)
        cmds.append(f"export PYTHONPATH={shlex.quote(project_root)}:$PYTHONPATH")
        return " && ".join(cmds)

    def _run_shell_with_setup(self, setup_prefix: str, cmd: str, timeout_s: float) -> tuple[int, str, str]:
        full = f"{setup_prefix} && {cmd}" if setup_prefix else cmd
        shell = "/bin/bash" if os.name != "nt" else "bash"
        try:
            res = subprocess.run(
                [shell, "-lc", full],
                capture_output=True,
                text=True,
                timeout=max(0.5, float(timeout_s)),
            )
            return int(res.returncode), str(res.stdout or ""), str(res.stderr or "")
        except subprocess.TimeoutExpired as exc:
            return 124, str(exc.stdout or ""), f"timeout after {timeout_s}s"
        except Exception as exc:
            return 125, "", str(exc)

    def _write_rviz_diagnose_report(self, payload: Dict[str, object]) -> str:
        try:
            log_file = str(self.get_log_file_path()).strip()
            if log_file:
                out_dir = Path(log_file).resolve().parent
            else:
                out_dir = (Path(self.config_path).resolve().parent.parent / "logs").resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            report_path = out_dir / f"rviz_diagnose_{ts}.json"
            report_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return str(report_path)
        except Exception:
            return ""

    @staticmethod
    def _extract_rviz_fixed_frame(cfg_text: str) -> str:
        m = re.search(r"Fixed Frame:\s*([^\n\r]+)", str(cfg_text or ""))
        if not m:
            return ""
        return str(m.group(1)).strip().strip("'\"")

    @staticmethod
    def _extract_revolute_joint_names_from_urdf(urdf_path: str) -> List[str]:
        path = Path(urdf_path).expanduser().resolve()
        tree = ET.parse(str(path))
        root = tree.getroot()
        names: List[str] = []
        for joint in root.findall(".//joint"):
            jtype = str(joint.attrib.get("type", "")).strip().lower()
            if jtype not in ("revolute", "continuous"):
                continue
            name = str(joint.attrib.get("name", "")).strip()
            if name:
                names.append(name)
        return names

    @staticmethod
    def _extract_link_names_from_urdf(urdf_path: str) -> List[str]:
        path = Path(urdf_path).expanduser().resolve()
        tree = ET.parse(str(path))
        root = tree.getroot()
        names: List[str] = []
        for link in root.findall(".//link"):
            name = str(link.attrib.get("name", "")).strip()
            if name:
                names.append(name)
        return names

    def get_urdf_root_link(self, urdf_path: str) -> str:
        path = Path(urdf_path).expanduser().resolve()
        if not path.exists():
            return ""
        try:
            tree = ET.parse(str(path))
            root = tree.getroot()
        except Exception:
            return ""

        link_names: List[str] = []
        for link in root.findall(".//link"):
            name = str(link.attrib.get("name", "")).strip()
            if name:
                link_names.append(name)
        if not link_names:
            return ""

        child_links: set[str] = set()
        for joint in root.findall(".//joint"):
            child = joint.find("child")
            if child is None:
                continue
            child_name = str(child.attrib.get("link", "")).strip()
            if child_name:
                child_links.add(child_name)

        for name in link_names:
            if name not in child_links:
                return name
        return link_names[0]

    @staticmethod
    def _rewrite_rviz_fixed_frame(rviz_cfg_path: str, fixed_frame: str) -> bool:
        path = Path(rviz_cfg_path).expanduser().resolve()
        if not path.exists():
            return False
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "Fixed Frame:" not in text:
            return False
        pattern = re.compile(r"(Fixed Frame:\s*)([^\n\r]+)")
        updated = pattern.sub(rf"\1{fixed_frame}", text, count=1)
        if updated == text:
            return False
        path.write_text(updated, encoding="utf-8")
        return True

    def _rviz_runtime_root(self, rviz_cfg: Dict[str, object]) -> Path:
        project_root = Path(self.config_path).resolve().parent.parent
        rel = str(rviz_cfg.get("temp_runtime_dir", ".runtime/rviz")).strip() or ".runtime/rviz"
        root = (project_root / rel).resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def prepare_rviz_urdf_for_runtime(
        self,
        rviz_cfg: Dict[str, object],
        setup_prefix: str,
        urdf_path: str,
    ) -> Dict[str, object]:
        mode = str(rviz_cfg.get("urdf_resource_mode", "auto_fallback")).strip().lower() or "auto_fallback"
        timeout_s = float(rviz_cfg.get("preflight_timeout_s", 5.0))
        runtime_root = self._rviz_runtime_root(rviz_cfg)
        prepared = prepare_urdf_for_rviz_runtime(
            urdf_path=urdf_path,
            setup_prefix=setup_prefix,
            runtime_dir=str(runtime_root),
            mode=mode,
            timeout_s=timeout_s,
        )
        return {
            "source_urdf_path": prepared.source_urdf_path,
            "runtime_urdf_path": prepared.runtime_urdf_path,
            "used_fallback": bool(prepared.used_fallback),
            "package_roots": dict(prepared.package_roots),
            "package_from_ros": dict(prepared.package_from_ros),
            "rewritten_uris": list(prepared.rewritten_uris),
            "missing_uris": list(prepared.missing_uris),
            "diagnostics": list(prepared.diagnostics),
            "mode": mode,
        }

    def build_rsp_params_file(self, urdf_runtime_path: str, rviz_cfg: Dict[str, object]) -> str:
        urdf_text = Path(urdf_runtime_path).read_text(encoding="utf-8", errors="ignore")
        runtime_root = self._rviz_runtime_root(rviz_cfg)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = (runtime_root / f"rsp_params_{ts}.yaml").resolve()
        payload = {
            "robot_state_publisher": {
                "ros__parameters": {
                    "robot_description": urdf_text,
                }
            }
        }
        out_path.write_text(
            yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        return str(out_path)

    def _probe_rsp_launch(self, setup_prefix: str, rsp_cmd: str, probe_timeout_s: float) -> tuple[bool, str]:
        marker = "__SFS_RSP_PROBE_ALIVE__"
        probe = (
            f"({rsp_cmd}) & __pid=$!; "
            f"sleep {max(0.2, float(probe_timeout_s)):.2f}; "
            f"if kill -0 $__pid 2>/dev/null; then "
            f"kill $__pid >/dev/null 2>&1; wait $__pid >/dev/null 2>&1; "
            f"echo {marker}; exit 0; "
            f"else wait $__pid; exit $?; fi"
        )
        rc, out, err = self._run_shell_with_setup(setup_prefix, probe, probe_timeout_s + 1.5)
        text = (out + "\n" + err).strip()
        tail = text[-500:] if text else ""
        if marker in out:
            return True, "process stayed alive during probe window"
        detail = tail or f"return code {rc}"
        return False, detail

    def build_rviz_runtime_plan(self) -> Dict[str, object]:
        rviz_cfg = self._merged_rviz_config()
        detection = self.detect_ros_environment()
        selected_setup = str(detection.get("selected_ros_setup_cmd", "")).strip()

        shell_cfg = dict(rviz_cfg)
        if selected_setup:
            shell_cfg["ros_setup_cmd"] = selected_setup
        setup_prefix = self._build_rviz_setup_prefix(shell_cfg)

        urdf_path = self.get_resolved_urdf_path()
        if not urdf_path:
            raise RuntimeError("urdf_path is empty")
        urdf_prepared = self.prepare_rviz_urdf_for_runtime(
            rviz_cfg=shell_cfg,
            setup_prefix=setup_prefix,
            urdf_path=urdf_path,
        )
        runtime_urdf = str(urdf_prepared.get("runtime_urdf_path", "")).strip() or urdf_path

        rsp_mode = str(shell_cfg.get("rsp_launch_mode", "params_file")).strip().lower() or "params_file"
        rsp_params_file = ""
        rsp_effective = ""

        if rsp_mode == "params_file":
            rsp_params_file = self.build_rsp_params_file(runtime_urdf, shell_cfg)
            rsp_effective = (
                "ros2 run robot_state_publisher robot_state_publisher --ros-args "
                f"--params-file {shlex.quote(rsp_params_file)}"
            )
        else:
            rsp_tpl = str(shell_cfg.get("rsp_cmd_template", "")).strip()
            if not rsp_tpl:
                raise RuntimeError("rviz.rsp_cmd_template is empty")
            vars_map = {
                "urdf_path": runtime_urdf,
                "urdf_path_q": shlex.quote(runtime_urdf),
                "rviz_config_path": str(shell_cfg.get("rviz_config_path", "")).strip(),
                "rviz_config_path_q": shlex.quote(str(shell_cfg.get("rviz_config_path", "")).strip()),
            }
            unresolved = [m for m in re.findall(r"\{([^{}]+)\}", rsp_tpl) if m not in vars_map]
            if unresolved:
                raise RuntimeError(f"rsp template unresolved placeholders: {', '.join(sorted(set(unresolved)))}")
            rsp_effective = rsp_tpl.format(**vars_map)

        bridge_python_cmd = str(detection.get("bridge_python_cmd", shell_cfg.get("python_cmd", "python3"))).strip()
        if not bridge_python_cmd:
            bridge_python_cmd = "/usr/bin/python3"

        return {
            "detection": detection,
            "runtime_cfg": shell_cfg,
            "setup_prefix": setup_prefix,
            "urdf_path": urdf_path,
            "urdf_prepared": urdf_prepared,
            "runtime_urdf_path": runtime_urdf,
            "rsp_launch_mode": rsp_mode,
            "rsp_params_file": rsp_params_file,
            "rsp_effective_cmd": rsp_effective,
            "bridge_python_cmd": bridge_python_cmd,
        }

    def build_moveit_runtime_plan(self) -> Dict[str, object]:
        rviz_cfg = self._merged_rviz_config()
        base_plan = self.build_rviz_runtime_plan()
        runtime_cfg = dict(base_plan.get("runtime_cfg", {}))
        stack_mode = self._resolve_stack_mode(runtime_cfg)

        moveit_tpl = str(runtime_cfg.get("moveit_cmd_template", "")).strip()
        if not moveit_tpl:
            moveit_tpl = str(runtime_cfg.get("rviz_cmd_template", "")).strip()

        runtime_urdf = str(base_plan.get("runtime_urdf_path", "")).strip()
        rviz_cfg_path = str(runtime_cfg.get("rviz_config_path", "")).strip()
        vars_map = {
            "urdf_path": runtime_urdf,
            "urdf_path_q": shlex.quote(runtime_urdf),
            "rviz_config_path": rviz_cfg_path,
            "rviz_config_path_q": shlex.quote(rviz_cfg_path) if rviz_cfg_path else "",
        }

        unresolved = [m for m in re.findall(r"\{([^{}]+)\}", moveit_tpl) if m not in vars_map]
        if unresolved:
            raise RuntimeError(f"moveit template unresolved placeholders: {', '.join(sorted(set(unresolved)))}")
        moveit_cmd = moveit_tpl.format(**vars_map) if moveit_tpl else ""

        action_name = str(runtime_cfg.get("moveit_action_name", "/follow_joint_trajectory")).strip() or "/follow_joint_trajectory"
        joint_names = self._resolve_rviz_joint_names(str(base_plan.get("urdf_path", "")))
        bridge_python = str(base_plan.get("bridge_python_cmd", runtime_cfg.get("python_cmd", "python3"))).strip() or "python3"
        py_parts = shlex.split(bridge_python)
        py_cmd = " ".join([shlex.quote(v) for v in py_parts]) if py_parts else "python3"
        traj_bridge_cmd = (
            f"{py_cmd} -m teacher_console.core.ros2_follow_traj_bridge "
            f"--action-name {shlex.quote(action_name)} "
            + " ".join([f"--joint-name {shlex.quote(n)}" for n in joint_names])
        )

        use_internal_rsp = self._coerce_auto_bool(runtime_cfg.get("use_internal_rsp", "auto"), auto_default=False)
        use_internal_rviz = self._coerce_auto_bool(runtime_cfg.get("use_internal_rviz", True), auto_default=True)
        if stack_mode == "rviz":
            use_internal_rsp = True
            use_internal_rviz = True

        return {
            "stack_mode": stack_mode,
            "moveit_cmd": moveit_cmd,
            "traj_bridge_cmd": traj_bridge_cmd,
            "start_moveit": stack_mode == "moveit",
            "start_internal_rsp": bool(use_internal_rsp),
            "start_internal_rviz": bool(use_internal_rviz),
            "action_name": action_name,
            "base_plan": base_plan,
        }

    def start_moveit_stack(self) -> Dict[str, object]:
        rviz_cfg = self.config.setdefault("rviz", {})
        rviz_cfg["stack_mode"] = "moveit"
        return self.start_rviz_stack()

    def stop_moveit_stack(self) -> None:
        self.stop_rviz_stack()

    def run_rviz_preflight(self) -> Dict[str, object]:
        rviz_cfg = self._merged_rviz_config()
        checks: List[Dict[str, object]] = []
        timeout_s = float(rviz_cfg.get("preflight_timeout_s", 5.0))
        block_policy = str(rviz_cfg.get("preflight_block_policy", "critical_only")).strip().lower() or "critical_only"
        urdf_path = self.get_resolved_urdf_path()
        require_cfg = bool(rviz_cfg.get("require_config_file", True))
        rviz_cfg_path = str(rviz_cfg.get("rviz_config_path", "")).strip()
        detection = self.detect_ros_environment()
        selected = detection.get("selected", {}) if isinstance(detection.get("selected"), dict) else {}
        selected_setup = str(detection.get("selected_ros_setup_cmd", "")).strip()
        bridge_python_cmd = str(detection.get("bridge_python_cmd", "")).strip() or "/usr/bin/python3"
        runtime_plan: Dict[str, object] = {}
        requested_stack_mode = self._resolve_stack_mode(rviz_cfg)
        internal_rviz_needed = self._coerce_auto_bool(rviz_cfg.get("use_internal_rviz", True), auto_default=True)
        if requested_stack_mode == "rviz":
            internal_rviz_needed = True

        def add_check(
            check_id: str,
            name: str,
            ok: bool,
            detail: str,
            hint: str = "",
            severity: str = "error",
            critical: Optional[bool] = None,
            suggestion: str = "",
            command: str = "",
        ) -> None:
            sev = str(severity or "error").strip().lower()
            crit = bool(critical if critical is not None else sev == "error")
            checks.append(
                {
                    "check_id": str(check_id),
                    "name": str(name),
                    "ok": bool(ok),
                    "detail": str(detail),
                    "hint": str(hint),
                    "severity": sev,
                    "critical": crit,
                    "suggestion": str(suggestion),
                    "command": str(command),
                }
            )

        if selected_setup:
            add_check(
                "env.selected_setup",
                "ROS setup selected",
                True,
                selected_setup,
                severity="info",
                critical=False,
            )
        else:
            add_check(
                "env.selected_setup",
                "ROS setup selected",
                False,
                "no ROS setup command selected",
                hint="Configure ros_setup_cmd or enable auto_detect_ros",
                severity="error",
                critical=True,
                suggestion="Click 'Apply Suggestions (Session)' in RViz tab",
            )

        add_check(
            "stack.mode",
            "RViz stack mode",
            True,
            requested_stack_mode,
            severity="info",
            critical=False,
        )
        if requested_stack_mode == "moveit":
            moveit_cmd = str(rviz_cfg.get("moveit_cmd_template", "")).strip() or str(rviz_cfg.get("rviz_cmd_template", "")).strip()
            add_check(
                "moveit.command",
                "MoveIt launch command",
                bool(moveit_cmd),
                moveit_cmd or "empty",
                hint="Fill RViz/MoveIt command with ros2 launch <pkg> demo.launch.py",
                severity="error",
                critical=True,
            )

        if not urdf_path:
            add_check(
                "urdf.path",
                "URDF path",
                False,
                "model.urdf_path is empty",
                hint="Select URDF in top toolbar first",
                severity="error",
                critical=True,
            )
            urdf_exists = False
        else:
            urdf_exists = os.path.exists(urdf_path)
            add_check(
                "urdf.exists",
                "URDF exists",
                urdf_exists,
                urdf_path,
                hint="Check file path and permission",
                severity="error",
                critical=True,
            )

        if urdf_exists:
            try:
                ET.parse(urdf_path)
                add_check("urdf.parse", "URDF parse", True, "xml parse ok", severity="info", critical=False)
            except Exception as exc:
                add_check(
                    "urdf.parse",
                    "URDF parse",
                    False,
                    str(exc),
                    hint="Fix URDF syntax or xacro expansion result",
                    severity="error",
                    critical=True,
                )

        if require_cfg and internal_rviz_needed:
            if not rviz_cfg_path:
                add_check(
                    "rviz.cfg.path",
                    "RViz config",
                    False,
                    "rviz_config_path is empty",
                    hint="Select and save a .rviz file",
                    severity="error",
                    critical=True,
                )
            elif not os.path.exists(rviz_cfg_path):
                add_check(
                    "rviz.cfg.path",
                    "RViz config",
                    False,
                    f"not found: {rviz_cfg_path}",
                    hint="Check RViz config path",
                    severity="error",
                    critical=True,
                )
            else:
                add_check("rviz.cfg.path", "RViz config", True, rviz_cfg_path, severity="info", critical=False)
        else:
            add_check(
                "rviz.cfg.path",
                "RViz config",
                bool(rviz_cfg_path),
                rviz_cfg_path or "optional",
                severity="warning",
                critical=False,
            )

        joint_names: List[str] = []
        configured = rviz_cfg.get("joint_names", [])
        if isinstance(configured, list):
            joint_names = [str(v).strip() for v in configured if str(v).strip()]
        if len(joint_names) >= 6:
            joint_names = joint_names[:6]
        elif urdf_exists:
            try:
                joint_names = extract_revolute_joint_names(urdf_path, limit=6)
                add_check(
                    "joint.auto_resolve",
                    "Joint names auto resolve",
                    True,
                    ",".join(joint_names),
                    severity="info",
                    critical=False,
                )
            except Exception as exc:
                add_check(
                    "joint.auto_resolve",
                    "Joint names auto resolve",
                    False,
                    str(exc),
                    hint="Fill 6 joint names manually in RViz tab",
                    severity="error",
                    critical=True,
                )

        if len(joint_names) == 6:
            add_check("joint.count", "Joint name count", True, ",".join(joint_names), severity="info", critical=False)
        else:
            add_check(
                "joint.count",
                "Joint name count",
                False,
                f"need 6 names, got {len(joint_names)}",
                hint="Configure exactly 6 joint names",
                severity="error",
                critical=True,
            )

        if urdf_exists and len(joint_names) == 6:
            try:
                urdf_joint_names = set(self._extract_revolute_joint_names_from_urdf(urdf_path))
                missing = [n for n in joint_names if n not in urdf_joint_names]
                if missing:
                    add_check(
                        "joint.in_urdf",
                        "Joint names in URDF",
                        False,
                        f"missing: {', '.join(missing)}",
                        hint="Joint names must exactly match URDF names",
                        severity="error",
                        critical=True,
                    )
                else:
                    add_check("joint.in_urdf", "Joint names in URDF", True, "all matched", severity="info", critical=False)
            except Exception as exc:
                add_check(
                    "joint.in_urdf",
                    "Joint names in URDF",
                    False,
                    str(exc),
                    hint="Check URDF joint definitions",
                    severity="error",
                    critical=True,
                )

        urdf_links: set[str] = set()
        urdf_root_link = ""
        if urdf_exists:
            try:
                urdf_links = set(self._extract_link_names_from_urdf(urdf_path))
                urdf_root_link = self.get_urdf_root_link(urdf_path)
                add_check(
                    "urdf.root_link",
                    "URDF root link",
                    bool(urdf_root_link),
                    urdf_root_link or "not detected",
                    severity="info",
                    critical=False,
                )
            except Exception as exc:
                add_check(
                    "urdf.root_link",
                    "URDF root link",
                    False,
                    str(exc),
                    hint="Check URDF link tree definition",
                    severity="warning",
                    critical=False,
                )

        if rviz_cfg_path and os.path.exists(rviz_cfg_path):
            try:
                cfg_text = Path(rviz_cfg_path).read_text(encoding="utf-8", errors="ignore")
                has_robot_model = "rviz_default_plugins/RobotModel" in cfg_text or "Class: RobotModel" in cfg_text
                add_check(
                    "rviz.robot_model",
                    "RViz RobotModel display",
                    has_robot_model,
                    "RobotModel found" if has_robot_model else "RobotModel display missing",
                    hint="In RViz: Add -> RobotModel, then save .rviz",
                    severity="warning",
                    critical=False,
                )
                fixed_frame = self._extract_rviz_fixed_frame(cfg_text)
                if fixed_frame:
                    if fixed_frame.lower() == "map":
                        add_check(
                            "rviz.fixed_frame",
                            "RViz Fixed Frame",
                            False,
                            "Fixed Frame is map",
                            hint=f"Change to {urdf_root_link or 'base_link'} and save the .rviz file",
                            severity="warning",
                            critical=False,
                        )
                    else:
                        add_check(
                            "rviz.fixed_frame",
                            "RViz Fixed Frame",
                            True,
                            fixed_frame,
                            severity="info",
                            critical=False,
                        )
                else:
                    add_check(
                        "rviz.fixed_frame",
                        "RViz Fixed Frame",
                        False,
                        "Fixed Frame not found in config",
                        hint="Set Fixed Frame in Global Options",
                        severity="warning",
                        critical=False,
                    )

                if fixed_frame and urdf_links:
                    mode = str(rviz_cfg.get("mode", "custom")).strip().lower() or "custom"
                    fixed_ok = fixed_frame in urdf_links
                    if fixed_ok:
                        add_check(
                            "rviz.fixed_frame_in_urdf",
                            "Fixed frame in URDF links",
                            True,
                            fixed_frame,
                            severity="info",
                            critical=False,
                        )
                    else:
                        if mode == "auto" and urdf_root_link:
                            rewritten = self._rewrite_rviz_fixed_frame(rviz_cfg_path, urdf_root_link)
                            if rewritten:
                                add_check(
                                    "rviz.fixed_frame_in_urdf",
                                    "Fixed frame in URDF links",
                                    True,
                                    f"auto corrected from '{fixed_frame}' to '{urdf_root_link}'",
                                    severity="warning",
                                    critical=False,
                                    suggestion="Re-open RViz config and confirm fixed frame",
                                )
                            else:
                                add_check(
                                    "rviz.fixed_frame_in_urdf",
                                    "Fixed frame in URDF links",
                                    False,
                                    f"'{fixed_frame}' not found in URDF links",
                                    hint=f"Set fixed frame to {urdf_root_link}",
                                    severity="error",
                                    critical=True,
                                )
                        else:
                            add_check(
                                "rviz.fixed_frame_in_urdf",
                                "Fixed frame in URDF links",
                                False,
                                f"'{fixed_frame}' not found in URDF links",
                                hint=f"Set fixed frame to {urdf_root_link or 'URDF root link'}",
                                severity="error",
                                critical=True,
                                suggestion="Use Auto Configure from URDF to sync fixed frame",
                            )
            except Exception as exc:
                add_check(
                    "rviz.cfg.parse",
                    "RViz config parse",
                    False,
                    str(exc),
                    hint="Check RViz config content",
                    severity="error",
                    critical=True,
                )

        rsp_launch_mode = str(rviz_cfg.get("rsp_launch_mode", "params_file")).strip().lower() or "params_file"
        rsp_tpl = str(rviz_cfg.get("rsp_cmd_template", "")).strip()
        if rsp_launch_mode == "params_file":
            add_check(
                "rsp.template",
                "RSP launch mode",
                True,
                "params_file",
                hint="RSP command template is optional in params_file mode",
                severity="info",
                critical=False,
            )
        else:
            if not rsp_tpl:
                add_check(
                    "rsp.template",
                    "RSP command template",
                    False,
                    "rviz.rsp_cmd_template is empty",
                    hint="Fill RSP command in RViz tab",
                    severity="error",
                    critical=True,
                )
            else:
                unresolved = [
                    m
                    for m in re.findall(r"\{([^{}]+)\}", rsp_tpl)
                    if m not in ("urdf_path", "urdf_path_q", "rviz_config_path", "rviz_config_path_q")
                ]
                if unresolved:
                    add_check(
                        "rsp.template",
                        "RSP command template",
                        False,
                        f"unresolved placeholders: {', '.join(sorted(set(unresolved)))}",
                        hint="Use only {urdf_path}/{urdf_path_q}/{rviz_config_path}/{rviz_config_path_q}",
                        severity="error",
                        critical=True,
                    )
                else:
                    try:
                        vars_map = {
                            "urdf_path": urdf_path,
                            "urdf_path_q": shlex.quote(urdf_path) if urdf_path else "",
                            "rviz_config_path": rviz_cfg_path,
                            "rviz_config_path_q": shlex.quote(rviz_cfg_path) if rviz_cfg_path else "",
                        }
                        preview = rsp_tpl.format(**vars_map)
                        add_check(
                            "rsp.template",
                            "RSP command template",
                            bool(preview.strip()),
                            preview.strip() or "empty after format",
                            hint="Check RSP command and URDF placeholder",
                            severity="error",
                            critical=True,
                        )
                    except Exception as exc:
                        add_check(
                            "rsp.template",
                            "RSP command template",
                            False,
                            str(exc),
                            hint="Fix template placeholders or quoting",
                            severity="error",
                            critical=True,
                        )

        add_check(
            "env.ros2",
            "ros2 command",
            bool(selected.get("ros2_ok", False)),
            str(selected.get("ros2_detail", "")) or "unknown",
            hint="Check ros_setup_cmd/workspace_setup_cmd",
            severity="error",
            critical=True,
            command="command -v ros2",
        )
        add_check(
            "env.rviz2",
            "rviz2 command",
            bool(selected.get("rviz2_ok", False)),
            str(selected.get("rviz2_detail", "")) or "unknown",
            hint="Install ros-humble-rviz2 (or matching distro)",
            severity="error",
            critical=True,
            command="command -v rviz2",
        )

        shell_cfg = dict(rviz_cfg)
        if selected_setup:
            shell_cfg["ros_setup_cmd"] = selected_setup
        setup_prefix = self._build_rviz_setup_prefix(shell_cfg)

        rsp_ok = False
        rsp_cmd = "ros2 pkg executables robot_state_publisher"
        rc_rsp, out_rsp, err_rsp = self._run_shell_with_setup(setup_prefix, rsp_cmd, timeout_s)
        rsp_detail = out_rsp.strip() or err_rsp.strip() or f"return code {rc_rsp}"
        if rc_rsp == 0 and "robot_state_publisher" in out_rsp:
            rsp_ok = True
        if not rsp_ok:
            rsp_fallback_cmd = "ros2 pkg prefix robot_state_publisher"
            rc_fb, out_fb, err_fb = self._run_shell_with_setup(setup_prefix, rsp_fallback_cmd, timeout_s)
            if rc_fb == 0:
                rsp_ok = True
                rsp_detail = f"{rsp_detail} | fallback prefix: {out_fb.strip() or err_fb.strip()}"
            else:
                rsp_detail = f"{rsp_detail} | fallback: {out_fb.strip() or err_fb.strip() or f'return code {rc_fb}'}"

        add_check(
            "env.rsp_pkg",
            "robot_state_publisher package",
            rsp_ok,
            rsp_detail,
            hint="Install ros-humble-robot-state-publisher (or matching distro)",
            severity="error",
            critical=True,
            command=rsp_cmd,
        )

        py_parts = shlex.split(bridge_python_cmd)
        py_cmd = " ".join([shlex.quote(v) for v in py_parts]) if py_parts else "python3"
        rclpy_cmd = f"{py_cmd} -c \"import rclpy,sys; print('rclpy ok'); print(sys.executable)\""
        rc, out, err = self._run_shell_with_setup(setup_prefix, rclpy_cmd, timeout_s)
        add_check(
            "env.rclpy",
            "rclpy import",
            rc == 0,
            out.strip() or err.strip() or f"return code {rc}",
            hint="Switch RViz bridge to system ROS python or install ROS bindings in current env",
            severity="error",
            critical=True,
            command=rclpy_cmd,
        )

        try:
            runtime_plan = self.build_rviz_runtime_plan()
            prepared = runtime_plan.get("urdf_prepared", {})
            if not isinstance(prepared, dict):
                prepared = {}

            missing_uris = [str(v).strip() for v in prepared.get("missing_uris", []) if str(v).strip()]
            rewritten_uris = [str(v).strip() for v in prepared.get("rewritten_uris", []) if str(v).strip()]
            runtime_urdf_path = str(runtime_plan.get("runtime_urdf_path", urdf_path)).strip() or urdf_path
            used_fallback = bool(prepared.get("used_fallback", False))

            if missing_uris:
                add_check(
                    "urdf.resource_resolve",
                    "URDF package resource resolve",
                    False,
                    f"unresolved package uri count={len(missing_uris)}",
                    hint="Check package path or install/source the URDF package workspace",
                    severity="error",
                    critical=True,
                    suggestion="Use auto_fallback and ensure meshes exist under package root",
                )
            else:
                detail = (
                    f"fallback to file:// with {len(rewritten_uris)} replacements"
                    if used_fallback
                    else "all package resources resolved via ros2 package path"
                )
                add_check(
                    "urdf.resource_resolve",
                    "URDF package resource resolve",
                    True,
                    f"{detail} | runtime urdf: {runtime_urdf_path}",
                    severity="warning" if used_fallback else "info",
                    critical=False,
                )

            rsp_effective_cmd = str(runtime_plan.get("rsp_effective_cmd", "")).strip()
            probe_timeout_s = float(rviz_cfg.get("preflight_rsp_probe_timeout_s", 2.5))
            probe_ok, probe_detail = self._probe_rsp_launch(setup_prefix, rsp_effective_cmd, probe_timeout_s)
            add_check(
                "rsp.launch_probe",
                "RSP launch probe",
                probe_ok,
                probe_detail,
                hint="Check URDF content, rsp params, and ros_setup/workspace_setup chain",
                severity="error",
                critical=True,
                command=rsp_effective_cmd,
                suggestion="Open RViz log and copy rsp tail for diagnosis",
            )
        except Exception as exc:
            add_check(
                "runtime.plan",
                "RViz runtime plan",
                False,
                str(exc),
                hint="Check rviz settings: rsp_launch_mode / urdf_resource_mode / rsp template",
                severity="error",
                critical=True,
            )

        all_ok = all(bool(c.get("ok", False)) for c in checks)
        if block_policy == "all":
            blocking_failed = any(not bool(c.get("ok", False)) for c in checks)
        elif block_policy == "none":
            blocking_failed = False
        else:
            blocking_failed = any((not bool(c.get("ok", False))) and bool(c.get("critical", False)) for c in checks)

        report_payload = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "checks": checks,
            "detection": detection,
            "effective_config": {
                "ros_setup_cmd": str(shell_cfg.get("ros_setup_cmd", "")).strip(),
                "workspace_setup_cmd": str(shell_cfg.get("workspace_setup_cmd", "")).strip(),
                "rviz_config_path": rviz_cfg_path,
                "joint_names": joint_names,
                "bridge_python_cmd": bridge_python_cmd,
                "env_mode": str(rviz_cfg.get("env_mode", "system_ros_subprocess")),
                "runtime_urdf_path": str(runtime_plan.get("runtime_urdf_path", urdf_path)).strip() or urdf_path,
                "rsp_params_file": str(runtime_plan.get("rsp_params_file", "")).strip(),
                "rsp_launch_mode": str(runtime_plan.get("rsp_launch_mode", rviz_cfg.get("rsp_launch_mode", "params_file"))),
                "rsp_effective_cmd": str(runtime_plan.get("rsp_effective_cmd", "")).strip(),
                "stack_mode": requested_stack_mode,
                "moveit_cmd": str(rviz_cfg.get("moveit_cmd_template", "")).strip(),
            },
        }
        report_path = self._write_rviz_diagnose_report(report_payload)

        self.append_log(
            "INFO",
            "RVIZ_PRE",
            f"preflight {'ok' if all_ok else 'failed'} (blocking={bool(blocking_failed)}) with {len(checks)} checks",
        )
        if report_path:
            self.append_log("INFO", "RVIZ_PRE", f"diagnose report: {report_path}")
        return {
            "ok": all_ok,
            "blocking_failed": bool(blocking_failed),
            "checks": checks,
            "joint_names": joint_names,
            "detection": detection,
            "effective_config": report_payload.get("effective_config", {}),
            "bridge_python_cmd": bridge_python_cmd,
            "block_policy": block_policy,
            "report_path": report_path,
            "runtime_plan": runtime_plan,
        }

    def _resolve_rviz_joint_names(self, urdf_path: str) -> List[str]:
        configured = self.config.get("rviz", {}).get("joint_names", [])
        if isinstance(configured, list):
            names = [str(v).strip() for v in configured if str(v).strip()]
            if len(names) >= 6:
                return names[:6]
        try:
            return extract_revolute_joint_names(urdf_path, limit=6)
        except Exception as exc:
            self.state.add_alarm(f"rviz joint names fallback: {exc}")
            return fallback_joint_names(6)


    def _rviz_profile_snapshot_payload(self) -> Dict[str, object]:
        rviz_cfg = self.config.get("rviz", {})
        return {
            "rviz": {
                "ros_setup_cmd": str(rviz_cfg.get("ros_setup_cmd", "")).strip(),
                "workspace_setup_cmd": str(rviz_cfg.get("workspace_setup_cmd", "")).strip(),
                "rsp_cmd_template": str(rviz_cfg.get("rsp_cmd_template", "")).strip(),
                "rviz_cmd_template": str(rviz_cfg.get("rviz_cmd_template", "")).strip(),
                "rviz_config_path": str(rviz_cfg.get("rviz_config_path", "")).strip(),
                "joint_names": [str(v).strip() for v in rviz_cfg.get("joint_names", []) if str(v).strip()],
                "mode": str(rviz_cfg.get("mode", "custom")).strip() or "custom",
                "env_mode": str(rviz_cfg.get("env_mode", "system_ros_subprocess")).strip() or "system_ros_subprocess",
                "python_cmd": str(rviz_cfg.get("python_cmd", "auto")).strip() or "auto",
                "auto_detect_ros": bool(rviz_cfg.get("auto_detect_ros", True)),
                "preferred_distro": str(rviz_cfg.get("preferred_distro", "humble")).strip() or "humble",
                "preflight_block_policy": str(rviz_cfg.get("preflight_block_policy", "critical_only")).strip()
                or "critical_only",
                "urdf_resource_mode": str(rviz_cfg.get("urdf_resource_mode", "auto_fallback")).strip() or "auto_fallback",
                "rsp_launch_mode": str(rviz_cfg.get("rsp_launch_mode", "params_file")).strip() or "params_file",
                "temp_runtime_dir": str(rviz_cfg.get("temp_runtime_dir", ".runtime/rviz")).strip() or ".runtime/rviz",
                "preflight_rsp_probe_timeout_s": float(rviz_cfg.get("preflight_rsp_probe_timeout_s", 2.5)),
                "ui_rsp_cmd_height": int(float(rviz_cfg.get("ui_rsp_cmd_height", 36))),
                "ui_rviz_cmd_height": int(float(rviz_cfg.get("ui_rviz_cmd_height", 36))),
                "ui_async_tasks": bool(rviz_cfg.get("ui_async_tasks", True)),
                "default_urdf_profile": str(rviz_cfg.get("default_urdf_profile", "URDFDummy4")).strip() or "URDFDummy4",
                "stack_mode": str(rviz_cfg.get("stack_mode", "auto")).strip() or "auto",
                "ui_cmd_single_line": bool(rviz_cfg.get("ui_cmd_single_line", True)),
                "use_internal_rsp": rviz_cfg.get("use_internal_rsp", "auto"),
                "use_internal_rviz": rviz_cfg.get("use_internal_rviz", True),
                "moveit_cmd_template": str(rviz_cfg.get("moveit_cmd_template", "")).strip(),
                "moveit_action_name": str(rviz_cfg.get("moveit_action_name", "/follow_joint_trajectory")).strip()
                or "/follow_joint_trajectory",
                "moveit_require_enabled": bool(rviz_cfg.get("moveit_require_enabled", True)),
                "moveit_preempt_conflicts": bool(rviz_cfg.get("moveit_preempt_conflicts", False)),
                "perf": {
                    "publish_hz_when_rviz": float((rviz_cfg.get("perf", {}) or {}).get("publish_hz_when_rviz", 15)),
                    "poll_hz_when_rviz": float((rviz_cfg.get("perf", {}) or {}).get("poll_hz_when_rviz", 20)),
                    "ui_status_refresh_ms": int(float((rviz_cfg.get("perf", {}) or {}).get("ui_status_refresh_ms", 1000))),
                    "log_lines_per_sec": int(float((rviz_cfg.get("perf", {}) or {}).get("log_lines_per_sec", 30))),
                },
            },
            "model": {
                "urdf_path": str(self.config.get("model", {}).get("urdf_path", "")),
            },
        }

    def auto_configure_rviz_from_urdf(self, overwrite: bool = True, backup: bool = True) -> Dict[str, object]:
        rviz_cfg = self.config.setdefault("rviz", {})
        urdf_path = self.get_resolved_urdf_path()
        if not urdf_path:
            raise RuntimeError("URDF is empty. Please click Select URDF in top toolbar first.")
        if not os.path.exists(urdf_path):
            raise FileNotFoundError(f"urdf not found: {urdf_path}")
        try:
            ET.parse(urdf_path)
        except Exception as exc:
            raise RuntimeError(f"urdf parse failed: {exc}") from exc

        joint_names = extract_revolute_joint_names(urdf_path, limit=6)

        project_root = Path(self.config_path).resolve().parent.parent
        profile_dir = str(rviz_cfg.get("profile_dir", "rviz_profiles")).strip() or "rviz_profiles"
        profile_root = (project_root / profile_dir).resolve()
        profile_root.mkdir(parents=True, exist_ok=True)

        backup_profile_path = ""
        if backup:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_prefix = str(rviz_cfg.get("auto_backup_prefix", "backup_before_auto")).strip() or "backup_before_auto"
            backup_file = (profile_root / f"{backup_prefix}_{ts}.yaml").resolve()
            payload = self._rviz_profile_snapshot_payload()
            backup_file.write_text(
                yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
            backup_profile_path = str(backup_file)

        auto_profile_name = str(rviz_cfg.get("auto_profile_name", "auto_generated.rviz")).strip() or "auto_generated.rviz"
        auto_rviz_path = (profile_root / auto_profile_name).resolve()
        urdf_root_link = self.get_urdf_root_link(urdf_path)
        fixed_frame = urdf_root_link or str(rviz_cfg.get("auto_fixed_frame", "base_link")).strip() or "base_link"
        generated_rviz_config_path = write_default_rviz(str(auto_rviz_path), fixed_frame=fixed_frame)

        default_ros_setup = str(rviz_cfg.get("ros_setup_cmd", "")).strip() or "source /opt/ros/humble/setup.bash"
        workspace_setup = str(rviz_cfg.get("workspace_setup_cmd", "")).strip()
        default_rsp_cmd = (
            "ros2 run robot_state_publisher robot_state_publisher "
            "--ros-args -p robot_description:=\"$(cat '{urdf_path}')\""
        )
        default_rviz_cmd = "rviz2 -d '{rviz_config_path}'"

        updates: Dict[str, object] = {
            "ros_setup_cmd": default_ros_setup,
            "workspace_setup_cmd": workspace_setup,
            "rsp_cmd_template": default_rsp_cmd,
            "rviz_cmd_template": default_rviz_cmd,
            "rviz_config_path": str(generated_rviz_config_path),
            "joint_names": list(joint_names),
            "rsp_launch_mode": "params_file",
            "urdf_resource_mode": "auto_fallback",
            "auto_fixed_frame": fixed_frame,
            "frame_id": fixed_frame,
        }

        applied_fields: List[str] = []
        for key, value in updates.items():
            if overwrite:
                rviz_cfg[key] = value
                applied_fields.append(key)
                continue
            current = rviz_cfg.get(key)
            empty = current is None or current == "" or current == []
            if empty:
                rviz_cfg[key] = value
                applied_fields.append(key)

        rviz_cfg["mode"] = "auto"
        if "mode" not in applied_fields:
            applied_fields.append("mode")

        self.save_config()
        self.append_log("INFO", "RVIZ", f"rviz auto-config done from urdf: {urdf_path}")
        if backup_profile_path:
            self.append_log("INFO", "RVIZ", f"rviz auto-config backup: {backup_profile_path}")

        preflight_ok = True
        preflight_checks: List[Dict[str, object]] = []
        if bool(rviz_cfg.get("auto_run_preflight", True)):
            preflight = self.run_rviz_preflight()
            preflight_ok = not bool(preflight.get("blocking_failed", False))
            preflight_checks = list(preflight.get("checks", []))
            if bool(preflight.get("blocking_failed", False)):
                self.append_log("WARN", "RVIZ", "rviz auto-config preflight has failures")

        return {
            "urdf_path": urdf_path,
            "urdf_root_link": urdf_root_link,
            "joint_names": list(rviz_cfg.get("joint_names", [])),
            "generated_rviz_config_path": str(rviz_cfg.get("rviz_config_path", "")),
            "backup_profile_path": backup_profile_path,
            "applied_fields": applied_fields,
            "preflight_ok": preflight_ok,
            "preflight_checks": preflight_checks,
        }

    def start_rviz_stack(self) -> Dict[str, object]:
        urdf_path = self.get_resolved_urdf_path()
        if not urdf_path:
            raise RuntimeError("urdf_path is empty")
        if not os.path.exists(urdf_path):
            raise FileNotFoundError(f"urdf not found: {urdf_path}")

        rviz_cfg = self._merged_rviz_config()
        moveit_plan = self.build_moveit_runtime_plan()
        stack_mode = str(moveit_plan.get("stack_mode", self._resolve_stack_mode(rviz_cfg))).strip().lower() or "rviz"
        require_cfg = bool(rviz_cfg.get("require_config_file", True))
        cfg_path = str(rviz_cfg.get("rviz_config_path", "")).strip()
        internal_rviz_needed = bool(moveit_plan.get("start_internal_rviz", True))
        if require_cfg and internal_rviz_needed and not cfg_path:
            raise RuntimeError("rviz_config_path is required when rviz.require_config_file=true")

        preflight = self.run_rviz_preflight()
        if bool(preflight.get("blocking_failed", False)):
            lines = []
            include_noncritical = str(preflight.get("block_policy", "critical_only")).strip().lower() == "all"
            for chk in preflight.get("checks", []):
                if bool(chk.get("ok", False)):
                    continue
                if (not include_noncritical) and (not bool(chk.get("critical", False))):
                    continue
                check_id = str(chk.get("check_id", "")).strip()
                hint = str(chk.get("hint", "")).strip()
                suggestion = str(chk.get("suggestion", "")).strip()
                cmd = str(chk.get("command", "")).strip()
                tail = f" | hint: {hint}" if hint else ""
                if suggestion:
                    tail += f" | suggestion: {suggestion}"
                if cmd:
                    tail += f" | cmd: {cmd}"
                prefix = f"[{check_id}] " if check_id else ""
                lines.append(f"- {prefix}{chk.get('name', 'check')}: {chk.get('detail', '')}{tail}")
            msg = "rviz preflight failed:\n" + "\n".join(lines)
            self.append_log("ERROR", "RVIZ", msg)
            raise RuntimeError(msg)
        if not bool(preflight.get("ok", False)):
            warn_lines: List[str] = []
            for chk in preflight.get("checks", []):
                if bool(chk.get("ok", False)):
                    continue
                warn_lines.append(f"{chk.get('name', 'check')}: {chk.get('detail', '')}")
            if warn_lines:
                self.append_log("WARN", "RVIZ", "preflight warnings: " + " | ".join(warn_lines))

        joint_names = list(preflight.get("joint_names", []))
        runtime_cfg = dict(rviz_cfg)
        runtime_cfg["joint_names"] = list(joint_names)
        runtime_plan = preflight.get("runtime_plan", {}) if isinstance(preflight.get("runtime_plan"), dict) else {}
        effective_cfg = preflight.get("effective_config", {})
        if isinstance(effective_cfg, dict):
            if str(effective_cfg.get("ros_setup_cmd", "")).strip():
                runtime_cfg["ros_setup_cmd"] = str(effective_cfg.get("ros_setup_cmd", "")).strip()
            if str(effective_cfg.get("workspace_setup_cmd", "")).strip():
                runtime_cfg["workspace_setup_cmd"] = str(effective_cfg.get("workspace_setup_cmd", "")).strip()
            if str(effective_cfg.get("rsp_launch_mode", "")).strip():
                runtime_cfg["rsp_launch_mode"] = str(effective_cfg.get("rsp_launch_mode", "")).strip()
        bridge_python_cmd = str(preflight.get("bridge_python_cmd", runtime_cfg.get("python_cmd", "python3"))).strip() or "python3"
        runtime_urdf_path = str(runtime_plan.get("runtime_urdf_path", urdf_path)).strip() or urdf_path
        rsp_params_file = str(runtime_plan.get("rsp_params_file", "")).strip()
        rsp_launch_mode = str(runtime_plan.get("rsp_launch_mode", runtime_cfg.get("rsp_launch_mode", "params_file"))).strip()
        moveit_cmd = str(moveit_plan.get("moveit_cmd", "")).strip()
        traj_bridge_cmd = str(moveit_plan.get("traj_bridge_cmd", "")).strip()
        start_moveit = bool(moveit_plan.get("start_moveit", False))
        start_internal_rsp = bool(moveit_plan.get("start_internal_rsp", True))
        start_internal_rviz = bool(moveit_plan.get("start_internal_rviz", True))

        self.rviz_runtime.start(
            runtime_cfg,
            urdf_path=urdf_path,
            joint_names=joint_names,
            bridge_python_cmd=bridge_python_cmd,
            rsp_params_file=rsp_params_file,
            resolved_urdf_for_runtime=runtime_urdf_path,
            stack_mode=stack_mode,
            moveit_cmd=moveit_cmd,
            traj_bridge_cmd=traj_bridge_cmd,
            start_moveit=start_moveit,
            start_internal_rviz=start_internal_rviz,
            start_internal_rsp=start_internal_rsp,
        )
        self.set_rviz_runtime_active(True)
        try:
            live_joints = self._map_joints_for_rviz(self.state.snapshot().joints_deg)
            self.rviz_runtime.publish_joints(live_joints)
        except Exception:
            pass
        if runtime_urdf_path != urdf_path:
            self.append_log("WARN", "RVIZ", f"using runtime fallback urdf: {runtime_urdf_path}")
        if rsp_params_file:
            self.append_log("INFO", "RVIZ", f"rsp params file: {rsp_params_file}")
        if moveit_cmd and stack_mode == "moveit":
            self.append_log("INFO", "RVIZ", f"moveit command: {moveit_cmd}")
        self.state.add_alarm("rviz stack started")
        self.append_log("INFO", "RVIZ", f"rviz stack started (mode={stack_mode})")
        return {
            "urdf_path": urdf_path,
            "runtime_urdf_path": runtime_urdf_path,
            "joint_names": joint_names,
            "bridge_python_cmd": bridge_python_cmd,
            "rsp_params_file": rsp_params_file,
            "rsp_launch_mode": rsp_launch_mode,
            "detection": preflight.get("detection", {}),
            "report_path": preflight.get("report_path", ""),
            "stack_mode": stack_mode,
            "moveit_cmd": moveit_cmd,
            "traj_bridge_cmd": traj_bridge_cmd,
            "start_internal_rsp": start_internal_rsp,
            "start_internal_rviz": start_internal_rviz,
        }

    def stop_rviz_stack(self) -> None:
        self.rviz_runtime.stop()
        self.set_rviz_runtime_active(False)
        self._traj_cancel_evt.set()
        self.release_control("moveit_execute")
        self.state.add_alarm("rviz stack stopped")
        self.append_log("INFO", "RVIZ", "rviz stack stopped")

    def get_rviz_status(self) -> Dict[str, object]:
        status = self.rviz_runtime.get_status()
        detection = dict(self._rviz_last_env_detection)
        rviz_cfg = self._merged_rviz_config()
        return {
            "bridge_running": status.bridge_running,
            "rsp_running": status.rsp_running,
            "rviz_running": status.rviz_running,
            "traj_bridge_running": status.traj_bridge_running,
            "moveit_running": status.moveit_running,
            "last_error": status.last_error,
            "last_error_source": status.last_error_source,
            "joint_names": list(status.joint_names),
            "urdf_path": status.urdf_path,
            "last_exit_codes": dict(status.last_exit_codes),
            "last_commands": dict(status.last_commands),
            "last_log_tail": dict(status.last_log_tail),
            "env_mode": str(rviz_cfg.get("env_mode", "system_ros_subprocess")),
            "detected_distro": str(detection.get("detected_distro", "")),
            "bridge_python_cmd": str(
                detection.get("bridge_python_cmd", status.last_commands.get("bridge_python_cmd", ""))
            ).strip(),
            "selected_ros_setup_cmd": str(detection.get("selected_ros_setup_cmd", "")).strip(),
            "session_overrides": dict(self._rviz_session_overrides),
            "env_can_launch": bool(detection.get("can_launch", False)),
            "env_detection": detection,
            "stack_mode": self._resolve_stack_mode(rviz_cfg),
            "control_owner": self.get_control_owner(),
        }

    def connect_serial(self, port: Optional[str] = None) -> None:
        serial_cfg = self.config["serial"]
        port = port or serial_cfg.get("port", "/dev/ttyACM0")
        self.config["serial"]["port"] = port
        self.serial_client.connect(
            port=port,
            baudrate=int(serial_cfg.get("baudrate", 115200)),
            timeout=float(serial_cfg.get("timeout_s", 0.05)),
        )

        if bool(self.config.get("runtime", {}).get("auto_sync_on_connect", True)):
            self.poller.start()

    def disconnect_serial(self) -> None:
        self.stop_program()
        self.stop_zero_gravity()
        self.stop_impedance()
        self._traj_cancel_evt.set()
        self.release_control("moveit_execute")
        self.poller.stop()
        self.serial_client.disconnect()

    def start_sync(self) -> None:
        self.poller.start()
        self.state.add_alarm("sync started (#GETJPOS polling)")

    def stop_sync(self) -> None:
        self.poller.stop()
        self.state.add_alarm("sync stopped")

    def is_syncing(self) -> bool:
        return self.poller.is_running()

    def start_robot(self) -> None:
        self.protocol.start()
        self.state.set_enabled(True)

    def home_robot(self) -> None:
        snap = self.state.snapshot()
        if not snap.connected:
            raise RuntimeError("not connected")
        if not snap.enabled:
            raise RuntimeError("robot is not enabled, send !START first")
        timeout_s = float(self.config.get("runtime", {}).get("home_timeout_s", 12.0))
        self.protocol.home(timeout_s=timeout_s)
        self.state.add_alarm("home: command sent")

    def disable_robot(self) -> None:
        self.stop_program()
        self.stop_zero_gravity()
        self.stop_impedance()
        try:
            self.protocol.zero_currents()
        except Exception:
            pass
        self.protocol.disable()
        self.state.set_enabled(False)

    def _emergency_stop_via_temp_serial(self) -> bool:
        serial_cfg = self.config.get("serial", {})
        port = str(serial_cfg.get("port", "")).strip()
        if not port:
            self.state.add_alarm("emergency stop temp serial failed: serial port is empty")
            return False
        try:
            with serial.Serial(
                port=port,
                baudrate=int(serial_cfg.get("baudrate", 115200)),
                timeout=float(serial_cfg.get("timeout_s", 0.05)),
                write_timeout=0.2,
            ) as ser:
                for cmd in ("!STOP\n", "$0,0,0,0,0,0\n", "!DISABLE\n"):
                    ser.write(cmd.encode("utf-8"))
                    ser.flush()
                    time.sleep(0.05)
            self.state.add_alarm("emergency stop sent via temporary serial channel")
            return True
        except Exception as exc:
            self.state.add_alarm(f"emergency stop temp serial failed: {exc}")
            return False

    def emergency_stop(self) -> EmergencyStopResult:
        script_interrupted = False
        used_temp_serial = False
        temp_serial_ok = False
        reconnect_policy = str(self.config.get("terminal", {}).get("post_estop_reconnect", "ask")).strip().lower()
        if reconnect_policy not in ("ask", "auto", "never"):
            reconnect_policy = "ask"

        try:
            script_interrupted = self.stop_terminal_script()
        except Exception as exc:
            self.state.add_alarm(f"emergency stop: script interrupt failed: {exc}")

        self.stop_program()
        self.stop_zero_gravity()
        self.stop_impedance()

        if self.serial_client.is_connected():
            self.protocol.emergency_stop_disable()
        else:
            used_temp_serial = True
            temp_serial_ok = self._emergency_stop_via_temp_serial()

        self.state.set_enabled(False)
        parts = ["Emergency stop sent: !STOP + $0... + !DISABLE"]
        if script_interrupted:
            parts.append("script interrupted")
        if used_temp_serial:
            parts.append("temporary serial used" if temp_serial_ok else "temporary serial failed")
        message = "; ".join(parts)
        self.state.add_alarm(message)
        return EmergencyStopResult(
            script_interrupted=script_interrupted,
            used_temp_serial=used_temp_serial,
            temp_serial_ok=temp_serial_ok,
            reconnect_policy=reconnect_policy,
            message=message,
        )

    def send_manual_command(self, cmd: str, wait_reply: bool = False, timeout_s: float = 0.3) -> str:
        return self.protocol.manual_command(cmd, wait_reply=wait_reply, timeout_s=timeout_s)

    def set_led_enable(self, enabled: bool) -> str:
        return self.protocol.led_on() if enabled else self.protocol.led_off()

    def set_rgb_enable(self, enabled: bool) -> str:
        if enabled:
            try:
                self.protocol.led_on()
            except Exception:
                pass
            return self.protocol.rgb_on()
        ret = self.protocol.rgb_off()
        try:
            self.protocol.led_off()
        except Exception:
            pass
        return ret

    def set_rgb_mode(self, mode: int) -> str:
        return self.protocol.set_rgb_mode(mode)

    def set_rgb_color(self, r: int, g: int, b: int) -> str:
        return self.protocol.set_rgb_color(r, g, b)

    def get_rgb_status(self) -> str:
        return self.protocol.get_rgb()

    def get_mode_status(self) -> str:
        return self.protocol.get_mode()

    def get_enable_status(self) -> str:
        return self.protocol.get_enable()

    def _ensure_loops_ready(self) -> None:
        if self.model is None:
            reason = self.model_error if self.model_error else "unknown model error"
            raise RuntimeError(f"model is not loaded: {reason}")

        hz = float(self.config["runtime"]["control_hz"])
        if self.zero_loop is None:
            self.zero_loop = ZeroGravityLoop(
                protocol=self.protocol,
                state=self.state,
                model=self.model,
                k_tau2i=self.control.k_tau2i,
                i_bias=self.control.i_bias,
                current_limit_a=self.control.current_limit_a,
                hz=hz,
            )

    def _ensure_no_moveit_control_conflict(self, action: str) -> None:
        owner = self.get_control_owner()
        if owner and owner != "moveit_execute":
            return
        if owner == "moveit_execute":
            raise RuntimeError(f"{action} is blocked: control is owned by moveit_execute")
        if self.imp_loop is None:
            self.imp_loop = ImpedanceLoop(
                protocol=self.protocol,
                state=self.state,
                model=self.model,
                k_tau2i=self.control.k_tau2i,
                i_bias=self.control.i_bias,
                kp=self.control.kp,
                kd=self.control.kd,
                current_limit_a=self.control.current_limit_a,
                hz=hz,
            )

    def start_zero_gravity(self) -> None:
        self._ensure_no_moveit_control_conflict("zero gravity")
        if not self.state.snapshot().enabled:
            raise RuntimeError("robot is not enabled, send !START first")
        self._ensure_loops_ready()
        self.stop_impedance()
        assert self.zero_loop is not None
        self.zero_loop.start()
        self.state.set_mode(5)

    def stop_zero_gravity(self) -> None:
        if self.zero_loop:
            self.zero_loop.stop()

    def start_impedance(self) -> None:
        self._ensure_no_moveit_control_conflict("impedance")
        if not self.state.snapshot().enabled:
            raise RuntimeError("robot is not enabled, send !START first")
        self._ensure_loops_ready()
        self.stop_zero_gravity()
        assert self.imp_loop is not None
        self.imp_loop.start()
        self.state.set_mode(5)

    def stop_impedance(self) -> None:
        if self.imp_loop:
            self.imp_loop.stop()

    def capture_impedance_ref(self) -> None:
        if self.imp_loop:
            self.imp_loop.capture_reference()

    def start_recording(self, angle_threshold_deg: float, time_threshold_s: float) -> None:
        if not self.is_syncing():
            self.start_sync()
            self.state.add_alarm("record: auto start sync")
        self.recorder.start(angle_threshold_deg, time_threshold_s)

    def stop_recording(self) -> None:
        self.recorder.stop()

    def clear_record_points(self) -> None:
        self.recorder.clear()

    def import_teach_file(self, path: str, replace: bool = True) -> int:
        ext = Path(path).suffix.lower()
        if ext == ".csv":
            points = self.recorder.from_csv(path)
        elif ext in (".yaml", ".yml"):
            points = self.recorder.from_yaml_program(path)
        else:
            raise ValueError("unsupported teach import file, use .csv/.yaml/.yml")
        count = self.recorder.load_points(points, replace=replace)
        self.state.add_alarm(f"teach import: {count} points from {path}")
        return count

    def export_record_csv(self, path: str) -> None:
        self.recorder.export_csv(path)

    def export_record_yaml(self, path: str) -> None:
        defaults = {
            "name": "teach_program",
            "speed_deg_s": float(self.config["teach"]["yaml_default_speed_deg_s"]),
            "duration_s": float(self.config["teach"]["yaml_default_duration_s"]),
        }
        self.recorder.export_yaml_program(path, defaults=defaults)

    def play_recorded_points(self, auto_start_if_disabled: bool = True) -> None:
        self._ensure_no_moveit_control_conflict("play recorded points")
        self.stop_program()
        self.stop_zero_gravity()
        self.stop_impedance()
        if self.recorder.is_recording():
            self.recorder.stop()

        snap = self.state.snapshot()
        if not snap.enabled:
            if auto_start_if_disabled:
                self.start_robot()
            else:
                raise RuntimeError("robot is disabled")

        payload = self.recorder.build_program_payload(
            default_speed_deg_s=float(self.config["teach"]["yaml_default_speed_deg_s"]),
            default_duration_s=float(self.config["teach"]["yaml_default_duration_s"]),
        )
        payload["name"] = "teach_live_playback"
        self.program_runner.set_program(payload)
        self.program_runner.start()

    def get_record_points(self):
        return self.recorder.points()

    def get_record_point_count(self) -> int:
        return self.recorder.point_count()

    def get_record_points_slice(self, start: int, end: int):
        return self.recorder.points_slice(start, end)

    def get_current_joints(self, force_query: bool = False) -> List[float]:
        snap = self.state.snapshot()
        if force_query and snap.connected:
            try:
                joints = self.protocol.get_joints(timeout_s=float(self.config["runtime"]["poll_timeout_s"]))
                self.state.set_joints(joints)
                return joints
            except Exception as exc:
                self.state.add_alarm(f"get current joints failed: {exc}")
        return list(self.state.snapshot().joints_deg)

    def _model_mapping_vectors(self) -> tuple[List[int], List[float], List[float], bool]:
        model_cfg = self.config.setdefault("model", {})
        raw_mapping = list(model_cfg.get("joint_map", [0, 1, 2, 3, 4, 5]))
        raw_signs = list(model_cfg.get("joint_sign", [1, 1, 1, 1, 1, 1]))
        raw_offsets = list(model_cfg.get("joint_offset_deg", [0, 0, 0, 0, 0, 0]))

        mapping: List[int] = []
        signs: List[float] = []
        offsets: List[float] = []
        for i in range(6):
            try:
                mapping.append(int(raw_mapping[i]))
            except Exception:
                mapping.append(i)
            try:
                signs.append(float(raw_signs[i]))
            except Exception:
                signs.append(1.0)
            try:
                offsets.append(float(raw_offsets[i]))
            except Exception:
                offsets.append(0.0)

        mapping_valid = sorted(mapping) == [0, 1, 2, 3, 4, 5]
        return mapping, signs, offsets, mapping_valid

    def compute_model_offsets_from_reference(
        self,
        target_deg: List[float],
        measured_deg: Optional[List[float]] = None,
    ) -> Dict[str, object]:
        target = _vec6_strict(target_deg, "target_deg")
        if measured_deg is None:
            snap = self.state.snapshot()
            if snap.connected:
                measured = self.get_current_joints(force_query=True)
            elif snap.last_joint_update_s > 0:
                measured = list(snap.joints_deg)
            else:
                raise RuntimeError("no joint data available; connect robot and enable sync first")
        else:
            measured = _vec6_strict(measured_deg, "measured_deg")
        measured = _vec6_strict(measured, "measured_deg")

        mapping, signs, _, mapping_valid = self._model_mapping_vectors()
        map_for_calc = list(mapping) if mapping_valid else [0, 1, 2, 3, 4, 5]
        computed_offsets: List[float] = []
        for i in range(6):
            tgt_idx = map_for_calc[i]
            computed_offsets.append(signs[i] * target[tgt_idx] - measured[i])

        transformed = [signs[i] * (measured[i] + computed_offsets[i]) for i in range(6)]
        predicted_rviz = [0.0] * 6
        if mapping_valid:
            for src_idx in range(6):
                predicted_rviz[mapping[src_idx]] = transformed[src_idx]
        else:
            predicted_rviz = list(transformed)
            self.append_log(
                "WARN",
                "CALIB",
                f"joint_map is not a permutation: {mapping}. Fallback to identity mapping for calibration.",
            )

        residual = [predicted_rviz[i] - target[i] for i in range(6)]
        return {
            "measured_deg": [round(v, 6) for v in measured],
            "target_deg": [round(v, 6) for v in target],
            "computed_offset_deg": [round(v, 6) for v in computed_offsets],
            "predicted_rviz_deg": [round(v, 6) for v in predicted_rviz],
            "residual_deg": [round(v, 6) for v in residual],
            "mapping_valid": mapping_valid,
            "joint_map": list(mapping),
            "joint_sign": [round(v, 6) for v in signs],
        }

    def apply_model_calibration(self, offset_deg: List[float], persist: bool = True) -> Dict[str, object]:
        offsets = _vec6_strict(offset_deg, "offset_deg")
        model_cfg = self.config.setdefault("model", {})
        model_cfg["joint_offset_deg"] = [float(v) for v in offsets]
        self._load_model_from_config()
        if persist:
            self.save_config()
        self.append_log(
            "INFO",
            "CALIB",
            "applied model joint_offset_deg: " + ",".join([f"{v:.6f}" for v in offsets]),
        )
        return {
            "ok": True,
            "offset_deg": [round(v, 6) for v in offsets],
            "persisted": bool(persist),
            "model_loaded": bool(self.model is not None),
            "model_error": str(self.model_error),
        }

    def publish_current_joints_to_rviz(self, force_query: bool = False) -> Dict[str, object]:
        joints = self.get_current_joints(force_query=force_query)
        serial_joints = _vec6_strict(joints, "joints_deg")
        mapped = self._map_joints_for_rviz(serial_joints)
        self.rviz_runtime.publish_joints(mapped)
        return {
            "serial_joints_deg": [round(float(v), 6) for v in serial_joints],
            "rviz_joints_deg": [round(float(v), 6) for v in mapped],
            "published": True,
        }

    def build_program_from_current_joints(self, force_query: bool = False) -> Dict:
        joints = self.get_current_joints(force_query=force_query)
        default_speed = float(self.config["teach"]["yaml_default_speed_deg_s"])
        default_duration = float(self.config["teach"]["yaml_default_duration_s"])
        payload = {
            "name": "current_pose_program",
            "version": 1,
            "description": "imported from current robot joints",
            "defaults": {"speed_deg_s": default_speed, "duration_s": default_duration},
            "steps": [
                {
                    "mode": "movej",
                    "duration_s": round(default_duration, 3),
                    "speed_deg_s": default_speed,
                    "target_deg": [round(float(v), 3) for v in joints],
                    "comment": "import current joints",
                }
            ],
        }
        self.set_program(payload)
        self.state.add_alarm("program import: current joints")
        return payload

    def delete_record_point(self, index: int) -> bool:
        ok = self.recorder.remove_at(index)
        if ok:
            self.state.add_alarm(f"teach delete: removed point #{index}")
        else:
            self.state.add_alarm(f"teach delete failed: index {index}")
        return ok

    def set_program(self, payload: Dict) -> None:
        self.program_runner.set_program(payload)

    def _program_payload_from_points(self, points, name: str) -> Dict:
        if not points:
            raise RuntimeError("no points to build program")
        default_speed = float(self.config["teach"]["yaml_default_speed_deg_s"])
        default_duration = float(self.config["teach"]["yaml_default_duration_s"])
        steps = []
        for i, p in enumerate(points):
            if i == 0:
                duration = default_duration
            else:
                duration = max(0.05, float(p.t_s) - float(points[i - 1].t_s))
            steps.append(
                {
                    "mode": "movej",
                    "duration_s": round(float(duration), 3),
                    "speed_deg_s": default_speed,
                    "target_deg": [round(float(v), 3) for v in p.joints_deg],
                    "comment": f"imported point {i + 1}",
                }
            )
        return {
            "name": name,
            "version": 1,
            "description": "imported program",
            "defaults": {"speed_deg_s": default_speed, "duration_s": default_duration},
            "steps": steps,
        }

    def import_program_file(self, path: str) -> Dict:
        ext = Path(path).suffix.lower()
        if ext in (".yaml", ".yml"):
            payload = self.load_program_yaml(path)
        elif ext == ".csv":
            points = self.recorder.from_csv(path)
            payload = self._program_payload_from_points(points, "csv_import_program")
            self.set_program(payload)
        else:
            raise ValueError("unsupported program import file, use .csv/.yaml/.yml")
        self.state.add_alarm(f"program import: {path}")
        return payload

    def load_program_yaml(self, path: str) -> Dict:
        return self.program_runner.load_yaml(path)

    def save_program_yaml(self, path: str) -> None:
        self.program_runner.save_yaml(path)

    def start_program(self, start_step_index: int = 0) -> None:
        self._ensure_no_moveit_control_conflict("program")
        self.program_runner.start(start_step_index=start_step_index)

    def stop_program(self) -> None:
        self.program_runner.stop()

    def pause_program(self) -> None:
        self.program_runner.pause()

    def resume_program(self) -> None:
        self.program_runner.resume()

    def get_program_status(self) -> Dict[str, object]:
        return self.program_runner.get_status()

    def _program_start_zerog(self, step: Dict) -> None:
        self.start_zero_gravity()

    def _program_start_impedance(self, step: Dict) -> None:
        kp = step.get("kp")
        kd = step.get("kd")
        if kp is not None and kd is not None:
            self.update_control_params(
                k_tau2i=self.control.k_tau2i,
                i_bias=self.control.i_bias,
                kp=kp,
                kd=kd,
                current_limit_a=self.control.current_limit_a,
            )
        self.start_impedance()

    def shutdown(self) -> None:
        try:
            self.emergency_stop()
        except Exception:
            pass
        try:
            self.stop_rviz_stack()
        except Exception:
            pass
        try:
            self.terminal_runtime.close()
        except Exception:
            pass
        try:
            self.poller.stop()
        except Exception:
            pass
        try:
            self.serial_client.close()
        except Exception:
            pass
        self.save_config()

    def _map_joints_for_rviz(self, joints_deg: List[float]) -> List[float]:
        if len(joints_deg) != 6:
            return list(joints_deg)
        mapping, signs, offsets, mapping_valid = self._model_mapping_vectors()

        transformed = [signs[i] * (float(joints_deg[i]) + offsets[i]) for i in range(6)]
        mapped = [0.0] * 6
        if mapping_valid:
            for src_idx in range(6):
                mapped[mapping[src_idx]] = transformed[src_idx]
            return mapped
        return transformed

    def _map_joints_from_rviz(self, joints_rviz_deg: List[float]) -> List[float]:
        if len(joints_rviz_deg) != 6:
            return list(joints_rviz_deg)
        mapping, signs, offsets, mapping_valid = self._model_mapping_vectors()
        serial = [0.0] * 6
        if mapping_valid:
            for serial_idx in range(6):
                rviz_idx = mapping[serial_idx]
                sign = signs[serial_idx] if abs(signs[serial_idx]) > 1e-6 else 1.0
                serial[serial_idx] = float(joints_rviz_deg[rviz_idx]) / sign - offsets[serial_idx]
            return serial
        for i in range(6):
            sign = signs[i] if abs(signs[i]) > 1e-6 else 1.0
            serial[i] = float(joints_rviz_deg[i]) / sign - offsets[i]
        return serial

    def _ack_moveit_goal(self, goal_id: str, status: str, message: str) -> None:
        if not goal_id:
            return
        payload = {"ack_id": str(goal_id), "status": str(status), "message": str(message)}
        sent = self.rviz_runtime.send_traj_ack(payload)
        if not sent:
            self.append_log("WARN", "MOVEIT", f"failed to ack goal {goal_id}: {status} {message}")

    def _execute_moveit_goal(self, payload: Dict[str, object]) -> None:
        goal_id = str(payload.get("goal_id", "")).strip()
        points = payload.get("points", [])
        if not isinstance(points, list) or not points:
            self._ack_moveit_goal(goal_id, "aborted", "empty trajectory")
            return
        if not self.acquire_control("moveit_execute"):
            owner = self.get_control_owner()
            self._ack_moveit_goal(goal_id, "aborted", f"control busy by {owner or 'unknown'}")
            return

        self._traj_cancel_evt.clear()
        self._traj_current_goal_id = goal_id
        old_mode = int(self.state.snapshot().mode)
        try:
            require_enabled = bool(self.config.get("rviz", {}).get("moveit_require_enabled", True))
            snap = self.state.snapshot()
            if require_enabled and not bool(snap.enabled):
                self._ack_moveit_goal(goal_id, "aborted", "robot is not enabled, send !START first")
                return
            if self.program_runner.is_running() or self.recorder.is_recording() or (self.zero_loop and self.zero_loop.is_running()) or (self.imp_loop and self.imp_loop.is_running()):
                self._ack_moveit_goal(goal_id, "aborted", "conflict with active teach/program/control loop")
                return

            try:
                self.protocol.set_mode(2)
                self.state.set_mode(2)
            except Exception:
                pass

            start_ts = time.monotonic()
            last_serial = self.get_current_joints(force_query=False)
            prev_t = 0.0
            for item in points:
                if self._traj_cancel_evt.is_set():
                    self.protocol.stop()
                    self._ack_moveit_goal(goal_id, "canceled", "trajectory canceled")
                    return
                if not isinstance(item, dict):
                    continue
                positions = item.get("positions", [])
                if not isinstance(positions, list) or len(positions) != 6:
                    continue
                target_s = float(item.get("time_from_start", 0.0))
                while True:
                    now = time.monotonic() - start_ts
                    if now >= target_s or self._traj_cancel_evt.is_set():
                        break
                    time.sleep(min(0.01, target_s - now))
                rviz_deg = [float(v) * 57.29577951308232 for v in positions]
                serial_deg = self._map_joints_from_rviz(rviz_deg)
                dt = max(0.04, float(target_s) - prev_t)
                vmax = max(abs(serial_deg[i] - last_serial[i]) / dt for i in range(6))
                speed = max(5.0, min(100.0, vmax))
                self.protocol.move_joints(serial_deg, speed_deg_s=speed, prefix=">")
                last_serial = list(serial_deg)
                prev_t = float(target_s)

            self._ack_moveit_goal(goal_id, "succeeded", "trajectory executed")
        except Exception as exc:
            self.append_log("ERROR", "MOVEIT", f"trajectory execute failed: {exc}")
            self._ack_moveit_goal(goal_id, "aborted", str(exc))
        finally:
            try:
                if old_mode in (1, 2, 3, 5):
                    self.protocol.set_mode(old_mode)
                    self.state.set_mode(old_mode)
            except Exception:
                pass
            self._traj_current_goal_id = ""
            self.release_control("moveit_execute")

    def _on_rviz_traj_event(self, payload: Dict[str, object]) -> None:
        event = str(payload.get("sfs_event", "")).strip()
        goal_id = str(payload.get("goal_id", "")).strip()
        if event == "trajectory_cancel":
            if goal_id and goal_id == self._traj_current_goal_id:
                self._traj_cancel_evt.set()
                self.append_log("WARN", "MOVEIT", f"cancel requested for goal {goal_id}")
            return
        if event != "trajectory_goal":
            return
        if self._traj_exec_thread and self._traj_exec_thread.is_alive():
            self._ack_moveit_goal(goal_id, "aborted", "previous goal still running")
            return
        self._traj_exec_thread = threading.Thread(target=self._execute_moveit_goal, args=(dict(payload),), daemon=True)
        self._traj_exec_thread.start()

    def _on_serial_connect(self) -> None:
        port = self.config["serial"].get("port", "")
        self.state.set_connection(True, serial_port=port)

    def _on_serial_disconnect(self, reason: str) -> None:
        self.state.set_connection(False, serial_port="")
        self.state.add_alarm(f"serial disconnected: {reason}")

    def _on_serial_rx(self, line: str) -> None:
        self.state.set_last_line(line)
        s = line.strip()
        joints = RobotProtocol.parse_joint_line(s)
        if joints is not None:
            self.state.set_joints(joints)
            try:
                rviz_joints = self._map_joints_for_rviz(joints)
                self.rviz_runtime.publish_joints(rviz_joints)
            except Exception:
                pass
            return
        m = re.search(r"Set command mode to \[(\d+)\]", s, flags=re.IGNORECASE)
        if m:
            self.state.set_mode(int(m.group(1)))
            return
        m = re.match(r"^ok\s+(\d+)\s+[A-Z_]+$", s)
        if m:
            self.state.set_mode(int(m.group(1)))
            return
        m = re.match(r"^ok\s+([01])$", s)
        if m:
            self.state.set_enabled(m.group(1) == "1")
            return
        low = s.lower()
        if "started ok" in low:
            self.state.set_enabled(True)
        elif "disabled ok" in low:
            self.state.set_enabled(False)
