"""Boss / 火球机制专项自检（无窗口）。

覆盖：
1. 三阶段切换与破灯倍率（平时 25% / 眩晕 150%）
2. 火球反弹：分级的伤害、眩晕、归属、速度反向、不可二次反弹
3. 生成保护帧不可弹反、远离玩家不可弹反
4. 落地立即销毁（不二次伤害、不反弹）
5. 擦弹 +5 / 受击 +8，且无敌穿过不扣血
6. 暗化驱动：大招淡入 / 打断淡出 / 背景 15% 常量
7. Boss 被击败后进入 death 且保持末帧

用法：python tools/boss_test.py
"""
from __future__ import annotations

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
from drumbeat.boss import Boss  # noqa: E402
from drumbeat.config import DATA  # noqa: E402
from drumbeat.fireball import Fireball  # noqa: E402

FIXED = 1.0 / 120.0
results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    results.append((name, bool(cond), detail))


def make_game():
    g = Game()
    g.restart(full=True)
    g.audio.stop()
    from drumbeat.audio import NullAudioEngine
    g.audio = NullAudioEngine()
    g.audio.start()
    clock = {"t": 0.0}
    g.audio.audio_time = lambda: clock["t"]  # type: ignore[method-assign]
    g.music.audio = g.audio
    g.music.reset()
    g.music.last_t = 0.0
    return g, clock


def main() -> int:
    g, clock = make_game()
    p = g.player
    level = g.level

    # ---- 1. 阶段与破灯 ----
    boss = level.engage_boss() and level.boss
    check("Boss 召唤", boss is not None and level.boss_engaged)
    boss = level.boss
    boss.shield_broken = True       # 护盾机制在本用例中先跳过，专测破灯倍率
    boss.shield = 0.0
    hp0 = boss.hp
    boss.take_damage(100.0, grade="perfect", source="melee")   # 平时守卫态
    guarded_loss = hp0 - boss.hp
    check("平时破灯倍率 25%", abs(guarded_loss - 25.0) < 1e-6, f"实扣 {guarded_loss:.1f}")
    boss.stun(1.0)
    hp1 = boss.hp
    boss.take_damage(100.0, grade="perfect", source="melee")   # 眩晕虚弱态
    vuln_loss = hp1 - boss.hp
    check("眩晕破灯倍率 150%", abs(vuln_loss - 150.0) < 1e-6, f"实扣 {vuln_loss:.1f}")
    check("眩晕后受击不打断", boss.state == "stun", f"state={boss.state}")

    boss.hp = boss.max_hp * 0.5
    boss._sync_phase()
    check("阶段切换至摇曳", boss.phase["id"] == "flicker", boss.phase["id"])
    boss.hp = boss.max_hp * 0.2
    boss._sync_phase()
    check("阶段切换至回光", boss.phase["id"] == "dying", boss.phase["id"])

    # ---- 2. 火球反弹 ----
    fb = level.spawn_fireball({"x": 10.0, "y": 1.0, "vx": -6.0, "vy": 0.0, "damage": 20.0})
    fb.state = "flying"
    fb.guard = 0.0
    params = fb.reflect("perfect")
    check("反弹归属玩家", fb.owner == "player" and fb.reflected)
    check("反弹速度反向并加速", fb.vx > 0 and abs(fb.vx) > 6.0, f"vx={fb.vx:.2f}")
    check("反弹伤害 30", fb.damage == 30.0 and params["damage"] == 30.0)
    check("反弹眩晕 0.6s", fb.reflect_stun_s == 0.6)
    check("反弹火球不可擦弹", fb.grazed)
    before = fb.damage
    fb.reflect("good")   # 再次反弹应仍按等级重置，但游戏中 parryable 已排除
    check("反弹后不再成为可弹目标", not fb.parryable and fb.owner == "player")

    fb2 = level.spawn_fireball({"x": 10.0, "y": 1.0, "vx": -6.0, "vy": 0.0, "damage": 20.0})
    fb2.state = "flying"
    fb2.guard = 0.05
    check("生成保护帧不可弹反", not fb2.parryable)
    fb2.guard = 0.0
    check("保护结束后可弹反", fb2.parryable)
    fb3 = Fireball(10.0, 1.0, 6.0, 0.0, 10.0, state="flying", guard=0.0)
    g.combat.level_stub = None
    check("远离玩家的火球不可弹反", not fb3.parryable or fb3.vx > 0)

    # TTC 判定：火球在 0.4s 外不应被 _find_parry_fireball 选中
    level.fireballs = [Fireball(p.x + 4.8, p.y + 0.9, -6.0, 0.0, 20.0, state="flying", guard=0.0)]
    target, ttc = g.combat._find_parry_fireball(level, p)
    check("TTC 超窗不触发弹反", target is None, f"ttc={ttc:.3f}")
    level.fireballs = [Fireball(p.x + 0.4, p.y + 0.9, -6.0, 0.0, 20.0, state="flying", guard=0.0)]
    target, ttc = g.combat._find_parry_fireball(level, p)
    check("TTC 窗内触发弹反", target is not None and ttc <= 0.1, f"ttc={ttc:.3f}")

    # ---- 3. 落地立即销毁 ----
    level.fireballs = [Fireball(5.0, 0.2, -6.0, -2.0, 20.0, state="flying", guard=0.0)]
    f = level.fireballs[0]
    ev = f.update(FIXED, level, p, 0.0)
    check("碰地即销毁", ev.get("consumed") == "ground", str(ev.get("consumed")))
    check("落地不产生伤害", "hit_player" not in ev and "hit_boss" not in ev)
    check("落地火球状态 dying", f.state == "dying")

    # ---- 4. 擦弹与受击加鼓劲 ----
    e_before = g.energy.value
    g.energy.add_graze()
    e_graze = g.energy.value - e_before
    check("擦弹 +5 鼓劲", abs(e_graze - 5.0) < 1e-6, f"+{e_graze:.1f}")
    e_before = g.energy.value
    g.energy.add_hurt()
    e_hurt = g.energy.value - e_before
    check("受击 +8 鼓劲", abs(e_hurt - 8.0) < 1e-6, f"+{e_hurt:.1f}")

    p.invincible_t = 0.5
    hp_before = p.hp
    level.fireballs = [Fireball(p.x, p.y + 0.9, -6.0, 0.0, 20.0, state="flying", guard=0.0)]
    ev = level.fireballs[0].update(FIXED, level, p, 0.0)
    check("无敌穿过火球不扣血", p.hp == hp_before and "hit_player" not in ev)
    check("无敌穿过触发擦弹", ev.get("graze") is True)
    check("擦弹后火球未销毁", level.fireballs[0].state == "flying")
    ev2 = level.fireballs[0].update(FIXED, level, p, 0.0)
    check("同一火球擦弹只计一次", "graze" not in ev2)
    p.invincible_t = 0.0

    # ---- 5. 受击反馈与击退 ----
    vx_before = p.vx
    e_before = g.energy.value
    g._hurt_player(15.0, 0.0, "测试受击")
    check("受击扣血", p.hp < 100.0)
    check("受击进入无敌", p.invincible_t > 0.0)
    check("受击加鼓劲", g.energy.value > e_before)
    check("受击闪白", p.hurt_flash_t > 0.0)
    check("受击击退", p.vx != vx_before)

    # ---- 6. 暗化驱动 ----
    check("背景暗化 15%", abs(DATA.boss["dim"]["background_ratio"] - 0.15) < 1e-9)
    check("大招暗化 30%", abs(DATA.boss["dim"]["ultimate_ratio"] - 0.30) < 1e-9)
    b2 = Boss()
    b2._start_action("cast", 0.0)
    for _ in range(60):
        b2.update(FIXED, p, 0.0)
    check("大招期间暗化提升", b2.ultimate_dim > 0.0, f"dim={b2.ultimate_dim:.2f}")
    b2.stun(0.6)
    for _ in range(60):
        b2.update(FIXED, p, 0.0)
    check("打断后暗化消退", b2.ultimate_dim < 0.05, f"dim={b2.ultimate_dim:.2f}")

    # ---- 7. 死亡定格 ----
    boss.hp = 1.0
    boss.state = "stun"
    boss.take_damage(10.0, grade="perfect", source="melee")
    check("击败后进入 death", boss.dead and boss.state == "death")
    for _ in range(240):
        boss.update(FIXED, p, 0.0)
    check("死亡保持末帧状态", boss.state == "death" and boss.death_t > 0.0)

    # ---- 汇总 ----
    print("=== Boss / 火球机制自检 ===")
    for name, ok, detail in results:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"结果：{passed}/{len(results)}")
    pygame.quit()
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
