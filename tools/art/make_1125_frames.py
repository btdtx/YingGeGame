#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_1125_frames.py — 处理 art-source/11.25 新增角色素材，输出游戏可用帧。

输出（drumbeat-m0/assets/characters/player/）：
  idle_r_0..3.png / idle_l_0..3.png   左右待机各 4 帧
  crouch_r.png / crouch_l.png         左右下蹲预备帧
  crouch_atk_0..2.png                 蹲姿攻击 1/2/3

统一规则：
  - 逐图采样底色，只把「与画面边缘连通」的底色区域抠成透明；
    角色内部与底色接近的脸色、粉色衣料不会被误删（修复脸部/衣服残缺）
  - 仅对贴背景的 1px 轮廓轻微羽化，角色主体保持完全不透明
  - 按统一像素比例缩放（所有帧同一 scale），保证角色视觉尺寸一致
  - 脚底对齐画布底部，画布宽度留足攻击时的武器伸展
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
from PIL import Image

# 本脚本位于 tools/art/，仓库根在上两级
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "art-source", "11.25")
DST = os.path.join(ROOT, "drumbeat-m0", "assets", "characters", "player")
MANIFEST = os.path.join(ROOT, "drumbeat-m0", "assets", "manifest.json")

TARGET_HEIGHT = 149.0                            # 待机帧目标高度（与 run 帧一致）
REFERENCE_SRC_H = 1534.0                         # 待机源 bbox 高度（定标基准）
SCALE = TARGET_HEIGHT / REFERENCE_SRC_H

# (源文件, 输出名)
JOBS = [
    ("待机帧（右1）.png", "idle_r_0.png"),
    ("待机帧（右2）.png", "idle_r_1.png"),
    ("待机帧(右3).png", "idle_r_2.png"),
    ("待机帧(右4).png", "idle_r_3.png"),
    ("待机帧（左1）.png", "idle_l_0.png"),
    ("待机帧（左2）.png", "idle_l_1.png"),
    ("待机帧(左3).png", "idle_l_2.png"),
    ("待机帧(左4).png", "idle_l_3.png"),
    ("下蹲帧（右1）.png", "crouch_r.png"),
    ("下蹲帧（左1).png", "crouch_l.png"),
    ("蹲姿攻击1.png", "crouch_atk_0.png"),
    ("蹲姿攻击2.png", "crouch_atk_1.png"),
    ("蹲姿攻击3.png", "crouch_atk_2.png"),
]


def _flood_background(seed: np.ndarray) -> np.ndarray:
    """从四边出发沿 seed 泛洪，返回「与边缘连通的底色」掩码。

    相比逐像素按色距抠图，这样不会把角色内部接近底色的脸谱、粉色衣物抠掉。
    使用扫描线压栈，2.4MP 原图约需 1 秒。
    """
    h, w = seed.shape
    seen = np.zeros_like(seed)
    stack: list[tuple[int, int]] = []
    for x in range(w):
        if seed[0, x]: stack.append((0, x))
        if seed[h - 1, x]: stack.append((h - 1, x))
    for y in range(h):
        if seed[y, 0]: stack.append((y, 0))
        if seed[y, w - 1]: stack.append((y, w - 1))
    while stack:
        y, x = stack.pop()
        if seen[y, x] or not seed[y, x]:
            continue
        x0 = x
        while x0 > 0 and seed[y, x0 - 1] and not seen[y, x0 - 1]:
            x0 -= 1
        x1 = x
        while x1 < w - 1 and seed[y, x1 + 1] and not seen[y, x1 + 1]:
            x1 += 1
        seen[y, x0:x1 + 1] = True
        for xx in range(x0, x1 + 1):
            if y > 0 and seed[y - 1, xx] and not seen[y - 1, xx]:
                stack.append((y - 1, xx))
            if y < h - 1 and seed[y + 1, xx] and not seen[y + 1, xx]:
                stack.append((y + 1, xx))
    return seen


def cutout(img: Image.Image) -> Image.Image:
    """自适应底色 + 连通区域抠图，返回裁到角色 bbox 的 RGBA。"""
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    h, w = a.shape[:2]
    border = np.concatenate([a[:10].reshape(-1, 3), a[-10:].reshape(-1, 3),
                             a[:, :10].reshape(-1, 3), a[:, -10:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    d = np.max(np.abs(a - bg), axis=2)
    bg_mask = _flood_background(d < 30)

    # 与背景相邻的 1px 边缘轻微羽化；角色主体（脸、衣服）完全不透明
    edge = np.zeros_like(bg_mask)
    edge[1:, :] |= bg_mask[:-1, :]
    edge[:-1, :] |= bg_mask[1:, :]
    edge[:, 1:] |= bg_mask[:, :-1]
    edge[:, :-1] |= bg_mask[:, 1:]
    alpha = np.where(~bg_mask, np.where(edge & (d < 90), 170, 255), 0).astype(np.uint8)

    rgba = img.convert("RGBA")
    rgba.putalpha(Image.fromarray(alpha))
    ys, xs = np.nonzero(alpha > 64)
    if ys.size == 0:
        raise RuntimeError("empty cutout")
    return rgba.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))


def make_frame(crop: Image.Image, canvas_w: int = 176, canvas_h: int = 176) -> Image.Image:
    """按统一比例缩放，脚底贴画布底部、水平居中。"""
    w = max(1, int(round(crop.width * SCALE)))
    h = max(1, int(round(crop.height * SCALE)))
    small = crop.resize((w, h), Image.LANCZOS)
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    canvas.alpha_composite(small, ((canvas_w - w) // 2, canvas_h - h))
    return canvas


def main() -> None:
    os.makedirs(DST, exist_ok=True)
    made: list[dict] = []
    for src_name, out_name in JOBS:
        src = os.path.join(SRC, src_name)
        if not os.path.exists(src):
            raise FileNotFoundError(src)
        crop = cutout(Image.open(src))
        frame = make_frame(crop)
        frame.save(os.path.join(DST, out_name))
        made.append({
            "source": f"11.25/{src_name}",
            "output": f"characters/player/{out_name}",
            "category": "player",
            "native_size": [crop.width, crop.height],
            "final_size": [frame.width, frame.height],
            "state": out_name.rsplit(".", 1)[0],
        })
        print(f"{src_name:24s} -> {out_name:20s} {crop.size} -> {frame.size}")

    # 更新 manifest（幂等：先移除旧的 11.25 条目）
    with open(MANIFEST, encoding="utf-8") as f:
        man = json.load(f)
    man["assets"] = [a for a in man["assets"] if not str(a.get("source", "")).startswith("11.25/")]
    man["assets"].extend(made)
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    print(f"manifest updated: +{len(made)} assets")


if __name__ == "__main__":
    main()
