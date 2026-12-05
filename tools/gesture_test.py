"""手势映射离线验收：合成姿态样本 → 断言动作语义。

不需要摄像头、不需要窗口（这也是把映射做成纯函数的原因）：
`PoseMapper.feed()` 只吃 `PoseSample`，出 `held` 与边沿事件。

用法（在 drumbeat-m0 目录下）：
    python tools/gesture_test.py
验收标准：最后一行打印 `GESTURE: PASS`。
"""
from __future__ import annotations

import os
import sys
import tempfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("DRUMBEAT_NULL_AUDIO", "1")
os.environ.setdefault("DRUMBEAT_SAVE_DIR", os.path.join(tempfile.gettempdir(), "drumbeat_test_save"))

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from drumbeat.gesture.mapping import HandPose, PoseMapper, PoseSample  # noqa: E402
from drumbeat.gesture.params import load_params  # noqa: E402

DT = 1.0 / 30.0
CX, CY = 320.0, 300.0        # 静息原点
THR = float(load_params()["crouch_down_px"])   # 下蹲阈值，测试跟着参数走，别写死
DEEP = THR + 20.0            # 明确的「按下去」
HALF = THR * 0.5             # 释放线以内
REL = float(load_params()["crouch_release_px"])
MID = (THR + REL) / 2.0      # 卡在释放线与阈值之间（测迟滞用）
W, H = 640, 480

_fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"  [ok] {name}")
    else:
        _fails.append(name)
        print(f"  [FAIL] {name}  {detail}")


def hand(side: str, dx: float = 0.0, dy: float = 0.0, fist: bool = False) -> HandPose:
    """dx 向右为正、dy 向上为正（画面上方）。"""
    return HandPose(side=side, x=CX + dx, y=CY - dy, fist=fist)


def sample(t: float, left: HandPose | None = None, right: HandPose | None = None) -> PoseSample:
    hands = {}
    if left is not None:
        hands["left"] = left
    if right is not None:
        hands["right"] = right
    return PoseSample(t=t, hands=hands, frame_w=W, frame_h=H)


class Runner:
    """按 30fps 连续喂帧的小工具。"""

    def __init__(self, **overrides) -> None:
        p = load_params()
        p.update(overrides)
        self.m = PoseMapper(p)
        self.t = 0.0
        self.events: list = []

    def feed(self, seconds: float, right=None, left=None) -> list:
        """按 30fps 连续喂帧；参数顺序按「右手, 左手」写起来顺一些。"""
        out = []
        n = max(1, int(round(seconds / DT)))
        for _ in range(n):
            self.t += DT
            for ev in self.m.feed(sample(self.t, left, right)):
                out.append(ev)
                self.events.append(ev)
        return out


def test_walk() -> None:
    print("· 走位：右手向右 / 左手向左 / 回中停（含迟滞）")
    r = Runner()
    r.feed(DT, hand("right"), hand("left"))          # 建立原点
    ev = r.feed(0.3, hand("right", dx=80), hand("left"))
    check("右手右移 → 向右走", r.m.held["right"] and not r.m.held["left"], f"held={r.m.held}")
    # 迟滞：退回到 50px（> rearm 40）仍继续走
    r.feed(0.2, hand("right", dx=50), hand("left"))
    check("退回 50px 仍继续走（迟滞）", r.m.held["right"], f"dx={r.m.debug['dx']['right']:.0f}")
    # 回中 → 停
    r.feed(0.2, hand("right", dx=20), hand("left"))
    check("回中 → 停", not r.m.held["right"], f"dx={r.m.debug['dx']['right']:.0f}")

    r2 = Runner()
    r2.feed(DT, hand("right"), hand("left"))
    r2.feed(0.3, hand("right"), hand("left", dx=-80))
    check("左手左移 → 向左走", r2.m.held["left"] and not r2.m.held["right"], f"held={r2.m.held}")
    # 严格方向：左手向右不算走
    r2.feed(0.3, hand("right"), hand("left", dx=80))
    check("严格方向：左手向右不走", not r2.m.held["right"] and not r2.m.held["left"])


def test_walk_tiers() -> None:
    print("· P2 偏移分档：大偏移触发快走档")
    r = Runner()
    r.feed(DT, hand("right"), hand("left"))
    ev = r.feed(0.4, hand("right", dx=170), hand("left"))
    names = [e.action for e in ev]
    check("大偏移 → 快走档（dash）", "dash" in names, f"events={names}")
    check("大偏移仍保持走位", r.m.held["right"])


def test_jump_crouch() -> None:
    print("· 双手上扬起跳 / 双手下压下蹲")
    r = Runner()
    r.feed(DT, hand("right"), hand("left"))
    ev = r.feed(0.2, hand("right", dy=70), hand("left", dy=70))
    names = [e.action for e in ev]
    check("双手上扬 → 跳跃只触发一次", names.count("jump") == 1, f"events={names}")
    check("上扬时 jump 持续按住（可变跳跃高度）", r.m.held["jump"])
    ev2 = r.feed(0.6, hand("right", dy=70), hand("left", dy=70))
    check("按住上扬 500ms → 蓄力技", any(e.reason == "charge" for e in ev2),
          f"events={[e.reason for e in ev2]}")
    r.feed(0.2, hand("right"), hand("left"))
    check("放下 → jump 松开", not r.m.held["jump"])

    r2 = Runner()
    r2.feed(DT, hand("right"), hand("left"))
    r2.feed(0.2, hand("right", dy=-DEEP), hand("left", dy=-DEEP))
    check("双手下压 → 下蹲", r2.m.held["down"])
    r2.feed(0.2, hand("right"), hand("left"))
    check("抬手 → 站起", not r2.m.held["down"])

    # --- 实测回归：三局 6483 个双手帧里，两手同时过 -45px 的只有 2 帧 ---
    r4 = Runner()
    r4.feed(DT, hand("right"), hand("left"))
    r4.feed(0.25, hand("right", dy=-DEEP), hand("left"))
    check("单手下压 → 下蹲（实测回归）", r4.m.held["down"],
          f"press={r4.m.debug['press']:.0f}")

    # 单独考察确认窗本身：关掉 EMA，避免平滑爬升把结论搅浑
    r5 = Runner(smooth_alpha=1.0)
    r5.feed(DT, hand("right"), hand("left"))
    r5.feed(2 * DT, hand("right", dy=-DEEP), hand("left"))
    check("瞬时下掉 <100ms 不触发下蹲", not r5.m.held["down"])
    r5.feed(0.2, hand("right", dy=-DEEP), hand("left"))
    check("持续下压 → 确认窗到点后触发", r5.m.held["down"])

    r6 = Runner()
    r6.feed(DT, hand("right"), hand("left"))
    r6.feed(0.25, hand("right", dy=-DEEP), hand("left"))
    r6.feed(0.2, hand("right", dy=-MID), hand("left"))
    check("回到释放线以上仍蹲着（迟滞）", r6.m.held["down"])
    r6.feed(0.2, hand("right", dy=-10), hand("left"))
    check("抬过释放线 → 站起", not r6.m.held["down"])

    # 原点漂移窗口：旧版 27.5px 会把原点锁死，导致 dy 带恒定正偏差
    r7 = Runner()
    r7.feed(DT, hand("right"), hand("left"))
    r7.feed(8.0, hand("right", dy=45), hand("left", dy=45))   # 手停在比原点高 45px 处
    check("原点会向自然位漂移（不再锁死在首帧）",
          r7.m.debug["dy"]["right"] < 30.0, f"dy={r7.m.debug['dy']['right']:.0f}")

    r3 = Runner(crouch_mode="toggle")
    r3.feed(DT, hand("right"), hand("left"))
    # 压一下 ≈ 250ms：EMA 爬升约 2 帧 + 确认窗 3 帧，短于这个时长按不出来
    r3.feed(0.25, hand("right", dy=-DEEP), hand("left", dy=-DEEP))
    down1 = r3.m.held["down"]
    r3.feed(0.25, hand("right"), hand("left"))
    still = r3.m.held["down"]
    r3.feed(0.25, hand("right", dy=-DEEP), hand("left", dy=-DEEP))
    down2 = r3.m.held["down"]
    check("切换模式：压一下蹲、再压一下起", down1 and still and not down2,
          f"down1={down1} still={still} down2={down2}")


def test_attack() -> None:
    print("· 单拳出槌 / 双拳满堂彩 / 确认窗")
    r = Runner()
    r.feed(DT, hand("right"), hand("left"))
    t0 = r.t
    ev = r.feed(0.2, hand("right", fist=True), hand("left"))
    atk = [e for e in ev if e.action == "attack"]
    check("单拳 → 攻击", len(atk) == 1, f"events={[e.action for e in ev]}")
    if atk:
        # 时间戳应该是「握拳那一刻」，不是确认窗结束那一刻
        check("攻击时间戳落在握拳时刻（≤40ms 误差）", atk[0].t - t0 <= 0.04 + DT,
              f"dt={(atk[0].t - t0) * 1000:.0f}ms")
    ev = r.feed(0.5, hand("right", fist=True), hand("left"))
    repeats = [e for e in ev if e.reason == "repeat"]
    check("握拳不放 → 自动连击", len(repeats) >= 1, f"repeats={len(repeats)}")
    r.feed(0.1, hand("right"), hand("left"))
    check("松拳 → 停手", r.m.debug["fists"] == 0)

    # 双拳：第二只拳在确认窗内出现 → 只出满堂彩，不出攻击
    r2 = Runner()
    r2.feed(DT, hand("right"), hand("left"))
    r2.t += DT
    ev = r2.m.feed(sample(r2.t, hand("right", fist=True), hand("left")))
    check("第一只拳只挂起、不立刻出招", not [e for e in ev if e.action == "attack"])
    r2.t += DT
    ev2 = r2.m.feed(sample(r2.t, hand("right", fist=True), hand("left", fist=True)))
    names = [e.action for e in ev2]
    check("窗内第二只拳 → 满堂彩", "finisher" in names, f"events={names}")
    check("满堂彩不误发普通攻击", "attack" not in names, f"events={names}")
    r2.t += DT
    ev3 = r2.m.feed(sample(r2.t, hand("right", fist=True), hand("left", fist=True)))
    check("双拳按住只触发一次满堂彩", not [e for e in ev3 if e.action == "finisher"])

    # 双拳相隔太久：先出攻击，第二拳再满堂彩
    r3 = Runner()
    r3.feed(DT, hand("right"), hand("left"))
    ev = r3.feed(0.3, hand("right", fist=True), hand("left"))
    check("超时未等来第二拳 → 正常攻击", len([e for e in ev if e.action == "attack"]) == 1)
    ev = r3.feed(0.1, hand("right", fist=True), hand("left", fist=True))
    check("第二拳随后到来 → 满堂彩", any(e.action == "finisher" for e in ev))


def test_concurrent() -> None:
    print("· 并发：边走边出槌、跳起来挥槌")
    r = Runner()
    r.feed(DT, hand("right"), hand("left"))
    ev = r.feed(0.4, hand("right", dx=90, fist=True), hand("left"))
    names = [e.action for e in ev]
    check("走位与攻击同帧并存", r.m.held["right"] and "attack" in names,
          f"held={r.m.held} events={names}")

    r2 = Runner()
    r2.feed(DT, hand("right"), hand("left"))
    ev = r2.feed(0.4, hand("right", dy=70, fist=True), hand("left", dy=70))
    names = [e.action for e in ev]
    check("跳跃与攻击并发", r2.m.held["jump"] and "attack" in names, f"events={names}")


def test_origin_drift() -> None:
    print("· 原点漂移：手停在新位置一段时间后原点跟上")
    r = Runner(pose_origin_tau_s=0.5)
    r.feed(DT, hand("right"), hand("left"))
    r.feed(0.1, hand("right", dx=30), hand("left"))       # 30 < 40，落在回中区
    r.feed(1.5, hand("right", dx=30), hand("left"))
    dx = r.m.debug["dx"]["right"]
    check("回中区长时间停留 → 原点跟随（dx 收敛到 0）", abs(dx) < 8.0, f"dx={dx:.1f}")

    # 走位过程中原点不跟随，否则走两秒自己就停了
    r2 = Runner(pose_origin_tau_s=0.5)
    r2.feed(DT, hand("right"), hand("left"))
    r2.feed(0.3, hand("right", dx=90), hand("left"))
    r2.feed(2.0, hand("right", dx=90), hand("left"))
    check("走位中原点冻结、不会自己走停", r2.m.held["right"], f"held={r2.m.held}")


def test_hand_lost() -> None:
    print("· 单帧漏检容忍")
    r = Runner()
    r.feed(DT, hand("right"), hand("left"))
    r.feed(0.3, hand("right", dx=90), hand("left"))
    r.t += DT
    r.m.feed(sample(r.t, None, hand("left")))           # 右手这一帧丢了
    check("单帧漏检不打断走位", r.m.held["right"])
    r.feed(0.5, None, hand("left"))
    check("长时间看不见 → 松手", not r.m.held["right"])


def test_recenter() -> None:
    print("· F6 原点归中")
    r = Runner()
    r.feed(DT, hand("right"), hand("left"))
    r.feed(0.3, hand("right", dx=40), hand("left"))
    r.m.recenter()
    r.t += DT
    r.m.feed(sample(r.t, hand("left"), hand("right", dx=40)))
    check("重定原点后当前手位即中点", abs(r.m.debug["dx"]["right"]) < 3.0,
          f"dx={r.m.debug['dx']['right']}")


def test_bad_first_origin() -> None:
    """回归：首帧原点取低了，原点必须自己修回来（实测那局 dy 卡在 +160）。"""
    print("· 原点锁死回归：首帧取低了也要自己修回来")
    m = PoseMapper(load_params())
    low, rest = 430.0, 220.0          # 首帧手在画面很下方，之后回到自然高度

    def push(t: float, y: float) -> None:
        m.feed(PoseSample(t=t, hands={"left": HandPose("left", 320.0, y),
                                      "right": HandPose("right", 320.0, y)},
                          frame_w=W, frame_h=H))

    push(0.03, low)
    t = 0.03
    for _ in range(int(6.0 / DT)):
        t += DT
        push(t, rest)
    check("原点自己收敛到手自然高度（press ≈ 0）", abs(m.debug["press"]) < 12.0,
          f"press={m.debug['press']:.0f}")

    # 收敛后一次正常幅度的下压必须能蹲
    for _ in range(int(0.25 / DT)):
        t += DT
        push(t, rest + DEEP)
    check("收敛后按一次正常幅度 → 触发下蹲", m.held["down"], f"press={m.debug['press']:.0f}")

    for _ in range(int(0.25 / DT)):
        t += DT
        push(t, rest)
    check("抬手 → 站起", not m.held["down"])


def main() -> int:
    print("=== 手势映射验收 ===")
    test_walk()
    test_walk_tiers()
    test_jump_crouch()
    test_attack()
    test_concurrent()
    test_origin_drift()
    test_hand_lost()
    test_recenter()
    test_bad_first_origin()
    print()
    if _fails:
        print(f"GESTURE: FAIL ({len(_fails)}) → " + ", ".join(_fails))
        return 1
    print("GESTURE: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
