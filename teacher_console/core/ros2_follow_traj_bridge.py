from __future__ import annotations

import argparse
import json
import threading
import time
import uuid
from typing import Dict, List, Tuple

try:
    import rclpy
    from rclpy.action import ActionServer, CancelResponse, GoalResponse
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.node import Node
    from control_msgs.action import FollowJointTrajectory
except Exception as exc:  # pragma: no cover
    rclpy = None
    _IMPORT_ERR = exc
else:
    _IMPORT_ERR = None


def _duration_to_sec(duration_msg) -> float:
    sec = float(getattr(duration_msg, "sec", 0))
    nanosec = float(getattr(duration_msg, "nanosec", 0))
    return sec + nanosec * 1e-9


class FollowTrajBridgeNode(Node):
    def __init__(self, action_name: str, default_joint_names: List[str]) -> None:
        super().__init__("safety_first_follow_traj_bridge")
        self._default_joint_names = list(default_joint_names)
        self._lock = threading.RLock()
        self._goal_ids: Dict[int, str] = {}
        self._cancel_requested: set[str] = set()
        self._acks: Dict[str, Tuple[str, str]] = {}
        self._ack_cv = threading.Condition(self._lock)

        self._stdin_stop = threading.Event()
        self._stdin_thread = threading.Thread(target=self._stdin_loop, daemon=True)
        self._stdin_thread.start()

        self._server = ActionServer(
            self,
            FollowJointTrajectory,
            str(action_name),
            execute_callback=self._execute_cb,
            goal_callback=self._goal_cb,
            cancel_callback=self._cancel_cb,
        )

    def _emit_event(self, payload: Dict[str, object]) -> None:
        print(json.dumps(payload, ensure_ascii=False), flush=True)

    def _goal_cb(self, _goal_request) -> GoalResponse:
        return GoalResponse.ACCEPT

    def _cancel_cb(self, goal_handle) -> CancelResponse:
        gid = ""
        with self._lock:
            gid = self._goal_ids.get(id(goal_handle), "")
            if gid:
                self._cancel_requested.add(gid)
                self._ack_cv.notify_all()
        if gid:
            self._emit_event({"sfs_event": "trajectory_cancel", "goal_id": gid})
        return CancelResponse.ACCEPT

    def _stdin_loop(self) -> None:
        while not self._stdin_stop.is_set():
            import sys

            raw = sys.stdin.readline()
            if not raw:
                self._stdin_stop.set()
                with self._ack_cv:
                    self._ack_cv.notify_all()
                break
            text = raw.strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
            except Exception:
                continue
            if not isinstance(payload, dict):
                continue
            ack_id = str(payload.get("ack_id", "")).strip()
            status = str(payload.get("status", "")).strip().lower()
            message = str(payload.get("message", "")).strip()
            if not ack_id or status not in ("succeeded", "aborted", "canceled"):
                continue
            with self._ack_cv:
                self._acks[ack_id] = (status, message)
                self._ack_cv.notify_all()

    def _wait_ack(self, goal_id: str, timeout_s: float) -> Tuple[str, str]:
        end_t = time.monotonic() + max(0.5, timeout_s)
        with self._ack_cv:
            while rclpy.ok() and not self._stdin_stop.is_set():
                if goal_id in self._acks:
                    return self._acks.pop(goal_id)
                if goal_id in self._cancel_requested:
                    return "canceled", "cancel requested"
                remaining = end_t - time.monotonic()
                if remaining <= 0:
                    return "aborted", "timeout waiting app ack"
                self._ack_cv.wait(timeout=min(0.25, remaining))
        return "aborted", "bridge stdin closed"

    def _execute_cb(self, goal_handle):
        goal_id = str(uuid.uuid4())
        with self._lock:
            self._goal_ids[id(goal_handle)] = goal_id

        traj = goal_handle.request.trajectory
        joint_names = [str(v).strip() for v in list(getattr(traj, "joint_names", [])) if str(v).strip()]
        if not joint_names:
            joint_names = list(self._default_joint_names)

        points = []
        total_time = 0.0
        for p in list(getattr(traj, "points", [])):
            positions = [float(v) for v in list(getattr(p, "positions", []))]
            t_s = _duration_to_sec(getattr(p, "time_from_start", None))
            points.append({"time_from_start": t_s, "positions": positions})
            total_time = max(total_time, t_s)

        self._emit_event(
            {
                "sfs_event": "trajectory_goal",
                "goal_id": goal_id,
                "joint_names": joint_names,
                "points": points,
            }
        )

        status, message = self._wait_ack(goal_id, timeout_s=max(3.0, total_time + 15.0))

        result = FollowJointTrajectory.Result()
        success_code = int(getattr(FollowJointTrajectory.Result, "SUCCESSFUL", 0))
        invalid_code = int(getattr(FollowJointTrajectory.Result, "INVALID_GOAL", -1))
        if status == "succeeded":
            goal_handle.succeed()
            result.error_code = success_code
            result.error_string = message or "trajectory executed"
        elif status == "canceled":
            goal_handle.canceled()
            result.error_code = int(getattr(FollowJointTrajectory.Result, "PATH_TOLERANCE_VIOLATED", -1))
            result.error_string = message or "trajectory canceled"
        else:
            goal_handle.abort()
            result.error_code = invalid_code
            result.error_string = message or "trajectory execution failed"

        with self._lock:
            self._goal_ids.pop(id(goal_handle), None)
            self._cancel_requested.discard(goal_id)
            self._acks.pop(goal_id, None)
        return result

    def close(self) -> None:
        self._stdin_stop.set()
        with self._ack_cv:
            self._ack_cv.notify_all()
        try:
            self._server.destroy()
        except Exception:
            pass


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MoveIt FollowJointTrajectory bridge for Safety First Studio")
    parser.add_argument("--action-name", default="/follow_joint_trajectory")
    parser.add_argument("--joint-name", action="append", default=[])
    return parser.parse_args()


def main() -> int:
    if rclpy is None:
        print(f"[traj_bridge] rclpy/control_msgs import failed: {_IMPORT_ERR}", flush=True)
        return 2

    args = _parse_args()
    names = [str(v).strip() for v in args.joint_name if str(v).strip()]
    if len(names) != 6:
        names = [f"Joint{i + 1}" for i in range(6)]

    rclpy.init(args=None)
    node = FollowTrajBridgeNode(action_name=str(args.action_name), default_joint_names=names)
    executor = MultiThreadedExecutor(num_threads=2)
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            executor.shutdown()
        except Exception:
            pass
        try:
            node.close()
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
