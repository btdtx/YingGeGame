# 项目速览

《踏鼓 / Project Drumbeat》——潮汕英歌舞主题、跟随锣鼓鼓点出招的 2D 横版像素动作闯关游戏。引擎：Python 3.10+ + pygame 自研 2D 框架；平台：Windows 桌面（PyInstaller 单文件 exe），无 Unity / Unreal / Godot。

# 先读这些

1. `docs/agent/PROJECT_OVERVIEW.md` — 项目画像、技术栈、运行方式
2. `docs/agent/ARCHITECTURE.md` — 分层架构、模块依赖、核心数据流
3. `docs/agent/ENTRYPOINTS.md` — 启动流程、主循环、生命周期
4. `docs/agent/SYSTEMS.md` — 各系统索引与扩展点
5. `docs/agent/UNKNOWNS.md` — 未确认点、风险清单
6. `docs/agent/ASSET_PIPELINE.md` — 资源、配置表、构建打包（涉及素材或发布时必读）
7. `docs/agent/GLOSSARY.md` — 术语、类名、缩写（遇到不熟悉的词先查这里）
8. `docs/agent/GESTURE_INPUT.md` — 手势（摄像头）输入层的分层、映射表、三条硬契约与调参流程（改手势/判定桥接前必读）

# 工作约定

- 改代码前先说明影响哪些系统（引用 `SYSTEMS.md` 的系统名与入口）。
- 不确定的先查 `UNKNOWNS.md`，不要猜；查不到就记录为新的未知项。
- 大资源 / 二进制文件只记录路径与引用关系，不读取内容。
- 不执行未知脚本；不运行构建、安装依赖或打包，除非任务明确要求。
- 改完更新对应 `docs/agent/` 文档，并至少跑一次 `python tools/smoke_test.py` 确认 `SMOKE: PASS`。

# 高风险区

1. **判定核心不可乱动**：`drumbeat-m0/drumbeat/judgement.py` 与 ADR-001 的四条约定（按键帧锚点、极板上限 150 BPM、板式仅在小节边界分层离散切换、判定点固定第 1/3 拍）。改动必须全组同意，并在提示词中写明“不得改动判定数学”。
2. **攻击动画是「数据驱动的帧区间」，不是写死的贴图**：`assets.py` 注册 `atk_00..59` 一套 60 帧原生左向素材，`frame_data.json` 每招的 `anim` 给出 `startup / active / recovery` 三段的源帧区间（0 基闭区间）。`hud.Renderer._attack_frame()` 按"当前阶段 + 段内进度"取帧，因此**改动画只能改 `anim` 里的区间**，不要在 `hud.py` 里写 `if attack_id == ...` 的分支。三条必须守住的契约（`tools/attack_anim_test.py` 会验）：
   - `anim.startup[1] == anim.active[0]`：命中帧正好落在判定开始那一刻，画面与判定不许错位；
   - 帧号全程单调不减、单帧跳幅 ≤ 2：不许倒放、不许姿态瞬移；
   - 三段区间必须相接（后一段从上一段结束处接着走），否则连招接缝会跳。
3. **抖动只许在表现层**：`feel_params.json` 的 `anim.atk_rate_jitter` / `hitstop_jitter_ms` 只改动画播放速率与顿帧时长。`startup_f / active_f / recovery_f`、`judgement` 的窗口、`cancel` 比例都不能参与随机——「跟拍出槌必中」是核心契约，随机化它等于随机惩罚玩家。`hitstop` 之所以安全：`_step` 在顿帧期间整帧 return、`elapsed` 不前进，判定走音频时间戳。
4. **表现层其余状态映射仍在 `hud.py`**：敌人 `stun` 用 `block`、站立/跑动用 `idle_*`/`run_*`；新增素材不会自动生效，要同步改 `hud.py` 的状态选择与 `assets.py` 映射。
5. **JSON 字段漂移**：`cancel_window_f`、`cancel_window_pct`、`crossfade_ms`、`min_speed/max_speed`、`break_wall` 等字段存在于数据表但未被代码读取；调参前先确认代码是否真的消费该字段。
6. **关卡双版本与敌人类型**：`levels.json` 已是关卡索引（M0-1 为 schema v1 单段，M1-1 为 v2 三段）；`Level` 必须保留「无 `zones` 时退化为单区」的兼容分支，改动后要同时跑 M0-1 与 M1-1。敌人 `spec["type"]` 仍未参与分派，只有一种巡逻兵。
7. **机关系统（Phase 2）的三条硬约束**：
   - **节拍地形的时钟只能取 `MusicDirector.beat_pos`**，不许用 `dt` 累加；鼓门的「开窗」语义与踏板相反（窗口内=可通行），一律走 `BeatElement.present_at()`，不要在下游自己判断 `kind`。
   - **`open_beats` 按最高板式 150 BPM 校验不得低于 250ms**，`beatgeo.validate()` 在加载时就会抛错；调这个值前先算 `open_beats * 60000 / 150`。
   - **二段跳可达约 5.2 单位**，任何「拦住玩家」的垂直机关（鼓门、锁门）高度必须覆盖到不可达高度（现在统一 `h=6.5` 的整门），否则能被翻过去；`breakable` 只做**可绕过的墙**，不做唯一通路。
8. **机关的三处「隐形耦合」**：`level.block_rects` 由 `_refresh_block_rects()` 在门/墙/鼓门状态变化时重建（不要每帧手工拼），`motion` 的横向碰撞只读它；`level.update_beat()` 必须在 `p.step()` 之前跑（否则玩家走在上帧的平台上）；`combat._resolve_breakables()` 只吃普通攻击，AOE 与满堂彩不打墙。
9. **装备（Phase 3）的三条红线**：
   - **装备不许改判定**：`items.json` 里出现 `perfect_*` / `good_*` / `judge_*` / `assist_*` / `bpm` / `beat_*` 字段，加载时直接 `ValueError`。唯一的擦边是 `tempo_anchor`（脱拍不掉连击），它只写 `judgement.keep_off_streak`，**档位与合拍率统计一概不动**。
   - **数值必须过 `caps`**：`Loadout.stats()` 汇总后按 `items.json.caps` 截断，`motion/combat/energy` 只读 `player.gear.*`，不要在战斗层再乘一遍倍率。
   - **特效只在 `app.py` 一侧挂**：`combat/boss/motion` 只往事件 dict 里塞字段，`_consume_events` 调 `loadout.perk(hook, ctx)` 后 `update` 进去。战斗层 import `items` 会把判定层污染掉。
10. **测试环境要隔离两样东西**：①`Game()` 默认会开一个 PortAudio 流（`sounddevice`，`SDL_AUDIODRIVER=dummy` 压不住它），连开 3–6 个实例会原生崩溃（SIGSEGV / SIGILL），所以 `tools/*.py` 统一设 `DRUMBEAT_NULL_AUDIO=1`；②`smoke_test` 会跑到通关，若不设 `DRUMBEAT_SAVE_DIR` 就会真往玩家档里发装备、往排行榜写假成绩，所以同一处还要设它（`config.app_dir()` 会据此改道）。新脚本照抄头部那四行 `os.environ.setdefault`。
11. **素材与发布债**：`assets/manifest.json` 未被运行时代码读取，玩家素材缩放不一致（`run_0..3` 为 1/6，`charge/jump/death` 为 1/3）；无 CI，版本 `0.1.0` 未嵌入 exe，发布前只能靠本地 `smoke_test` 验收。
12. **手势层是「输入源」不是「判定期」**：
   - 手势只许产出 `Press(action, audio_time)` 与 `held`；`judgement.py` 的窗口、`user_offset_ms`、锚点一律不碰。摄像头链路延迟用「事件时刻反算音频时钟」吸收，**不许**在 gesture 层里预判拍点或加偏移。
   - `InputManager._kbd` 是键鼠的纯净状态，`frame.held` 是「键鼠 ∪ 手势」的结果。若把并集结果当下一帧基准，手势一松手就永远按着。
   - 映射逻辑必须留在 `gesture/mapping.py`（纯函数，`tools/gesture_test.py` 无摄像头可验）；`tracker.py` 只负责取样。`service.poll_into` 的时间戳换算（`t_audio - (now_perf - event_perf)`）是判定正确性的单点，改它等于改判定。
   - 满堂彩在游戏侧要过鼓劲（`release_finisher` 会 `rejected`），所以双拳必须带 `fist_confirm_ms` 确认窗，且被拒时要在状态条回话——否则就是「手势触发了、finisher_count 还是 0」。
