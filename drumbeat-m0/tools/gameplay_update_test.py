"""本次五项改动的专项回归：视野追击、火球蓄力锁定、浮空碰撞、被动回血、背景亮度。

用法：python tools/gameplay_update_test.py
"""
from __future__ import annotations

import math
import os
import sys
import tempfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("DRUMBEAT_NULL_AUDIO", "1")
os.environ.setdefault("DRUMBEAT_SAVE_DIR", os.path.join(tempfile.gettempdir(), "drumbeat_test_save"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pygame  # noqa: E402

from drumbeat.app import Game  # noqa: E402
from drumbeat.audio import NullAudioEngine  # noqa: E402
from drumbeat.boss import Boss  # noqa: E402
from drumbeat.config import DATA  # noqa: E402

FIXED = 1.0 / 120.0
FAILED = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global FAILED
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILED += 1


def make_game():
    g = Game()
    g.restart(full=True)
    g.audio.stop()
    g.audio = NullAudioEngine()
    g.audio.start()
    return g


def main() -> int:
    g = make_game()
    p = g.player

    print("【1. 敌对单位视野追击】")
    e = g.level.enemies[0]
    p.x, p.y = 30.0, 0.0
    e.update(FIXED, p, 0.0)
    check("视野外保持巡逻", not e.aggro and e.state == "patrol")
    p.x = 36.0
    e.update(FIXED, p, 0.0)
    check("进入视野后锁定追击", e.aggro and e.state == "chase")
    for _ in range(240):
        e.update(FIXED, p, 0.0)
        if e.state in ("startup", "active", "recovery"):
            break
    check("追击无视巡逻边界", e.x < e.left, f"x={e.x:.2f}, left={e.left}")
    check("进入攻击距离后主动出招", e.state in ("startup", "active", "recovery"), e.state)
    check("追击方向朝向玩家", e.facing == (1 if p.x >= e.x else -1))

    level = g.level
    boss = level.engage_boss() and level.boss
    boss.x, p.x = 53.0, 50.0
    clock = 0.0
    for _ in range(120):
        clock += FIXED
        boss.update(FIXED, p, clock)
    check("Boss 进入视野后追击", boss.aggro and boss.x < 53.0, f"x={boss.x:.2f}")
    for _ in range(360):
        clock += FIXED
        boss.update(FIXED, p, clock)
        if boss.last_attack_time > 0.0:
            break
    check("Boss 主动发起攻击", boss.last_attack_time > 0.0, f"t={boss.last_attack_time:.2f}")

    print("【2. 火球蓄力锁定与尺寸】")
    b = Boss()
    b.x, b.y = 53.0, 2.6
    p.x, p.y = 50.0, 0.0
    ev = b._start_action("cast", 0.0, p)
    check("起手事件仍触发暗化", ev.get("dim_start") is True)
    check("蓄力时长锁定为 1 秒", abs(b.startup_s - 1.0) < 1e-9, f"{b.startup_s:.3f}s")
    p.x = 40.0                      # 蓄力期间玩家跑远，弹道不应改变
    fired_at = None
    for i in range(119):
        e_step = b.update(FIXED, p, 0.0)
        if e_step.get("spawn_fireballs"):
            fired_at = i + 1
            break
    check("1 秒内绝不发射", fired_at is None, f"frame={fired_at}")
    check("蓄力期间定格蓄力帧", b.state == "cast_startup"
          and b.frame == int(DATA.boss["fireball"]["charge_frame"]), f"frame={b.frame}")
    specs: list = []
    for _ in range(4):                # 容忍浮点累加，1 秒后一帧内必须发射
        ev = b.update(FIXED, p, 0.0)
        specs = ev.get("spawn_fireballs") or []
        if specs:
            break
    check("满 1 秒后发射", len(specs) == 1)
    if specs:
        s = specs[0]
        ox, oy = b.x - 0.9, max(0.35, b.y + 0.75)
        expected = math.atan2(0.0 - oy, 50.0 - ox)
        actual = math.atan2(s["vy"], s["vx"])
        check("弹道锁定起手坐标而非当前坐标", abs(actual - expected) < 1e-6,
              f"angle={math.degrees(actual):.1f}°")
        check("大火球朝左下飞行", s["vx"] < 0 and s["vy"] < 0)
    check("火球碰撞半径增大", DATA.boss["fireball"]["radius_units"] >= 0.6)
    check("火球可见尺寸 180px", DATA.boss["fireball"]["render_px"] == 180)

    print("【3. 浮空障碍物不再瞬移】")
    g.restart(full=True)
    p = g.player
    p.x, p.y, p.vx, p.vy = 12.0, 0.0, 0.0, 0.0
    p.on_ground = True
    for _ in range(120):
        p.step(FIXED, 1.0, False, False, False)
    check("迎面撞梁被水平阻挡", p.x <= 13.0 - p.WIDTH / 2 + 1e-6, f"x={p.x:.2f}")
    check("撞梁不被传送到梁顶", abs(p.y) < 1e-6, f"y={p.y:.2f}")
    p.x, p.y, p.vy, p.on_ground = 13.4, 2.0, -4.0, False
    p.step(FIXED, 0.0, False, False, False)
    check("下落穿过梁区域不吸附", p.y < 2.0 and abs(p.y - 2.8) > 0.05, f"y={p.y:.3f}")

    print("【4. 英歌少年被动：不灭之志】")
    g.restart(full=True)
    p = g.player
    check("角色被动已注入", p.character_id == "yingge_shaonian" and abs(p.passive_regen_pct - 0.01) < 1e-9)
    p.hp = 50.0
    for _ in range(120):
        p.step(FIXED, 0.0, False, False, False)
    check("每秒回复最大生命 1%", abs(p.hp - 51.0) < 1e-6, f"hp={p.hp:.4f}")
    p.hp = p.max_hp - 0.1
    for _ in range(120):
        p.step(FIXED, 0.0, False, False, False)
    check("回复不超过生命上限", p.hp <= p.max_hp and abs(p.hp - p.max_hp) < 1e-9, f"hp={p.hp:.4f}")

    print("【5. 背景亮度】")
    check("背景暗化 15%", abs(DATA.boss["dim"]["background_ratio"] - 0.15) < 1e-9)

    print(f"\n结果：{'全部通过' if FAILED == 0 else f'{FAILED} 项失败'}")
    pygame.quit()
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
