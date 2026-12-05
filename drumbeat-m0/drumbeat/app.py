"""主循环与运行时装配。"""
from __future__ import annotations

import csv
import ctypes
import os
import random
import sys
import time
from datetime import datetime

import pygame

from .audio import AudioEngine, NullAudioEngine
from .combat import PlayerCombat
from .config import DATA, FIXED_DT, SCREEN_H, SCREEN_W, app_dir
from .energy import DrumEnergy
from .hud import GOLD, GREY, ORANGE, RED, WHITE, Renderer, load_font
from .inputs import InputManager
from .gesture import PoseService
from .judgement import Judgement
from .level import Level
from .motion import PlayerBody, Rect
from .items import ITEMS, Loadout, SLOTS as ITEMS_SLOTS
from . import profile as user_profile
from . import records as run_records
from .synth import Bank
from .tempo import MusicDirector


# 只有关闭窗口才退出进程，因此菜单不再提供「退出游戏」项；Esc 统一只做返回。
MENU_ITEMS = ("开始游戏", "选择关卡", "选择角色", "行装", "记录榜", "操作说明")

_ICON_FONTS: dict[int, pygame.font.Font] = {}


def _icon_font(size: int) -> pygame.font.Font:
    """装备图标字号的字体缓存。

    图标每帧每件都要画，`load_font` 每次都走 match_font + 新建 FreeType 实例，
    十几次候选就是每帧十几次字体查找，必须缓存。
    """
    f = _ICON_FONTS.get(size)
    if f is None:
        f = load_font(size)
        _ICON_FONTS[size] = f
    return f


# 角色列表：后续新增角色只需在此追加一项。
# 字段：id(唯一) / name(名称) / title(称号) / portrait(立绘素材键，取 characters/player 下某帧)
#       desc(描述) / locked(是否未解锁)
CHARACTERS = [
    {
        "id": "yingge_shaonian",
        "name": "英歌少年",
        "title": "踏鼓 · 初阵",
        "portrait": "idle",        # 立绘：用完整待机帧（新抠图，脸部与衣服不残缺）
        "desc": "潮汕英歌舞的年轻鼓手，以鼓为节、以槌为刃。",
        "passive": {"id": "buzhi_zhi_zhi", "name": "不灭之志",
                    "regen_pct_per_s": float(DATA.combat["passive_regen_pct_per_s"])},
        "locked": False,
    },
]


class FeelParam:
    def __init__(self, label: str, getter, setter, step: float, fmt: str = "{:.2f}"):
        self.label = label
        self.getter = getter
        self.setter = setter
        self.step = step
        self.fmt = fmt

    def value_str(self) -> str:
        v = self.getter()
        if isinstance(v, str):
            return v
        return self.fmt.format(v)


class Game:
    def __init__(self, null_audio: bool | None = None) -> None:
        pygame.init()
        pygame.display.set_caption("踏鼓 · Project Drumbeat — M0 原型")
        self.screen = pygame.display.set_mode((SCREEN_W, SCREEN_H))
        self._disable_ime()
        self.clock = pygame.time.Clock()

        self.bank = Bank()
        # 静音开关：测试与自动截图会反复 new Game，每次真开 PortAudio 流会在
        # 若干次后把音频设备耗尽并触发原生崩溃（SIGSEGV/SIGILL）。SDL_AUDIODRIVER
        # 只影响 pygame.mixer，管不到 sounddevice，所以必须显式走这里。
        if null_audio is None:
            null_audio = os.environ.get("DRUMBEAT_NULL_AUDIO", "") not in ("", "0")
        self.audio = NullAudioEngine() if null_audio else AudioEngine()
        if not self.audio.start():
            print("[warn] 音频设备不可用，降级为 NullAudioEngine（判定仍可跑通，但无声音）")
            self.audio.stop()
            self.audio = NullAudioEngine()
            self.audio.start()

        self.renderer = Renderer()
        self.inputs = InputManager()
        # 手势层是可选的外挂输入源：默认不启动（省得每个测试实例都抢摄像头），
        # F5 / `--pose` / `DRUMBEAT_POSE=1` 打开。它只往 InputFrame 里注入
        # held 与 Press，判定层对此完全无感。
        self.pose: PoseService | None = None
        self.pose_beat_hint = True
        self._no_hand_since: float | None = None
        self._last_hand_hint = -99.0
        # 关卡索引驱动：DATA.levels[0] 为默认关卡，切换关卡时整体替换 Level 实例。
        self.level_index = 0
        self.level_spec = DATA.levels[0] if DATA.levels else DATA.level
        self.level = Level(self.level_spec)
        self.renderer.cam.set_bounds(self.level)
        self.music = MusicDirector(self.audio, self.bank)
        self.judgement = Judgement(self.music)
        self.energy = DrumEnergy()
        self.player = PlayerBody(self.level)
        self.combat = PlayerCombat(self.judgement, self.energy)

        self.elapsed = 0.0
        self.hitstop_t = 0.0
        self.acc = 0.0
        self.state = "menu"         # menu / playing / dead / cleared
        self.menu_index = 0
        self.menu_t = 0.0
        self.death_t = 0.0
        self.paused = False
        self.show_debug = False
        self.show_feel = False
        self.feel_sel = 0
        self.show_help = False
        self.show_help_menu = False
        self.show_char_menu = False
        self.show_level_menu = False
        self.show_records_menu = False
        self.level_menu_index = 0
        self.records_scroll = 0
        self.char_index = 0
        self.selected_char_id = CHARACTERS[0]["id"]
        # 记录榜：每局开始打时间戳，结束（通关/阵亡/返回菜单/关窗）时自动落盘。
        self.record_rows = run_records.load()
        self._run_start: datetime | None = None
        self._run_recorded = True
        self._last_record: dict | None = None
        self._last_rank: int | None = None
        self.fps = 0.0
        self.poll_hz = 0.0
        self._poll_count = 0
        self._poll_window_t = time.perf_counter()
        self.message = ""
        self.message_t = 0.0
        self.message_color = GOLD
        self.runs = 0
        self.finisher_count = 0
        self._pending_boss_layer: str | None = None
        self._quit_requested = False
        self._shake_buf: pygame.Surface | None = None
        self._cinematic_lock = 0.0       # 演出锁定剩余秒数（首领登场期间锁操作）
        self._cam_zone_id: str | None = self.level.current_zone_id or None  # 相机所属 zone
        self.gear_hint_cd = 0.0          # 机关/锁门文字提示的冷却（避免贴墙时刷屏）
        self._wall_hinted = False        # 可破坏墙只提示一次

        # 档案与行装。读档失败 profile.load 内部已回默认，绝不阻塞开局。
        self.profile = user_profile.load()
        self.loadout = Loadout(ITEMS, user_profile.equipped_map(self.profile))
        self.show_loadout_menu = False
        self.loadout_slot = 0            # 0..3 对应 items.SLOTS
        self.loadout_sel = 0             # 当前部位下的候选序号
        self.records_tab = "solo"        # solo=净装 / gear=携装（默认停在净装）
        self.pickup_cards: list[dict] = []   # 右下角拾取卡片 [{item, t}]
        self._last_grant: dict | None = None  # 本局通关奖励，供结算界面显示
        self._drop_rng = random.Random()     # 掉落用独立随机源，不扰动战斗随机

        self._apply_character()
        self._sync_loadout()
        self.feel_params = self._build_feel_params()
        self.log_path = os.path.join(app_dir(), "playtest_log.csv")

    # ------------------------------------------------------------------ 输入环境
    @staticmethod
    def _disable_ime() -> None:
        """对游戏窗口关闭中文输入法（IME）。

        中文 IME 激活时，字母 / 空格 / 数字等按键会被组词窗口拦截，
        游戏收不到任何 KEYDOWN，表现为"所有按键失效"。
        游戏不需要文字输入：先停用 pygame 的文本输入，再把窗口的 IME
        上下文解除关联（ImmAssociateContext(hwnd, None)）。
        """
        if sys.platform != "win32":
            return
        try:
            pygame.key.stop_text_input()
            hwnd = pygame.display.get_wm_info().get("window")
            if hwnd:
                ctypes.WinDLL("imm32").ImmAssociateContext(hwnd, None)
        except Exception as exc:
            print(f"[warn] 关闭 IME 失败（不影响其他功能）：{exc}")

    def enable_pose(self, on: bool = True) -> None:
        """开/关手势控制。启动失败只影响手势链路，键盘照常可玩。"""
        if on:
            if self.pose is None:
                self.pose = PoseService()
                self.pose_beat_hint = bool(self.pose.p.get("beat_hint", True))
            if self.pose.enabled:
                return
            self._say("手势模式启动中……预览窗出现后把手放回自然位", 3.0)
            if self.pose.start():
                self._say("手势模式已开启：右手向右走 / 左手向左走 / 双手上扬跳 / 手往下压蹲 / "
                          "单拳出槌 / 双拳满堂彩（F5 关闭，F6 重定原点）", 6.0)
            else:
                err = self.pose.error
                self.pose.error = ""
                self._say(f"手势模式启动失败：{err}", 6.0, RED)
        else:
            if self.pose is not None and self.pose.enabled:
                self.pose.stop()
                self._say("手势模式已关闭（键盘仍可用）", 2.5)
        self.show_debug = self.show_debug or bool(self.pose and self.pose.enabled)

    def _pose_hand_hint(self, t: float) -> None:
        """手长时间不在画面时在下沿状态条提醒（预览窗可能被最小化/挡住）。"""
        if self.pose is None:
            return
        hands = int(self.pose.snapshot()["debug"].get("hands", 0))
        if hands > 0:
            self._no_hand_since = None
            return
        if self._no_hand_since is None:
            self._no_hand_since = t
        elif t - self._no_hand_since > 1.5 and t - self._last_hand_hint > 5.0:
            self._last_hand_hint = t
            self._say("手不在画面 — 抬到摄像头前（预览窗会亮红框）", 1.6, ORANGE)

    def _apply_character(self) -> None:
        """把当前选中角色的被动注入玩家；切换角色后立即生效。"""
        ch = next((c for c in CHARACTERS if c["id"] == self.selected_char_id), None)
        passive = ch.get("passive", {}) if ch else {}
        self.player.set_character(self.selected_char_id,
                                  float(passive.get("regen_pct_per_s", 0.0)))

    # ------------------------------------------------------------------ 行装
    def _sync_loadout(self) -> None:
        """把四部位词条刷进玩家 / 鼓劲 / 判定。

        每帧都调：`last_stand` 依赖实时血量，缓存一份就会过期。开销只是几个浮点
        加乘，120Hz 下可以忽略。
        """
        st = self.loadout.apply(self.player)
        self.energy.gain_mult = st.energy_gain_mult
        self.energy.graze_mult = st.graze_gain_mult
        # 定拍：脱拍不重置连击。只改 streak，档位与合拍率统计完全不动。
        self.judgement.keep_off_streak = self.loadout.has_perk("tempo_anchor")

    def _set_equipped(self, slot: str, item_id: str | None) -> None:
        """换装并落盘。UI 与调试指令共用这一个入口。"""
        self.loadout.equip(ITEMS.get(item_id), slot)
        user_profile.equip(self.profile, slot, item_id)
        user_profile.save(self.profile)
        self._sync_loadout()

    def _owned_slots(self, slot: str) -> list:
        """某部位下玩家实际拥有的装备，按「稀有度降序 → 名称」排，方便一眼看到最好的。"""
        order = {"jue": 0, "cai": 1, "su": 2}
        rows = [ITEMS.get(i) for i in self.profile.get("owned", [])]
        rows = [r for r in rows if r is not None and r.slot == slot]
        return sorted(rows, key=lambda r: (order.get(r.rarity, 9), r.name))

    def _push_pickup(self, item, seconds: float = 1.4) -> None:
        self.pickup_cards.append({"item": item, "t": float(seconds), "t0": float(seconds)})
        del self.pickup_cards[:-4]      # 最多同时挂 4 张，避免刷屏叠字

    def _update_pickup_cards(self, dt: float) -> None:
        for c in self.pickup_cards:
            c["t"] = max(0.0, c["t"] - dt)
        self.pickup_cards = [c for c in self.pickup_cards if c["t"] > 0.0]

    # ------------------------------------------------------------------ 节奏特效
    def _perk_shock(self, knock: float, radius: float, t: float,
                    damage: float = 0.0, label: str = "") -> None:
        """共鸣 / 破阵共用的范围冲击。`damage=0` 时只击退不动血（共鸣的口径）。"""
        p = self.player
        touched = 0
        for e in self.level.hit_targets:
            if e.dead or abs(e.x - p.x) > radius:
                continue
            box = e.aabb()
            if box.y > p.y + p.height + 1.0:     # 高处的目标不参与，避免隔层命中
                continue
            if damage > 0.0:
                e.take_damage(damage, grade="perfect", source="perk")
            if knock > 0.0 and not e.dead and getattr(e, "knockbackable", False):
                e.launch(p.facing)
            touched += 1
        if touched:
            self.renderer.cam.shake(4.5, 0.16)
            self.hitstop_t = max(self.hitstop_t, 0.035)
            if label:
                self._say(label, 0.6, GOLD)

    def _apply_hit_perks(self, ev: dict) -> None:
        """on_hit / on_perfect。

        `combat.py` 只负责算判定与伤害，装备收益在这里落地——判定层不认识
        items，装备也改不动判定窗口（ADR-001 的边界）。
        """
        if not ev.get("hits"):
            return
        grade = self.combat.grade or "off"
        extra = self.loadout.perk("on_hit", {"grade": grade})
        if grade == "perfect":
            extra.update(self.loadout.perk("on_perfect", {"grade": grade}))
        if not extra:
            return
        if extra.get("keep_streak"):
            self.judgement.keep_off_streak = True
        if extra.get("bonus_energy"):
            self.energy.add_bonus(float(extra["bonus_energy"]))
        if extra.get("shock_knock"):
            self._perk_shock(float(extra["shock_knock"]),
                             float(extra.get("shock_radius", 3.0)),
                             self.audio.audio_time(), label="共鸣")

    def _apply_parry_perk(self, ev: dict) -> None:
        """on_parry：蓄势——弹反成功额外延长眩晕。"""
        extra = self.loadout.perk("on_parry", {"perfect": bool(ev.get("parry_perfect"))})
        if not extra.get("stun_bonus_s"):
            return
        target = ev.get("target")
        if target is None:
            return
        cur = float(getattr(target, "stun_t", 0.0))
        target.stun(cur + float(extra["stun_bonus_s"]))

    def _apply_graze_perk(self) -> None:
        """on_graze：贴刃——擦弹回血。"""
        extra = self.loadout.perk("on_graze", {})
        if not extra.get("heal"):
            return
        p = self.player
        before = p.hp
        p.hp = min(p.max_hp, p.hp + float(extra["heal"]))
        if p.hp > before + 1e-6:
            self._say(f"贴刃 +{p.hp - before:.0f}", 0.6, GOLD)

    def _apply_dash_perk(self) -> None:
        """on_dash_start：破阵——抢步起步的范围伤害。"""
        extra = self.loadout.perk("on_dash_start", {})
        if not extra.get("shock_damage"):
            return
        self._perk_shock(0.0, float(extra.get("shock_radius", 2.2)),
                         self.audio.audio_time(),
                         damage=float(extra["shock_damage"]), label="")


    def _grant_clear_reward(self) -> None:
        """通关必得一件（定案 #4）：按权重抽，第 6 箱保底出绝，入包并落档。"""
        pity = int(self.profile.get("chest_since_mythic", 0) or 0)
        try:
            item, rarity, counter = ITEMS.roll_drop(self._drop_rng, pity)
        except ValueError as exc:
            print(f"[warn] 掉落失败（不影响通关）：{exc}")
            return
        is_new = user_profile.add_item(self.profile, item.id)
        self.profile["chest_since_mythic"] = counter
        user_profile.save(self.profile)
        self._last_grant = {"item": item, "rarity": rarity, "is_new": is_new}
        self._push_pickup(item)
        self._say(f"获得{'新品 ' if is_new else ''}{item.name}", 1.8,
                  ITEMS.rarity_color(item.rarity))

    # ------------------------------------------------------------------ 手感参数
    def _build_feel_params(self) -> list[FeelParam]:
        m = DATA.motion
        a = DATA.assist
        j = DATA.judgement
        c = DATA.combat

        def rejump() -> None:
            self.player.gravity, self.player.jump_v = DATA.jump_physics()

        def sync_judge() -> None:
            self.judgement.perfect_ms = float(j["perfect_ms"])
            self.judgement.good_ms = float(j["good_ms"])

        def num(d: dict, key: str, step: float, after=None, floor: float = 0.0):
            def f(delta: float) -> None:
                d[key] = max(floor, d[key] + delta * step)
                if after is not None:
                    after()
            return f

        def set_anchor(delta: float) -> None:
            opts = j["anchor_options"]
            i = opts.index(j["anchor"]) if j["anchor"] in opts else 0
            i = (i + (1 if delta > 0 else -1)) % len(opts)
            j["anchor"] = opts[i]
            self.judgement.set_anchor(opts[i])

        return [
            FeelParam("最大移速 (单位/秒)", lambda: m["max_speed"], num(m, "max_speed", 0.5, rejump), 1),
            FeelParam("加速度 (单位/秒²)", lambda: m["acceleration_per_s2"], num(m, "acceleration_per_s2", 2.0), 1),
            FeelParam("摩擦力 (单位/秒²)", lambda: m["friction_per_s2"], num(m, "friction_per_s2", 2.0), 1),
            FeelParam("跳跃高度 (单位)", lambda: m["jump_height_units"], num(m, "jump_height_units", 0.2, rejump, floor=0.5), 1),
            FeelParam("滞空时间 (ms)", lambda: m["air_time_ms"], num(m, "air_time_ms", 20.0, rejump, floor=100.0), 1, "{:.0f}"),
            FeelParam("抢步速度 (单位/秒)", lambda: m["dash_speed"], num(m, "dash_speed", 1.0), 1),
            FeelParam("抢步无敌 (ms)", lambda: m["dash_invincible_ms"], num(m, "dash_invincible_ms", 20.0), 1, "{:.0f}"),
            FeelParam("起跳缓冲 (ms)", lambda: a["jump_buffer_ms"], num(a, "jump_buffer_ms", 20.0), 1, "{:.0f}"),
            FeelParam("土狼时间 (ms)", lambda: a["coyote_ms"], num(a, "coyote_ms", 20.0), 1, "{:.0f}"),
            FeelParam("命中停顿上限 (ms)", lambda: a["hitstop_max_ms"], num(a, "hitstop_max_ms", 10.0), 1, "{:.0f}"),
            FeelParam("对击窗口 (ms)", lambda: c["parry_window_ms"], num(c, "parry_window_ms", 10.0), 1, "{:.0f}"),
            FeelParam("完美合拍窗口 (ms)", lambda: j["perfect_ms"], num(j, "perfect_ms", 5.0, sync_judge), 1, "{:.0f}"),
            FeelParam("合拍窗口 (ms)", lambda: j["good_ms"], num(j, "good_ms", 5.0, sync_judge), 1, "{:.0f}"),
            FeelParam("判定锚点", lambda: j["anchor"], set_anchor, 1),
            FeelParam("用户校准偏移 (ms)", lambda: j["user_offset_ms"], self._set_offset, 5, "{:.0f}"),
        ]

    def _set_offset(self, delta: float) -> None:
        v = max(-150.0, min(150.0, float(DATA.judgement["user_offset_ms"]) + delta * 5))
        DATA.judgement["user_offset_ms"] = v
        self.judgement.set_offset_ms(v)

    def _sync_params_from_data(self) -> None:
        self.judgement.perfect_ms = float(DATA.judgement["perfect_ms"])
        self.judgement.good_ms = float(DATA.judgement["good_ms"])
        self.judgement.anchor = DATA.judgement["anchor"]
        self.player.gravity, self.player.jump_v = DATA.jump_physics()

    # ------------------------------------------------------------------ 关卡 / 记录
    def _apply_level(self, index: int) -> None:
        """切换到索引指定的关卡（新增关卡只需改 levels.json）。"""
        if not DATA.levels:
            return
        self.level_index = index % len(DATA.levels)
        self.level_spec = DATA.levels[self.level_index]
        self.level = Level(self.level_spec)
        self.player.level = self.level
        self.renderer.cam.script_x = None
        self.renderer.cam.clear_shake()
        self.renderer.cam.zoom = self.renderer.cam.target_zoom = 1.0
        self.renderer.cam.set_bounds(self.level)
        self._cam_zone_id = self.level.current_zone_id or None
        self.gear_hint_cd = 0.0
        self._wall_hinted = False

    def _finish_run(self, cleared: bool) -> None:
        """结束当前一局并写入本地记录；重复调用只会落盘一次。"""
        if self._run_recorded or self._run_start is None:
            return
        end = datetime.now()
        # 与结算画面显示的计时保持一致（固定步长累计，hitstop 不计时）；
        # 无有效游戏计时时（如刚开局就返回）退回墙钟差。
        duration = float(self.elapsed) if self.elapsed > 0.0 else max(
            0.0, (end - self._run_start).total_seconds())
        st = self.judgement.stats()
        row = run_records.append(
            str(self.level_spec.get("id", "M0-1")),
            str(self.level_spec.get("name", "")),
            self._run_start, end, duration, cleared,
            perfect_rate=float(st.get("perfect_rate", 0.0)),
            loadout_hash=self.loadout.hash(),
            equipped=not self.loadout.is_empty(),
        )
        self._run_recorded = True
        self.record_rows = run_records.load()
        self._last_record = row
        self._last_rank = run_records.rank_of(self.record_rows, row)
        if cleared:
            # 通关必得一件（定案 #4）。放在 _run_recorded 之后，保证一局只发一次。
            self._grant_clear_reward()

    # ------------------------------------------------------------------ 重置
    def restart(self, full: bool = False) -> None:
        if not self._run_recorded:
            self._finish_run(cleared=(self.state == "cleared"))
        if full:
            self.level.reset()
            self.music.reset()
            self.judgement.reset_run()
            self.energy.reset()
            self.renderer.reset_bar_fx()
            self.renderer.cam.clear_shake()
            self._pending_boss_layer = None
            self._cinematic_lock = 0.0
            self.renderer.cam.script_x = None
            self.renderer.cam.zoom = self.renderer.cam.target_zoom = 1.0
            self.renderer.cam.set_bounds(self.level)
            self._cam_zone_id = self.level.current_zone_id or None
            self._wall_hinted = False
            self.gear_hint_cd = 0.0
            self.runs += 1
            self._run_start = datetime.now()
            self._run_recorded = False
            self._last_record = None
            self._last_rank = None
        self.player.respawn(self.level.checkpoint_x if full is False else self.level.start_x)
        self.combat.attack_id = None
        self.elapsed = 0.0
        self.state = "playing"
        self.death_t = 0.0
        self.menu_index = 0
        self.menu_t = 0.0
        self.message = "重新出发" if full else "从检查点重开"
        self.message_t = 1.2

    # ------------------------------------------------------------------ 菜单
    def _handle_menu(self) -> None:
        """菜单态的输入处理：上下移动选择、回车确认（Esc 由全局处理，只返回不退出）。"""
        n = len(MENU_ITEMS)
        if self._key_edge(pygame.K_UP) or self._key_edge(pygame.K_w):
            self.menu_index = (self.menu_index - 1) % n
        if self._key_edge(pygame.K_DOWN) or self._key_edge(pygame.K_s):
            self.menu_index = (self.menu_index + 1) % n
        if self._key_edge(pygame.K_RETURN) or self._key_edge(pygame.K_SPACE):
            self._menu_confirm()

    def _menu_confirm(self) -> None:
        """确认菜单选择。"""
        item = MENU_ITEMS[self.menu_index]
        if item == "开始游戏":
            self._close_submenus()
            self.restart(full=True)
        elif item == "选择关卡":
            self.level_menu_index = self.level_index
            self.show_level_menu = True
        elif item == "选择角色":
            self.char_index = max(0, next((i for i, c in enumerate(CHARACTERS)
                                            if c["id"] == self.selected_char_id), 0))
            self.show_char_menu = True
        elif item == "行装":
            self.loadout_slot = 0
            self.loadout_sel = 0
            self.show_loadout_menu = True
        elif item == "记录榜":
            self.record_rows = run_records.load()
            self.records_scroll = 0
            self.show_records_menu = True
        elif item == "操作说明":
            self.show_help_menu = True

    def _close_submenus(self) -> None:
        self.show_char_menu = False
        self.show_help_menu = False
        self.show_level_menu = False
        self.show_records_menu = False
        self.show_loadout_menu = False

    def _handle_level_menu(self) -> None:
        """关卡选择：上下选关、回车直接开局、Esc 返回。"""
        n = len(DATA.levels)
        if n <= 0:
            self.show_level_menu = False
            return
        if self._key_edge(pygame.K_UP) or self._key_edge(pygame.K_w):
            self.level_menu_index = (self.level_menu_index - 1) % n
        if self._key_edge(pygame.K_DOWN) or self._key_edge(pygame.K_s):
            self.level_menu_index = (self.level_menu_index + 1) % n
        if self._key_edge(pygame.K_RETURN) or self._key_edge(pygame.K_SPACE):
            if DATA.levels[self.level_menu_index].get("unlocked", True):
                self._apply_level(self.level_menu_index)
                self._close_submenus()
                self.restart(full=True)

    def _handle_records_menu(self) -> None:
        """记录榜：上下滚动历史记录，←→ / Tab 切净装·携装，Esc 或回车返回。"""
        if self._key_edge(pygame.K_TAB) or self._key_edge(pygame.K_LEFT) \
                or self._key_edge(pygame.K_RIGHT):
            self.records_tab = "gear" if self.records_tab == "solo" else "solo"
            self.records_scroll = 0
        rows = self._records_in_tab()
        if self._key_edge(pygame.K_UP) or self._key_edge(pygame.K_w):
            self.records_scroll = max(0, self.records_scroll - 1)
        if self._key_edge(pygame.K_DOWN) or self._key_edge(pygame.K_s):
            self.records_scroll = min(max(0, len(rows) - 9), self.records_scroll + 1)
        if self._key_edge(pygame.K_RETURN):
            self.show_records_menu = False

    def _records_in_tab(self) -> list[dict]:
        """按当前 tab 过滤。携装 = 全量（净装成绩也在里面），净装 = 只收空装备栏。"""
        if self.records_tab == "solo":
            return [r for r in self.record_rows if not run_records.is_geared(r)]
        return list(self.record_rows)

    def _handle_help_menu(self) -> None:
        """操作说明子界面的输入：Esc 或 回车 返回主菜单。"""
        if self._key_edge(pygame.K_ESCAPE) or self._key_edge(pygame.K_RETURN):
            self.show_help_menu = False

    def _loadout_candidates(self) -> list:
        """候选列表：第 0 项固定是「卸下」，之后是该部位已拥有的装备。"""
        return [None] + self._owned_slots(ITEMS_SLOTS[self.loadout_slot])

    def _handle_loadout_menu(self) -> None:
        """行装：←→ 换部位、↑↓ 选装备、回车穿上 / 卸下、Esc 返回。"""
        if self._key_edge(pygame.K_LEFT) or self._key_edge(pygame.K_a):
            self.loadout_slot = (self.loadout_slot - 1) % len(ITEMS_SLOTS)
            self.loadout_sel = 0
        if self._key_edge(pygame.K_RIGHT) or self._key_edge(pygame.K_d):
            self.loadout_slot = (self.loadout_slot + 1) % len(ITEMS_SLOTS)
            self.loadout_sel = 0
        slot = ITEMS_SLOTS[self.loadout_slot]
        cands = self._loadout_candidates()
        if self._key_edge(pygame.K_UP) or self._key_edge(pygame.K_w):
            self.loadout_sel = (self.loadout_sel - 1) % max(1, len(cands))
        if self._key_edge(pygame.K_DOWN) or self._key_edge(pygame.K_s):
            self.loadout_sel = (self.loadout_sel + 1) % max(1, len(cands))
        self.loadout_sel = min(self.loadout_sel, max(0, len(cands) - 1))
        if self._key_edge(pygame.K_RETURN) or self._key_edge(pygame.K_SPACE):
            pick = cands[self.loadout_sel] if cands else None
            self._set_equipped(slot, pick.id if pick is not None else None)
            if pick is not None:
                self._say(f"已装备 {pick.name}", 1.0, ITEMS.rarity_color(pick.rarity))

    def _handle_char_menu(self) -> None:
        """角色选择子界面的输入：左右切换、回车确认、Esc 返回。"""
        n = len(CHARACTERS)
        if self._key_edge(pygame.K_LEFT) or self._key_edge(pygame.K_a):
            self.char_index = (self.char_index - 1) % n
        if self._key_edge(pygame.K_RIGHT) or self._key_edge(pygame.K_d):
            self.char_index = (self.char_index + 1) % n
        if self._key_edge(pygame.K_RETURN) or self._key_edge(pygame.K_SPACE):
            # 确认选择（未解锁角色不可选）
            if not CHARACTERS[self.char_index]["locked"]:
                self.selected_char_id = CHARACTERS[self.char_index]["id"]
                self._apply_character()
                self.show_char_menu = False
        if self._key_edge(pygame.K_ESCAPE):
            self.show_char_menu = False

    # ------------------------------------------------------------------ 主循环
    def run(self) -> None:
        # 打包后自动化验证用：设置 DRUMBEAT_SMOKE_FRAMES 可跑固定帧数后自动退出并导出日志
        smoke_frames = int(os.environ.get("DRUMBEAT_SMOKE_FRAMES", "0") or "0")
        frame_i = 0
        running = True
        while running:
            real_dt = self.clock.tick(240) / 1000.0
            self.fps = self.clock.get_fps()
            t = self.audio.audio_time()

            self.inputs.set_frame_time(t)
            frame = self.inputs.poll(t)
            if self.pose is not None and self.pose.enabled:
                # 手势注入：held 做并集、边沿事件带音频时间戳，判定链路不变
                self.pose.poll_into(frame, t, self.inputs.kbd_held)
                self._pose_hand_hint(t)
            elif self.pose is not None and self.pose.error:
                self._say(f"手势模式中断：{self.pose.error}", 4.0, RED)
                self.pose.error = ""
            self._poll_count += 1
            now_perf = time.perf_counter()
            if now_perf - self._poll_window_t >= 0.5:
                self.poll_hz = self._poll_count / (now_perf - self._poll_window_t)
                self._poll_count = 0
                self._poll_window_t = now_perf

            if self._global_keys(frame):
                running = False
                break

            if self.state == "menu":
                self.menu_t += real_dt
                if self.show_level_menu:
                    self._handle_level_menu()
                elif self.show_records_menu:
                    self._handle_records_menu()
                elif self.show_char_menu:
                    self._handle_char_menu()
                elif self.show_loadout_menu:
                    self._handle_loadout_menu()
                elif self.show_help_menu:
                    self._handle_help_menu()
                else:
                    self._handle_menu()
            elif not self.paused:
                self._handle_input(frame, t)
                if self.state == "playing":
                    self.acc += real_dt
                    steps = 0
                    while self.acc >= FIXED_DT and steps < 8:
                        self._step(FIXED_DT, t)
                        self.acc -= FIXED_DT
                        steps += 1
                    if steps >= 8:
                        self.acc = 0.0
                elif self.state == "dead":
                    self.death_t += real_dt
                    if self.death_t >= 1.5:
                        self.restart(full=True)

            self._update_message(real_dt)
            self._update_pickup_cards(real_dt)
            self._render(t, real_dt)
            pygame.display.flip()
            if self.pose is not None:
                self.pose.preview_tick()      # cv2 预览窗只能在主线程刷

            frame_i += 1
            if smoke_frames and frame_i >= smoke_frames:
                running = False

        self._export_log()
        if self.pose is not None:
            self.pose.stop()
        self.audio.stop()
        pygame.quit()

    # ------------------------------------------------------------------ 输入
    def _global_keys(self, frame) -> bool:
        keys = pygame.key.get_pressed()
        # 关窗（QUIT 事件已在 InputManager 中捕获）是唯一的退出方式。
        if self.inputs.quit_requested:
            self._finish_run(cleared=(self.state == "cleared"))
            return True
        # Esc 每帧都采样边沿：子界面先关闭；游戏中只返回菜单；菜单中不做任何事。
        if self._key_edge(pygame.K_ESCAPE):
            if (self.show_level_menu or self.show_records_menu or self.show_char_menu
                    or self.show_help_menu or self.show_loadout_menu):
                self._close_submenus()
            elif self.state != "menu":
                self._finish_run(cleared=(self.state == "cleared"))
                self.state = "menu"
                self.menu_t = 0.0
                self.paused = False
                self.acc = 0.0
                self.show_help = False
        # 面板与调试按键走轮询，避免事件队列被消费两次
        if self._key_edge(pygame.K_F1):
            self.show_debug = not self.show_debug
        if self._key_edge(pygame.K_F2):
            self.show_feel = not self.show_feel
        if self._key_edge(pygame.K_F3):
            self.show_help = not self.show_help
        if self._key_edge(pygame.K_F4):
            self.pose_beat_hint = not self.pose_beat_hint
            self._say(f"跟拍引导 {'开' if self.pose_beat_hint else '关'}", 1.5)
        if self._key_edge(pygame.K_F5):
            self.enable_pose(not (self.pose is not None and self.pose.enabled))
        if self._key_edge(pygame.K_F6) and self.pose is not None and self.pose.enabled:
            self.pose.recenter()
            self._say("手势原点已重定：保持当前手位即为「中间」", 2.0)
        if self._key_edge(pygame.K_p):
            self.paused = not self.paused
        if self._key_edge(pygame.K_r) and self.state != "menu" and not any(
                (self.show_level_menu, self.show_records_menu, self.show_char_menu,
                 self.show_help_menu, self.show_loadout_menu)):
            self.restart(full=True)
        if self._key_edge(pygame.K_1):
            self.music.force_layer("slow")
        if self._key_edge(pygame.K_2):
            self.music.force_layer("mid")
        if self._key_edge(pygame.K_3):
            self.music.force_layer("fast")
        if self._key_edge(pygame.K_4):
            self.music.force_layer("extreme")
        if self.show_feel:
            self._feel_keys()
        return False

    def _key_edge(self, keycode: int) -> bool:
        pressed = pygame.key.get_pressed()[keycode]
        prev = getattr(self, "_prev_keys", {})
        was = prev.get(keycode, False)
        if not hasattr(self, "_prev_keys"):
            self._prev_keys = {}
        self._prev_keys[keycode] = pressed
        return pressed and not was

    def _feel_keys(self) -> None:
        keys = pygame.key.get_pressed()
        if self._key_edge(pygame.K_UP):
            self.feel_sel = (self.feel_sel - 1) % len(self.feel_params)
        if self._key_edge(pygame.K_DOWN):
            self.feel_sel = (self.feel_sel + 1) % len(self.feel_params)
        if self._key_edge(pygame.K_LEFT):
            self.feel_params[self.feel_sel].setter(-1)
        if self._key_edge(pygame.K_RIGHT):
            self.feel_params[self.feel_sel].setter(1)
        if self._key_edge(pygame.K_o):
            self._sync_params_from_data()

    def _handle_input(self, frame, t: float) -> None:
        if self.state != "playing":
            return
        if self._cinematic_lock > 0.0:
            return                          # 登场演出期间锁定操作
        p = self.player
        if frame.just_pressed("jump"):
            p.request_jump()
        if frame.just_pressed("dash"):
            if p.request_dash():
                self._apply_dash_perk()

        # 攻击 / 对击 / 蹲姿挥槌（S+J）/ 劈山（空中 S+J）
        atk_t = frame.first_press_time("attack")
        if atk_t is not None:
            ev = self.combat.press_attack(atk_t, p, bool(frame.held.get("down")), self.level)
            if ev.get("started") or ev.get("chain"):
                # 每一刀重抽一次动画播放速率：手上有变化，判定一点不动
                self.renderer.begin_attack_anim()
            self._consume_events(ev)

        if frame.just_pressed("finisher"):
            ev = self.combat.release_finisher(p, self.level)
            if ev.get("finisher"):
                self.finisher_count += 1
                self._consume_events(ev)
            elif ev.get("rejected"):
                # 手势侧数得清「握了几次双拳」，但游戏只在鼓劲满槽时才放得出来；
                # 不回话的话就成了「手势触发了、finisher_count 还是 0」。
                self._say("鼓劲未满 — 满堂彩要等鼓劲槽亮满", 1.6, ORANGE)

    def _say(self, text: str, seconds: float, color=GOLD) -> None:
        """设置下沿状态条的瞬态消息；同帧后来者覆盖前者。"""
        self.message = text
        self.message_t = max(0.0, float(seconds))
        self.message_color = color

    def _hit_feedback(self, hits, t: float) -> None:
        """命中反馈：轻微击退 + 叠加震动 + 每次随机 ±10% 变速变调的打击音。"""
        if not hits:
            return
        for target in hits:
            if hasattr(target, "nudge"):
                target.nudge(self.player.facing, 0.3)
        cfg = DATA.camera["shake"]
        self.renderer.cam.add_shake(float(cfg["hit_amp_px"]), float(cfg["hit_dur_s"]),
                                    float(cfg["hit_rot_deg"]))
        spread = float(DATA.camera["sfx"]["hit_pitch_range"])
        rate = 1.0 + random.uniform(-spread, spread)
        self.audio.schedule(t, self.bank.feedback["hit"], 0.8, rate=rate)

    def _gear_feedback(self, p, t: float) -> None:
        """弹跳鼓 / 机关 / 锁门 / 破墙的即时反馈。

        集中在一处，因为它们的触发源分属 motion、level 与 combat 三个模块，
        分散写会变成「有的有反馈有的没有」。
        """
        pad = getattr(p, "bounce_pad", None)
        if pad is not None:
            p.bounce_pad = None
            sample = self.bank.samples.get("咚")
            if sample is not None:
                try:
                    self.audio.schedule(t, sample, 1.0)
                except Exception:          # pragma: no cover - 音频不可用时静默降级
                    pass
            self.renderer.cam.shake(2.0, 0.10)

        for sid in self.level.update_switches(p.aabb()):
            sw = self.level.switches.get(sid)
            self._say("机关启动", 0.9, GOLD)
            self.renderer.cam.shake(1.6, 0.12)
            if sw is not None:
                self.renderer.spawn_impact(sw.cx, sw.cy, 0.7)

    def _gear_hints(self, p, dt: float) -> None:
        """贴到锁门 / 可破坏墙时给一次文字提示。

        没有提示时玩家会以为是自己走错了路，而不是「缺个条件」。
        """
        self.gear_hint_cd = max(0.0, self.gear_hint_cd - dt)
        if self.gear_hint_cd > 0.0:
            return
        g = self.level.locked_gate_at(p.aabb())
        if g is not None:
            self._say("鼓锁未开 · 先按机关", 1.1, ORANGE)
            self.gear_hint_cd = 2.5
            return
        if not self._wall_hinted:
            for b in getattr(self.level, "breakables", ()):
                if b.broken:
                    continue
                if abs(p.x - (b.rect.x + b.rect.w / 2.0)) < 2.5:
                    self._say("鼓石墙 · 出槌可碎", 1.4, ORANGE)
                    self._wall_hinted = True
                    self.gear_hint_cd = 2.5
                    return

    def _broken_feedback(self, walls, t: float) -> None:
        """墙体破开：石屑 + 震动 + 一次打击音。"""
        if not walls:
            return
        for w in walls:
            self.renderer.spawn_impact(w.rect.x + w.rect.w / 2.0,
                                       w.rect.y + w.rect.h * 0.5, 1.4)
        self.renderer.cam.shake(4.0, 0.16)
        self._say("石墙破开", 0.8, ORANGE)
        self.audio.schedule(t, self.bank.feedback["hit"], 0.9)

    def _jittered_hitstop(self, ms: float) -> float:
        """命中顿帧时长 ±jitter（秒）。

        只影响画面停顿的长短：`_step` 在顿帧期间整帧 return、`elapsed` 不前进，
        判定用的是音频时间戳，所以这里怎么抖都不会改变判定档位或通关计时。
        """
        j = float(DATA.anim.get("hitstop_jitter_ms", 0.0))
        if j > 0.0:
            ms += random.uniform(-j, j)
        return max(0.0, ms) / 1000.0

    def _consume_events(self, ev: dict) -> None:
        if not ev:
            return
        if ev.get("judge") is not None:
            # 合拍结果只走音频反馈，不再弹出等级文字或闪烁判定圈
            self.audio.schedule(self.audio.audio_time(), self.bank.feedback[ev["judge"].grade], 0.9)
        if ev.get("parry"):
            self._say("合拍弹反！" if ev.get("parry_perfect") else "对击！", 0.9)
            self.audio.schedule(self.audio.audio_time(), self.bank.feedback["parry"], 0.9)
            self._apply_parry_perk(ev)
        if ev.get("parry_fail"):
            self._say("对击过早", 0.7, ORANGE)
            self.audio.schedule(self.audio.audio_time(), self.bank.feedback["off"], 0.7)
        if ev.get("reflect"):
            grade = ev["judge"].grade
            self._say({"perfect": "完美反弹！", "good": "火球反弹！", "off": "勉强拨开"}[grade], 0.9)
        if ev.get("hits") and not ev.get("parry"):
            self._hit_feedback(ev["hits"], self.audio.audio_time())
        elif ev.get("sfx") == "hit" and not ev.get("parry"):
            spread = float(DATA.camera["sfx"]["hit_pitch_range"])
            self.audio.schedule(self.audio.audio_time(), self.bank.feedback["hit"], 0.8,
                                rate=1.0 + random.uniform(-spread, spread))
        if ev.get("finisher"):
            self._say("满堂彩！", 1.5)
        if ev.get("hitstop_ms"):
            self.hitstop_t = max(self.hitstop_t, float(ev["hitstop_ms"]) / 1000.0)

    def _status_line(self) -> tuple[str, tuple[int, int, int]]:
        """下沿状态条内容：瞬态消息 > 满堂彩就绪 > Boss 破灯提示。"""
        if self.message_t > 0.0:
            return self.message, self.message_color
        if self.energy.can_finish(self.judgement.streak):
            return "满堂彩就绪 — 按 F", GOLD
        boss = self.level.boss
        if boss is not None and not boss.dead:
            if not boss.shield_broken:
                return "白灯护体 — 先破护盾", WHITE
            if boss.vulnerable:
                return "破灯时机！全力出槌", GOLD
            return "灯火护体 — 待其虚弱", ORANGE
        return "", GOLD

    def _update_message(self, dt: float) -> None:
        if self.message_t > 0.0:
            self.message_t = max(0.0, self.message_t - dt)

    # ------------------------------------------------------------------ 步进
    def _step(self, dt: float, t: float) -> None:
        if self.hitstop_t > 0.0:
            self.hitstop_t = max(0.0, self.hitstop_t - dt)
            self.music.update(self.player.speed)
            return

        self.elapsed += dt
        p = self.player
        # 装备数值每帧刷新（last_stand 依赖实时血量），必须早于 p.step——
        # 否则这一帧的移速还是上一帧的装备状态。
        self._sync_loadout()
        # 节拍地形：时钟只认 MusicDirector 的拍位（不用 dt 累加），
        # 本帧的实体状态要先刷好，玩家才走在这一帧真实存在的平台上。
        self.level.update_beat(self.music.beat_pos, self.music.bpm)
        trap_events = self.level.update_traps(dt, p.aabb())   # 地刺伸缩 + 炸弹状态机
        held = self.inputs.frame.held
        dir_x = (1.0 if held.get("right") else 0.0) - (1.0 if held.get("left") else 0.0)
        jump = bool(held.get("jump"))
        if self._cinematic_lock > 0.0:
            # 演出期间玩家定住：镜头在首领身上，不接受移动输入
            self._cinematic_lock = max(0.0, self._cinematic_lock - dt)
            dir_x = 0.0
            jump = False
        p.step(dt, dir_x, jump, bool(held.get("down")), self.combat.busy,
               bool(held.get("up")))
        # 机关 / 弹跳鼓 / 锁门提示：都要在玩家位移之后结算
        self._gear_feedback(p, t)
        self._gear_hints(p, dt)
        # 分区推进：只在这里更新，敌人/炸弹的冻结与相机过门都以它为准
        self.level.update_zone(p.x)

        ev = self.combat.update(dt, p, self.level, t)
        if ev.get("judge") is not None:
            self.audio.schedule(t, self.bank.feedback[ev["judge"].grade], 0.9)
        if ev.get("hits"):
            self._hit_feedback(ev["hits"], t)
            self._apply_hit_perks(ev)
        elif ev.get("sfx") == "hit":
            self.audio.schedule(t, self.bank.feedback["hit"], 0.75)
        if ev.get("broken"):
            self._broken_feedback(ev["broken"], t)
        if ev.get("hitstop_ms"):
            self.hitstop_t = max(self.hitstop_t, self._jittered_hitstop(ev["hitstop_ms"]))

        for e in self.level.enemies:
            if not self.level.is_active(e):   # 非活动 zone 冻结：AI/计时器一起停
                continue
            e_ev = e.update(dt, p, t)
            if e_ev.get("hit_player"):
                self._hurt_player(e_ev["hit_player"], t, "受击")
            if e_ev.get("enemy_landed"):
                self._enemy_landed(e_ev["enemy_landed"], t)

        # 陷阱
        box = p.aabb()
        if self.level.spike_active:      # 刺收起时不造成伤害
            for hz in self.level.hazard_rects:
                if box.overlaps(hz):
                    self._hurt_player(15.0, t, "尖刺")
        for ev in trap_events:           # 炸弹：爆炸帧命中，沿远离炸弹方向击飞
            if ev["type"] == "bomb_blast":
                center_x = ev["rect"].x + ev["rect"].w / 2.0
                vx = 7.0 if p.x >= center_x else -7.0
                self._hurt_player(float(ev["damage"]), t, "炸弹", launch=(vx, 7.5))
                self.renderer.cam.shake(6.0, 0.2)

        # Boss 触发与更新
        if not self.level.boss_engaged and p.x >= self.level.boss_trigger_x:
            if self.level.engage_boss():
                self._start_boss_entrance(t)
        boss = self.level.boss
        if boss is not None:
            # Boss 战不限制玩家活动范围：可在全地图自由移动
            b_ev = boss.update(dt, p, t)
            self._consume_boss_events(b_ev, t)
            # 爪击命中请求：用与 hud 一致的判定盒，复用现有事件反馈
            req = b_ev.get("melee_request")
            if req is not None:
                hb = Rect(req["box"].x + req["box"].w - req["reach"],
                          req["box"].y + req["low"], req["reach"], req["high"] - req["low"])
                if hb.overlaps(p.aabb()):
                    self._hurt_player(req["damage"], t, "魇爪")

        # 火球更新（落地优先于命中玩家，见 fireball.py）
        for fb in list(self.level.fireballs):
            f_ev = fb.update(dt, self.level, p, t)
            if f_ev.get("hit_player"):
                c = DATA.combat
                direction = 1.0 if fb.vx >= 0.0 else -1.0
                self._hurt_player(
                    f_ev["hit_player"], t, "焰弹",
                    launch=(direction * float(c["fireball_launch_vx"]),
                            float(c["fireball_launch_vy"])))
            if f_ev.get("graze"):
                self.energy.add_graze()
                self._say("擦弹 +5", 0.5)
                self._apply_graze_perk()
            if f_ev.get("hit_boss") and boss is not None and not boss.dead:
                dmg_ev = boss.take_damage(f_ev["hit_boss"], grade="perfect", source="reflect")
                self._consume_boss_events(dmg_ev, t)
                stun_s = float(f_ev.get("hit_boss_stun_s", 0.0))
                if stun_s > 0.0:
                    boss.stun(stun_s)
                self._hit_feedback([boss], t)
            if f_ev.get("consumed"):
                pass
        self.level.fireballs = [fb for fb in self.level.fireballs if fb.state != "dead"]

        # 鼓劲
        self.energy.add_run(dt, p.speed)
        self.energy.update(dt)

        # 音乐推进（板式由移速驱动；Boss 高潮段由事件请求极板）
        self.music.update(p.speed)
        if self._pending_boss_layer is not None:
            self.music.force_layer(self._pending_boss_layer)
            self._pending_boss_layer = None

        if p.dead:
            self._finish_run(cleared=False)
            self.state = "dead"
            self.death_t = 0.0
        elif (self.level.boss_engaged and boss is not None and boss.landed
              and p.x >= self.level.goal_x):
            # 两段式通关：Boss 已坠地熄灭，且玩家走到旗杆位置才胜利；
            # Boss 未击败时到达旗杆无任何效果
            self._finish_run(cleared=True)
            self.state = "cleared"

    # ------------------------------------------------------------------ 受击 / Boss 反馈
    def _hurt_player(self, amount: float, t: float, label: str,
                     launch: tuple[float, float] | None = None) -> None:
        """统一受击入口：扣血、击退、闪白、hitstop、受击加鼓劲。

        launch 非空时用给定的（水平、上抛）速度击飞，供火球命中使用。
        """
        p = self.player
        if not p.take_damage(float(amount)):
            return                      # 无敌 / 死亡：不扣血、不加鼓劲
        cfg = DATA.boss["combat"]
        if launch is not None:
            p.vx = float(launch[0])
            p.vy = max(p.vy, float(launch[1]))
            p.on_ground = False
            p.jumps_used = max(p.jumps_used, 1)
        else:
            p.vx += (-cfg["hurt_knockback"] if p.facing > 0 else cfg["hurt_knockback"])
        p.hurt_flash_t = float(cfg["hurt_flash_s"])
        self.hitstop_t = max(self.hitstop_t, float(cfg["hurt_hitstop_ms"]) / 1000.0)
        self.energy.add_hurt()
        self.audio.schedule(t, self.bank.feedback["hurt"], 0.8)
        self._say(label, 0.5, RED)

    def _enemy_landed(self, info: dict, t: float) -> None:
        """蹲姿挥槌击飞的小怪落地：全屏轻微震动 + 落地鼓点。伤害已在 Enemy 内结算。"""
        cfg = DATA.enemy
        self.renderer.cam.shake(float(cfg["land_shake_px"]), float(cfg["land_shake_s"]))
        try:
            self.audio.schedule(t, self.bank.samples["咚"], 0.7)
        except Exception:                      # pragma: no cover - 音频不可用时静默降级
            pass

    def _consume_boss_events(self, ev: dict, t: float) -> None:
        if not ev:
            return
        if ev.get("spawn_fireballs"):
            for spec in ev["spawn_fireballs"]:
                self.level.spawn_fireball(spec)
        if ev.get("dim_start"):
            self._say("灯笼魇 · 焰息", 0.8, ORANGE)
        if ev.get("boss_down"):
            self._say("灯火已熄", 2.0)
            self.audio.schedule(t, self.bank.feedback["parry"], 0.9)
        if ev.get("shield_break"):
            stun = float(DATA.boss["shield"]["break_stun_s"])
            self._say(f"护盾击破！灯笼魇眩晕 {stun:.0f} 秒", 2.0, WHITE)
        if ev.get("shield_restored"):
            self._say("灯笼魇 · 护盾重燃", 1.2, WHITE)
        elif ev.get("shield_hit") and ev.get("boss_damage"):
            self._say("白灯护体", 0.4, WHITE)
        elif ev.get("boss_damage") and ev.get("guarded"):
            self._say("灯火护体 · 待其虚弱", 0.6, ORANGE)
        if ev.get("hunter_cast"):
            self._say("灯笼魇 · 狂焰锁定！", 1.0, RED)
        if ev.get("dim_full"):
            self._pending_boss_layer = "extreme"
        if ev.get("boss_landed"):
            self._boss_landed(t)
        if ev.get("entrance_done"):
            self._say("灯笼魇 · 现阵", 1.4, RED)

    # ------------------------------------------------------------------ 登场演出
    def _start_boss_entrance(self, t: float) -> None:
        """首领登场演出：镜头推进 + 灯笼逐段点亮 + 专属战鼓 intro。

        演出期间玩家输入锁定，首领无敌且不行动；镜头由脚本接管。
        """
        boss = self.level.boss
        if boss is None:
            return
        ent = DATA.boss.get("entrance", {})
        boss.begin_entrance()
        self._cinematic_lock = (float(ent.get("push_s", 0.75))
                                + float(ent.get("hold_s", 1.05)))
        self._say("灯笼魇 · 现阵", 1.8, RED)
        for d in ent.get("drum", []):
            sample = self.bank.samples.get(str(d.get("sample", "咚")))
            if sample is None:
                continue
            try:
                self.audio.schedule(t + float(d.get("t", 0.0)), sample,
                                    float(d.get("gain", 0.9)))
            except Exception:              # pragma: no cover - 音频不可用时静默降级
                pass

    def _update_camera(self, dt: float = 0.0) -> None:
        """镜头：死区跟随；Boss 登场/战斗/处决按档位变焦，演出期间脚本接管焦点。"""
        cam = self.renderer.cam
        # 渲染帧也推进一次分区与节拍：截图/演出等不走 _step 的场合，
        # 镜头边界与平台显隐同样正确（否则截图会拍到「消失的踏板」）。
        self.level.update_zone(self.player.x)
        self.level.update_beat(self.music.beat_pos, self.music.bpm)
        self._sync_camera_zone()
        boss = self.level.boss
        ent = DATA.boss.get("entrance", {})
        z = DATA.camera["zoom"]
        cam.script_x = None
        cam.target_zoom = float(z["normal"])

        if boss is not None and getattr(boss, "entrance_state", "idle") == "running":
            push = float(ent.get("push_s", 0.75))
            hold = float(ent.get("hold_s", 1.05))
            focus = boss.x - float(ent.get("focus_lead", 2.2))
            cam.script_x = focus if float(boss.entrance_t) < push + hold else self.player.x
            cam.target_zoom = float(z["boss_entrance"])
        elif boss is not None and boss.dead:
            # 处决：坠全过程 + 落地后短暂停留推近，再自动回常规焦距
            after = float(z["execution_hold_after_land_s"])
            limit = float(DATA.boss["death_fx"].get("fall_max_s", 2.2)) + after
            if float(getattr(boss, "death_t", 0.0)) <= limit:
                cam.script_x = boss.x
                cam.target_zoom = float(z["boss_execution"])
        elif boss is not None and self.level.boss_engaged:
            cam.target_zoom = float(z["boss_combat"])

        cam.update(self.player, dt, self.level)

    def _sync_camera_zone(self) -> None:
        """过门：相机边界在 zone_blend_s 内插值到新分区，并给一次轻震作为穿过感。"""
        zid = self.level.current_zone_id
        if zid == self._cam_zone_id:
            return
        prev, self._cam_zone_id = self._cam_zone_id, zid
        zone = self.level.current_zone
        if zone is None:
            return
        cam = self.renderer.cam
        cam.set_zone_bounds(zone.cam_x, zone.cam_w)
        if not prev:                      # 开局/切关：只切边界，不播过门反馈
            return
        gate = self.level.gate_between(prev, zid) or self.level.gate_between(zid, prev)
        if gate is not None and gate.kind == "walk":
            cam.shake(float(DATA.camera.get("zone_shake_px", 2.0)),
                      float(DATA.camera.get("zone_shake_s", 0.15)))
        self._say(zone.name or zid, 1.0)

    def _boss_landed(self, t: float) -> None:
        """首领坠地：全画面轻微震动 0.5 秒 + 地面尘土 + 闷响。"""
        fx = DATA.boss.get("death_fx", {})
        self.renderer.cam.shake(float(fx.get("shake_px", 7.0)), float(fx.get("shake_s", 0.5)),
                                float(DATA.camera["shake"]["land_rot_deg"]))
        boss = self.level.boss
        if boss is not None:
            self.renderer.spawn_impact(boss.x, self.level.ground_top_at(boss.x))
        try:
            self.audio.schedule(t, self.bank.samples["咚"], 1.0)
        except Exception:                      # pragma: no cover - 音频不可用时静默降级
            pass
        self._say("灯笼魇 · 倒地", 1.4)

    # ------------------------------------------------------------------ 渲染
    def _render(self, t: float, dt: float = 0.0) -> None:
        s = self.screen
        if self.state == "menu":
            if self.show_level_menu:
                self._render_level_menu(s)
            elif self.show_records_menu:
                self._render_records_menu(s)
            elif self.show_char_menu:
                self._render_char_menu(s)
            elif self.show_loadout_menu:
                self._render_loadout_menu(s)
            elif self.show_help_menu:
                self._render_help_menu(s)
            else:
                self.renderer.draw_menu(s, self.menu_index, list(MENU_ITEMS), self.menu_t)
            return
        self._update_camera(dt)
        self.renderer.cam.tick(dt)
        # 世界层单独渲染到缓冲；震动/旋转只作用于这块缓冲，
        # HUD、菜单与调试面板直接画到屏幕，永不跟随镜头抖动。
        if self._shake_buf is None:
            self._shake_buf = pygame.Surface((SCREEN_W, SCREEN_H))
        world = self._shake_buf
        target = s
        boss = self.level.boss
        ultimate = boss.ultimate_dim if boss is not None and not boss.dead else 0.0
        self.renderer.draw_world(world, self.level, self.player, self.combat,
                                 ultimate_dim=ultimate, debug=self.show_debug, dt=dt)
        # 先贴世界，再画 HUD：两者分离，震动不会波及任何界面元素
        offset = self.renderer.cam.shake_offset()
        s.fill((16, 14, 18))
        if offset is None:
            s.blit(world, (0, 0))
        else:
            dx, dy, rot = offset
            if abs(rot) < 0.01:
                s.blit(world, (int(round(dx)), int(round(dy))))
            else:
                over = float(DATA.camera["shake"]["overscan"])
                ww, hh = int(SCREEN_W * over), int(SCREEN_H * over)
                tilted = pygame.transform.rotate(world, rot)
                tilted = pygame.transform.smoothscale(tilted, (ww, hh))
                s.blit(tilted, ((SCREEN_W - ww) // 2 + int(round(dx)),
                                (SCREEN_H - hh) // 2 + int(round(dy))))
        status, status_color = self._status_line()
        self.renderer.draw_hud(target, self.player, self.energy, self.combat, self.elapsed, self.level,
                               streak=self.judgement.streak, status=status, status_color=status_color,
                               dt=dt)

        if self.state == "dead":
            extra = "本局已记入未通关记录" if self._last_record else ""
            self.renderer.draw_center_text(
                target, "落阵",
                "1.5 秒后自动重开（按 R 立即重开；Esc 返回菜单）" + (" · " + extra if extra else ""),
                RED)
        elif self.state == "cleared":
            st = self.judgement.stats()
            self.renderer.draw_center_text(target, "收阵", "", GOLD)
            rank_txt = ""
            if self._last_record is not None:
                md = run_records.medal(self._last_rank)
                rank_txt = (f"本局 {md}牌第 {self._last_rank} 名" if md
                            else "本局已记入通关记录")
            best = run_records.personal_best(self.record_rows, self._last_record.get("level_id")
                                             if self._last_record else None)
            best_txt = "个人前三快：" + ("  /  ".join(
                f"{run_records.medal(i)} {r['duration_s']:.2f}s" for i, r in enumerate(best, 1))
                if best else "暂无")
            lines = [
                f"用时 {self.elapsed:.1f}s（目标 {self.level.target_time_s:.0f}s）" +
                ("    " + rank_txt if rank_txt else ""),
                best_txt,
                f"合拍率 {st['perfect_rate'] * 100:.0f}% 完美 / {st['good_rate'] * 100:.0f}% 合拍 / {st['off_rate'] * 100:.0f}% 未合拍",
                f"最高合拍连段 {st['best_streak']}   最高槌花 {self.combat.hit_count}   满堂彩 {self.finisher_count} 次",
            ]
            # 携装标记（§4.6）：带装备通关要点出来，否则玩家会拿携装成绩跟净装榜比
            if not self.loadout.is_empty():
                lines.append("本次为携装通关 — 成绩计入「携装」榜，净装榜只收空装备栏")
            if self._last_grant is not None:
                gi = self._last_grant["item"]
                lines.append(f"获得 {gi.name}（{ITEMS.rarity_name(gi.rarity)}）"
                             + ("  新品" if self._last_grant.get("is_new") else "  重复"))
            lines.append("按 R 重开   Esc 返回菜单")
            self.renderer.draw_help(target, lines)
        elif self.paused:
            self.renderer.draw_center_text(target, "暂停", "按 P 继续", GREY)

        if self.show_help:
            self.renderer.draw_help(target, [
                "A/D 移动  空格 跳跃   J 攻击（合拍）   L 抢步   S+J 蹲姿挥槌   F 满堂彩",
                "用耳朵听鼓声：大鼓重拍出槌即为合拍，画面不再提供任何节奏提示",
                "F1 运行诊断面板   F2 手感参数面板   F3 操作说明   P 暂停   R 重开",
                "1/2/3/4 强制板式：慢板 / 中板 / 快板 / 极板   Esc 返回主菜单",
                "F5 手势控制（摄像头）  F4 跟拍引导  F6 手势原点归中",
            ])

        # 跟拍引导：只在手势模式里出现——键盘玩家仍按「音频单通道」的设计走。
        # 手势延迟高、且看不到手，未合拍率长期 70%，这一条是提分最直接的杠杆。
        if (self.pose is not None and self.pose.enabled and self.pose_beat_hint
                and self.state == "playing" and not self.paused):
            self.renderer.draw_beat_hint(target, self.music.beat_pos, self.music.bpm)

        if self.show_feel:
            rows = [(p.label, p.value_str()) for p in self.feel_params]
            self.renderer.draw_feel_panel(target, rows, self.feel_sel)

        if self.show_debug:
            self.renderer.draw_debug_panel(target, self._debug_lines(t))

        if self.pickup_cards:
            self._render_pickup_cards(target)

    # ------------------------------------------------------------------ 行装 / 拾取
    @staticmethod
    def _wrap_text(text: str, font, max_w: int) -> list[str]:
        """按像素宽度折行。中文没有空格，只能逐字累加——够用就不要引第三方库。"""
        lines: list[str] = []
        cur = ""
        for ch in text:
            if ch == "\n":
                lines.append(cur)
                cur = ""
                continue
            if font.size(cur + ch)[0] > max_w and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines

    def _draw_item_icon(self, surf, item, x: int, y: int, size: int) -> None:
        """程序化图标：部位符号 + 稀有度色底。

        素材还没产出（`items.json` 的 icon 全为 null），先给一块有辨识度的色牌，
        比一排空框好读。素材到位后在这里换成贴图即可。
        """
        col = ITEMS.rarity_color(item.rarity)
        box = pygame.Rect(x, y, size, size)
        pygame.draw.rect(surf, (26, 22, 26), box)
        pygame.draw.rect(surf, col, box, 2)
        glyph = {"weapon": "刀", "head": "面", "waist": "腰", "drumstick": "槌"}.get(item.slot, "?")
        # 必须走仓库的中文字体：Font(None, ...) 的默认字体没有汉字字形，会渲染成方块。
        # 图标素材还没人画，程序化版本先顶着；真排到美术档期再说。
        f = _icon_font(max(10, int(size * 0.62)))
        ts = f.render(glyph, True, col)
        surf.blit(ts, (x + (size - ts.get_width()) // 2, y + (size - ts.get_height()) // 2))

    def _render_pickup_cards(self, s) -> None:
        """局内拾取卡片：右下角浮出，末段淡出。"""
        r = self.renderer
        w, h = 306, 66
        for i, c in enumerate(reversed(self.pickup_cards)):
            it = c["item"]
            a = 1.0 if c["t"] > 0.35 else max(0.0, c["t"] / 0.35)
            x = SCREEN_W - w - 26
            y = SCREEN_H - 118 - i * (h + 8)
            col = ITEMS.rarity_color(it.rarity)
            panel = pygame.Surface((w, h), pygame.SRCALPHA)
            pygame.draw.rect(panel, (16, 13, 14, int(228 * a)), panel.get_rect())
            pygame.draw.rect(panel, (*col, int(240 * a)), panel.get_rect(), 2)
            # 左侧稀有度色条，一眼分出素/彩/绝
            pygame.draw.rect(panel, (*col, int(240 * a)), pygame.Rect(0, 0, 5, h))
            s.blit(panel, (x, y))
            self._draw_item_icon(s, it, x + 12, y + 12, 42)
            f1 = r.font_m.render(it.name, True, col)
            f1.set_alpha(int(255 * a))
            s.blit(f1, (x + 64, y + 12))
            tag = f"{ITEMS.rarity_name(it.rarity)} · {ITEMS.slot_name(it.slot)}"
            f2 = r.font_s.render(tag, True, (205, 200, 190))
            f2.set_alpha(int(200 * a))
            s.blit(f2, (x + 64, y + 38))

    def _render_loadout_menu(self, s) -> None:
        """行装页：左四部位 / 中候选 / 右对比面板。"""
        from .hud import DIM
        s.fill((8, 8, 10))
        mask = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        mask.fill((0, 0, 0, 215))
        s.blit(mask, (0, 0))
        r = self.renderer
        cx = SCREEN_W // 2
        title = r.font_l.render("行装", True, GOLD)
        s.blit(title, (cx - title.get_width() // 2, 22))

        slot = ITEMS_SLOTS[self.loadout_slot]
        cands = self._loadout_candidates()
        self.loadout_sel = min(self.loadout_sel, max(0, len(cands) - 1))
        pick = cands[self.loadout_sel] if cands else None
        cur = self.loadout.item_of(slot)

        # ---------------- 左：四个部位
        lx, ly, lw, lh = 44, 84, 286, 540
        pygame.draw.rect(s, (12, 11, 15), pygame.Rect(lx, ly, lw, lh))
        pygame.draw.rect(s, GOLD, pygame.Rect(lx, ly, lw, lh), 2)
        for i, sl in enumerate(ITEMS_SLOTS):
            y = ly + 16 + i * 128
            sel = i == self.loadout_slot
            box = pygame.Rect(lx + 14, y, lw - 28, 112)
            pygame.draw.rect(s, (22, 18, 26), box)
            pygame.draw.rect(s, GOLD if sel else DIM, box, 3 if sel else 1)
            lab = r.font_m.render(ITEMS.slot_name(sl), True, GOLD if sel else GREY)
            s.blit(lab, (box.x + 14, box.y + 10))
            eq = self.loadout.item_of(sl)
            if eq is not None:
                self._draw_item_icon(s, eq, box.x + 14, box.y + 42, 44)
                nm = r.font_s.render(eq.name, True, ITEMS.rarity_color(eq.rarity))
                s.blit(nm, (box.x + 68, box.y + 48))
                sub = r.font_s.render(ITEMS.rarity_name(eq.rarity), True, ITEMS.rarity_color(eq.rarity))
                s.blit(sub, (box.x + 68, box.y + 72))
            else:
                empty = r.font_s.render("空", True, GREY)
                s.blit(empty, (box.x + 14, box.y + 52))

        # ---------------- 中：该部位的候选
        mx, my, mw, mh = 344, 84, 392, 540
        pygame.draw.rect(s, (12, 11, 15), pygame.Rect(mx, my, mw, mh))
        pygame.draw.rect(s, GOLD, pygame.Rect(mx, my, mw, mh), 2)
        cap = r.font_m.render(f"{ITEMS.slot_name(slot)} · 已拥有 {len(cands) - 1} 件", True, GOLD)
        s.blit(cap, (mx + 16, my + 12))
        visible = 8
        start = max(0, min(self.loadout_sel - visible // 2, max(0, len(cands) - visible)))
        for i, it in enumerate(cands[start:start + visible]):
            idx = start + i
            y = my + 48 + i * 59
            box = pygame.Rect(mx + 12, y, mw - 24, 52)
            sel = idx == self.loadout_sel
            pygame.draw.rect(s, (24, 20, 26), box)
            if sel:
                pygame.draw.rect(s, GOLD, box, 2)
            if it is None:
                lab = r.font_m.render("— 卸下 —", True, GREY if not sel else WHITE)
                s.blit(lab, (box.x + 14, box.y + 14))
            else:
                col = ITEMS.rarity_color(it.rarity)
                self._draw_item_icon(s, it, box.x + 8, box.y + 8, 36)
                nm = r.font_m.render(it.name, True, col)
                s.blit(nm, (box.x + 54, box.y + 7))
                tag = f"{ITEMS.rarity_name(it.rarity)} · {ITEMS.slot_name(it.slot)}"
                tg = r.font_s.render(tag, True, GREY)
                s.blit(tg, (box.x + 54, box.y + 30))
                if cur is not None and cur.id == it.id:
                    on = r.font_s.render("已穿", True, GOLD)
                    s.blit(on, (box.right - on.get_width() - 12, box.y + 16))

        # ---------------- 右：对比面板
        # 选中「卸下」时没有候选可比，此时面板改显当前装备详情——
        # 否则整块右栏三分之一的屏幕只有两行灰字，纯浪费。
        rx, ry, rw, rh = 748, 84, 488, 540
        pygame.draw.rect(s, (12, 11, 15), pygame.Rect(rx, ry, rw, rh))
        pygame.draw.rect(s, GOLD, pygame.Rect(rx, ry, rw, rh), 2)
        cur_only = pick is None and cur is not None
        view = pick if pick is not None else cur
        cap2 = r.font_m.render("当前装备（选中候选可对比）" if cur_only else "对比 · 当前 → 候选",
                               True, GOLD)
        s.blit(cap2, (rx + 16, ry + 12))
        if view is None:
            tip = r.font_s.render("该部位尚未装备", True, GREY)
            s.blit(tip, (rx + 16, ry + 60))
            tip2 = r.font_s.render("↓ 选一件穿上", True, GREY)
            s.blit(tip2, (rx + 16, ry + 86))
        else:
            col = ITEMS.rarity_color(view.rarity)
            self._draw_item_icon(s, view, rx + 16, ry + 48, 48)
            nm = r.font_l.render(view.name, True, col)
            s.blit(nm, (rx + 76, ry + 50))
            tag = r.font_s.render(f"{ITEMS.rarity_name(view.rarity)} · {ITEMS.slot_name(view.slot)}",
                                  True, GREY)
            s.blit(tag, (rx + 76, ry + 82))
            y = ry + 118
            for ln in self._wrap_text(view.desc, r.font_s, rw - 40):
                ds = r.font_s.render(ln, True, (170, 165, 158))
                s.blit(ds, (rx + 16, y))
                y += 22
            y += 8
            pygame.draw.line(s, (70, 60, 46), (rx + 16, y), (rx + rw - 16, y), 1)
            y += 12
            # 词条逐条对比：金 = 提升，灰 = 下降（不用红绿，避免和股市语义混淆）
            stats_union: list[str] = []
            for src in (cur, view):
                if src is None:
                    continue
                for st in src.stats:
                    if st not in stats_union:
                        stats_union.append(st)
            if not stats_union:
                none = r.font_s.render("无词条", True, GREY)
                s.blit(none, (rx + 16, y))
                y += 24
            for st in stats_union:
                if cur_only:
                    row = f"{ITEMS.stat_label(st):<6} {ITEMS.format_stat(st, view.value_of(st))}"
                    rl = r.font_s.render(row, True, (200, 200, 205))
                else:
                    cv = cur.value_of(st) if cur is not None else 0.0
                    pv = view.value_of(st)
                    delta = pv - cv
                    color = GOLD if delta > 1e-9 else (GREY if delta < -1e-9 else (200, 200, 205))
                    arrow = "▲" if delta > 1e-9 else ("▼" if delta < -1e-9 else "＝")
                    row = (f"{ITEMS.stat_label(st):<6} "
                           f"{ITEMS.format_stat(st, cv)} → {ITEMS.format_stat(st, pv)}  "
                           f"{arrow}{ITEMS.format_stat(st, abs(delta))}")
                    rl = r.font_s.render(row, True, color)
                s.blit(rl, (rx + 16, y))
                y += 26
            y += 4
            # 特效
            pname = "—"
            if view.perk is not None:
                d = ITEMS.perk_defs.get(view.perk.id, {})
                pname = f"{d.get('name', view.perk.id)}：{d.get('desc', '')}"
            elif not cur_only and cur is not None and cur.perk is not None:
                pname = "（将失去当前特效）"
            pl = r.font_s.render("特效", True, GOLD)
            s.blit(pl, (rx + 16, y))
            y += 24
            for ln in self._wrap_text(pname, r.font_s, rw - 40):
                tx = r.font_s.render(ln, True, (230, 180, 70) if view.perk else (150, 145, 140))
                s.blit(tx, (rx + 16, y))
                y += 22

            # 全身汇总（把候选替换进去后的结果，这才是玩家真正关心的数字）
            if cur_only:
                st2 = self.loadout.stats(1.0)
                head_txt = "当前全身合计（含上限截断）"
            else:
                trial = Loadout(ITEMS, dict(self.loadout.equipped))
                trial.equip(view, slot)
                st2 = trial.stats(1.0)
                head_txt = "换装后全身合计（含上限截断）"
            y = ry + rh - 116
            pygame.draw.line(s, (70, 60, 46), (rx + 16, y - 10), (rx + rw - 16, y - 10), 1)
            hd = r.font_s.render(head_txt, True, GREY)
            s.blit(hd, (rx + 16, y))
            y += 24
            pairs = [("atk_pct", st2.atk_mult - 1.0), ("dr_pct", st2.dr),
                     ("speed_pct", st2.speed_mult - 1.0),
                     ("energy_gain_pct", st2.energy_gain_mult - 1.0),
                     ("graze_gain_pct", st2.graze_gain_mult - 1.0),
                     ("regen_pct", st2.regen_pct)]
            seg = (rw - 32) // 3
            for i, (st, v) in enumerate(pairs):
                px_ = rx + 16 + (i % 3) * seg
                py_ = y + (i // 3) * 22
                caps_hit = st in st2.capped
                txt = f"{ITEMS.stat_label(st)} {ITEMS.format_stat(st, v)}"
                if caps_hit:
                    txt += " 满"
                col2 = GOLD if caps_hit else (200, 200, 205)
                s.blit(r.font_s.render(txt, True, col2), (px_, py_))

        hint = r.font_s.render(
            "←→ 换部位     ↑↓ 选装备     回车 穿上 / 卸下     Esc 返回主菜单", True, GREY)
        s.blit(hint, (cx - hint.get_width() // 2, SCREEN_H - 34))

    def _render_level_menu(self, s) -> None:
        """关卡选择：数据来自 levels.json，新增关卡自动出现在此列表。"""
        from .hud import DIM
        s.fill((8, 8, 10))
        mask = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        mask.fill((0, 0, 0, 215))
        s.blit(mask, (0, 0))
        cx = SCREEN_W // 2
        r = self.renderer
        title = r.font_l.render("选择关卡", True, GOLD)
        s.blit(title, (cx - title.get_width() // 2, int(SCREEN_H * 0.05)))

        px, py, pw, ph = 190, 110, 900, 480
        pygame.draw.rect(s, (12, 11, 15), pygame.Rect(px, py, pw, ph))
        pygame.draw.rect(s, GOLD, pygame.Rect(px, py, pw, ph), 2)
        levels = DATA.levels
        if not levels:
            msg = r.font_m.render("暂无关卡数据", True, GREY)
            s.blit(msg, (cx - msg.get_width() // 2, py + 180))
        for i, spec in enumerate(levels):
            y = py + 50 + i * 88
            sel = i == self.level_menu_index
            box = pygame.Rect(px + 30, y, pw - 60, 74)
            pygame.draw.rect(s, (22, 18, 26), box)
            pygame.draw.rect(s, GOLD if sel else DIM, box, 3 if sel else 1)
            idt = r.font_s.render(spec.get("id", ""), True, GOLD if sel else GREY)
            s.blit(idt, (box.x + 18, box.y + 8))
            nm = r.font_l.render(spec.get("name", ""), True, WHITE if sel else GREY)
            s.blit(nm, (box.x + 18, box.y + 30))
            best = run_records.best_for_level(self.record_rows, str(spec.get("id", "")))
            if best:
                bt = r.font_s.render("最佳 " + run_records.fmt_duration(best["duration_s"]),
                                     True, run_records.BLUE)
            else:
                bt = r.font_s.render("暂无通关记录", True, RED)
            s.blit(bt, (box.right - bt.get_width() - 20, box.y + 26))
            if not spec.get("unlocked", True):
                lk = r.font_s.render("未解锁", True, RED)
                s.blit(lk, (box.right - lk.get_width() - 20, box.y + 8))

        hint = r.font_s.render("↑↓ 选择     回车 开始该关     Esc 返回主菜单", True, GREY)
        s.blit(hint, (cx - hint.get_width() // 2, SCREEN_H - 48))

    def _render_records_menu(self, s) -> None:
        """记录榜：左侧历史记录（通关蓝/未通关红），右侧金银铜排行榜与个人前三。

        分「净装 / 携装」两个 tab：净装是不带任何装备的成绩，才具备横向可比性；
        携装是全量（含净装）。默认停在净装——这条是 §4.6 定死的。
        """
        s.fill((8, 8, 10))
        mask = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        mask.fill((0, 0, 0, 215))
        s.blit(mask, (0, 0))
        cx = SCREEN_W // 2
        r = self.renderer
        title = r.font_l.render("记录榜 · 排行榜", True, GOLD)
        s.blit(title, (cx - title.get_width() // 2, int(SCREEN_H * 0.035)))

        # tab 按钮：净装 / 携装（左边距与下方记录面板对齐）
        tabs = (("solo", "净装"), ("gear", "携装（含净装）"))
        tx = 70
        for key, label in tabs:
            on = self.records_tab == key
            f = r.font_m.render(label, True, GOLD if on else GREY)
            box = pygame.Rect(tx - 10, 62, f.get_width() + 20, 30)
            if on:
                pygame.draw.rect(s, (34, 26, 16), box)
                pygame.draw.rect(s, GOLD, box, 2)
            s.blit(f, (tx, 68))
            tx = box.right + 14
        note = r.font_s.render("←→ 切换   「净装」= 空装备栏，「携装」= 全量", True, GREY)
        s.blit(note, (cx - note.get_width() // 2 + 120, 74))

        # 左：历史游玩记录
        lx, ly, lw, lh = 60, 104, 760, 546
        pygame.draw.rect(s, (12, 11, 15), pygame.Rect(lx, ly, lw, lh))
        pygame.draw.rect(s, GOLD, pygame.Rect(lx, ly, lw, lh), 2)
        cap = r.font_m.render("游玩记录（通关蓝色 / 未通关红色）", True, GOLD)
        s.blit(cap, (lx + 20, ly + 14))
        head = r.font_s.render("日期        开局      结束      耗时      结果", True, GREY)
        s.blit(head, (lx + 20, ly + 48))
        rows = self._records_in_tab()
        visible = 9
        self.records_scroll = min(max(0, len(rows) - visible), self.records_scroll)
        for i, row in enumerate(rows[self.records_scroll:self.records_scroll + visible]):
            y = ly + 78 + i * 48
            color = run_records.BLUE if row.get("cleared") else run_records.RED
            level = str(row.get("level_id", ""))
            rank = None
            cleared_rows = run_records.completed(rows, level)
            for j, c in enumerate(cleared_rows, 1):
                if c.get("start_iso") == row.get("start_iso") and c.get("end_iso") == row.get("end_iso"):
                    rank = j
                    break
            md = run_records.medal(rank)
            txt = (f"{row.get('date', ''):<11} {row.get('start_time', ''):<8} "
                   f"{row.get('end_time', ''):<8} {float(row.get('duration_s', 0)):>6.2f}s  "
                   f"{'通关' if row.get('cleared') else '未通关'}")
            lab = r.font_s.render(txt, True, color)
            s.blit(lab, (lx + 20, y))
            if run_records.is_geared(row):
                gtag = r.font_s.render("携装", True, ORANGE)
                s.blit(gtag, (lx + lw - 104, y))
            if md:
                # 奖牌只在行尾用彩色小签出现一次，正文里不再重复「银牌」两个字
                tag = r.font_s.render(md + "牌", True, run_records.medal_color(rank))
                s.blit(tag, (lx + lw - 56, y))
        if not rows:
            empty = r.font_m.render("暂无记录" + ("，先打一局净装吧" if self.records_tab == "solo"
                                                else "，完成一局后自动写入"), True, GREY)
            s.blit(empty, (lx + 180, ly + 220))
        if len(rows) > visible:
            pg = r.font_s.render(f"↑↓ 滚动  {self.records_scroll + 1}-{min(len(rows), self.records_scroll + visible)} / {len(rows)}",
                                 True, GREY)
            s.blit(pg, (lx + 20, ly + lh - 34))

        # 右：本关排行榜 + 个人前三快
        rx, ry, rw, rh = 845, 104, 375, 546
        pygame.draw.rect(s, (12, 11, 15), pygame.Rect(rx, ry, rw, rh))
        pygame.draw.rect(s, GOLD, pygame.Rect(rx, ry, rw, rh), 2)
        level_id = str(self.level_spec.get("id", "M0-1"))
        tab_name = "净装榜" if self.records_tab == "solo" else "携装榜"
        cap2 = r.font_m.render(f"{tab_name} · {level_id}", True, GOLD)
        s.blit(cap2, (rx + 18, ry + 14))
        top = run_records.completed(rows, level_id, self.records_tab)[:3]
        if top:
            for i, row in enumerate(top):
                y = ry + 58 + i * 46
                md = run_records.medal(i + 1)
                lab = r.font_m.render(f"{md}牌  {float(row['duration_s']):.2f}s", True,
                                      run_records.medal_color(i + 1))
                s.blit(lab, (rx + 30, y))
                sub = r.font_s.render(f"{row.get('date', '')} {row.get('start_time', '')}", True, GREY)
                s.blit(sub, (rx + 190, y + 6))
        else:
            none = r.font_s.render("暂无通关成绩", True, GREY)
            s.blit(none, (rx + 30, ry + 70))
        sep_y = ry + 238
        pygame.draw.line(s, (70, 60, 46), (rx + 18, sep_y), (rx + rw - 18, sep_y), 2)
        cap3 = r.font_m.render("个人最快 / 第二 / 第三", True, GOLD)
        s.blit(cap3, (rx + 18, sep_y + 14))
        best = run_records.personal_best(rows, level_id, tab=self.records_tab)
        if best:
            for i, row in enumerate(best):
                y = sep_y + 56 + i * 46
                lab = r.font_m.render(f"{run_records.medal(i + 1)}牌  {float(row['duration_s']):.2f}s",
                                      True, run_records.medal_color(i + 1))
                s.blit(lab, (rx + 30, y))
        else:
            none = r.font_s.render("暂无个人通关记录", True, GREY)
            s.blit(none, (rx + 30, sep_y + 60))
        # 携装榜额外提示：这里比的是「谁堆得更好」，不是纯手法
        foot = ("携装榜含装备词条收益，不能与净装榜横向对比" if self.records_tab == "gear"
                else "净装榜锁死空装备栏——这一栏才比的是手法")
        ft = r.font_s.render(foot, True, GREY)
        s.blit(ft, (rx + 18, ry + rh - 30))

        hint = r.font_s.render("↑↓ 滚动记录   ←→ 切净装/携装   回车 / Esc 返回主菜单   关闭窗口才退出游戏",
                               True, GREY)
        s.blit(hint, (cx - hint.get_width() // 2, SCREEN_H - 26))

    def _render_char_menu(self, s) -> None:
        """渲染「选择角色」子界面：横向卡片式选角。"""
        from .hud import GOLD, WHITE, GREY, RED, DIM
        # 先清屏（避免与前一帧画面叠加）
        s.fill((8, 8, 10))
        # 半透明遮罩
        mask = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        mask.fill((0, 0, 0, 215))
        s.blit(mask, (0, 0))

        cx = SCREEN_W // 2
        r = self.renderer
        title = r.font_l.render("选择角色", True, GOLD)
        s.blit(title, (cx - title.get_width() // 2, int(SCREEN_H * 0.06)))

        ch = CHARACTERS[self.char_index]
        locked = ch["locked"]

        # 左右箭头（多角色时显示）
        n = len(CHARACTERS)
        if n > 1:
            la = r.font_xl.render("<", True, GOLD if self.char_index > 0 else DIM)
            s.blit(la, (cx - 380, int(SCREEN_H * 0.46)))
            ra = r.font_xl.render(">", True, GOLD if self.char_index < n - 1 else DIM)
            s.blit(ra, (cx + 340, int(SCREEN_H * 0.46)))

        # 立绘卡片（中间）
        card_w, card_h = 320, 400
        card_x, card_y = cx - card_w // 2, int(SCREEN_H * 0.18)
        pygame.draw.rect(s, (16, 14, 18), pygame.Rect(card_x, card_y, card_w, card_h))
        border = GOLD if ch["id"] == self.selected_char_id else DIM
        pygame.draw.rect(s, border, pygame.Rect(card_x, card_y, card_w, card_h), 3)

        # 立绘：用角色素材，居中放大
        portrait = self.renderer.assets.player(ch["portrait"], 0)
        if portrait is not None:
            ph = 320
            pw = int(portrait.get_width() * ph / max(1, portrait.get_height()))
            portrait = self.renderer.assets.scaled(portrait, pw, ph)
            if locked:
                portrait = self.renderer.assets.tinted(portrait, (20, 20, 20))
            s.blit(portrait, (cx - pw // 2, card_y + card_h - ph - 14))

        # 选中标记
        if ch["id"] == self.selected_char_id and not locked:
            sel = r.font_s.render("● 已选择", True, GOLD)
            s.blit(sel, (cx - sel.get_width() // 2, card_y - 30))

        # 名称 / 称号 / 描述（卡片下方，紧凑排列）
        name_col = WHITE if not locked else GREY
        info_y = card_y + card_h + 22
        nm = r.font_l.render(ch["name"], True, name_col)
        s.blit(nm, (cx - nm.get_width() // 2, info_y))
        tt = r.font_s.render(ch["title"], True, GOLD)
        s.blit(tt, (cx - tt.get_width() // 2, info_y + 40))
        desc = r.font_m.render(ch["desc"] if not locked else "（未解锁）", True, GREY)
        s.blit(desc, (cx - desc.get_width() // 2, info_y + 70))

        # 底部提示
        if n > 1:
            hint = r.font_s.render("< > 切换     回车 确认     Esc 返回", True, GREY)
        else:
            hint = r.font_s.render("回车 确认     Esc 返回（当前仅一名角色，后续将陆续登场）", True, GREY)
        s.blit(hint, (cx - hint.get_width() // 2, SCREEN_H - 44))

    def _render_help_menu(self, s) -> None:
        """渲染「操作说明」子界面：覆盖在主菜单之上，键帽示意图 + 文字说明。"""
        from .hud import GOLD, WHITE, GREY
        # 先清屏
        s.fill((8, 8, 10))
        # 半透明遮罩
        mask = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        mask.fill((0, 0, 0, 215))
        s.blit(mask, (0, 0))

        cx = SCREEN_W // 2
        r = self.renderer
        title = r.font_l.render("操作说明", True, GOLD)
        s.blit(title, (cx - title.get_width() // 2, int(SCREEN_H * 0.05)))
        slogan = r.font_s.render("鼓声就是唯一的节拍器：听大鼓重拍出槌，画面不再显示判定圈或拍点", True, GOLD)
        s.blit(slogan, (cx - slogan.get_width() // 2, int(SCREEN_H * 0.05) + 40))

        # 面板背景（半透明深色卡片）
        panel = pygame.Surface((960, 500), pygame.SRCALPHA)
        panel.fill((10, 10, 14, 200))
        px, py = cx - 480, int(SCREEN_H * 0.15)
        s.blit(panel, (px, py))
        pygame.draw.rect(s, GOLD, pygame.Rect(px, py, 960, 500), 2)

        # 两列布局：左列「移动+战斗」，右列「快捷键」
        col_l = px + 30
        col_r = px + 500

        def key_line(keys: list[str], desc: str, x: int, y: int) -> None:
            r.draw_key_row(s, keys, x, y, gap=8)
            t = r.font_m.render(desc, True, WHITE)
            s.blit(t, (x + 240, y + 8))

        def section(label: str, x: int, y: int) -> None:
            t = r.font_m.render(label, True, GOLD)
            s.blit(t, (x, y))

        # 左列
        y = py + 24
        section("【移动与动作】", col_l, y)
        y += 38
        key_line(["A", "D"], "左右移动", col_l, y)
        y += 48
        key_line(["空格"], "跳跃", col_l, y)
        y += 48
        key_line(["L"], "抢步（冲刺）", col_l, y)
        y += 48
        key_line(["S", "+", "J"], "蹲姿挥槌（击飞小怪）", col_l, y)
        y += 54
        section("【战斗与合拍】", col_l, y)
        y += 38
        key_line(["J"], "攻击（合拍）", col_l, y)
        y += 48
        key_line(["F"], "满堂彩", col_l, y)

        # 右列
        y = py + 24
        section("【快捷键】", col_r, y)
        y += 38
        key_line(["P"], "暂停", col_r, y)
        y += 48
        key_line(["R"], "重开", col_r, y)
        y += 48
        key_line(["1", "2", "3", "4"], "切换板式", col_r, y)
        y += 54
        section("【调试】", col_r, y)
        y += 38
        key_line(["F1"], "运行诊断", col_r, y)
        y += 48
        key_line(["F2"], "手感参数", col_r, y)

        # 底部返回提示（面板外）
        t2 = r.font_s.render("按 Esc 或 回车 返回", True, GREY)
        s.blit(t2, (cx - t2.get_width() // 2, SCREEN_H - 40))

    def _debug_lines(self, t: float) -> list[str]:
        st = self.judgement.stats()
        last = self.judgement.last
        anchor = "按键帧" if DATA.judgement["anchor"] == "keydown" else "命中生效帧"
        lines = [
            f"音频时钟 {t:8.3f}s   设备输出延迟 {self.audio.output_latency * 1000:.0f}ms",
            f"FPS {self.fps:5.0f}   输入轮询 {self.poll_hz:5.0f}Hz   帧率无关判定: 是",
            f"判定样本 {st['total']}   实时拍点不在界面显示",
        ]
        if last is not None:
            lines.append(f"上次判定 {last.grade:7s} Δt {last.dt_ms:+7.1f}ms   连段 {st['streak']}")
        lines.append(f"完美 {st['perfect_rate'] * 100:4.0f}%  合拍 {st['good_rate'] * 100:4.0f}%  未合拍 {st['off_rate'] * 100:4.0f}%  (样本 {st['total']})")
        lines.append(f"Δt 均值 {st['mean_dt_ms']:+6.1f}ms   标准差 {st['std_dt_ms']:5.1f}ms   （OQ-1：均值应接近 0）")
        lines.append(f"判定锚点 {anchor}   用户偏移 {DATA.judgement['user_offset_ms']:+.0f}ms   完美/合拍窗口 {DATA.judgement['perfect_ms']:.0f}/{DATA.judgement['good_ms']:.0f}ms")
        lines.append(f"移速 {self.player.speed:4.1f}   鼓劲 {self.energy.value:5.1f}/100   槌花 {self.combat.hit_count}   满堂彩 {self.finisher_count}")
        lines.append(f"赛段进度 x={self.player.x:5.1f}/{self.level.goal_x:.0f}   敌人 {self.level.killed_enemies}/{self.level.total_enemies}")
        if self.pose is not None and self.pose.enabled:
            snap = self.pose.snapshot()
            d = snap["debug"]
            thr = float(self.pose.p.get("crouch_down_px", 40.0))
            lines.append(
                f"手势 手 {d['hands']} 拳 {d['fists']}  "
                f"L dx{d['dx']['left']:+5.0f} dy{d['dy']['left']:+5.0f}  "
                f"R dx{d['dx']['right']:+5.0f} dy{d['dy']['right']:+5.0f}  "
                f"({snap['fps']:.0f}fps {snap['latency_ms']:.0f}ms)")
            lines.append(
                f"手势下压 {d.get('press', 0.0):+5.1f}/{thr:.0f}"
                f"  {'已蹲' if d.get('crouch') else '未蹲'}"
                f"   手速 L{d.get('speed', {}).get('left', 0.0):.0f}"
                f" R{d.get('speed', {}).get('right', 0.0):.0f} px/s")
            acts = " ".join(self.pose.recent[-5:]) or "—"
            lines.append(f"手势动作 {acts}   轨迹 logs/   F6 原点归中")
        return lines

    # ------------------------------------------------------------------ 导出
    def _export_log(self) -> None:
        st = self.judgement.stats()
        try:
            with open(self.log_path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["audio_time_s", "dt_ms", "grade"])
                for row in self.judgement.history:
                    w.writerow([f"{row[0]:.4f}", f"{row[1]:.2f}", row[2]])
            with open(os.path.join(app_dir(), "playtest_summary.csv"), "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["metric", "value"])
                for k, v in st.items():
                    w.writerow([k, f"{v:.4f}" if isinstance(v, float) else v])
                w.writerow(["elapsed_s", f"{self.elapsed:.2f}"])
                w.writerow(["finisher_count", self.finisher_count])
                w.writerow(["runs", self.runs])
                w.writerow(["audio_engine", type(self.audio).__name__])
                w.writerow(["audio_started", int(self.audio.started)])
                w.writerow(["audio_available", int(self.audio.available)])
                w.writerow(["output_latency_ms", f"{self.audio.output_latency * 1000:.1f}"])
                w.writerow(["poll_hz", f"{self.poll_hz:.1f}"])
            print(f"[playtest] 判定日志已导出：{self.log_path}")
            print(f"[playtest] 音频引擎 {type(self.audio).__name__}  输出延迟 {self.audio.output_latency * 1000:.0f}ms  "
                  f"输入轮询 {self.poll_hz:.0f}Hz")
            print(f"[playtest] 样本 {st['total']}  perfect {st['perfect_rate'] * 100:.0f}%  "
                  f"good {st['good_rate'] * 100:.0f}%  off {st['off_rate'] * 100:.0f}%  "
                  f"Δt均值 {st['mean_dt_ms']:+.1f}ms  标准差 {st['std_dt_ms']:.1f}ms")
        except Exception as exc:  # pragma: no cover
            print(f"[warn] 导出失败：{exc}")


def main() -> int:
    g = Game()
    # 手势模式：命令行 --pose 或环境变量 DRUMBEAT_POSE=1 直接起，省一步按键
    if "--pose" in sys.argv or os.environ.get("DRUMBEAT_POSE", "") not in ("", "0"):
        g.enable_pose(True)
    g.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())