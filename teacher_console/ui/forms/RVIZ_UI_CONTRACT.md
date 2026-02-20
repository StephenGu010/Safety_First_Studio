# RViz UI Contract

This file defines the stable contract between:

1. `teacher_console/ui/forms/rviz_widget.ui` (source of truth for layout), and
2. `teacher_console/ui/rviz_widget.py` (runtime logic wrapper).

## Rules

1. Do not rename contract object names.
2. Do not change widget types for contract entries.
3. Regenerate `teacher_console/ui/gen/ui_rviz_widget.py` after every `.ui` edit.
4. Run `python -m teacher_console.tools.ui_contract_check` before commit/copy.

## Required Object Names and Types

| objectName | type |
| --- | --- |
| edt_ros_setup | QLineEdit |
| edt_ws_setup | QLineEdit |
| edt_rsp_cmd | QLineEdit |
| edt_rviz_cmd | QLineEdit |
| edt_rviz_cfg | QLineEdit |
| btn_pick_rviz_cfg | QPushButton |
| lbl_urdf | QLabel |
| edt_joint_names | QLineEdit |
| cmb_stack_mode | QComboBox |
| btn_auto_cfg | QPushButton |
| btn_calibrate_offsets | QPushButton |
| btn_diag_env | QPushButton |
| btn_apply_suggestions | QPushButton |
| btn_preflight | QPushButton |
| btn_start | QPushButton |
| btn_stop | QPushButton |
| btn_save_cfg | QPushButton |
| btn_save_profile | QPushButton |
| btn_load_profile | QPushButton |
| lbl_mode | QLabel |
| lbl_env_mode | QLabel |
| lbl_distro | QLabel |
| lbl_bridge_py | QLabel |
| lbl_bridge | QLabel |
| lbl_rsp | QLabel |
| lbl_rviz | QLabel |
| err_view | QPlainTextEdit |
| log_view | QPlainTextEdit |

## Styling Notes

Runtime wrapper `rviz_widget.py` applies these style object names:

1. `edt_rsp_cmd` -> `rvizCmdEditor`
2. `edt_rviz_cmd` -> `rvizCmdEditor`
3. `err_view` -> `rvizErrorSummaryView`
4. `log_view` -> `rvizLog`
