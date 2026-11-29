"""界面布局专项测试：节奏纯音频化 + 中央游玩区零 HUD 覆盖。

验证目标：
1. 判定圈 / 节拍条 / 合拍等级弹窗等节奏视觉已从渲染层移除
2. 常规 HUD 只占屏幕上沿两角与下沿状态条
3. 角色所在区域（含跳跃后的高度）不被任何 HUD 像素覆盖
4. 状态条优先级：瞬态消息 > 满堂彩就绪 > Boss 破灯提示
5. F1 诊断面板不占用下沿状态条

用法（在 drumbeat-m0 目录下）：
    python tools/ui_test.py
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
from drumbeat.config import PIXELS_PER_UNIT, SCREEN_H, SCREEN_W  # noqa: E402
from drumbeat.hud import HUD_STATUS_BAND_H, HUD_STATUS_Y, HUD_TOP_BAND_H  # noqa: E402

FAILED = 0


def check(name: str, ok: bool) -> None:
    global FAILED
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok:
        FAILED += 1


def alpha_view(surface: pygame.Surface):
    """返回形状为 (x, y) 的 alpha 数组。"""
    return pygame.surfarray.array_alpha(surface)


def hud_surface(g: Game, status: str = "合拍弹反！"):
    """把 HUD 单独画到透明层，便于断言哪些屏幕区域被界面占用。"""
    layer = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
    layer.fill((0, 0, 0, 0))
    g.renderer.draw_hud(layer, g.player, g.energy, g.combat, g.elapsed, g.level,
                        streak=g.judgement.streak, status=status)
    return alpha_view(layer)


def main() -> int:
    g = Game()
    g.restart(full=True)
    g.audio.stop()
    g.audio = NullAudioEngine()
    g.audio.start()
    r = g.renderer

    print("【节奏视觉移除】")
    check("判定圈绘制入口已删除", not hasattr(r, "_draw_judge_circle"))
    check("节拍条绘制入口已删除", not hasattr(r, "_draw_beat_strip"))
    check("draw_hud 不再接收音乐时钟", "music" not in r.draw_hud.__code__.co_varnames)

    print("【HUD 分区】")
    alpha = hud_surface(g)
    center = alpha[340:940, HUD_TOP_BAND_H:SCREEN_H - HUD_STATUS_BAND_H]
    check("中央游玩区无任何 HUD 像素", int(center.max()) == 0)
    check("左上生命/鼓劲条存在", int(alpha[24:280, 24:80].max()) > 0)
    check("右上统计存在", int(alpha[SCREEN_W - 340:SCREEN_W - 20, 24:80].max()) > 0)
    check("下沿状态条存在", int(alpha[:, HUD_STATUS_Y:SCREEN_H].max()) > 0)

    feet_x, feet_y = r.cam.to_screen(g.player.x, g.player.y)
    head_y = feet_y - int(g.player.height * PIXELS_PER_UNIT)
    body = alpha[max(0, feet_x - 80):feet_x + 80,
                 max(0, head_y - 24):min(SCREEN_H, feet_y + 24)]
    check("角色站立区域无 HUD 覆盖", int(body.max()) == 0)
    # 模拟二段跳后的高度，确认顶部 HUD 也不会压到角色
    g.player.y += 2.6
    r.cam.update(g.player, 0.0)
    air_x, air_y = r.cam.to_screen(g.player.x, g.player.y)
    air_top = air_y - int(g.player.height * PIXELS_PER_UNIT)
    air_body = alpha[max(0, air_x - 80):air_x + 80,
                     max(0, air_top - 24):min(SCREEN_H, air_y + 24)]
    check("角色腾空区域无 HUD 覆盖", int(air_body.max()) == 0)

    print("【状态条内容】")
    empty = hud_surface(g, status="")
    check("无消息时下沿完全留空", int(empty[:, HUD_STATUS_Y:SCREEN_H].max()) == 0)
    g.message_t = 0.0                      # 清除 restart 的「重新出发」提示
    g.energy.value = 100.0
    g.judgement.streak = 8
    check("满堂彩提示进入状态条", "满堂彩" in g._status_line()[0])
    g._say("受击", 0.5)
    check("瞬态消息优先于满堂彩", g._status_line()[0] == "受击")
    g.judgement.streak = 0
    g.energy.value = 0.0
    g.message_t = 0.0
    g.level.engage_boss()
    check("护盾未破时提示先破护盾", "护盾" in g._status_line()[0])
    g.level.boss.shield_broken = True
    g.level.boss.shield = 0.0
    check("Boss 破灯提示进入状态条", "灯火" in g._status_line()[0])
    g.level.boss.state = "stun"            # vulnerable 为只读派生属性
    check("虚弱提示切换为破灯时机", "破灯时机" in g._status_line()[0])

    print("【诊断面板层级】")
    dbg = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
    dbg.fill((0, 0, 0, 0))
    r.draw_debug_panel(dbg, [f"line {i}" for i in range(9)])
    da = alpha_view(dbg)
    check("F1 面板不占用下沿状态条",
          int(da[:, SCREEN_H - HUD_STATUS_BAND_H:SCREEN_H].max()) == 0)
    check("F1 面板位于左侧安全区", int(da[500:SCREEN_W, :].max()) == 0)

    print(f"\n结果：{'全部通过' if FAILED == 0 else f'{FAILED} 项失败'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
