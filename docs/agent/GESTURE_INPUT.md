# 手势输入层（摄像头 → 动作）

> 对应需求：《开发（1）》「接下来的开发思路」P0 / P1 / P2 与文末的手势映射表。
> 代码位置：`drumbeat-m0/drumbeat/gesture/`；参数：`drumbeat-m0/drumbeat/data/gesture_params.json`。

## 一、一句话

摄像头 + MediaPipe 手部 21 点 → 手掌位移 / 握拳状态 → 动作语义 → **注入到现有 `InputFrame`**。
判定层、战斗层、运动层一行没改：手势只是另一个「按键来源」。

## 二、分层与数据流

```text
摄像头线程 (tracker.py)               游戏线程 (service.py → app.py)
┌────────────────────────┐            ┌──────────────────────────────────────┐
│ cv2.VideoCapture       │            │ frame = inputs.poll(t)               │
│ MediaPipe HandLandmarker│  PoseSample│ fired = pose.poll_into(frame, t, kbd)│
│  → 手掌中心 / 握拳判别  │ ─────────→ │   ├ PoseMapper.feed(sample) → 事件    │
│  (30fps, 独立线程)      │  queue     │   ├ 事件 → Press(action, 音频时间)    │
└────────────────────────┘            │   └ held 与键盘并集 → frame.held      │
        │                             └──────────────────────────────────────┘
        └→ 标定预览窗（cv2，独立窗口）              ↓
                                             Game._handle_input / _step
```

| 文件 | 职责 | 依赖 |
| --- | --- | --- |
| `gesture/params.py` | 默认参数 + JSON 覆盖 | 无（只读 config 的 data 目录） |
| `gesture/mapping.py` | **纯逻辑**：样本 → `held` / `GestureEvent` | 无（无摄像头、无 pygame，可单测） |
| `gesture/tracker.py` | 摄像头线程 + 手部关键点 | cv2 / mediapipe |
| `gesture/preview.py` | 标定预览窗的绘制（纯画图，返回一帧 BGR） | cv2 |
| `gesture/service.py` | 队列消费、注入 `InputFrame`、jsonl 记录、主线程刷预览窗 | pygame 仅在注入时经 `inputs.Press` |

> **cv2 的 GUI 调用必须在主线程**：在后台线程调 `cv2.imshow` 会卡住 HighGUI 的消息泵，
> 线程直接停摆、取样归零（实测踩过）。所以 tracker 只把最新一帧交给 `service`，
> 由游戏主循环每帧调 `PoseService.preview_tick()`（节流到 25fps）去 imshow。

## 三、映射规则

| 手势 | 输出 | 类型 |
| --- | --- | --- |
| 右手向右移（dx ≥ `walk_offset_px`） | `held["right"]` | 持续 |
| 左手向左移（dx ≤ -`walk_offset_px`） | `held["left"]` | 持续 |
| 手回中（|dx| < `walk_rearm_px`） | 松开 | 迟滞 |
| 双手上扬（两只手 dy ≥ `jump_up_px`） | `Press("jump")` + `held["jump"]` | 边沿 + 持续（可变跳跃高度） |
| 向下压（`max(-dy)` ≥ `crouch_down_px`，任一只手即可） | `held["down"]` | 持续（或 toggle 模式），过线需保持 `crouch_confirm_ms` |
| 单手握拳 | `Press("attack")` | 边沿（握拳那一刻的时间戳） |
| 双手握拳 | `Press("finisher")` | 边沿 |

「dx / dy」都指**手掌中心相对静息原点**的偏移，单位统一到 480p 像素（`scale = 480 / frame_h`），所以换分辨率不用改阈值。dy 向上为正。

### 三个不能想当然的地方

1. **单拳必须等 110ms 确认窗**。先握的那只手若立刻出招，第二只拳再握时攻击已经飞了，满堂彩永远触发不了——《开发（1）》里「手势侧触发 4 次、游戏侧 finisher_count=0」有一半是这个原因，另一半见下一条。
2. **满堂彩在游戏侧还要过鼓劲判定**。`combat.release_finisher` 在鼓劲未满时直接 `rejected`，什么都不发生。现在这一路会往状态条打「鼓劲未满 — 满堂彩要等鼓劲槽亮满」，不再静默失败。
3. **手势按下的时间戳是「玩家动作发生的那一刻」，不是「我们看到的那一帧」**。`poll_into` 用 `t_audio - (now_perf - event_perf)` 把 perf_counter 换算回音频时钟，因此摄像头 100ms 的链路延迟不会平移判定结果（只影响你看到的画面滞后）。

## 四、三条硬契约（改动前必读）

1. **判定数学不许动**。手势层只产出 `Press(action, audio_time)`，`judgement.py` 的 ±40 / ±200ms 窗口、`user_offset_ms`、锚点逻辑全部原样。禁止在 gesture 层里「预判」拍点或修正偏移。
2. **`held` 的基准必须是键鼠的纯净状态**（`InputManager._kbd`）。手势与键盘做并集后写回 `frame.held`，若把并集结果当成下一帧的基准，手势一松手就会「永远按着」。
3. **原点漂移分 X / Y 两套**。X 用「横向静止 + 回中区」判据（`pose_origin_tau_s`，走位中冻结，否则走着走着自己就停了）；Y 改用「近 8 秒手高的中位数」当静息基线。旧的 |dy| 固定窗口会锁死：首帧取低了（实测 dy 卡在 +160），手永远够不到窗口，下蹲要多压 200px。中位数对短时下压不敏感，也不会锁死。
4. **原点没收敛就不判上下手势**。基线还没追上当前手位（差 > `origin_settle_px`）时 `jump`/`crouch` 一律不产出，预览窗显示 `SETTLING`。否则原点偏低会让手看着像「一直举着」，游戏里疯狂误跳，而误跳又会反过来阻止原点修正（死锁）。

## 五、参数（`data/gesture_params.json`）

| 参数 | 默认 | 含义 / 怎么调 |
| --- | --- | --- |
| `walk_offset_px` | 70 | 起走阈值。手微动就误走 → 调大；要走很久才动 → 调小 |
| `walk_rearm_px` | 40 | 回中停止阈值。停得不利索 → 调大（但必须 < offset） |
| `walk_fast_px` | 140 | P2 偏移分档：超过即触发一次快走档（`fast_action`，默认抢步） |
| `jump_up_px` | 55 | 双手上扬起跳幅度 |
| `crouch_down_px` | 55 | 下压蹲幅度（取最靠下的那只手）。老是误蹲 → 调大；蹲不出来 → 调小 |
| `crouch_release_px` | 30 | 站起阈值（迟滞，防止贴着阈值抖） |
| `crouch_confirm_ms` | 60 | 起蹲确认窗，滤掉瞬时下掉 |
| `crouch_hands` | either | `either`=任一只手 / `both`=两手同时（文档原语义） |
| `origin_window_s` | 8 | Y 静息基线的取样窗口（中位数） |
| `origin_baseline_tau_s` | 1.2 | 原点 Y 追上基线的快慢 |
| `origin_settle_px` | 90 | 基线与当前手位差超过此值视为「还没收敛」，此时上下手势一律不判 |
| `origin_still_speed_px_s` | 90 | 横向静止判据，X 原点只在这时跟随 |
| `hand_detection_conf` | 0.35 | 手部检测置信度；手经常 `hands=0` 就继续调低到 0.25 |
| `crouch_mode` | `hold` | `hold`＝一直压着才蹲；`toggle`＝压一下蹲、再压一下起（嫌举着累就换这个） |
| `pose_origin_tau_s` | 6.0 | 原点漂移快慢。回中后仍偏 → 调小；走路被吃掉 → 调大 |
| `smooth_alpha` | 0.55 | 手掌中心 EMA，压手抖 |
| `fist_confirm_ms` | 110 | 单拳确认窗；双拳难触发 → 调大 |
| `attack_autorepeat_ms` | 320 | 握拳不放的连击间隔；0 关掉 |
| `charge_hold_ms` | 500 | P2：双手上扬保持多久算蓄力技 |
| `hand_lost_ms` | 300 | 单帧漏检容忍，防止手一抖就断走位 |
| `strict_direction` | true | true＝严格按文档（右手只向右、左手只向左） |
| `preview` / `preview_scale` | true / 0.55 | 标定预览窗 |
| `log_jsonl` | true | 写 `logs/gesture-*.jsonl` |
| `beat_hint` | true | 跟拍引导（仅手势模式绘制，F4 可关） |

## 六、P0 / P1 / P2 落地对照

| 优先级 | 条目 | 落地 |
| --- | --- | --- |
| P0 | 走位手感校准（70 / 40） | ✅ 参数化 + 预览窗画出两条阈值线，可直接看 |
| P0 | 跳 / 蹲幅度校准（55 / 45） | ✅ 参数化；蹲新增 `toggle` 模式解决「一直压着累」 |
| P0 | finisher 消费核查 | ✅ 双拳确认窗 + 游戏侧 `rejected` 明确回话（状态条提示） |
| P0 | 原点漂移观察 | ✅ `pose_origin_tau_s` + F6 手动归中 |
| P1 | dy/dx 轨迹回看工具 | ✅ `tools/gesture_trace.py`（三张子图 + 阈值线 + 触发点标注） |
| P1 | 手出画提示 | ✅ 预览窗红框 + 游戏下沿状态条提醒 |
| P1 | 跟拍引导（下一拍闪烁） | ✅ `hud.Renderer.draw_beat_hint`，提前 120ms 起亮金，仅手势模式 |
| P2 | 偏移量分档 | ✅ 大偏移 → 快走档（默认映射到抢步）；上扬幅度分档待定（游戏侧无二级跳高） |
| P2 | 按住蓄力 | ✅ 双手上扬保持 `charge_hold_ms` → 蓄力技（默认抢步） |
| P2 | 双手差值 | ⏳ 已在 `debug["asym"]` 里算好并记录，游戏侧还没有对应的动作语义 |

## 七、验收

```bash
cd drumbeat-m0
python tools/gesture_test.py        # 映射语义（不需要摄像头）  → GESTURE: PASS
python tools/pose_bridge_test.py    # 注入链路 + 判定时间戳      → POSE BRIDGE: PASS
python tools/smoke_test.py          # 原有全链路                 → SMOKE: PASS
python run.py --pose                # 实机：看预览窗 + F1 面板里的手势行
python tools/gesture_trace.py       # 跑完一局后回看 dx/dy 曲线
```

## 八、已知限制

- **启动约 6–8 秒**：摄像头打开（DirectShow 首次格式协商）+ HandLandmarker 建图各占一半。启动期间 `start()` 已返回、键盘照常可玩，只是手势样本还没到；预览窗出现即代表就绪。
- **镜头格式**：不设 `MJPG` 时多数摄像头按 YUY2 出 640×480，帧率被压到 1–2fps（实测）。tracker 已固定 `CAP_PROP_FOURCC = MJPG` + 30fps，稳定在 25–30fps、推理 27ms 左右。
- mediapipe 1.x 只有 tasks API，模型文件固定读 `drumbeat-m0/models/hand_landmarker.task`；缺失时会尝试下载，**离线环境请随包附带**（7.8MB）。模型用 `model_asset_buffer` 读入——工程放在中文路径下时 C++ 侧打不开中文路径（errno=-1）。
- 映射按样本时间戳计算，掉帧不会改变阈值语义，但会让确认窗分辨率变粗（30fps 下 110ms 窗 ≈ 3 帧）。
- 打包 exe：`models/hand_landmarker.task` 需要加进 `踏鼓M0.spec` 的 datas，否则打包后手势模式不可用。
