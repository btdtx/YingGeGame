"""手势服务：摄像头线程 + 映射 + 注入 + jsonl 记录。

游戏主循环每帧调一次 `poll_into(frame, t_audio)`：

1. 把队列里积压的姿态样本逐个喂给 `PoseMapper`（不是只取最新一帧——
   迟滞判定与握手确认窗都按样本时间算，丢帧会让阈值行为变样）；
2. 映射出的边沿事件转成 `Press`，时间戳换算回**音频时钟**：
   `t_audio - (now_perf - event_perf)`。这就是「按键帧锚点」的桥接点，
   判定层完全不知道自己收到的是键盘还是手势；
3. `held` 与键盘状态做并集后写回 `frame.held`，所以「边走边出槌」天然并发。

录制：每次启动一条 `logs/gesture-*.jsonl`，每帧记 dx / dy / 走位档 / 触发的动作，
`tools/gesture_trace.py` 直接把它画成时序图（P1 的「轨迹回看工具」）。
"""
from __future__ import annotations

import json
import os
import queue
import time

from .mapping import PoseMapper
from .params import load_params
from .tracker import PoseTracker


class PoseService:
    def __init__(self, params: dict | None = None) -> None:
        self.p = dict(params or load_params())
        self.mapper = PoseMapper(self.p)
        self.queue: queue.Queue = queue.Queue(maxsize=60)
        self.tracker: PoseTracker | None = None
        self.enabled = False
        self.error = ""
        self.recent: list[str] = []
        self.log_path = ""
        self._log = None
        self._log_buf: list[str] = []
        self._t0 = 0.0
        self._preview_t = 0.0
        self.injected = 0

    # ------------------------------------------------------------------ 生命周期
    def start(self) -> bool:
        if self.enabled:
            return True
        self.error = ""
        self.mapper.reset()
        self.tracker = PoseTracker(self.p, self.queue, read_state=self.snapshot)
        self.tracker.start()
        # 只等「摄像头打不开」这类会立刻失败的情况；模型加载要好几秒，
        # 不能把主循环卡在那儿，让它在线程里慢慢起，样本到了自然就通了。
        deadline = time.perf_counter() + 0.8
        while time.perf_counter() < deadline:
            if self.tracker.error or self.tracker.started_ok:
                break
            time.sleep(0.02)
        if self.tracker.error:
            self.error = self.tracker.error
            self.tracker = None
            return False
        self.enabled = True
        self._t0 = time.perf_counter()
        if self.p.get("log_jsonl", True):
            self._open_log()
        return True

    def stop(self) -> None:
        if self.tracker is not None:
            self.tracker.stop()
            self.tracker = None
        self.enabled = False
        try:
            import cv2

            cv2.destroyWindow("Drumbeat Pose Preview")
        except Exception:
            pass
        if self._log is not None:
            try:
                self._flush_log()
                self._log.close()
            except Exception:
                pass
            self._log = None

    def toggle(self) -> bool:
        if self.enabled:
            self.stop()
            return False
        return self.start()

    # ------------------------------------------------------------------ 预览窗
    def preview_tick(self) -> None:
        """在主线程里刷新标定预览窗（cv2 的 GUI 调用不能跨线程）。

        节流到 ~25fps：游戏主循环跑到 240fps，按帧 imshow 是白烧时间。
        """
        if not self.enabled or self.tracker is None or not self.p.get("preview", True):
            return
        now = time.perf_counter()
        if now - self._preview_t < 1.0 / 25.0:
            return
        frame = getattr(self.tracker, "preview_frame", None)
        sample = getattr(self.tracker, "preview_sample", None)
        if frame is None or sample is None:
            return
        self._preview_t = now
        try:
            import cv2

            from . import preview as preview_mod

            img = preview_mod.draw(frame, sample, self.snapshot(), self.p,
                                   float(getattr(self.tracker, "fps", 0.0)),
                                   float(getattr(self.tracker, "latency_ms", 0.0)))
            cv2.imshow("Drumbeat Pose Preview", img)
            cv2.waitKey(1)
            self.tracker.preview_ok = True
        except Exception as exc:
            self.tracker.preview_ok = False
            self.p["preview"] = False          # 没有 GUI 后端就别再试了
            print(f"[warn] 手势预览窗不可用（不影响操作）：{exc}")

    # ------------------------------------------------------------------ 快照
    def snapshot(self) -> dict:
        debug = dict(self.mapper.debug)
        debug["origin"] = {k: list(v) for k, v in self.mapper._origin.items()}
        return {
            "debug": debug,
            "held": dict(self.mapper.held),
            "recent": list(self.recent[-6:]),
            "fps": float(getattr(self.tracker, "fps", 0.0) or 0.0),
            "latency_ms": float(getattr(self.tracker, "latency_ms", 0.0) or 0.0),
        }

    def recenter(self) -> None:
        self.mapper.recenter()

    # ------------------------------------------------------------------ 每帧注入
    def poll_into(self, frame, t_audio: float, kbd_held: dict | None = None) -> list[str]:
        if not self.enabled:
            return []
        # 线程迟到失败（模型缺失、摄像头被别的程序抢走）时在这里收尾
        if self.tracker is not None and self.tracker.error:
            self.error = self.tracker.error
            self.stop()
            return []
        now = time.perf_counter()
        fired: list[str] = []
        for _ in range(8):
            try:
                sample = self.queue.get_nowait()
            except queue.Empty:
                break
            events = self.mapper.feed(sample)
            for ev in events:
                # 摄像头到按键的延迟记在事件上：判定按「玩家真正握拳/举手那一刻」算，
                # 而不是按我们看到的那一帧算，否则手势模式的判定会整体晚 100ms。
                latency = max(0.0, min(0.35, now - ev.t))
                t_ev = t_audio - latency
                frame.presses.append(_press(ev.action, t_ev))
                fired.append(ev.action)
                self.injected += 1
            self._log_sample(sample, events)
            self.recent.extend(ev.action for ev in events)
        if len(self.recent) > 16:
            self.recent = self.recent[-16:]

        merged = dict(kbd_held or {})
        for action, on in self.mapper.held.items():
            if on:
                merged[action] = True
        frame.held = merged
        return fired

    # ------------------------------------------------------------------ 录制
    def _open_log(self) -> None:
        try:
            from ..config import app_dir

            folder = os.path.join(app_dir(), "logs")
            os.makedirs(folder, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            self.log_path = os.path.join(folder, f"gesture-{stamp}.jsonl")
            self._log = open(self.log_path, "w", encoding="utf-8")
            self._log.write(json.dumps({
                "type": "meta", "params": {k: self.p[k] for k in
                                           ("walk_offset_px", "walk_rearm_px", "jump_up_px",
                                            "crouch_down_px", "pose_origin_tau_s")},
            }, ensure_ascii=False) + "\n")
        except Exception as exc:
            self._log = None
            self.log_path = ""
            print(f"[warn] 手势轨迹记录不可用：{exc}")

    def _log_sample(self, sample, events) -> None:
        if self._log is None:
            return
        dbg = self.mapper.debug
        row = {
            "t": round(sample.t - self._t0, 3),
            "n": dbg.get("hands", 0),
            "l": [round(dbg["dx"]["left"], 1), round(dbg["dy"]["left"], 1),
                  int(sample.hands["left"].fist) if "left" in sample.hands else -1],
            "r": [round(dbg["dx"]["right"], 1), round(dbg["dy"]["right"], 1),
                  int(sample.hands["right"].fist) if "right" in sample.hands else -1],
            "w": [dbg["walk"]["left"], dbg["walk"]["right"]],
            "pr": round(float(dbg.get("press", 0.0)), 1),      # 下压量（正=向下）
            "cr": int(bool(dbg.get("crouch"))),                # 已确认下蹲
            "sp": round(max(float(dbg.get("speed", {}).get("left", 0.0)),
                            float(dbg.get("speed", {}).get("right", 0.0))), 0),  # 手速 px/s
        }
        if events:
            row["ev"] = [{"a": e.action, "r": e.reason, "t": round(e.t - self._t0, 3)}
                         for e in events]
        self._log_buf.append(json.dumps(row, ensure_ascii=False))
        if len(self._log_buf) >= 30:
            self._flush_log()

    def _flush_log(self) -> None:
        if self._log is None or not self._log_buf:
            return
        self._log.write("\n".join(self._log_buf) + "\n")
        self._log_buf.clear()
        try:
            self._log.flush()
        except Exception:
            pass


def _press(action: str, t: float):
    from ..inputs import Press

    return Press(action, t)
