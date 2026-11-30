#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_tight_fireballs.py — 去掉火球素材 128px 画布的透明留白，生成紧凑火球帧。

背景：火球原素材 128x128，可见火焰本体仅约 57x34px，四周大片透明区。
此前 render_px=124 时实际可见火焰只有约 55px，且旋转会绕图片中心公转。

本脚本：
  1. 裁掉透明边，得到火焰本体 bbox
  2. 统一放到一组等尺寸的紧凑画布中（所有帧共用同一尺寸，中心即火焰中心）
  3. 输出 fireball_tight_0X.png（只保留右向一套：发射时按角度旋转即可指向任意方向）

输出尺寸记为 WxH，运行时按「可见宽度 = render_px」等比缩放。
"""
from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image

# 本脚本位于 tools/art/，仓库根在上两级
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "drumbeat-m0", "assets", "characters", "boss", "fireball")
META = os.path.join(SRC, "tight_meta.json")
THR = 8


def main() -> None:
    crops = []
    for i in range(1, 5):
        im = Image.open(os.path.join(SRC, f"fireball_{i:02d}.png")).convert("RGBA")
        a = np.asarray(im)[:, :, 3]
        ys, xs = np.nonzero(a > THR)
        crops.append(im.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)))

    # 统一画布：所有帧取最大宽高，火焰居中（旋转时围绕此中心=火焰中心）
    W = max(c.width for c in crops)
    H = max(c.height for c in crops)
    for i, crop in enumerate(crops, start=1):
        canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        canvas.alpha_composite(crop, ((W - crop.width) // 2, (H - crop.height) // 2))
        out = os.path.join(SRC, f"fireball_tight_{i:02d}.png")
        canvas.save(out)
        print(f"fireball_tight_{i:02d}.png  {W}x{H}")

    with open(META, "w", encoding="utf-8") as f:
        json.dump({"w": W, "h": H, "source": "fireball_0X.png 裁透明边并居中",
                   "note": "渲染时按可见宽度=render_px 等比缩放；旋转围绕画布中心=火焰中心"},
                  f, ensure_ascii=False, indent=1)
    print(f"meta -> {META}")


if __name__ == "__main__":
    main()
