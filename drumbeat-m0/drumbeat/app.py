"""主循环与运行时装配。"""
from __future__ import annotations

import csv
import ctypes
import os
import sys
import time

import pygame

from .audio import AudioEngine, NullAudioEngine
from .combat import PlayerCombat
from .config import DATA, FIXED_DT, SCREEN_H, SCREEN_W, app_dir
from .energy import DrumEnergy
from .hud import GOLD, GREY, ORANGE, RED, WHITE, Renderer
from .inputs import InputManager
from .judgement import Judgement
from .level import Level
from .motion import PlayerBody, Rect
from .synth import Bank
from .tempo import MusicDirector


MENU_ITEMS = ("开始游戏", "选择角色", "操作说明", "退出游戏")

# 角色列表：后续新增角色只需在此追加一项。
# 字段：id(唯一) / name(名称) / title(称号) / portrait(立绘素材键，取 characters/player 下某帧)
#       desc(描述) / locked(是否未解锁)
CHARACTERS = [
    {
        "id": "yingge_shaonian",
        "name": "英歌少年",
        "title": "踏鼓 · 初阵",
        "portrait": "run",         # 立绘：取该状态素材第 0 帧（跑动首帧站立姿）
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
    def __init__(self) -> None:
        pygame.init()
        pygame.display.set_caption("踏鼓 · Project Drumbeat — M0 原型")
        self.screen = pygame.display.set_mode((SCREEN_W, SCREEN_H))
        self._disable_ime()
        self.clock = pygame.time.Clock()

        self.bank = Bank()
        self.audio = AudioEngine()
        if not self.audio.start():
            print("[warn] 音频设备不可用，降级为 NullAudioEngine（判定仍可跑通，但无声音）")
            self.audio.stop()
            self.audio = NullAudioEngine()
            self.audio.start()

        self.renderer = Renderer()
        self.inputs = InputManager()
        self.level = Level()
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
        self.char_index = 0
        self.selected_char_id = CHARACTERS[0]["id"]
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

        self._apply_character()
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

    def _apply_character(self) -> None:
        """把当前选中角色的被动注入玩家；切换角色后立即生效。"""
        ch = next((c for c in CHARACTERS if c["id"] == self.selected_char_id), None)
        passive = ch.get("passive", {}) if ch else {}
        self.player.set_character(self.selected_char_id,
                                  float(passive.get("regen_pct_per_s", 0.0)))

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

    # ------------------------------------------------------------------ 重置
    def restart(self, full: bool = False) -> None:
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
            self.runs += 1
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
        """菜单态的输入处理：上下移动选择、回车确认、Esc 退出。"""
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
            self.show_help = False
            self.show_help_menu = False
            self.show_char_menu = False
            self.restart(full=True)
        elif item == "选择角色":
            self.show_char_menu = True
        elif item == "操作说明":
            self.show_help_menu = True
        elif item == "退出游戏":
            self._quit_requested = True

    def _handle_help_menu(self) -> None:
        """操作说明子界面的输入：Esc 或 回车 返回主菜单。"""
        if self._key_edge(pygame.K_ESCAPE) or self._key_edge(pygame.K_RETURN):
            self.show_help_menu = False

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
                if self.show_char_menu:
                    self._handle_char_menu()
                elif self.show_help_menu:
                    self._handle_help_menu()
                else:
                    self._handle_menu()
                if self._quit_requested:
                    running = False
                    break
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
            self._render(t, real_dt)
            pygame.display.flip()

            frame_i += 1
            if smoke_frames and frame_i >= smoke_frames:
                running = False

        self._export_log()
        self.audio.stop()
        pygame.quit()

    # ------------------------------------------------------------------ 输入
    def _global_keys(self, frame) -> bool:
        keys = pygame.key.get_pressed()
        if keys[pygame.K_ESCAPE]:
            # 菜单态 Esc 直接退出；游戏中 Esc 返回主菜单
            if self.state == "menu":
                return True
            if self._key_edge(pygame.K_ESCAPE):
                self.state = "menu"
                self.menu_t = 0.0
                self.paused = False
            return False
        for e in pygame.event.get(pygame.KEYDOWN):
            pass
        if frame.just_pressed("finisher") and keys[pygame.K_f]:
            pass
        # 面板与调试按键走轮询，避免事件队列被消费两次
        if self._key_edge(pygame.K_F1):
            self.show_debug = not self.show_debug
        if self._key_edge(pygame.K_F2):
            self.show_feel = not self.show_feel
        if self._key_edge(pygame.K_F3):
            self.show_help = not self.show_help
        if self._key_edge(pygame.K_p):
            self.paused = not self.paused
        if self._key_edge(pygame.K_r):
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
            p.request_dash()

        # 攻击 / 对击 / 蹲姿挥槌（S+J）/ 劈山（空中 S+J）
        atk_t = frame.first_press_time("attack")
        if atk_t is not None:
            ev = self.combat.press_attack(atk_t, p, bool(frame.held.get("down")), self.level)
            self._consume_events(ev)

        if frame.just_pressed("finisher"):
            ev = self.combat.release_finisher(p, self.level)
            if ev.get("finisher"):
                self.finisher_count += 1
                self._consume_events(ev)

    def _say(self, text: str, seconds: float, color=GOLD) -> None:
        """设置下沿状态条的瞬态消息；同帧后来者覆盖前者。"""
        self.message = text
        self.message_t = max(0.0, float(seconds))
        self.message_color = color

    def _consume_events(self, ev: dict) -> None:
        if not ev:
            return
        if ev.get("judge") is not None:
            # 合拍结果只走音频反馈，不再弹出等级文字或闪烁判定圈
            self.audio.schedule(self.audio.audio_time(), self.bank.feedback[ev["judge"].grade], 0.9)
        if ev.get("parry"):
            self._say("合拍弹反！" if ev.get("parry_perfect") else "对击！", 0.9)
            self.audio.schedule(self.audio.audio_time(), self.bank.feedback["parry"], 0.9)
        if ev.get("parry_fail"):
            self._say("对击过早", 0.7, ORANGE)
            self.audio.schedule(self.audio.audio_time(), self.bank.feedback["off"], 0.7)
        if ev.get("reflect"):
            grade = ev["judge"].grade
            self._say({"perfect": "完美反弹！", "good": "火球反弹！", "off": "勉强拨开"}[grade], 0.9)
        if ev.get("sfx") == "hit" and not ev.get("parry"):
            self.audio.schedule(self.audio.audio_time(), self.bank.feedback["hit"], 0.8)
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
        held = self.inputs.frame.held
        dir_x = (1.0 if held.get("right") else 0.0) - (1.0 if held.get("left") else 0.0)
        jump = bool(held.get("jump"))
        if self._cinematic_lock > 0.0:
            # 演出期间玩家定住：镜头在首领身上，不接受移动输入
            self._cinematic_lock = max(0.0, self._cinematic_lock - dt)
            dir_x = 0.0
            jump = False
        p.step(dt, dir_x, jump, bool(held.get("down")), self.combat.busy)

        ev = self.combat.update(dt, p, self.level, t)
        if ev.get("judge") is not None:
            self.audio.schedule(t, self.bank.feedback[ev["judge"].grade], 0.9)
        if ev.get("hits"):
            self.audio.schedule(t, self.bank.feedback["hit"], 0.8)
        if ev.get("hitstop_ms"):
            self.hitstop_t = max(self.hitstop_t, float(ev["hitstop_ms"]) / 1000.0)

        for e in self.level.enemies:
            e_ev = e.update(dt, p, t)
            if e_ev.get("hit_player"):
                self._hurt_player(e_ev["hit_player"], t, "受击")
            if e_ev.get("enemy_landed"):
                self._enemy_landed(e_ev["enemy_landed"], t)

        # 陷阱
        box = p.aabb()
        for hz in self.level.hazard_rects:
            if box.overlaps(hz):
                self._hurt_player(15.0, t, "尖刺")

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
                self._hurt_player(f_ev["hit_player"], t, "焰弹")
            if f_ev.get("graze"):
                self.energy.add_graze()
                self._say("擦弹 +5", 0.5)
            if f_ev.get("hit_boss") and boss is not None and not boss.dead:
                dmg_ev = boss.take_damage(f_ev["hit_boss"], grade="perfect", source="reflect")
                self._consume_boss_events(dmg_ev, t)
                stun_s = float(f_ev.get("hit_boss_stun_s", 0.0))
                if stun_s > 0.0:
                    boss.stun(stun_s)
                self.audio.schedule(t, self.bank.feedback["hit"], 0.9)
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
            self.state = "dead"
            self.death_t = 0.0
        elif (self.level.boss_engaged and boss is not None and boss.landed
              and p.x >= self.level.goal_x):
            # 两段式通关：Boss 已坠地熄灭，且玩家走到旗杆位置才胜利；
            # Boss 未击败时到达旗杆无任何效果
            self.state = "cleared"

    # ------------------------------------------------------------------ 受击 / Boss 反馈
    def _hurt_player(self, amount: float, t: float, label: str) -> None:
        """统一受击入口：扣血、击退、闪白、hitstop、受击加鼓劲。"""
        p = self.player
        if not p.take_damage(float(amount)):
            return                      # 无敌 / 死亡：不扣血、不加鼓劲
        cfg = DATA.boss["combat"]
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
            self._say("护盾击破！灯笼魇眩晕 10 秒", 2.0, WHITE)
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

    def _update_camera(self) -> None:
        """镜头：默认跟随玩家；首领登场演出期间改由脚本接管。"""
        cam = self.renderer.cam
        boss = self.level.boss
        ent = DATA.boss.get("entrance", {})
        if boss is not None and getattr(boss, "entrance_state", "idle") == "running":
            push = float(ent.get("push_s", 0.75))
            hold = float(ent.get("hold_s", 1.05))
            focus = boss.x - float(ent.get("focus_lead", 2.2))
            cam.script_x = focus if float(boss.entrance_t) < push + hold else self.player.x
        else:
            cam.script_x = None
        cam.update(self.player, float(DATA.assist["camera_lookahead_ratio"]))

    def _boss_landed(self, t: float) -> None:
        """首领坠地：全画面轻微震动 0.5 秒 + 地面尘土 + 闷响。"""
        fx = DATA.boss.get("death_fx", {})
        self.renderer.cam.shake(float(fx.get("shake_px", 7.0)), float(fx.get("shake_s", 0.5)))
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
            if self.show_char_menu:
                self._render_char_menu(s)
            elif self.show_help_menu:
                self._render_help_menu(s)
            else:
                self.renderer.draw_menu(s, self.menu_index, list(MENU_ITEMS), self.menu_t)
            return
        self._update_camera()
        self.renderer.cam.tick(dt)
        # 全画面震动：整帧先画进缓冲，再按偏移贴到屏幕（HUD 一起抖）
        offset = self.renderer.cam.shake_offset()
        target = s
        if offset is not None:
            if self._shake_buf is None:
                self._shake_buf = pygame.Surface((SCREEN_W, SCREEN_H))
            target = self._shake_buf
        boss = self.level.boss
        ultimate = boss.ultimate_dim if boss is not None and not boss.dead else 0.0
        self.renderer.draw_world(target, self.level, self.player, self.combat,
                                 ultimate_dim=ultimate, debug=self.show_debug, dt=dt)
        status, status_color = self._status_line()
        self.renderer.draw_hud(target, self.player, self.energy, self.combat, self.elapsed, self.level,
                               streak=self.judgement.streak, status=status, status_color=status_color,
                               dt=dt)

        if self.state == "dead":
            self.renderer.draw_center_text(target, "落阵", "1.5 秒后自动重开（按 R 立即重开）", RED)
        elif self.state == "cleared":
            st = self.judgement.stats()
            self.renderer.draw_center_text(target, "收阵", "", GOLD)
            lines = [
                f"用时 {self.elapsed:.1f}s（目标 {self.level.target_time_s:.0f}s）",
                f"合拍率 {st['perfect_rate'] * 100:.0f}% 完美 / {st['good_rate'] * 100:.0f}% 合拍 / {st['off_rate'] * 100:.0f}% 未合拍",
                f"最高合拍连段 {st['best_streak']}   最高槌花 {self.combat.hit_count}   满堂彩 {self.finisher_count} 次",
                "按 R 重开",
            ]
            self.renderer.draw_help(target, lines)
        elif self.paused:
            self.renderer.draw_center_text(target, "暂停", "按 P 继续", GREY)

        if self.show_help:
            self.renderer.draw_help(target, [
                "A/D 移动  空格 跳跃   J 攻击（合拍）   L 抢步   S+J 矮子步   F 满堂彩",
                "用耳朵听鼓声：大鼓重拍出槌即为合拍，画面不再提供任何节奏提示",
                "F1 运行诊断面板   F2 手感参数面板   F3 操作说明   P 暂停   R 重开",
                "1/2/3/4 强制板式：慢板 / 中板 / 快板 / 极板   Esc 返回主菜单",
            ])

        if self.show_feel:
            rows = [(p.label, p.value_str()) for p in self.feel_params]
            self.renderer.draw_feel_panel(target, rows, self.feel_sel)

        if self.show_debug:
            self.renderer.draw_debug_panel(target, self._debug_lines(t))

        if offset is not None:
            s.fill((16, 14, 18))
            s.blit(target, offset)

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
        key_line(["S", "+", "J"], "矮子步", col_l, y)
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
    Game().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())