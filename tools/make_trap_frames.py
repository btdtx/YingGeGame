#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""处理 art-source/陷阱 与 art-source/路障 新素材，输出游戏用资源。

输出：
  assets/environment/spike_0..4.png  伸缩地刺 5 帧（伸出/收起）
  assets/environment/stone_wall.png  祠堂石墙贴图

抠图复用 make_1125_frames.cutout：逐图采样底色 + 只删与边缘连通的背景，
保留金属刺与石材本体，不做大面积半透明处理。
"""
from __future__ import annotations

import json
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from make_1125_frames import cutout  # noqa: E402

DST = os.path.join(ROOT, "drumbeat-m0", "assets", "environment")
MANIFEST = os.path.join(ROOT, "drumbeat-m0", "assets", "manifest.json")

SPIKE_SRC = [
    "art-source/陷阱/伸缩地刺/伸缩地刺 (1).jpeg",
    "art-source/陷阱/伸缩地刺/伸缩地刺 (2).jpeg",
    "art-source/陷阱/伸缩地刺/伸缩地刺 (3).jpeg",
    "art-source/陷阱/伸缩地刺/伸缩地刺 (4).jpeg",
    "art-source/陷阱/伸缩地刺/伸缩地刺 (5).jpeg",
]
STONE_SRC = "art-source/路障/石墙.jpeg"
SPIKE_W = 220
STONE_W = 256


def save_frame(crop: Image.Image, path: str, width: int) -> Image.Image:
    h = max(1, round(crop.height * width / max(1, crop.width)))
    img = crop.resize((width, h), Image.LANCZOS)
    img.save(path)
    return img


def main() -> None:
    os.makedirs(DST, exist_ok=True)
    made: list[dict] = []
    for i, rel in enumerate(SPIKE_SRC):
        src = os.path.join(ROOT, rel)
        crop = cutout(Image.open(src))
        out = f"spike_{i}.png"
        img = save_frame(crop, os.path.join(DST, out), SPIKE_W)
        made.append({"source": rel.replace("art-source/", ""), "output": f"environment/{out}",
                     "category": "environment", "native_size": [crop.width, crop.height],
                     "final_size": [img.width, img.height], "state": f"spike_{i}"})
        print(f"{os.path.basename(rel):24s} -> {out:14s} {crop.size} -> {img.size}")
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
