from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple


def _dedup_keep_order(items: List[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        text = str(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


class RosEnvDetector:
    def __init__(self) -> None:
        self._shell_cmd = "/bin/bash" if os.name != "nt" else "bash"

    @staticmethod
    def discover_ros_setup_cmds(preferred_distro: str = "humble") -> List[str]:
        pref = str(preferred_distro or "").strip().lower()
        ros_root = Path("/opt/ros")
        candidates: List[Tuple[int, str, str]] = []
        if ros_root.exists() and ros_root.is_dir():
            for child in ros_root.iterdir():
                setup_file = child / "setup.bash"
                if not setup_file.exists():
                    continue
                distro = child.name.lower()
                rank = 0 if (pref and distro == pref) else 1
                candidates.append((rank, distro, str(setup_file)))
        candidates.sort(key=lambda x: (x[0], x[1]))
        return [f"source {path}" for _, _, path in candidates]

    @staticmethod
    def parse_distro_from_setup_cmd(setup_cmd: str) -> str:
        text = str(setup_cmd or "")
        m = re.search(r"/opt/ros/([^/\s]+)/setup\.bash", text)
        if not m:
            return ""
        return str(m.group(1)).strip()

    def run_with_setup(
        self,
        ros_setup_cmd: str,
        workspace_setup_cmd: str,
        cmd: str,
        timeout_s: float = 5.0,
    ) -> tuple[int, str, str]:
        chain: List[str] = []
        ros_cmd = str(ros_setup_cmd or "").strip()
        ws_cmd = str(workspace_setup_cmd or "").strip()
        if ros_cmd:
            chain.append(ros_cmd)
        if ws_cmd:
            chain.append(ws_cmd)
        chain.append(str(cmd).strip())
        full = " && ".join([c for c in chain if c])

        try:
            res = subprocess.run(
                [self._shell_cmd, "-lc", full],
                capture_output=True,
                text=True,
                timeout=max(0.5, float(timeout_s)),
            )
            return int(res.returncode), str(res.stdout or ""), str(res.stderr or "")
        except subprocess.TimeoutExpired as exc:
            return 124, str(exc.stdout or ""), f"timeout after {timeout_s}s"
        except Exception as exc:
            return 125, "", str(exc)

    def detect(
        self,
        ros_setup_cmd: str,
        workspace_setup_cmd: str,
        preferred_distro: str = "humble",
        auto_detect: bool = True,
        timeout_s: float = 5.0,
    ) -> Dict[str, object]:
        manual = str(ros_setup_cmd or "").strip()
        scan_list: List[str] = []
        if manual:
            scan_list.append(manual)
        if bool(auto_detect):
            scan_list.extend(self.discover_ros_setup_cmds(preferred_distro=preferred_distro))
        candidates = _dedup_keep_order(scan_list)

        rows: List[Dict[str, object]] = []
        for idx, setup_cmd in enumerate(candidates):
            ros2_rc, ros2_out, ros2_err = self.run_with_setup(
                setup_cmd, workspace_setup_cmd, "command -v ros2", timeout_s
            )
            rviz2_rc, rviz2_out, rviz2_err = self.run_with_setup(
                setup_cmd, workspace_setup_cmd, "command -v rviz2", timeout_s
            )
            py_rc, py_out, py_err = self.run_with_setup(
                setup_cmd,
                workspace_setup_cmd,
                "python3 -c \"import sys; print(sys.executable)\"",
                timeout_s,
            )
            rclpy_rc, rclpy_out, rclpy_err = self.run_with_setup(
                setup_cmd,
                workspace_setup_cmd,
                "python3 -c \"import rclpy,sys; print(sys.executable)\"",
                timeout_s,
            )
            sys_py_rc, sys_py_out, sys_py_err = self.run_with_setup(
                setup_cmd,
                workspace_setup_cmd,
                "/usr/bin/python3 -c \"import rclpy,sys; print(sys.executable)\"",
                timeout_s,
            )

            distro = self.parse_distro_from_setup_cmd(setup_cmd)
            from_manual = manual and setup_cmd == manual
            rclpy_ok = (sys_py_rc == 0) or (rclpy_rc == 0)
            score = int(ros2_rc == 0) + int(rviz2_rc == 0) + int(rclpy_ok)

            detected_python = py_out.strip().splitlines()[-1] if py_rc == 0 and py_out.strip() else "python3"
            if sys_py_rc == 0:
                bridge_python_cmd = "/usr/bin/python3"
                python_source = "system"
                rclpy_detail = (sys_py_out.strip() or sys_py_err.strip() or "system python rclpy ok")
            elif rclpy_rc == 0 and detected_python:
                bridge_python_cmd = detected_python
                python_source = "python3"
                rclpy_detail = (rclpy_out.strip() or rclpy_err.strip() or "python3 rclpy ok")
            else:
                bridge_python_cmd = "/usr/bin/python3"
                python_source = "fallback"
                rclpy_detail = (rclpy_out.strip() or rclpy_err.strip() or f"return code {rclpy_rc}")

            rows.append(
                {
                    "index": idx,
                    "setup_cmd": setup_cmd,
                    "workspace_setup_cmd": str(workspace_setup_cmd or "").strip(),
                    "distro": distro,
                    "from_manual": bool(from_manual),
                    "ros2_ok": ros2_rc == 0,
                    "rviz2_ok": rviz2_rc == 0,
                    "rclpy_ok": rclpy_ok,
                    "ros2_detail": (ros2_out.strip() or ros2_err.strip() or f"return code {ros2_rc}"),
                    "rviz2_detail": (rviz2_out.strip() or rviz2_err.strip() or f"return code {rviz2_rc}"),
                    "rclpy_detail": rclpy_detail,
                    "bridge_python_cmd": bridge_python_cmd,
                    "bridge_python_source": python_source,
                    "system_rclpy_ok": bool(sys_py_rc == 0),
                    "detected_python3": detected_python,
                    "score": score,
                }
            )

        if rows:
            best = sorted(rows, key=lambda x: (int(x["score"]), int(x["from_manual"])), reverse=True)[0]
        else:
            best = {
                "setup_cmd": manual,
                "workspace_setup_cmd": str(workspace_setup_cmd or "").strip(),
                "distro": "",
                "from_manual": bool(manual),
                "ros2_ok": False,
                "rviz2_ok": False,
                "rclpy_ok": False,
                "ros2_detail": "no ROS setup candidates found",
                "rviz2_detail": "no ROS setup candidates found",
                "rclpy_detail": "no ROS setup candidates found",
                "bridge_python_cmd": "/usr/bin/python3",
                "score": 0,
            }

        can_launch = bool(best.get("ros2_ok", False) and best.get("rviz2_ok", False) and best.get("rclpy_ok", False))
        return {
            "manual_ros_setup_cmd": manual,
            "workspace_setup_cmd": str(workspace_setup_cmd or "").strip(),
            "preferred_distro": str(preferred_distro or "").strip().lower(),
            "auto_detect": bool(auto_detect),
            "candidates": rows,
            "selected": dict(best),
            "detected_distro": str(best.get("distro", "")),
            "selected_ros_setup_cmd": str(best.get("setup_cmd", "")).strip(),
            "bridge_python_cmd": str(best.get("bridge_python_cmd", "")).strip() or "/usr/bin/python3",
            "can_launch": can_launch,
        }
