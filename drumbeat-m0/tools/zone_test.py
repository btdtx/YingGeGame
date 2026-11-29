#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 1 分区地图专项回归：schema v2 / zone 激活 / 过门相机 / one_way / ladder。

用法（在 drumbeat-m0 目录下）：python tools/zone_test.py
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
from drumbeat.config import DATA, FIXED_DT, SCREEN_W  # noqa: E402
from drumbeat.level import Level  # noqa: E402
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


def new_game(level_index: int = 1) -> Game:
    g = Game()
    g.audio = NullAudioEngine()
    g._apply_level(level_index)
    g.state = "playing"
    return g


def main() -> int:
    pygame.init()
    pygame.display.set_mode((1280, 720))

    print("【1. 数据兼容：v1 关卡行为不变】")
    m0 = Level(DATA.levels[0])
    check("M0-1 无 zones", not m0.has_zones)
    check("M0-1 无 one_way / ladder", not m0.one_way_rects and not m0.ladders)
    check("M0-1 实体恒为活动", m0.is_active(m0.enemies[0]))
    check("M0-1 update_zone 无副作用", m0.update_zone(50.0) is None)
    check("M0-1 保留原 checkpoint", abs(m0.checkpoint_x - 19.0) < 1e-6, f"{m0.checkpoint_x}")

    print("【2. M1-1 结构体检】")
    g = new_game(1)
    lv = g.level
    check("schema=2", lv.schema == 2, str(lv.schema))
    check("3 个 zone", [z.id for z in lv.zones] == ["plaza", "alley", "roof"],
          str([z.id for z in lv.zones]))
    check("1 道 walk + 1 道 locked 门",
          [x.kind for x in lv.gates] == ["walk", "locked"], str([x.kind for x in lv.gates]))
    check("初始进入 plaza", lv.current_zone_id == "plaza")
    check("初始激活 plaza+alley", lv.active_zones == {"plaza", "alley"}, str(lv.active_zones))
    widths = [z.w for z in lv.zones]
    check("zone 宽度在 24–48 单位", all(24.0 <= w <= 48.0 for w in widths), str(widths))
    for a, b in zip(lv.zones, lv.zones[1:]):
        overlap = (a.cam_x + a.cam_w) - b.cam_x
        need = SCREEN_W / 80.0
        check(f"{a.id}→{b.id} 相机边界重叠 ≥ 一屏", overlap >= need - 1e-6,
              f"overlap={overlap:.1f} need={need:.1f}")

    print("【3. 非活动 zone 冻结 / 进入后恢复】")
    # 相邻 zone 按设计保持活动（过门无预热）；两段之外才冻结，因此用「屋顶看广场」验证
    plaza_e = [e for e in lv.enemies if e.zone == "plaza"][0]
    g.player.x, g.player.y = 78.0, 0.0
    lv.update_zone(78.0)
    check("屋顶时广场为冻结", not lv.is_active(plaza_e), str(lv.active_zones))
    x0, st0 = plaza_e.x, plaza_e.state
    for _ in range(120):
        g._step(FIXED_DT, 0.0)
    check("两段之外的敌人完全静止", plaza_e.x == x0 and plaza_e.state == st0,
          f"x {x0}->{plaza_e.x} state {st0}->{plaza_e.state}")
    g.player.x = 10.0
    lv.update_zone(10.0)
    moved = False
    for _ in range(120):
        g._step(FIXED_DT, 0.0)
        if plaza_e.x != x0:
            moved = True
    check("回到该 zone 后敌人恢复推进", moved)

    print("【4. 炸弹按 zone 冻结】")
    g2 = new_game(1)
    lv2 = g2.level
    bomb = [b for b in lv2.bombs if b.zone == "plaza"][0]
    box_on_bomb = Rect(bomb.rect.x - 0.2, 0.0, 1.4, 1.8)
    lv2.update_zone(70.0)                     # 玩家在屋顶，广场应冻结
    for _ in range(180):
        lv2.update_traps(FIXED_DT, box_on_bomb)
    check("远处 zone 的炸弹不点火", bomb.state == "idle", bomb.state)
    lv2.update_zone(10.0)                     # 回到广场
    for _ in range(30):
        lv2.update_traps(FIXED_DT, box_on_bomb)
    check("回到该 zone 后炸弹正常点火", bomb.state in ("fuse", "blast", "smoke"), bomb.state)

    print("【5. one_way：下穿上站、侧面不挡】")
    p = g2.player
    p.climbing = False
    p.x, p.y, p.vx, p.vy = 56.0, 1.9, 0.0, 0.0
    p.on_ground = False
    p._move_vertical(1.0)                      # 自下向上穿过 2.2 的矮檐
    check("从下方可穿过", p.y > 2.2 + 1e-6, f"y={p.y:.2f}")
    p.x, p.y, p.vx, p.vy = 56.0, 5.0, 0.0, 0.0
    p.on_ground = False
    for _ in range(120):
        p.step(FIXED_DT, 0.0, False, False, False, False)
    check("从上方可站立", abs(p.y - 2.2) < 1e-3 and p.on_ground, f"y={p.y:.3f}")
    check("落在平台顶面时不穿透", p.y >= 2.2 - 1e-6)
    p.x, p.y = 46.0, 3.4
    p._move_horizontal(2.0)
    check("侧面水平不阻挡", p.x > 47.9, f"x={p.x:.2f}")

    print("【6. ladder：上梯 / 下梯 / 跃离 / 脱离】")
    p.x, p.y, p.vx, p.vy = 48.6, 0.0, 0.0, 0.0
    p.on_ground, p.climbing = True, False
    for _ in range(240):
        p.step(FIXED_DT, 0.0, False, False, False, True)
    check("上梯到顶并站上平台", abs(p.y - 3.4) < 1e-3 and p.on_ground and not p.climbing,
          f"y={p.y:.3f} climb={p.climbing} ground={p.on_ground}")
    for _ in range(40):                        # 站一会儿，确认不会缓慢下滑
        p.step(FIXED_DT, 0.0, False, False, False, False)
    check("梯顶静止不下滑", abs(p.y - 3.4) < 1e-3, f"y={p.y:.3f}")
    for _ in range(40):
        p.step(FIXED_DT, 0.0, False, True, False, False)
    check("梯顶按下可下梯", p.climbing or p.y < 3.2, f"y={p.y:.3f} climb={p.climbing}")
    p.x, p.y = 48.6, 1.2
    p.climbing = True
    p.step(FIXED_DT, 0.0, True, False, False, False)
    check("跳跃可跃离梯子", (not p.climbing) and p.vy > 0.0, f"climb={p.climbing} vy={p.vy:.2f}")
    p.x, p.y = 48.6, 1.2
    p.climbing = True
    for _ in range(80):
        p.step(FIXED_DT, 1.0, False, False, False, False)
    check("爬梯时方向键不横向位移",
          p.climbing and abs(p.x - 48.6) < 1e-6,
          f"x={p.x:.2f} climb={p.climbing}")

    print("【7. 过门：相机边界插值、无硬切】")
    g3 = new_game(1)
    cam, pl = g3.renderer.cam, g3.player
    pl.x, pl.y = 35.9, 0.0
    pl.on_ground = True
    for _ in range(40):
        g3._render(0.0, 1.0 / 60.0)
    check("广场相机边界", abs(cam.world_min_x + 4.0) < 0.05, f"min={cam.world_min_x:.2f}")
    pl.x = 36.2                                  # 跨过 36 的门进入巷道
    deltas = []
    prev = cam.x
    for i in range(30):
        g3._render(0.0, 1.0 / 60.0)
        if i > 0:                                # 第 1 帧是玩家位置的一步位移，不计入边界切换
            deltas.append(abs(cam.x - prev) * 80.0)
        prev = cam.x
    check("过门后边界切到巷道", abs(cam.world_min_x - 20.0) < 0.05, f"min={cam.world_min_x:.2f}")
    check("过门单帧位移 < 8px", max(deltas) < 8.0, f"max={max(deltas):.2f}px")
    check("过门不重置变焦", abs(cam.zoom - 1.0) < 1e-6)
    half = SCREEN_W / (2.0 * cam.ppu)
    check("画面不越出世界左界", cam.x - half >= -4.0 - 1e-6, f"left={cam.x - half:.2f}")
    check("画面不越出世界右界", cam.x + half <= 106.0 + 1e-6, f"right={cam.x + half:.2f}")

    print("【8. Boss 出生点按关卡走】")
    g4 = new_game(1)
    pl = g4.player
    pl.x = 88.0
    g4.level.update_zone(pl.x)
    g4.level.engage_boss()
    check("M1-1 Boss 出生在屋顶", abs(g4.level.boss.x - 94.0) < 1e-6, f"x={g4.level.boss.x}")

    print("【9. 渲染无异常】")
    for idx, (x, y) in enumerate(((10.0, 0.0), (56.0, 2.2), (36.4, 0.0), (80.0, 0.0))):
        gg = g4
        gg.player.x, gg.player.y = x, y
        gg.player.on_ground = True
        gg.level.update_zone(x)
        for _ in range(6):
            gg._render(0.0, 1.0 / 60.0)
    check("三个 zone 渲染均无异常", True)

    print()
    print(f"RESULT: {PASS} PASS / {FAIL} FAIL")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
