from __future__ import annotations

import argparse
import json
import math
import sys
import threading
from typing import List

try:
    import rclpy
    from rclpy.node import Node
    from sensor_msgs.msg import JointState
except Exception as exc:  # pragma: no cover
    rclpy = None
    _IMPORT_ERR = exc
else:
    _IMPORT_ERR = None


class JointStateBridgeNode(Node):
    def __init__(self, topic: str, frame_id: str, publish_hz: float, joint_names: List[str]) -> None:
        super().__init__("dummy_joint_state_bridge")
        self._joint_names = list(joint_names)
        self._frame_id = frame_id
        self._latest_joints_deg = [0.0] * len(self._joint_names)
        self._lock = threading.RLock()

        self._pub = self.create_publisher(JointState, topic, 10)
        period_s = 1.0 / max(1.0, float(publish_hz))
        self._timer = self.create_timer(period_s, self._on_timer)

    def update_joints_deg(self, joints_deg: List[float]) -> None:
        if len(joints_deg) != len(self._joint_names):
            return
        with self._lock:
            self._latest_joints_deg = [float(v) for v in joints_deg]

    def _on_timer(self) -> None:
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self._frame_id
        msg.name = list(self._joint_names)
        with self._lock:
            msg.position = [math.radians(v) for v in self._latest_joints_deg]
        self._pub.publish(msg)


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Bridge stdin joints_deg JSON to ROS2 /joint_states")
    p.add_argument("--topic", type=str, default="/joint_states")
    p.add_argument("--frame-id", type=str, default="base_link")
    p.add_argument("--publish-hz", type=float, default=30.0)
    p.add_argument("--joint-name", action="append", default=[])
    return p.parse_args()


def main() -> int:
    if rclpy is None:
        print(f"[bridge] rclpy import failed: {_IMPORT_ERR}", file=sys.stderr, flush=True)
        return 2

    args = _parse_args()
    names = [str(n).strip() for n in args.joint_name if str(n).strip()]
    if not names:
        names = [f"Joint{i + 1}" for i in range(6)]
    if len(names) != 6:
        print(f"[bridge] joint name count must be 6, got {len(names)}", file=sys.stderr, flush=True)
        return 3

    rclpy.init(args=None)
    node = JointStateBridgeNode(
        topic=str(args.topic),
        frame_id=str(args.frame_id),
        publish_hz=float(args.publish_hz),
        joint_names=names,
    )
    stop_evt = threading.Event()

    def _stdin_reader() -> None:
        while not stop_evt.is_set():
            line = sys.stdin.readline()
            if not line:
                stop_evt.set()
                break
            text = line.strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
                joints = payload.get("joints_deg", [])
                if isinstance(joints, list) and len(joints) == 6:
                    node.update_joints_deg([float(v) for v in joints])
            except Exception:
                continue

    thread = threading.Thread(target=_stdin_reader, daemon=True)
    thread.start()

    try:
        while rclpy.ok() and not stop_evt.is_set():
            rclpy.spin_once(node, timeout_sec=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        stop_evt.set()
        try:
            node.destroy_node()
        except Exception:
            pass
        try:
            rclpy.shutdown()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

