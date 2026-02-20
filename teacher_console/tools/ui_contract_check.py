from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Dict, Tuple, Type

from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QWidget

from teacher_console.ui.gen.ui_rviz_widget import Ui_RvizWidget


RVIZ_UI_CONTRACT: Dict[str, Type[QWidget]] = {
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


def _check_rviz_contract() -> Tuple[bool, str]:
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    ui = Ui_RvizWidget()
    ui.setupUi(host)

    missing = []
    invalid = []
    for name, expected in RVIZ_UI_CONTRACT.items():
        obj = getattr(ui, name, None)
        if obj is None:
            missing.append(name)
            continue
        if not isinstance(obj, expected):
            invalid.append(f"{name} (expect {expected.__name__}, got {type(obj).__name__})")

    if missing or invalid:
        chunks = []
        if missing:
            chunks.append("missing: " + ", ".join(missing))
        if invalid:
            chunks.append("type mismatch: " + ", ".join(invalid))
        return False, "; ".join(chunks)

    if host.objectName() != "rvizWidget":
        return False, f"root objectName should be 'rvizWidget', got '{host.objectName()}'"

    # Keep app alive for Qt object lifetime until checks done.
    _ = app
    return True, "ok"


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate generated Qt UI contract")
    parser.add_argument(
        "--root",
        default="",
        help="Optional project root for display only",
    )
    args = parser.parse_args()

    if args.root:
        root = Path(args.root).resolve()
        print(f"[ui_contract] root={root}")

    ok, detail = _check_rviz_contract()
    if not ok:
        print(f"[ui_contract][FAIL] rviz_widget: {detail}")
        return 1
    print("[ui_contract][OK] rviz_widget")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
