"""血条/鼓劲条特效专项测试：配色分层、变化触发、边界与 HUD 区域约束。

用法（在 drumbeat-m0 目录下）：
    python tools/bar_fx_test.py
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
from drumbeat.audio import NullAudioEngine  # noqa: E402
from drumbeat.config import SCREEN_H, SCREEN_W  # noqa: E402
from drumbeat.hud import (  # noqa: E402
    BAR_EN_FULL, BAR_EN_HIGH, BAR_EN_LOW, BAR_EN_MID,
    BAR_HP_EMPTY, BAR_HP_HIGH, BAR_HP_LOW, BAR_HP_MID,
    GREEN, HUD_STATUS_BAND_H, HUD_TOP_BAND_H, WHITE,
    BarFx, Renderer,
)

FAILED = 0
STEP = 1.0 / 60.0


def check(name: str, ok: bool) -> None:
    global FAILED
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok:
        FAILED += 1


def color_of(r: Renderer, kind: str, ratio: float, clock: float = 0.0):
    fx = BarFx(kind)
    fx.clock = clock
    return r._bar_color(fx, ratio)


def hud_layer(g: Game, hp: float, energy: float, dt: float = 0.0):
    layer = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
    layer.fill((0, 0, 0, 0))
    g.player.hp = hp
    g.energy.value = energy
    g.renderer.draw_hud(layer, g.player, g.energy, g.combat, g.elapsed, g.level,
                        streak=g.judgement.streak, status="", dt=dt)
    return layer


def main() -> int:
    g = Game()
    g.restart(full=True)
    g.audio.stop()
    g.audio = NullAudioEngine()
    g.audio.start()
    r = g.renderer

    print("【静态配色分层】")
    check("生命 >60% 深红", color_of(r, "hp", 0.8) == BAR_HP_HIGH)
    check("生命 30–60% 朱红", color_of(r, "hp", 0.5) == BAR_HP_MID)
    check("生命 30% 以下脉动", color_of(r, "hp", 0.2, 0.0) != color_of(r, "hp", 0.2, 0.15))
    check("生命 15% 以下脉动更快", color_of(r, "hp", 0.10, 0.05) != color_of(r, "hp", 0.10, 0.15))
    check("生命归零停止脉动", color_of(r, "hp", 0.0, 0.0) == color_of(r, "hp", 0.0, 0.4) == BAR_HP_EMPTY)
    check("鼓劲 <25% 暗金", color_of(r, "energy", 0.1) == BAR_EN_LOW)
    check("鼓劲 25–75% 标准金", color_of(r, "energy", 0.5) == BAR_EN_MID)
    check("鼓劲 75–99% 亮金", color_of(r, "energy", 0.9) == BAR_EN_HIGH)
    check("鼓劲满槽最亮金", color_of(r, "energy", 1.0) == BAR_EN_FULL)

    print("【生命变化特效】")
    hp_fx = BarFx("hp", 100.0)
    hp_fx.update(1.0, 0.0)
    hp_fx.update(0.5, STEP)
    check("掉血触发白闪", hp_fx.flash_t > 0 and hp_fx.flash_color == WHITE and not hp_fx.sweep)
    check("掉血触发残影", hp_fx.ghost_t > 0 and hp_fx.ghost_from == 1.0)
    check("掉血触发轻震", hp_fx.shake_t > 0)
    check("显示值缓动而非瞬跳", 0.5 < hp_fx.shown < 1.0)
    for _ in range(70):
        hp_fx.update(0.5, STEP)
    check("特效按时间自行结束", hp_fx.flash_t == hp_fx.ghost_t == hp_fx.shake_t == 0.0)
    check("缓动最终收敛到目标", abs(hp_fx.shown - 0.5) < 1e-3)
    hp_fx.update(0.7, STEP)
    check("回血预留绿色扫光", hp_fx.flash_color == GREEN and hp_fx.sweep)

    print("【鼓劲变化特效】")
    en_fx = BarFx("energy", 100.0)
    en_fx.update(0.0, 0.0)
    en_fx.update(0.08, STEP)
    check("大增量(+8)触发粒子", en_fx.particle_t > 0)
    en_fx.reset()
    en_fx.update(0.0, 0.0)
    en_fx.update(0.05, STEP)
    check("小增量(+5)不触发粒子", en_fx.particle_t == 0.0)
    en_fx.update(0.049, STEP)
    check("衰减关闭粒子并标记琥珀边缘", en_fx.decay and en_fx.particle_t == 0.0)
    en_fx.reset()
    en_fx.update(1.0, 0.0)
    en_fx.update(0.0, STEP)
    check("满堂彩消耗触发长残影", abs(en_fx.ghost_t - 0.40) < STEP + 1e-6)
    check("满堂彩消耗触发白色横扫", en_fx.sweep and en_fx.flash_color == WHITE)
    check("满堂彩消耗不误判为衰减", not en_fx.decay)

    print("【画面约束与动画】")
    r.reset_bar_fx()
    base_surf = hud_layer(g, 100.0, 100.0, 0.0)
    mid_surf = hud_layer(g, 100.0, 100.0, 0.30)
    base = pygame.surfarray.array_alpha(base_surf)
    mid = pygame.surfarray.array_alpha(mid_surf)
    center = base[340:940, HUD_TOP_BAND_H:SCREEN_H - HUD_STATUS_BAND_H]
    check("特效开启时中央游玩区仍无 HUD 像素", int(center.max()) == 0)
    strip = base[18:76, :]
    check("特效不超出资源条外扩 4px", int(strip[:, :20].max()) == 0 and int(strip[:, 269:274].max()) == 0)
    base_rgb = pygame.surfarray.array3d(base_surf)
    mid_rgb = pygame.surfarray.array3d(mid_surf)
    check("满槽高光扫过产生帧间变化", (base_rgb[54:70, 24:264] != mid_rgb[54:70, 24:264]).any())
    damaged = pygame.surfarray.array_alpha(hud_layer(g, 40.0, 20.0, STEP))
    check("受击帧标签位置不被抖动影响",
          (base[24:44, 274:340] == damaged[24:44, 274:340]).all())
    r.reset_bar_fx()
    check("复位清空全部特效计时", r._hp_fx.prev is None and r._energy_fx.prev is None
          and r._hp_fx.shake_t == 0.0 and r._energy_fx.ghost_t == 0.0)

    print(f"\n结果：{'全部通过' if FAILED == 0 else f'{FAILED} 项失败'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
