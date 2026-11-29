#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""稳定性能测量：预热后统计各阶段的稳态峰值（排除首次资源生成）。"""
from __future__ import annotations

import os
import sys
import tempfile
import time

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


def run(prewarm: bool) -> dict:
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    cam = g.renderer.cam
    g.player.x, g.player.facing = 30.0, 1
    cam.x = 30.0
    g.level.engage_boss()
    boss = g.level.boss
    boss.x = 32.0
    boss.dead = False
    boss.entrance_state = "running"
    boss.entrance_t = 0.1
    cam.set_bounds(g.level)

    DT = 1.0 / 60.0
    stages = [
        ("entrance", 90, None),
        ("combat", 90, lambda: (setattr(boss, "entrance_state", "done"), setattr(g.level, "boss_engaged", True))),
        ("execution", 90, lambda: (setattr(boss, "dead", True), setattr(boss, "death_t", 0.2))),
        ("restore", 90, lambda: setattr(boss, "death_t", 99.0)),
    ]

    out = {}
    for name, frames, setup in stages:
        if setup:
            setup()
        # 每阶段先跑 60 帧预热（含跨档首次生成），再统计 60 帧稳态
        for _ in range(60):
            g._render(0.0, DT)
        times = []
        for _ in range(60):
            t = time.perf_counter()
            g._render(0.0, DT)
            times.append((time.perf_counter() - t) * 1000)
        avg = sum(times) / len(times)
        p95 = sorted(times)[int(len(times) * 0.95) - 1]
        out[name] = (avg, p95, max(times))
    pygame.quit()
    return out


def main() -> None:
    for label in ("run1", "run2"):
        r = run(True)
        print(label)
        for name, (avg, p95, peak) in r.items():
            print(f"  {name:10s} avg={avg:6.2f}ms p95={p95:6.2f}ms peak={peak:6.2f}ms")


if __name__ == "__main__":
    main()
