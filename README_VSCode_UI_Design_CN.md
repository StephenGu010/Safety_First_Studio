# Safety First Studio：Windows 端 VSCode + Qt Designer 工作流

适用目录：`release/Safety_First`

## 1. 当前策略
1. RViz 页签已切到 `.ui` 真源模式。
2. 你在 Designer 改的是：`teacher_console/ui/forms/rviz_widget.ui`。
3. 运行实际用的是生成文件：`teacher_console/ui/gen/ui_rviz_widget.py`。
4. `rviz_widget.py` 只保留业务逻辑，不手写布局。

## 2. 最重要的注意项
1. 不要编辑 `rviz_widget.ui.autosave`，它不是发布输入源。
2. 每次改完 `.ui` 必须重新 codegen。
3. 不要手改 `ui/gen/ui_rviz_widget.py`（下次生成会覆盖）。

## 3. 标准步骤（Windows）
1. 在 VSCode 打开 `release/Safety_First`。
2. 选择 Python 解释器：`g:\python311\python.exe`。
3. 运行任务：`UI: Open Qt Designer`。
4. 在 Designer 编辑 `teacher_console/ui/forms/rviz_widget.ui`。
5. 运行任务：`UI: Codegen All`。
6. 运行任务：`UI: Check UI Contract`。
7. 运行任务：`UI: Preview RViz (Generated)`。
8. 通过后复制变更到 Ubuntu 验证整机。

## 4. 这次关于 command 窗口大小的说明
1. 之前不能随意拖，是因为控件被设置了固定高度（Fixed + maxHeight）。
2. 现在已改成可调策略：
   - `RSP command` 默认最小高度 96
   - `RViz command` 默认最小高度 80
3. 运行时高度还可通过配置微调：
   - `rviz.ui_rsp_cmd_height`
   - `rviz.ui_rviz_cmd_height`

## 5. Ubuntu 回归验证
1. 启动：
```bash
python -m teacher_console.main --config config/robot_profile.yaml
```
2. 进入 RViz 页签，顺序执行：
   - `Auto Configure from URDF`
   - `Diagnose ROS Env`
   - `Preflight Check`
   - `Start RViz Stack`
3. 若失败，直接把 `logs/rviz_diagnose_*.json` 和 `logs/*.log` 给我。

