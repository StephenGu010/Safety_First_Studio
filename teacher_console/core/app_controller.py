from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import os
import re
import shlex
import subprocess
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
from .runtime_logger import RuntimeLogger
from .rviz_profile_builder import write_default_rviz


def _vec6(values: Iterable[float], default: float = 0.0) -> List[float]:
    vals = list(values)
    if len(vals) != 6:
        return [float(default)] * 6
    return [float(v) for v in vals]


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
        self._terminal_output_callback: Optional[Callable[[str], None]] = None
        self._rviz_output_callback: Optional[Callable[[str], None]] = None
        self.terminal_runtime.set_output_callback(self._on_terminal_runtime_output)
        self.terminal_runtime.set_raw_output_callback(self._on_terminal_runtime_raw_output)
        self.rviz_runtime.set_output_callback(self._on_rviz_runtime_output)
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

        cfg.setdefault("logging", {})
        cfg["logging"].setdefault("enable", True)
        cfg["logging"].setdefault("dir", "logs")
        cfg["logging"].setdefault("file_prefix", "safety_first_studio")
        cfg["logging"].setdefault("max_files", 10)

        cfg.setdefault("ui", {})
        cfg["ui"].setdefault("startup_window", "full_screen")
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

    def run_rviz_preflight(self) -> Dict[str, object]:
        rviz_cfg = self.config.setdefault("rviz", {})
        checks: List[Dict[str, object]] = []

        def add_check(name: str, ok: bool, detail: str, hint: str = "") -> None:
            checks.append({"name": name, "ok": bool(ok), "detail": str(detail), "hint": str(hint)})

        timeout_s = float(rviz_cfg.get("preflight_timeout_s", 5.0))
        urdf_path = self.get_resolved_urdf_path()
        require_cfg = bool(rviz_cfg.get("require_config_file", True))
        rviz_cfg_path = str(rviz_cfg.get("rviz_config_path", "")).strip()

        if not urdf_path:
            add_check("URDF path", False, "model.urdf_path is empty", "Select URDF in top toolbar first")
            urdf_exists = False
        else:
            urdf_exists = os.path.exists(urdf_path)
            add_check("URDF exists", urdf_exists, urdf_path, "Check file path and permission")

        if urdf_exists:
            try:
                ET.parse(urdf_path)
                add_check("URDF parse", True, "xml parse ok")
            except Exception as exc:
                add_check("URDF parse", False, str(exc), "Fix URDF syntax or xacro expansion result")

        if require_cfg:
            if not rviz_cfg_path:
                add_check("RViz config", False, "rviz_config_path is empty", "Select and save a .rviz file")
            elif not os.path.exists(rviz_cfg_path):
                add_check("RViz config", False, f"not found: {rviz_cfg_path}", "Check RViz config path")
            else:
                add_check("RViz config", True, rviz_cfg_path)
        else:
            add_check("RViz config", bool(rviz_cfg_path), rviz_cfg_path or "optional")

        joint_names: List[str] = []
        configured = rviz_cfg.get("joint_names", [])
        if isinstance(configured, list):
            joint_names = [str(v).strip() for v in configured if str(v).strip()]
        if len(joint_names) >= 6:
            joint_names = joint_names[:6]
        else:
            if urdf_exists:
                try:
                    joint_names = extract_revolute_joint_names(urdf_path, limit=6)
                except Exception as exc:
                    add_check("Joint name resolve", False, str(exc), "Fill 6 joint names manually in RViz tab")

        if len(joint_names) == 6:
            add_check("Joint name count", True, ",".join(joint_names))
        else:
            add_check("Joint name count", False, f"need 6 names, got {len(joint_names)}", "Configure exactly 6 joint names")

        if urdf_exists and len(joint_names) == 6:
            try:
                urdf_joint_names = set(self._extract_revolute_joint_names_from_urdf(urdf_path))
                missing = [n for n in joint_names if n not in urdf_joint_names]
                if missing:
                    add_check(
                        "Joint names in URDF",
                        False,
                        f"missing: {', '.join(missing)}",
                        "Joint names must exactly match URDF names",
                    )
                else:
                    add_check("Joint names in URDF", True, "all matched")
            except Exception as exc:
                add_check("Joint names in URDF", False, str(exc), "Check URDF joint definitions")

        if rviz_cfg_path and os.path.exists(rviz_cfg_path):
            try:
                cfg_text = Path(rviz_cfg_path).read_text(encoding="utf-8", errors="ignore")
                has_robot_model = "rviz_default_plugins/RobotModel" in cfg_text or "Class: RobotModel" in cfg_text
                add_check(
                    "RViz RobotModel display",
                    has_robot_model,
                    "RobotModel found" if has_robot_model else "RobotModel display missing",
                    "In RViz: Add -> RobotModel, then save .rviz",
                )
                fixed_frame = self._extract_rviz_fixed_frame(cfg_text)
                if fixed_frame:
                    if fixed_frame.lower() == "map":
                        add_check(
                            "RViz Fixed Frame",
                            False,
                            "Fixed Frame is map",
                            "Change to base_link and save the .rviz file",
                        )
                    else:
                        add_check("RViz Fixed Frame", True, fixed_frame)
                else:
                    add_check("RViz Fixed Frame", False, "Fixed Frame not found in config", "Set Fixed Frame in Global Options")
            except Exception as exc:
                add_check("RViz config parse", False, str(exc), "Check RViz config content")

        setup_prefix = self._build_rviz_setup_prefix(rviz_cfg)
        for name, cmd, hint in [
            ("ros2 command", "command -v ros2", "Check ros_setup_cmd/workspace_setup_cmd"),
            ("rviz2 command", "command -v rviz2", "Install ros-humble-rviz2"),
            ("robot_state_publisher command", "command -v robot_state_publisher", "Install ros-humble-robot-state-publisher"),
        ]:
            rc, out, err = self._run_shell_with_setup(setup_prefix, cmd, timeout_s)
            detail = (out.strip() or err.strip() or f"return code {rc}")
            add_check(name, rc == 0, detail, hint)

        rc, out, err = self._run_shell_with_setup(
            setup_prefix,
            "python3 -c \"import rclpy; print('rclpy ok')\"",
            timeout_s,
        )
        add_check(
            "rclpy import",
            rc == 0,
            out.strip() or err.strip() or f"return code {rc}",
            "If failed: use system Python or switch to a ROS-enabled env",
        )

        ok = all(bool(c.get("ok", False)) for c in checks)
        self.append_log("INFO", "RVIZ_PRE", f"preflight {'ok' if ok else 'failed'} with {len(checks)} checks")
        return {"ok": ok, "checks": checks, "joint_names": joint_names}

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
        fixed_frame = str(rviz_cfg.get("auto_fixed_frame", "base_link")).strip() or "base_link"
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
            preflight_ok = bool(preflight.get("ok", False))
            preflight_checks = list(preflight.get("checks", []))
            if not preflight_ok:
                self.append_log("WARN", "RVIZ", "rviz auto-config preflight has failures")

        return {
            "urdf_path": urdf_path,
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

        rviz_cfg = self.config.setdefault("rviz", {})
        require_cfg = bool(rviz_cfg.get("require_config_file", True))
        cfg_path = str(rviz_cfg.get("rviz_config_path", "")).strip()
        if require_cfg and not cfg_path:
            raise RuntimeError("rviz_config_path is required when rviz.require_config_file=true")

        preflight = self.run_rviz_preflight()
        if not bool(preflight.get("ok", False)):
            lines = []
            for chk in preflight.get("checks", []):
                if bool(chk.get("ok", False)):
                    continue
                hint = str(chk.get("hint", "")).strip()
                tail = f" | hint: {hint}" if hint else ""
                lines.append(f"- {chk.get('name', 'check')}: {chk.get('detail', '')}{tail}")
            msg = "rviz preflight failed:\n" + "\n".join(lines)
            self.append_log("ERROR", "RVIZ", msg)
            raise RuntimeError(msg)

        joint_names = list(preflight.get("joint_names", []))
        rviz_cfg["joint_names"] = list(joint_names)

        self.rviz_runtime.start(rviz_cfg, urdf_path=urdf_path, joint_names=joint_names)
        try:
            self.rviz_runtime.publish_joints(self.state.snapshot().joints_deg)
        except Exception:
            pass
        self.state.add_alarm("rviz stack started")
        self.append_log("INFO", "RVIZ", "rviz stack started")
        return {"urdf_path": urdf_path, "joint_names": joint_names}

    def stop_rviz_stack(self) -> None:
        self.rviz_runtime.stop()
        self.state.add_alarm("rviz stack stopped")
        self.append_log("INFO", "RVIZ", "rviz stack stopped")

    def get_rviz_status(self) -> Dict[str, object]:
        status = self.rviz_runtime.get_status()
        return {
            "bridge_running": status.bridge_running,
            "rsp_running": status.rsp_running,
            "rviz_running": status.rviz_running,
            "last_error": status.last_error,
            "last_error_source": status.last_error_source,
            "joint_names": list(status.joint_names),
            "urdf_path": status.urdf_path,
            "last_exit_codes": dict(status.last_exit_codes),
            "last_commands": dict(status.last_commands),
            "last_log_tail": dict(status.last_log_tail),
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

    def start_program(self) -> None:
        self.program_runner.start()

    def stop_program(self) -> None:
        self.program_runner.stop()

    def pause_program(self) -> None:
        self.program_runner.pause()

    def resume_program(self) -> None:
        self.program_runner.resume()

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
                self.rviz_runtime.publish_joints(joints)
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


