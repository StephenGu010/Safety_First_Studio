# 技术手册

基于保护国家具备工程能力的人才避免在调试时受到伤害的出发点，本项目基于Pyside6的widget框架+Codex的帮助，开发了一款用于dummy机械臂调试的的上位机软件，内部集成了串口通信，自定义快捷指令，数据看板，动态调试，手动示教+关键帧（纯上位机实现），重力补偿+阻抗动态调试（需要配置Pinocchio库）以及ROS2相关的RViz启动器和Moveit启动器（配置可填入robot_profile.yaml文件中）

## Part 0. 安装与环境准备

本章节是本手册的前置步骤，目标是让你在新机器上最快完成可运行环境。  
平台固定：`Ubuntu 22.04`。  
覆盖范围：基础上位机 + RViz/MoveIt 可选联调。

### 0.1 环境需求总览

1. 系统：Ubuntu 22.04（建议桌面版）。
2. Python 运行环境：Conda（Miniconda 或 Miniforge）。
3. 基础 Python 依赖：`PySide6`、`numpy`、`pyserial`、`PyYAML`、`pinocchio`。
4. 串口通信：USB 串口设备可访问（典型 `/dev/ttyACM0`）。
5. 可选 ROS 联调：ROS2 Humble + MoveIt2 + colcon。

### 0.2 版本需求（推荐值 + 兼容范围）

| 组件 | 推荐值 | 兼容范围 | 说明 |
|---|---|---|---|
| OS | Ubuntu 22.04 | 固定 | 项目默认部署平台 |
| Python | 3.10.x | 3.10 ~ 3.11 | ROS Humble 联调建议 3.10 |
| Conda | >= 23 | >= 23 | 建议 Miniconda/Miniforge |
| NumPy | 1.26.4 | >=1.24,<2.0 | 控制与模型计算基础依赖 |
| Pinocchio | 2.7.x | 2.6+ | 用于重力力矩计算 |
| PySide6 | >=6.5,<6.11 | >=6.5,<6.11 | GUI 主框架 |
| pyserial | >=3.5,<4 | >=3.5,<4 | 串口通信 |
| PyYAML | >=6.0,<7 | >=6.0,<7 | 配置与程序文件解析 |
| ROS（可选） | Humble + MoveIt2 | Humble 系列 | RViz/MoveIt 联调链路 |

### 0.3 Conda 环境创建（基础上位机）

```bash
# 1) 创建并激活环境
conda create -n teacher310 python=3.10 -y
conda activate teacher310

# 2) 升级 pip
pip install -U pip

# 3) 安装基础依赖（无 ROS 也可运行基础上位机）
pip install "numpy==1.26.4" "PySide6>=6.5,<6.11" "pyserial>=3.5,<4" "PyYAML>=6.0,<7"
```

说明：

1. 当前工程内无可靠 `requirements.txt`，请以本章节命令为准。
2. 若只做串口控制与基础 UI，本节完成即可启动主程序。

### 0.4 Pinocchio 安装与验证（重点）

`Modes`（Zero-G / Impedance）依赖 Pinocchio。缺失时会出现 `model load failed` 或无法进入模式环。

```bash
# 优先 conda-forge，避免 pip 同名包歧义
conda install -c conda-forge "pinocchio=2.7.*" -y

# 若求解版本失败，可放宽版本后再装
conda install -c conda-forge pinocchio -y
```

API 验证脚本：

```bash
python - <<'PY'
import numpy
import pinocchio
import serial
import yaml
import PySide6
print("deps ok")
print("numpy:", numpy.__version__)
print("pinocchio:", pinocchio.__version__)
PY
```

Modes 关键导入验证：

```bash
python - <<'PY'
from teacher_console.core.model_pinocchio import PinocchioModel
print("PinocchioModel import ok")
PY
```

### 0.5 ROS2 / RViz / MoveIt 可选安装（联调用）

仅当你需要 RViz/MoveIt 联调时执行本节。

```bash
# 1) 安装 ROS2 + MoveIt + colcon
sudo apt update
sudo apt install -y ros-humble-desktop ros-humble-moveit python3-colcon-common-extensions

# 2) 进入 ROS 环境
source /opt/ros/humble/setup.bash

# 3) 构建 MoveIt 工作区（使用系统 Python，避免 conda 干扰 colcon）
cd /home/liyq/ws_moveit2
colcon build --symlink-install \
  --packages-select dummy_moveit_description dummy_moveit_config \
  --cmake-args -DPython3_EXECUTABLE=/usr/bin/python3

# 4) source 工作区
source /home/liyq/ws_moveit2/install/setup.bash
```

联调自检：

```bash
ros2 pkg prefix dummy_moveit_config
ros2 launch dummy_moveit_config move_group.launch.py
```

### 0.6 启动与自检（5分钟）

基础启动命令：

```bash
conda activate teacher310
cd /home/liyq/Desktop/Safety_First
python -m teacher_console.main --config config/robot_profile.yaml --port /dev/ttyACM0
```

启动后快速检查：

1. `Dashboard` 有实时状态刷新（连接、模式、关节帧）。
2. `Quick Control` 可执行：`Connect -> !START -> Start Sync`。
3. `Modes` 页不出现 `model load failed`。
4. （可选）`RViz` 页执行 `Diagnose -> Preflight -> Start` 可通过或仅 warning。

### 0.7 最终步骤清单（按顺序执行）

- [ ] 1. 创建并激活 `teacher310`。  
- [ ] 2. 安装基础依赖（PySide6 / NumPy / pyserial / PyYAML）。  
- [ ] 3. 安装 Pinocchio 并完成导入验证。  
- [ ] 4. 确认 `config/robot_profile.yaml` 中串口与 URDF 路径。  
- [ ] 5. 启动上位机并确认 Dashboard 正常刷新。  
- [ ] 6. 验证 Modes 可进入（Model Loaded + CMDMODE=5）。  
- [ ] 7. 若启用 RViz/MoveIt，完成 ROS build/source/preflight。  
- [ ] 8. 执行安全链验证：`!STOP -> $0,0,0,0,0,0 -> !DISABLE`。  

判定标准：

1. `import numpy, pinocchio, serial, yaml, PySide6` 无异常。
2. `python -m teacher_console.main --config config/robot_profile.yaml --port /dev/ttyACM0` 可启动。
3. `Modes` 页不再出现 model load failed。
4. RViz 联调链路 preflight 可通过或只剩 warning。

## Part I. 串口命令清单

### I-1. 全局规则

| 项 | 规则 |
|---|---|
| 命令前缀 | `!` 系统控制，`#` 查询/设置，`>` `@` `&` 运动流，`$` 电流流 |
| 行结束 | 建议 `\n` |
| 通道差异 | USB 放行完整；UART4 在未使能时仅处理 `!` |
| 典型回包 | 成功 `ok ...`；失败 `error ...` |
| 流命令回包 | `>` `@` `&` 先回 FIFO 余量，再由解析线程回 `ok` |

### I-2. CMDMODE 速览

| `#CMDMODE` | 名称 | 核心语义 | 典型用途 |
|---|---|---|---|
| 1 | `SEQ_POINT` | 顺序点位，偏“执行到位” | 有序动作序列 |
| 2 | `INT_POINT` | 可中断点位，快速切换目标 | 常规点位控制 |
| 3 | `CONT_TRAJ` | 连续轨迹语义 | 轨迹流 |
| 4 | `MOTOR_TUNE` | 电机调参维护 | 维护/调参 |
| 5 | `COMP_CURRENT` | 柔顺电流模式，解析 `$i1..i6` | Zero-G / Impedance |

关键边界：

1. `!START` 只使能，不切模式。
2. `$...` 只有在 `CMDMODE=5` 下才生效。
3. `$0,0,0,0,0,0` 是清电流，不是去使能。

### I-3. `!` 系统控制命令

| 命令 | 输入格式 | 成功回包 | 失败回包 | 前置条件 | 风险 |
|---|---|---|---|---|---|
| `!START` | `!START` | `Started ok` | `error BAD_BANG_CMD` | 串口已连接 | 中 |
| `!STOP` | `!STOP` | `Stopped ok` | 同上 | 串口已连接 | 高 |
| `!DISABLE` | `!DISABLE` | `Disabled ok` | 同上 | 串口已连接 | 高 |
| `!HOME` | `!HOME` | `Started ok` | 同上 | 设备已使能 | 高 |
| `!RESET` | `!RESET` | `Started ok` | 同上 | 串口已连接 | 中 |
| `!CALIBRATION` | `!CALIBRATION` | `calibration ok` | 同上 | 维护场景 | 高 |
| `!LEDON` | `!LEDON` | `ok LED ON` | 同上 | 串口已连接 | 低 |
| `!LEDOFF` | `!LEDOFF` | `ok LED OFF` | 同上 | 串口已连接 | 低 |
| `!RGBON` | `!RGBON` | `ok RGB ON` | 同上 | 串口已连接 | 低 |
| `!RGBOFF` | `!RGBOFF` | `ok RGB OFF` | 同上 | 串口已连接 | 低 |

### I-4. `#` 查询与设置命令

### I-4.1 状态查询

| 命令 | 输入格式 | 成功回包 | 失败回包 | 用途 |
|---|---|---|---|---|
| `#GETJPOS` | `#GETJPOS` | `ok j1 j2 j3 j4 j5 j6` | `error BAD_HASH_CMD` | 读关节角（deg） |
| `#GETLPOS` | `#GETLPOS` | `ok x y z a b c` | 同上 | 读末端位姿 |
| `#GETMODE` | `#GETMODE` | `ok <num> <name>` | 同上 | 读当前 CMDMODE |
| `#GETENABLE` | `#GETENABLE` | `ok 0/1` | 同上 | 读使能状态 |
| `#GETRGB` | `#GETRGB` | `ok LED <0/1> RGB <0/1> MODE <m> COLOR <r> <g> <b>` | 同上 | 读 RGB 状态 |

### I-4.2 模式与灯光设置

| 命令 | 输入格式 | 成功回包 | 失败回包 | 备注 |
|---|---|---|---|---|
| `#CMDMODE` | `#CMDMODE <1~5>` | `ok Set command mode to [m]` | `error BAD_HASH_CMD` | 切控制模式 |
| `#RGBMODE` | `#RGBMODE <mode>` | `ok RGB mode [m]` | 同上 | 切 RGB 预置 |
| `#RGBCOLOR` | `#RGBCOLOR <r> <g> <b>` | `ok RGB color [r g b]` | 同上 | 0~255 越界夹紧 |

RGB 模式号：

| 模式号 | 含义 |
|---|---|
| 0 | RAINBOW |
| 1 | FADE |
| 2 | BLINK |
| 3 | ALLRed |
| 4 | ALLGreen |
| 5 | ALLBlue |
| 6 | ALLOff |
| 7 | ALLWhite |
| 8 | CUSTOM |

### I-4.3 电机维护命令

| 命令 | 输入格式 | 成功回包 | 失败回包 | 风险 |
|---|---|---|---|---|
| `#SET_DCE_KP` | `#SET_DCE_KP <node> <kp>` | `ok SET MOTOR [n] DCE_KP [v]` | `error BAD_...`/`...is wrong` | 高 |
| `#SET_DCE_KI` | `#SET_DCE_KI <node> <ki>` | `ok SET MOTOR [n] DCE_KI [v]` | 同上 | 高 |
| `#SET_DCE_KD` | `#SET_DCE_KD <node> <kd>` | `ok SET MOTOR [n] DCE_KD [v]` | 同上 | 高 |
| `#REBOOT` | `#REBOOT <node>` | `ok REBOOT MOTOR [n]` | 同上 | 高 |

`node` 允许范围 `1~6`。

### I-5. `>` `@` `&` 运动流命令

| 命令 | 输入格式 | 前置条件 | 成功回包 | 失败回包 |
|---|---|---|---|---|
| `>` | `>j1,j2,j3,j4,j5,j6[,speed]` | 常用 mode 1/2/3 | FIFO 余量 + `ok` | `error CMD FIFO FULL` / 解析错误 |
| `&` | `&j1,j2,j3,j4,j5,j6[,speed]` | 常用 mode 1/2/3 | 同上 | 同上 |
| `@` | `@x,y,z,a,b,c[,speed]` | 常用 mode 1/2/3 | 同上 | 同上 |

说明：

1. mode 1/3 偏执行到位，mode 2 偏快速可中断。
2. FIFO 满通常是上位机发送过快或控制线程消费跟不上。

### I-6. `$` 电流流命令

| 命令 | 输入格式 | 前置条件 | 成功回包 | 失败回包 |
|---|---|---|---|---|
| `$` | `$i1,i2,i3,i4,i5,i6` | `!START` 且 `#CMDMODE 5` | `ok` | `error BAD_CURRENT_CMD` |

关键约束：

1. 固件每轴限幅：`±1.5A`。
2. `>200ms` 未收到新 `$...`：看门狗自动清零电流。
3. 非 mode5 下发 `$...` 会表现为“无效/被覆盖”。

### I-7. FAQ（高频误解）

**Q1：为什么 `!START` 后还是很硬？**  
A：`!START` 只使能，不会自动进入柔顺。若仍在 mode 1/2/3，位置控制会顶手。

**Q2：为什么 `$0...` 后还不算完全放开？**  
A：`$0...` 只清电流，不去使能。要彻底放开请 `!DISABLE`。

**Q3：为什么 `$...` 发了没效果？**  
A：优先检查：`CMDMODE=5`、`ENABLE=1`、6轴电流格式完整。

---

## Part II. 操作手册

### II-0. 最短路径

目标：确认设备连通并跑通一次 mode5。

前置条件：机械臂上电、串口线连接。

步骤：

1. Connect
2. `!START`
3. Start Sync
4. `#CMDMODE 5`
5. 连续发送 `$0,0,0,0,0,0`
6. 检查 `#GETMODE` 与 `#GETENABLE`

成功判据：

1. `#GETMODE -> ok 5 COMP_CURRENT`
2. `#GETENABLE -> ok 1`
3. 无持续 `CMD FIFO FULL`

第一检查点（失败时）：先确认 sync 是否真的在跑（有 `#GETJPOS` 更新）。

### II-1. 首次连通 SOP

目标：建立稳定基础通信。

前置条件：`serial.port`、`serial.baudrate` 配置正确。

步骤：

1. 打开上位机，选择串口并 Connect。
2. 点击 `!START` 使能。
3. 点击 Start Sync。
4. 观察状态轮询：`#GETJPOS/#GETMODE/#GETENABLE`。

成功判据：

1. `Connected` 状态为 true。
2. `#GETENABLE` 返回 `ok 1`。

第一检查点：若连接失败，先排查串口占用（脚本/其他终端）。

### II-2. 点位控制 SOP

目标：在位置控制模式下执行关节/笛卡尔目标。

前置条件：已使能，sync 正常。

步骤：

1. `#CMDMODE 2`（推荐）
2. 发 `>` 或 `@` 或 `&` 命令
3. 观察回包与关节变化

成功判据：

1. 回包无 `error`
2. 关节值按预期变化

第一检查点：若报 `CMD FIFO FULL`，降低发送频率。

### II-3. Zero-G SOP

目标：减小掰动阻力，实现重力补偿助力。

前置条件：

1. 已使能（`!START`）
2. sync 开启且关节帧新鲜
3. `CMDMODE=5`

步骤：

1. 进入 `#CMDMODE 5`
2. 连续发送 `$i1..i6`（上位机 loop 或脚本）
3. 观察电流与手感

成功判据：

1. 掰动阻力明显降低
2. 松手不应有明显“弹簧回弹”
3. 电流不长期贴边 `±current_limit_a`

第一检查点：若助力间歇消失，优先查 `$...` 是否连续（看门狗 200ms）。

### II-4. Impedance SOP

目标：实现“可拨动 + 回弹到参考位”的阻抗手感。

前置条件：

1. 已使能 + sync 正常
2. `CMDMODE=5`
3. 已执行 `Capture q_ref`

步骤：

1. 在目标姿态执行 `Capture q_ref`
2. 启动阻抗控制并连续发送 `$...`
3. 人工拨动并释放，观察回弹

成功判据：

1. 可被外力拨开
2. 松手后回到 `q_ref` 附近
3. 不出现持续振荡

第一检查点：回不去位先查 `kp` 与 `current_limit_a`；有振荡先查 `kd`。

### II-5. Teach 录制与回放 SOP

目标：记录人工示教轨迹并快速回放。

前置条件：已连接。

步骤：

1. `Start Record`（会自动拉起 sync）
2. 示教动作
3. `Stop Record`
4. `Play Recorded` 或导出 CSV/YAML

成功判据：

1. 录制表有有效点
2. 回放按时间顺序执行

第一检查点：若录不到点，先看是否 connected + sync。

### II-6. Program 执行 SOP

目标：执行结构化程序（YAML/CSV）。

前置条件：程序非空，机器人可控。

步骤：

1. 导入 YAML/CSV
2. 检查 step 参数
3. `Play` -> `Pause/Resume` -> `Stop`

成功判据：

1. step 按顺序执行
2. 可稳定暂停/恢复

第一检查点：若 Play 失败，先看 program 是否为空或模式冲突。

### II-7. 急停与恢复 SOP

目标：在异常情况下快速收敛风险。

步骤：

1. 点击 Emergency Stop
2. 系统执行链：`!STOP -> $0... -> !DISABLE`
3. 若脚本在运行，先中断脚本进程
4. 必要时按策略重连串口

成功判据：

1. 使能关闭
2. 电流归零
3. 控制环停止

第一检查点：若主串口断开，检查是否走了临时串口短连接急停路径。

---

## Part III. 技术节点（Pinocchio + 控制模型 + 配置）

### III-1. 控制与数据流节点

看图目标：先搞清“谁算电流、谁发命令、谁执行”。

```mermaid
flowchart LR
    UI[UI Params/Mode] --> AC[AppController]
    AC --> LOOP[ZeroGravityLoop / ImpedanceLoop]
    LOOP --> RP[RobotProtocol.send_currents]
    RP --> FW[Firmware CMDMODE 5]
    FW --> MOTOR[Motor Current]
    FW --> FB[#GETJPOS/#GETMODE/#GETENABLE]
    FB --> SS[StateStore]
    SS --> UI
```

图结论：控制闭环是“上位机算电流 + 固件执行限流与看门狗”。

### III-2. Pinocchio 映射节点

看图目标：理解实机关节角如何进入动力学模型。

```text
q_robot_deg
 -> q_model_rad = deg2rad((q_deg + offset_deg) * sign)
 -> Pinocchio gravity(q_model)
 -> tau_nm
 -> tau_robot = tau_model * sign
```

图结论：`joint_map/joint_sign/joint_offset_deg` 决定“方向是否正确”，错误会直接导致补偿反向。

公式：

```text
q_model[idx_i] = deg2rad((q_robot_deg[i] + offset_deg[i]) * sign[i])
tau_robot[i]   = g[idx_i] * sign[i]
```

变量单位：`q` 为 `deg/rad`，`tau` 为 `Nm`。

工程意义：映射正确是 Zero-G/Impedance 的先决条件。

对应实现：`teacher_console/core/model_pinocchio.py::compute_gravity_torque_nm()`。

### III-3. Zero-G 控制律节点

看图目标：理解“助力从哪里来、为什么会粘滞或突跳”。

```text
qdot_raw = (q - q_prev)/dt
qdot     = clip(deadband(qdot_raw))
i_coul   = i_coulomb * tanh(qdot/v0)
i_raw    = (tau*k_tau2i + i_bias + i_coul) * startup_scale
i_cmd    = clamp(i_raw, +/- current_limit_a)
```

图结论：`k_tau2i` 决定主助力，`i_bias` 修慢漂，`i_coulomb` 破静摩擦，`startup ramp` 管启动冲击。

变量单位：

1. `tau`：`Nm`
2. `k_tau2i`：`A/Nm`
3. `i_bias/i_coulomb/i_cmd`：`A`
4. `qdot`：`deg/s`

参数调节方向：

1. 太重：增 `k_tau2i`
2. 反顶手：降 `k_tau2i` 或修 `i_bias`
3. 低速粘：增 `i_coulomb`

对应实现：`teacher_console/core/control_loops.py::ZeroGravityLoop._loop()`。

### III-4. Impedance 控制律节点

看图目标：理解“拨动可动 + 松手回弹”的数学来源。

```text
q_ref    = capture_reference()
qdot_f   = LPF(clip(deadband((q-q_prev)/dt)))
i_ff     = tau*k_tau2i + i_bias + i_coulomb*tanh(qdot_f/v0)
i_raw    = i_ff + kp*(q_ref - q) + kd*(-qdot_f)
i_cmd    = clamp(i_raw, +/- current_limit_a)
```

图结论：`kp` 是“弹簧硬度”，`kd` 是“阻尼”，两者与 `i_ff` 共同决定回弹手感。

变量单位：

1. `kp`：`A/deg`
2. `kd`：`A/(deg/s)`

参数调节方向：

1. 回不去：增 `kp`（必要时增限流）
2. 过冲振荡：增 `kd` 或降 `kp`

对应实现：`teacher_console/core/control_loops.py::ImpedanceLoop._loop()`。

### III-5. YAML 配置地图（按功能分区）

### III-5.1 分区图

```text
config/robot_profile.yaml
├─ serial   串口
├─ model    模型与映射
├─ control  控制参数
├─ runtime  时序与频率
├─ terminal 脚本终端行为
├─ rviz     ROS/RViz/MoveIt 编排
├─ logging  日志
└─ ui       UI 开关
```

### III-5.2 配置改动影响矩阵

| 分区 | 关键键 | 影响功能 | 可能副作用 | 回滚建议 |
|---|---|---|---|---|
| `serial` | `port`, `baudrate` | 连接与命令收发 | 连接失败/回包超时 | 恢复已知可用串口配置 |
| `model` | `urdf_path`, `joint_sign`, `joint_offset_deg` | 模型显示 + 力矩方向 | 补偿反向、姿态漂移 | 用标定前备份恢复 |
| `control` | `k_tau2i`,`i_bias`,`i_coulomb`,`kp`,`kd`,`current_limit_a` | Zero-G/Impedance 手感 | 抖动、过冲、打满电流 | 单参数回退 + 小步重调 |
| `runtime` | `control_hz`,`poll_hz_mode5`,`mode5_*` | 控制稳定性/延迟 | 断续助力、噪声放大 | 恢复默认频率与阈值 |
| `terminal` | `python_cmd`,`post_estop_reconnect` | 脚本运行与急停恢复 | 中断策略不匹配 | 恢复 `ask` 策略 |
| `rviz` | `stack_mode`,`ros_setup_cmd`,`workspace_setup_cmd`,`moveit_*` | RViz/MoveIt 启动链 | 双窗口、包不可见、语义冲突 | 切回 `stack_mode=rviz` 验证 |
| `logging` | `enable`,`dir` | 日志可追溯性 | 排障证据缺失 | 打开日志并限制轮转 |
| `ui` | `dev_allow_legacy_rviz_build` | UI 兼容路径 | 掩盖 UI 合约问题 | 默认关闭，仅临时开启 |

---

## Part IV. 故障定位（Troubleshooting）

### IV-1. 快速决策树

看图目标：把“无助力、抖动、回不去位”快速落到第一检查点。

```mermaid
flowchart TD
    A[现场故障] --> B{Connected?}
    B -- No --> C[Connect + 检查 serial]
    B -- Yes --> D{Enabled=1?}
    D -- No --> E[发送 !START]
    D -- Yes --> F{目标是否 mode5 柔顺?}
    F -- No --> G[检查 CMDMODE 1/2/3 + >/@/&]
    F -- Yes --> H{#GETMODE=5?}
    H -- No --> I[#CMDMODE 5]
    H -- Yes --> J{持续发送 $...?}
    J -- No --> K[检查发送频率与线程节拍]
    J -- Yes --> L{stale joints 告警?}
    L -- Yes --> M[Start Sync + force query]
    L -- No --> N{current saturation 高频?}
    N -- Yes --> O[降增益或重配限流]
    N -- No --> P[按参数映射调 k_tau2i/i_bias/i_coulomb/kp/kd]
```

图结论：先判“链路与前置条件”，再调参数，避免误调。

### IV-2. 最小排障命令包

```text
#GETENABLE
#GETMODE
#GETJPOS
!START
#CMDMODE 5
$0,0,0,0,0,0
!STOP
!DISABLE
```

### IV-3. 高频症状映射

| 症状 | 第一检查点 | 第二检查点 | 第三检查点 |
|---|---|---|---|
| Zero-G 无助力 | `#GETMODE` 是否 5 | `$...` 是否连续 | `k_tau2i` 是否过小 |
| 阻抗不回位 | `q_ref` 是否采集 | `kp` 与限流是否过小 | `kd` 是否过大导致迟滞 |
| 低速抖动 | `qdot deadband` | `i_coulomb` 是否过大 | 串口抖动与采样噪声 |
| 间歇发软 | 看门狗超时 | 发送线程频率 | CPU/串口占用 |
| `CMD FIFO FULL` | 发送频率 | 队列消费速度 | 减少并发流命令 |

---

## Part V. 安全与边界

### V-1. 命令边界

| 命令 | 做什么 | 不做什么 |
|---|---|---|
| `!STOP` | 停动作/清队列（急停语义） | 不保证去使能 |
| `$0,0,0,0,0,0` | 清电流命令 | 不切模式、不去使能 |
| `!DISABLE` | 去使能 | 不自动清理业务配置 |

### V-2. 推荐收敛链

```text
!STOP -> $0,0,0,0,0,0 -> !DISABLE
```

### V-3. mode5 安全约束

1. 固件看门狗：`COMPLIANT_TIMEOUT_MS = 200`。
2. 固件硬限流：`COMPLIANT_CURRENT_CLAMP = 1.5A`。
3. 上位机软限流：`current_limit_a`。
4. 实际生效上限：`min(软限流, 硬限流)`。

---

## Appendix. 代码溯源索引（文件+函数）

| 主题 | 文件 | 关键函数/对象 |
|---|---|---|
| 命令入口 | `UserApp/protocols/ascii_protocol.cpp` | `HandleBangCmd`, `HandleHashCmd`, `PushStreamCmd` |
| 固件模式执行 | `Robot/instances/dummy_robot.cpp` | `SetCommandMode`, `CommandHandler::ParseCommand` |
| mode5 安全 | `Robot/instances/dummy_robot.cpp` | `SetJointCurrents`, `ZeroJointCurrents`, `CompliantWatchdogTick` |
| 固件常量 | `Robot/instances/dummy_robot.h` | `COMPLIANT_TIMEOUT_MS`, `COMPLIANT_CURRENT_CLAMP` |
| 上位机协议封装 | `teacher_console/core/robot_protocol.py` | `set_mode`, `get_mode`, `send_currents` |
| Zero-G/Impedance | `teacher_console/core/control_loops.py` | `ZeroGravityLoop._loop`, `ImpedanceLoop._loop` |
| 模型与重力 | `teacher_console/core/model_pinocchio.py` | `compute_gravity_torque_nm` |
| 控制编排 | `teacher_console/core/app_controller.py` | `_ensure_mode5_runtime_ready`, `start_zero_gravity`, `start_impedance`, `emergency_stop` |
| 配置源 | `config/robot_profile.yaml` | `serial/model/control/runtime/terminal/rviz/logging/ui` |

