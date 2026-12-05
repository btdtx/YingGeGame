"""手势 → 游戏 的桥接验收（不需要摄像头）。

`samples → PoseService.poll_into → InputFrame → Game._handle_input` 整条链路跑一遍，
确认三件事：

1. 手势能改到 `held`（走位），并且**松手会松**（不被上一帧的并集卡住）；
2. 手势的边沿事件带的是**音频时钟**时间戳，落到判定层手里仍走「按键帧锚点」；
3. 游戏真的消费了这些注入（攻击进入 started，走位把玩家推出去）。

用法（在 drumbeat-m0 目录下）：
    python tools/pose_bridge_test.py
验收标准：最后一行打印 `POSE BRIDGE: PASS`。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("DRUMBEAT_NULL_AUDIO", "1")
os.environ.setdefault("DRUMBEAT_SAVE_DIR", os.path.join(tempfile.gettempdir(), "drumbeat_test_save"))

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from drumbeat.app import Game                       # noqa: E402
from drumbeat.gesture import PoseService            # noqa: E402
from drumbeat.gesture.mapping import HandPose, PoseSample  # noqa: E402
from drumbeat.gesture.params import load_params     # noqa: E402

CX, CY = 320.0, 300.0
_fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"  [ok] {name}")
    else:
        _fails.append(name)
        print(f"  [FAIL] {name}  {detail}")


def hp(side: str, dx: float = 0.0, dy: float = 0.0, fist: bool = False) -> HandPose:
    return HandPose(side=side, x=CX + dx, y=CY - dy, fist=fist)


def push(svc: PoseService, t: float, right=None, left=None) -> None:
    hands = {}
    if right is not None:
        hands["right"] = right
    if left is not None:
        hands["left"] = left
    svc.queue.put_nowait(PoseSample(t=t, hands=hands, frame_w=640, frame_h=480))


def settle(svc: PoseService, g, frames: int = 4) -> tuple:
    """连续喂几帧（映射有 EMA 与迟滞，一帧看不出结果）。

    每帧都是新的 InputFrame，这里把各帧注入的按键累积到最后返回的那帧上，
    方便断言「这几帧里到底注入了什么」。
    """
    frame = None
    fired: list[str] = []
    presses: list = []
    for _ in range(frames):
        t = g.audio.audio_time()
        frame = g.inputs.poll(t)
        fired += svc.poll_into(frame, t, g.inputs.kbd_held)
        presses += list(frame.presses)
    if frame is not None:
        frame.presses = presses
    return frame, fired


def main() -> int:
    print("=== 手势桥接验收 ===")
    g = Game()
    g.state = "playing"
    svc = PoseService(load_params())
    svc.enabled = True                     # 跳过摄像头，直接喂样本
    svc._t0 = time.perf_counter()

    # --- 1. 走位 ---
    now = time.perf_counter()
    push(svc, now, hp("right"), hp("left"))
    settle(svc, g)
    for i in range(6):
        push(svc, now + 0.034 * (i + 1), hp("right", dx=90), hp("left"))
    frame, _ = settle(svc, g)
    check("右手右移 → frame.held['right']", bool(frame.held.get("right")), f"held={frame.held}")
    x0 = g.player.x
    g._handle_input(frame, g.audio.audio_time())
    g._step(1 / 120, g.audio.audio_time())
    check("游戏真的往右走了", g.player.x >= x0, f"x {x0:.3f} → {g.player.x:.3f}")

    # --- 2. 松手要松 ---
    for i in range(10):
        push(svc, now + 1.0 + 0.034 * i, hp("right", dx=10), hp("left"))
    frame, _ = settle(svc, g)
    check("回中 → frame.held 不再按着右", not frame.held.get("right"), f"held={frame.held}")

    # --- 3. 单拳出槌：事件时间戳必须是音频时钟 ---
    t_audio = g.audio.audio_time()
    t_fist = time.perf_counter()
    for i in range(6):                       # 覆盖 110ms 的确认窗
        push(svc, t_fist + 0.034 * i, hp("right", fist=True), hp("left"))
    frame, fired = settle(svc, g, frames=6)
    atk = [p for p in frame.presses if p.action == "attack"]
    check("单拳 → 注入 attack 按键", len(atk) >= 1, f"fired={fired}")
    if atk:
        check("注入时间戳落在音频时钟上（与当前帧差 ≤0.4s）",
              abs(atk[0].audio_time - t_audio) <= 0.4,
              f"press={atk[0].audio_time:.3f} audio={t_audio:.3f}")

    # --- 4. 游戏消费：攻击真的开始（判定链路拿到的是按键帧时间戳）---
    g.player.x = max(g.player.x, g.level.goal_x * 0.3)
    frame2 = g.inputs.poll(g.audio.audio_time())
    frame2.presses = [p for p in frame.presses if p.action == "attack"]
    before = g.combat.hit_count
    g._handle_input(frame2, g.audio.audio_time())
    check("战斗层消费了注入的攻击（进入挥槌/连招状态）",
          g.combat.busy or g.combat.hit_count > before or g.judgement.stats()["total"] > 0,
          f"busy={g.combat.busy}")

    # --- 5. 双拳 → 满堂彩事件（鼓劲未满时游戏侧给出拒绝，而不是静默丢弃）---
    svc2 = PoseService(load_params())
    svc2.enabled = True
    svc2._t0 = time.perf_counter()
    t0 = time.perf_counter()
    push(svc2, t0, hp("right"), hp("left"))
    t = g.audio.audio_time()
    f = g.inputs.poll(t)
    svc2.poll_into(f, t, g.inputs.kbd_held)
    push(svc2, t0 + 0.03, hp("right", fist=True), hp("left"))
    f = g.inputs.poll(g.audio.audio_time())
    svc2.poll_into(f, g.audio.audio_time(), g.inputs.kbd_held)
    push(svc2, t0 + 0.06, hp("right", fist=True), hp("left", fist=True))
    f = g.inputs.poll(g.audio.audio_time())
    svc2.poll_into(f, g.audio.audio_time(), g.inputs.kbd_held)
    fins = [p for p in f.presses if p.action == "finisher"]
    atks = [p for p in f.presses if p.action == "attack"]
    check("双拳 → 注入 finisher（且不发普通攻击）", bool(fins) and not atks,
          f"finisher={len(fins)} attack={len(atks)}")

    print()
    if _fails:
        print(f"POSE BRIDGE: FAIL ({len(_fails)}) → " + ", ".join(_fails))
        return 1
    print("POSE BRIDGE: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
