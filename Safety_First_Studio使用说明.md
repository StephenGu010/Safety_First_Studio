# Safety First Studio 功能手册

​																											——Developed by Stephen



## 1. 内容导览（按问题找章节）

| 现场问题 | 先看章节 | 再看章节 |
|---|---|---|
| 串口连接不上 | `2. Quick Control` | `11. 常见故障总索引` |
| 已连接但角度不刷新 | `2. Quick Control` | `3. Dashboard` |
| Teach 能录但不能放 | `4. Teach` | `5. Program` |
| Program 播放中断 | `5. Program` | `11. 常见故障总索引` |
| Zero-G 没有助力 | `6. Modes` | `2. Quick Control` |
| 阻抗回弹过冲或抖动 | `6. Modes` | `11. 常见故障总索引` |
| RGB 不生效 | `7. Lighting` | `8. Console` |
| Console 回包正常但动作不对 | `8. Console` | `12. 代码溯源` |
| Terminal 脚本占用串口 | `9. Terminal` | `2. Quick Control` |
| RViz 起不来 | `10. RViz` | `11. 常见故障总索引` |
| MoveIt 双窗口冲突 | `10. RViz` | `12. 代码溯源` |
| 急停后恢复不一致 | `2. Quick Control` | `11. 常见故障总索引` |

<a id="quick-control"></a>
## 2. 全局入口：Quick Control

Quick Control 是全局控制中枢，负责连接、使能、急停、同步，可配置URDF文件。

### 包含功能

1. 串口选择与 `Connect/Disconnect`。
2. 机器人使能控制（`!START` / `!DISABLE`）。
3. 紧急停机（Emergency Stop）。
4. 同步轮询开关（`Start Sync` / `Stop Sync`）。
5. 顶部状态条（Connected / Mode / Sync / Model）。



![Quick Control 串口配置与全局控制](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/%E4%B8%B2%E5%8F%A3%E9%85%8D%E7%BD%AE.png)  


### 操作步骤

1. 选择端口并 `Connect`。
2. 点击 `!START`。
3. 点击 `Start Sync`。
4. 确认顶部状态条连续刷新。

### 注意事项

1. `!START` 只上使能，不会自动切换到柔顺控制。
2. 不开 Sync，很多依赖实时关节数据的功能会失效。
3. 急停后若发生临时断连，需要按策略重连。

### 排障入口

1. 先看顶部状态条是否完整刷新。
2. 再看 `Dashboard` 的 Runtime 与 Event Log。
3. 最后到 `Console` 检查协议回包。

<a id="tab-dashboard"></a>
## 3. Dashboard

Dashboard 是运行态体检页，用于快速判断系统是否处于可控状态。

### 包含功能

1. 6 轴关节角实时显示。
2. Runtime 状态（连接、使能、模式、TX/RX、最后回包）。
3. Event Log 告警流。

### 核心机制

1. 数据来自 `StateStore` 快照。
2. 快照由轮询线程与串口接收事件持续更新。
3. Dashboard 不发控制命令，定位是可观测性面板。
   ![Dashboard 运行状态总览](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/dashboard%E9%9D%A2%E6%9D%BF.png)  

### 操作步骤

1. 观察关节角是否持续刷新。
2. 确认 `Mode / Enabled / Sync` 三项状态。
3. 出现告警先记录 Event Log，再复现问题。

### 注意事项

1. Dashboard 负责发现问题，不负责修复问题。
2. 出现 `CMD FIFO FULL` 时优先处理时序与发送频率。

### 排障入口

1. 先看 Runtime 当前状态。
2. 再看 Event Log 最新几条。
3. 需要协议细节时转到 `Console`。

<a id="tab-teach"></a>
## 4. Teach（拖拽示教）

Teach 用于快速示教采样、回放验证和轨迹导入导出。

### 包含功能

1. `Start Record / Stop Record`。
2. `Play Recorded` 回放。
3. `Import/Export CSV/YAML`。
4. 记录表与实时数据流展示。

### 核心机制

1. 开始录制时会确保 sync 有效。
2. 采样由时间阈值和关节变化阈值共同触发。
3. 回放链路复用 Program 执行器，不是直接重发采样点。
   ![Teach 主面板](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/teach%E9%9D%A2%E6%9D%BF.png)  

看图目标：确认录制过程中数据增长是否正常。  
![Teach 记录示教](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/teach%E8%AE%B0%E5%BD%95%E7%A4%BA%E6%95%99.png)  
图结论：录制为空时先检查实时关节帧。

看图目标：确认回放入口与记录内容一致。  
![Teach 播放示教](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/teach%E6%92%AD%E6%94%BE%E7%A4%BA%E6%95%99.png)  
图结论：回放异常通常是数据质量或执行前置条件问题。

### 操作步骤

1. 点击 `Start Record`。
2. 手动示教。
3. 点击 `Stop Record`。
4. 点击 `Play Recorded` 验证。
5. 需要存档时导出 CSV/YAML。

### 注意事项

1. 没有 fresh joints 时，录制结果会劣化或为空。
2. 回放前确认机器人已使能。
3. 导入文件要核对列格式和单位。

### 排障入口

1. 先看记录表是否有有效点。
2. 再看回放时 Event Log。
3. 再看 Program 执行状态。

<a id="tab-program"></a>
## 5. Program（节点编排）

Program 是结构化动作执行页，用于可重复、可暂停、可恢复的程序运行。

### 包含功能

1. YAML/CSV 导入。
2. 步骤编辑与顺序调整。
3. `Play / Pause / Resume / Stop`。
4. 程序保存（YAML）。

### 核心机制

1. Program 由 `ProgramRunner` 状态机驱动。
2. 每个 step 的 mode/duration/speed/目标角被解析后下发。
3. Teach 回放实质上也走 Program 执行链。

### 操作步骤

1. 导入程序文件。
2. 核对每个 step 参数。
3. 点击 `Play` 执行。
4. 按需 `Pause/Resume`。
5. 完成后可 `Save YAML`。

### 注意事项

1. 空程序或参数缺失会导致播放失败。
2. mode5 相关 step 依赖 enabled 与 fresh joints 前置条件。
3. 执行中大改参数，建议先 `Stop` 再改。

### 排障入口

1. 先看当前 step 是否有效。
2. 再看是否被其他模式抢占控制权。
3. 最后看 Event Log 与 Console 回包。

### 技术点（Program）

1. `ProgramRunner` 是可暂停/可恢复状态机，不是简单循环发送器。
2. Teach 到 Program 是数据转换；Program 到串口是执行调度。
3. 排障时先分离“数据问题”与“执行问题”。

看图目标：理解 Program 执行结果的界面呈现（示意图复用）。  
![Program 执行示意（复用 Teach 播放示教图）](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/teach%E6%92%AD%E6%94%BE%E7%A4%BA%E6%95%99.png)  
图结论：Program 重点是状态机执行一致性。

<a id="tab-modes"></a>
## 6. Modes

Modes 是 Zero-G 与 Impedance 的参数整定和运行入口。

### 包含功能

1. 模式动作：`Start/Stop Zero-G`、`Start/Stop Impedance`、`Capture q_ref`。
2. 参数配置：`k_tau2i`、`i_bias`、`kp`、`kd`、`current_limit_a`。
3. 调试检查：连接、使能、同步、模式、Loop 健康状态。

### 核心机制

1. 启动前会检查 sync 与 fresh joints 前置条件。
2. Zero-G/Impedance 在 `CMDMODE=5` 下持续输出 `$i1..i6`。
3. 稳定性依赖 `startup ramp`、`deadband`、`clip` 与 `clamp`。

### 操作步骤

1. 完成 `Connect + !START + Start Sync`。
2. 调整参数并 `Apply Params`。
3. Zero-G：`Start Zero-G`。
4. Impedance：先 `Capture q_ref` 再 `Start Impedance`。
5. 停止时先 `Stop`，必要时执行安全链。

### 注意事项

1. mode5 电流断流超过 200ms 会被看门狗清零。
2. `current_limit_a` 太小会导致“看似模式无效”。
3. 阻抗过冲优先调 `kd`，再看 `kp`。

### 排障入口

1. 先看前置检查是否全部通过。
2. 再看 `#GETMODE` 和 `#GETENABLE`。
3. 最后看 stale/saturation 告警。

### 技术点（Modes）

1. Pinocchio 映射决定重力补偿方向，映射错会直接反向助力。
2. `k_tau2i` 决定主助力，`i_bias` 修静态偏差，`kp/kd` 决定阻抗手感。
3. 数学细节见 `README_Serial_Control_Playbook.md` 的 `Part III`。

看图目标：先掌握参数区与模式按钮对应关系。  
![Modes 参数配置步骤](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/%E9%87%8D%E5%8A%9B%E8%A1%A5%E5%81%BF%2B%E9%98%BB%E6%8A%97%E6%A8%A1%E5%BC%8F%E9%85%8D%E7%BD%AE%E6%AD%A5%E9%AA%A4.png)  
图结论：先配参数再开模式，稳定性更高。

看图目标：明确 Zero-G/Impedance 的推荐操作顺序。  
![Modes 操作顺序](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/%E9%87%8D%E5%8A%9B%E8%A1%A5%E5%81%BF%2B%E9%98%BB%E6%8A%97%E6%A8%A1%E5%BC%8F%E6%93%8D%E4%BD%9C%E9%A1%BA%E5%BA%8F.png)  
图结论：`Capture q_ref` 是阻抗效果可重复的关键步骤。

<a id="tab-lighting"></a>
## 7. Lighting（需要更改ref固件，会附上仓库）

Lighting 是 RGB 灯光控制页，用于设备状态表达与现场提示。

### 包含功能

1. RGB 开关。
2. RGB 模式切换。
3. 颜色选择与下发。
4. 状态查询。

### 核心机制

1. 通过 `#RGBMODE`、`#RGBCOLOR`、`#GETRGB` 与固件交互。
2. UI 预览值和设备回包值需要一致校验。

### 操作步骤

1. 打开 RGB。
2. 选择模式并应用。
3. 选择颜色并应用。
4. 查询状态确认。

### 注意事项

1. 部分模式会覆盖自定义颜色效果。
2. RGB 参数越界会被固件夹紧。

### 排障入口

1. 先查 `#GETRGB` 回包。
2. 再看当前模式是否覆盖颜色。
3. 最后回到 Quick Control 检查连接状态。

 支持自定义颜色
![Lighting 颜色选择](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/RGB%E6%A8%A1%E5%BC%8F%E9%A2%9C%E8%89%B2%E9%80%89%E6%8B%A9.png)  

<a id="tab-console"></a>
## 8. Console

Console 串口监视器，方便查看串口状态，并可以添加快捷指令，一键发送

### 包含功能

1. 手工发送串口命令。
2. 观察实时回包。
3. 快速核验 Mode/Enable/JPos。

### 核心机制

1. Console 走协议原语，不做复杂业务封装。
2. 适合复现单命令问题，不适合长流程自动化。

### 操作步骤

1. 发送 `#GETENABLE`。
2. 发送 `#GETMODE`。
3. 发送 `#GETJPOS`。
4. 根据回包判断下一步动作。

### 注意事项

1. 回包成功不等于业务链成功。
2. 大量高频发送会触发 FIFO 压力。

### 排障入口

1. 先看是否存在 `error ...`。
2. 再看 mode/enable 是否匹配预期。
3. 最后结合 Dashboard Runtime 交叉验证。  
   ![Console 面板](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/console%E9%9D%A2%E6%9D%BF.png)  

<a id="tab-terminal"></a>
## 9. Terminal

Terminal 脚本执行器，可将控制脚本直接导入（只支持python语言），方便测试时急停，保护未来工程师

### 包含功能

1. 脚本编辑与运行。
2. Shell 命令执行与中断。
3. 运行日志聚合。

### 核心机制

1. 脚本运行会处理串口占用策略，避免与主控制冲突。
2. 停止脚本采用“软中断 -> 超时强杀”的双阶段策略。
3. 急停优先级高于脚本执行。

### 操作步骤

1. 执行小脚本验证链路。
2. 观察日志输出。
3. 需要时执行 Stop Script。

### 注意事项

1. 脚本运行时不要并发在 Console 大量发命令。
2. 停止脚本后确认串口状态已恢复。

### 排障入口

1. 先看脚本是否启动成功。
2. 再看中断是否完成双阶段。
3. 最后检查急停链是否执行完成。

看图目标：区分脚本区与 shell 区。  
![Terminal 面板](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/terminal%E9%9D%A2%E6%9D%BF.png)  
图结论：脚本调度与手工命令是两条并行调试路径。

<a id="tab-rviz"></a>
## 10. RViz（环境启动器）

RViz 页不仅是可视化启动器，还是 ROS 环境检测与运行编排中心。

### 包含功能

1. `Auto Configure from URDF`。
2. `Diagnose ROS Env`。
3. `Preflight Check`。
4. `Start/Stop RViz Stack`。
5. Runtime 摘要与错误日志。

### 核心机制

1. 启动前先做 preflight，阻塞问题在启动前暴露。
2. `stack_mode=rviz` 与 `stack_mode=moveit` 行为分离。
3. 运行态监控 bridge/RSP/RViz/MoveIt 进程及尾日志。

### 操作步骤

1. Auto Configure。
2. Diagnose ROS Env。
3. Preflight。
4. Start RViz Stack。

### 注意事项

1. preflight 未通过时强行启动，排障成本更高。
2. MoveIt 模式要明确控制权归属，避免双启动冲突。
3. stack_mode 与 preset 不匹配会产生双窗口或语义异常。

### 排障入口

1. 先看 preflight summary。
2. 再看 runtime tail log。
3. 最后核对 stack mode 与 preset。

### 技术节点卡片（RViz）

1. preflight 的价值是把运行期错误前置到启动前。
2. `stack_mode=rviz` 适合纯可视化；`stack_mode=moveit` 适合规划联调。
3. 语义模型、包可见性、实时关节新鲜度是三大硬前提。

看图目标：识别 RViz 启动与诊断入口。  
![RViz 启动面板](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/rviz%E5%90%AF%E5%8A%A8%E9%9D%A2%E6%9D%BF.png)  
图结论：先诊断、再预检、再启动，成功率最高。

看图目标：确认 RViz 启动后的预期效果。  
![RViz 启动效果](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/RViz%E5%90%AF%E5%8A%A8%E6%95%88%E6%9E%9C.png)  
图结论：可视化正常不代表控制链一定正常，还要看实时关节更新。

看图目标：确认 MoveIt 启动效果与窗口行为。  
![MoveIt 启动效果](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/moveit%E5%90%AF%E5%8A%A8%E6%95%88%E6%9E%9C.png)  
图结论：MoveIt 联调重点是控制权与节点冲突，而不是只看进程启动。

看图目标：定位 RViz 报错日志入口。  
![RViz 报错日志示例](https://gitee.com/gustephen/safety_-first_-studio/raw/master/readme%E5%9B%BE%E7%89%87/rviz%E6%8A%A5%E9%94%99log.png)  
图结论：多数 RViz 问题可通过 preflight + tail log 快速收敛。

## 11. 常见故障总索引（跨 Tab）

| 症状 | 第一检查点 | 第二检查点 | 相关章节 |
|---|---|---|---|
| 连接失败 | 串口端口是否正确 | 是否被脚本占用 | `2, 9, 11` |
| 已连接但无状态刷新 | Sync 是否开启 | 轮询回包是否持续 | `2, 3, 8` |
| Teach 录制为空 | fresh joints 是否存在 | 录制阈值是否过高 | `4, 11, 12` |
| Teach 回放不动作 | 机器人是否 enable | ProgramRunner 是否进入执行态 | `4, 5, 12` |
| Program 播放中断 | step 参数是否合法 | 模式是否被抢占 | `5, 8, 11` |
| Zero-G 无助力 | `CMDMODE` 是否为 5 | `$...` 是否连续发送 | `6, 8, 11` |
| 阻抗不回弹 | 是否已 `Capture q_ref` | `kp` 与限流是否过小 | `6, 11, 12` |
| 阻抗过冲抖动 | `kd` 是否偏低 | 速度噪声是否过大 | `6, 11, 12` |
| RGB 不变化 | 当前模式是否覆盖颜色 | `#GETRGB` 是否符合预期 | `7, 8, 11` |
| RViz 起不来 | preflight 是否阻塞 | ROS source 是否完整 | `10, 11, 12` |
| MoveIt 双窗口 | stack_mode/preset 是否冲突 | 是否重复启动 move_group | `10, 11, 12` |
| 急停后无法恢复 | 安全链是否完整执行 | 串口重连策略是否生效 | `2, 9, 11` |

## 12. 代码溯源（函数级）

| 功能域 | 文件 | 关键函数 |
|---|---|---|
| 全局连接与急停 | `teacher_console/core/app_controller.py` | `connect_serial`, `start_robot`, `disable_robot`, `emergency_stop` |
| Dashboard 刷新 | `teacher_console/ui/main_window.py` | `_refresh_state`, `_append_event_log` |
| Teach 录制 | `teacher_console/core/teach_recorder.py` | `start`, `stop`, `record_sample`, `export_yaml` |
| Teach 回放入口 | `teacher_console/core/app_controller.py` | `play_recorded_points` |
| Program 状态机 | `teacher_console/core/program_runner.py` | `start`, `pause`, `resume`, `_loop` |
| Modes 前置检查 | `teacher_console/core/app_controller.py` | `_ensure_mode5_runtime_ready`, `start_zero_gravity`, `start_impedance` |
| Zero-G/Impedance 主循环 | `teacher_console/core/control_loops.py` | `ZeroGravityLoop._loop`, `ImpedanceLoop._loop` |
| Pinocchio 重力计算 | `teacher_console/core/model_pinocchio.py` | `compute_gravity_torque_nm` |
| 串口协议封装 | `teacher_console/core/robot_protocol.py` | `set_mode`, `get_mode`, `send_currents`, `send_custom` |
| RViz 启动编排 | `teacher_console/core/app_controller.py` | `run_rviz_preflight`, `start_rviz_stack`, `get_rviz_status` |
| RViz UI 协调 | `teacher_console/ui/rviz_widget.py` | `_on_preflight`, `_on_start_stack`, `_handle_start_stack_result` |



