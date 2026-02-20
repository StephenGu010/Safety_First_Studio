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

## 6. RViz 推荐流程（自动 + 诊断 + 会话修复）

在软件 `RViz` 页签，建议按这个顺序：

1. 顶部先 `Select URDF`
2. 点击 `Auto Configure from URDF`
3. 点击 `Diagnose ROS Env`
4. 若诊断失败，点击 `Apply Suggestions (Session)`（仅会话生效，不写配置）
5. 点击 `Preflight Check`
6. 若仅剩 Warning（非阻断）可继续 `Start RViz Stack`
7. 若要持久化当前设置，再点击 `Save Config`
8. 配置稳定后 `Save Profile As...`，下次可 `Load Profile...`

说明：

1. 当前策略是 `critical_only`，只阻断关键错误。
2. `Frame map` / `.rviz` 缺 `RobotModel` 默认只告警，不阻断启动。
3. 诊断报告会写入 `logs/rviz_diagnose_*.json`。
4. Preflight 已增加 `rsp.launch_probe` 真启动探针，避免“预检通过但 RSP 启动即崩”。
5. URDF `package://` 资源在 ROS2 不可解析时，会自动回退为会话临时 `file://` URDF 用于 RViz 显示。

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
- 诊断报告：`release/Safety_First/logs/rviz_diagnose_*.json`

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

---

## 12. 启动窗口与模块完整性检查（本次修订）

1. 启动窗口默认是 `maximized`（最大化），保留右上角关闭/最大化按钮。
2. 如需无边框全屏，再手动点击应用内 `Fullscreen` 按钮。
3. 遇到 `ModuleNotFoundError: teacher_console.core.rviz_profile_builder` 时，先执行：

```bash
python -c "import teacher_console.core.rviz_profile_builder as m; print(m.__file__)"
```

如果命令失败，说明部署目录缺失该文件，请重新同步 `teacher_console/core/rviz_profile_builder.py`。

---

## 13. Program 页新交互（本次修订）

1. 播放起点规则：
   - 停止状态：从“当前选中/高亮行”开始播放。
   - 暂停状态：点击 `Play` 是继续播放，不会重启。
2. 执行高亮：
   - Program 执行到哪一行，表格就高亮到哪一行。
   - `Stop` 后会自动把高亮复位到第 1 行。
3. 关键帧拖拽重排：
   - 直接在 Program 表里拖拽整行即可调整顺序。
   - 调整后会按新顺序播放。
4. Console 日志滚动：
   - `Clear Log` 旁新增 `Stop`，只停止自动滚动，不丢日志。
   - 再次点击（显示 `Resume`）可恢复自动滚动。

