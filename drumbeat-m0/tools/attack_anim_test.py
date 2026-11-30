#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""攻击动画专项测试：素材产物 / 帧区间契约 / 阶段推进 / 判定对齐 / 表现抖动 / 朝向。

用法（在 drumbeat-m0 目录下）：
    python tools/attack_anim_test.py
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

import numpy as np  # noqa: E402
import pygame  # noqa: E402
from PIL import Image  # noqa: E402

from drumbeat.app import Game  # noqa: E402
from drumbeat.assets import LEFT_NATIVE_STATES, PLAYER_FILES  # noqa: E402
from drumbeat.config import DATA, FRAME_MS  # noqa: E402

PLAYER_DIR = os.path.join(ROOT, "assets", "characters", "player")
COUNT = 60
FAILED = 0
PASSED = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global FAILED, PASSED
    if ok:
        PASSED += 1
    else:
        FAILED += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))


def rgba(i: int) -> np.ndarray:
    return np.asarray(Image.open(os.path.join(PLAYER_DIR, f"atk_{i:02d}.png")).convert("RGBA"))


def phase_durs(aid: str) -> tuple[float, float | None, float]:
    a = DATA.attacks[aid]
    s = float(a["startup_f"]) * FRAME_MS / 1000.0
    act = None if a["active_f"] == "until_land" else float(a["active_f"]) * FRAME_MS / 1000.0
    r = float(a["recovery_f"]) * FRAME_MS / 1000.0
    return s, act, r


def total_s(aid: str) -> float:
    s, act, r = phase_durs(aid)
    return s + (0.4 if act is None else act) + r


def main() -> None:
    pygame.init()
    pygame.display.set_mode((1280, 720))

    print("\n【1. 素材产物：60 帧齐全、统一画布、内容不越界】")
    missing = [n for n in range(COUNT) if not os.path.isfile(
        os.path.join(PLAYER_DIR, f"atk_{n:02d}.png"))]
    check("atk_00..59 共 60 张齐全", not missing, f"缺 {missing[:5]}")
    sizes = {Image.open(os.path.join(PLAYER_DIR, f"atk_{n:02d}.png")).size for n in range(COUNT)}
    check("全部 176x176", sizes == {(176, 176)}, str(sizes))
    check("PLAYER_FILES['atk'] 注册 60 帧", len(PLAYER_FILES.get("atk", [])) == COUNT,
          str(len(PLAYER_FILES.get("atk", []))))
    check("atk 属于「原生左向」状态", "atk" in LEFT_NATIVE_STATES)

    print("\n【2. 抠图质量：玫红底清干净、内容不超画布、脚底贴底】")
    pink_ratio = []
    edge_hits = 0
    foot_rows = []
    for n in range(COUNT):
        a = rgba(n)
        al = a[:, :, 3]
        op = al > 64
        if not op.any():
            pink_ratio.append(1.0)
            continue
        rgb = a[:, :, :3].astype(np.int16)
        r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
        # 与 make_run_frames.cutout_run 同一条判据：命中即为残留底色
        pink = (r > 170) & (g < 100) & (b > 85) & (r - g > 90) & (b - g > 35)
        pink_ratio.append(float((pink & op).sum()) / max(1, int(op.sum())))
        xs = np.nonzero(op.any(axis=0))[0]
        # 统一裁剪框 128 宽、x_off=27 → 内容必须落在 27..154
        if xs.min() < 26 or xs.max() > 155:
            edge_hits += 1
        ys = np.nonzero(op.any(axis=1))[0]
        foot_rows.append(int(ys.max()))
    worst = max(pink_ratio)
    check("无可见玫红残留（单帧 <0.4%）", worst < 0.004, f"最高 {worst * 100:.2f}%")
    check("内容全部落在统一裁剪框内（不越界到画布边缘）", edge_hits == 0, f"{edge_hits} 帧越界")
    # 归一化后重采样会让脚底最低行在 174/175 之间浮动，真正要守的是「帧间不漂移」
    check("脚底基线稳定（最低行极差 ≤1px，且贴底）",
          max(foot_rows) == 175 and max(foot_rows) - min(foot_rows) <= 1,
          f"{sorted(set(foot_rows))}")

    print("\n【3. 帧区间契约：越界 / 连续性 / 单调性】")
    bad_range = []
    bad_join = []
    bad_mono = []
    no_anim = []
    for aid, a in DATA.attacks.items():
        anim = a.get("anim")
        if not anim:
            no_anim.append(aid)
            continue
        for ph in ("startup", "active", "recovery"):
            lo, hi = anim[ph]
            if not (0 <= lo <= hi < COUNT):
                bad_range.append(f"{aid}.{ph}={lo},{hi}")
        # startup 的末帧必须等于 active 的首帧：命中帧正好落在判定开始那一刻
        if anim["startup"][1] != anim["active"][0]:
            bad_join.append(f"{aid} {anim['startup'][1]}!={anim['active'][0]}")
        if anim["active"][1] > anim["recovery"][0]:
            bad_mono.append(f"{aid} active_end>recovery_start")
        if anim["recovery"][0] > anim["recovery"][1]:
            bad_mono.append(f"{aid} recovery 倒序")
    check("所有帧区间都在 0..59 内", not bad_range, str(bad_range))
    check("startup 末帧 == active 首帧（命中帧与判定对齐）", not bad_join, str(bad_join))
    check("阶段之间不倒序", not bad_mono, str(bad_mono))
    check("只有蹲姿挥槌不走 atk 帧序列", no_anim == ["crouch_atk"], str(no_anim))

    print("\n【4. 阶段推进：每段只在自己的区间内取帧】")
    g = Game()
    r, c, p = g.renderer, g.combat, g.player
    r._atk_rate = 1.0
    out_of_range = []
    non_mono = []
    jump = 0
    LAND_T = 0.30                 # 劈山的模拟落地时刻
    for aid, a in DATA.attacks.items():
        anim = a.get("anim")
        if not anim:
            continue
        total = total_s(aid)
        c.attack_id = aid
        prev = -1
        for i in range(241):
            t = total * i / 240.0
            c.t = t
            # 劈山：落地前 land_t 为 None，落地那一刻才被写上（与 combat.update 一致）
            c.land_t = None if (a["active_f"] != "until_land" or t < LAND_T) else LAND_T
            c.phase = c._phase_of(p)
            f = r._attack_frame(c)
            ph = {"startup": "startup",
                  "active": "active"}.get(c.phase, "recovery")
            lo, hi = anim[ph]
            if not (lo <= f <= hi):
                out_of_range.append(f"{aid}@{t:.3f} {c.phase} f={f} 不在 [{lo},{hi}]")
            if prev >= 0:
                if f < prev:
                    non_mono.append(f"{aid}@{t:.3f} {prev}->{f}")
                jump = max(jump, f - prev)
            prev = f
    check("取帧始终落在该阶段区间内", not out_of_range, str(out_of_range[:3]))
    check("帧号全程单调不减（不会倒放）", not non_mono, str(non_mono[:3]))
    check("单帧最大跳幅 ≤2（不出现姿态瞬移）", jump <= 2, f"max={jump}")

    print("\n【5. 命中帧对齐：active 起点就是命中帧，且与抖动无关】")
    for aid, a in DATA.attacks.items():
        anim = a.get("anim")
        if not anim:
            continue
        s, _act, _rec = phase_durs(aid)
        c.attack_id = aid
        c.land_t = None            # 判定刚开始时一定还没落地
        rates = []
        for rate in (0.9, 0.96, 1.0, 1.04, 1.1):
            r._atk_rate = rate
            c.t = s + 1e-6
            rates.append(r._attack_frame(c))
        r._atk_rate = 1.0
        first = anim["active"][0]
        check(f"{aid} 判定开始帧固定为 {first}（5 档播放速率一致）", set(rates) == {first}, str(set(rates)))

    print("\n【6. 表现抖动：只在范围内变化，判定不受影响】")
    r.begin_attack_anim()
    js = []
    for _ in range(400):
        r.begin_attack_anim()
        js.append(r._atk_rate)
    j = float(DATA.anim["atk_rate_jitter"])
    check(f"播放速率落在 1±{j:.2%} 内", all(1.0 - j - 1e-9 <= v <= 1.0 + j + 1e-9 for v in js),
          f"{min(js):.4f}..{max(js):.4f}")
    check("每刀重新抽取（结果不恒定）", len({round(v, 6) for v in js}) > 50, str(len(set(js))))
    # 判定与渲染层完全解耦：同一个时间戳反复判，结果必须一致
    res = [g.judgement.judge(1.234).grade for _ in range(5)]
    check("同一时间戳的判定结果稳定（不受抖动影响）", len(set(res)) == 1, str(set(res)))
    hj = float(DATA.anim["hitstop_jitter_ms"])
    vals = [g._jittered_hitstop(70.0) for _ in range(300)]
    lo, hi = (70.0 - hj) / 1000.0, (70.0 + hj) / 1000.0
    check(f"命中顿帧落在 {70 - hj:.0f}~{70 + hj:.0f}ms", all(lo - 1e-9 <= v <= hi + 1e-9 for v in vals),
          f"{min(vals) * 1000:.1f}~{max(vals) * 1000:.1f}ms")
    g.elapsed = 12.5
    before = g.elapsed
    g.hitstop_t = 0.02
    g._step(1.0 / 60.0, 0.0)
    check("顿帧期间 elapsed 不前进（抖动不改通关计时）", g.elapsed == before, f"{g.elapsed}")

    print("\n【7. 状态机接线：攻击时返回 atk，蹲姿仍走自己的 3 帧】")
    p.dead = False
    c.attack_id = "atk_g2"
    c.t = 0.05
    c.phase = "startup"
    st, fr = r._player_state(p, c, 0.0)
    check("普通攻击返回 atk 状态", st == "atk", st)
    check("帧号取自 anim 区间", 15 <= fr <= 24, str(fr))
    c.attack_id = "crouch_atk"
    c.phase = "active"
    check("蹲姿挥槌仍用 crouch_atk 3 帧素材", r._player_state(p, c, 0.0) == ("crouch_atk", 1))
    c.attack_id = None
    check("不攻击时不返回 atk", r._player_state(p, c, 0.0)[0] != "atk")

    print("\n【8. 朝向：原生左向，朝右时翻转】")
    from drumbeat.assets import FACING_DIRECT_STATES
    check("atk 不在「自带朝向、不翻转」名单里", "atk" not in FACING_DIRECT_STATES)
    spr_l = r._blit_actor(pygame.Surface((176, 176), pygame.SRCALPHA),
                          g.renderer.assets.player("atk", 7), 88, 176,
                          -1 if p.facing > 0 else 1)
    p.facing = -1
    c.attack_id = "atk_g1"
    c.t = 0.15
    _, fr_l = r._player_state(p, c, 0.0)
    p.facing = 1
    _, fr_r = r._player_state(p, c, 0.0)
    check("左右朝向取同一帧（靠翻转而非两套素材）", fr_l == fr_r, f"{fr_l} vs {fr_r}")

    print("\n【9. 渲染冒烟：五招各阶段都能画出来】")
    ok = True
    surf = pygame.Surface((1280, 720))
    for aid in DATA.attacks:
        total = total_s(aid)
        for k in range(6):
            c.attack_id = aid
            c.t = total * k / 5.0
            c.land_t = 0.0 if DATA.attacks[aid]["active_f"] == "until_land" else None
            c.phase = c._phase_of(p)
            try:
                surf.fill((30, 30, 34))
                r._draw_player(surf, p, c, False, 1.0 / 60.0)
            except Exception as exc:      # noqa: BLE001
                ok = False
                print("  crash", aid, round(c.t, 3), exc)
    check("全部招式 × 6 个时间点渲染无异常", ok)

    pygame.quit()
    print(f"\n===== RESULT: {PASSED} passed, {FAILED} failed =====")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
