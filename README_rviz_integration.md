# Safety First Studio：RViz 集成手册（中文）

本文档适用于 `release/Safety_First`，目标是让你在上位机里稳定使用 RViz，支持两种模式：

1. 自动配置模式（推荐）：只要先导入 URDF，然后一键自动生成可运行配置。
2. 自定义模式：你手工填写所有 RViz 参数。

---

## 1. 运行链路说明

点击 `Start RViz Stack` 后，上位机会依次启动三类进程：

1. `ros2_joint_state_bridge`：把上位机关节角发布到 `/joint_states`
2. `robot_state_publisher`
3. `rviz2`（外部窗口）

---

## 2. 前置环境

Ubuntu 22.04 + ROS2 Humble，建议先执行：

```bash
source /opt/ros/humble/setup.bash
which ros2
which rviz2
which robot_state_publisher
python3 -c "import rclpy; print('rclpy ok')"
```

如果 `rclpy` 失败：

1. 优先使用系统 Python 启动应用；或
2. 在 RViz 页签的 `ROS setup / workspace setup` 切换到可用 ROS 环境。

---

## 3. 上位机 RViz 页签字段说明

- `ROS setup`：例如 `source /opt/ros/humble/setup.bash`
- `Workspace setup`：可空，若你有自定义工作区可填 `source ~/xxx_ws/install/setup.bash`
- `RSP command`：`robot_state_publisher` 启动命令模板
- `RViz command`：`rviz2` 启动命令模板
- `RViz config path`：`.rviz` 配置文件路径
- `URDF`：显示当前上位机加载的 URDF 绝对路径
- `Joint names`：6个关节名，逗号分隔

---

## 4. 自动配置模式（导入 URDF 一键）

### 步骤

1. 在顶部工具栏点击 `Select URDF`，确认模型加载成功。
2. 切换到 `RViz` 页签。
3. 点击 `Auto Configure from URDF`。
4. 上位机会自动完成：
   - 解析 URDF 前6个 revolute/continuous 关节名
   - 生成 `rviz_profiles/auto_generated.rviz`
   - 固定帧设为 `base_link`
   - 写入默认 `RSP command / RViz command`
   - 备份旧配置为 `rviz_profiles/backup_before_auto_时间戳.yaml`
   - 自动执行 Preflight
5. 点击 `Start RViz Stack`。

### 结果判断

- `Config Mode` 应显示 `AUTO`
- `Bridge/RSP/RViz` 状态应为 `ON`
- 日志无红色错误摘要

---

## 5. 自定义模式

### 步骤

1. 手工编辑任意字段，模式会自动变成 `CUSTOM`
2. 点击 `Save Config` 保存
3. 点击 `Preflight Check`
4. 修复 FAIL 项后再 `Start RViz Stack`

可用 `Save Profile As...` / `Load Profile...` 做配置归档。

---

## 6. 常见错误与处理

### 1) `Frame [map] does not exist`

原因：`.rviz` 固定帧是 `map`，但你的 TF 根通常是 `base_link`。

处理：

1. 在 RViz 窗口打开 `Global Options`
2. 把 `Fixed Frame` 改成 `base_link`
3. 保存 `.rviz`
4. 回上位机重新加载

### 2) `RobotModel display missing`

处理：在 RViz 里 `Add -> RobotModel`，保存 `.rviz`。

### 3) `rclpy import failed`

处理：切换到 ROS 可用 Python 环境，或改用系统 Python 运行应用。

### 4) `robot_description empty` / `robot_state_publisher` 启动失败

处理：检查 `RSP command` 中 `{urdf_path}` 展开后的文件是否真实存在。

---

## 7. 日志与排障资料

- UI 日志：RViz 页签日志 + Dashboard Event Log
- 文件日志目录：`release/Safety_First/logs/`

建议排障时提供：

1. `logs/` 最新日志
2. 使用的 URDF 文件
3. 使用的 `.rviz` 文件
4. `ROS setup/workspace setup` 实际内容
