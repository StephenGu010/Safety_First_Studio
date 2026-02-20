# Safety First Studio RViz 集成手册（中文）

适用目录：`release/Safety_First`

## 1. 先说你这次报错的本质
你看到的是：

- `No tf data. Actual error: Frame [base_link] does not exist`
- `Blocking Error (rsp): process 'rsp' exited with code ...`

这两个是同一根因：

1. `robot_state_publisher`（RSP）进程启动失败或快速退出。
2. RSP 没有发布 TF，`base_link` 就不会出现在 TF 树里。
3. RViz 的 Fixed Frame 设成 `base_link` 时就会报不存在。

所以要先解决 RSP 启动链路，再看 RViz 画面。

## 2. 本版 RViz 运行链路（已改造）
启动 `Start RViz Stack` 后，上位机会按顺序启动：

1. `ros2_joint_state_bridge`（发布 `/joint_states`）
2. `robot_state_publisher`
3. `rviz2`

新增关键点：

1. Preflight 现在包含 `rsp.launch_probe` 真启动探针，不再只做模板检查。
2. RSP 默认走 `params_file` 模式，不再依赖超长命令行拼接 URDF 文本。
3. URDF 资源走双模式：
   - 优先 ROS2 包解析 `package://...`
   - 失败自动回退生成会话临时 URDF（`file://...`）

## 3. 一键自动模式（推荐）
1. 顶部点击 `Select URDF`。
2. 进入 `RViz` 页签，点击 `Auto Configure from URDF`。
3. 点击 `Diagnose ROS Env`。
4. 若有环境问题，点 `Apply Suggestions (Session)`（仅本次会话，不落盘）。
5. 点击 `Preflight Check`。
6. 确认 `rsp.launch_probe`、`urdf.resource_resolve` 通过后，再点 `Start RViz Stack`。

## 4. 自定义模式
你也可以手工填写：

1. `ROS setup`
2. `Workspace setup`
3. `RSP command`（仅 template 模式需要）
4. `RViz command`
5. `RViz config path`
6. `Joint names`

建议流程：

1. 手工改参数
2. `Preflight Check`
3. `Start RViz Stack`
4. 稳定后点 `Save Config` 或 `Save Profile As...`

## 5. `Frame [base_link] does not exist` 手把手排查
1. 先看 RViz 页签中间 `Blocking / Warning Summary`：
   - 如果有 `Blocking Error (rsp)`，先修 RSP，不要先改 Fixed Frame。
2. 点 `Preflight Check`，重点看：
   - `env.ros2`
   - `env.rviz2`
   - `env.rsp_pkg`
   - `env.rclpy`
   - `urdf.resource_resolve`
   - `rsp.launch_probe`
3. 如果 `rsp.launch_probe` 失败：
   - 看 summary 里的 `cmd` 和 `hint`
   - 复制该命令在终端复现
4. 如果只剩 RViz 警告：
   - 打开 RViz，`Global Options -> Fixed Frame` 设为 `base_link`
   - 确保 Display 里有 `RobotModel`
   - 保存 `.rviz` 后重试

## 6. conda + 系统 ROS 混合环境建议
推荐策略（本版默认）：

1. 主程序可以在 conda（如 `teacher310`）运行。
2. RViz 子进程使用系统 ROS 环境。
3. bridge 优先使用 `/usr/bin/python3`（在 ROS setup 下验证 `import rclpy`）。

如果 `rclpy import` 失败：

1. 先点 `Diagnose ROS Env`
2. 再点 `Apply Suggestions (Session)`
3. 再跑 `Preflight Check`

## 7. URDF 导入后还需要确认什么
要让实机和虚拟机动作一致，至少确认：

1. `model.joint_map`（关节索引映射）
2. `model.joint_sign`（正负方向）
3. `model.joint_offset_deg`（零位偏置）
4. `rviz.joint_names` 与 URDF 关节名逐字一致
5. 已连接串口并开启同步（`Start Sync`）
6. RViz Fixed Frame 使用 `base_link`

## 8. 常见故障对照表
1. `robot_state_publisher ... exited`
   - 原因：RSP 命令或 URDF 参数异常
   - 处理：看 `rsp.launch_probe` 的 `cmd/hint`，先在终端单独跑通
   - 是否阻断：是

2. `rclpy import failed`
   - 原因：解释器与 ROS Python 绑定不一致
   - 处理：`Diagnose` -> `Apply Suggestions (Session)` -> `Preflight`
   - 是否阻断：是

3. `Frame [map] does not exist`
   - 原因：`.rviz` 固定帧与 TF 树不一致
   - 处理：改为 `base_link` 并保存 `.rviz`
   - 是否阻断：否（警告）

4. `joint name mismatch`
   - 原因：UI 关节名与 URDF 不一致
   - 处理：使用自动配置或手工改成完全一致
   - 是否阻断：是

5. `URDF package resource resolve` 失败
   - 原因：`package://` 资源无法通过 ROS2 包解析且本地也找不到
   - 处理：检查包路径、mesh 文件存在性，必要时修正 URDF 引用
   - 是否阻断：是

## 9. 日志与诊断文件
1. UI 日志：
   - RViz 页签 `RViz Log`
   - 中间 `Blocking / Warning Summary`
2. 文件日志：
   - `release/Safety_First/logs/`
3. 诊断报告：
   - `logs/rviz_diagnose_YYYYmmdd_HHMMSS.json`

建议排查时一并提供：

1. `logs/*.log`
2. `logs/rviz_diagnose_*.json`
3. 当前 `config/robot_profile.yaml`
4. 你使用的 `.rviz` 文件

## 10. 终端快速自检命令
```bash
source /opt/ros/humble/setup.bash
which ros2
which rviz2
ros2 pkg executables robot_state_publisher
/usr/bin/python3 -c "import rclpy; print('rclpy ok')"
```
