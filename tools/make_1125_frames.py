#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_1125_frames.py — 处理 art-source/11.25 新增角色素材，输出游戏可用帧。

输出（drumbeat-m0/assets/characters/player/）：
  idle_r_0..3.png / idle_l_0..3.png   左右待机各 4 帧
  crouch_r.png / crouch_l.png         左右下蹲预备帧
  crouch_atk_0..2.png                 蹲姿攻击 1/2/3

统一规则：
  - 品红底 (#F11B71) 抠透明，边缘做轻微羽化
  - 按统一像素比例缩放（所有帧同一 scale），保证角色视觉尺寸一致
  - 脚底对齐画布底部，画布宽度留足攻击时的武器伸展
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "art-source", "11.25")
DST = os.path.join(ROOT, "drumbeat-m0", "assets", "characters", "player")
MANIFEST = os.path.join(ROOT, "drumbeat-m0", "assets", "manifest.json")

BG = np.array([241, 27, 113], dtype=np.int16)   # 品红底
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


def cutout(img: Image.Image) -> Image.Image:
    """品红底抠透明，返回裁到角色 bbox 的 RGBA。"""
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    d = np.abs(a - BG).max(axis=2)
    # 纯底色 -> 0；过渡区线性；角色本体 -> 255
    alpha = np.clip((d - 24) * 255 // 48, 0, 255).astype(np.uint8)
    rgba = img.convert("RGBA")
    rgba.putalpha(Image.fromarray(alpha))
    ys, xs = np.nonzero(alpha > 24)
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
