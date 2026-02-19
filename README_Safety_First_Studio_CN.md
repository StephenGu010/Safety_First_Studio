# Safety First Studio 迁移与改名操作手册（中文）

本文档对应目录：

`release/Safety_First`

目标：

1. 项目目录名使用 `Safety_First`。
2. 软件显示名统一为 `Safety First Studio`。
3. 在 Ubuntu 22.04 `/home/liyq/Desktop/Safety_First` 运行。
4. 支持 Terminal 调试、RViz 手动配置、全量日志排障。

---

## 1. 本次改名范围

已改：

- 窗口标题：`Safety First Studio`
- 启动描述：`Safety First Studio (PySide6)`
- 文档品牌名统一

保持不变：

- Python 包名：`teacher_console`
- 启动方式：`python -m teacher_console.main`

---

## 2. Windows 打包与位置

发布包文件名：

`Safety_First_Studio_for_Ubuntu22.04.zip`

Windows 查找路径：

`f:\dummy\1.Dummy V2任同学整理(2)\1.Dummy V2任同学整理\2.Firmware\dummy-ref-core-fw\.codex_tmp\dummyurdf2_stage\release\`

即：

`...\release\Safety_First_Studio_for_Ubuntu22.04.zip`

---

## 3. Ubuntu 迁移步骤（/home/liyq/Desktop）

```bash
cd /home/liyq/Desktop
unzip -o Safety_First_Studio_for_Ubuntu22.04.zip
```

解压后目录应为：

`/home/liyq/Desktop/Safety_First`

---

## 4. 桌面启动器

```bash
cp /home/liyq/Desktop/Safety_First/Safety_First_Studio.desktop /home/liyq/Desktop/
chmod +x /home/liyq/Desktop/Safety_First_Studio.desktop
```

首次双击若提示不信任：

1. 右键 `Safety_First_Studio.desktop`
2. 选择“允许启动”
3. 再双击运行

---

## 5. Conda(py310) + ROS2 + RViz 环境确认

```bash
source ~/miniconda3/etc/profile.d/conda.sh
conda activate py310
source /opt/ros/humble/setup.bash
```

核验命令：

```bash
python -V
which python
which ros2
which rviz2
ros2 --version
python -c "import rclpy; print('rclpy ok')"
python -m teacher_console.core.ros2_joint_state_bridge --help
```

---

## 6. RViz 手动配置与存档（新版流程）

在软件 `RViz` 页签：

1. 填写 `ROS setup`、`Workspace setup`（可空）
2. 填写 `RSP command`、`RViz command`
3. 必须填写 `RViz config path`（`.rviz`）
4. 可选填写 `Joint names`（逗号分隔）
5. 点击 `Preflight Check`
6. 处理所有 FAIL 后再 `Start RViz Stack`
7. 配置稳定后 `Save Profile As...`
8. 下次用 `Load Profile...` 直接加载

---

## 7. 你截图中的 `Frame [map] does not exist` 处理

原因：`.rviz` 里固定坐标系常设为 `map`，但你的机器人TF通常从 `base_link` 开始。

处理：

1. 打开 RViz 窗口
2. `Global Options -> Fixed Frame`
3. 改为 `base_link`
4. 保存 `.rviz`
5. 回到上位机重新加载该 `.rviz`

---

## 8. 日志位置与排障

新版日志是“UI + 文件双写”。

- UI：Terminal / RViz / Dashboard Event Log
- 文件：`release/Safety_First/logs/`

日志文件名形如：

`safety_first_studio_YYYYmmdd_HHMMSS.log`

如果要发给我排查：

1. 打包 `logs/` 目录
2. 附上你使用的 `.rviz` 文件
3. 附上 URDF 路径和串口名

---

## 9. rclpy 失败时的两条路线

路线 A（推荐，稳定）：系统 Python 启动

```bash
conda deactivate
source /opt/ros/humble/setup.bash
cd /home/liyq/Desktop/Safety_First
python3 -m teacher_console.main --config config/robot_profile.yaml
```

路线 B（保留 conda）：

- 主程序继续 conda
- 但 `ROS setup/workspace setup` 必须切到 ROS 可用环境
- 确保 preflight 中 `rclpy import` 通过

---

## 10. 你还需要给我的信息

1. Ubuntu 上 conda 初始化路径是 `~/miniconda3` 还是 `~/anaconda3`
2. 串口名：`/dev/ttyACM0` 或 `/dev/ttyUSB0`
3. 最终 URDF 路径
4. 最终 `.rviz` 路径
5. 是否需要桌面图标（png/svg）
6. 若不是 ROS2 Humble，请给发行版和 setup 路径

---

## 11. 新增文档入口（本次更新）

1. RViz 使用与排障（中文）：`README_rviz_integration.md`
2. Gitee 上传手册（中文）：`README_Gitee_Upload_CN.md`

本版 RViz 支持两种模式：

1. `AUTO`：导入 URDF 后点击 `Auto Configure from URDF` 一键生成可运行配置。
2. `CUSTOM`：手工编辑参数，点击 `Save Config` 保存。

