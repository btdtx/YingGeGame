#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 1 分区地图定点截图：广场 / 巷道多层 / 过门瞬间 / 屋顶。

用法（在 drumbeat-m0 目录下）：python tools/zone_preview.py
输出到 zone_preview_out/。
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

from drumbeat.app import Game  # noqa: E402
from drumbeat.audio import NullAudioEngine  # noqa: E402

OUT = os.path.join(ROOT, "zone_preview_out")


def settle(g: Game, frames: int = 90) -> None:
    for _ in range(frames):
        g._render(0.0, 1.0 / 60.0)


def shot(g: Game, name: str) -> None:
    pygame.image.save(g.screen, os.path.join(OUT, name + ".png"))
    print("saved", name, "zone=", g.level.current_zone_id,
          "cam=", round(g.renderer.cam.x, 2), round(g.renderer.cam.world_min_x, 2))


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g._apply_level(1)
    g.state = "playing"
    p = g.player

    # 1 广场：地刺 + 矮墙 + 平台
    p.x, p.y, p.facing = 8.0, 0.0, 1
    p.on_ground = True
    settle(g)
    shot(g, "01_plaza")

    # 2 巷道多层：站在 3.4 的挑台上，向东能看到 2.2 的矮檐与地面巡逻兵
    p.x, p.y, p.facing = 50.5, 3.4, 1
    p.on_ground = True
    settle(g)
    shot(g, "02_alley_layered")

    # 3 攀爬：半程抓梯，检查梯子与挑台的视觉衔接
    p.x, p.y = 48.6, 1.7
    p.climbing, p.on_ground = True, False
    settle(g, 30)
    shot(g, "03_ladder")

    # 4 过门：跨过 x=36 后 8 帧，抓边界插值中的画面
    p.x, p.y = 35.6, 0.0
    p.climbing, p.on_ground = False, True
    settle(g, 20)
    p.x = 36.4
    settle(g, 8)
    shot(g, "04_gate_cross")

    # 5 屋顶：Boss 未触发前的竞技场
    p.x, p.y = 78.0, 0.0
    p.on_ground = True
    settle(g, 60)
    shot(g, "05_roof")


if __name__ == "__main__":
    main()
