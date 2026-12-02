# 《踏鼓》资源与构建流水线（ASSET_PIPELINE）

- 分析对象：`E:\chaoshanfeiyi\YingGeGame-main\YingGeGame-main`
- 方式：只读；未执行打包、构建或工程脚本；二进制资源仅记录路径、类型与引用关系，未读取内容。
- 项目技术栈：Python + pygame 自研 2D 框架，无 Unity / Unreal / Godot 工程文件。

## 一、资源目录组织

本项目没有引擎场景、Prefab、蓝图或模型文件；关卡由 JSON 描述，动画由逐帧 PNG + 帧数据表驱动。

| 资源类型 | 位置 | 形式 / 数量 | 说明 |
| --- | --- | --- | --- |
| 场景 | 无场景文件 | 0 | `drumbeat/data/level_segment.json`（v1 单段）与 `level_m1.json`（v2 三段，含机关与节拍地形）分别描述世界、地形、分区、机关与敌人 |
| Prefab / 蓝图 | 无 | 0 | 对象由 `level.py` 的 `Level` / `Enemy` 在运行时构造 |
| 角色贴图 | `drumbeat-m0/assets/characters/player/` | PNG × 130 | `atk_00..59`（攻击 60 帧，原生左向，三段连招）、`run_r_0..23` / `run_l_0..23`（全新跑动，左右各 24 帧）、11.25 待机/下蹲/蹲攻 13 帧、`jump`/`death`、早期 `run_0..5` 与 `charge`（已弃用保留）、3 张预览图 |
| 敌人贴图 | `drumbeat-m0/assets/characters/enemy/` | PNG × 8 | `idle`、`walk`、`attack1`、`attack2`、`block`、`defeat_0..2` |
| 环境贴图 | `drumbeat-m0/assets/environment/` | PNG × 22 | 天空、云朵、远景层、中景、前景层、地面砖；`spike.png`（普通地刺单图，整图上下位移做伸缩）、`bomb_0..4`（炸弹引信/爆炸/烟尘 5 帧）与 `stone_wall`（祠堂石墙） |
| UI 贴图 | `drumbeat-m0/assets/ui/` | PNG × 3 | `win`、`win_alt`、`lose` |
| 模型 | 无 | 0 | 2D 像素游戏，不使用模型文件 |
| 音频 | 无音频文件 | 0 | `synth.py` 运行时程序化合成锣鼓与反馈音 |
| 动画 | 无动画文件 | 0 | 逐帧 PNG + `frame_data.json` 的 startup/active/recovery 时序；每招另用 `anim` 指定三段各自的源帧区间（攻击为 `atk_NN.png`） |
| 资源清单 | `drumbeat-m0/assets/manifest.json` | JSON，95 条 | 素材处理元数据；含 48 条新跑帧（`state`=`run_r`/`run_l`、`facing`、`frame`）；运行时代码不读取 |
| 原始素材 | `art-source/picture/` | 19 PNG + 7 JPEG，约 52.7 MB | 品红底原图，仅供离线重新抠图/分帧，不进运行时；整个 `art-source/` 已移出 git 跟踪 |
| 预览图 | `drumbeat-m0/assets/_preview_*.png` | PNG × 3 | 素材合成预览，不被代码引用 |
| 文档物料 | `docs/screenshots/`、`docs/汇报/` | PNG、PPTX（约 99.6 MB） | 仅文档展示，不参与游戏运行；汇报 PPT 已移出 git 跟踪 |

### 命名规范

- 玩家：`characters/player/<state>[_帧序号].png`；`assets.py` 的逻辑键为 `atk / run / run_l / idle / idle_l / crouch / crouch_atk / air / death`，其中 `atk → atk_00..59`、`air → jump.png`；`atk` 属「原生左向」名单 `LEFT_NATIVE_STATES`，朝右时翻转。[确认]
- 敌人：`characters/enemy/<state>[_帧序号].png`；逻辑键为 `idle / walk / attack1 / attack2 / block / defeat`。[确认]
- 环境：`environment/<层名>.png`，实际文件名为中文（`天空.png`、`云朵_2/3.png`、`远景层_1..4.png`、`level_map.png`、`前景层_1..4.png`、`ground_tile.png`），`assets.py` 用英文键映射。[确认]
- UI：`ui/win.png`、`ui/win_alt.png`、`ui/lose.png`。[确认]
- 规格：28–48px 网格、PNG-32 透明底、只做朝右；同族素材同一整数倍缩放（玩家 1/6、敌人 1/10，见 `manifest.json` 的 `scale_1/` 字段）。[确认]
- 渲染尺度：运行时 `PIXELS_PER_UNIT = 80`（config.py:8），`manifest.json` 的 `recommended_pixels_per_unit` 也是 80；策划提示词套件中的“1 单位 = 40px”与运行时不一致，属历史规格。[确认/未知]

## 二、配置与数据表

| 文件 | 格式 | 关键字段 | 加载入口 | 消费方 |
| --- | --- | --- | --- | --- |
| `drumbeat/data/tempo_layers.json` | JSON | `time_signature`、`bar_beats`、`strong_beats`、`judge_points_per_bar`、`layers[id/name/bpm/drum_hits_per_bar/min_speed/max_speed/manual_only]`、`transition[mode/micro_adjust_pct/crossfade_ms/hysteresis_speed]` | `Data.__init__`（config.py:46） | `tempo.MusicDirector` |
| `drumbeat/data/beat_tables.json` | JSON | `tables.{slow,mid,fast,extreme}.events[beat/sub/inst/judge]`、`notation_legend` | `Data.beat`（config.py:47） | `tempo._schedule` / `Data.events_for` |
| `drumbeat/data/frame_data.json` | JSON | `reference_fps`、`attacks[id/name/startup_f/active_f/recovery_f/damage/cancel_window_f/next]`、**`anim{startup/active/recovery}` 源帧区间**；`dive` 另有 `aoe_radius_units` / `break_wall` | `Data.attacks`（config.py:67） | `combat.PlayerCombat`、`hud.Renderer._attack_frame` |
| `drumbeat/data/feel_params.json` | JSON | `motion`、`assist`、`combat`、`judgement`、`drum_energy` 五组数值 | `Data` 字段（config.py:68-72） | `motion` / `combat` / `judgement` / `energy` / F2 面板 |
| `drumbeat/data/level_segment.json` | JSON | `id/name/tempo_span`、`world`、`solids[kind=ground/platform]`、`hazards`、`low_walls`、`enemies[type/x/patrol_left/patrol_right]`、`trap_tuning`（v1 单段关卡） | `Data.levels`（config.py） | `level.Level` |
| `drumbeat/data/level_m1.json` | JSON | 在 v1 字段上增加 `schema:2`、`zones`、`gates[kind=walk/locked]`、`ladders`、`solids[kind=one_way]`、`boss_trigger_x/boss_spawn_x`；Phase 2 再增 `beat_platforms` / `beat_gates`（`period_beats/opens/open_beats/lead_beats/fade_s`）、`switches`、`breakables`（`hp`）、`bounces`（`height`）（M1-1 三段关卡） | `Data.levels`（config.py） | `level.Level`（节拍部分委托 `beatgeo.py`）/ `Camera` |
| `drumbeat-m0/assets/manifest.json` | JSON | `target_char_height=149`、`recommended_pixels_per_unit=80`、`tolerance=80`、`palette`、`palette_dark`、`assets[source/output/category/native_size/final_size/state/frame/scale_1/]` | 无代码读取 | 仅供人工/素材流程查阅 |
| `drumbeat/data/items.json` | JSON | `caps`（6 个词条总上限）、`forbidden_prefixes`、`perks[id/name/desc/params]`（7 条）、`items[id/name/slot/rarity/desc/affixes[stat,value]/perk{id,params}/icon]`（20 件）、`drops[chest_weights/pity]` | `items.ItemDB`（items.py；模块级 `ITEMS`） | `items.Loadout` / `Game._render_loadout_menu` / `Game._grant_clear_reward` |
| `profile.json`（运行目录生成，非入库） | JSON | `version/currency/owned/equipped/unlocked_levels/chest_since_mythic/updated_at` | `profile.load`（profile.py） | `Game.__init__` / `_set_equipped` / `_grant_clear_reward` |
| `playtest_log.csv` / `playtest_summary.csv` | CSV | 判定记录与汇总指标 | `Game._export_log` 写出（app.py:437） | 人工/外部分析；代码不读回 |

加载入口：`config.py:96` 的模块级 `DATA = Data()` 在所有模块 import 时执行一次，之后整局不重载。开发路径为 `drumbeat/data/`，打包后为 `sys._MEIPASS/drumbeat/data/`。[确认]

## 三、资源加载方式

- **直接文件引用 + 自定义加载器**，没有 Addressables、AssetBundle、资源包或异步流式加载。[确认]
- `Assets.__init__`（assets.py:50）在启动时一次性 `_preload()` 全部角色/敌人/环境/UI 贴图，存入内存字典；按逻辑键查询。[确认]
- 路径由 `asset_dir()`（config.py:24）决定：开发时 `drumbeat-m0/assets`，PyInstaller 打包后 `_MEIPASS/assets`。[确认]
- 缺图回退：文件不存在或 `pygame.image.load` 失败时记录 `None` 并累加 `missing`，不抛异常；由 `hud.py` 改用程序化绘制（具体回退分支未读，标 [推测]）。[确认/推测]
- 远景层在 `_prep_layer` 中保留整幅画布的分支已实现；当前 `PARALLAX_LAYERS` 启用 `far`（`远景层_1` 青绿山峦，top 锚点 0.06、雾 0.45、锁定焦距）。`远景层_3` 海滩风格因 T4-2 场景气质冲突未启用。[确认]
- `manifest.json` 与 `_preview_*.png` 不参与运行时加载。[确认]

## 四、构建与打包

- 构建入口：`drumbeat-m0/build.ps1`，核心命令为 `python -m PyInstaller --onefile --windowed --name "踏鼓M0" ... run.py`（build.ps1:11-21）。[确认]
- 资源打包：`--add-data "drumbeat/data;drumbeat/data"`、`--add-data "assets;assets"`；`--collect-all sounddevice`；排除 `tkinter/matplotlib/PIL/scipy/pandas`。[确认]
- 规格文件：`drumbeat-m0/踏鼓M0.spec` 提供等价的 PyInstaller 配置，但 `build.ps1` 未调用它。[确认]
- 目标平台：仅 Windows 单文件窗口程序，产物 `drumbeat-m0/dist/踏鼓M0.exe`；未做安装包、代码签名或商店渠道配置（spec 中 `codesign_identity=None`）。[确认]
- CI：无。仓库无 `.github/`、`.gitlab-ci.yml`、Jenkinsfile 等流水线配置。[确认]
- 版本号：`drumbeat/__init__.py:3` 定义 `__version__ = "0.1.0"`，但未传入 PyInstaller，exe 文件名不含版本号。[确认]
- 渠道 / SDK：无广告、统计、账号、支付或平台 SDK；唯一可选的运行时第三方为 `sounddevice`。[确认]
- 文档工具链（不参与游戏打包）：`tools/docsbuild/package.json` 的 `npm run docx`（`md2docx.js`）与 `npm run ppt`（`build_ppt.js`）。[确认]

## 五、热更新 / Mod / DLC / 扩展机制

- 无热更新、无 Mod 加载器、无 DLC、无网络更新代码。[确认]
- 扩展方式只有数据驱动：改 `drumbeat/data/*.json`、在 `assets.py` 增加素材键、在 `frame_data.json` 增加招式；没有插件注册或反射扫描。[确认]
- 由于 PyInstaller 使用 `--onefile` 并把 `data`/`assets` 一并嵌入，发布后替换资源或改表必须重新打包；开发环境改文件后重启进程即可生效，无运行时热重载。[确认]

## 六、二进制资源清单（只记录，不读内容）

| 路径 | 类型 / 数量 | 被谁引用 |
| --- | --- | --- |
| `drumbeat-m0/assets/characters/player/*.png` | PNG × 130 | `assets.py` `PLAYER_FILES` → `Assets.player()` → `hud._player_state` / `_attack_frame` |
| `drumbeat-m0/assets/characters/enemy/*.png` | PNG × 8 | `assets.py:23` `ENEMY_FILES` → `Assets.enemy()` → HUD |
| `drumbeat-m0/assets/environment/*.png` | PNG × 19 | `assets.py` `ENV_FILES` → `Assets.env()` → HUD 视差层；`TRAP_FILES` → `Assets.trap()` → `_draw_spikes` / `_draw_obstacle`。`远景层_1` 已启用为 `far`，`远景层_2..4` 未启用（见 U-11） |
| `drumbeat-m0/assets/ui/*.png` | PNG × 3 | `assets.py:46` `UI_FILES`；结算界面尚未接入（见《项目进度》） |
| `drumbeat-m0/assets/_preview_*.png` | PNG × 3 | 无代码引用，素材预览图 |
| `drumbeat-m0/assets/manifest.json` | JSON，约 12 KB | 无代码引用，素材元数据 |
| `art-source/picture/*` | 19 PNG + 7 JPEG，约 52.7 MB | 离线素材源，不进运行时也不入库；仓库内无 `build_assets.py` |
| `art-source/UI/装备/*.md` | Markdown × 1 | 装备清单与 20 件图标 + UI 框体的出图提示词；128×128 规格、配色、命名与接入步骤，见其正文 |
| `docs/screenshots/*.png` | PNG × 3 | README 展示 |
| `docs/汇报/*.pptx` | PPTX × 1，约 99.6 MB | 项目汇报，不参与构建，不入库 |
| 音频 / 模型 / 场景 / Prefab / 蓝图 | 0 | 无 |

## 七、关键缺口与风险

1. 玩家动作素材仅覆盖 run/jump/charge/death；`idle`、挥槌三段、凌空挥槌、劈山、对击、矮子步、抢步、受击、满堂彩均缺（见 README 与《待完成清单》）。[确认]
2. 敌人缺 `hurt` / `stun` 帧；`hurt` 目前用叠色闪红代替。[确认]
3. 障碍物素材已补齐：`art-source/陷阱/普通地刺`（单图，做伸缩）+ `art-source/陷阱/炸弹`（爆炸 5 帧）+ `art-source/路障/石墙.jpeg`，由 `tools/art/make_trap_frames.py` 生成游戏资源。炸弹抠图用 `cutout_bomb()`：先按通用 cutout 保住黑弹体/火光/烟尘，再从边缘 flood fill 剔除被强光冲白的粉色泛光（避免矩形残影）。HUD 部分面板仍为程序化绘制。[确认]
4. 无音频素材，四档锣鼓全部由 `synth.py` 合成。[确认]
5. 素材入库生成脚本齐备：`tools/art/make_1125_frames.py`（11.25 待机/下蹲/蹲攻）、`tools/art/make_trap_frames.py`（地刺/炸弹/石墙）、`tools/art/make_run_frames.py`（全新左右跑动各 24 帧，含玫红渐变底专用抠图与统一锚点）；`art-source/picture` 的早期素材处理脚本仍未入库（`build_assets.py` 未实现）。[确认]
6. `manifest.json` 未被代码读取，修改它不会影响游戏。[确认]
7. 版本号 0.1.0 未写入 exe 元数据，发布物无法从文件名区分版本。[确认]
8. 无 CI，合并/发布前只能依赖本地 `python tools/smoke_test.py` 验收。[确认]

## 八、新增 / 替换一项资源的完整步骤

1. 按命名规范把 PNG 放入 `assets/characters/...`、`assets/environment/` 或 `assets/ui/`。
2. 在 `drumbeat/asssets.py` 对应映射表（`PLAYER_FILES` / `ENEMY_FILES` / `ENV_FILES` / `UI_FILES`）登记文件名。
3. 若涉及新状态，还需在 `hud.py` 的状态选择逻辑中消费该键（当前未读，见 U-06）。
4. 运行 `python tools/smoke_test.py` 确认 `SMOKE: PASS`，再用 `python tools/preview.py preview_out 14` 出图验收。
5. 发布前重新执行 `build.ps1`，确认 `dist/踏鼓M0.exe` 内含新资源。

新增视差背景层的提示词、透明底与无缝平铺要点，见 `docs/视差背景提示词指南.md`（含每层可复制模板与 `PARALLAX_LAYERS` 接入步骤）。
