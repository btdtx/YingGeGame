#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 2 机关定点截图：节拍踏板的实体/预警/淡出、鼓门开合、机关锁门、鼓石墙、弹跳鼓。

用法（在 drumbeat-m0 目录下）：python tools/beat_preview.py
输出到 beat_preview_out/。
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

OUT = os.path.join(ROOT, "beat_preview_out")


def settle(g: Game, frames: int = 60) -> None:
    for _ in range(frames):
        g._render(0.0, 1.0 / 60.0)


def shot(g: Game, name: str) -> None:
    pygame.image.save(g.screen, os.path.join(OUT, name + ".png"))
    print("saved", name, "beat=", round(g.music.beat_pos, 2),
          "zone=", g.level.current_zone_id)


def place(g: Game, x: float, y: float, beat: float) -> None:
    """把玩家放到指定位置，并把拍位钉在指定值（截图要可复现，不能靠跑时间）。"""
    p = g.player
    p.x, p.y = x, y
    p.on_ground = True
    p.climbing = False
    g.level.update_zone(x)
    g.music.beat_pos = beat
    g.level.update_beat(beat, 90.0)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g._apply_level(1)
    g.state = "playing"

    # 1 节拍踏板：窗口内实体（站在 48.6 的梯顶，向东看 50–53 的板）
    place(g, 49.0, 3.4, 0.5)
    settle(g, 30)
    shot(g, "01_platform_solid")

    # 2 预警：剩余 1.6 拍，慢闪
    place(g, 49.0, 3.4, 1.4)
    settle(g, 6)
    shot(g, "02_platform_warn")

    # 3 淡出：窗口刚结束 0.09 拍，板半透明并开始落下
    place(g, 49.0, 3.4, 3.09)
    settle(g, 2)
    shot(g, "03_platform_fade")

    # 4 鼓门闭合：站在 42.6 看 44.8 的鼓门
    place(g, 42.6, 0.0, 2.6)
    settle(g, 30)
    shot(g, "04_beat_gate_closed")

    # 5 鼓门开启：窗口内，两扇门板收起
    place(g, 42.6, 0.0, 0.5)
    settle(g, 30)
    shot(g, "05_beat_gate_open")

    # 6 锁门（未解锁）：站在 63.6，牌坊里是关着的木门 + 金锁
    place(g, 63.6, 0.0, 0.5)
    settle(g, 40)
    shot(g, "06_locked_gate")

    # 7 机关：站在挑台 52.9，旁边吊着金环
    place(g, 52.9, 3.4, 0.5)
    settle(g, 30)
    shot(g, "07_switch")

    # 8 机关触发：金环常亮 + 扩散余辉
    g.level.update_switches(g.player.aabb())
    settle(g, 6)
    shot(g, "08_switch_pressed")

    # 9 解锁后的锁门：门板淡出，只剩牌坊框
    place(g, 63.6, 0.0, 0.5)
    settle(g, 40)
    shot(g, "09_locked_gate_open")

    # 9 鼓石墙：广场 18.6 的 4.0 高破壁
    place(g, 16.6, 0.0, 0.5)
    settle(g, 30)
    shot(g, "10_breakable")

    # 10 墙被打裂（hp 剩 1/3）
    wall = g.level.breakables[0]
    g.level.damage_breakable(wall, 24.0)
    settle(g, 20)
    shot(g, "11_breakable_cracked")
    g.level.damage_breakable(wall, 24.0)
    settle(g, 20)
    shot(g, "12_breakable_broken")

    # 12 弹跳鼓：屋顶 90 处，踩上去那一瞬的压扁
    place(g, 90.9, 0.0, 0.5)
    settle(g, 60)                 # 跨了 27 单位，要给镜头追上来的时间
    g.player.bounce_t = 0.26
    shot(g, "13_bounce")


if __name__ == "__main__":
    main()
