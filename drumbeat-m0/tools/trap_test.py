#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""地刺整图伸缩 + 炸弹陷阱专项回归。"""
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
from drumbeat.config import FIXED_DT  # noqa: E402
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
    bombs = [a.trap("bomb", i) for i in range(5)]
    check("炸弹 5 帧加载", all(b is not None for b in bombs))
    check("石墙贴图加载", a.trap("stone_wall", 0) is not None)
    check("旧伸缩地刺帧已移除", all(a.trap("spike", i) is a.trap("spike", 0) for i in range(5)))

    print("【2. 地刺连续伸缩】")
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    exts = []
    for _ in range(400):
        g.level.update_traps(FIXED_DT, None)
        exts.append(g.level.spike_extend)
    check("伸出值覆盖低位", min(exts) <= 0.05, f"min={min(exts):.3f}")
    check("伸出值覆盖满位", max(exts) >= 0.99, f"max={max(exts):.3f}")
    check("伸出值连续（非跳变帧）", len(set(round(e, 2) for e in exts)) > 12,
          f"distinct={len(set(round(e, 2) for e in exts))}")
    check("收起时不致命", min(exts) < g.level.spike_threshold)

    # 踩上去伤害：收起 vs 伸出
    hz = g.level.hazard_rects[0]
    p = g.player
    p.x = (hz.left + hz.right) / 2.0
    p.y = 0.0
    p.on_ground = True
    g.level.trap_t = 0.0
    g.level.spike_extend = 0.0
    g.level.spike_active = False
    p.invincible_t = 0.0
    p.hp = 100.0
    g._step(FIXED_DT, 0.0)
    check("刺收起时踩上去不掉血", p.hp == 100.0, f"hp={p.hp}")
    p.x = (hz.left + hz.right) / 2.0
    p.y = 0.0
    p.on_ground = True
    g.level.trap_t = g.level.spike_up_s + g.level.spike_hold_s / 2.0
    g.level.spike_extend = 1.0
    g.level.spike_active = True
    p.invincible_t = 0.0
    p.hp = 100.0
    g._step(FIXED_DT, 0.0)
    check("刺伸出时踩上去受伤", p.hp < 100.0, f"hp={p.hp}")

    print("【3. 炸弹靠近触发状态机】")
    g2 = Game()
    g2.audio = NullAudioEngine()
    g2.state = "playing"
    bombs_lv = g2.level.bombs
    check("关卡配置 2 个炸弹", len(bombs_lv) == 2, f"n={len(bombs_lv)}")
    b = bombs_lv[0]
    check("初始 idle", b.state == "idle" and b.visible)

    far = Rect(100.0, 0.0, 0.9, 1.8)
    for _ in range(10):
        b.update(FIXED_DT, far)
    check("远离不触发", b.state == "idle")

    # 站在炸弹正上方：既在感应范围内，也在爆炸盒内
    stand = Rect(b.rect.x + b.rect.w / 2.0 - 0.45, 0.0, 0.9, 1.8)
    hit = b.update(FIXED_DT, stand)
    check("靠近进入引信态", b.state == "fuse" and not hit)
    check("引信态可见", b.visible)

    frames = set()
    hit_count = 0
    for _ in range(400):
        if b.update(FIXED_DT, stand):
            hit_count += 1
        frames.add((b.state, b.frame))
    check("经过全部 5 帧", {f for _, f in frames} == {0, 1, 2, 3, 4}, str(sorted(frames)))
    check("只命中一次", hit_count == 1, f"hit={hit_count}")
    check("最终进入冷却", b.state in ("cooldown", "idle"), f"state={b.state}")

    # 爆炸帧站进爆炸盒掉血
    g3 = Game()
    g3.audio = NullAudioEngine()
    g3.state = "playing"
    b3 = g3.level.bombs[0]
    p3 = g3.player
    p3.x = b3.rect.x + b3.rect.w / 2.0
    p3.y = 0.0
    p3.on_ground = True
    b3.update(FIXED_DT, p3.aabb())
    while b3.state != "blast":
        b3.update(FIXED_DT, None)
    p3.invincible_t = 0.0
    p3.hp = 100.0
    evs = g3.level.update_traps(FIXED_DT, p3.aabb())
    check("爆炸事件产出", any(e["type"] == "bomb_blast" for e in evs), str(evs))

    print("【4. 渲染无异常】")
    surf = pygame.Surface((1280, 720), pygame.SRCALPHA)
    g2.renderer.draw_world(surf, g2.level, g2.player, g2.combat)
    check("陷阱渲染无异常", surf.get_at((640, 360)) is not None)

    print(f"\nRESULT: {PASS} PASS / {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
