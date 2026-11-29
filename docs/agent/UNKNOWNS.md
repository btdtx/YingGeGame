# 未确认项与风险（UNKNOWNS）

> 只读整理；标注 [确认] 有代码依据 / [推测] 基于命名或结构 / [未知] 未找到。
> 已解决项保留结论，仍开放的问题置顶。

## 一、仍未确认 / 待验证

### U-05 真实音频素材接入路线未确认

- 已确认 `audio.py` / `synth.py` 只做程序化合成与内存样本调度，仓库内没有 `assets/audio/`，也没有读取 wav 的代码。[确认]
- 未知：T3-1 的四档锣鼓录音是否已有外部素材、后续由谁接入及如何与音频时钟对齐。
- 下一步：确认素材归属后，再决定改 `Bank` 还是新增音频文件加载层（不读音频内容）。

### U-08 发布规则与版本标识未确认

- `drumbeat/__init__.py:3` 有 `__version__ = "0.1.0"`，但 `build.ps1` 未把它传入 PyInstaller，exe 文件名/属性不含版本。[确认]
- 未知：团队是否有版本号递增规则、渠道包命名规则或发布检查清单。
- 下一步：向组长/发布负责人确认；当前只能以文件名 `踏鼓M0.exe` 区分。

### U-09 文化参数与判定窗口待外部确认

- 极板 150 BPM 上限待非遗传承人试听确认（OQ-2）。[确认]
- 判定窗口已于 2026-10-29 按难度调整放宽：perfect ±40ms、good ±80ms→**±200ms**（`feel_params.json` 的 `good_ms` 80→200）；满堂彩释放门槛由「连段 ≥4」改为「鼓劲满即可」（`streak_required` 4→0）。此项为小组明确的难度调整决策，见 ADR-001 的 D5。[确认]
- `good_ms=200` 已由小组确认「不过宽」，作为正式难度基准保留，不再待 OQ-1 复核回滚。[确认]
- 遗留漂移：`assist_window_ms=120`（节奏辅助窗口）仍为历史值，已小于放宽后的普通 good 窗口 200ms；但该辅助系统（`assist_enabled`）当前无赋值入口、恒为 `False`（见 U-04），故不影响运行，留待启用辅助模式时再定值。

### U-10 出图单位与角色缩放基准（已确认，2026-10-23）

- 确认基准：运行时 `PIXELS_PER_UNIT = 80`；角色屏幕高约 149px；玩家素材统一按 1/6 缩放。
- 说明：`40px/单位` 作为历史出图规格不再作为运行时基准；现有 `charge/jump/death` 的 1/3 缩放属于历史遗留，需在 T4-3 统一到 1/6。
- 结论：T4-3 的“缩放基准”阻塞解除；画布像素尺寸仍由 T4-3 按 149px 角色高确定。

### U-11 T4-2 视觉验收未通过：远景层与中景场景气质冲突

- 尝试：启用 `far_1..4` 并移除镜像中景 `mid` 后，场景从祠堂街景变成水乡村落/海滩，用户明确否决“场景切换”。[确认]
- 回退：`PARALLAX_LAYERS` 已恢复 `cloud1 + mid`；回退后 `t000/t002/t004/t006` 与 `t4_2_before` 基线 SHA256 完全一致。[确认]
- 技术保留：`_prep_layer` 对 `far*` 保留整幅画布、不做 `get_bounding_rect` 裁剪的分支保留，等待另案复用。[确认]
- 现有素材限制：保留中景时，far 层内容位于中景不透明区域，几乎不可见；把 far 层抬到天空区域又会出现浮空硬边。[确认]
- **已解决（另案 A 的落地）**：选 `远景层_1`（青绿山峦，与祠堂风格一致）作 `far`，用 `top` 锚点 0.06 定位到屋顶上方天空带，scale 0.55、雾 0.45，底部被云层自然遮住无浮空硬边；`远景层_3`（海滩）仍不启用。`_prep_layer` 裁剪分支复用，`far*` 保留整幅画布。视觉验收通过（`docs/screenshots/parallax_experiment2.png`）。
- 性能约束：远景带雾大图随 Boss 变焦缩放会在跨档时重烘焙，实测 30ms+ 卡顿；元组第 8 位 `lock_zoom=True` 锁定焦距后只做视差滚动，稳态帧时降到 10ms 级。

### U-12 玩家动作帧数与现有数据/播放逻辑的冲突

- `dive` 的 `active_f="until_land"` 没有固定帧数；《待完成清单》写“28 帧”，但 startup 10 + recovery 18 已经等于 28，active 没有帧位。需要确认 active 循环帧数与播放规则。
- `parry` 在 `frame_data.json` 有 22 帧，但 `PlayerCombat.press_attack` 的对击分支不启动 `parry` 攻击，当前 HUD 也不会播放；生成后可能闲置，需 T2-3 先接表现。
- `finisher` 在《待完成清单》写 8 帧，但 `feel_params.finisher_duration_ms = 2000`；8 帧不足以覆盖 2 秒演出，需要确认慢放/停留/循环策略。

## 二、已确认并关闭

| 编号 | 结论 |
| --- | --- |
| U-00 | `ENTRYPOINTS.md` 已创建，入口链为 `run.py → app.main → Game.run`。[确认] |
| U-01 | `level.py` 与 `level_segment.json` 已读；只有一种 `Enemy` 巡逻兵，`spec["type"]` 未被分派，第二种敌人/Boss 当前不存在。[确认] |
| U-02 | `hud.py` 已读；`Renderer` 负责相机、视差、角色/敌人、HUD 与面板；`Assets` 在 `Renderer.__init__` 创建并预加载。[确认] |
| U-03 | 5 张 JSON 均已读；`tempo_layers.json` 的 `min_speed/max_speed` 与 `crossfade_ms` 未被 `tempo.py` 使用，换板阈值硬编码 4.0/8.0。[确认] |
| U-04 | `assist_enabled` / `mobile` 只存在于 `judgement.py:36-37`，全仓无赋值入口，当前恒为 `False`；属未启用的预留分支，不是缺陷。[确认] |
| U-06 | `hud._player_state` 当前：攻击用 `charge.png`；站立用 11.25 的 `idle`/`idle_l` 4 帧循环；跑动与滑行按 facing 取 `run`/`run_l`（各 24 帧、位移驱动，滑行另加 0.55 纵向缩放）；下蹲用 `crouch`/`crouch_l`；敌人 `stun` 用 `block`、死亡用 `defeat_0..2`；无逐招式帧动画。[确认] |
| U-07 | `PARALLAX_LAYERS` 当前为 `far`（远景层_1，锁定焦距、带雾）+ `cloud1` + `mid`；`FOREGROUND_LAYER` 仅 `fore`；`cloud2`、`fore_2..4`、`far2..4` 仍未使用；`win/win_alt/lose` 未被 HUD 使用；`pixels_per_unit`、`break_wall`、`frame_data.parry` 未被逻辑/表现层消费。[确认] |
| U-08 | U-01 为批次 1–4 历史结论：第一关最终首领「灯笼魇」现已实现（`boss.py`/`fireball.py`/`boss_lantern.json`/36 帧素材），含三阶段、破灯、火球反弹、落地销毁、擦弹/受击鼓劲与两层暗化，详见 `BOSS_SYSTEM.md`。剩余未知：Boss 结算未用 `win/lose.png`、无独立 Boss 音乐、无破灯教学关。[确认/部分待办] |
| U-09 | 关卡 v2（`level_m1.json`）已落地：3 zone、1 道 walk + 1 道 locked 门、1 部木梯、4 层 one_way、1 组 `beat_platform`、1 道 `beat_gate`、1 个 `switch`、1 面 `breakable`、1 面 `bounce`。`zones[].bg`（视差系数覆写）与 `zones[].music`（换板参考）已被解析但**尚未被渲染/音乐消费**；垂直镜头未实现，可站立高度上限约 3.4 单位（再高会顶到 HUD 安全区）。[确认/待办] |
| U-10 | Phase 2 遗留：`pulse_spike`（随拍伸缩地刺）未实现；`bounce` 的「必须借助它才能上去的楼层」在当前无垂直镜头下无处安放（可站立面最高 3.4，而 3.5–5.0 档需要垂直镜头），暂时只作为屋顶的机动/够高手段；`beat_*` 的窗口参数尚未经过真人试玩调参（当前 踏板 4 拍周期开 3 拍、鼓门 4 拍周期开 2 拍）。[待办] |
| U-11 | Phase 3 装备已落地，但下面几项仍是设计值、未经真人验证：①20 件装备的数值与词条范围只做过「全身最优不超 cap」的纸面自检，没有实战手感确认；②`caps` 是否过宽（伤害 +35% 相当于把三阶段压掉多少）未实测；③7 条特效里 `resonance` / `dash_shock` / `deflect_charge` 只说「击退 / 范围伤害 / 延长眩晕」，这三者的具体手感（击退距离、范围 2.2 单位是否过大、眩晕 +0.3s 是否让 Boss 僵直过长）未调；④掉落 60/32/8 与 6 箱保底未做长期期望验算（一关 1 件、20 件池子，集齐需要多少局）。[待办] |
| U-12 | 装备图标仍是**程序化色牌 + 部位汉字**（`_draw_item_icon`），`items.json` 的 `icon` 字段全为 null 且无人读取。20 件装备的美术素材未产出；素材到位后要改 `_draw_item_icon` 并让 `icon` 参与加载校验。[待办] |
| U-13 | 装备的「持有 / 已穿」状态只在行装页可见，**局内 HUD 不显示当前搭配**，通关结算只提示「获得 XX」与「携装通关」。是否需要在暂停面板加一栏，待可玩性验收后再定。[待办] |

## 三、风险清单

1. **无 CI**：仓库无 `.github/` 或任何流水线；合并/发布前只能本地跑 `python tools/smoke_test.py`。[确认]
2. **素材流程不可复现**：`art-source/picture → assets` 的脚本未入库，只有 `manifest.json` 记录参数；`build_assets.py` 尚未实现。[确认]
3. **素材缩放不一致**：玩家跑动已统一到 176×176 画布、角色高 149 px（`make_run_frames.py` 按 `TARGET_HEIGHT` 归一），但 `charge/jump/death/待机` 等仍沿用各自缩放比例（`charge` 约 131px），切换状态时角色高度会轻微跳变。[确认]
4. **配置字段漂移**：`crossfade_ms`、`min_speed/max_speed`、`cancel_window_f`、`cancel_window_pct`、`break_wall` 等字段存在于 JSON 但未被代码读取，调参可能“改了没效果”。[确认]
5. **关卡 schema 双版本共存**：`level_segment.json` 仍为 v1（无 zones），`level_m1.json` 为 v2；`Level` 内所有分区逻辑都要保留「无 zones 时退化为单区」的兼容分支，改动时不能只测 M1-1。[确认]
6. **表现层状态映射硬编码**：攻击动作都显示 `charge.png`，站立/跑动/下蹲各自映射到固定素材键（现站立已有独立 4 帧、跑动已有左右各 24 帧），敌人受击为整帧闪白；新增素材仍需在 `assets.py` 登记并改 `hud.py` 才会生效。[确认]
7. **版本与发布**：`0.1.0` 未嵌入 exe；无签名、安装包、渠道包或热更新机制。[确认]
8. **无设置持久化/本地化/网络/Mod/DLC**：F2 改动只在内存，中文文案硬编码在 `app.py` / `hud.py` / `data/items.json`。装备档案 `profile.json` 已是正式存档，但**只有装备与保底计数**，不含设置项。[确认]
9. **文档重复维护**：`AGENTS.md` 的“高风险区”摘录自本文件；新增或变更风险时需同步两处，否则新 Agent 会读到过期条目。[确认]
