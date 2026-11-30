#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_attack_frames.py — 处理 art-source/hit/hitting_left 攻击素材，输出游戏可用帧。

输出（drumbeat-m0/assets/characters/player/）：
  atk_00..59.png   面朝左 60 帧（原生左向；朝右时由渲染层水平翻转）

素材实测：
  - 720x960 RGBA，玫红渐变纯底（约 235,58,125），100% 不透明，需抠图
  - 60 帧是一条完整的三段连招，不是循环：
      01-06 站立预备 → 07 起手 → 08 突刺命中（带速度线）→ 09-16 收势定住
      → 17 抬槌 → 18-24 过顶蓄力 → 25 落槌 → 26-28 收臂
      → 29 起腿 → 30-31 蹬出 → 32-40 踢腿定住 → 41-47 收腿归位 → 48-60 回站立
  - 只有左向一套，右向按翻转处理（攻击是一次性动作，翻转不产生"左右不一致"问题）

处理规则：
  1. 复用跑动素材的玫红底抠图 `cutout_run`（同底色、同判据）
  2. 全部 60 帧共用「原图坐标系下的全局统一裁剪框」，逐帧位置完全稳定，
     不因各帧 bbox 不同而左右抖动——这是"丝滑"的前提
  3. 按脚底锚点水平定位：以站立帧的脚部重心对齐画布中线，保证出招时
     角色前倾/踢腿不会把身体整体推离碰撞盒中心
  4. 按 TARGET_HEIGHT=149 归一（与 run/idle 一致），脚底贴底，输出 176x176
  5. 贴边渐隐：原素材第 08-16 帧的鼓槌被画面左缘生硬切断（右缘是飘带），
     直接输出会在游戏里留下一条竖直硬边。对这些贴边帧在受影响的一侧
     做 EDGE_FADE_PX 宽的 alpha 渐隐，硬切口就变成速度线自然的收尾。
"""
from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image

from make_run_frames import cutout_run
from make_1125_frames import _flood_background  # noqa: F401  确认依赖可用

# 本脚本位于 tools/art/，仓库根在上两级
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "art-source", "hit", "hitting_left")
DST = os.path.join(ROOT, "drumbeat-m0", "assets", "characters", "player")
MANIFEST = os.path.join(ROOT, "drumbeat-m0", "assets", "manifest.json")

TARGET_HEIGHT = 149.0
CANVAS_W, CANVAS_H = 176, 176
FRAME_COUNT = 60
# 站立帧（动作首尾），用于求「脚部重心」水平锚点
IDLE_FRAMES = list(range(0, 6)) + list(range(52, 60))
# 贴边渐隐宽度（原图像素）：只作用于被源图边缘切断的那一侧
EDGE_FADE_PX = 12
EDGE_TOUCH_PX = 3


def load_frames() -> list[tuple[Image.Image, np.ndarray, tuple[int, int, int, int]]]:
    out = []
    for i in range(FRAME_COUNT):
        path = os.path.join(SRC, f"{i + 1:02d}.png")
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        img = Image.open(path).convert("RGBA")
        alpha = cutout_run(img)
        ys, xs = np.nonzero(alpha > 64)
        if ys.size == 0:
            raise RuntimeError(f"empty cutout: {path}")
        out.append((img, alpha, (int(xs.min()), int(ys.min()),
                                 int(xs.max()) + 1, int(ys.max()) + 1)))
    return out


def foot_center_x(alpha: np.ndarray) -> float:
    """脚部重心 x：只取画面下 12% 的不透明像素，避开飘带与鼓槌。"""
    ys, xs = np.nonzero(alpha > 64)
    if ys.size == 0:
        return 0.0
    cut = ys.max() - int((ys.max() - ys.min()) * 0.12)
    sel = xs[ys >= cut]
    return float(np.median(sel)) if sel.size else float(np.median(xs))


def fade_cut_edge(alpha: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    """把「被源图边缘切断」的一侧做线性 alpha 渐隐，避免输出竖直硬边。

    只在 bbox 真的贴到源图边缘时才处理，且只影响最靠边的那一条窄带——
    角色本体离边缘很远，实际只会作用在鼓槌与飘带上。
    """
    h, w = alpha.shape
    x0, _y0, x1, _y1 = box
    out = alpha.astype(np.float32)
    if x0 <= EDGE_TOUCH_PX:
        ramp = np.clip((np.arange(w, dtype=np.float32) + 0.5) / EDGE_FADE_PX, 0.0, 1.0)
        out *= ramp[None, :]
    if x1 >= w - EDGE_TOUCH_PX:
        ramp = np.clip((w - np.arange(w, dtype=np.float32) - 0.5) / EDGE_FADE_PX, 0.0, 1.0)
        out *= ramp[None, :]
    return out.astype(np.uint8)


def main() -> None:
    os.makedirs(DST, exist_ok=True)
    frames = load_frames()
    boxes = [rec[2] for rec in frames]

    gx0 = min(b[0] for b in boxes)
    gy0 = min(b[1] for b in boxes)
    gx1 = max(b[2] for b in boxes)
    gy1 = max(b[3] for b in boxes)
    w, h = gx1 - gx0, gy1 - gy0
    scale = TARGET_HEIGHT / h
    tw, th = max(1, round(w * scale)), max(1, round(h * scale))
    print(f"global box = ({gx0},{gy0})-({gx1},{gy1}) -> {w}x{h}; "
          f"scale={scale:.5f}; tile={tw}x{th}")

    # 水平锚点：站立帧脚部重心的中位数（原图坐标）→ 画布中线
    anchor = float(np.median([foot_center_x(frames[i][1]) for i in IDLE_FRAMES]))
    x_off = int(round(CANVAS_W / 2 - (anchor - gx0) * scale))
    print(f"foot anchor x={anchor:.1f} -> canvas x_off={x_off}")

    # 垂直：全部帧共用一个偏移，触地帧贴底、抬脚帧自然离地
    ymax = max(th - 1, 0)
    y_off = CANVAS_H - 1 - ymax

    if not (0 <= x_off and x_off + tw <= CANVAS_W):
        print(f"[warn] tile {tw}px 宽在 176 画布上溢出（x_off={x_off}），将裁切")

    made: list[dict] = []
    faded = 0
    for i, (img, alpha, box) in enumerate(frames):
        rgba = img.copy()
        soft = fade_cut_edge(alpha, box)
        if not np.array_equal(soft, alpha):
            faded += 1
        rgba.putalpha(Image.fromarray(soft))
        sub = rgba.crop((gx0, gy0, gx1, gy1)).resize((tw, th), Image.LANCZOS)
        canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
        canvas.alpha_composite(sub, (x_off, y_off))
        name = f"atk_{i:02d}.png"
        canvas.save(os.path.join(DST, name))
        made.append({
            "source": f"hit/hitting_left/{i + 1:02d}.png",
            "output": f"characters/player/{name}",
            "category": "player",
            "native_size": [w, h],
            "final_size": [CANVAS_W, CANVAS_H],
            "state": "atk",
            "facing": "left",
            "frame": i,
        })

    with open(MANIFEST, encoding="utf-8") as f:
        man = json.load(f)

    def is_atk_entry(a: dict) -> bool:
        base = str(a.get("output", "")).rsplit("/", 1)[-1]
        return base.startswith("atk_") and base.endswith(".png")

    man["assets"] = [a for a in man["assets"] if not is_atk_entry(a)]
    man["assets"].extend(made)
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    print(f"{FRAME_COUNT} frames -> {DST}")
    print(f"edge fade applied: {faded} frames (槌/飘带被源图切断的帧)")
    print(f"manifest updated: +{len(made)} atk frames, total {len(man['assets'])} assets")


if __name__ == "__main__":
    main()
