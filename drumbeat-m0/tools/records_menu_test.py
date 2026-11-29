#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""菜单 / 关卡选择 / 本地记录榜 / 待机立绘专项回归。"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("DRUMBEAT_NULL_AUDIO", "1")
os.environ.setdefault("DRUMBEAT_SAVE_DIR", os.path.join(tempfile.gettempdir(), "drumbeat_test_save"))

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import pygame  # noqa: E402

from drumbeat import records as rr          # noqa: E402
from drumbeat.app import Game, MENU_ITEMS   # noqa: E402
from drumbeat.audio import NullAudioEngine  # noqa: E402
from drumbeat.config import DATA            # noqa: E402
from drumbeat.level import Level            # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}  {detail}")


class FakeKeys(dict):
    def __getitem__(self, key):
        return self.get(key, False)


def main() -> None:
    pygame.init()
    pygame.display.set_mode((1280, 720))
    with tempfile.TemporaryDirectory() as td:
        rr.RECORD_FILE = os.path.join(td, "play_records.json")

        # ---- 关卡索引（可扩展结构）----
        check("levels.json 至少包含默认关卡", len(DATA.levels) >= 1, str(len(DATA.levels)))
        spec = DATA.levels[0]
        check("默认关卡 id 正确", spec["id"] == "M0-1", spec["id"])
        lv = Level(spec)
        check("Level(spec) 加载关卡数据", lv.goal_x > 0 and len(lv.enemy_specs) > 0)

        g = Game()
        g.audio = NullAudioEngine()
        check("菜单有关卡选择", "选择关卡" in MENU_ITEMS)
        check("菜单有记录榜", "记录榜" in MENU_ITEMS)
        check("菜单不再有退出项（仅关窗退出）", "退出游戏" not in MENU_ITEMS)

        # ---- 关窗事件才退出 ----
        pygame.event.clear()
        pygame.event.post(pygame.event.Event(pygame.QUIT))
        g.inputs.poll(0.0)
        check("QUIT 事件被捕获", g.inputs.quit_requested)
        g.inputs.quit_requested = False

        # ---- 游戏中 Esc 只返回菜单，并自动记未通关 ----
        g.state = "playing"
        g._run_start = datetime.now() - timedelta(seconds=4)
        g._run_recorded = False
        g._prev_keys = {}
        with patch("pygame.key.get_pressed", return_value=FakeKeys({pygame.K_ESCAPE: True})):
            rv = g._global_keys(None)
        check("Esc 不退出进程", rv is False)
        check("游戏中 Esc 返回菜单", g.state == "menu", g.state)
        first = rr.load()
        check("Esc 返回菜单自动记一局未通关", len(first) == 1 and not first[0]["cleared"])

        # ---- 第二次 Esc 仍有效（修复边沿检测）----
        g.state = "playing"
        g._run_recorded = True
        with patch("pygame.key.get_pressed", return_value=FakeKeys({})):
            g._global_keys(None)
        with patch("pygame.key.get_pressed", return_value=FakeKeys({pygame.K_ESCAPE: True})):
            g._global_keys(None)
        check("松开再按 Esc 仍返回菜单", g.state == "menu", g.state)

        # ---- 菜单 Esc 不退出 ----
        g._prev_keys = {}
        with patch("pygame.key.get_pressed", return_value=FakeKeys({pygame.K_ESCAPE: True})):
            rv = g._global_keys(None)
        check("菜单 Esc 不退出", rv is False and g.state == "menu")

        # ---- 记录字段、排名与配色 ----
        rr.save([])
        base = datetime(2026, 11, 26, 9, 30, 0)
        for secs, cleared in ((31.5, True), (18.25, True), (12.0, False)):
            rr.append("M0-1", "第一关", base, base + timedelta(seconds=secs), secs, cleared,
                      perfect_rate=0.6)
        rows = rr.load()
        check("每条记录含日期/开局/结束/耗时",
              all(k in rows[0] for k in ("date", "start_time", "end_time", "duration_s")))
        check("通关记录蓝色标记", rr.BLUE == (92, 176, 255))
        check("未通关记录红色标记", rr.RED == (255, 96, 96))
        top = rr.completed(rows, "M0-1")
        check("排行榜按耗时升序", [r["duration_s"] for r in top] == [18.25, 31.5],
              str([r["duration_s"] for r in top]))
        check("未通关记录不进排行榜", len(top) == 2)
        best = rr.personal_best(rows, "M0-1")
        check("个人前三快排序", [r["duration_s"] for r in best] == [18.25, 31.5])
        check("金银铜标识", (rr.medal(1), rr.medal(2), rr.medal(3)) == ("金", "银", "铜"))
        check("排名可回查", rr.rank_of(rows, top[0]) == 1)
        g.record_rows = rows
        g._last_record = rows[0]
        g._last_rank = 1

        # ---- 新界面可渲染 ----
        g._render_level_menu(g.screen)
        check("关卡选择界面渲染", True)
        g._render_records_menu(g.screen)
        check("记录榜界面渲染", True)
        g.state = "playing"
        g._render(0.0, 0.016)
        check("结算/游玩渲染无异常", True)

        # ---- 待机立绘完整度（修复抠图）----
        import numpy as np
        a = pygame.surfarray.array_alpha(g.renderer.assets.player("idle", 0))
        opaque = int((a > 200).sum())
        semi = int(((a > 10) & (a <= 200)).sum())
        check("待机帧主体完全不透明", opaque > 4500, f"opaque={opaque}")
        check("待机帧半透明光晕已消除", semi < 900, f"semi={semi}")

    print(f"\nRESULT: {PASS} PASS / {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
