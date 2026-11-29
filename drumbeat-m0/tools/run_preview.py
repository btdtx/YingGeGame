#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全新跑动素材定点截图：左右各相位 / 待机对照 / Boss 变焦下跑动。

用法（在 drumbeat-m0 目录下）：python tools/run_preview.py
输出到 run_preview_out/。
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

OUT = os.path.join(ROOT, "run_preview_out")
DIST = float(DATA.assist["run_frame_dist"])
PHASES = (0, 6, 12, 18)


def settle(g: Game, frames: int = 90) -> None:
    for _ in range(frames):
        g._render(0.0, 1.0 / 60.0)


def shot(g: Game, name: str) -> None:
    pygame.image.save(g.screen, os.path.join(OUT, name + ".png"))
    print("saved", name, "zoom=", round(g.renderer.cam.zoom, 3))


def set_phase(g: Game, facing: int, frame: int, moving: bool = True) -> None:
    p, r = g.player, g.renderer
    p.facing = facing
    p.vx = 8.0 * facing if moving else 0.0
    p.on_ground = True
    p.sliding = False
    p.crouching = False
    p.dead = False
    r._last_px = p.x
    r._anim_dist = frame * DIST          # 直接锁定帧相位
    g._render(0.0, 1.0 / 60.0)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    cam = g.renderer.cam
    p = g.player

    p.x = 8.0
    cam.x = p.x + 2.5
    cam.zoom = cam.target_zoom = 1.0
    settle(g)

    print("=== 右向跑动 4 相位 ===")
    for f in PHASES:
        set_phase(g, 1, f)
        shot(g, f"r_{f:02d}")

    print("=== 左向跑动 4 相位 ===")
    for f in PHASES:
        set_phase(g, -1, f)
        shot(g, f"l_{f:02d}")

    print("=== 待机对照（道具差异，用户已确认接受） ===")
    set_phase(g, 1, 0, moving=False)
    shot(g, "idle_right")

    # 变焦必须用真实 Boss 状态驱动：_render 内的 _update_camera 会把
    # 手工设置的 zoom/target_zoom 重置回常态 1.0，直接赋值是无效的。
    print("=== Boss 战斗拉远档 0.88x 下跑动 ===")
    g.level.engage_boss()
    boss = g.level.boss
    boss.entrance_state = "done"
    g.level.boss_engaged = True
    p.x = boss.x - 4.0
    cam.x = p.x
    settle(g, 200)
    set_phase(g, 1, 9)
    shot(g, "boss_zoom_run")

    print("=== 登场特写 1.3x 下跑动 ===")
    boss.entrance_state = "running"
    boss.entrance_t = 0.3
    boss.begin_entrance()
    boss.entrance_t = 0.3
    p.x = boss.x - 6.0
    settle(g, 200)
    set_phase(g, -1, 15)
    shot(g, "closeup_run")


if __name__ == "__main__":
    main()
