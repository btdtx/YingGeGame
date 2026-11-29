#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11.25 改动视觉验收：导出关键帧 PNG 供人工核对。"""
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

import pygame

from drumbeat.app import Game
from drumbeat.audio import NullAudioEngine
from drumbeat.config import FIXED_DT
from drumbeat.inputs import Press


def main() -> None:
    out = os.path.join(ROOT, "preview_out")
    os.makedirs(out, exist_ok=True)
    pygame.init()
    screen = pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    p = g.player
    r = g.renderer

    def snap(name: str) -> None:
        # 多次更新让平滑镜头收敛到玩家位置
        for _ in range(60):
            g._update_camera()
        g.renderer.cam.clear_shake()
        g._render(0.0, 0.0)
        path = os.path.join(out, name)
        pygame.image.save(screen, path)
        print("saved", path)

    # 待机（静止、朝右）
    p.x, p.y, p.vx = 20.0, 0.0, 0.0
    p.on_ground = True
    p.facing = 1
    for _ in range(30):
        r._player_state(p, g.combat, 0.05)
    snap("1125_idle_right.png")

    # 待机朝左
    p.facing = -1
    snap("1125_idle_left.png")

    # 蹲姿待机
    p.facing = 1
    p.crouching = True
    snap("1125_crouch.png")
    p.crouching = False

    # 蹲姿攻击 active 帧
    p.x, p.y = 20.0, 0.0
    p.on_ground = True
    e = g.level.enemies[0]
    e.x, e.y = 21.0, 0.0
    e.dead = False
    e.hp = 40.0
    g.combat._start("crouch_atk", 0.0, p)
    for _ in range(20):
        g.combat.update(FIXED_DT, p, g.level, 0.0)
    snap("1125_crouch_attack.png")

    # 击飞中
    if not e.launched:
        e.launch(1)
    for _ in range(24):
        e.update(FIXED_DT, p, 0.0)
    snap("1125_launch_air.png")

    # Boss 火球（普通 + 巨型）
    from drumbeat.boss import Boss
    boss = Boss(None)
    boss.x, boss.y = 46.0, 3.0
    boss.hp = boss.max_hp
    g.level.boss = boss
    g.level.boss_engaged = True
    g.level.fireballs = []
    g.level.spawn_fireball({"x": 22.0, "y": 3.2, "vx": 4.0, "vy": 1.2, "damage": 15.0})
    g.level.spawn_fireball({"x": 24.5, "y": 3.6, "vx": -3.0, "vy": 0.5, "damage": 15.0,
                            "render_px": 500, "radius_units": 0.75})
    snap("1125_fireballs.png")


if __name__ == "__main__":
    main()
