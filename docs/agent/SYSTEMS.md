# 《踏鼓》系统索引

> 只读分析；批次 1：核心运行时。结论标注：[确认] 有代码依据 / [推测] 基于命名或结构 / [未知] 未找到。
> 约束：每个系统最多读 1 个入口文件 + 3 个核心类/脚本；未覆盖部分见 `UNKNOWNS.md`。
> M2 新增系统：Boss 见 `BOSS_SYSTEM.md`；界面布局/节奏纯音频化见 `UI_LAYOUT.md`（本文为历史快照）。
> 现行补充：巡逻兵与 Boss 均具备视野锁定追击；巡逻兵追击到坑沿会停下、不主动坠坑；浮空横梁与平台均可从上方站立（单向平台语义，侧面不瞬移）；英歌少年被动「不灭之志」每秒回复最大生命 1%；背景暗化 15%；Boss 有护盾/破盾 5 秒眩晕/恢复满盾后递增齐射（1/2/3 颗、可见 360px），火球按可见区域旋转矩形判定并击飞玩家；障碍物改为伸缩地刺（普通地刺单图整图上下位移，伸出阶段伤害）与地面石墙（跳跃通过）；新增炸弹陷阱（玩家靠近触发引信→爆炸→烟尘，爆炸沿远离方向击飞并震屏，参数见 `level_segment.json.trap_tuning`）。关卡支持 schema v2 分区（`zones/gates/ladders/one_way`），非活动 zone 冻结、过门相机边界 0.2s 插值；`one_way` 只能从上方站立，木梯可上下攀爬、跳跃跃离。镜头改为死区 + 指数阻尼跟随（朝向前瞻 200px、地形边界钳制），Boss 按 1.3/0.88/1.45x 自动变焦；震动只作用世界缓冲（平方衰减 + 微旋转 + 自动归零），HUD 固定；命中按判定分级停顿 100/70/40ms，受击整帧纯白闪 + 轻微击退，打击音每次随机 ±10% 变速变调。参数见 `data/camera.json` 与 `feel_params.json`，验收见 `tools/camera_feel_test.py`、`tools/camera_preview.py`、`tools/zone_test.py`。视差层提示词见 `docs/视差背景提示词指南.md`。详见 `BOSS_SYSTEM.md` 与 `tools/boss_shield_test.py`、`tools/obstacle_boss_test.py`、`tools/trap_test.py`。

### 运行时主循环与装配

- 职责：初始化 pygame 与全部子系统，驱动固定步长更新、渲染、暂停/重开与试玩日志导出。
- 入口：`drumbeat-m0/run.py:32` → `drumbeat-m0/drumbeat/app.py:468`（`Game.run` 在 app.py:160）
- 核心类与方法：`Game`（app.py:39；`__init__` L40、`run` L160、`_step` L323、`_render` L375、`_export_log` L437）；`FeelParam`（app.py:24）；`Data`（config.py:44）；`main`（app.py:468）
- 依赖：`audio`、`combat`、`config`、`energy`、`hud`、`inputs`、`judgement`、`level`、`motion`、`synth`、`tempo`；被 `run.py` 与 `build.ps1`/`踏鼓M0.spec` 依赖。[确认]
- 数据流：pygame 事件 → `InputManager.poll(audio_time)` → `_handle_input` → `PlayerBody`/`PlayerCombat`；`_step` 以 1/120s 固定步进 → `_render` → `display.flip`；退出时导出 `playtest_log.csv` 与 `playtest_summary.csv`。[确认]
- 扩展点：新增全局按键或面板项改 `_global_keys`（app.py:212）与 `_build_feel_params`（app.py:87）；新增子系统需在 `Game.__init__`（L40）装配并接入 `_step`（L323）。`judgement.py` 不在改动范围。[确认]
- 状态：[确认]

### 合拍判定

- 职责：以音频时钟为唯一时间源，在按键帧计算与最近判定点的 Δt，输出 perfect / good / off。
- 入口：`drumbeat-m0/drumbeat/inputs.py:77`（打时间戳）→ `drumbeat-m0/drumbeat/combat.py:121`（攻击按键）→ `drumbeat-m0/drumbeat/judgement.py:67`（`Judgement.judge`）
- 核心类与方法：`Judgement`（judgement.py:27；`judge` L67、`stats` L94、`set_anchor` L54、`set_offset_ms` L58）；`JudgeResult`（judgement.py:18）；`InputManager`（inputs.py:56；`poll` L77）；`InputFrame.first_press_time`（inputs.py:32）
- 依赖：`tempo.MusicDirector` 的 `beat_at` / `judge_delta_ms`（tempo.py:118/186）；`config.DATA.judgement`；被 `combat.py`、`app.py`、HUD 使用。[确认]
- 数据流：pygame 事件 → `InputManager.poll(t)` 记录按键音频时间 → `first_press_time("attack")` → `Judgement.judge(audio_time)` → `beat_at` → `judge_delta_ms` → grade → 战斗倍率与音效反馈。[确认]
- 扩展点：窗口数值改 `data/feel_params.json` 的 `judgement.perfect_ms` / `good_ms`；新锚点需加 `anchor_options` 并补 `combat.py` 的 `active_frame` 分支；设备校准改 `user_offset_ms`。[确认]
- 状态：[确认]

### 节奏与音频

- 职责：提供音频时钟、四档板式分层离散换板、鼓点前瞻调度与程序化锣鼓合成。
- 入口：`Game.__init__` 创建 `AudioEngine` / `Bank` / `MusicDirector`（app.py:46-58）；`MusicDirector.update` 由 `Game._step` 每步调用（app.py:366）。
- 核心类与方法：`AudioEngine`（audio.py:24；`audio_time` L108、`schedule` L121）；`NullAudioEngine`（audio.py:134）；`MusicDirector`（tempo.py:18；`update` L52、`_maybe_switch` L84、`force_layer` L97、`judge_delta_ms` L186、`_schedule` L143）；`Bank`（synth.py:114）
- 依赖：numpy、sounddevice（缺失时降级）；`config.DATA` 的 `tempo_layers` 与 `beat_tables`；`tempo` 依赖 `audio` 与 `synth`；被 `app` / `judgement` / `combat` 使用。[确认]
- 数据流：`tempo_layers.json` + `beat_tables.json` → `DATA` → `MusicDirector._schedule` → `Bank` 样本 → `AudioEngine.schedule` → 音频回调混音；`audio_time()` 作为输入与判定的统一时间源。[确认]
- 扩展点：新增板式改 `data/tempo_layers.json` + `data/beat_tables.json`（各板式事件偏移/数量必须一致，config.py:58-65 会校验）；换真实录音需改 `Bank`/`AudioEngine`（当前无 wav 读取逻辑，见 UNKNOWNS）。[确认]
- 状态：[确认]

### 运动与碰撞

- 职责：固定步长 1/120s 的横版移动、AABB 碰撞、跳跃/二段跳、抢步、矮子步与坑洞死亡。
- 入口：`drumbeat-m0/drumbeat/motion.py:134`（`PlayerBody.step`），由 `Game._step`（app.py:333）调用。
- 核心类与方法：`Rect`（motion.py:16；`overlaps` L38）；`PlayerBody`（motion.py:43；`step` L134、`aabb` L79、`request_jump` L95、`request_dash` L98、`take_damage` L110、`respawn` L120、`_move_and_collide` L216）
- 依赖：`config.DATA.motion/assist/combat`；`level.solid_rects` / `platform_rects` / `world`；被 `combat`（hitbox）与渲染层使用。[确认]
- 数据流：`InputFrame.held` → `Game._step` 计算 `dir_x` → `PlayerBody.step` → 查询关卡碰撞矩形 → 更新 `x/y/vx/vy` → 渲染；`speed` 同时驱动换板与鼓劲积累。[确认]
- 扩展点：手感数值改 `data/feel_params.json` 的 `motion` / `assist`；新增地形类型需改 `level.py` 与 `level_segment.json`；矮子步 0.9 / 站立 1.8 的碰撞规则不得随意改。[确认]
- 状态：[确认]

### 战斗与鼓劲

- 职责：帧数据驱动的挥槌三段、凌空挥槌、劈山、命中结算、对击弹反、鼓劲槽与满堂彩。
- 入口：`Game._handle_input` → `PlayerCombat.press_attack`（combat.py:121）/ `release_finisher`（L244）；`Game._step` → `PlayerCombat.update`（L172）。
- 核心类与方法：`PlayerCombat`（combat.py:24；`press_attack` L121、`update` L172、`_resolve_hits` L213、`_resolve_aoe` L231、`release_finisher` L244、`_find_parry_target` L104）；`DrumEnergy`（energy.py:13；`add_run` L32、`add_hit` L38、`add_parry` L47、`can_finish` L70、`finisher_damage` L77）
- 依赖：`config.DATA.attacks`（frame_data.json）与 `DATA.combat/energy`；`Judgement`；`DrumEnergy`；`level.enemies`；`motion.Rect`；被 `app` 与 HUD 使用。[确认]
- 数据流：`frame_data.json` → `DATA.attacks` → `_durs` 切 startup/active/recovery；按键 → `Judgement` 评级 → `GRADE_MULT` 伤害倍率 → 命中敌人；命中/弹反 → 鼓劲；满堂彩 → 范围伤害 + 加速 + 无敌。[确认]
- 扩展点：新增招式改 `data/frame_data.json` 的 `attacks` 并在 `combat._start`/`next` 链中登记；数值改 `feel_params.json` 的 `combat` / `drum_energy`；新敌人交互需改 `level.py`（本批未读）。[确认]
- 状态：[确认]

> 批次 2：玩家/角色控制、敌人/AI、战斗/技能/数值、关卡/场景加载（只读）。

### 玩家/角色控制

- 职责：把键盘/手柄事件映射为动作语义，驱动 `PlayerBody` 的移动、跳跃、抢步、矮子步与死亡/重生。
- 入口：`drumbeat-m0/drumbeat/app.py:168`（`InputManager.poll(audio_time)`）→ `app.py:265`（`Game._handle_input`）→ `app.py:323`（`Game._step`，固定 1/120s）
- 核心类与方法：`InputManager`（inputs.py:56；`poll` L77、`_handle` L86、`set_frame_time` L142）；`InputFrame`（inputs.py:23；`just_pressed` L29、`first_press_time` L32）；`PlayerBody`（motion.py:43；`step` L134、`request_jump` L95、`request_dash` L98、`take_damage` L110、`respawn` L120）；`Game._handle_input`（app.py:265）
- 输入入口：`_KEYMAP`（inputs.py:42）映射 A/D、空格、J、L/Shift、S、F；手柄按钮映射 `_PAD_BUTTONS`（inputs.py:53）；攻击用 `first_press_time("attack")` 取按键发生瞬间的音频时间戳。[确认]
- 状态变化：无独立玩家状态机，由字段隐式表达——`on_ground`/`sliding`（高 0.9，400ms）/`dash_t`+`invincible_t`（250ms，200ms 无敌）/`jumps_used`（二段跳）/`dead`+`hp`；死亡后 `Game.state="dead"`，1.5s 自动 `restart(full=True)`。[确认]
- 数据流：pygame 事件 → `InputManager.poll(t)` → `InputFrame.held/presses` → `_handle_input`（跳/抢步/攻击/矮子步/满堂彩）→ `PlayerBody.step` 与 `PlayerCombat` → 渲染。[确认]
- 扩展点：新增按键改 `_KEYMAP`；新增角色动作需同时改 `motion.py` 与 `hud.py`（表现层映射见下一节）；手感改 `data/feel_params.json` 的 `motion`/`assist`。[确认]
- 状态：[确认]（控制链路）；动画表现映射见「攻击动画」小节

### 攻击动画（帧区间驱动）

- 职责：把 `frame_data.json` 里每招的源帧区间，按「当前阶段 + 段内进度」还原成具体贴图帧，保证命中帧与判定帧重合，连招接缝不跳。
- 入口：`Renderer._player_state`（hud.py:1197）→ `Renderer._attack_frame`（hud.py:1205）→ `Assets.player("atk", frame)`（assets.py:91）。
- 核心类与方法：`Renderer._attack_frame`（按 startup/active/recovery 三段独立采样，`p * _atk_rate` 后插值取帧）、`Renderer.begin_attack_anim`（每刀重抽一次播放速率）、`Renderer._attack_frame` 对 `dive` 的 `until_land` 特判（`land_t is None` 时停在蓄力帧）、`Assets.player`；数据侧 `DATA.attacks[*].anim` 与 `DATA.anim`。
- 素材：`assets/characters/player/atk_00..59.png`，一套 60 帧**原生左向**素材，由仓库根 `tools/art/make_attack_frames.py` 从 `art-source/hit/hitting_left` 生成（玫红底抠图 + 全局统一裁剪框 + 脚底锚点 + 贴边渐隐）。朝右时由 `_blit_actor` 翻转，不另存一套。
- 帧区间分工：`atk_g1` 突刺(04-15) / `atk_g2` 过顶劈砸(15-27) / `atk_g3` 前踢(27-47)；`atk_a1`/`atk_a2` 复用突刺与劈砸的短版，`dive` 复用劈砸（`active` 停在蓄力帧，落地才切落槌帧），`parry` 取突刺的急起手(04-13)。`crouch_atk` 不走这套，仍用 `crouch_atk_0/1/2`。
- 三条契约（`tools/attack_anim_test.py` 断言）：`startup[1] == active[0]`（命中帧对齐判定）、帧号单调不减且单帧跳幅 ≤2、阶段区间首尾相接。
- 抖动：`feel_params.json` 的 `anim.atk_rate_jitter`（±4% 播放速率，每刀重抽）与 `anim.hitstop_jitter_ms`（±8ms 顿帧）。**只改表现，不参与判定**：`judgement` 的窗口、`startup_f/active_f/recovery_f`、取消比例都不随机。
- 状态：[确认] 60 帧已入库；判定框横向 reach 仍是 1.6 单位，比画面里鼓槌的可见长度长（U-14）

### 敌人/AI

- 职责：直线巡逻、朝向玩家、近战前摇/攻击/后摇、受击硬直、弹反眩晕与死亡。
- 入口：`Level.__init__`（level.py:137）读取 `DATA.level["enemies"]` → `Level.reset`（L157）创建 `Enemy`；`Game._step`（app.py:344）逐敌调用 `Enemy.update`。
- 核心类与方法：`Enemy`（level.py:11；`update` L61、`attack_hitbox` L45、`_in_range` L107、`_patrol` L110、`take_damage` L121、`stun` L130）；`Level`（level.py:136；`reset` L157、`total_enemies` L161、`killed_enemies` L165）
- 状态机：`patrol → startup → active → recovery → patrol`；被弹反进入 `stun`（1200ms）；hp≤0 进入 `dead`。[确认]
- 数值位置：`hp=40`、`damage=10`、`speed=1.6`、攻击帧 20/5/20、冷却 0.6s 均硬编码在 `Enemy.__init__`（level.py:22-39）；`level_segment.json` 只提供 `type/x/patrol_left/patrol_right`。[确认]
- 伤害出口：`active` 阶段 `attack_hitbox()` 与玩家 AABB 相交且玩家非无敌时返回 `{"hit_player":10}`（level.py:92-94），由 `Game._step` 调 `PlayerBody.take_damage`（app.py:347）。[确认]
- 依赖：`motion.Rect`、`config.DATA/FRAME_MS`、`level_segment.json`；被 `PlayerCombat._find_parry_target`（combat.py:104）与 `Game._step` 使用。[确认]
- 扩展点：新增敌人类型必须在 `Level.reset` 按 `spec["type"]` 分派（当前未读取 `type`，所有敌人均为 `Enemy`）；数值要可调需迁移到 JSON/新数据表。[确认]
- 状态：[确认] 巡逻兵 + 第一关最终首领「灯笼魇」已实现，详见 `BOSS_SYSTEM.md`（M2 新增，本文为批次 1–4 历史快照，行号不再更新）

### 战斗/技能/数值

- 职责：帧数据切分招式阶段、命中与伤害倍率、对击弹反、鼓劲积累与满堂彩结算。
- 入口：`Game._handle_input`（app.py:265）→ `PlayerCombat.press_attack`（combat.py:121）；`Game._step`（app.py:335）→ `PlayerCombat.update`（combat.py:172）；`F` → `release_finisher`（combat.py:244）。
- 核心类与方法：`PlayerCombat`（combat.py:24；`press_attack` L121、`update` L172、`_resolve_hits` L213、`_resolve_aoe` L231、`release_finisher` L244、`can_cancel` L46）；`DrumEnergy`（energy.py:13；`add_run` L32、`add_hit` L38、`add_parry` L47、`can_finish` L70、`finisher_damage` L77）；`_durs`（combat.py:14）；`GRADE_MULT`（combat.py:21）
- 技能选择：地面按 J → `atk_g1`（`next` 连到 g2/g3）；空中 → `atk_a1`（→ a2 → dive）；空中按 S+J → `dive`；`parry` 条目仅作数据占位，实际对击走 `_find_parry_target`。[确认]
- 对击：扫描 `state=="startup"`、距离≤3.2、剩余前摇≤100ms 的敌人；成功 `stun(1.2s)` 并按 perfect/good 加鼓劲；过早按键进入 12 帧破绽（combat.py:104-150）。[确认]
- 伤害计算：`伤害 = frame_data.damage × GRADE_MULT`（perfect 1.5 / good 1.3 / off 1.0），在 `_resolve_hits` 命中时结算（combat.py:216-221）；劈山落地后 `_resolve_aoe` 以半径 2.5 再结算（combat.py:231-241）。[确认]
- 数值位置：招式帧/伤害/`next` 在 `data/frame_data.json`；玩家 hp 100、对击窗口 100ms、弹反眩晕 1200ms、鼓劲 100、命中 +3、疾行 6/s、脱战 3s 后 2/s 衰减、满堂彩 200 基础伤害在 `data/feel_params.json`。[确认]
- 实现差异：`frame_data.json` 的 `cancel_window_f` 与 `feel_params.json` 的 `cancel_window_pct` 未被代码读取；`can_cancel` 固定用 recovery 的 60%（combat.py:57）。[确认]
- 扩展点：新增招式改 `frame_data.json` 并登记 `next` 链；伤害公式改 `combat.py`；数值优先改 JSON。[确认]
- 状态：[确认]

### 关卡/场景加载

- 职责：按关卡索引构建世界边界、地面/平台/单向平台/矮墙/陷阱/梯子/敌人列表，并按 `zones` 做激活与相机分区。
- 入口：`Game.__init__`（app.py）创建 `Level`；`Data.__init__` 读 `levels.json` 并把每份关卡数据加载进 `DATA.levels`；`Game._apply_level` 切换关卡，`Game.restart(full=True)` 重置。
- 核心类与方法：`Level`（level.py；`__init__` / `reset` / `update_traps` / `update_zone` / `is_active` / `ladder_at` / `engage_boss`）、`Zone` / `Gate`（level.py 顶部 dataclass）；`Camera.set_bounds` / `set_zone_bounds`（hud.py）。
- 加载方式：`levels.json` 登记 `id/name/file/unlocked`，启动时全部读入 `DATA.levels`；`Level` 取 `world/solids/hazards/low_walls/ladders/enemies/zones/gates`。新增关卡只加 JSON + 登记，不改代码。[确认]
- 关卡切换：`_apply_level(index)` 整体替换 `Level` 实例，菜单「选择关卡」调用后 `restart(full=True)`；到达 `goal_x` 只把 `Game.state` 置 `cleared`，不自动加载下一关。[确认]
- 数据流：关卡 JSON → `DATA.levels[i]` → `Level` 构造 `Rect` → `PlayerBody._move_and_collide` 消费 `solid_rects/platform_rects/one_way_rects`；`hazard_rects` 与炸弹由 `Game._step`/`update_traps` 判伤；`goal_x` 触发结算。[确认]
- 分区（schema v2）：`zones` 定义 `bounds`（激活范围）与 `cam_bounds`（相机钳制，向相邻段外扩以形成重叠区）；`gates` 记录门；`update_zone(x)` 切当前段并维护 `active_zones`；非活动 zone 的敌人/炸弹在 `Game._step` 与 `update_traps` 中冻结。无 `zones` 的旧关卡行为完全不变。[确认]
- 地形扩展：`solid.kind="one_way"` 只从上方可站、下方可穿、侧面不挡；`ladders` 为 `{x,y,w,h}`，`PlayerBody` 在重叠时按上下攀爬、爬梯时不接受横向输入、跳跃可跃离。[确认]
- 数据差异：`level_segment.json` 的 `pixels_per_unit=40` 未被代码使用，实际为 `config.PIXELS_PER_UNIT=80`；`view_width/height` 未被代码读取。[确认/未知]
- 状态：[确认] M0-1（v1 单段）与 M1-1（v2 三段：广场/窄巷/屋顶）两关；M1-1 的窄巷 49.5–62 为深坑，必须抓梯上挑台通过。验收：`tools/zone_test.py`、`tools/zone_preview.py`。Boss 触发与通关见 `BOSS_SYSTEM.md`。

### 机关与节拍地形（Phase 2）

- 职责：把「节奏」从战斗判定扩展到移动路线——按拍实体化的踏板、按拍开合的鼓门，以及开关/锁门/可破坏墙/弹跳鼓四件机关。
- 入口：`Game._step` 开头调 `Level.update_beat(music.beat_pos, music.bpm)`，`Game._update_camera` 再调一次（截图/演出不走 `_step` 时兜住显隐）；`Game._gear_feedback` 结算弹跳鼓与机关触发，`Game._gear_hints` 给锁门/破壁的文字提示，`Game._broken_feedback` 结算破墙。
- 核心类与方法：`BeatElement` / `BeatState` / `parse_elements` / `validate`（beatgeo.py；`state_at` 是纯函数，`present_at` 负责把「窗口」翻成「是否存在」）；`Level.update_beat` / `beat_platform_rects` / `beat_state` / `update_switches` / `switch_pressed` / `damage_breakable` / `_refresh_block_rects` / `locked_gate_at`（level.py）；`Switch` / `Breakable` / `BouncePad`（level.py 顶部）；`PlayerBody._bounce_pad_at`（motion.py）；`PlayerCombat._resolve_breakables`（combat.py）；渲染侧 `Renderer._draw_beat_platform` / `_draw_gate_frame` / `_draw_beat_gate` / `_draw_locked_gate` / `_draw_switch` / `_draw_breakable` / `_draw_bounce` / `_geo_anim_to`（hud.py）。
- 时钟：只取 `MusicDirector.beat_pos`（绝对拍位），**不用 dt 累加**。`state_at(beat_pos, bpm)` 无状态，任意时刻可采样，便于单测。
- 语义要点：踏板的窗口 = 实体可踩；鼓门的窗口 = 开着可通行（两者相反，统一由 `present_at()` 取反）。预警量 `lead = min(配置值, max(0.5, open_beats - 1))`，保证窗口里至少留 1 拍不闪；窗口结束后 `fade_s` 内仍是实体并淡出。
- 碰撞接入：横向读 `Level.block_rects`（实心地形 + 未解锁锁门 + 未破坏墙 + 闭合鼓门，状态变化时才重建）；纵向在 `_move_vertical` 的平台列表里追加 `beat_platform_rects`；弹跳鼓在垂直积分开头判定，命中即给 `sqrt(2*g*height)` 的垂直初速并 return。
- 校验：`beatgeo.validate()` 在 `Level.__init__` 里按**最高板式 150 BPM** 校验 `open_beats * 60000 / 150 >= 250ms`，不达标抛 `ValueError`；`locked` 门引用了不存在的 `switches` id 也抛错。
- 数值位置：窗口参数（`period_beats/opens/open_beats/lead_beats/fade_s`）在 `level_m1.json`；破墙 hp、弹跳高度在各自条目；`fade_s` 默认 0.12、`bounce.height` 默认 4.2、`breakable.hp` 默认 36。
- 状态：[确认] 验收 `tools/beat_geo_test.py`（55 项）+ `tools/beat_preview.py`（13 张截图）。未实现：`pulse_spike`；`bounce` 的「必须借助」楼层待垂直镜头。

> 批次 3：物品/背包/任务、存档/设置/本地化、物理/碰撞/寻路、网络/多人（只读）。

### 装备与档案（Phase 3）

- 职责：四部位装备的词条汇总与上限截断、7 条节奏特效的挂载、通关掉落与 6 箱保底，以及承载这些的本地档案 `profile.json`。装备**不进判定**——这是整个系统的红线。
- 入口：`Game.__init__` 里 `profile.load()` → `Loadout(ITEMS, profile.equipped_map(...))`；`Game._sync_loadout()` 每帧一次（`last_stand` 依赖实时血量，不能缓存）；`Game._consume_events` 里调 `loadout.perk(hook, ctx)`；`Game._grant_clear_reward` 在 `_finish_run` 通关分支调用（`_run_recorded=True` 之后，保证一局只发一次）。
- 核心类与方法：`ItemDB` / `Item` / `Affix` / `Perk` / `Loadout` / `GearStats`（items.py；`Loadout.stats(hp_ratio)` / `apply(player)` / `perk(hook, ctx)` / `has_perk` / `hash` / `is_empty`）；`ItemDB.roll_drop(rng, chest_since_mythic) -> (item, rarity, counter)`；`profile.load/save/empty/add_item/equip/equipped_map`（profile.py）；UI 侧 `Game._render_loadout_menu` / `_draw_item_icon` / `_render_pickup_cards` / `_icon_font`（app.py）。
- 数值接入点：`PlayerBody.max_speed()` 乘 `gear.speed_mult`；`take_damage` 乘 `(1 - gear.dr)`；`step` 末尾叠加 `gear.regen_pct`；`PlayerCombat` 的伤害乘 `player.gear.atk_mult`；`DrumEnergy.gain_mult/graze_mult` 由 `_sync_loadout` 写入；`Judgement.keep_off_streak` 由 `tempo_anchor` 置位（只影响「脱拍是否断连」，档位与合拍率统计不变）。
- 校验：`items.json` 里出现 `perfect_* / good_* / assist_* / judge_* / bpm / beat_*` 前缀的字段名直接 `ValueError`；`perk.id` 本身豁免（`perfect_echo` 是合法特效名）；素品带特效、稀有度与词条数不匹配、`stat` 不在 `caps` 里都抛错；`chest_weights` 之和必须为 1。
- 存档：`profile.json` 与 `play_records.json` 同目录（`config.app_dir()`）；原子写（`.tmp` + `os.replace`）；读失败回默认不阻塞启动；`version` 不认识就把原文件备份成 `profile.json.bad-<时间戳>` 再重置。`chest_since_mythic` = 距离上次出绝品开了几箱（旧名 `chest_pity`，语义反向，迁移函数接管）。
- 记录榜联动：`records.append(..., loadout_hash, equipped)`；`records.is_geared(row)`；榜面 `solo`（净装，默认）/ `gear`（全量）。**装备绝不影响 `target_time_s`、判定档位与合拍率统计**。
- 数据位置：`data/items.json`（`caps` / `perks` / `items` / `drops` / `forbidden_prefixes`）；20 件装备的数值见设计文档第 5 节。
- 状态：[确认] 验收 `tools/items_test.py`（112 项）+ `tools/items_preview.py`（5 张截图）。未实现：消耗品与拾取物实体（Phase 4）。

### 物品/背包/任务

- 职责：装备以外的物品系统仍不存在——没有背包格子、没有任务、没有消耗品（Phase 4 规划）。
- 入口：装备相关见上一节「装备与档案（Phase 3）」；消耗品无入口。
- 核心类与方法：无（装备不占背包格子，`profile.owned` 是扁平 id 列表）。
- 依赖：`items.py`、`profile.py`。
- 数据流：`profile.json.owned` → `Game._owned_slots(slot)` 过滤 → 行装页候选列表。[确认]
- 扩展点：背包格子化需把 `owned` 从 id 列表改成 `{id: count}` 并加容量上限；消耗品见设计文档 4.7。[推测]
- 状态：[确认] 装备已实现；背包/任务/消耗品不存在

### 存档/设置/本地化

- 职责：一档一文件（`profile.json`）保存装备与保底计数；成绩走 `play_records.json`；无设置持久化、无本地化框架；另导出试玩 CSV。
- 入口：`profile.load/save`（profile.py）；`Game.__init__` 读档；`_set_equipped` / `_grant_clear_reward` 写档；`_export_log`（app.py）导出 CSV；F2 手感面板（`_feel_keys`、`_build_feel_params`）改内存不落盘。
- 核心类与方法：`profile.load` / `save` / `empty` / `add_item` / `equip` / `equipped_map` / `_v0_to_v1`（profile.py）；`run_records.append/load`（records.py）；`Game._export_log`、`FeelParam`、`Game._set_offset`、`Data._load`（config.py）。
- 数据存放与格式：`profile.json`（version/currency/owned/equipped/unlocked_levels/chest_since_mythic/updated_at）、`play_records.json`（每条记录多 `loadout_hash` 与 `equipped`）、`playtest_log.csv` 与 `playtest_summary.csv`（只写不读）。三者都在 `config.app_dir()`。[确认]
- 设置读写：`feel_params.json` 只在启动时由 `Data._load` 读入；F2 面板改的是内存 `DATA`，未写回文件；无 settings 文件。[确认]
- 本地化：无 `locale`/`i18n`/`gettext`；中文文案硬编码在 `app.py` / `hud.py` / `data/items.json`，文案情况 [推测]。
- 数据流：启动读 JSON（含 `profile.json`）→ 运行时改内存 → 换装 / 通关 / 退出时写回 `profile.json`、`play_records.json` 与 CSV。
- 扩展点：设置持久化需新增写回 `feel_params.json` 或独立设置文件；本地化需引入文案表；存档加字段要**同时**改 `empty()`、迁移表与 `VERSION`。
- 状态：[确认] 有装备档案；无设置持久化 / 无 i18n；HUD 文案 [未知]（U-07）

### 物理/碰撞/寻路

- 职责：自研固定步长运动 + AABB 碰撞；无独立物理引擎、无寻路。
- 入口：`PlayerBody.step`（motion.py:134）→ `PlayerBody._move_and_collide`（motion.py:216）；关卡碰撞矩形在 `Level.__init__`（level.py:137）。
- 核心类与方法：`Rect`（motion.py:16；`overlaps` L38）；`PlayerBody`（motion.py:43；`step` L134、`aabb` L79、`_move_and_collide` L216、`_blocked_when_standing` L209）；`Level`（level.py:136；`solid_rects` L150、`platform_rects` L148、`hazard_rects` L151）
- 碰撞层划分（按矩形列表分组，非位掩码）：`solid_rects` = 地面 + 矮墙，水平与垂直都阻挡（motion.py:221-244）；`platform_rects` 仅下落时单向落地（motion.py:247-254）；`hazard_rects` 不参与运动碰撞，只由 `Game._step` 判伤（app.py:353-359）。[确认]
- 实体碰撞：敌人不参与地形碰撞（`Enemy.y` 固定 0，仅巡逻）；玩家攻击用 `hitbox()` 与敌人 AABB 相交（combat.py:61-68、213-221）；敌人攻击用 `attack_hitbox()` 与玩家 AABB 相交（level.py:92-94）。[确认]
- 寻路方案：无；`Enemy._patrol` 在 `patrol_left/right` 间直线往返，靠近玩家只改朝向（level.py:110-119）。[确认]
- 数值：`FIXED_DT=1/120`、重力/初速由 `jump_height_units` 与 `air_time_ms` 反推（config.py:88-93）；站立 1.8 / 矮子步 0.9（motion.py:44-45）。
- 扩展点：新碰撞类型需在 `Level` 增加矩形列表并在 `_move_and_collide` 加分支；寻路需新增模块（当前无）。
- 状态：[确认] AABB + 单向平台；无寻路。

### 网络/多人

- 本项目无此系统（代码中无 socket/network/multiplayer/UDP/TCP 相关实现）。[确认]

> 批次 4：资源加载、配置表/数据表、构建打包、插件与第三方 SDK、编辑器工具（只读）。

### 资源加载

- 职责：启动时把 `assets/` 下的角色/敌人/环境/UI 贴图全部预加载到内存，提供按逻辑键查询与缩放/翻转/叠色缓存。
- 入口：`Renderer.__init__` 创建 `Assets`（hud.py:67）→ `Assets.__init__`（assets.py:50）→ `_preload`（assets.py:78）。
- 核心类与方法：`Assets`（assets.py:49；`_load` L60、`_preload` L78、`player` L91、`enemy` L97、`env` L103、`ui` L107、`scaled` L112、`flipped` L120、`tinted` L128）；`asset_dir()`（config.py:24）；`Renderer`（hud.py:67 持有）
- 加载方式：直接文件引用，无 Addressables / AssetBundle / 自定义包；`os.path.join(asset_dir(), rel)` + `pygame.image.load`，开发时读 `drumbeat-m0/assets`，打包后读 `_MEIPASS/assets`。[确认]
- 键映射：`PLAYER_FILES`（assets.py:17）、`ENEMY_FILES`（L23）、`ENV_FILES`（L31）、`UI_FILES`（L46）硬编码文件名；`manifest.json` 未被任何代码读取，仅是素材说明。[确认]
- 回退：文件缺失或加载异常时 `_raw[rel]=None` 且 `missing += 1`，由 `hud.py` 走程序化绘制；`assets.py` 本身不抛异常。[确认/推测：hud 回退细节未读]
- 数据流：`Assets.__init__` 预加载全部素材 → HUD 按 `player/enemy/env/ui` 查询 Surface；`far*` 层保留整幅画布的分支已实现；其余层裁剪后缩放 → `scaled/flipped/tinted` 缓存后 blit。[确认]
- 扩展点：新增素材需加文件到对应目录并改 `assets.py` 映射表；玩家现有 `atk_00..59`（攻击 60 帧，原生左向）、`run`/`run_l`（左右各 24 帧、自带朝向，按移动距离 0.30 单位/帧推进循环）、11.25 的 `idle`/`crouch`/`crouch_atk`，以及 `jump`/`death`（`charge.png` 已不再被任何状态使用）；`far`（远景层_1）已启用且锁定焦距，`远景层_2..4` 因场景气质冲突未启用，`cloud2` / `fore_2..4` 仍未使用；新增加载格式需改 `_load`。[确认]
- 状态：[确认] 直接加载 + 缺图回退；远景层 `far` 已启用（带雾、锁定焦距）；`hud.py` 回退绘制细节 [未知]（U-06）

### 配置表/数据表

- 职责：启动时加载 5 张 JSON（板式、节拍、帧数据、手感、关卡），作为全局 `DATA` 单例供各系统读取。
- 入口：`config.py:96` 的模块级 `DATA = Data()`；`Data.__init__`（config.py:44）→ `_load`（L39）→ `data_dir()`（L17）。
- 核心类与方法：`Data`（config.py:44；`_load` L39、`layer_index` L78、`events_for` L84、`jump_physics` L88）；`data_dir()`（config.py:17）
- 加载时机：模块导入时一次性读取，之后整局不再重载；开发时路径 `drumbeat/data`，打包后 `sys._MEIPASS/drumbeat/data`。[确认]
- 生效方式：F2 面板修改的是内存 `DATA`（如 `_set_offset` app.py:132），不会写回 JSON；要让文件改动生效必须重启进程；打包版需重新打包才能替换内置数据。[确认]
- 校验：`Data.__init__` 会校验各板式事件偏移与数量一致（config.py:58-65），不一致直接 `ValueError` 阻止启动。[确认]
- 数据差异：`tempo_layers.json` 的 `min_speed/max_speed` 与 `crossfade_ms` 未被 `tempo.py` 使用，换板阈值在 `_layer_for_speed` 硬编码 4.0/8.0（tempo.py:65-82）。[确认]
- 数据流：`drumbeat/data/*.json` → `Data` 字段（`tempo/beat/frame/feel/level`）→ `tempo/combat/level/motion` 等读取；无写回路径。[确认]
- 扩展点：数值调整直接改 JSON 重启；新增数据表需在 `Data.__init__` 加 `_load` 并暴露字段。[确认]
- 状态：[确认]

### 构建打包

- 职责：用 PyInstaller 把 `run.py`、`drumbeat/data` 与 `assets` 打成 Windows 单文件窗口程序。
- 入口：`drumbeat-m0/build.ps1:11-21`（`python -m PyInstaller ... run.py`）；另有 `drumbeat-m0/踏鼓M0.spec` 可复用配置。
- 核心步骤：`--onefile --windowed --name "踏鼓M0"`；`--add-data "drumbeat/data;drumbeat/data"`；`--add-data "assets;assets"`；`--collect-all sounddevice`；排除 tkinter/matplotlib/PIL/scipy/pandas。[确认]
- 产物：`drumbeat-m0/dist/踏鼓M0.exe`（build.ps1:24 提示）。[确认]
- 运行入口：`run.py` 捕获异常写 `crash.log` 并弹 Windows 消息框（run.py:19-38）。[确认]
- 文档工具链：`tools/docsbuild/package.json` 提供 `npm run docx`（md2docx.js）与 `npm run ppt`（build_ppt.js），仅生成 DOCX/PPT，不参与游戏打包。[确认]
- 扩展点：新增数据/素材目录需在 `build.ps1` 增加 `--add-data`；新增 Python 依赖需确认 PyInstaller 能收集（sounddevice 用 `--collect-all`）。[确认]
- 状态：[确认] 仅 Windows exe；网页版/其他平台 [未知]（未实现）

### 插件与第三方 SDK

- 职责：无自有插件体系；运行时依赖三个 pip 包，文档工具依赖两个 npm 包。
- 入口：`drumbeat/app.py:9`（pygame）、`synth.py:10`/`audio.py:16`（numpy）、`audio.py:18-21`（sounddevice，try/except 可选）。
- 强依赖：`pygame`（渲染/输入/事件，缺失无法启动）、`numpy`（音频合成/混音，缺失无法启动）。[确认]
- 弱依赖：`sounddevice`（仅音频输出；导入失败或设备不可用时降级 `NullAudioEngine`，判定仍可跑）。[确认]
- 构建依赖：`pyinstaller`（仅打包时）；文档依赖：`docx ^9.10.0`、`pptxgenjs ^4.0.1`（tools/docsbuild/package.json）。[确认]
- 插件目录：仓库内无 `plugin/`、`vendor/`、`third_party/`、`Packages/` 等第三方 SDK 目录；无 Unity/Unreal 插件。[确认]
- 数据流：无插件加载器/反射注册；依赖在 import 时静态绑定。[确认]
- 扩展点：新增 pip 依赖需更新 README 安装命令并在 `build.ps1` 处理收集；新增 npm 依赖改 `tools/docsbuild/package.json`。[确认]
- 状态：[确认]

### 编辑器工具

- 职责：项目无引擎内编辑器；提供无窗口冒烟测试、渲染预览与文档转换三类 CLI 工具。
- 入口：`drumbeat-m0/tools/smoke_test.py:50`（`main`）；`drumbeat-m0/tools/preview.py:48`（`main`）；`tools/docsbuild/package.json` 的 `docx` / `ppt` 脚本。
- 核心类与方法：`smoke_test.main`（smoke_test.py:50；`_ground_at` L29、`_hazard_ahead` L36、`_low_wall_ahead` L43）；`preview.main`（preview.py:48）；`md2docx.js` / `build_ppt.js`（根 `tools/`）
- 冒烟测试：强制 `SDL_VIDEODRIVER=dummy` / `SDL_AUDIODRIVER=dummy`，用 `NullAudioEngine` + 虚拟时钟跑 60s，机器人自动跳跃/矮子步/踩拍攻击，最后校验通关、完美率≥75%、|Δt|≤30ms、敌人全清、面板无异常（smoke_test.py:171-178）。[确认]
- 预览工具：同样无窗口，按 0/2/4/6/8/10/12s 输出普通、`_debug`、`_feel` 三版 PNG，结算时输出 `state_cleared.png`（preview.py:66-109）。[确认]
- 文档工具：`npm run docx -- <in.md> <out.docx>` 与 `npm run ppt`（README 第十一节）。[确认]
- 依赖：pygame、numpy（与游戏一致）；文档工具为 Node.js。[确认]
- 扩展点：新增验收场景改 `smoke_test.py` 的机器人策略与判定阈值；新增预览时间点改 `preview.py` 的 `shots` 列表。[确认]
- UI 专项工具：`tools/ui_test.py` 用透明层 + alpha 采样断言 HUD 不覆盖角色、中央无节奏视觉（详见 `UI_LAYOUT.md`）。[确认]
- 状态：[确认]
