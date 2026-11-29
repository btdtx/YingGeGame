#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""陷阱定点截图：地刺收起/伸出 + 炸弹各状态，输出到 trap_preview_out/。"""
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

OUT = os.path.join(ROOT, "trap_preview_out")


def shot(g: Game, name: str) -> None:
    g.renderer.cam.x = g.player.x          # 相机跟随到玩家，否则陷阱在画面外
    surf = pygame.Surface((1280, 720), pygame.SRCALPHA)
    g.renderer.draw_world(surf, g.level, g.player, g.combat)
    pygame.image.save(surf, os.path.join(OUT, name))
    print("saved", name)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"

    # 地刺 x=9：收起 / 半伸 / 全伸
    hz = g.level.hazard_rects[0]
    g.player.x = hz.x + 0.9
    g.player.y = 0.0
    for label, cycle_t in [("spike_down", 0.0),
                           ("spike_mid", g.level.spike_up_s / 2.0),
                           ("spike_up", g.level.spike_up_s + g.level.spike_hold_s / 2.0)]:
        g.level.trap_t = cycle_t
        g.level.update_traps(0.0, None)
        shot(g, label + ".png")

    # 炸弹 x=21：idle / fuse / 三帧爆炸 / 烟尘
    b = g.level.bombs[0]
    g.player.x = b.rect.x + 2.4
    b.reset()
    shot(g, "bomb_idle.png")
    b.state = "fuse"; b.t = b.fuse_s * 0.6; b.frame = 1
    shot(g, "bomb_fuse.png")
    for i, fr in enumerate([2, 3]):
        b.state = "blast"; b.t = b.blast_s * (i / 2.0); b.frame = fr
        shot(g, f"bomb_blast_{fr}.png")
    b.state = "smoke"; b.t = b.smoke_s / 2.0; b.frame = 4
    shot(g, "bomb_smoke.png")


if __name__ == "__main__":
    main()
