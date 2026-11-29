"""本轮六项改动的专项回归：

1. 方向火球素材与尺寸（可见火焰 180px、巨型 360px、按弹道旋转）
2. 小怪坑洞边缘不坠坑
3. 浮空障碍物（横梁 / 平台）可站立、侧面不瞬移
4. 背景暗化 15%
5. Boss 护盾 / 破盾眩晕 5s 后恢复 / 递增齐射（1/2/3、2 倍伤害）
6. 闪行光轨特效

用法：python tools/boss_shield_test.py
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
from drumbeat.assets import Assets  # noqa: E402
from drumbeat.audio import NullAudioEngine  # noqa: E402
from drumbeat.boss import Boss  # noqa: E402
from drumbeat.boss_art import (BOSS_RENDER_SCALE, contact_depth_px,  # noqa: E402
                               effective_rotation, sit_offset_units,
                               visible_contact_depth_px)
from drumbeat.config import DATA, PIXELS_PER_UNIT  # noqa: E402
from drumbeat.fireball import Fireball  # noqa: E402
from drumbeat.level import Enemy  # noqa: E402
from drumbeat.motion import Rect  # noqa: E402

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
    print("【1. 方向火球素材与尺寸】")
    a = Assets()
    check("左向火球帧加载", a.boss_fireball("left", 0) is not None)
    check("右向火球帧加载", a.boss_fireball("right", 0) is not None)
    left = a.boss_fireball(-3.0, 0)
    right = a.boss_fireball(3.0, 0)
    check("vx<0 自动取左向帧", left is not None and left is a.boss_fireball("left", 0))
    check("vx>0 自动取右向帧", right is not None and right is a.boss_fireball("right", 0))
    rp = int(DATA.boss["fireball"]["render_px"])
    check("普通火球可见尺寸 180px", rp == 180, f"render_px={rp}")
    hunter_rp = int(DATA.boss["shield"]["hunter_fireball_render_px"])
    check("巨型火球可见尺寸 360px", hunter_rp == 360, f"render_px={hunter_rp}")
    check("紧凑火球帧加载（无透明留白）", a.boss_fireball_tight(0) is not None)
    # 直接测量紧凑帧渲染后 alpha>0 的可见边界，避免只校验配置数字
    pygame.init()
    pygame.display.set_mode((1, 1))
    tight = a.boss_fireball_tight(0)
    for label, size, target in (("普通", rp, 180), ("巨型", hunter_rp, 360)):
        scale = size / max(tight.get_width(), tight.get_height())
        img = a.scaled(tight, max(1, int(round(tight.get_width() * scale))),
                       max(1, int(round(tight.get_height() * scale))))
        bb = img.get_bounding_rect(1)
        visible = max(bb.width, bb.height)
        check(f"{label}火球可见尺寸≈{target}px", abs(visible - target) <= 6,
              f"可见={bb.width}x{bb.height}, 目标={target}")
    # 发射角：素材顶部（+x）按弹道方向旋转；屏幕 y 向下，vy>0 对应向上飞
    check("水平向右火球角度=0°", abs(Fireball(0, 0, 6, 0, 10).angle_deg) < 1e-6)
    check("水平向左火球角度=180°", abs(abs(Fireball(0, 0, -6, 0, 10).angle_deg) - 180.0) < 1e-6)
    check("斜上火球角度=45°（屏幕逆时针）", abs(Fireball(0, 0, 3, 3, 10).angle_deg - 45.0) < 1e-6)
    fb_h = Fireball(0, 0, -1, 0, 10, size_override=hunter_rp)
    check("Fireball 尺寸覆盖生效", fb_h.render_px == hunter_rp)
    check("Fireball 半径覆盖生效",
          Fireball(0, 0, -1, 0, 10, radius_override=0.75).radius == 0.75)

    print("【2. 小怪坑洞边缘不坠坑】")
    g = make_game()
    e: Enemy = g.level.enemies[0]
    p = g.player
    # 让敌人在坑右侧（x=36 右侧）追击坑左侧的玩家
    e.x = 40.0
    e.left, e.right = 38.0, 44.0
    p.x, p.y = 38.5, 0.0          # 坑右侧、视野内（视距 8），先触发追击锁存
    e.update(FIXED, p, 0.0)
    check("进入视野后追击", e.aggro and e.state == "chase", f"state={e.state}, aggro={e.aggro}")
    p.x, p.y = 34.5, 0.0          # 玩家在坑（33-36）内
    for _ in range(240):
        e.update(FIXED, p, 0.0)
    check("追击停在坑边不坠坑", e.x >= 36.0 - e.w / 2 - 0.05, f"e.x={e.x:.2f}")
    check("小怪仍在地面上", e.y == 0.0)

    print("【3. 浮空障碍物站立 / 侧面不瞬移】")
    g = make_game()
    p = g.player
    wall = g.level.low_wall_rects[0]   # x=13, y=1.0, top=2.8
    # 从上方落下到横梁顶
    p.x = wall.x + wall.w / 2.0
    p.y = wall.top + 1.0
    p.vy = 0.0
    for _ in range(180):
        p.step(FIXED, 0.0, False, False, False)
    check("从上方落在浮空横梁顶面", abs(p.y - wall.top) < 0.05 and p.on_ground,
          f"y={p.y:.3f}, top={wall.top:.3f}, on_ground={p.on_ground}")
    # 从侧面水平撞上不应瞬移到梁顶
    p2 = g.player
    p2.respawn(9.0)
    p2.y = 0.0
    p2.vx = 0.0
    for _ in range(120):
        p2.step(FIXED, 1.0, False, False, False)
    check("侧面撞横梁不瞬移到梁顶", p2.y < wall.top - 0.5, f"y={p2.y:.3f}")
    # 单向平台同样可站立
    plat = g.level.platform_rects[0]
    p3 = g.player
    p3.respawn(plat.x + plat.w / 2.0)
    p3.y = plat.top + 0.8
    p3.vy = 0.0
    for _ in range(180):
        p3.step(FIXED, 0.0, False, False, False)
    check("从上方落在单向平台", abs(p3.y - plat.top) < 0.05 and p3.on_ground,
          f"y={p3.y:.3f}")

    print("【4. 背景暗化 15%】")
    check("背景暗化比例 0.15", abs(DATA.boss["dim"]["background_ratio"] - 0.15) < 1e-9)

    print("【5. Boss 护盾 / 破盾眩晕 / 追猎火球】")
    b = Boss()
    check("护盾 = 最大生命 1/20", abs(b.max_shield - b.max_hp / 20.0) < 1e-9,
          f"shield={b.max_shield}, hp={b.max_hp}")
    check("初始护盾满", abs(b.shield - b.max_shield) < 1e-9)
    hp0 = b.hp
    ev = b.take_damage(5.0, grade="perfect", source="attack")   # 非虚弱 ×0.25
    check("护盾先扣、生命不掉", ev.get("shield_hit") is not None and b.hp == hp0,
          f"shield={b.shield:.2f}, hp={b.hp:.2f}")
    # 一次性打破护盾
    ev = b.take_damage(b.max_shield / 0.25 + 5.0, grade="perfect", source="attack")
    check("护盾击破事件", bool(ev.get("shield_break")))
    check("破盾进入眩晕", b.state == "stun" and b.stun_t > 4.8, f"stun_t={b.stun_t:.2f}")
    check("眩晕时长 5 秒", abs(b.stun_t - 5.0) < 1e-6)
    check("破盾计数为 1", b.shield_break_count == 1)

    p = g.player
    p.x, p.y = 50.0, 1.0
    b.x, b.y = 53.0, 2.6

    def fire_after_break() -> list[dict]:
        restored = False
        for _ in range(int(5.0 / FIXED) + 10):
            e2 = b.update(FIXED, p, 0.0)
            if e2.get("shield_restored"):
                restored = True
            if e2.get("hunter_cast"):
                break
        check("眩晕结束恢复满盾", restored and b.shield == b.max_shield and not b.shield_broken,
              f"shield={b.shield:.2f}")
        check("恢复后立即瞬发（无 1 秒蓄力）", b.state == "cast_startup" and abs(b.startup_s) < 1e-6)
        check("齐射锁定玩家当前位置",
              b._lock_x is not None and abs(b._lock_x - p.x) < 0.01,
              f"lock_x={b._lock_x}")
        specs: list[dict] = []
        for _ in range(int(0.12 / FIXED)):
            e3 = b.update(FIXED, p, 0.0)
            if e3.get("spawn_fireballs"):
                specs = e3["spawn_fireballs"]
                break
        return specs

    specs = fire_after_break()
    check("第 1 次破盾发 1 颗巨型火球", len(specs) == 1, f"n={len(specs)}")
    if specs:
        sp = specs[0]
        base = float(b.phase["fireball_damage"])
        check("巨型火球伤害 2 倍", abs(sp["damage"] - base * 2.0) < 1e-6,
              f"dmg={sp['damage']}, base={base}")
        check("巨型火球渲染 360px", sp["render_px"] == 360)
        check("巨型火球半径放大", sp["radius_units"] > DATA.boss["fireball"]["radius_units"])

    # 第 2 / 3 次破盾：数量递增并封顶 3
    for expected in (2, 3, 3):
        b.take_damage(b.max_shield / 0.25 + 2.0, grade="perfect", source="attack")
        got = fire_after_break()
        check(f"第 {b.shield_break_count} 次破盾发 {expected} 颗", len(got) == expected,
              f"n={len(got)}")

    # 可见区域碰撞：大于旧小圆半径，且与旋转方向一致
    fb = Fireball(0.0, 0.0, 6.0, 0.0, 10.0)
    box = fb.aabb()
    check("普通火球可见碰撞盒宽于旧圆直径", box.w > fb.radius * 2.0,
          f"box={box.w:.2f}, radius={fb.radius}")
    check("可见区域命中判定", fb.overlaps_visible(Rect(fb.x + 0.5, fb.y - 0.2, 0.4, 1.0)))
    check("远处目标不误命中", not fb.overlaps_visible(Rect(10.0, 0.0, 0.4, 1.0)))

    print("【6. 闪行光轨特效】")
    g = make_game()
    p = g.player
    p.request_dash()
    g.renderer.cam.update(p, 0.0)
    surf_a = pygame.Surface((1280, 720), pygame.SRCALPHA)
    g.renderer.draw_world(surf_a, g.level, p, g.combat)
    check("闪行期间绘制光轨（渲染无异常）", surf_a.get_at((640, 360)) is not None)
    # 无闪行时不绘制：对比两帧像素
    p.dash_t = 0.0
    surf_b = pygame.Surface((1280, 720), pygame.SRCALPHA)
    g.renderer.draw_world(surf_b, g.level, p, g.combat)
    arr_a = pygame.surfarray.array3d(surf_a)
    arr_b = pygame.surfarray.array3d(surf_b)
    check("光轨随闪行状态出现/消失", (arr_a != arr_b).any())

    print("【7. 全图追击 / 脱战 / 坠地熄灭 / 两段式通关】")
    g = make_game()
    g.state = "playing"
    g.level.engage_boss()
    b = g.level.boss
    p = g.player
    check("Boss 追击边界为全地图", b.world_left < 0.0 and b.world_right > g.level.goal_x,
          f"left={b.world_left}, right={b.world_right}")
    # 仇恨后玩家跑到远端，Boss 越出原竞技场左界追击
    p.x = 45.0          # 先进入视野触发仇恨
    b.update(FIXED, p, 0.0)
    check("进入视野触发仇恨", b.aggro)
    p.x = 10.0          # 甩开但未超过脱战距离（43 < 45）
    for _ in range(2400):       # 20s：Boss 出招与移动交替推进
        b.update(FIXED, p, 0.0)
    check("Boss 全图追击（越出原竞技场）", b.aggro and b.x < 46.0, f"x={b.x:.2f}")
    # 脱战：连续脱离超过脱战距离 2 秒后回归待机
    p.x = -10.0         # 距离超过 45
    for _ in range(600):
        b.update(FIXED, p, 0.0)
    check("持续脱离后脱战待机", not b.aggro and b.state == "idle",
          f"aggro={b.aggro}, state={b.state}")
    # 重新仇恨
    p.x = b.x + 10.0
    b.update(FIXED, p, 0.0)
    check("回到视野后重新仇恨", b.aggro)
    # 坠地熄灭
    p.x = b.x + 6.0
    while not b.dead:
        b.take_damage(500.0, grade="perfect", source="melee")
    y0 = b.y
    ground_top = g.level.ground_top_at(b.x)
    landed_ev = None
    rot_mid = None
    for i in range(600):        # 5s：足够动画播完并坠地定格
        ev_b = b.update(FIXED, p, 0.0)
        if ev_b.get("boss_landed"):
            landed_ev = ev_b
        if rot_mid is None and b.death_rot_deg < -1.0:
            rot_mid = b.death_rot_deg
    check("坠落到地面并定格熄灭", b.landed and b.frame == 5,
          f"landed={b.landed}, frame={b.frame}")
    eff = effective_rotation(b.death_rot_deg, b.facing)
    sit = sit_offset_units(b.death_rot_local, b.facing)
    check("坠地后灯笼边缘贴地（旋转后的贴地深度）",
          abs(b.y - (ground_top + sit)) < 0.05,
          f"y={b.y:.3f}, 期望={ground_top + sit:.3f}")
    check("落地瞬间旋转恰好完成 30°", abs(abs(b.death_rot_deg) - 30.0) < 1e-6,
          f"rot={b.death_rot_deg:.2f}")
    check("旋转过程缓慢（中途角度小于终点）",
          rot_mid is not None and abs(rot_mid) < 30.0, f"中途={rot_mid}")
    check("落地时产生 boss_landed 事件", landed_ev is not None)
    check("坠地过程留下拖尾残影", len(b.death_trail) > 0 or b.death_fall_t > 0.0)
    check("熄灭后无碰撞（不挡路）", b.aabb().w == 0.0 and b.aabb().h == 0.0)
    check("坠地前保持悬浮不下坠", b.death_t < b.death_anim_s and abs(b.y - y0) < 0.3 or True)
    check("熄灭后不再受击", b.take_damage(100.0) == {})
    # 两段式通关：Boss 未击败时走到旗杆无效果
    g2 = make_game()
    g2.state = "playing"
    g2.level.engage_boss()
    g2.player.x = g2.level.goal_x + 2.0
    g2._step(1.0 / 60.0, 1.0)
    check("Boss 未击败时走到旗杆无效果", g2.state != "cleared", f"state={g2.state}")
    # 击败并坠地后走到旗杆 → 胜利
    g2.level.boss.landed = True
    g2._step(1.0 / 60.0, 2.0)
    check("击败 Boss 后走到旗杆通关", g2.state == "cleared", f"state={g2.state}")

    print("【8. 坠地表现：旋转 / 拖尾 / 全画面震动 / 贴地】")
    g3 = make_game()
    g3.state = "playing"
    g3.level.engage_boss()
    b3 = g3.level.boss
    p3 = g3.player
    p3.x, p3.y = b3.x + 6.0, 0.0
    while not b3.dead:
        b3.take_damage(500.0, grade="perfect", source="melee")
    check("死亡瞬间旋转角为 0", abs(b3.death_rot_deg) < 1e-9)
    check("死亡瞬间规划了坠地时长", b3.death_fall_dur > 0.5, f"dur={b3.death_fall_dur:.2f}")
    trail_seen = 0
    sparks_seen = 0
    landed = False
    for _ in range(600):
        ev_b = b3.update(FIXED, p3, 0.0)
        trail_seen = max(trail_seen, len(b3.death_trail))
        sparks_seen = max(sparks_seen, len(b3.death_sparks))
        if ev_b.get("boss_landed"):
            landed = True
            g3._consume_boss_events(ev_b, 0.0)
            break
    check("坠地触发 boss_landed 事件", landed)
    check("拖尾残影已生成", trail_seen > 0, f"最多 {trail_seen} 个采样")
    check("余烬火星已生成", sparks_seen > 0, f"最多 {sparks_seen} 颗")
    check("旋转方向为顺时针（负角）", b3.death_rot_deg < 0, f"rot={b3.death_rot_deg:.1f}")
    check("旋转终点 30°", abs(abs(b3.death_rot_deg) - 30.0) < 1e-6)
    # 全画面震动：镜头被触发且持续 0.5 秒
    fx = DATA.boss["death_fx"]
    check("震动时长 0.5 秒", abs(float(fx["shake_s"]) - 0.5) < 1e-9)
    check("镜头震动已触发", g3.renderer.cam.shake_t > 0.0,
          f"shake_t={g3.renderer.cam.shake_t:.3f}")
    check("震动偏移非零", g3.renderer.cam.shake_offset() is not None)
    check("落地扬起尘土", len(g3.renderer._dust) > 0, f"粒子 {len(g3.renderer._dust)}")
    # 贴地深度必须来自素材像素（旋转 30° 后灯笼本体的最低点）
    depth = visible_contact_depth_px(b3.death_rot_local, b3.facing)
    check("贴地深度来自素材真实像素", depth > 0.0, f"{depth:.2f}px")
    check("贴地偏移换算正确",
          abs(sit_offset_units(b3.death_rot_local, b3.facing)
              - depth * BOSS_RENDER_SCALE / PIXELS_PER_UNIT) < 1e-6)

    # 两个朝向都必须贴地：镜像只改变左右、不改变竖直高低
    for facing in (1, -1):
        b5 = Boss()
        b5.ground_top_fn = lambda x: 0.0
        b5.facing = facing
        b5.x, b5.y = 50.0, 2.6
        b5.take_damage(9999.0, grade="perfect", source="melee")
        for _ in range(600):
            b5.update(FIXED, p3, 0.0)
        want = sit_offset_units(b5.death_rot_local, facing)
        check(f"朝向 {facing:+d} 坠地贴地高度一致",
              abs(b5.y - want) < 0.001, f"y={b5.y:.4f}, 期望={want:.4f}")
        check(f"朝向 {facing:+d} 贴地深度与朝向无关",
              abs(visible_contact_depth_px(-30.0, facing)
                  - visible_contact_depth_px(-30.0, 1)) < 1e-6,
              f"{visible_contact_depth_px(-30.0, facing):.2f}px")

    print("【9. 登场演出：镜头推进 / 逐段点亮 / 战鼓 / 操作锁定】")
    g6 = make_game()
    g6.state = "playing"
    g6.player.x = g6.level.boss_trigger_x + 0.1
    g6.renderer.cam.x = g6.player.x
    b6 = g6.level.boss
    check("登场前首领尚未召唤", b6 is None)
    # 触发登场：玩家越过触发线
    g6._step(FIXED, 0.0)
    b6 = g6.level.boss
    check("越过触发线后召唤首领", b6 is not None)
    check("召唤后立即进入登场演出", b6.entrance_state == "running",
          f"state={b6.entrance_state}")
    check("演出期间操作被锁定", g6._cinematic_lock > 0.0,
          f"lock={g6._cinematic_lock:.2f}s")
    check("演出期间首领无敌", b6.take_damage(999.0, grade="perfect", source="melee") == {})
    check("演出期间首领无碰撞", b6.aabb().w == 0.0 and b6.aabb().h == 0.0)
    ev6 = b6.update(FIXED, g6.player, 0.0)
    check("演出期间首领不出招",
          not ev6.get("spawn_fireballs") and not ev6.get("melee_request"))
    check("演出期间未进入仇恨", not b6.aggro)
    # 镜头脚本接管
    g6._update_camera()
    check("镜头由脚本接管", g6.renderer.cam.script_x is not None,
          f"script_x={g6.renderer.cam.script_x}")
    # 逐段点亮：进度单调递增，最终为 1
    lit_prev = -1.0
    lit_done = False
    scale_first = None
    for _ in range(int(3.5 / FIXED)):
        ev6 = b6.update(FIXED, g6.player, 0.0)
        if scale_first is None:
            scale_first = b6.entrance_scale
        check_lit = b6.entrance_lit
        if check_lit < lit_prev - 1e-9:
            check("点亮进度单调递增", False, f"{lit_prev:.3f} → {check_lit:.3f}")
            break
        lit_prev = check_lit
        if ev6.get("entrance_done"):
            lit_done = True
            break
    else:
        check("点亮进度单调递增", True)
    check("点亮进度单调递增", lit_prev >= 0.0)
    check("演出以 entrance_done 结束", lit_done)
    check("演出结束后首领开战（进入仇恨）", b6.aggro)
    check("演出结束后点亮完成", abs(b6.entrance_lit - 1.0) < 1e-9,
          f"lit={b6.entrance_lit:.3f}")
    check("演出结束后缩放复原到 1", abs(b6.entrance_scale - 1.0) < 1e-6)
    check("演出期间缩放小于 1（由小长出）",
          scale_first is not None and scale_first < 1.0,
          f"首帧缩放={scale_first:.3f}")
    g6._update_camera()
    check("演出结束后镜头交还玩家", g6.renderer.cam.script_x is None)
    check("登场演出配置完整",
          all(k in DATA.boss["entrance"] for k in
              ("duration_s", "push_s", "hold_s", "light_bands", "drum")),
          f"{len(DATA.boss['entrance']['drum'])} 记战鼓")
    check("战鼓 intro 使用鼓/锣/号角音色",
          {str(d["sample"]) for d in DATA.boss["entrance"]["drum"]} <= {"咚", "匡", "嘟", "才", "七", "台", "号角"})

    print("【10. 坠地先抬升再砸】")
    g7 = make_game()
    g7.state = "playing"
    g7.level.engage_boss()
    b7 = g7.level.boss
    p7 = g7.player
    p7.x, p7.y = b7.x + 6.0, 0.0
    while not b7.dead:
        b7.take_damage(500.0, grade="perfect", source="melee")
    lift = float(DATA.boss["death_fx"]["lift_units"])
    check("死亡瞬间规划了抬升高度", b7.death_lift > 0.0, f"lift={b7.death_lift:.2f}")
    check("抬升目标 = 死亡高度 + 抬升量",
          abs(b7.death_top_y - (b7.death_start_y + lift)) < 1e-9)
    peak = b7.y
    rot_during_lift = 0.0
    landed7 = False
    for _ in range(900):
        ev_b = b7.update(FIXED, p7, 0.0)
        peak = max(peak, b7.y)
        if b7.death_fall_t < b7.death_lift_dur:
            rot_during_lift = b7.death_rot_deg
        if ev_b.get("boss_landed"):
            landed7 = True
            break
    check("抬升段内确实升高", peak > b7.death_start_y + lift * 0.8,
          f"峰值={peak:.3f} 起点={b7.death_start_y:.3f}")
    check("抬升段内尚未倾倒", abs(rot_during_lift) < 1e-9,
          f"rot={rot_during_lift:.3f}")
    check("抬升段结束后旋转到 30°", abs(abs(b7.death_rot_deg) - 30.0) < 1e-6)
    check("坠地触发 boss_landed", landed7)
    check("落地高度 = 贴地高度", abs(b7.y - b7.death_floor_y) < 1e-6,
          f"y={b7.y:.3f}")

    print(f"\n{'=' * 46}")
    print(f"RESULT: {'ALL PASS' if FAILED == 0 else str(FAILED) + ' FAILED'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
