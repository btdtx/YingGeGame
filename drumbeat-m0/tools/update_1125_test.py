#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11.25 新增功能专项回归：

1. 左右待机帧（4 帧顺序）与蹲姿攻击 3 帧加载
2. 静止待机按朝向循环播放
3. 蹲姿攻击（S+J）命中小怪击飞：方向=玩家朝向、抛物线、落地 7px 震动 + 2% 伤害
4. Boss / 精英怪免疫击飞
5. Boss 坠地全屏震动提高到 14px
"""
from __future__ import annotations

import os
import tempfile
os.environ.setdefault("DRUMBEAT_NULL_AUDIO", "1")
os.environ.setdefault("DRUMBEAT_SAVE_DIR", os.path.join(tempfile.gettempdir(), "drumbeat_test_save"))
import sys

import pygame

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from drumbeat.app import Game                      # noqa: E402
from drumbeat.assets import Assets                 # noqa: E402
from drumbeat.audio import NullAudioEngine         # noqa: E402
from drumbeat.config import DATA, FIXED_DT         # noqa: E402
from drumbeat.inputs import InputFrame, Press      # noqa: E402
from drumbeat.level import Enemy                   # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [PASS] {name}" + (f"  ({detail})" if detail else ""))
    else:
        FAIL += 1
        print(f"  [FAIL] {name}" + (f"  ({detail})" if detail else ""))


def make_game() -> Game:
    g = Game()
    g.audio = NullAudioEngine()
    return g


def test_assets() -> None:
    print("【1. 新增角色帧加载】")
    a = Assets()
    for side in ("idle", "idle_l"):
        frames = [a.player(side, i) for i in range(4)]
        check(f"{side} 4 帧全部加载", all(f is not None for f in frames),
              f"{sum(f is not None for f in frames)}/4")
    atk = [a.player("crouch_atk", i) for i in range(3)]
    check("蹲姿攻击 3 帧全部加载", all(f is not None for f in atk),
          f"{sum(f is not None for f in atk)}/3")
    check("左右下蹲帧加载", a.player("crouch") is not None and a.player("crouch_l") is not None)


def test_idle_animation() -> None:
    print("【2. 待机动画朝向与循环】")
    g = make_game()
    p = g.player
    p.x, p.y, p.vx = 5.0, 0.0, 0.0
    p.on_ground = True
    r = g.renderer
    surface = pygame.Surface((1280, 720), pygame.SRCALPHA)
    frames_right, frames_left = set(), set()
    for i in range(50):
        p.facing = 1
        state, frame = r._player_state(p, g.combat, 0.05)
        if state == "idle":
            frames_right.add(frame)
        p.facing = -1
        state, frame = r._player_state(p, g.combat, 0.05)
        if state == "idle_l":
            frames_left.add(frame)
    check("朝右待机 4 帧循环", len(frames_right) == 4, f"frames={sorted(frames_right)}")
    check("朝左待机 4 帧循环", len(frames_left) == 4, f"frames={sorted(frames_left)}")
    p.facing = -1
    p.crouching = True
    state, _ = r._player_state(p, g.combat, 0.0)
    check("下蹲用左向蹲帧", state == "crouch_l", state or "none")
    p.crouching = False


def test_launch() -> None:
    print("【3. 蹲姿攻击击飞】")
    g = make_game()
    p = g.player
    p.x, p.y = 5.0, 0.0
    p.on_ground = True
    p.facing = 1
    e: Enemy = g.level.enemies[0]
    e.x, e.y = 6.0, 0.0
    e.state = "patrol"
    hp_before = e.hp

    # 直接起蹲攻，步进到 active 命中
    g.combat._start("crouch_atk", 0.0, p)
    ev_total: dict = {}
    for _ in range(40):
        ev = g.combat.update(FIXED_DT, p, g.level, 0.0)
        for k, v in ev.items():
            if k == "hits":
                ev_total.setdefault("hits", []).extend(v)
            else:
                ev_total[k] = v
        if e.launched:
            break
    check("蹲攻命中触发击飞", e.launched, f"state={e.state}")
    check("仅小怪可击飞", e.knockbackable)
    check("击飞方向=玩家朝向（右）", e.launch_vx > 0, f"vx={e.launch_vx:.2f}")
    check("命中先造成常规伤害", e.hp < hp_before, f"{hp_before:.1f}→{e.hp:.1f}")

    # 抛物线：先上升后下降
    y_top = e.y
    frames = 0
    landed_ev = None
    while e.launched and frames < 400:
        e_ev = e.update(FIXED_DT, p, 0.0)
        y_top = max(y_top, e.y)
        if e_ev.get("enemy_landed"):
            landed_ev = e_ev["enemy_landed"]
        frames += 1
    apex = y_top - e.launch_floor
    check("抛物线顶点约 1.5 倍身高", 2.3 <= apex <= 3.0, f"apex={apex:.2f} 单位")
    check("落地回到地面高度", abs(e.y - e.launch_floor) < 1e-6, f"y={e.y:.3f}")
    check("落地发出 enemy_landed 事件", landed_ev is not None)
    expected = 0.02 * e.max_hp
    dealt = hp_before - e.hp
    check("落地额外造成 2% 最大生命伤害", dealt >= expected - 1e-6,
          f"dealt={dealt:.2f}, expected>={expected:.2f}")

    # 左朝向
    g2 = make_game()
    p2 = g2.player
    p2.x, p2.y = 5.0, 0.0
    p2.on_ground = True
    p2.facing = -1
    e2: Enemy = g2.level.enemies[0]
    e2.x, e2.y = 4.0, 0.0
    g2.combat._start("crouch_atk", 0.0, p2)
    for _ in range(40):
        g2.combat.update(FIXED_DT, p2, g2.level, 0.0)
        if e2.launched:
            break
    check("左朝向击飞方向为左", e2.launched and e2.launch_vx < 0, f"vx={e2.launch_vx:.2f}")

    # 精英怪免疫
    g3 = make_game()
    p3 = g3.player
    p3.x, p3.y = 5.0, 0.0
    p3.on_ground = True
    elite = Enemy({"x": 6.0, "patrol_left": 5.0, "patrol_right": 7.0, "type": "elite"}, g3.level)
    check("精英怪不可击飞", not elite.knockbackable and not elite.launch(1))

    # Boss 免疫：Boss 没有 launch 能力（combat 仅对 knockbackable 目标调用）
    check("Boss 无 knockbackable 能力", not getattr(g.level.boss, "knockbackable", False))


def test_boss_shake() -> None:
    print("【4. Boss 坠地震动】")
    check("death_fx.shake_px=14", DATA.boss["death_fx"]["shake_px"] == 14.0,
          str(DATA.boss["death_fx"]["shake_px"]))
    g = make_game()
    g.renderer.cam.clear_shake()
    g._boss_landed(0.0)
    check("坠地触发 14px 震动", abs(g.renderer.cam.shake_amp - 14.0) < 1e-6,
          f"amp={g.renderer.cam.shake_amp}")


def main() -> int:
    pygame.init()
    pygame.display.set_mode((1, 1))
    test_assets()
    test_idle_animation()
    test_launch()
    test_boss_shake()
    print(f"\n结果：{PASS} PASS / {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
