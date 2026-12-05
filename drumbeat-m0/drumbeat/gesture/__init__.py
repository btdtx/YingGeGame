"""手势输入层：摄像头姿态 → 游戏动作语义。

分层（与 `docs/agent/ARCHITECTURE.md` 的「表现/判定/数据」一致）：

* `params`  —— 参数表（`data/gesture_params.json` 覆盖默认值）
* `mapping` —— **纯逻辑**：姿态样本 → held / 按键事件。不碰摄像头、不碰 pygame，可单测
* `tracker` —— 摄像头线程 + MediaPipe 手部关键点，只生产「姿态样本」
* `service` —— 把样本喂给 mapping，再把动作注入游戏的 `InputFrame`
* `preview` —— 独立预览窗（标定用，画在 cv2 窗口里，不占游戏 HUD）

关键契约：手势注入只产生 `held` 与 `Press`，`Press` 的时间戳仍然是**音频时钟**
（由游戏线程把 perf_counter 换算回去），因此「按键帧锚点」判定链路完全不变。
"""
from __future__ import annotations

from .mapping import GestureEvent, HandPose, PoseMapper, PoseSample
from .params import load_params
from .service import PoseService

__all__ = [
    "GestureEvent",
    "HandPose",
    "PoseMapper",
    "PoseSample",
    "PoseService",
    "load_params",
]
