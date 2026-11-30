#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_run_frames.py — 处理 art-source/runing 全新跑步素材，输出游戏可用帧。

输出（drumbeat-m0/assets/characters/player/）：
  run_r_0..23.png   面朝右 24 帧（2 个 12 帧循环）
  run_l_0..23.png   面朝左 24 帧

素材实测（逐帧自相关比对）：
  - 720x960 RGBA，玫红渐变纯底（约 240,45,125，带噪点），需抠图
  - 左右各 60 帧 = 12 帧跑姿循环 x 5 遍；遍与遍仅轻微光影差异，无额外动作
    （起跑/转身/停步），故按用户决策左右各取前 24 帧（2 个循环）
  - 左右两套是分别绘制的，不是水平镜像 → 必须各自取帧，不做翻转
  - 素材自带脚底玫红投影横条，通用 cutout(d<30) 会残留约 3% 粉底

处理规则：
  1. cutout_run：粉色系判据 + 边缘连通域，清除渐变底与投影横条
     （判据 R>170,G<100,B>85,R-G>90,B-G>35；红裤 B 低、白刀 G 高，均不命中）
  2. 左右 48 帧共用「原图坐标系下的全局统一裁剪框」，逐帧角色位置完全稳定，
     不因各帧 bbox 不同而左右抖动
  3. 统一缩放到 TARGET_HEIGHT=149（与既有 run/idle 角色视觉高度一致）
  4. 输出统一 176x176 画布（与 idle/crouch 一致），脚底贴底、水平居中
"""
from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image

from make_1125_frames import _flood_background

# 本脚本位于 tools/art/，仓库根在上两级
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "art-source", "runing")
DST = os.path.join(ROOT, "drumbeat-m0", "assets", "characters", "player")
MANIFEST = os.path.join(ROOT, "drumbeat-m0", "assets", "manifest.json")

TARGET_HEIGHT = 149.0
CANVAS_W, CANVAS_H = 176, 176
FRAMES_PER_SIDE = 24
# (源子目录, 输出前缀, 朝向标记)
SIDES = (("runing_right", "run_r", "right"), ("runing_left", "run_l", "left"))


def cutout_run(img: Image.Image) -> np.ndarray:
    """玫红渐变底专用抠图，返回与原图同尺寸的 alpha 掩码。

    相比通用 cutout 的「与边缘中位色距离 < 30」，这里按色相直接判定粉色系：
    玫红底 (240,45,125) 命中，而角色红裤 (232,97,43)、白刀/脸谱、
    金饰均不命中。再用连通域限定「只清与画面边缘连通的粉色」，保护角色
    内部可能接近粉色的装饰。底部投影横条同样是粉色且与边缘连通，一并清掉。

    第二道兜底：脚底投影里有少量偏暗/偏白的粉色点没被粉色判据命中、且
    与边缘不连通，flood 到不了，会在角色脚下留下淡粉小点。这些点与背景
    中位色的距离仍很小，而角色本体（红/白/金/绿/淡紫）与玫红底距离都很大，
    故再用「全局色距 < 60」安全清除，不要求连通。
    """
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    h, w = a.shape[:2]
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    pink = (r > 170) & (g < 100) & (b > 85) & (r - g > 90) & (b - g > 35)
    bg = _flood_background(pink)
    border = np.concatenate([a[:10].reshape(-1, 3), a[-10:].reshape(-1, 3),
                             a[:, :10].reshape(-1, 3), a[:, -10:].reshape(-1, 3)])
    bg_col = np.median(border, axis=0)
    near_bg = np.max(np.abs(a - bg_col), axis=2) < 60
    # 脚底投影还有一层「被照亮的亮粉」(约 255,108,179)，与背景中位色距约 63，
    # 刚好越过上面的兜底阈值且不与边缘连通。单纯放宽色距会误伤角色暗红描边
    # (色距约 101)，故按色相单独判定：亮粉 R/B 都高、R-G 与 B-G 差距大，
    # 而白刀/脸谱（G 高）、红裤（B 低）、金饰（G 高）均不命中。
    bright_pink = (r > 190) & (b > 130) & (g > 70) & (r - g > 90) & (b - g > 40)
    bg = bg | near_bg | bright_pink
    return np.where(~bg, 255, 0).astype(np.uint8)


def collect(side_dir: str) -> list[tuple[Image.Image, np.ndarray, tuple[int, int, int, int]]]:
    """读入该朝向前 24 帧，返回 (原图, alpha, 该帧非透明 bbox)。"""
    out = []
    for i in range(1, FRAMES_PER_SIDE + 1):
        path = os.path.join(SRC, side_dir, f"{i:02d}.png")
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


def main() -> None:
    os.makedirs(DST, exist_ok=True)
    sides = {prefix: (collect(src), facing) for src, prefix, facing in SIDES}

    # 全局统一裁剪框：左右共用，保证两套角色显示尺寸与相对位置完全一致
    all_boxes = [rec[2] for frames, _ in sides.values() for rec in frames]
    gx0 = min(b[0] for b in all_boxes)
    gy0 = min(b[1] for b in all_boxes)
    gx1 = max(b[2] for b in all_boxes)
    gy1 = max(b[3] for b in all_boxes)
    w, h = gx1 - gx0, gy1 - gy0
    scale = TARGET_HEIGHT / h
    tw, th = max(1, round(w * scale)), max(1, round(h * scale))
    print(f"global box = ({gx0},{gy0})-({gx1},{gy1}) -> {w}x{h}; "
          f"scale={scale:.5f}; tile={tw}x{th}")

    # 先统一裁切缩放，再计算所有帧共用的垂直偏移，让脚底精确贴画布底部。
    # 若逐帧按各自 bbox 对齐，角色会因跑动中脚的起落而上下跳动，这里保持
    # 统一偏移：触地帧贴底，抬脚帧自然离地，位置稳定不漂移。
    tiles: list[tuple[str, int, str, Image.Image]] = []
    for src, prefix, facing in SIDES:
        frames, _ = sides[prefix]
        for i, (img, alpha, _box) in enumerate(frames):
            rgba = img.copy()
            rgba.putalpha(Image.fromarray(alpha))
            sub = rgba.crop((gx0, gy0, gx1, gy1))
            tiles.append((prefix, i, facing, sub.resize((tw, th), Image.LANCZOS)))
        print(f"{src:14s} -> {prefix}_0..{FRAMES_PER_SIDE - 1}.png  ({FRAMES_PER_SIDE} frames)")

    ymax = 0
    for _p, _i, _f, t in tiles:
        ys = np.nonzero(np.asarray(t)[:, :, 3] > 64)[0]
        if ys.size:
            ymax = max(ymax, int(ys.max()))
    y_off = CANVAS_H - 1 - ymax
    print(f"foot align: lowest opaque y={ymax}/{th}, canvas y_off={y_off}")

    made: list[dict] = []
    for prefix, i, facing, small in tiles:
        canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
        canvas.alpha_composite(small, ((CANVAS_W - tw) // 2, y_off))
        name = f"{prefix}_{i}.png"
        canvas.save(os.path.join(DST, name))
        made.append({
            "source": f"runing/{'runing_right' if facing == 'right' else 'runing_left'}/{i + 1:02d}.png",
            "output": f"characters/player/{name}",
            "category": "player",
            "native_size": [w, h],
            "final_size": [CANVAS_W, CANVAS_H],
            "state": prefix,
            "facing": facing,
            "frame": i,
        })

    # manifest 幂等更新：移除所有旧 run_* 与上次生成的 run_r_/run_l_ 条目
    with open(MANIFEST, encoding="utf-8") as f:
        man = json.load(f)

    def is_run_entry(a: dict) -> bool:
        out = str(a.get("output", ""))
        base = out.rsplit("/", 1)[-1]
        return base.startswith(("run_", "run_r_", "run_l_")) and base.endswith(".png")

    man["assets"] = [a for a in man["assets"] if not is_run_entry(a)]
    man["assets"].extend(made)
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    print(f"manifest updated: +{len(made)} run frames, total {len(man['assets'])} assets")


if __name__ == "__main__":
    main()
