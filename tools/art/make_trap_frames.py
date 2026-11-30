#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""处理 art-source/陷阱 与 art-source/路障 新素材，输出游戏用资源。

输出：
  assets/environment/spike.png       普通地刺单图（整图上下位移做伸缩）
  assets/environment/bomb_0..4.png   炸弹陷阱 5 帧（引信×2 / 爆炸×2 / 烟尘×1）
  assets/environment/stone_wall.png  祠堂石墙贴图

旧的伸缩地刺 5 帧（spike_0..4）已废弃：改用单张普通地刺 + 代码位移动画，
这样伸缩速度/周期可随时调，不再受素材帧数束缚。

抠图复用 make_1125_frames.cutout：逐图采样底色 + 只删与边缘连通的背景。
"""
from __future__ import annotations

import json
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
# HERE = tools/art/，仓库根在其上两级
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
from make_1125_frames import _flood_background, cutout  # noqa: E402

DST = os.path.join(ROOT, "drumbeat-m0", "assets", "environment")
MANIFEST = os.path.join(ROOT, "drumbeat-m0", "assets", "manifest.json")

SPIKE_SRC = "art-source/陷阱/普通地刺/常规地刺陷阱.jpeg"
BOMB_SRC = [
    "art-source/陷阱/炸弹/炸弹爆炸1.png",
    "art-source/陷阱/炸弹/炸弹爆炸2.png",
    "art-source/陷阱/炸弹/炸弹爆炸3.png",
    "art-source/陷阱/炸弹/炸弹爆炸4.png",
    "art-source/陷阱/炸弹/炸弹爆炸5.png",
]
STONE_SRC = "art-source/路障/石墙.jpeg"
SPIKE_W = 220
BOMB_W = 256
STONE_W = 256


def save_frame(crop: Image.Image, path: str, width: int) -> Image.Image:
    h = max(1, round(crop.height * width / max(1, crop.width)))
    img = crop.resize((width, h), Image.LANCZOS)
    img.save(path)
    return img


def cutout_bomb(img: Image.Image) -> Image.Image:
    """炸弹专用抠图：先按通用 cutout 保住完整主体（含黑色弹体、烟尘），
    再剔除「被爆炸强光照亮的粉色背景」。

    泛光特征是 R/G/B 全高的浅白（R-B≈0），粉色底 R-B≈60，爆炸橙红
    R-B 可达 200+。直接用 R-B 阈值会把黑弹体（R-B≈0）一起删掉，所以
    改为：从边缘 flood fill 时，除了「色距接近底色」，也允许穿过
    「浅白泛光」（亮度高且 R-B 小于粉底色距），但不允许穿过深色主体。
    """
    import numpy as np

    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    h, w = a.shape[:2]
    border = np.concatenate([a[:10].reshape(-1, 3), a[-10:].reshape(-1, 3),
                             a[:, :10].reshape(-1, 3), a[:, -10:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    d = np.max(np.abs(a - bg), axis=2)
    rb = a[:, :, 0] - a[:, :, 2]
    bg_rb = float(bg[0] - bg[2])

    # 背景种子：近底色（d<40）或高亮浅白泛光（整体亮且 R-B 明显小于粉底）
    bright = a.min(axis=2) > 150
    seed = (d < 40) | (bright & (rb < bg_rb - 15))
    bg_mask = _flood_background(seed)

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
        raise RuntimeError("empty bomb cutout")
    return rgba.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))


def main() -> None:
    os.makedirs(DST, exist_ok=True)
    made: list[dict] = []

    # 废弃旧伸缩地刺 5 帧
    for i in range(5):
        old = os.path.join(DST, f"spike_{i}.png")
        if os.path.exists(old):
            os.remove(old)
            print(f"removed legacy {os.path.basename(old)}")

    # 普通地刺单图
    src = os.path.join(ROOT, SPIKE_SRC)
    crop = cutout(Image.open(src))
    img = save_frame(crop, os.path.join(DST, "spike.png"), SPIKE_W)
    made.append({"source": SPIKE_SRC.replace("art-source/", ""), "output": "environment/spike.png",
                 "category": "environment", "native_size": [crop.width, crop.height],
                 "final_size": [img.width, img.height], "state": "spike"})
    print(f"{os.path.basename(SPIKE_SRC):24s} -> spike.png        {crop.size} -> {img.size}")

    # 炸弹 5 帧
    for i, rel in enumerate(BOMB_SRC):
        src = os.path.join(ROOT, rel)
        crop = cutout_bomb(Image.open(src))
        out = f"bomb_{i}.png"
        img = save_frame(crop, os.path.join(DST, out), BOMB_W)
        made.append({"source": rel.replace("art-source/", ""), "output": f"environment/{out}",
                     "category": "environment", "native_size": [crop.width, crop.height],
                     "final_size": [img.width, img.height], "state": f"bomb_{i}"})
        print(f"{os.path.basename(rel):24s} -> {out:14s} {crop.size} -> {img.size}")

    # 石墙
    src = os.path.join(ROOT, STONE_SRC)
    crop = cutout(Image.open(src))
    img = save_frame(crop, os.path.join(DST, "stone_wall.png"), STONE_W)
    made.append({"source": STONE_SRC.replace("art-source/", ""), "output": "environment/stone_wall.png",
                 "category": "environment", "native_size": [crop.width, crop.height],
                 "final_size": [img.width, img.height], "state": "stone_wall"})
    print(f"{os.path.basename(STONE_SRC):24s} -> stone_wall.png   {crop.size} -> {img.size}")

    with open(MANIFEST, encoding="utf-8") as f:
        man = json.load(f)
    man["assets"] = [a for a in man["assets"]
                     if not str(a.get("source", "")).startswith(("陷阱/", "路障/"))]
    man["assets"].extend(made)
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    print(f"manifest updated: +{len(made)} assets")


if __name__ == "__main__":
    main()
