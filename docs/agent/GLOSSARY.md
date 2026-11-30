# 《踏鼓》术语表（GLOSSARY）

> 只读整理；术语顺序按「文化 → 节奏判定 → 战斗 → 类与模块 → 工程缩写 → 数据字段」。

## 一、项目与文化概念

| 术语 | 含义 | 出处 |
| --- | --- | --- |
| 踏鼓 / Project Drumbeat | 本项目名称：英歌舞主题横版动作闯关游戏 | README |
| 英歌舞 | 潮汕非遗民间舞蹈，本项目将其动作与锣鼓节奏转译为玩法 | README、docs/策划案 |
| 槌手 | 玩家扮演的英歌队角色，以木槌为武器 | README、`combat.py` |
| 锣鼓经 | 锣鼓演奏的口诀/谱式；游戏中体现为 `beat_tables.json` 的乐器事件表 | `beat_tables.json` |
| 脸谱配色 | 红/黑/白/金；HUD 常量 `RED/DARK/WHITE/GOLD` | `hud.py:15-25` |
| 满堂彩 | 英歌表演中的高潮喝彩；游戏里是鼓劲满槽后的终结技 | `energy.py`、`combat.release_finisher` |
| 收阵 / 落阵 | 通关 / 死亡的界面文案 | `app.py:383-386` |

## 二、节奏与判定

| 术语 | 含义 | 出处 |
| --- | --- | --- |
| 板式 | 四档节奏层：慢板 90、中板 110、快板 140、极板 150 BPM | `tempo_layers.json` |
| BPM | 每分钟拍数；极板上限 150 | `tempo_layers.json`、ADR-001 |
| 小节 / bar | 4/4 拍，`bar_beats=4` | `tempo_layers.json` |
| 拍相位 / `beat_pos` | 当前绝对拍位置（可跨小节累计） | `tempo.py:34` |
| 判定点 | 每小节第 1、3 拍；`strong_beats=[1,3]` | `tempo_layers.json` |
| 分层离散换板 | 只在小节边界切换板式，不做连续插值 | `tempo._maybe_switch` |
| 迟滞 / hysteresis | 换板速度阈值附近的回差，避免频繁切换（0.5 单位/秒） | `tempo_layers.json`、`tempo.py:28` |
| 前瞻调度 / lookahead | 鼓点事件提前约 200ms 排入音频队列 | `tempo.py:19,143` |
| Δt / `dt_ms` | 按键音频时间与最近判定点的差值（毫秒） | `judgement.py:70` |
| perfect / good / off | 判定等级：完美 ±40ms、合拍 ±200ms、其余未合拍 | `judgement.py:72-77` |
| 辅助窗口 | `assist_window_ms=120`，辅助模式下的合拍窗口 | `feel_params.json`、`judgement.py:50` |
| 按键帧锚点 / `keydown` | 按键发生的音频时刻即为判定时刻（默认） | `judgement.py:5`、ADR-001 |
| 命中帧锚点 / `active_frame` | 以攻击 active 阶段为判定时刻（可选 A/B） | `combat.py:99-102,190-194` |
| `user_offset_ms` | 设备延迟校准偏移，判定前统一扣除 | `judgement.py:68`、`app.py:132` |

## 三、动作与战斗

| 术语 | 含义 | 出处 |
| --- | --- | --- |
| startup / active / recovery | 招式前摇 / 判定 / 后摇三个阶段 | `frame_data.json`、`combat._phase_of` |
| `until_land` | 劈山的 active 持续到落地 | `frame_data.json`、`combat.py:77-82` |
| 取消窗口 | recovery 后 40% 可取消并接下一段；代码实际固定为 60% 起点 | `combat.can_cancel`、`feel_params.json` |
| atk_g1 / g2 / g3 | 地面挥槌三段，`next` 串联 | `frame_data.json` |
| atk_a1 / a2 | 凌空挥槌两段，a2 后接 dive | `frame_data.json` |
| `anim` | 每招的源帧区间 `{startup:[a,b], active:[c,d], recovery:[e,f]}`（0 基闭区间，指向 `atk_NN.png`）；`active[0]` 就是命中帧 | `frame_data.json`、`hud.Renderer._attack_frame` |
| `atk` 状态 | 玩家攻击的贴图状态键，60 帧原生**左向**素材；朝右靠 `_blit_actor` 翻转 | `assets.PLAYER_FILES`、`assets.LEFT_NATIVE_STATES` |
| `LEFT_NATIVE_STATES` | 「原生左向」状态名单：朝右才翻转，朝左不翻（与 `FACING_DIRECT_STATES` 相反） | `assets.py` |
| `_atk_rate` | 本刀的攻击动画播放速率，每刀由 `begin_attack_anim()` 在 1±`atk_rate_jitter` 内重抽；只改表现、不进判定 | `hud.py`、`feel_params.anim` |
| 劈山 / dive | 空中下劈，落地后 AoE 半径 2.5 | `combat._resolve_aoe` |
| 对击 / parry | 敌人前摇 100ms 内按攻击触发弹反，成功眩晕 1.2s | `combat._find_parry_target` |
| 对击失败破绽 | 过早按键进入 12 帧锁定 | `combat.py:147-150` |
| 抢步 / dash | 250ms 冲刺，200ms 无敌，冷却 0.25s | `feel_params.json`、`motion.request_dash` |
| 矮子步 / slide | 400ms 低姿（高 0.9），可过悬空横梁 | `motion.py:44-45,167-175` |
| 二段跳 | 空中再次跳跃，第二段初速为 0.8 倍 | `feel_params.json`、`motion.py:191-194` |
| 土狼时间 / coyote | 离开平台后仍可起跳的 100ms 宽限 | `feel_params.json`、`motion.py:257` |
| 跳跃缓冲 / jump buffer | 落地前 120ms 按跳，落地即起跳 | `feel_params.json`、`motion.request_jump` |
| 命中停顿 / hitstop | 按判定分级冻结 40/70/100ms，满堂彩 120ms | `feel_params.json`、`combat.py:_hitstop_ms`、`app.py:_step` |
| 槌花 / `hit_count` | 短时间内的命中计数，2s 无命中清零 | `combat.py:37`、`feel_params.json` |
| 合拍连段 / `streak` | 连续 perfect/good 次数；off 清零 | `judgement.py:79-83` |
| 鼓劲 / `DrumEnergy` | 疾行、命中、弹反积累的能量槽，满 100 | `energy.py`、`feel_params.json` |
| 满堂彩 / finisher | 鼓劲满即可释放的范围终结技 | `energy.can_finish`、`combat.release_finisher` |
| 跑动帧循环 / `RUN_FRAME_COUNT` | 左右各 24 帧（2 个 12 帧循环），素材自带朝向不翻转，按移动距离 0.30 单位/帧推进 | `assets.py:PLAYER_FILES`、`hud.py:_player_state`、`feel_params.json:run_frame_dist` |

## 四、类与模块

| 名称 | 职责 | 位置 |
| --- | --- | --- |
| `Game` | 运行时装配、主循环、状态与日志 | `app.py:39` |
| `FeelParam` | F2 面板的单行可调参数 | `app.py:24` |
| `Data` | 8 张 JSON 的加载与派生数据（`items.json` 不在这里，走 `items.ITEMS`） | `config.py:44` |
| `InputManager` / `InputFrame` / `Press` | 输入映射与按键音频时间戳 | `inputs.py:56/23/17` |
| `PlayerBody` | 固定步长运动、AABB 碰撞、生命 | `motion.py:43` |
| `Rect` | AABB 矩形与相交测试 | `motion.py:16` |
| `PlayerCombat` | 帧数据战斗、命中、对击、满堂彩 | `combat.py:24` |
| `DrumEnergy` | 鼓劲槽与终结技条件 | `energy.py:13` |
| `Judgement` / `JudgeResult` | 合拍判定与单次结果 | `judgement.py:27/18` |
| `MusicDirector` | 板式、BPM、拍相位、鼓点调度 | `tempo.py:18` |
| `AudioEngine` / `NullAudioEngine` | 音频时钟/混音；无设备降级 | `audio.py:24/134` |
| `Bank` | 程序化锣鼓样本与反馈音库 | `synth.py:114` |
| `Level` / `Enemy` | 关卡几何/敌人列表；巡逻兵状态机 | `level.py` |
| `Zone` / `Gate` | 地图分区（激活范围 + 相机边界）与分区之间的门 | `level.py` |
| `BeatElement` | 按拍开合的节拍地形（`kind` = `platform` / `gate`）；窗口内是「按拍发生的那件事」，鼓门需经 `present_at()` 取反 | `beatgeo.py` |
| `present_at()` | 把「窗口」翻译成「此刻是否存在」；碰撞与渲染只认这一层 | `beatgeo.py` |
| `Switch` / `Breakable` / `BouncePad` | 机关开关（踩到置位）／可破坏墙（吃普通攻击）／弹跳鼓（弹起 4.2 单位） | `level.py` |
| `block_rects` | 水平阻挡集合 = 实心地形 + 未解锁的锁门 + 未破坏的墙 + 闭合鼓门；状态变化时由 `_refresh_block_rects()` 重建 | `level.py` |
| `ItemDB` / `Item` / `Affix` / `Perk` | 装备数据表、单件装备、一条数值词条、一条节奏特效 | `items.py` |
| `Loadout` | 四部位的搭配容器：`stats(hp_ratio)` 汇总并按 `caps` 截断，`perk(hook, ctx)` 返回要追加进事件的字段 | `items.py` |
| `GearStats` | 汇总结果（`atk_mult` / `dr` / `speed_mult` / `energy_gain_mult` / `graze_gain_mult` / `regen_pct` / `capped`），写进 `PlayerBody.gear` | `items.py` |
| `caps` | 词条全身总上限（伤害 +35% / 移速 +12% / 减伤 +25% / 鼓劲 +40% / 擦弹 +80% / 回血 +2%），超了截断并记进 `capped` | `data/items.json` |
| `chest_since_mythic` | 距离上次出绝品开了几箱；满 `pity.chests_per_jue`（6）强制出绝并清零。旧名 `chest_pity`（语义反向） | `profile.py` |
| `profile.json` | 玩家档案（持有 / 搭配 / 曲牌 / 保底），与 `play_records.json` 同目录，原子写 | `profile.py` |
| `Renderer` / `Camera` | 世界与 HUD 绘制；死区 + 指数阻尼、前瞻、边界钳制、动态变焦、世界层震动 | `hud.py`、`data/camera.json` |
| `Assets` | 贴图预加载、缩放/翻转/叠色缓存 | `assets.py:49` |

## 五、工程缩写

| 缩写 | 全称 / 含义 |
| --- | --- |
| ADR-001 | 判定锚点与 BPM 的架构决策记录；四条约定不可随意改 |
| M0 / M1 / M2 / M3 | 里程碑：可玩原型 / 素材接入 / 玩法扩展 / 打磨发布 |
| OQ-1 ~ OQ-4 | 待真人或文化方确认的开放问题（判定窗口、150 BPM、音频成本、移动端操作） |
| PPU / `PIXELS_PER_UNIT` | 每世界单位对应的像素数，运行时为 80 |
| `_MEIPASS` | PyInstaller 单文件程序运行时的临时解包目录 |
| SDL | pygame 底层多媒体库；`SDL_VIDEODRIVER/ SDL_AUDIODRIVER=dummy` 用于无窗口测试 |
| AABB | 轴对齐包围盒，本项目所有实体碰撞均用矩形 |
| HUD | 屏幕上的生命、鼓劲、板式、连段、判定圈等信息层 |
| CSV | 试玩日志格式（`playtest_log.csv` / `playtest_summary.csv`） |
| PyInstaller | 将 Python 工程打包为 Windows exe 的工具 |

## 六、关键数据字段

| 字段 | 含义 |
| --- | --- |
| `schema` | 关卡数据结构版本；`2` 启用 zones/gates/ladders/one_way，缺省按 v1 兼容 |
| `zones[].bounds` | 分区的激活范围（只影响实体冻结，不限制移动） |
| `zones[].cam_bounds` | 分区的相机钳制范围，通常向相邻段外扩形成重叠区 |
| `zones[].checkpoint_x` | 进段复活点；缺省取 `bounds.x + 2` |
| `gates[]` | 分区之间的门：`walk`（已实现）/`locked`（已实现，需 `unlock` 指向的 `switches`）/`door`、`one_way`（仅数据占位） |
| `solids[].kind` | `ground` 实心 / `platform` 单向浮空 / `one_way` 单向平台 / `stone_wall`（另在 `low_walls`） |
| `ladders[]` | 攀爬梯 `{x,y,w,h}`，`y` 为底、`h` 为可攀高度；重叠时按上/下攀爬 |
| `beat_platforms[]` / `beat_gates[]` | 节拍地形：`period_beats` 周期、`opens` 周期内开窗起点、`open_beats` 持续拍数、`lead_beats` 预警提前量、`fade_s` 淡出时长；也兼容 `beats:[1,3]` + `sub` 的按小节写法 |
| `switches[]` | 机关 `{id,x,y,r}`，玩家 AABB 与半径触发区重叠即置位，重开复位 |
| `breakables[]` | 可破坏墙 `{x,y,w,h,hp}`，只吃普通攻击，破后移出 `block_rects` |
| `bounces[]` | 弹跳鼓 `{x,y,w,h,height}`；碰撞顶面必须与地面齐平（`y + h == 地面高度`），否则只能跳上去触发 |
| `items[]` | 装备条目：`id/name/slot/rarity/desc/affixes[]/perk{id,params}`；`icon` 全为 null，运行时用 `_draw_item_icon` 画程序化色牌 |
| `affixes[]` | 一条数值词条 `{stat, value}`；`stat` 必须在 `caps` 的键里，否则加载抛错 |
| `perk.id` | 七条节奏特效之一（`perfect_echo` / `resonance` / `deflect_charge` / `graze_heal` / `dash_shock` / `last_stand` / `tempo_anchor`），同名不叠加取最高 |
| `forbidden_prefixes` | 禁止出现在 `items.json` 的字段名前缀（`perfect_` / `good_` / `assist_` / `judge_` / `bpm` / `beat_`）；`perk.id` 豁免 |
| `drops.chest_weights` | 掉落稀有度权重（素 0.60 / 彩 0.32 / 绝 0.08，和必须为 1） |
| `equipped` / `loadout_hash` | 记录行上的携装标记与搭配短哈希；`equipped=false` 才是净装成绩 |
| `startup_f` / `active_f` / `recovery_f` | 招式三段帧数，按 60fps 换算为秒 |
| `damage` | 招式基础伤害，命中时乘以判定倍率 |
| `next` | 连段下一招 id；`null` 表示结束 |
| 判定倍率 / `GRADE_MULT` | perfect 1.5 / good 1.3 / off 1.0 |
| `judge` | 节拍事件是否为判定点 |
| `inst` | 该拍位触发的乐器列表（咚/匡/才/七/台/嘟/号角） |
| `perfect_rate` / `good_rate` / `off_rate` | 判定分布统计 |
| `mean_dt_ms` / `std_dt_ms` | Δt 均值/标准差，用于 OQ-1 手感评估 |
| `killed_enemies` / `total_enemies` | 已击杀/敌人总数，冒烟测试要求全清 |
