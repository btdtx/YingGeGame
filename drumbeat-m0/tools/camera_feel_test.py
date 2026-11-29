"""镜头与打击感专项测试：死区 / 前瞻 / 边界 / 变焦 / 震动归零 / HUD 隔离 / 变调。

用法（在 drumbeat-m0 目录下）：
    python tools/camera_feel_test.py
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

import numpy as np
import pygame  # noqa: E402

from drumbeat.app import Game  # noqa: E402
from drumbeat.audio import AudioEngine, NullAudioEngine  # noqa: E402
from drumbeat.combat import _hitstop_ms  # noqa: E402
from drumbeat.config import DATA, FIXED_DT, SCREEN_H, SCREEN_W  # noqa: E402
from drumbeat.hud import Camera  # noqa: E402

FAILED = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global FAILED
    if not ok:
        FAILED += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))


def settle(cam: Camera, player, level, frames: int = 300) -> None:
    for _ in range(frames):
        cam.update(player, FIXED_DT, level)


def main() -> None:
    pygame.init()
    pygame.display.set_mode((SCREEN_W, SCREEN_H))
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    cam = g.renderer.cam
    lvl = g.level
    p = g.player
    cfg = DATA.camera
    z = cfg["zoom"]

    print("【1. 死区与前瞻】")
    p.x = 30.0
    p.facing = 1
    cam.x = p.x + 2.5                 # 朝右时死区中心在玩家右侧 200px
    cam.zoom = cam.target_zoom = 1.0
    settle(cam, p, lvl)
    before = cam.x
    p.x += 1.0                       # 小范围走位（80px < 死区半宽 180px）
    settle(cam, p, lvl, 60)
    check("死区内背景不动", abs(cam.x - before) < 0.05, f"Δ={cam.x - before:.3f}")
    p.x += 6.0                       # 走出死区
    settle(cam, p, lvl)
    sx = cam.to_screen(p.x, p.y)[0]
    check("朝右前瞻约 200px", 600 <= sx <= 640, f"屏幕x={sx}")
    p.facing = -1
    settle(cam, p, lvl)
    sx_left = cam.to_screen(p.x, p.y)[0]
    check("朝左前瞻约 200px", 640 <= sx_left <= 690, f"屏幕x={sx_left}")
    check("左右前瞻有差", sx_left - sx >= 30, f"Δ={sx_left - sx}px")

    print("【2. 边界锁死】")
    for x, facing in ((-12.0, -1), (90.0, 1)):
        p.x, p.facing = x, facing
        settle(cam, p, lvl)
        half = SCREEN_W / (2.0 * cam.ppu)
        check(f"贴墙 x={x:>5} 不越界",
              cam.world_min_x + half - 1e-3 <= cam.x <= cam.world_max_x - half + 1e-3,
              f"cam.x={cam.x:.3f} 允许[{cam.world_min_x + half:.2f},{cam.world_max_x - half:.2f}]")

    print("【3. 动态变焦档位】")
    g.level.boss = None
    g._update_camera()
    check("常态 1.0x", abs(cam.target_zoom - float(z["normal"])) < 1e-6)
    lvl.engage_boss()
    boss = lvl.boss
    boss.entrance_state = "running"
    boss.entrance_t = 0.1
    g._update_camera()
    check("登场 1.3x", abs(cam.target_zoom - float(z["boss_entrance"])) < 1e-6)
    boss.entrance_state = "done"
    g.level.boss_engaged = True
    g._update_camera()
    check("战斗 0.88x", abs(cam.target_zoom - float(z["boss_combat"])) < 1e-6)
    boss.dead = True
    boss.death_t = 0.2
    g._update_camera()
    check("处决 1.45x", abs(cam.target_zoom - float(z["boss_execution"])) < 1e-6)
    boss.death_t = 99.0
    g._update_camera()
    check("处决后回 1.0x", abs(cam.target_zoom - float(z["normal"])) < 1e-6)
    cam.target_zoom = 1.0
    settle(cam, p, lvl)
    check("变焦收敛", abs(cam.zoom - 1.0) < 1e-3, f"zoom={cam.zoom:.4f}")

    print("【4. 震动叠加与归零】")
    cam.clear_shake()
    cam.add_shake(4.0, 0.2, 0.3)
    first = cam.shake_amp
    cam.add_shake(4.0, 0.2, 0.3)
    check("命中震动叠加", abs(cam.shake_amp - 2 * first) < 1e-6, f"amp={cam.shake_amp}")
    off = cam.shake_offset()
    check("震动含微旋转", off is not None and abs(off[2]) > 0.0, str(off))
    cam.tick(0.5)
    check("结束后自动归零", cam.shake_offset() is None and cam.shake_amp == 0.0
          and cam.shake_rot == 0.0)
    cam.add_shake(999.0, 0.2, 99.0)
    check("震动有上限", cam.shake_amp <= float(cfg["shake"]["max_amp_px"])
          and cam.shake_rot <= float(cfg["shake"]["max_rot_deg"]))

    print("【5. HUD 不跟随震动】")
    # HUD 面板本身带半透明底，直接比合成像素会被世界层透出干扰；
    # 改为记录渲染调用目标：世界必须画在缓冲，HUD/菜单必须画在屏幕。
    seen: dict[str, object] = {}
    world_fn, hud_fn = g.renderer.draw_world, g.renderer.draw_hud

    def record_world(surf, *args, **kwargs):
        seen["world"] = surf
        return world_fn(surf, *args, **kwargs)

    def record_hud(surf, *args, **kwargs):
        seen["hud"] = surf
        return hud_fn(surf, *args, **kwargs)

    g.renderer.draw_world = record_world
    g.renderer.draw_hud = record_hud
    g.level.boss = None
    g.state = "playing"
    cam.add_shake(16.0, 0.5, 1.0)
    cam.tick(0.05)
    g._render(0.0, 0.0)
    check("世界画在独立缓冲", seen.get("world") is g._shake_buf)
    check("HUD 直接画在屏幕", seen.get("hud") is g.screen)
    check("世界与 HUD 目标分离", seen.get("world") is not seen.get("hud"))
    g.renderer.draw_world, g.renderer.draw_hud = world_fn, hud_fn
    cam.clear_shake()

    print("【6. 打击反馈】")
    check("完美停顿 100ms", abs(_hitstop_ms("perfect") - 100.0) < 1e-6)
    check("合拍停顿 70ms", abs(_hitstop_ms("good") - 70.0) < 1e-6)
    check("脱拍停顿 40ms", abs(_hitstop_ms("off") - 40.0) < 1e-6)
    e = lvl.enemies[0]
    e.hit_flash_t = e.white_flash_t = e.knock_vx = 0.0
    e.state, e.stun_t = "stun", 2.0   # 排除自主巡逻/追击位移的干扰
    e.x0 = e.x
    e.take_damage(1.0, grade="perfect", source="melee")
    check("命中瞬间纯白闪", e.white_flash_t > 0.0)
    e.nudge(1.0, 0.3)
    for _ in range(12):
        e.update(FIXED_DT, p, 0.0)
    check("轻微击退生效", e.x > e.x0 + 0.05, f"Δx={e.x - e.x0:.3f}")

    print("【7. 音效随机变调】")
    src = np.sin(np.arange(4000, dtype=np.float32) * 0.2)
    fast = AudioEngine._resample(src, 1.1)
    slow = AudioEngine._resample(src, 0.9)
    check("rate>1 变速变高", len(fast) < len(src), f"{len(src)}→{len(fast)}")
    check("rate<1 变速变低", len(slow) > len(src), f"{len(src)}→{len(slow)}")
    check("rate=1 原样返回", AudioEngine._resample(src, 1.0) is src)

    print("【8. 变焦性能缓存】")
    import time
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    g.player.x, g.player.facing = 30.0, 1
    g.renderer.cam.x = 30.0
    g.level.engage_boss()
    boss2 = g.level.boss
    boss2.x = 32.0
    boss2.dead = False
    boss2.entrance_state = "running"
    boss2.entrance_t = 0.1
    # 预热：跨越 1.0 -> 1.3 各焦距档
    for _ in range(90):
        g._render(0.0, 1.0 / 60.0)
    check("天空渐变按档缓存", len(g.renderer._sky_cache) >= 2,
          f"档数={len(g.renderer._sky_cache)}")
    check("视差裁剪框已缓存", "box:cloud1" in g.renderer._layer_crops
          or "box:mid" in g.renderer._layer_crops)
    # 稳态帧回归护栏：登场演出最重（聚光+逐段点亮+变焦），
    # 连续无间隔渲染 + CI 环境噪声下 p95 约 20ms；阈值 25ms 用于拦住
    # 「缓存失效导致 30ms+ 卡顿」的回归，不作为帧率承诺。
    samples = []
    for _ in range(40):
        t0 = time.perf_counter()
        g._render(0.0, 1.0 / 60.0)
        samples.append((time.perf_counter() - t0) * 1000.0)
    samples.sort()
    p95 = samples[int(len(samples) * 0.95) - 1]
    check("登场稳态帧预算 p95<25ms", p95 < 25.0, f"p95={p95:.2f}ms")

    print(f"\nRESULT: {'ALL PASS' if FAILED == 0 else str(FAILED) + ' FAIL'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
