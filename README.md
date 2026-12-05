# 踏鼓 / Project Drumbeat

**英歌舞主题横版动作闯关游戏** —— 潮汕英歌舞非遗数字化传承与创新实践（第 8 小组）

> 一句话：一款「跟着锣鼓鼓点打」的横版闯关游戏。鼓点是节拍器，合拍是伤害倍率。

---

## 画面预览

实际运行截图（由 `drumbeat-m0/tools/preview.py` 无窗口渲染生成）：

![起始赛段](docs/screenshots/01_start.png)

![中段战斗](docs/screenshots/02_combat.png)

![收阵结算](docs/screenshots/03_cleared.png)

> 画面分层：已启用 `far`（青绿山峦远景，带大气透视雾）置于天空与中景之间；海滩风格的 `远景层_3` 因场景气质冲突未启用（见 `docs/agent/UNKNOWNS.md` U-11）。提示词与接入方法见 `docs/视差背景提示词指南.md`。

---

## 一、项目简介

玩家扮演英歌队的槌手，踩着锣鼓鼓点一路巡游、挥槌破阵。游戏把「英歌舞的节奏感」翻译成可上手的操作：踩准判定点出招，伤害倍率更高；踩不准仍保留音效与判定反馈，但空挥不给伤害。

设计四条支柱：

- **鼓点驱动**：音频时钟是唯一时间基准，帧率波动不影响判定结果
- **合拍即爽点**：踩准判定点出招有明确倍率与即时反馈
- **跑打无缝**：跑酷态与战斗态共享同一套位移参数，切换不重置速度
- **文化不失真**：动作、鼓点、场景均能在潮汕英歌中找到依据

当前进度：**M0 可玩原型已完成并验证通过**（单赛段可通关、合拍判定跑在音频时钟上），像素素材包已处理并落位，下一步按《游戏策划案》的 M1 开始接入素材。

---

## 二、目录结构

```
TRAE_WORK_data_YingGe/
├─ drumbeat-m0/                 游戏工程（Python + pygame）
│  ├─ run.py                    开发运行入口
│  ├─ build.ps1                 PyInstaller 打包脚本
│  ├─ 踏鼓M0.spec               PyInstaller 规格文件
│  ├─ drumbeat/                 游戏代码包
│  │  ├─ app.py                 主循环与运行时装配（含调试/手感面板、日志导出）
│  │  ├─ audio.py               音频时钟与混音引擎（含无设备降级）
│  │  ├─ synth.py               程序化锣鼓合成（六件乐器 + 反馈音）
│  │  ├─ tempo.py               分层离散换板与鼓点前瞻调度
│  │  ├─ judgement.py           合拍判定核心（按键帧锚点）
│  │  ├─ motion.py              固定步长运动与 AABB 碰撞
│  │  ├─ combat.py              帧数据战斗状态机与对击弹反
│  │  ├─ energy.py              鼓劲槽与满堂彩
│  │  ├─ level.py               关卡分区、地形、障碍、机关与敌人
│  │  ├─ beatgeo.py            节拍联动地形（按拍实体化 / 开合 / 预警 / 淡出）
│  │  ├─ items.py              装备词条表、Loadout 汇总与 cap 截断、掉落抽奖
│  │  ├─ profile.py            玩家档案（持有 / 搭配 / 保底计数，原子写 + 迁移）
│  │  ├─ inputs.py              统一输入抽象层
│  │  ├─ hud.py                 渲染、HUD、节拍可视化、调试/手感面板
│  │  ├─ config.py              数据加载与全局常量
│  │  └─ data/                  10 张数据表（JSON）
│  ├─ assets/                   像素素材（角色/敌人/环境/UI）
│  │  ├─ characters/player/     玩家：atk_00..59（左向攻击 60 帧，三段连招）、run_r_0..23 / run_l_0..23（左右跑动各 24 帧）、idle、crouch、charge、jump、death
│  │  ├─ characters/enemy/      敌人：idle、walk、attack1、attack2、block、defeat_0..2
│  │  ├─ environment/           天空、云朵、远景层、前景层、ground_tile、level_map
│  │  ├─ ui/                    胜负结算图
│  │  └─ manifest.json          素材清单（尺寸、抠图色、缩放倍率、调色板）
│  └─ tools/
│     ├─ smoke_test.py         无窗口冒烟测试（核心链路 + 面板自检）
│     └─ preview.py            渲染预览：无窗口跑一段并存 PNG，便于验收美术与镜头
├─ docs/                        全部文档
│  ├─ 策划案/                    游戏策划案（md / json / docx）、豆包像素提示词套件、第 8 小组策划案
│  ├─ 设计文档/                  详细设计文档、合拍判定与节拍表、ADR-001、英歌融合方案、早期玩法设计
│  ├─ 进度与验收/                项目进度.md、M0 任务清单、M0 开发状态、美术素材需求清单
│  └─ screenshots/              画面预览截图（README 展示用，可由 preview.py 重新生成）
├─ art-source/picture/          原始素材包（AI 生成，品红底，体积过大不入库）
├─ archive/                     历史归档（初版横版跑酷策划案、原稿备份）
├─ tools/                       离线工具（美术处理 / 文档构建，均不进游戏包）
│  ├─ art/                      美术处理：抠图、分帧、锚点对齐（make_*_frames.py、refine_edges.py）
│  └─ docsbuild/                文档构建（md2docx.js / build_ppt.js + package.json）
```

---

## 三、快速开始

### 1. 环境准备

需要 Python 3.10 或以上。仓库根目录已提供锁定版本的依赖清单：

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux / macOS:      source .venv/bin/activate
python -m pip install -r requirements.txt
```

> 四个依赖：`pygame` 渲染与输入、`numpy` 帧处理、`sounddevice` 音频时钟、`Pillow` 供图像验收脚本读取帧素材。没有音频设备时游戏会自动降级到静音时钟，判定照常运行。打包 exe 时再装 `requirements-dev.txt`（追加 PyInstaller）。

### 2. 运行游戏

```bash
cd drumbeat-m0
python run.py
```

存档（`profile.json` / `play_records.json`）写在运行目录下。若装在只读位置，可设 `DRUMBEAT_SAVE_DIR` 指向可写目录。跑无窗口测试时另设 `DRUMBEAT_NULL_AUDIO=1`，避免真实音频占用并防止测试污染玩家存档。

### 3. 手势控制模式（可选，需要摄像头）

用摄像头隔空操作：**右手向右移＝往右走，左手向左移＝往左走，手回中间＝停，双手上扬＝起跳，单手（或双手）向下压＝下蹲，单手握拳＝出槌，双手握拳＝满堂彩**；走位与出招可以并发（边走边出槌）。

```bash
# 一次性装手势依赖（比键盘模式多 mediapipe / opencv / matplotlib）
.venv\Scripts\python.exe -m pip install -r requirements-pose.txt

# 启动（二选一）
双击 启动手势模式.bat
cd drumbeat-m0 && python run.py --pose
```

游戏里按 `F5` 也能随时开关手势模式。启动后会弹出一个标定预览窗：竖线是 `walk_offset_px` 的起走阈值和 `walk_rearm_px` 的回中阈值，十字是静息原点——阈值不合适时**看这个窗调 `drumbeat/data/gesture_params.json`**，不用猜。手不在画面里时预览窗会亮红框，游戏下沿也会提示。

- 手势参数：`drumbeat/data/gesture_params.json`（阈值、确认窗、蹲的按住/切换模式等）
- 轨迹回看：`python tools/gesture_trace.py`，把 `logs/gesture-*.jsonl` 画成 dx/dy 时序图并标出触发点
- 离线验收：`python tools/gesture_test.py`（映射）、`python tools/pose_bridge_test.py`（注入链路）
- 详细设计与契约见 `docs/agent/GESTURE_INPUT.md`

### 4. 冒烟测试（不开窗口，速验核心链路）

```bash
cd drumbeat-m0
python tools/smoke_test.py
```

它会用合成音频时钟 + 会看路的机器人跑完整个赛段，并自检渲染与面板，最后打印 `SMOKE: PASS`。验证标准：赛段通关、敌人全清、完美率 ≥75%、Δt 均值绝对值 ≤30ms、面板无异常。

### 5. 打包为可直接运行的 exe

```bash
cd drumbeat-m0
powershell -ExecutionPolicy Bypass -File build.ps1
```

产物在 `drumbeat-m0/dist/`。

> **打包注意**：本机 `pyinstaller` 命令可能指向另一个未安装 sounddevice 的 Python 环境，导致打出的 exe 无声。`build.ps1` 已固化为 `python -m PyInstaller` 并显式加 `--collect-all sounddevice`，请勿手改这一行。

---

## 四、操作说明

- `A` / `D` —— 左右移动
- `空格` —— 跳跃（支持二段跳）
- `J` —— 攻击（**合拍判定的锚点按键**）
- `L` 或 `Shift` —— 抢步
- `S` —— 下蹲；`S+J` —— 蹲姿挥槌（击飞小怪）；地面石墙需跳跃通过
- `F` —— 满堂彩（鼓劲满时可用）
- `F1` —— 判定调试面板（Δt / 判定等级 / 连段 / BPM / 拍相位 / 音频延迟）
- `F2` —— 手感参数面板（↑↓ 选择，←→ 调整，实时生效）
- `F3` —— 显示/隐藏帮助
- `F4` —— 跟拍引导开关（下沿细条提前 120ms 闪烁提示下一拍；仅手势模式绘制）
- `F5` —— 手势控制开关（摄像头）
- `F6` —— 手势原点归中（把手放回自然位后按，当前手位即「中间」）
- `P` 暂停 / `R` 重开
- `1` `2` `3` `4` —— 强制切换板式（慢板 / 中板 / 快板 / 极板）
- `ESC` —— 返回菜单（在子界面先返回；游戏中只返回菜单，不会退出游戏）
- **退出游戏只能点窗口关闭按钮**（关窗时自动导出试玩日志并保存本局记录）

---

## 五、数据表（改数值不改代码）

所有数值都在 `drumbeat/data/` 下的 JSON 里，调平衡不用碰代码：

| 文件 | 内容 |
| --- | --- |
| `feel_params.json` | 手感参数：运动、辅助、战斗、判定窗口、鼓劲槽 |
| `tempo_layers.json` | 四档板式定义与分层离散切换规则 |
| `beat_tables.json` | 各板式的锣鼓事件表与判定点位置 |
| `frame_data.json` | 招式帧数据（startup / active / recovery / 取消窗口），以及每招的 `anim` 帧区间（指向 `atk_NN.png`）与 `dive` 的落地 AOE 参数 |
| `level_segment.json` | 关卡布局（地面、平台、陷阱、地面石墙、敌人）— v1 单段 |
| `levels.json` | 关卡索引（id / 名称 / 文件 / 是否解锁） |
| `level_m1.json` | M1-1 三段关卡：zones / gates / ladders / one_way，以及 beat_platforms / beat_gates / switches / breakables / bounces |
| `camera.json` | 镜头参数（死区、阻尼、前瞻、变焦档位、分区过渡时长） |
| `items.json` | 20 件装备（词条 / 特效 / 描述）、词条总上限 `caps`、掉落权重与 6 箱保底 |

关键约定（来自 ADR-001，勿随意改）：

- 判定锚点固定为**按键帧**，判定反馈在按键帧立即触发；伤害倍率只在攻击实际命中时结算
- 板式 BPM：慢板 90 / 中板 110 / 快板 140 / **极板 150**（上限 150，待非遗传承人确认）
- 板式**分层离散切换**，只在小节边界换板，层内允许 ±8% 微调
- 判定点固定落在每小节的**第 1、3 拍**

---

## 六、美术素材

### 1. 风格规范

- **像素风**（16-bit 取向）：清晰像素块 + 硬边描边，无抗锯齿、无模糊
- 角色与背景均来自 AI 生成（豆包 Seedream），提示词见 `docs/策划案/project-drumbeat-doubao-pixel-prompt-kit.md`
- 调色板锁定 24–32 色，主色：英歌红 `#D11430`、粉白 `#FBEFF3`、金 `#D4A017`、夜蓝 `#12203A`、青绿 `#2E7D6B`
- 渲染尺度建议：`PIXELS_PER_UNIT = 80`，屏幕 1280×720，可见世界 16×9 单位，角色高约 **149px**

### 2. 抠图规则（重要）

原始素材是**品红底**（`#FF00FF`；部分经 JPEG 压缩后偏玫红 `#E00060`）。抠图必须遵守：

- 用**边界泛洪填充**：只删除与画面边缘连通的底色，再清除被角色包围的残余
- 清除残余按「B 通道远大于 G 通道」判定，**不要用全局色阈值**
- **背景层不做粉色清除**：天空的粉霞、建筑的粉墙是画作本身，误删会挖出空洞
- **`level_map`（完整关卡地图）是整幅全景图、没有品红底**：它只能「从上方边缘泛洪、并收紧容差」去掉天空；若从四边全部泛洪，会把下方广场砖栏的灰蓝色像素一并误删，在游戏里变成透出天空底色的空洞
- 角色红色戏服 `#D11430`（B 通道低）不会被上述规则误伤

### 3. 缩放与对齐规则

- 同族素材必须用**同一整数倍**下采样，保证比例一致（否则跪姿、倒地帧会被放大）：
  玩家 1/6、敌人 1/10
- 只做「朝右」方向，程序按 `facing` 水平翻转
- 角色以**脚底中心**为原点对齐地面，画布底部居中
- 统一 PNG-32 透明底

### 4. 命名规范（新素材请遵守）

- 玩家：`characters/player/<state>[_帧序号].png`（state 用 `idle` / `run` / `jump` / `attack` / `parry` / `slide` / `hurt` / `death`）
- 敌人：`characters/enemy/<state>[_帧序号].png`
- 环境：`environment/<层名>.png`（建议后续统一改为 ASCII 名，如 `sky.png` / `cloud_1.png` / `far_1.png` / `fore_1.png`）
- UI：`ui/<名称>.png`

### 5. 素材缺口（用提示词套件补齐）

| 类别 | 缺什么 |
| --- | --- |
| 玩家动作 | idle、挥槌三段、凌空挥槌两段、劈山、对击、矮子步、抢步、受击、满堂彩 |
| 场景道具 | 尖刺、悬空横梁、单向平台、坑洞边缘、收阵门楼 |
| HUD | 判定圈、4 拍鼓面图标、生命/鼓劲槽框、判定图章、满堂彩就绪图标 |
| 关卡与音频 | L2/L3 背景层、Boss 与远程鼓师、四档板式锣鼓循环、反馈音 |

已有素材的预览图：`assets/_preview_player.png`、`_preview_enemy.png`、`_preview_ui.png`。

---

## 七、玩法系统摘要

- **合拍判定**：按键帧锚点，完美 ±40ms / 合拍 ±200ms，由音频时钟驱动
- **锣鼓板式**：慢板 90 / 中板 110 / 快板 140 / 极板 150 BPM，仅在小节边界换板
- **运动手感**：固定步长 1/120s；疾行、腾跃、二段跳、抢步、矮子步
- **帧数据战斗**：挥槌三段、凌空挥槌两段、劈山、对击；取消窗口在 recovery 后 40%
- **攻击动作（60 帧实测素材）**：一段突刺 / 二段过顶劈砸 / 三段前踢，`frame_data.json` 的 `anim` 给每招三段各自的源帧区间，渲染层按段内进度取帧——**active 的起始帧就是命中帧**，画面砸中与判定生效永远同一帧。步法、下蹲、劈山、对击复用同素材的不同段
- **表现抖动（判定无关）**：每一刀重抽一次动画播放速率（±4%）与命中顿帧时长（±8ms）。判定档位、起手/后摇帧数、完美窗口一律固定，参数在 `feel_params.json` 的 `anim` 段，设 0 即关闭
- **对击弹反**：敌人命中前 100ms 内按攻击触发，成功硬直并加鼓劲
- **鼓劲槽与满堂彩**：疾行、命中、合拍倍率、弹反叠加；满槽即可释放
- **陷阱**：伸缩地刺（普通地刺整图上下位移，伸出阶段伤害）+ 地面炸弹（靠近触发引信→爆炸→烟尘，爆炸击飞）；参数见 `level_segment.json` 的 `trap_tuning`
- **分区地图（v2）**：一关分 3 段（广场 / 窄巷 / 屋顶），非活动段的敌人与炸弹冻结；过门相机边界 0.2s 插值，不硬切
- **垂直地形**：`one_way` 单向平台（从上方可站、下方可穿）+ 木梯攀爬（上/下移动、跳跃跃离）；M1-1 窄巷必须抓梯越过深坑
- **节拍地形（Phase 2）**：`beat_platform` 按拍实体化、`beat_gate` 按拍开合；时钟取自 `MusicDirector.beat_pos`，关闭前 2 拍预警、结束后 0.12s 淡出，开合窗口按 150 BPM 校验不低于 250ms
- **机关三件套**：`switch` 踩到即置位 → 解锁 `gate locked`；`breakable` 石墙吃普通攻击（hp 36，3 下碎）；`bounce` 弹跳鼓把玩家弹起 4.2 单位
- **装备与行装（Phase 3）**：四部位（兵器 / 头饰 / 腰饰 / 鼓槌）× 三档稀有度（素 60% / 彩 32% / 绝 8%），20 件起步；数值词条按 `items.json.caps` 硬截断（伤害 +35% / 移速 +12% / 减伤 +25% …），7 条节奏特效同名不叠加。主菜单「行装」页换装，右侧逐条对比；通关必得 1 件，第 6 箱保底出绝
- **装备不进判定**：`items.json` 里写 `perfect_ms` / `judge_*` / `bpm` 之类的字段会被直接拒绝加载；唯一的擦边是 `tempo_anchor`（脱拍不掉连击），档位与合拍率统计不动
- **净装 / 携装分榜**：记录榜默认停在「净装」（空装备栏的成绩，才可横向比较），「携装」栏收全量并给带装备的记录标「携装」

---

## 八、开发方式（AI 协作纪律）

本工程采用 **Trae + AI 模型辅助编程**，请遵守四条纪律：

1. **一次只提一个明确目标**，不要一次提一堆需求
2. **优先改 JSON 数据表**，代码改动尽量小，降低回归风险
3. 涉及美术时，**先给素材文件名与规格**，再让 AI 写贴图加载层
4. **每次改动后必须实跑一次并记录**，避免「看起来改好了、其实没跑通」

小循环：描述需求 → 让 AI 改代码/数据 → 本地实跑 → 记录问题 → 让 AI 修复 → 再运行验证。

---

## 九、常见问题

- **运行报 `ModuleNotFoundError: No module named 'pygame'`？** 说明 `python` 解析到的环境没装 pygame（本机就是这种情况：`python` 命令指向未装依赖的环境，只有 `C:\Pychram\Python云烟\python.exe` 装了）。两种解法：
  1. **双击项目根目录的 `启动游戏.bat`** —— 一键启动：自动探测含 pygame 的 `.venv`，切到 `drumbeat-m0` 后运行 `run.py`，最省事；
  2. 或双击 `drumbeat-m0/run.bat`（效果相同，需从子目录启动）；
  3. 或手动用完整路径运行：`"C:\Pychram\Python云烟\python.exe" run.py`。

  根本解法是给常用环境装上依赖：`python -m pip install pygame numpy sounddevice pyinstaller`。
- **没有声音？** 音频设备不可用时会自动降级为 `NullAudioEngine`（判定仍可跑通，仅无声音）。若打包后无声，见第三节的「打包注意」。
- **想快速自动跑一遍？** 设置环境变量 `DRUMBEAT_SMOKE_FRAMES=600`，游戏会跑 600 帧后自动退出并导出日志。
- **跑测试会不会改我的存档？** 不会。`tools/*.py` 统一把存档目录重定向到系统临时目录（`DRUMBEAT_SAVE_DIR`）、音频走静音引擎（`DRUMBEAT_NULL_AUDIO`），测试跑通关也不会往你的 `profile.json` 里发装备或往排行榜写假成绩。
- **试玩数据在哪？** 退出后在 exe / 工程目录生成 `playtest_log.csv`（逐条判定）与 `playtest_summary.csv`（判定分布、Δt 均值、音频引擎状态）。
- **游玩记录和排行榜在哪？** 主菜单「记录榜」里查看；数据文件是运行目录下的 `play_records.json`，每局结束（通关、阵亡、Esc 返回菜单、关窗）自动追加日期 / 开局时间 / 结束时间 / 耗时，通关蓝色、未通关红色。排行榜按本关通关耗时取前三，显示金 / 银 / 铜；下方另列个人最快 / 第二 / 第三。榜面分「净装 / 携装」两栏（默认净装），带装备的记录标「携装」——带装备的成绩不和净装横向比较。
- **装备存在哪？** 运行目录下的 `profile.json`（与 `play_records.json` 同目录）：持有清单、四部位搭配、曲牌、保底计数。删掉它就等于重开一个新档，游戏会自动重建。
- **怎么加关卡？** 在 `drumbeat/data/levels.json` 的 `levels` 数组追加一项（id / name / tempo_span / file / unlocked），关卡数据文件沿用 `level_segment.json` 的 v1 字段即可；主菜单「选择关卡」会自动列出。要做分段/多层，加 `"schema": 2` 与 `zones/gates/ladders`，写法见 `level_m1.json`。
- **想调手感？** 直接开 `F2` 面板边玩边调，或改 `drumbeat/data/feel_params.json`。

---

## 十、相关文档

- 项目进度与问题清单：`docs/进度与验收/项目进度.md`
- 游戏策划案（可读版）：`docs/策划案/project-drumbeat-game-design-proposal.md`
- 游戏策划案（DOCX 版）：`docs/策划案/project-drumbeat-game-design-proposal.docx`
- 游戏策划案（结构化数据版）：`docs/策划案/project-drumbeat-game-design-proposal.json`
- 豆包像素素材提示词套件：`docs/策划案/project-drumbeat-doubao-pixel-prompt-kit.md`
- 第 8 小组课程策划案：`docs/策划案/潮汕英歌舞非遗数字化传承与创新实践_第8小组策划案(1).docx`
- 详细设计文档：`docs/设计文档/project-drumbeat-detailed-design-document.json`
- 合拍判定与节拍表：`docs/设计文档/project-drumbeat-beat-judgement-tables.json`
- 判定锚点与 BPM 决策记录：`docs/设计文档/project-drumbeat-decision-ADR-001.json`
- 复杂地图与道具装备系统方案：`docs/设计文档/地图与装备系统设计方案.md`
- 视差背景提示词指南：`docs/视差背景提示词指南.md`
- M0 任务清单：`docs/进度与验收/project-drumbeat-m0-prototype-tasklist.json`
- M0 开发状态与验证结果：`docs/进度与验收/project-drumbeat-m0-build-status.json`
- 美术素材需求清单：`docs/进度与验收/project-drumbeat-art-asset-manifest.json`

---

## 十一、文档工具（Markdown → DOCX）

策划案以 Markdown 维护，需要提交时导出为 DOCX。转换脚本固化在 `tools/docsbuild/`，改完 md 一条命令即可重新导出。

首次使用先装依赖（Node.js 环境）：

```bash
cd tools/docsbuild
npm install
```

导出：

```bash
cd tools/docsbuild
npm run docx -- ../../docs/策划案/project-drumbeat-game-design-proposal.md ../../docs/策划案/project-drumbeat-game-design-proposal.docx
```

脚本支持多级标题、无序列表（2 空格缩进为二级）、有序列表、表格、代码块、引用与行内 `**粗体**` / `` `代码` ``。版式为 A4、页边距 1 英寸、中文用 Microsoft YaHei，标题带大纲级别（Word 导航窗格可跳章）。

> 说明：`tools/docsbuild/node_modules/` 是本地依赖目录，可随时删除后用 `npm install` 重建，无需提交。

---

## 十二、开发辅助工具

### 1. 渲染预览（无窗口出图）

无窗口跑一段赛段并把画面存成 PNG，用来快速验收美术、镜头与图层效果：

```bash
cd drumbeat-m0
python tools/preview.py preview_out 14
```

会在 `preview_out/` 下按时间点输出 `t000.0.png`（同场景另有 `_debug` / `_feel` 面板版本），以及结算时的 `state_cleared.png`。

镜头与打击感专项：

```bash
python tools/camera_feel_test.py    # 死区 / 前瞻 / 边界 / 变焦 / 震动归零 / HUD 隔离 / 变调
python tools/camera_preview.py      # 出 7 张定点截图到 camera_preview_out/
```

分区地图与机关专项：

```bash
python tools/zone_test.py           # Phase 1：schema v2 / zone 激活 / 过门相机 / one_way / ladder（35 项）
python tools/zone_preview.py        # 出 5 张分区截图到 zone_preview_out/
python tools/beat_geo_test.py       # Phase 2：拍位驱动 / 预警 / 淡出 / 250ms 下限 / 机关 / 破壁 / 弹跳（55 项）
python tools/beat_preview.py        # 出 13 张机关截图到 beat_preview_out/
```

装备与档案专项：

```bash
python tools/items_test.py          # Phase 3：词条汇总 / cap 截断 / 禁用字段 / 保底 6 箱 / 存档迁移 / 双 tab（112 项）
python tools/items_preview.py       # 出 5 张界面截图到 items_preview_out/
```

攻击动作专项：

```bash
python tools/attack_anim_test.py    # 抠图质量 / 帧区间契约 / 阶段推进 / 命中帧对齐 / 抖动范围 / 朝向（33 项）
python tools/attack_preview.py      # 出 9 张截图（三段各自时间轴 + 命中帧 + 连段衔接）到 attack_preview_out/
python ../tools/art/make_attack_frames.py   # 重新从 art-source/hit/hitting_left 生成 60 帧（改素材后跑）
```

### 2. 美术接入现状（M1）

- **视差层顺序**：天空渐变（取色自 `天空.png`）→ 云层 `云朵_2` → 中景 `level_map`（祠堂街景，仅去天空）→ 砖地 `ground_tile` → 角色 / 敌人 → 前景灯笼 `前景层_1`
- **角色与敌人**已改用像素贴图；**缺图自动回退**程序化绘制（把 `assets/` 改名后游戏仍能正常运行、冒烟测试仍 PASS）
- **渲染尺度**：`PIXELS_PER_UNIT = 80`，角色屏幕高约 149px
- 层配置集中在 [hud.py](file:///d:/AI_APP/TRAE_WORK_data_YingGe/drumbeat-m0/drumbeat/hud.py) 顶部的 `PARALLAX_LAYERS` / `FOREGROUND_LAYER`（视差系数、缩放、锚点、平铺间距），改这几个数即可微调构图
- **T4-2 现状**：已启用 `far`（`远景层_1` 青绿山峦）作远景，带雾 0.45、锁定焦距避免 Boss 变焦卡顿；海滩风格的 `远景层_3` 未启用（场景气质冲突）。详见 `docs/视差背景提示词指南.md`
- **想自己做视差层**：见 [视差背景提示词指南](file:///d:/AI_APP/TRAE_WORK_data_YingGe/docs/视差背景提示词指南.md)，含每层可复制的提示词、负面词与接入步骤

### 3. 镜头与打击感

- **镜头**：死区 360×200px（框内走位背景不动），出框后指数阻尼跟随；按朝向提前偏移 200px；相机按地形边界钳制，贴墙不露黑底
- **动态变焦**：常态 1.0x → Boss 登场 1.3x → 战斗 0.88x → 处决 1.45x → 落地后自动回 1.0x，全部在 `data/camera.json` 可调
- **震动**：命中叠加、平方衰减 + 微旋转，结束后归零回正；只作用于世界缓冲，HUD 与面板固定不抖
- **打击反馈**：完美/合拍/脱拍停顿 100/70/40ms（满堂彩 120ms），受击瞬间整帧纯白闪 + 轻微击退，命中音每次随机 ±10% 变速变调
