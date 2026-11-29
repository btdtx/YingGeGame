#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""镜头手感定点截图：常态 / 前瞻 / 登场特写 / 战斗拉远 / 处决特写 / 震动。

用法（在 drumbeat-m0 目录下）：python tools/camera_preview.py
输出到 camera_preview_out/。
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
from drumbeat.config import DATA  # noqa: E402

OUT = os.path.join(ROOT, "camera_preview_out")
Z = DATA.camera["zoom"]


def settle(g: Game, frames: int = 90) -> None:
    for _ in range(frames):
        g._render(0.0, 1.0 / 60.0)


def shot(g: Game, name: str) -> None:
    pygame.image.save(g.screen, os.path.join(OUT, name + ".png"))
    print("saved", name, "zoom=", round(g.renderer.cam.zoom, 3),
          "cam.x=", round(g.renderer.cam.x, 2))


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    cam = g.renderer.cam
    p = g.player

    # 常态：玩家在廊柱区，朝右
    p.x, p.facing = 8.0, 1
    cam.x = p.x + 2.5
    cam.zoom = cam.target_zoom = 1.0
    settle(g)
    shot(g, "01_normal")

    # 边界：贴最左墙
    p.x, p.facing = -3.0, -1
    settle(g)
    shot(g, "02_left_bound")

    # 登场特写
    g.level.engage_boss()
    boss = g.level.boss
    boss.entrance_state = "running"
    boss.entrance_t = 0.3
    boss.begin_entrance()
    boss.entrance_t = 0.3
    p.x, p.facing = boss.x - 6.0, 1
    settle(g)
    shot(g, "03_boss_entrance")

    # 战斗拉远
    boss.entrance_state = "done"
    g.level.boss_engaged = True
    p.x = boss.x - 4.0
    settle(g)
    shot(g, "04_boss_combat")

    # 处决特写
    boss.dead = True
    boss.death_t = 0.4
    boss.state = "death"
    settle(g, 60)
    shot(g, "05_execution")

    # 处决结束回常态
    boss.death_t = 99.0
    settle(g, 120)
    shot(g, "06_zoom_restored")

    # 命中震动（HUD 应保持稳定）
    boss.dead = False
    boss.white_flash_t = 0.05
    boss.hit_flash_t = 0.15
    cam.add_shake(12.0, 0.5, 0.9)
    cam.tick(0.02)
    g._render(0.0, 0.0)
    shot(g, "07_shake_flash")


if __name__ == "__main__":
    main()
