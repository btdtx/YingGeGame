#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新增障碍表现 / 火球可见碰撞与击飞专项回归。"""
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
from drumbeat.assets import Assets  # noqa: E402
from drumbeat.audio import NullAudioEngine  # noqa: E402
from drumbeat.config import DATA, FIXED_DT  # noqa: E402
from drumbeat.fireball import Fireball  # noqa: E402
from drumbeat.motion import Rect  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}  {detail}")


def main() -> int:
    pygame.init()
    pygame.display.set_mode((1280, 720))

    print("【1. 新素材加载】")
    a = Assets()
    check("普通地刺单图加载", a.trap("spike", 0) is not None)
    check("炸弹 5 帧加载", all(a.trap("bomb", i) is not None for i in range(5)))
    check("祠堂石墙贴图加载", a.trap("stone_wall", 0) is not None)

    print("【2. 地刺整图伸缩与伤害】")
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    exts = []
    for _ in range(200):
        g.level.update_traps(FIXED_DT, None)
        exts.append(g.level.spike_extend)
    check("伸缩覆盖收起与伸出", min(exts) <= 0.05 and max(exts) >= 0.99,
          f"min={min(exts):.2f}, max={max(exts):.2f}")
    check("伸出阶段才造成伤害",
          all(e >= g.level.spike_threshold for e in exts if g.level.spike_active))

    hz = g.level.hazard_rects[0]
    p = g.player
    p.x = (hz.left + hz.right) / 2.0
    p.y = 0.0
    p.on_ground = True
    p.invincible_t = 0.0
    p.hp = 100.0
    g.level.trap_t = 0.0
    g.level.spike_extend = 0.0
    g.level.spike_active = False
    g._step(FIXED_DT, 0.0)
    check("刺收起时踩上去不掉血", p.hp == 100.0, f"hp={p.hp}")
    p.x = (hz.left + hz.right) / 2.0
    p.y = 0.0
    p.on_ground = True
    p.invincible_t = 0.0
    p.hp = 100.0
    g.level.trap_t = g.level.spike_up_s + g.level.spike_hold_s / 2.0
    g.level.spike_extend = 1.0
    g.level.spike_active = True
    g._step(FIXED_DT, 0.0)
    check("刺伸出时踩上去受伤", p.hp < 100.0, f"hp={p.hp}")

    print("【3. 地面石墙碰撞】")
    wall = g.level.low_wall_rects[0]
    check("石墙碰撞盒落在地面", abs(wall.y) < 1e-6, f"y={wall.y}")
    p.respawn(wall.left - 2.0)
    for _ in range(90):
        p.step(FIXED_DT, 1.0, False, False, False)
    check("站立会被石墙挡住", p.x + p.WIDTH / 2.0 <= wall.left + 0.05,
          f"x={p.x:.2f}, wall={wall.left}")
    p.respawn(wall.left - 2.0)
    p.request_jump()
    for _ in range(90):
        p.step(FIXED_DT, 1.0, True, False, False)
    check("跳跃可越过石墙", p.x > wall.right + 0.2, f"x={p.x:.2f}")

    print("【4. 火球可见碰撞与击飞】")
    fb = Fireball(0.0, 0.0, 6.0, 0.0, 10.0)
    check("可见范围内命中", fb.overlaps_visible(Rect(1.0, -0.4, 0.5, 0.8)))
    check("画面外不误命中", not fb.overlaps_visible(Rect(2.0, -0.4, 0.5, 0.8)))
    g2 = Game()
    g2.audio = NullAudioEngine()
    g2.state = "playing"
    pl = g2.player
    pl.invincible_t = 0.0
    g2._hurt_player(10.0, 0.0, "焰弹", launch=(6.0, 7.0))
    check("火球命中后立即伤害", pl.hp < pl.max_hp, f"hp={pl.hp}")
    check("火球命中产生水平击飞", abs(pl.vx - 6.0) < 1e-6, f"vx={pl.vx}")
    check("火球命中产生上抛", pl.vy >= 7.0 - FIXED_DT * 60.0 and pl.on_ground is False,
          f"vy={pl.vy}, ground={pl.on_ground}")

    print("【5. 渲染无异常】")
    surf = pygame.Surface((1280, 720), pygame.SRCALPHA)
    g2.renderer.draw_world(surf, g2.level, g2.player, g2.combat)
    check("新素材渲染无异常", surf.get_at((640, 360)) is not None)

    print(f"\nRESULT: {PASS} PASS / {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
