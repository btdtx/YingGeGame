"""离线回放一局手势日志，用来看「按当前参数会不会触发下蹲」。

用法：
    python tools/gesture_replay.py                 # 回放最新一局
    python tools/gesture_replay.py logs/xxx.jsonl
    python tools/gesture_replay.py --since 60 --until 120

日志里存的是「相对当时原点的 dx/dy」，没有原始坐标。回放时以 (320, 300) 为原点
反推手掌位置，等价于把整段轨迹整体平移——只要那一局原点没漂过（旧版基本都没漂），
位移量就是真实的。所以它适合回答「这段动作在新逻辑下会不会触发」。

输出三段：
1. 前 5 秒原点收敛过程（press 从多大收敛到 0）
2. 收敛后的 press 分布 —— 这才是「按下去有多深」的真实值
3. 下蹲触发次数与持续时长
"""
from __future__ import annotations

import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from drumbeat.gesture.mapping import HandPose, PoseMapper, PoseSample  # noqa: E402
from drumbeat.gesture.params import load_params  # noqa: E402

BASE_X, BASE_Y = 320.0, 300.0


def latest_log() -> str:
    """取最新一局「有样本」的日志：空日志（只写了个表头就退出）要跳过。"""
    files = sorted(glob.glob(os.path.join("logs", "gesture-*.jsonl")), reverse=True)
    for f in files:
        if os.path.getsize(f) > 1024:
            return f
    if files:
        return files[0]
    raise SystemExit("logs/ 下没有 gesture-*.jsonl，先跑一局手势模式")


def load_rows(path: str) -> list[dict]:
    rows = []
    for line in open(path, encoding="utf-8"):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("type"):
            continue
        rows.append(d)
    return rows


def to_sample(row: dict) -> PoseSample:
    hands: dict[str, HandPose] = {}
    n = row.get("n", 0)
    for side, key in (("left", "l"), ("right", "r")):
        if n == 0:
            break
        dx, dy = row[key][0], row[key][1]
        fist = row[key][2] == 1
        if n == 1 and dx == 0.0 and dy == 0.0 and not fist:
            continue          # 单手帧分不清是哪只，跳过空的那条
        hands[side] = HandPose(side, BASE_X + dx, BASE_Y - dy, fist)
    return PoseSample(t=row["t"], hands=hands, frame_w=640, frame_h=480)


def main(argv: list[str]) -> int:
    path = ""
    since, until = 0.0, 1e9
    thr_override = None
    rest = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--since":
            since = float(argv[i + 1]); i += 2
        elif a == "--until":
            until = float(argv[i + 1]); i += 2
        elif a == "--thr":
            thr_override = float(argv[i + 1]); i += 2
        elif a.startswith("-"):
            raise SystemExit(f"未知参数 {a}")
        else:
            path = a; i += 1
    path = path or latest_log()
    rows = [r for r in load_rows(path) if since <= r["t"] <= until]
    if not rows:
        raise SystemExit("指定区间内没有样本")

    p = load_params()
    if thr_override is not None:
        p["crouch_down_px"] = thr_override
    m = PoseMapper(p)
    thr = float(p["crouch_down_px"])

    presses: list[float] = []
    warm: list[tuple[float, float]] = []      # 手刚进画面那一小段，用来看原点收敛
    onsets: list[float] = []
    seg_start = True
    hold_s = 0.0
    run_s = 0.0
    prev = False
    prev_t = rows[0]["t"]

    for row in rows:
        m.feed(to_sample(row))
        d = m.debug
        dt = max(0.0, row["t"] - prev_t)
        prev_t = row["t"]
        if d["hands"]:
            presses.append(float(d["press"]))
            if seg_start or (warm and len(warm) % 7 != 0):
                warm.append((row["t"], float(d["press"])))
            seg_start = False
        else:
            seg_start = True
        on = bool(d.get("crouch"))
        if on and not prev:
            onsets.append(row["t"])
        if on:
            run_s += dt
            hold_s += dt
        else:
            run_s = 0.0
        prev = on

    def q(v: list[float], f: float) -> float:
        if not v:
            return 0.0
        s = sorted(v)
        return s[min(len(s) - 1, int(len(s) * f))]

    print(f"回放 {os.path.basename(path)}  样本 {len(rows)}  时长 {rows[-1]['t'] - rows[0]['t']:.0f}s")
    print(f"下蹲阈值 {thr:.0f}px（{p.get('crouch_hands')} 手，确认窗 {p.get('crouch_confirm_ms')}ms）\n")

    print("① 手刚进画面时 press 的走向（应快速收敛到 0 附近，而不是卡在 -160）")
    shown = warm[:10] + ([("…", 0.0)] if len(warm) > 10 else [])
    for t, pr in shown:
        print(f"   t={t:>7}s  press={pr:+7.1f}" if t != "…" else "   …")
    print("\n② 收敛后 press 分布（正=手在原点下方）")
    print(f"   p50 {q(presses, .5):+6.0f}   p75 {q(presses, .75):+6.0f}   "
          f"p90 {q(presses, .90):+6.0f}   p99 {q(presses, .99):+6.0f}   max {max(presses or [0]):+6.0f}")
    over = sum(1 for v in presses if v >= thr)
    print(f"   过线(≥{thr:.0f}) 帧 {over}/{len(presses)} = {over / max(1, len(presses)) * 100:.1f}%")
    print(f"\n③ 下蹲触发 {len(onsets)} 次，累计蹲住 {hold_s:.1f}s")
    if onsets:
        print("   触发时刻：" + "  ".join(f"{t:.1f}s" for t in onsets[:12]))
    else:
        print("   一次都没触发 —— 要么这段区间没做下压动作，要么参数仍不合适")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
