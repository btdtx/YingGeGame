#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视差分层参数实验：试不同远景层/锚点/雾强度并截图对比。

用法（drumbeat-m0 目录下）：python tools/parallax_exp.py
输出到 parallax_exp_out/。
"""
from __future__ import annotations

import os
import sys
import tempfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("DRUMBEAT_NULL_AUDIO", "1")
os.environ.setdefault("DRUMBEAT_SAVE_DIR", os.path.join(tempfile.gettempdir(), "drumbeat_test_save"))

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import pygame  # noqa: E402

import drumbeat.hud as hudmod  # noqa: E402
from drumbeat.app import Game  # noqa: E402
from drumbeat.audio import NullAudioEngine  # noqa: E402

OUT = os.path.join(ROOT, "parallax_exp_out")

# 候选方案：(名称, 视差配置列表) —— 覆盖 天空之后、中景之前的远景层
CANDIDATES = {
    # 指南基线：单层 far，ground 锚点抬高 2.8，雾 0.45
    "a_far_guide": [("far", 0.15, 1.0, "ground", 2.8, None, 0.45)],
    # 双层远景：far(山) 更低 + far2(牌坊) 更高，雾更浓
    "b_far2_stack": [
        ("far", 0.10, 0.85, "ground", 2.4, None, 0.55),
        ("far2", 0.18, 0.85, "ground", 3.2, None, 0.5),
    ],
    # 单层但抬高更多、缩小，避免压住中景
    "c_far_high": [("far", 0.15, 0.7, "ground", 3.6, None, 0.45)],
    # top 锚点：内容从屏幕顶部一定比例开始
    "d_far_top": [("far", 0.15, 0.7, "top", 0.12, None, 0.45)],
    # 用祠堂风的远景层_4（红色屋顶建筑群）
    "e_far4": [("far4", 0.15, 0.75, "ground", 3.2, None, 0.5)],
    # top 锚点精细定位：让山峦出现在屋顶上方 y≈80~207 的天空带
    "f_far_top_up": [("far", 0.15, 0.55, "top", 0.02, None, 0.4)],
    "g_far_top_mid": [("far", 0.15, 0.55, "top", 0.06, None, 0.4)],
    # 双层：山峦在屋顶上方 + 轻雾牌坊在中景后
    "h_far_stack_top": [
        ("far", 0.10, 0.5, "top", 0.03, None, 0.5),
        ("far2", 0.18, 0.5, "top", 0.08, None, 0.45),
    ],
    # 更大缩放让山峦更明显
    "i_far_big": [("far", 0.15, 0.85, "top", -0.10, None, 0.4)],
}


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    g.player.x, g.player.facing = 12.0, 1
    g.renderer.cam.x = 12.0
    g.renderer.cam.zoom = g.renderer.cam.target_zoom = 1.0

    for name, layers in CANDIDATES.items():
        hudmod.PARALLAX_LAYERS = layers + [
            ("cloud1", 0.06, 1.00, "top", 0.06, None, 0.0),
            ("mid", 0.55, 1.15, "ground", 0.35, None, 0.0),
        ]
        g.renderer._layers.clear()
        g.renderer._sky_cache.clear()
        g.renderer._sky = None
        for _ in range(4):
            g._render(0.0, 0.0)
        pygame.image.save(g.screen, os.path.join(OUT, name + ".png"))
        print("saved", name)

    pygame.quit()


if __name__ == "__main__":
    main()
