from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import threading
import time
from typing import Callable, Dict, List, Optional


OutputCallback = Callable[[str], None]
TrajEventCallback = Callable[[Dict[str, object]], None]


@dataclass
class RvizRuntimeStatus:
    bridge_running: bool = False
    rsp_running: bool = False
    rviz_running: bool = False
    traj_bridge_running: bool = False
    moveit_running: bool = False
    last_error: str = ""
    last_error_source: str = ""
    joint_names: List[str] = field(default_factory=list)
    urdf_path: str = ""
    last_exit_codes: Dict[str, int] = field(default_factory=dict)
    last_commands: Dict[str, str] = field(default_factory=dict)
    last_log_tail: Dict[str, str] = field(default_factory=dict)


class RvizRuntime:
    def __init__(self, on_output: Optional[OutputCallback] = None) -> None:
        self._lock = threading.RLock()
        self._on_output: Optional[OutputCallback] = on_output
        self._on_traj_event: Optional[TrajEventCallback] = None
        self._status = RvizRuntimeStatus()
        self._procs: Dict[str, subprocess.Popen] = {}
        self._reader_threads: Dict[str, threading.Thread] = {}
        self._tail_buffers: Dict[str, List[str]] = {
            "bridge": [],
            "rsp": [],
            "rviz": [],
            "traj_bridge": [],
            "moveit": [],
        }
        self._tail_limit = 80
        self._shell_cmd = "/bin/bash" if os.name != "nt" else "bash"
        self._project_root = Path(__file__).resolve().parents[2]
        self._log_lines_per_sec = 30
        self._log_limiter: Dict[str, tuple[int, int]] = {}

    def set_output_callback(self, callback: Optional[OutputCallback]) -> None:
        with self._lock:
            self._on_output = callback

    def set_traj_event_callback(self, callback: Optional[TrajEventCallback]) -> None:
        with self._lock:
            self._on_traj_event = callback

    def _emit(self, line: str) -> None:
        cb = None
        with self._lock:
            cb = self._on_output
        if cb:
            try:
                cb(line)
            except Exception:
                pass

    def _emit_traj_event(self, payload: Dict[str, object]) -> None:
        cb = None
        with self._lock:
            cb = self._on_traj_event
        if cb:
            try:
                cb(payload)
            except Exception:
                pass

    def _set_error(self, err: str, source: str = "runtime") -> None:
        with self._lock:
            self._status.last_error = err
            self._status.last_error_source = source
        self._emit(f"[RVIZ][ERR][{source}] {err}")

    def _push_tail(self, name: str, line: str) -> None:
        with self._lock:
            buf = self._tail_buffers.setdefault(name, [])
            buf.append(line)
            if len(buf) > self._tail_limit:
                del buf[: len(buf) - self._tail_limit]
            self._status.last_log_tail[name] = "\n".join(buf[-15:])

    def get_status(self) -> RvizRuntimeStatus:
        with self._lock:
            status = RvizRuntimeStatus(
                bridge_running=self._is_running_locked("bridge"),
                rsp_running=self._is_running_locked("rsp"),
                rviz_running=self._is_running_locked("rviz"),
                traj_bridge_running=self._is_running_locked("traj_bridge"),
                moveit_running=self._is_running_locked("moveit"),
                last_error=self._status.last_error,
                last_error_source=self._status.last_error_source,
                joint_names=list(self._status.joint_names),
                urdf_path=self._status.urdf_path,
                last_exit_codes=dict(self._status.last_exit_codes),
                last_commands=dict(self._status.last_commands),
                last_log_tail=dict(self._status.last_log_tail),
            )
        return status

    def _is_running_locked(self, name: str) -> bool:
        proc = self._procs.get(name)
        return bool(proc and proc.poll() is None)

    def _setup_prefix(self, cfg: Dict) -> str:
        cmds: List[str] = []
        ros_setup = str(cfg.get("ros_setup_cmd", "")).strip()
        ws_setup = str(cfg.get("workspace_setup_cmd", "")).strip()
        if ros_setup:
            cmds.append(ros_setup)
        if ws_setup:
            cmds.append(ws_setup)
        py_path_cmd = f"export PYTHONPATH={shlex.quote(str(self._project_root))}:$PYTHONPATH"
        cmds.append(py_path_cmd)
        return " && ".join(cmds)

    @staticmethod
    def _format_template(template: str, vars_map: Dict[str, str]) -> str:
        text = str(template)
        missing = [m for m in re.findall(r"\{([^{}]+)\}", text) if m not in vars_map]
        if missing:
            uniq = sorted(set(missing))
            raise RuntimeError(f"template has unresolved placeholders: {', '.join(uniq)}")
        return text.format(**vars_map)

    @staticmethod
    def _is_priority_line(line: str) -> bool:
        low = str(line).lower()
        return ("error" in low) or ("warn" in low) or ("fail" in low) or ("traceback" in low)

    def _allow_log(self, name: str, line: str) -> bool:
        if self._is_priority_line(line):
            return True
        limit = int(self._log_lines_per_sec)
        if limit <= 0:
            return True
        sec = int(time.monotonic())
        with self._lock:
            last_sec, count = self._log_limiter.get(name, (sec, 0))
            if sec != last_sec:
                self._log_limiter[name] = (sec, 1)
                return True
            if count < limit:
                self._log_limiter[name] = (last_sec, count + 1)
                return True
        return False

    def _spawn(
        self,
        name: str,
        cmd: str,
        setup_prefix: str,
        with_stdin: bool = False,
    ) -> subprocess.Popen:
        full = f"{setup_prefix} && {cmd}" if setup_prefix else cmd
        proc = subprocess.Popen(
            [self._shell_cmd, "-lc", full],
            stdin=subprocess.PIPE if with_stdin else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            start_new_session=(os.name != "nt"),
            cwd=str(self._project_root),
        )
        with self._lock:
            self._procs[name] = proc
            self._status.last_commands[name] = full

        def _reader() -> None:
            if not proc.stdout:
                return
            for raw in proc.stdout:
                line = raw.rstrip()
                if not line:
                    continue
                self._push_tail(name, line)
                if name == "traj_bridge":
                    try:
                        payload = json.loads(line)
                        if isinstance(payload, dict) and str(payload.get("sfs_event", "")).strip():
                            self._emit_traj_event(payload)
                            if self._allow_log(name, f"event:{payload.get('sfs_event', '')}"):
                                self._emit(f"[RVIZ][{name}] event={payload.get('sfs_event', '')} id={payload.get('goal_id', '-')}")
                            continue
                    except Exception:
                        pass
                if self._allow_log(name, line):
                    self._emit(f"[RVIZ][{name}] {line}")
            code = proc.poll()
            if code is None:
                return
            with self._lock:
                self._status.last_exit_codes[name] = int(code)
            self._emit(f"[RVIZ][{name}] exit code: {code}")
            if code != 0:
                tail = ""
                with self._lock:
                    tail = self._status.last_log_tail.get(name, "")
                self._set_error(
                    f"process '{name}' exited with code {code}. tail: {tail[-300:]}",
                    source=name,
                )

        thread = threading.Thread(target=_reader, daemon=True)
        thread.start()
        with self._lock:
            self._reader_threads[name] = thread
        return proc

    def start(
        self,
        cfg: Dict,
        urdf_path: str,
        joint_names: List[str],
        bridge_python_cmd: str = "",
        rsp_params_file: str = "",
        resolved_urdf_for_runtime: str = "",
        stack_mode: str = "rviz",
        moveit_cmd: str = "",
        traj_bridge_cmd: str = "",
        start_moveit: bool = False,
        start_internal_rviz: bool = True,
        start_internal_rsp: bool = True,
    ) -> None:
        self.stop()
        with self._lock:
            perf_cfg = cfg.get("perf", {})
            if not isinstance(perf_cfg, dict):
                perf_cfg = {}
            self._log_lines_per_sec = int(float(perf_cfg.get("log_lines_per_sec", cfg.get("log_lines_per_sec", 30))))
            self._log_limiter.clear()

        resolved_urdf = str(Path(resolved_urdf_for_runtime or urdf_path).expanduser().resolve())
        rviz_cfg = str(cfg.get("rviz_config_path", "")).strip()
        if rviz_cfg:
            rviz_cfg = str(Path(rviz_cfg).expanduser().resolve())
        vars_map = {
            "urdf_path": resolved_urdf,
            "urdf_path_q": shlex.quote(resolved_urdf),
            "rviz_config_path": rviz_cfg,
            "rviz_config_path_q": shlex.quote(rviz_cfg) if rviz_cfg else "",
        }
        setup_prefix = self._setup_prefix(cfg)

        topic = str(cfg.get("joint_topic", "/joint_states")).strip() or "/joint_states"
        frame_id = str(cfg.get("frame_id", "base_link")).strip() or "base_link"
        publish_hz = float(cfg.get("publish_hz", 30.0))
        bridge_python = str(bridge_python_cmd or cfg.get("python_cmd", "python3")).strip() or "python3"
        py_parts = shlex.split(bridge_python)
        py_cmd = " ".join([shlex.quote(v) for v in py_parts]) if py_parts else "python3"
        bridge_cmd = (
            f"{py_cmd} -m teacher_console.core.ros2_joint_state_bridge "
            f"--topic {shlex.quote(topic)} "
            f"--frame-id {shlex.quote(frame_id)} "
            f"--publish-hz {publish_hz:.3f} "
            + " ".join([f"--joint-name {shlex.quote(n)}" for n in joint_names])
        )

        rsp_mode = str(cfg.get("rsp_launch_mode", "params_file")).strip().lower() or "params_file"
        rsp_params = str(rsp_params_file).strip()
        if rsp_mode == "params_file" and rsp_params:
            rsp_cmd = (
                "ros2 run robot_state_publisher robot_state_publisher --ros-args "
                f"--params-file {shlex.quote(rsp_params)}"
            )
        else:
            rsp_tpl = str(cfg.get("rsp_cmd_template", "")).strip()
            if not rsp_tpl:
                raise RuntimeError("rviz.rsp_cmd_template is empty")
            rsp_cmd = self._format_template(rsp_tpl, vars_map)

        rviz_tpl = str(cfg.get("rviz_cmd_template", "")).strip()
        rviz_cmd = self._format_template(rviz_tpl, vars_map) if rviz_tpl else ""

        self._spawn("bridge", bridge_cmd, setup_prefix, with_stdin=True)
        if str(traj_bridge_cmd).strip():
            self._spawn("traj_bridge", str(traj_bridge_cmd).strip(), setup_prefix, with_stdin=True)
        if start_internal_rsp:
            self._spawn("rsp", rsp_cmd, setup_prefix, with_stdin=False)
        if start_internal_rviz:
            if not rviz_cmd:
                raise RuntimeError("rviz.rviz_cmd_template is empty while internal rviz is enabled")
            self._spawn("rviz", rviz_cmd, setup_prefix, with_stdin=False)
        if start_moveit:
            if not str(moveit_cmd).strip():
                raise RuntimeError("moveit command is empty")
            self._spawn("moveit", str(moveit_cmd).strip(), setup_prefix, with_stdin=False)

        with self._lock:
            self._status.last_error = ""
            self._status.last_error_source = ""
            self._status.joint_names = list(joint_names)
            self._status.urdf_path = resolved_urdf
            self._status.last_commands["bridge_python_cmd"] = bridge_python
            self._status.last_commands["setup_prefix"] = setup_prefix
            self._status.last_commands["rsp_effective"] = rsp_cmd
            self._status.last_commands["urdf_runtime"] = resolved_urdf
            self._status.last_commands["rsp_params_file"] = rsp_params
            self._status.last_commands["rsp_launch_mode"] = rsp_mode
            self._status.last_commands["stack_mode"] = str(stack_mode)
            self._status.last_commands["moveit_cmd"] = str(moveit_cmd).strip()
            self._status.last_commands["traj_bridge_cmd"] = str(traj_bridge_cmd).strip()

        self._emit(f"[RVIZ] bridge python: {bridge_python}")
        if rsp_params:
            self._emit(f"[RVIZ] rsp params: {rsp_params}")
        self._emit(f"[RVIZ] urdf runtime: {resolved_urdf}")
        self._emit(f"[RVIZ] stack mode: {stack_mode}")
        self._emit("[RVIZ] stack started")

    def publish_joints(self, joints_deg: List[float]) -> None:
        if len(joints_deg) != 6:
            return
        with self._lock:
            proc = self._procs.get("bridge")
        if not proc or proc.poll() is not None or not proc.stdin:
            return
        try:
            proc.stdin.write(json.dumps({"joints_deg": [float(v) for v in joints_deg]}) + "\n")
            proc.stdin.flush()
        except Exception as exc:
            self._set_error(f"publish joints failed: {exc}", source="bridge")

    def send_traj_ack(self, payload: Dict[str, object]) -> bool:
        with self._lock:
            proc = self._procs.get("traj_bridge")
        if not proc or proc.poll() is not None or not proc.stdin:
            return False
        try:
            proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            return True
        except Exception as exc:
            self._set_error(f"send traj ack failed: {exc}", source="traj_bridge")
            return False

    def _stop_one(self, name: str) -> None:
        with self._lock:
            proc = self._procs.pop(name, None)
        if not proc:
            return
        if name in ("bridge", "traj_bridge") and proc.stdin:
            try:
                proc.stdin.close()
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.8)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def stop(self) -> None:
        for name in ("moveit", "rviz", "rsp", "traj_bridge", "bridge"):
            self._stop_one(name)
        self._emit("[RVIZ] stack stopped")
