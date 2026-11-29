# Unity 迁移 · 阶段 0 技术验证步骤

> 目标：在投入正式迁移前，用最小成本验证「Unity 能否跑通动作识别全链路」。
> 这是整个迁移方案的技术前提——如果本阶段失败，后续路线需重新设计。

---

## 零、必读：现有项目状况与两个决策点

### 现有 Python 游戏不是「加个功能」就能迁移

《踏鼓 / Project Drumbeat》是完整可玩的 M0 原型，存在以下**受保护或强耦合**的部分：

| 模块 | 约束 | 迁移含义 |
|---|---|---|
| `judgement.py` + ADR-001 | 四条判定约定不可改（按键帧锚点、150 BPM 上限、小节边界换板、判定点第 1/3 拍） | Unity 必须完整复刻判定数学，否则玩法失真 |
| `audio.AudioEngine.audio_time()` | 判定与输入的唯一时间源，运动固定步长 1/120 | Unity 需重建音频时钟，不能用 `Time.time` 替代 |
| `app.Game` | God Object，装配全部子系统 | 无现成模块可单独搬到 Unity，需按系统拆分重写 |
| 像素素材与 `hud.py` 映射 | 状态→贴图映射写死 | 素材可复用，映射逻辑需重写 |
| 五张 JSON 数据表 | 全局单例 `DATA` | 数据结构可复用，加载层需重写 |

**结论**：Unity 迁移 = 重写游戏逻辑层，仅素材和数值表可复用。请先确认这是你要的，而非「给现有 Python 游戏加动作识别」。

### 决策点 A：33 点姿态模型的 ONNX 来源（已定：官方 BlazePose）

**结论：直接用 Unity 官方提供的 BlazePose 33 点 ONNX 模型，不必退到 17 点。**

此前判断基于「MediaPipe 只有 TFLite，Sentis 只吃 ONNX」，故建议先用 17 点验证。经复核，该前提已被官方消除：

- Unity 官方在 HuggingFace 提供 `unity/inference-engine-blaze-pose`（Apache-2.0），由 tf2onnx 从 MediaPipe BlazePose 转换而来，官方示例完整：`github.com/Unity-Technologies/sentis-samples/tree/main/BlazeDetectionSample/Pose`
- 提供 lite / full / heavy 三种 landmarker 变体，可互换；**无需自己训练、无需自己导出、无需自己写转换脚本**
- 模型规格（官方 README 原文）：
  - 检测器：输入 `(1,224,224,3)`，输出 boxes `(1,2254,12)` + scores `(1,2254,1)`；每个 box 含 4 个头部框值 + 4 个身体关键点（用于旋转对齐）
  - 关键点模型：输入 `(1,256,256,3)`（裁剪并对齐后的人体），输出 `(1,165)` = 33 点 × 5 值（x, y, z, visibility, presence）
  - 两阶段 pipeline：检测器先用 Sentis Functional API 的 `ArgMax` + `IndexSelect` 选最高分框，再按身体关键点算仿射变换裁出人体送关键点模型
- 示例用 compute shader（`BlazeUtils.SampleImageAffine`）填张量，异步 `Awaitable` + `ReadbackAndCloneAsync` 读回；主体逻辑可照搬，异步 API 在本环境需按 1.1 适配为协程 / 同步读回

**17 点路线（YOLOv8-Pose）对比**：单阶段、速度更快，但需自行导出 ONNX（AGPL-3.0 许可需注意）、自行实现 Letterbox + NMS + 关键点解码，社区示例质量参差。**保留为性能兜底方案**：若 33 点两阶段 pipeline 在目标机器上帧率不达标，再切 17 点。

**注意**：此决策只关乎「人体骨架」。英歌槌检测是独立链路（你已选「训练模型检测」），需另训一个 YOLO-Pose 打点模型（槌头 + 握持点 2 个关键点），与人体姿态模型并行运行，两者不要混为一谈。

### 决策点 B：连续动作控制 vs 合拍判定（已分析：分层处理，判定数学不动）

**核心结论：两者其实不冲突，冲突来自把「连续姿态」直接当「离散按键」。分层后各走各的通道。**

先核对事实（不是推测）：
- `feel_params.json`：`perfect_ms=40`、`good_ms=200`、`assist_window_ms=120`、`anchor="keydown"`、`user_offset_ms=0`
- `inputs.py`：`Press(action, audio_time)` 在按键那一刻打时间戳；`InputFrame` 同时有 `held`（持续状态）和 `presses`（离散事件）两个通道
- `judgement.py.judge(audio_time)` 只做一件事：把一个时间戳与最近判定点比差，得出 perfect/good/off
- ADR-001 D1：锚点取**按键帧（起手瞬间）**，明确否决「命中生效帧」——因为招式 startup 100–200ms 会吃掉判定窗口

**关键映射**：视觉动作的「起手瞬间」等价于 keydown；「槌子击中敌人」等价于命中帧，**绝不能**拿它当锚点（那正好犯回 ADR-001 否决的错误）。

**分层方案**：
| 通道 | 视觉数据来源 | 写入位置 | 是否需要判定 |
|---|---|---|---|
| 连续量 | 身体朝向、蹲伏高度、移动方向、蓄力程度 | `InputFrame.held` / `axis_x` | 否，直接映射角色状态 |
| 离散量 | 挥槌起手、起跳、冲刺、满堂彩的**状态转换瞬间** | `InputFrame.presses`（带回溯时间戳） | 是，送入既有 `judge()` |

判定数学、`judgement.py` 的四条约定、good/perfect 窗口**全部不动**，只是 `presses` 的来源从键盘换成视觉。

**真正的难点是延迟与锚点精度**，详见第六节「决策点 B 深度分析」。

---

## 一、阶段 0 环境准备

### 1.1 Unity 版本与项目（环境已确认：团结引擎 1.111.2）

**用户实际环境**（2026-11-28 截图确认）：团结引擎 **1.111.2**，内核 Unity **2022.3.621f1**，个人许可证，安装路径 `D:\Unity\editor\2022.3.621f1\Editor\Tuanjie.exe`，已装 Windows / Web / MiniGame 模块。

**结论：这个环境可以直接用于阶段 0，不必为了官方示例去装 Unity 6。** 依据：

- Unity 中国官方明确说明：团结引擎继承自 Unity 2022 版本，**原生支持 Sentis 推理运行时**，资源商店已有 200+ 适配团结引擎 Sentis 的模型
- `com.unity.sentis` 2.1.x 的最低要求为 Unity 2022.3.11f1，2022.3.621f1 满足
- TJ Codely 官方支持团结引擎，这正好是本环境最合适的执行工具

**唯一需要改的地方**：官方示例 `sentis-samples` 用 Unity 6 的 `Awaitable` + `ReadbackAndCloneAsync` 异步读回。2022.3 / 团结引擎下改为协程（`IEnumerator` + `yield return`）或同步 `ReadbackAndClone`；WebGPU 后端不可用，统一用 `BackendType.GPUCompute`，失败时退 `BackendType.CPU`。两阶段 pipeline 的模型、张量形状、仿射裁剪逻辑均不变。

**备选**：若希望完全照搬官方示例代码不改，可并行安装 Unity 6 LTS（不影响现有团结引擎），但阶段 0 没有必要为此等待。

1. 在团结引擎 Hub 新建 2D Core 项目（模板选 2D Core，避免 3D 渲染管线干扰）
2. 项目名建议 `yingge-unity-poc`，放在 `D:\AI_APP\TRAE_WORK_data_YingGe\` 同级目录

### 1.2 安装 Sentis（团结引擎）

1. 打开 `Window → Package Manager`
2. 点 `+` → **Add package by name**，输入 `com.unity.sentis`，版本选 **2.1.2 或 2.1.3**（2022.3 兼容；最低 2022.3.11f1，本环境满足）
3. 也可在 `Packages/manifest.json` 手动加 `"com.unity.sentis": "2.1.2"`

> 若团结引擎的包管理器中搜不到，走 Unity 中国资源商店（`assetstore.u3d.cn`）的「Sentis / 推理引擎」适配包，或检查 Hub 中该版本是否装了完整模块。**不要**用第三方镜像源的包，避免 API 版本对不上。
> 注意：Unity 6 中该包已改名为 `com.unity.ai.inference`（Inference Engine），本环境用的是 2022.3 内核，仍用 `com.unity.sentis`。

### 1.3 摄像头（DroidCam USB）

1. 手机安装 DroidCam（Android 端）
2. PC 安装 DroidCam 客户端，选 **USB 连接**（不是 WiFi）
3. 用 USB 线连接手机，开启 USB 调试，PC 客户端会出现虚拟摄像头设备
4. 记住设备名，Unity 的 `WebCamTexture.devices` 会列出它

### 1.4 准备 ONNX 姿态模型（官方 BlazePose 33 点，主路线）

**无需自己训练或导出。** 从 Unity 官方仓库下载 .onnx / .sentis 模型文件：

- 模型下载：`huggingface.co/unity/inference-engine-blaze-pose`（Apache-2.0）
- 示例代码：`github.com/Unity-Technologies/sentis-samples/tree/main/BlazeDetectionSample/Pose`
- 需要两个模型：**pose detector**（检测人体框）+ **pose landmarker**（33 点），landmarker 选 lite 起步

下载后放入 `Assets/StreamingAssets/`，用 `ModelLoader.Load()` 加载。关键规格见决策点 A。

**备用路线（17 点 YOLOv8-Pose）**：仅当 33 点性能不达标时使用。在装有 Python 的环境执行：

```bash
pip install ultralytics
yolo export model=yolov8n-pose.pt format=onnx opset=17 simplify=True
```

产物 `yolov8n-pose.onnx`（约 12 MB），输入 640×640×3，输出 17 关键点 + 置信度；后处理需自行实现 Letterbox + NMS + 关键点解码。

---

## 二、阶段 0 实施步骤

### 步骤 1：导入模型

1. 把两个 BlazePose 模型（`pose_detection.onnx` + `pose_landmarks_detector_lite.onnx`）拖入 Unity 的 `Assets/Models/` 目录
2. 选中文件，在 Inspector 确认 `Model Asset` 类型被识别（Sentis 安装成功后会自动识别 .onnx / .sentis）
3. 阶段 0 只需确认两个模型都能被 `ModelLoader.Load()` 加载并各自 `worker.Execute()` 一次；两阶段串联与关键点解析属阶段 1

### 步骤 2：搭建场景

1. 新建空场景 `PosePoc`
2. 创建一个 `RawImage` UI 对象，命名 `CameraView`，用于显示摄像头画面
3. 创建一个空 GameObject，命名 `PoseRunner`，挂载后述脚本

### 步骤 3：编写摄像头读取脚本

新建 `Assets/Scripts/WebcamFeed.cs`：

```csharp
using UnityEngine;
using UnityEngine.UI;

public class WebcamFeed : MonoBehaviour
{
    public RawImage target;
    public int deviceIndex = 0;
    public int width = 640, height = 480, fps = 30;

    public WebCamTexture Cam { get; private set; }
    public Texture2D Frame { get; private set; }

    void Start()
    {
        // 若 DroidCam 不是 0 号设备，打印设备列表后调整 deviceIndex
        foreach (var d in WebCamTexture.devices)
            Debug.Log($"camera: {d.name}");

        Cam = new WebCamTexture(WebCamTexture.devices[deviceIndex].name, width, height, fps);
        target.texture = Cam;
        Cam.Play();
        Frame = new Texture2D(width, height, TextureFormat.RGB24, false);
    }

    // 每帧把摄像头画面读成 Texture2D，供推理使用
    public Texture2D GrabFrame()
    {
        if (!Cam.didUpdateThisFrame) return null;
        Frame.SetPixels(Cam.GetPixels());
        Frame.Apply();
        return Frame;
    }

    void OnDestroy() { if (Cam != null) Cam.Stop(); }
}
```

### 步骤 4：编写推理脚本

新建 `Assets/Scripts/PoseRunner.cs`：

```csharp
using UnityEngine;
using Unity.Sentis;

public class PoseRunner : MonoBehaviour
{
    public ModelAsset detectorAsset;     // pose_detection.onnx
    public ModelAsset landmarkerAsset;   // pose_landmarks_detector_lite.onnx
    public WebcamFeed feed;

    IWorker detector, landmarker;
    TensorFloat detectorInput, landmarkerInput;

    void Start()
    {
        // 团结引擎 2022.3：GPUCompute 失败时退 CPU
        detector = WorkerFactory.CreateWorker(BackendType.GPUCompute, ModelLoader.Load(detectorAsset));
        landmarker = WorkerFactory.CreateWorker(BackendType.GPUCompute, ModelLoader.Load(landmarkerAsset));
        detectorInput = new TensorFloat(new TensorShape(1, 224, 224, 3));
        landmarkerInput = new TensorFloat(new TensorShape(1, 256, 256, 3));
    }

    void Update()
    {
        var frame = feed.GrabFrame();
        if (frame == null) return;

        // TODO 阶段 1：用 TextureConverter / compute shader 把 frame 缩放填充到 detectorInput
        detector.Execute(detectorInput);
        var boxes = detector.PeekOutput("identity") as TensorFloat;   // (1,2254,12)
        var scores = detector.PeekOutput("identity_1") as TensorFloat; // (1,2254,1)
        // TODO 阶段 1：ArgMax + IndexSelect 取最高分框 → 仿射裁剪 256×256 → 填 landmarkerInput

        landmarker.Execute(landmarkerInput);
        var pose = landmarker.PeekOutput() as TensorFloat; // (1,165) = 33×(x,y,z,vis,presence)
    }

    void OnDestroy()
    {
        detector?.Dispose(); landmarker?.Dispose();
        detectorInput?.Dispose(); landmarkerInput?.Dispose();
    }
}
```

> 上述脚本是**骨架示意**：两阶段模型的输入尺寸（224 / 256）与输出形状已按官方规格写对；张量填充、ArgMax/IndexSelect 选框、仿射裁剪和关键点解析属阶段 1。阶段 0 只验证两个模型能加载、`Execute()` 不抛异常。
> **2022.3 适配**：官方示例的 `Awaitable` + `ReadbackAndCloneAsync` 改为协程或同步 `ReadbackAndClone`。
> **输出张量不要用上面的示意名**：官方示例对 detector 用 Functional API（`ArgMax` + `IndexSelect`）适配后，实际是 3 个输出，按序号取——`PeekOutput(0)` 为选中框索引（int）、`PeekOutput(1)` 为分数、`PeekOutput(2)` 为 boxes `(1,1,12)`；landmarker 用 `PeekOutput(0)` 取 `(1,165)`。骨架代码里的 `"identity"` / `"identity_1"` 仅为占位，阶段 0 请以 `worker.PeekOutput(index)` 为准，避免按名字取不到张量。

### 步骤 5：挂载与运行

1. 把 `WebcamFeed` 挂到 `PoseRunner` 对象，拖入 `CameraView` 到 target 字段
2. 把 `pose_detection.onnx` 拖到 `PoseRunner.detectorAsset`，`pose_landmarks_detector_lite.onnx` 拖到 `PoseRunner.landmarkerAsset`
3. 把 `WebcamFeed` 拖到 `PoseRunner.feed`
4. 点击 Play

### 步骤 6：验证清单

| 检查项 | 期望结果 |
|---|---|
| Console 打印摄像头设备名 | 能看到 DroidCam 虚拟摄像头 |
| 摄像头画面显示 | `CameraView` 实时显示手机画面 |
| 模型加载无报错 | 无 `ModelLoader` 或 `WorkerFactory` 异常 |
| `worker.Execute()` 不抛异常 | Console 无 Sentis 错误 |
| 帧率 | 画面流畅，无严重卡顿 |

**阶段 0 通过标准**：模型成功加载 + 推理执行无异常 + 摄像头画面实时显示。满足这三点即可进入阶段 1。

---

## 三、阶段 0 失败时的应对

| 失败现象 | 原因 | 应对 |
|---|---|---|
| 找不到 `com.unity.sentis` | 团结引擎包源未包含或模块不全 | 用 Add package by name；仍无则走 Unity 中国资源商店适配包，勿用第三方镜像 |
| 官方示例代码 `Awaitable` 编译报错 | Unity 6 API 在 2022.3 不存在 | 改为协程 / 同步 `ReadbackAndClone`（见 1.1） |
| 官方模型报算子不支持 | 模型与 Sentis 版本不匹配 | 先确认装的是 2.1.2+；本环境 2022.3.621f1 应满足，不适于 self-export 的 opset 问题 |
| GPUCompute 后端报错 | 显卡/驱动不支持 | 改用 `BackendType.CPU` |
| 摄像头黑屏 | DroidCam 设备索引不对 | 看 Console 设备名，改 `deviceIndex` |
| 推理极慢 | landmarker 变体过大或落到 CPU 后端 | landmarker 先用 lite；确认 GPUCompute 生效，必要时再用 17 点兜底 |

---

## 四、后续阶段概览

| 阶段 | 任务 | 前置条件 |
|---|---|---|
| 1 | 解析关键点输出，Unity 内画骨架 | 阶段 0 通过 |
| 2 | 定义英歌动作库（3–5 个）与标注规范 | 与英歌指导确认动作 |
| 3 | 采集标注英歌槌数据集，训练 YOLO-Pose | 阶段 2 完成 |
| 4 | 重建判定核心、音频时钟、输入语义层 | 严格对齐 ADR-001 |
| 5 | 动作→角色映射，接入滤波与校准 | 阶段 1、4 完成 |
| 6 | 复用像素素材与数据表，完整闯关玩法 | 阶段 5 完成 |

---

## 五、需要你确认的事项

1. ~~决策点 A：接受 17 点还是坚持 33 点？~~ **已定：33 点官方 BlazePose**，17 点降为性能兜底。
2. ~~决策点 B：连续动作控制如何与现有合拍判定共存？~~ **已分析：分层处理 + 回溯锚定 + 偏移校准**，判定数学不动（详见第七节）。待实测后确认 perfect 命中率是否达标，不达标则启用保底方案 C。
3. ~~迁移范围~~ **已定：重写整个游戏到 Unity**，素材与数值表复用。
4. ~~Unity 环境~~ **已确认：团结引擎 1.111.2 / Unity 2022.3.621f1，个人版，Windows 模块已装**。可直接用，按 1.1 改官方示例的异步 API 即可。
5. **仍待你决定**：是否同时安装 Unity 6 LTS（完全照搬官方示例，可选）；阶段 0 由你手动执行还是交给 TJ Codely 执行（推荐 Codely，见第八节）。

---

## 六、现有项目资产复用清单（已盘点确认）

用户已确认接受重写工作量。经逐项核对 `drumbeat-m0/` 目录，现有基础**有用，且价值集中在设计资产而非代码**。分三层处理：

### 6.1 可直接复用（原样搬进 Unity）

| 资产 | 位置 | 数量/体积 | Unity 处理方式 |
|---|---|---|---|
| 像素素材（角色/敌人/Boss/场景/UI） | `drumbeat-m0/assets/` | 149 个 PNG，约 18 MB：`characters/` 122（玩家 70 / Boss 44 / 小怪 8）、`environment/` 20、顶层 3、`ui/` 4 | 直接拖入 `Assets/`，用 `SpriteRenderer` + `Animator` 播放逐帧；玩家帧统一 176×176 画布、角色高约 149 px，符合现有 `target_char_height=149`；跑动为左右各 24 帧独立序列（分别绘制、不翻转），按移动距离推进；顶层 3 张是 `_preview_*` 预览图，可不导入 |
| 高清原图与图集 | `art-source/` | `11.25`（蹲姿攻击/左右待机逐帧）、`lantern_boss`（Boss 图集）、`picture`、`路障`、`陷阱` | 作为素材源保留，需要更高分辨率帧时重新切片；`路障`/`陷阱` 是地面石墙与地刺的来源 |
| 数值表 | `drumbeat-m0/drumbeat/data/*.json` | 8 张：`beat_tables` / `frame_data` / `feel_params` / `tempo_layers` / `level_segment` / `boss_lantern` / `levels` / `camera`（镜头死区、阻尼、前瞻、变焦、震动与打击停顿参数） | 放进 `Assets/Resources/Data/`，用 `JsonUtility` 或 Newtonsoft.Json 读取；这些是纯数据，与语言无关。另 `drumbeat-m0/assets/manifest.json` 是素材清单，不是玩法数值表 |
| 本地记录榜 | `drumbeat-m0/drumbeat/records.py` + `play_records.json` | 单文件，运行时生成 JSON | 复刻关卡选择/成绩榜时参考：日期、开局/结束时间、耗时、通关状态、金银铜排名与个人前三快；Unity 侧改用 `PlayerPrefs` 或持久化路径 |
| 设计文档与 ADR | `docs/策划案/`、`docs/设计文档/`、`docs/进度与验收/` | 完整 | 改写的规格依据，尤其是 ADR-001 判定约定与判定表 |

### 6.2 逻辑可移植（C# 复刻，低风险）

| 模块 | 规模 | 移植要点 |
|---|---|---|
| `judgement.py` | 约 90 行 | 判定数学原样复刻：完美 ±40ms、合拍 ±80ms、辅助 ±120ms、用户偏移 ±150ms、按键帧锚点；**数学不能改**，只换实现语言 |
| `frame_data.json` 驱动的战斗 | 状态机 | 前摇 8f / 判定 4f / 后摇 14f、取消窗口位于后摇后 40%，按 60fps 参考帧率换算 |
| `tempo.py` 调度 | 前瞻调度 | 判定点固定每小节第 1、3 拍；各板式事件偏移一致，这一约束在 C# 侧必须保留 |
| `boss_lantern.json` 机制 | 数据表 | 三阶段（明灯/摇曳/回光）、核心弱点倍率、护盾比例与眩晕时长全部数据驱动，直接读表 |
| Boss 护盾/火球状态机 | `boss.py` + `fireball.py` | 护盾 = 最大生命 1/20，伤害先扣盾，击破眩晕 5 秒；眩晕结束**立即回满护盾并按累计破盾次数齐射 1/2/3 颗巨型火球**（封顶 3）。普通火球可见 180px、巨型 360px，碰撞取**可见区域**旋转矩形而非图片外接框；火球命中玩家立即伤害并沿弹道击飞。击败后需走到旗杆才通关。这些行为需按表数据复刻，不要凭动画猜 |
| 地形陷阱 | `level_segment.json` + 地刺/炸弹/石墙素材 | 地刺用普通地刺单图整图上下位移做伸缩（`extend` 连续值，≥0.55 才伤害），非多帧动画；炸弹玩家靠近触发，引信 0.8s→爆炸 0.3s（仅此伤害并击飞）→烟尘 0.4s→冷却 2s，5 帧素材对应；石墙为地面障碍、靠跳跃通过。参数全在 `trap_tuning`。Unity 侧需保持「碰撞语义与贴图一致」 |
| 输入动作节拍锚点 | `inputs.py` + ADR-001 | 挥槌起手（keydown）为判定锚点，命中帧绝不作为锚点；玩家蹲攻、二段跳、抢步等状态转换均按此语义接入 |

### 6.3 必须重写（引擎层，无法搬）

| 模块 | 原因 | Unity 替代 |
|---|---|---|
| `audio.py` 音频时钟 | 依赖 `sounddevice` 输出流回调累加帧数 + `perf_counter` 插值 | `AudioSettings.dspTime` 或音频线程采样计数；**核心思想保留**：判定只用音频时钟，绝不用帧时间 |
| `synth.py` 程序化鼓点 | numpy 合成 + sounddevice 调度 | 离线渲染为 WAV 导入 Unity，或用 `AudioClip.Create` 动态生成 PCM |
| `app.py` / `assets.py` / `hud.py` | `app.Game` 是 God Object，pygame blit 渲染，状态映射写死 | 拆分为 `GameLoop` / `JudgementService` / `AudioClock` / `ActorView` / `HudView` 等 `MonoBehaviour` |
| `inputs.py` | 键盘输入 | 改成视觉动作 → `InputFrame.presses`（带 `audio_time`）虚拟按键，**保留原始带时间戳的输入结构** |

### 6.4 移植的准确含义

不是"把 Python 代码转成 C#"，而是：

> **素材 + 数据 + 规格原样迁移，判定数学按规格复刻，引擎层按 Unity 惯例重写。**

因此工作量比"从零做游戏"小得多——游戏设计、数值平衡、美术资产、判定规则都已冻结，不需要重新设计；真正新的工作只有三块：Unity 场景与组件化、Sentis 推理链路、视觉动作到虚拟按键的映射。

### 6.5 建议的最小迁移顺序

1. 先把 8 张 JSON + 146 个有效 PNG（排除 3 张 `_preview_*`）导入 Unity，跑通"读表 + 逐帧动画播放"
2. 复刻 `Judgement` + `AudioClock`，用键盘输入验证判定结果与 Python 版一致（同一组时间戳，grade 完全相同）
3. 再接阶段 0 的 Sentis 姿态识别，把视觉动作转成虚拟按键注入第 2 步的判定层
4. 最后补 Boss、关卡、HUD 等剩余内容

第 2 步是关键校验点：判定数学若与 Python 版不一致，整个合拍手感就废了，必须先对齐再往下走。

---

## 七、决策点 B 深度分析：视觉动作如何接入合拍判定

### 7.1 延迟预算（必须先算清）

| 环节 | 典型耗时 | 说明 |
|---|---|---|
| 摄像头采集 | 30–60ms | USB 虚拟摄像头，含曝光与传输 |
| 两阶段 BlazePose 推理 | 20–40ms | detector + landmarker，PC GPU |
| 关键点平滑 | 10–30ms | One Euro / 滑动平均固有滞后 |
| 动作确认（连续 N 帧稳定） | 66–133ms | 15 FPS 下 2 帧确认，防抖必需 |
| **端到端合计** | **约 126–263ms** | — |

对照判定窗口：perfect 全宽 **80ms**（±40），good 全宽 **400ms**（±200）。

**结论**：若用「检测确认帧的当前时间」直接判定，会系统性晚 126–263ms，绝大多数挥槌落在 good 边缘或 off。这是方案 A（否决）。

### 7.2 推荐方案 B：回溯锚定 + 偏移校准

**回溯锚定**：不拿「现在」判定，拿「动作真正开始的那一帧」的时间戳判定。

实现方式：维护一个姿态帧环形缓冲区（例如最近 20 帧），每帧记录 `(capture_time, 33点坐标, 槌头坐标)`。当动作状态机确认「挥槌开始」时，沿缓冲区回退到角速度首次越阈的那一帧，取该帧的 `capture_time` 构造 `Press(action, t_backdated)` 送入 `judge()`。

- 这样消除的是「动作确认延迟」（66–133ms）与「推理延迟」（20–40ms）中的大部分
- 剩余的固定延迟（采集 + 平滑）由 `user_offset_ms` 吸收——**该字段已存在**，范围 ±150ms，正是为此类校准设计
- 注意现有字段上限 ±150ms；若实测残余超过 150ms，需扩展上限（建议扩至 ±250ms），但优先靠回溯把残差压下来

**动作状态机**（防误触、防重复触发）：
```
IDLE → WINDUP（槌头角速度越阈）→ SWING（角度持续变化）→ RECOVERY → IDLE
```
- 每个 SWING 只产生一次 `Press`（边沿触发，非电平触发）
- WINDUP 需连续 2 帧确认，避免抖动误触发
- RECOVERY 期间不接受新 Press（冷却），防止连击误判

### 7.3 校准流程（游戏内必须做）

1. 关卡开始前播放 4 拍引导鼓点，屏幕提示「听到鼓点挥槌」
2. 玩家挥槌 4 次，系统记录每次 `t_backdated` 与最近判定点的差值
3. 取差值中位数写入 `user_offset_ms`（中位数抗离群值）
4. 显示校准结果，允许玩家手动微调 ±50ms

这一步把「设备差异 + 个人动作习惯」全部吸收进现有字段，不需要改判定数学。

### 7.4 一个必须提醒的连带问题

`feel_params.json` 中 `assist_window_ms=120`（节奏辅助模式）**小于** `good_ms=200`。按 `judgement.py.effective_good_ms()` 的逻辑，开启辅助模式反而把 good 窗口从 200 收窄到 120——这与 D5「放宽上手门槛」的决策相反，是一个**既存缺陷**。Unity 重构时应顺手修正（辅助模式应 ≥ 普通模式），或明确废弃该字段。

### 7.5 保底方案 C（若视觉判定仍不稳）

保留键盘/手柄作为「精确合拍输入」，视觉只负责连续控制（移动、蹲伏、蓄力、朝向）。这样：
- 合拍爽点由低延迟输入保证
- 视觉提供沉浸感与主题表达
- 玩家可自由切换，不强迫使用视觉

**推荐顺序**：先实现 B（回溯 + 校准），用实测的 `dt_ms` 分布判断 perfect 命中率；若 perfect 率过低再启用 C 作为混合模式。不建议一开始就用「视觉专用放宽窗口」——那会稀释判定数学，且 ADR-001 明确保护现有约定。

### 7.6 验收标准

| 指标 | 目标 |
|---|---|
| 视觉输入 perfect 命中率 | ≥ 30%（玩家刻意跟拍时） |
| 视觉输入 good 及以上命中率 | ≥ 70% |
| 误触发（无动作却出 Press） | < 1 次/分钟 |
| 重复触发（一次挥槌出多次 Press） | 0 |
| 校准后平均 `dt_ms` | 绝对值 < 30ms |

---

## 八、是否使用 TJ Codely 协助开发

**结论：可以用，作为 Unity 工程内的执行工具；但分工必须明确。**

TJ Codely 是 Unity 中国推出的游戏开发 Agent（支持 Unity / 团结引擎），能力包括：围绕整个工程理解需求、拆解任务、修改代码与资产、自动编译、读取 Console 报错并修复、Play Mode 截图验证、性能分析。这些正好覆盖迁移中「规格已明确、但需要大量工程操作」的部分。

### 8.1 适合交给 Codely

| 任务 | 原因 |
|---|---|
| 复刻 `judgement.py` / `audio.py` / `tempo.py` 为 C# | 规格已冻结，属确定性翻译 |
| 导入 146 个有效 PNG + 8 张 JSON，搭建场景与动画 | 工程操作量大、规则明确 |
| 集成官方 BlazePose ONNX，画 33 点骨架 | 官方示例现成，照搬即可 |
| 编译报错自动修复、Play Mode 截图 | Codely 的反馈闭环优势 |
| 跑「同一组时间戳，Python 与 Unity grade 一致」对比测试 | 自动化验证，避免人工疏漏 |

### 8.2 必须由人完成（不可委托）

| 任务 | 原因 |
|---|---|
| 真人挥槌校准 `user_offset_ms` | 需要真人动作与设备实测 |
| 英歌槌数据集采集与标注 | 需要实体道具与拍摄 |
| 手感、节奏、合拍爽点判断 | AI 功能测试通过 ≠ 好玩 |
| 英歌舞动作定义与文化审校 | 需英歌指导或传承人确认 |
| 确认 ADR-001 四条约定不被「优化」 | 见下方风险 |

### 8.3 使用 Codely 时的三个硬要求

1. **把本迁移文档作为输入交给它**，不要只给一句「帮我迁移到 Unity」。文档里已冻结判定数学、锚点规则、延迟方案、验收标准，这是它不跑偏的前提。
2. **逐阶段下指令，且每次明确四件事**：新增什么、保留什么、删除什么、改完检查什么。血泪教训来自公开案例——只说「加新玩法」而不说「删旧任务」，会导致新旧逻辑并存。
3. **明确告知 ADR-001 不可改**：完美 ±40ms、good ±200ms、按键帧锚点、小节边界换板、判定点第 1/3 拍。AI 有「优化」倾向，需在指令中声明这些是受保护约定。

### 8.4 一个验收技巧

让 Codely 写一个测试场景：输入一组固定时间戳（如 `[0, 40, 80, 199, 201]` ms），分别调用 Python `judgement.py` 与 Unity `Judgement`，比对 grade 是否逐项一致。**这是判定数学复刻正确性的唯一可靠验证**，比肉眼看画面有效得多。

---

## 九、Unity 环境确认与针对性调整（2026-11-28）

### 9.1 截图确认的环境

| 项 | 值 |
|---|---|
| 引擎 | 团结引擎 **1.111.2**（Unity 内核 **2022.3.621f1**） |
| 许可证 | 个人版 |
| 安装路径 | `D:/Unity/editor/2022.3.621f1/Editor/Tuanjie.exe` |
| 已装模块 | Windows / Web / MiniGame |
| 摄像头方案 | 待装 DroidCam USB 虚拟摄像头 |
| 执行工具 | TJ Codely（官方支持团结引擎，见第八节） |

### 9.2 环境可用性结论

**可用，不必重装 Unity 6。** 团结引擎继承 Unity 2022.3，原生支持 Sentis；`com.unity.sentis` 2.1.x 最低要求 2022.3.11f1，本环境满足。阶段 0 全链路（模型加载 → 摄像头 → 推理 → 画面显示）在本环境可完成。

**必须调整的两处**：

1. 官方示例的 `Awaitable` / `ReadbackAndCloneAsync` → 协程或同步 `ReadbackAndClone`
2. WebGPU 后端不可用 → 用 `BackendType.GPUCompute`，失败退 `BackendType.CPU`

### 9.3 阶段 0 第一步（交给 Codely 的指令模板）

> 在 `D:/AI_APP/TRAE_WORK_data_YingGe/yingge-unity-poc` 新建 2D Core 项目。
> 安装 `com.unity.sentis` 2.1.2。新增：`Assets/Scripts/WebcamFeed.cs` 与 `Assets/Scripts/PoseRunner.cs`（按迁移文档第二节，适配 2022.3 同步 API）。
> 保留：空场景默认设置。删除：无。
> 检查：两个 BlazePose 模型能加载、WebCamTexture 能列设备、Play 后 Console 无 Sentis 异常。
> 受保护约定：ADR-001 四条判定约定与本阶段无关，但严禁修改任何现有判定参数。

### 9.4 前置采购清单（人工）

1. 手机装 DroidCam，PC 装 DroidCam 客户端，USB 线连接并开启 USB 调试
2. 从 `huggingface.co/unity/inference-engine-blaze-pose` 下载 detector + landmarker lite 两个 ONNX
3. 若包管理器搜不到 Sentis，确认团结引擎该版本的模块完整性
