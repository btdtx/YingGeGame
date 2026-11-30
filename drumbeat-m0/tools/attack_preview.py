#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""攻击动画定点截图：三段连招的时间轴采样 + 游戏中实际尺寸的关键帧。

用法（在 drumbeat-m0 目录下）：python tools/attack_preview.py
输出到 attack_preview_out/。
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
from drumbeat.config import DATA, FRAME_MS  # noqa: E402

OUT = os.path.join(ROOT, "attack_preview_out")

PX, PY = 12.0, 0.0        # 玩家站位（广场平地）
SAMPLES = 8               # 每段采样帧数


def settle(g: Game, frames: int = 30) -> None:
    for _ in range(frames):
        g._render(0.0, 1.0 / 60.0)


def shot(g: Game, name: str) -> None:
    pygame.image.save(g.screen, os.path.join(OUT, name + ".png"))
    print("saved", name)


def pose(g: Game, aid: str, t: float) -> None:
    """把战斗状态机钉在「第 aid 招的第 t 秒」，渲染一帧可直接复现的画面。"""
    p = g.player
    p.x, p.y = PX, PY
    p.on_ground = True
    p.climbing = False
    p.dead = False
    c = g.combat
    c.attack_id = aid
    c.t = t
    c.land_t = 0.0 if aid == "dive" else None
    c.phase = c._phase_of(p)
    # 镜头钉在玩家身上：不这么做的话相机还停在上一处，角色会被拍到屏幕边缘
    cam = g.renderer.cam
    cam.x = p.x
    cam.script_x = None
    cam.clear_shake()


def total_s(aid: str) -> float:
    a = DATA.attacks[aid]
    s = float(a["startup_f"]) * FRAME_MS / 1000.0
    r = float(a["recovery_f"]) * FRAME_MS / 1000.0
    if a["active_f"] == "until_land":
        return s + 0.35 + r
    return s + float(a["active_f"]) * FRAME_MS / 1000.0 + r


def crop_actor(g: Game, pad: int = 34) -> pygame.Surface:
    """从整屏裁出角色附近的一块，方便看动作细节。"""
    p = g.player
    sx, sy = g.renderer.cam.to_screen(p.x, p.y)
    h = int(p.STAND_H * g.renderer.cam.ppu)
    rect = pygame.Rect(sx - 115 - pad, sy - h - pad, 230 + pad * 2, h + pad + 20)
    surf = pygame.Surface(rect.size)
    surf.blit(g.screen, (0, 0), rect)
    return surf


def timeline(g: Game, aid: str, tag: str) -> None:
    total = total_s(aid)
    tiles = []
    for i in range(SAMPLES):
        t = total * i / (SAMPLES - 1)
        pose(g, aid, t)
        g._render(0.0, 0.0)          # dt=0：镜头不再漂移，采样才可比
        tiles.append((t, crop_actor(g)))
    w, h = tiles[0][1].get_size()
    cols = 4
    rows = (SAMPLES + cols - 1) // cols
    sheet = pygame.Surface((w * cols, (h + 22) * rows))
    sheet.fill((26, 26, 30))
    for i, (t, img) in enumerate(tiles):
        x, y = (i % cols) * w, (i // cols) * (h + 22)
        sheet.blit(img, (x, y + 22))
        lab = g.renderer.font_s.render(f"t={t:.2f}s", True, (230, 210, 120))
        sheet.blit(lab, (x + 6, y + 2))
    pygame.image.save(sheet, os.path.join(OUT, tag + ".png"))
    print("saved", tag, "total", round(total, 3))


def combo_chain(g: Game, tag: str, step: float = 0.05) -> None:
    """把三段首尾相接连续播放，用来看接缝处会不会跳。"""
    seq = ("atk_g1", "atk_g2", "atk_g3")
    spans = []
    acc = 0.0
    for aid in seq:
        dur = total_s(aid)
        spans.append((aid, acc, acc + dur))
        acc += dur
    tiles = []
    t = 0.0
    while t < acc:
        aid = next(a for a, lo, hi in spans if lo <= t < hi)
        lo = next(l for a, l, hi in spans if a == aid)
        pose(g, aid, t - lo)
        g._render(0.0, 0.0)
        tiles.append((t, aid, crop_actor(g)))
        t += step
    w, h = tiles[0][2].get_size()
    cols = 6
    rows = (len(tiles) + cols - 1) // cols
    sheet = pygame.Surface((w * cols, (h + 22) * rows))
    sheet.fill((26, 26, 30))
    for i, (t, aid, img) in enumerate(tiles):
        x, y = (i % cols) * w, (i // cols) * (h + 22)
        sheet.blit(img, (x, y + 22))
        lab = g.renderer.font_s.render(f"{t:.2f}s {aid[-2:]}", True, (230, 210, 120))
        sheet.blit(lab, (x + 6, y + 2))
    pygame.image.save(sheet, os.path.join(OUT, tag + ".png"))
    print("saved", tag, "frames", len(tiles))


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    g.audio = NullAudioEngine()
    g._apply_level(1)
    g.state = "playing"
    g.player.facing = -1          # 素材原生朝左
    settle(g, 90)

    for aid, tag in (("atk_g1", "01_tl_g1_thrust"),
                     ("atk_g2", "02_tl_g2_slam"),
                     ("atk_g3", "03_tl_g3_kick")):
        timeline(g, aid, tag)

    # 关键帧全屏：三段各自的命中瞬间
    for aid, tag in (("atk_g1", "04_shot_g1_hit"),
                     ("atk_g2", "05_shot_g2_hit"),
                     ("atk_g3", "06_shot_g3_hit")):
        a = DATA.attacks[aid]
        s = float(a["startup_f"]) * FRAME_MS / 1000.0
        pose(g, aid, s + 0.015)
        g._render(0.0, 0.0)
        shot(g, tag)

    # 朝右时的翻转
    g.player.facing = 1
    a = DATA.attacks["atk_g1"]
    pose(g, "atk_g1", float(a["startup_f"]) * FRAME_MS / 1000.0 + 0.015)
    g._render(0.0, 0.0)
    shot(g, "07_shot_facing_right")

    # 劈山：悬停与落地
    pose(g, "dive", 0.22)
    g._render(0.0, 0.0)
    shot(g, "08_shot_dive_hold")

    # 连段衔接：三段首尾相接，检查接缝
    g.player.facing = -1
    combo_chain(g, "09_combo_chain")

    print("done ->", OUT)


if __name__ == "__main__":
    main()
