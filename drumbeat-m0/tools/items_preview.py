#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 3 装备界面定点截图：行装页、对比面板、拾取卡片、净装/携装双 tab 榜。

用法（在 drumbeat-m0 目录下）：python tools/items_preview.py
输出到 items_preview_out/。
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
from drumbeat.items import ITEMS, SLOTS as ITEMS_SLOTS  # noqa: E402

OUT = os.path.join(ROOT, "items_preview_out")

# 演示用背包：四个部位各来一套素 / 彩 / 绝，保证候选列表有内容、对比有差异。
DEMO_OWNED = [
    "w_dao_su_01", "w_dao_cai_01", "w_dao_jue_01",
    "h_mian_su_01", "h_mian_cai_01", "h_mian_jue_01",
    "wa_yao_su_01", "wa_yao_cai_01", "wa_yao_jue_01",
    "d_chui_su_01", "d_chui_cai_01", "d_chui_jue_01",
]
DEMO_EQUIP = {"weapon": "w_dao_jue_01", "head": "h_mian_cai_01",
              "waist": "wa_yao_su_01", "drumstick": "d_chui_cai_01"}


def shot(g: Game, name: str) -> None:
    pygame.image.save(g.screen, os.path.join(OUT, name + ".png"))
    print("saved", name)


def dress(g: Game) -> None:
    """把演示背包灌进内存档案并穿上，全程不落盘（预览脚本不许改玩家存档）。"""
    g.profile["owned"] = list(DEMO_OWNED)
    g.profile["equipped"] = dict(DEMO_EQUIP)
    for slot in ITEMS_SLOTS:
        g.loadout.equip(ITEMS.get(DEMO_EQUIP.get(slot)), slot)
    g._sync_loadout()


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    pygame.init()
    pygame.display.set_mode((1280, 720))
    g = Game()
    dress(g)

    # ---------------- 1 行装页：武器部位，已穿绝品
    g.state = "menu"
    g.show_level_menu = False
    g.show_records_menu = False
    g.show_char_menu = False
    g.show_help_menu = False
    g.show_loadout_menu = True
    g.loadout_slot = 0
    g.loadout_sel = 0          # 0 是「卸下」（打开菜单的原生默认态），1 素 / 2 彩 / 3 绝
    g._render(0.0, 0.0)
    shot(g, "01_loadout")

    # ---------------- 2 对比面板：选中彩品，右侧逐条差异
    g.loadout_sel = 2
    g._render(0.0, 0.0)
    shot(g, "02_compare")

    # ---------------- 3 拾取卡片：局内右下角三张叠着浮出
    g.show_loadout_menu = False
    g.state = "playing"
    g._apply_level(1)
    p = g.player
    p.x, p.y = 50.5, 3.4
    p.on_ground = True
    g.level.update_zone(p.x)
    for name in ("w_dao_jue_01", "h_mian_cai_01", "d_chui_su_01"):
        g._push_pickup(ITEMS.get(name), 1.2)
    for _ in range(30):
        g._render(0.0, 1.0 / 60.0)
    shot(g, "03_pickup")

    # ---------------- 4 双 tab 榜：携装 tab 里净装成绩也列出来，行尾标「携装」
    g.state = "menu"
    g.show_records_menu = True
    g.record_rows = [
        {"level_id": "M1-1", "level_name": "初阵", "player_id": "local",
         "date": "2026-11-30", "start_time": "10:02:11", "end_time": "10:03:48",
         "start_iso": "2026-11-30T10:02:11", "end_iso": "2026-11-30T10:03:48",
         "duration_s": 97.4, "cleared": True, "perfect_rate": 0.71,
         "equipped": False, "loadout_hash": ""},
        {"level_id": "M1-1", "level_name": "初阵", "player_id": "local",
         "date": "2026-11-30", "start_time": "10:20:05", "end_time": "10:21:35",
         "start_iso": "2026-11-30T10:20:05", "end_iso": "2026-11-30T10:21:35",
         "duration_s": 90.1, "cleared": True, "perfect_rate": 0.78,
         "equipped": True, "loadout_hash": "a1b2c3d4"},
        {"level_id": "M1-1", "level_name": "初阵", "player_id": "local",
         "date": "2026-11-30", "start_time": "10:33:40", "end_time": "10:34:59",
         "start_iso": "2026-11-30T10:33:40", "end_iso": "2026-11-30T10:34:59",
         "duration_s": 79.2, "cleared": False, "perfect_rate": 0.62,
         "equipped": True, "loadout_hash": "a1b2c3d4"},
    ]
    g.records_tab = "gear"
    g.records_scroll = 0
    g._render(0.0, 0.0)
    shot(g, "04_records_gear")

    g.records_tab = "solo"
    g._render(0.0, 0.0)
    shot(g, "05_records_solo")


if __name__ == "__main__":
    main()
