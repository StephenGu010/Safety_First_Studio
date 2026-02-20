# Dummy 串口命令清单（按当前源码实装）

> 事实源：`dummy-ref-core-fw/UserApp/protocols/ascii_protocol.cpp` 与 `Robot/instances/dummy_robot.cpp`  
> 说明：本清单只写“现在代码里已经实现”的命令，不强行对齐历史 PDF

---

## 1. 总规则（先看这个）

1. 命令前缀：
   - `!`：系统/状态控制  
   - `#`：查询与参数设置  
   - `>` `@` `&`：运动流命令  
   - `$`：电流流命令（仅 mode 5 解析）
2. 结束符：建议每条命令以换行结束（`\n`）。
3. 通道差异：
   - USB 通道：命令放行更完整。  
   - UART4 通道：当机器人未使能时，只处理 `!` 命令。
4. 回包规则：
   - 成功通常是 `ok ...` 或业务文案。  
   - 失败一般是 `error ...`。  
   - 流命令 `>` `@` `&` 会先回队列余量，再由解析线程回 `ok`（模式相关）。

---

## 2. CMDMODE 对照表（重点）

| `#CMDMODE` | 名称 | 行为 |
|---|---|---|
| 1 | `SEQ_POINT` | 目标点顺序执行，命令通常要等运动完成后回 `ok` |
| 2 | `INT_POINT` | 目标点可中断，命令可快速切换 |
| 3 | `CONT_TRAJ` | 连续轨迹模式 |
| 4 | `MOTOR_TUNE` | 电机调参模式（当前流命令分支里基本不处理运动/电流） |
| 5 | `COMP_CURRENT` | 柔顺电流模式，解析 `$i1,i2,i3,i4,i5,i6` |

关键理解：

1. `!START` 只负责上使能，不自动切到电流模式。  
2. `$...` 只有在 mode 5 才按电流命令生效。  
3. `$0,0,0,0,0,0` 是“电流清零”，不是“掉使能”，要掉使能请用 `!DISABLE`。

---

## 3. 系统控制命令（`!`）

| 命令 | 示例 | 典型回包 | 风险级别 | 说明 |
|---|---|---|---|---|
| `!START` | `!START` | `Started ok` | 中 | 使能电机 |
| `!STOP` | `!STOP` | `Stopped ok` | 高 | 急停逻辑，清队列、置停 |
| `!DISABLE` | `!DISABLE` | `Disabled ok` | 高 | 关闭使能（更彻底的“放开”） |
| `!HOME` | `!HOME` | `Started ok` | 高 | 回零动作，耗时较长 |
| `!RESET` | `!RESET` | `Started ok` | 中 | 回到 resting 姿态 |
| `!CALIBRATION` | `!CALIBRATION` | `calibration ok` | 高 | 标定流程，谨慎使用 |
| `!LEDON` | `!LEDON` | `ok LED ON` | 低 | 打开灯总开关 |
| `!LEDOFF` | `!LEDOFF` | `ok LED OFF` | 低 | 关闭灯总开关 |
| `!RGBON` | `!RGBON` | `ok RGB ON` | 低 | 开启 RGB 显示 |
| `!RGBOFF` | `!RGBOFF` | `ok RGB OFF` | 低 | 关闭 RGB 显示 |

未知 `!` 命令回包：`error BAD_BANG_CMD`。

---

## 4. 查询与参数命令（`#`）

## 4.1 状态查询

| 命令 | 示例 | 回包格式 | 风险级别 | 说明 |
|---|---|---|---|---|
| `#GETJPOS` | `#GETJPOS` | `ok j1 j2 j3 j4 j5 j6` | 低 | 读取当前关节角（度） |
| `#GETLPOS` | `#GETLPOS` | `ok x y z a b c` | 低 | 读取当前末端位姿 |
| `#GETMODE` | `#GETMODE` | `ok <num> <name>` | 低 | 当前模式编号与名字 |
| `#GETENABLE` | `#GETENABLE` | `ok 0/1` | 低 | 是否使能 |
| `#GETRGB` | `#GETRGB` | `ok LED <0/1> RGB <0/1> MODE <m> COLOR <r> <g> <b>` | 低 | RGB 完整状态 |

## 4.2 模式与灯光设置

| 命令 | 示例 | 典型回包 | 风险级别 | 说明 |
|---|---|---|---|---|
| `#CMDMODE <mode>` | `#CMDMODE 5` | `ok Set command mode to [5]` | 中 | 切换控制模式（1~5） |
| `#RGBMODE <mode>` | `#RGBMODE 5` | `ok RGB mode [5]` | 低 | RGB 预置模式 |
| `#RGBCOLOR <r> <g> <b>` | `#RGBCOLOR 255 120 30` | `ok RGB color [255 120 30]` | 低 | 设置自定义颜色（0~255，越界会夹紧） |

RGB 模式号对应 `RGB::Rgb_style_t`：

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

## 4.3 电机调参/维护

| 命令 | 示例 | 典型回包 | 风险级别 | 说明 |
|---|---|---|---|---|
| `#SET_DCE_KP <node> <kp>` | `#SET_DCE_KP 2 1200` | `ok SET MOTOR [2] DCE_KP [1200]` | 高 | 关节控制参数 |
| `#SET_DCE_KI <node> <ki>` | `#SET_DCE_KI 2 200` | `ok SET MOTOR [2] DCE_KI [200]` | 高 | 关节控制参数 |
| `#SET_DCE_KD <node> <kd>` | `#SET_DCE_KD 2 250` | `ok SET MOTOR [2] DCE_KD [250]` | 高 | 关节控制参数 |
| `#REBOOT <node>` | `#REBOOT 3` | `ok REBOOT MOTOR [3]` | 高 | 重启指定电机 |

`node` 合法范围：`1~6`，超范围会返回 `error ... is wrong`。  
格式错误会返回 `error BAD_..._CMD`。

---

## 5. 运动流命令（`>` `@` `&`）

| 命令 | 示例 | 前置条件 | 回包 | 说明 |
|---|---|---|---|---|
| `>j1,j2,j3,j4,j5,j6[,speed]` | `>0,-30,120,0,0,0,20` | 常用于 mode 1/2/3 | 先回 FIFO 余量，再回 `ok`（模式相关） | 关节空间目标 |
| `&j1,j2,j3,j4,j5,j6[,speed]` | `&0,-30,120,0,0,0,20` | 常用于 mode 1/2/3 | 同上 | 关节流命令（同类解析） |
| `@x,y,z,a,b,c[,speed]` | `@200,0,250,0,90,0,20` | 常用于 mode 1/2/3 | 先回 FIFO 余量，再回 `ok`（模式相关） | 笛卡尔目标 |

补充：

1. 如果 FIFO 满，会回 `error CMD FIFO FULL`。  
2. mode 1/3 更偏“执行到位”；mode 2 更偏“可中断切换”。

---

## 6. 电流流命令（`$`）

| 命令 | 示例 | 前置条件 | 回包 | 说明 |
|---|---|---|---|---|
| `$i1,i2,i3,i4,i5,i6` | `$0,-0.30,-0.40,0,0,0` | 必须 `#CMDMODE 5` 且电机已 `!START` | 成功 `ok`，格式错 `error BAD_CURRENT_CMD` | 6 轴电流设定，单位 A |

关键细节：

1. 固件对每轴电流做限幅（当前实现 ±1.5A）。  
2. 超过 200ms 没收到新 `$...`，看门狗会自动清零电流。  
3. 在非 mode 5 发 `$...`，会“看起来没效果”或被其他环节覆盖。

---

## 7. 推荐操作顺序（安全）

## 7.1 正常控制

1. `!START`  
2. `#CMDMODE 2`（点位）或 `#CMDMODE 5`（电流）  
3. 发对应命令（`>` / `@` / `&` / `$`）

## 7.2 急停/退出

建议统一链路：

1. `!STOP`  
2. `$0,0,0,0,0,0`  
3. `!DISABLE`

---

## 8. 常见问答（你现场最常遇到）

## Q1：为什么 `!START` 后还是很硬，掰不动？

A：`!START` 只是上使能，不等于柔顺。若当前在 mode 1/2/3，位置控制还在工作，会“顶住”你。

## Q2：为什么发 `$0,0,0,0,0,0` 还没完全松开？

A：`$0...` 只是电流命令清零，不是断使能；真正脱开需 `!DISABLE`。

## Q3：我发了 `$...` 没响应？

A：先检查三件事：  
1. 是否 `#CMDMODE 5`  
2. 是否 `!START`  
3. 命令格式是否 6 个浮点数

---

## 9. 最小联调脚本（手工版）

```text
!START
#CMDMODE 5
$0,-0.30,-0.40,0,0,0
#GETMODE
#GETENABLE
!LEDON
!RGBON
#RGBCOLOR 255 80 30
#GETRGB
!STOP
$0,0,0,0,0,0
!DISABLE
```

---

## 10. Host Emergency + Script Interruption (new)

When using Safety First Studio `Terminal` tab, emergency-stop behavior is:

1. Interrupt running script process (SIGINT, then force-kill fallback).
2. Send emergency chain to robot:
   - `!STOP`
   - `$0,0,0,0,0,0`
   - `!DISABLE`
3. If host serial is currently disconnected, app attempts temporary short-connect on configured serial port and sends the same chain.

This ensures script lockup or missing `!DISABLE` can still be recovered from the GUI emergency button.

---

## 11. 关于 `ok 2 INT_POINT` / `ok 0` 的来源（上位机常见疑问）

这两类回包通常不是你手工在 Console 里发送的“业务动作”，而是上位机同步轮询产生的状态回包：

1. `ok 2 INT_POINT`：
   - 来自 `#GETMODE` 轮询。
   - 含义：当前模式是 2（`INT_POINT`）。
2. `ok 0` / `ok 1`：
   - 来自 `#GETENABLE` 轮询。
   - 含义：当前使能状态（0=未使能，1=已使能）。

补充：

1. `!START` 只负责使能，不会自动回到起始点位。
2. 如果要“回起始姿态后再开始”，需要你显式先发回位动作（例如 Program 第一帧）。
