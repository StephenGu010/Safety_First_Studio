# Safety First Studio (Ubuntu 22.04)

Linux GUI host software for the 6-axis Dummy arm (no ROS required for basic usage).

## 1) Install

```bash
cd ~/dummyurdf2/teacher
python3 -m pip install -r teacher_console/requirements.txt
```

Recommended runtime: Python 3.10/3.11.

## 2) Start

```bash
cd ~/dummyurdf2/teacher
python3 -m teacher_console.main --config config/robot_profile.yaml --port /dev/ttyACM0
```

## 3) New Page Layout

- `Dashboard`
- `Teach`
- `Program`
- `Modes`
- `Lighting`
- `Console`
- `Terminal`
- `RViz`

`Safety` tab is removed. Event log is now in `Dashboard`.

## 3.1) Terminal (Script + Bash)

- Top area: single-file `.py` editor (`New/Open/Save/Save As`).
- `Run Script`: auto saves current file and runs by configured Python command.
- `Stop Script`: soft interrupt then force kill fallback.
- Bottom area: command-level bash terminal (`Send`, `Ctrl+C`), shell and script logs are shown together.
- During script run, host serial is disconnected first so script can own the serial port.

## 3.2) RViz (External Window + In-App Control)

- `RViz` page starts/stops a 3-process stack:
  - ROS2 joint state bridge (stdin JSON -> `/joint_states`)
  - `robot_state_publisher`
  - `rviz2` (external window)
- No manual pre-source is required: setup commands are editable in the page config.
- Joint names are auto parsed from URDF revolute joints if `rviz.joint_names` is empty.

## 4) RGB-only UI Design

This hardware only has one RGB light, so UI keeps RGB entry only.

- `Lighting` tab: `RGB ON/OFF`, mode, color picker, preview, query.
- Console quick commands: removed `!LEDON/!LEDOFF`.

Under the hood, when enabling RGB, host also ensures LED visibility path is active.

## 5) Teach: Record / Import / Clear / Play

### Record

- `Start Record` now auto-starts sync polling if sync was off.
- Works when serial is connected.

### Import

- `Import CSV`: expects header `t_s,j1,j2,j3,j4,j5,j6`
- `Import YAML`: imports `movej` steps with `target_deg[6]`

### Clear

- `Clear Live Log`: clears upper stream text only.
- `Clear Record Points`: clears recorder data and table.

### Export

- `Export CSV`
- `Export YAML Program`

## 6) Program: Import CSV/YAML and Play

- `Import YAML`: loads program directly.
- `Import CSV`: converts CSV points to `movej` steps automatically.
- `Save YAML`, `Add/Delete Step`, `Play/Pause/Stop` unchanged.

## 7) CSV -> Program Conversion Rule

When importing CSV into Program:

1. CSV minimum fields: `t_s,j1,j2,j3,j4,j5,j6`
2. All steps are generated as `movej`
3. `duration_s`:
   - first point uses `teach.yaml_default_duration_s`
   - next points use `max(0.05, t_s[i] - t_s[i-1])`
4. `speed_deg_s` uses `teach.yaml_default_speed_deg_s`

## 8) Modes Debug Checklist

`Modes` page has fixed 6-step diagnostics:

1. Connected
2. Sync ON
3. Enabled
4. Model Loaded
5. CMDMODE=5
6. Loop Running (current output observed)

Each step has a status badge and action button.

## 9) CMDMODE Meaning

Protocol number is unchanged:

- `1 = SEQ_POINT`
- `2 = INT_POINT`
- `3 = CONT_TRAJ`
- `4 = MOTOR_TUNE`
- `5 = COMP_CURRENT`

`$i1..i6` is meaningful in `CMDMODE 5`.

## 10) Safety Chain

Emergency flow:

```text
!STOP -> $0,0,0,0,0,0 -> !DISABLE
```

Additional runtime behavior:

- `Emergency Stop` also interrupts running Terminal script first.
- If host serial is disconnected, app will try temporary serial short-connect to send emergency chain.
- Post-estop reconnect policy is configurable (`ask|auto|never`).

App close also triggers shutdown handling.

See also:

- `../README_rviz_integration.md` for full RViz setup and troubleshooting.
