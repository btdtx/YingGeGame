"""手势轨迹回看：把 `logs/gesture-*.jsonl` 画成时序图（《开发（1）》P1 第 1 条）。

调参不用再靠猜——dx/dy 曲线、阈值线、触发点画在同一张图上，
「手微动会不会误走」「回中停得干不干脆」「跳/蹲幅度够不够」一眼归因。

用法（在 drumbeat-m0 目录下）：
    python tools/gesture_trace.py                 # 自动取 logs/ 里最新一条
    python tools/gesture_trace.py logs/gesture-20261204-120000.jsonl
    python tools/gesture_trace.py xxx.jsonl --show
输出：与 jsonl 同目录的 `<同名>.png`
"""
from __future__ import annotations

import glob
import json
import os
import sys


def latest_log() -> str:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cands = sorted(glob.glob(os.path.join(here, "logs", "gesture-*.jsonl")))
    if not cands:
        cands = sorted(glob.glob(os.path.join(os.getcwd(), "logs", "gesture-*.jsonl")))
    if not cands:
        raise SystemExit("[err] 没找到 logs/gesture-*.jsonl —— 先用 --pose 跑一局手势模式")
    return cands[-1]


def load(path: str) -> tuple[dict, list[dict]]:
    meta: dict = {}
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("type") == "meta":
                meta = obj
            else:
                rows.append(obj)
    return meta, rows


def main(argv: list[str]) -> int:
    import matplotlib

    if "--show" not in argv:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # 中文标签：Windows 上优先微软雅黑/黑体，避免方块字
    matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False

    args = [a for a in argv[1:] if not a.startswith("--")]
    path = args[0] if args else latest_log()
    meta, rows = load(path)
    if not rows:
        raise SystemExit(f"[err] {path} 里没有样本")

    params = meta.get("params", {})
    off = float(params.get("walk_offset_px", 70.0))
    rearm = float(params.get("walk_rearm_px", 40.0))
    jump = float(params.get("jump_up_px", 55.0))
    crouch = float(params.get("crouch_down_px", 45.0))

    t = [r["t"] for r in rows]
    dxl = [r["l"][0] for r in rows]
    dxr = [r["r"][0] for r in rows]
    dyl = [r["l"][1] for r in rows]
    dyr = [r["r"][1] for r in rows]

    fig, axes = plt.subplots(3, 1, figsize=(13, 8), sharex=True,
                             gridspec_kw={"height_ratios": [1.2, 1.0, 0.9]})
    ax = axes[0]
    ax.plot(t, dxr, color="#c0392b", lw=1.2, label="右手 dx")
    ax.plot(t, dxl, color="#2c6fbb", lw=1.2, label="左手 dx")
    ax.axhline(off, color="#c0392b", ls="--", lw=0.8)
    ax.axhline(-off, color="#2c6fbb", ls="--", lw=0.8)
    ax.axhline(rearm, color="#999", ls=":", lw=0.8)
    ax.axhline(-rearm, color="#999", ls=":", lw=0.8)
    ax.axhspan(-rearm, rearm, color="#eeeeee", zorder=0)
    ax.set_ylabel("dx (px)")
    ax.set_title("手势轨迹回看 — 实线=手掌横移，虚线=起走阈值，点线=回中阈值")
    ax.legend(loc="upper right", fontsize=8)

    ax = axes[1]
    ax.plot(t, dyr, color="#c0392b", lw=1.2, label="右手 dy↑")
    ax.plot(t, dyl, color="#2c6fbb", lw=1.2, label="左手 dy↑")
    ax.axhline(jump, color="#8e6b00", ls="--", lw=0.8, label=f"起跳 {jump:.0f}")
    ax.axhline(-crouch, color="#3b6b3b", ls="--", lw=0.8, label=f"下蹲 {crouch:.0f}")
    ax.set_ylabel("dy (px，向上为正)")
    ax.legend(loc="upper right", fontsize=8)

    ax = axes[2]
    for name, color in (("left", "#2c6fbb"), ("right", "#c0392b")):
        ys = [r["w"][0] if name == "left" else r["w"][1] for r in rows]
        ax.plot(t, ys, color=color, lw=1.0, label=f"走位档 {name}")
    colors = {"attack": "#d35400", "finisher": "#8e44ad",
              "jump": "#16a085", "dash": "#2d3436"}
    for r in rows:
        for ev in r.get("ev", []) or []:
            a = ev.get("a")
            ax.axvline(ev.get("t", r["t"]), color=colors.get(a, "#666"),
                       lw=1.0, alpha=0.85)
            ax.text(ev.get("t", r["t"]), 1.05, a, rotation=90, fontsize=7,
                    color=colors.get(a, "#666"), va="bottom")
    ax.set_ylabel("走位档（-1/0/+1）")
    ax.set_xlabel("时间 (s)")
    ax.set_ylim(-1.8, 1.8)
    ax.legend(loc="lower right", fontsize=8)

    out = os.path.splitext(path)[0] + ".png"
    fig.tight_layout()
    fig.savefig(out, dpi=130)
    print(f"已输出 {out}（{len(rows)} 帧）")
    if "--show" in argv:
        plt.show()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
