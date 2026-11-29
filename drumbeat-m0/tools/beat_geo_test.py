#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 2 机关专项回归：节拍地形（拍位驱动 / 预警 / 淡出 / 250ms 下限）
+ switch/gate locked + breakable + bounce。

用法（在 drumbeat-m0 目录下）：python tools/beat_geo_test.py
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
from drumbeat.beatgeo import (BeatElement, MIN_WINDOW_MS, parse_elements,  # noqa: E402
                              validate)
from drumbeat.config import DATA, FIXED_DT  # noqa: E402
from drumbeat.level import Level  # noqa: E402
from drumbeat.motion import Rect  # noqa: E402

PASS = 0
FAIL = 0
BPM_MAX = max(float(l["bpm"]) for l in DATA.tempo["layers"])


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


def walk(p, dx_total: float, steps: int = 40) -> None:
    """小步推进水平位移：真实每帧 dx ≈ 0.07 单位，一次跳 2.0 会穿过 0.8 宽的门。"""
    for _ in range(steps):
        p._move_horizontal(dx_total / steps)


def main() -> int:
    pygame.init()
    pygame.display.set_mode((1280, 720))

    print("【1. 节拍地形数据解析】")
    lv = Level(DATA.levels[1])
    check("1 块节拍踏板 / 1 道鼓门",
          len(lv.beat_platforms) == 1 and len(lv.beat_gates) == 1,
          f"{len(lv.beat_platforms)}/{len(lv.beat_gates)}")
    bp = lv.beat_platforms[0]
    bg = lv.beat_gates[0]
    check("踏板周期 4 拍、开 3 拍", bp.period_beats == 4.0 and bp.open_beats == 3.0,
          f"{bp.period_beats}/{bp.open_beats}")
    check("踏板 zone 解析为 alley", bp.zone == "alley", bp.zone)
    check("鼓门周期 4 拍、开 2 拍", bg.period_beats == 4.0 and bg.open_beats == 2.0,
          f"{bg.period_beats}/{bg.open_beats}")
    check("鼓门整门挡住（h=6.5，二段跳翻不过去）", abs(bg.rect.h - 6.5) < 1e-6, str(bg.rect.h))

    print("【2. 开合窗口 ≥ 250ms（按最高板式 150 BPM 校验）】")
    for e in (bp, bg):
        ms = e.window_ms(BPM_MAX)
        check(f"{e.id} 窗口 {ms:.0f}ms ≥ {MIN_WINDOW_MS:.0f}ms", ms >= MIN_WINDOW_MS, f"{ms:.0f}")
    try:
        validate([BeatElement("bad", "platform", Rect(0, 0, 1, 1),
                              open_beats=0.4, lead_beats=1.0)], BPM_MAX)
        check("窗口过窄时加载报错", False, "未抛 ValueError")
    except ValueError:
        check("窗口过窄时加载报错", True)

    print("【3. 拍位驱动：窗口内实体 / 窗口外消失】")
    st = bp.state_at(0.5, 90.0)
    check("第 1 拍开窗即实体", st.solid and st.alpha == 1.0, f"{st}")
    st = bp.state_at(2.4, 90.0)
    check("窗口尾部仍实体", st.solid, f"{st}")
    gone = bp.state_at(3.6, 90.0)
    check("窗口结束后消失", not gone.solid, f"{gone}")
    # 下一小节重新开窗（拍位连续性由 MusicDirector 保证，这里只验周期性）
    again = bp.state_at(4.2, 90.0)
    check("下一小节重新实体化", again.solid and again.alpha == 1.0, f"{again}")

    print("【4. 提前 2 拍预警，消失前 1 拍快闪】")
    s0 = bp.state_at(0.5, 90.0)      # 剩余 2.5 拍
    s1 = bp.state_at(1.3, 90.0)      # 剩余 1.7 拍
    s2 = bp.state_at(2.4, 90.0)      # 剩余 0.6 拍
    check("剩余 2.5 拍：无预警", s0.warn == 0, f"warn={s0.warn} left={s0.beats_left:.2f}")
    check("剩余 1.7 拍：慢闪预警", s1.warn == 1, f"warn={s1.warn} left={s1.beats_left:.2f}")
    check("剩余 0.6 拍：快闪", s2.warn == 2, f"warn={s2.warn} left={s2.beats_left:.2f}")
    check("实际预警量 = 配置值 2 拍", abs(bp.lead_beats - 2.0) < 1e-9, str(bp.lead_beats))
    short = BeatElement("short", "platform", Rect(0, 0, 1, 1), open_beats=2.0, lead_beats=2.0)
    check("短窗口留 1 拍干净态（不整段闪）", abs(short.lead_beats - 1.0) < 1e-9,
          str(short.lead_beats))

    print("【5. 关闭不是秒消失：0.12s 淡出 + 落下】")
    # 90 BPM 下 0.12s = 0.18 拍；窗口在 3.0 拍处结束
    fade = bp.state_at(3.09, 90.0)
    check("结束后 0.09 拍仍在碰撞里", fade.solid, f"{fade}")
    check("透明度已降到约 0.5", 0.4 <= fade.alpha <= 0.6, f"alpha={fade.alpha:.2f}")
    check("淡出期标记为快闪", fade.warn == 2, f"warn={fade.warn}")
    late = bp.state_at(3.45, 90.0)
    check("淡出结束后不再实体", not late.solid, f"{late}")

    print("【6. 时钟取自 MusicDirector（_step 推进，不靠 dt 累加）】")
    g = new_game(1)
    g.music.beat_pos = 0.5
    g._step(FIXED_DT, 0.0)
    st6 = g.level.beat_state("bp_alley_gap")
    check("_step 后踏板状态已刷新", st6.solid, f"{st6}")
    g.music.beat_pos = 3.6
    g._step(FIXED_DT, 0.0)
    check("拍位推进到窗口外后踏板消失", not g.level.beat_state("bp_alley_gap").solid)

    print("【7. 物理：踏板实体时可站、消失后掉落】")
    g2 = new_game(1)
    lv2, p = g2.level, g2.player
    lv2.update_beat(0.5, 90.0)
    p.climbing = False
    p.x, p.y, p.vx, p.vy = 51.5, 5.0, 0.0, 0.0
    p.on_ground = False
    for _ in range(120):
        g2.music.beat_pos = 0.5                 # 钉在窗口内
        p.step(FIXED_DT, 0.0, False, False, False, False)
        lv2.update_beat(0.5, 90.0)
    check("站上节拍踏板（顶面 3.4）", abs(p.y - 3.4) < 1e-3 and p.on_ground, f"y={p.y:.3f}")
    # 让窗口关闭：踏板消失，玩家落到 1.2 的安全网而不是掉坑
    for _ in range(200):
        p.step(FIXED_DT, 0.0, False, False, False, False)
        lv2.update_beat(3.6, 90.0)
    check("踏板消失后落到安全网（1.2），不掉进坑", abs(p.y - 1.2) < 1e-3, f"y={p.y:.3f}")

    print("【8. 鼓门：闭合挡路 / 开启放行】")
    g3 = new_game(1)
    lv3, p3 = g3.level, g3.player
    gate_rect = lv3.beat_gates[0].rect
    lv3.update_beat(2.6, 90.0)                  # 窗口外 = 门关着 = 挡路
    check("闭合时进入阻挡集合", any((r.x, r.y, r.w, r.h) == (gate_rect.x, gate_rect.y, gate_rect.w, gate_rect.h)
                                    for r in lv3.block_rects))
    p3.x, p3.y, p3.on_ground = gate_rect.x - 0.6, 0.0, True
    walk(p3, 2.0)
    check("闭合时挡住水平移动", p3.x < gate_rect.x, f"x={p3.x:.2f}")
    lv3.update_beat(0.5, 90.0)                  # 窗口内 = 门开着 = 放行
    check("开启后移出阻挡集合", not any((r.x, r.y, r.w, r.h) == (gate_rect.x, gate_rect.y, gate_rect.w, gate_rect.h)
                                        for r in lv3.block_rects))
    p3.x = gate_rect.x - 0.6
    walk(p3, 3.6)
    check("开启后可通过", p3.x > gate_rect.x + gate_rect.w, f"x={p3.x:.2f}")

    print("【9. switch + gate locked】")
    g4 = new_game(1)
    lv4 = g4.level
    lock = [x for x in lv4.gates if x.kind == "locked"][0]
    check("M1-1 有一道 locked 门", lock is not None and lock.unlock == "sw_roof_latch")
    check("初始未解锁", not lv4.switch_pressed("sw_roof_latch"))
    check("未解锁时锁门挡路", any((r.x, r.y, r.w, r.h) == (lock.rect.x, lock.rect.y, lock.rect.w, lock.rect.h)
                                  for r in lv4.block_rects))
    p4 = g4.player
    p4.x, p4.y, p4.on_ground = lock.rect.x - 0.6, 0.0, True
    walk(p4, 2.0)
    check("锁着的时候过不去", p4.x < lock.rect.x, f"x={p4.x:.2f}")
    fired = lv4.update_switches(Rect(53.4, 3.4, 0.9, 1.8))
    check("踩到机关触发", fired == ["sw_roof_latch"], str(fired))
    check("触发后解锁", lv4.switch_pressed("sw_roof_latch"))
    check("解锁后锁门移出阻挡集合",
          not any((r.x, r.y, r.w, r.h) == (lock.rect.x, lock.rect.y, lock.rect.w, lock.rect.h) for r in lv4.block_rects))
    p4.x = lock.rect.x - 0.6
    walk(p4, 3.4)
    check("解锁后可通过", p4.x > lock.rect.x + lock.rect.w, f"x={p4.x:.2f}")
    check("机关只触发一次", lv4.update_switches(Rect(53.4, 3.4, 0.9, 1.8)) == [])
    lv4.reset()
    check("重开后机关复位", not lv4.switch_pressed("sw_roof_latch"))

    print("【9b. 机关在必经路径上：挑台走过必然触发、地面踩不到】")
    g8 = new_game(1)
    p8 = g8.player
    fired_any = False
    for i in range(30):
        p8.x, p8.y = 53.0 + i * (1.4 / 29.0), 3.4
        if g8.level.update_switches(p8.aabb()):
            fired_any = True
    check("沿 53.0–54.4 走挑台必然触发", fired_any)
    g9 = new_game(1)
    p9 = g9.player
    p9.x, p9.y = 53.8, 0.0
    check("站在下方地面踩不到挑台上的机关", g9.level.update_switches(p9.aabb()) == [])

    print("【10. breakable：受击扣血、破后不挡路】")
    g5 = new_game(1)
    lv5, p5 = g5.level, g5.player
    wall = lv5.breakables[0]
    check("M1-1 有一面可破坏墙", wall is not None and wall.hp == 36.0, str(wall.hp))
    check("未破时挡路", any((r.x, r.y, r.w, r.h) == (wall.rect.x, wall.rect.y, wall.rect.w, wall.rect.h) for r in lv5.block_rects))
    p5.x, p5.y, p5.on_ground = wall.rect.x - 0.8, 0.0, True
    walk(p5, 2.0)
    check("未破时过不去", p5.x < wall.rect.x, f"x={p5.x:.2f}")
    lv5.damage_breakable(wall, 12.0)
    check("一击扣 12 血", abs(wall.hp - 24.0) < 1e-6, str(wall.hp))
    check("未破仍挡路", any((r.x, r.y, r.w, r.h) == (wall.rect.x, wall.rect.y, wall.rect.w, wall.rect.h) for r in lv5.block_rects))
    lv5.damage_breakable(wall, 12.0)
    lv5.damage_breakable(wall, 12.0)
    check("三击破开", wall.broken, str(wall.hp))
    check("破开后移出阻挡集合",
          not any((r.x, r.y, r.w, r.h) == (wall.rect.x, wall.rect.y, wall.rect.w, wall.rect.h) for r in lv5.block_rects))
    p5.x = wall.rect.x - 0.8
    walk(p5, 2.4)
    check("破开后可通过", p5.x > wall.rect.x + wall.rect.w, f"x={p5.x:.2f}")
    lv5.reset()
    check("重开后墙复原", (not wall.broken) and abs(wall.hp - 36.0) < 1e-6)

    print("【11. bounce：弹起高度 4.2 单位】")
    g6 = new_game(1)
    p6 = g6.player
    pad = g6.level.bounces[0]
    check("M1-1 有一面弹跳鼓", pad is not None and abs(pad.height - 4.2) < 1e-6, str(pad.height))
    p6.x, p6.y, p6.vx, p6.vy = pad.rect.x + pad.rect.w / 2, 3.0, 0.0, 0.0
    p6.on_ground = False
    peak = 0.0
    hit = False
    for _ in range(400):
        p6.step(FIXED_DT, 0.0, False, False, False, False)
        if p6.bounce_pad is not None:
            hit = True
            p6.bounce_pad = None
        peak = max(peak, p6.y)
    check("踩到弹跳鼓触发", hit)
    check("弹起高度约 4.2 单位", abs(peak - 4.2) < 0.12, f"peak={peak:.3f}")
    # 平走撞到侧面不应触发（只有从上方落下才弹）
    p6.x, p6.y, p6.vx, p6.vy = pad.rect.x - 1.2, 0.0, 0.0, 0.0
    p6.on_ground = True
    p6._move_vertical(0.0)
    check("贴地横走不误触弹跳", p6.bounce_pad is None and p6.y == 0.0, f"y={p6.y:.3f}")

    print("【12. 渲染：机关全部在画面内正常绘制】")
    g7 = new_game(1)
    shots = ((19.0, 0.0), (52.0, 3.4), (46.0, 0.0), (64.0, 0.0), (90.0, 0.0))
    for bpos in (0.5, 1.6, 2.4, 3.05, 3.6):
        for x, y in shots:
            g7.player.x, g7.player.y = x, y
            g7.player.on_ground = True
            g7.level.update_zone(x)
            g7.music.beat_pos = bpos
            for _ in range(2):
                g7._render(0.0, 1.0 / 60.0)
    check("5 个机关位置 × 5 个拍位渲染无异常", True)

    print()
    print(f"RESULT: {PASS} PASS / {FAIL} FAIL")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
