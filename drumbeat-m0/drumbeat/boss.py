"""第一关最终首领：灯笼魇。

职责：三阶段状态机（悬浮 / 飞行 / 爪击 / 吐弹 / 受击 / 眩晕 / 战败）、
破灯伤害倍率、火球生成、大招暗化驱动。

接口与 Enemy 对齐（aabb / take_damage / stun / state / t / startup_s / dead），
因此 PlayerCombat 的连段与对击可直接复用，无需为 Boss 另开一套结算。

判定数学不在本模块：对击时间窗仍由 combat.py 读取 parry_window_ms，
合拍等级由 judgement.py 给出，本模块只消费结果。
"""
from __future__ import annotations

import math

from .boss_art import effective_rotation, sit_offset_units
from .config import DATA
from .motion import Rect

# 状态 → 素材动画名。hud.py 直接读取 boss.anim_name。
_ANIM_OF = {
    "idle": "idle", "fly": "fly",
    "claw_startup": "claw", "claw_active": "claw", "claw_recovery": "claw",
    "cast_startup": "cast", "cast_active": "cast", "cast_recovery": "cast",
    "hurt": "hurt", "stun": "stun", "death": "death",
}
# 可被对击的招式及其命中帧（1-based，来自 animations.json）
_ATTACK_FRAMES = {"claw": 4, "cast": 4}


class Boss:
    is_boss_target = True   # combat.py 据此选择阶段化的虚弱时长

    def __init__(self, spec: dict | None = None,
                 world_left: float | None = None,
                 world_right: float | None = None) -> None:
        cfg = DATA.boss
        self.name = cfg["name"]
        self.max_hp = float(cfg["hp"])
        self.hp = self.max_hp
        # 护盾：最大生命的 1/20，先于生命消耗；破盾眩晕结束后恢复满盾并齐射
        sh = cfg["shield"]
        self.max_shield = self.max_hp * float(sh["ratio_of_hp"])
        self.shield = self.max_shield
        self.shield_broken = False
        self.shield_break_count = 0         # 累计破盾次数，决定恢复后齐射数量（1/2/3）
        self._hunter_count = 1
        self._hunter_pending = False        # 眩晕结束后是否触发巨型火球追猎
        self._hunter_cast = False           # 当前 cast 是否为追猎大火球
        self.dead = False
        self.death_t = 0.0
        self.death_anim_s = sum(cfg["animations"]["death"]["durations_ms"]) / 1000.0
        self.landed = False                 # 死亡坠地完成（熄灯定格在地面）
        self.ground_top_fn = None           # Level 注入：查询 x 处地面顶面

        # ---- 登场演出：镜头推进 + 灯笼逐段点亮 + 战鼓 intro ----
        # idle：尚未开始（直接进入战斗）；running：演出中（无敌、不行动）；done：演出结束
        self.entrance_state = "idle"
        self.entrance_t = 0.0
        self.entrance_y0 = float(cfg["phases"][0]["hover_y"])
        self.entrance_base_y = self.entrance_y0

        # ---- 坠地表现：缓慢倾斜 + 拖尾 + 落地冲击 ----
        fx = cfg.get("death_fx", {})
        # 本地旋转角（素材坐标系）。pygame 约定正角为逆时针，这里取负号＝顺时针倾倒。
        self.death_rot_local = -abs(float(fx.get("rotate_deg", 30.0)))
        self.death_rot_deg = 0.0            # 当前旋转角（素材本地坐标系）
        self.death_rot_screen = 0.0         # 计入朝向镜像后实际施加到图像上的角度
        self.death_fall_t = 0.0             # 坠地阶段计时
        self.death_fall_dur = 0.0           # 下坠段时长（不含抬升段）
        self.death_lift_dur = 0.0           # 抬升段时长
        self.death_lift = 0.0               # 抬升高度（世界单位）
        self.death_top_y = 0.0              # 抬升到顶后的锚点高度
        self.death_drop = 0.0               # 需要下坠的距离（含抬升段）
        self.death_start_y = 0.0            # 死亡瞬间的高度
        self.death_floor_y = 0.0            # 落地时锚点的高度
        self.death_trail: list[dict] = []   # 拖尾残影：{"x","y","rot","age"}
        self.death_sparks: list[dict] = []  # 拖尾火星：坠落时甩出的余烬
        self._trail_acc = 0.0

        arena = cfg["arena"]
        self.x = float((spec or {}).get("x", arena["boss_x"]))
        self.y = float(cfg["phases"][0]["hover_y"])
        # 追击边界：默认竞技场（兼容旧调用）；Level 注入后为全地图
        self.world_left = float(arena["left"]) if world_left is None else float(world_left)
        self.world_right = float(arena["right"]) if world_right is None else float(world_right)
        self.facing = -1                      # Boss 在右侧，面朝左侧玩家
        self.w, self.h = 2.6, 2.4             # 灯笼主体碰撞尺寸（不含翅膀/流苏）

        self.state = "idle"
        self.t = 0.0                          # 当前状态已过秒数
        self.startup_s = 0.0                  # 当前招式到命中帧的秒数（供对击）
        self.stun_t = 0.0
        self.hit_flash_t = 0.0
        self.white_flash_t = 0.0              # 命中瞬间纯白闪
        self.anim_t = 0.0
        self.frame = 0
        self.pattern_i = 0
        self._pending: str | None = None      # 破灯受击后恢复的状态
        self._acted: bool = False             # 当前招式是否已触发命中/生成
        self.phase_index = 0
        self.ultimate_dim = 0.0               # 大招暗化强度 0..1，由 app 传给渲染层
        self._dim_target = 0.0
        self.last_attack_time = -99.0
        self.aggro = False                  # 玩家进入视野后持续追击（全地图）
        self.sight = float(cfg["ai"]["sight_units"])
        self.chase_stop = float(cfg["ai"]["chase_stop_units"])
        self.disengage = float(cfg["ai"].get("disengage_units", 45.0))
        self.disengage_time = float(cfg["ai"].get("disengage_time_s", 2.0))
        self._disengage_t = 0.0             # 连续脱离计时（超过时限才脱战）
        self._lock_x: float | None = None   # cast 起手锁定的玩家坐标
        self._lock_y: float | None = None

        self._validate()

    # ------------------------------------------------------------------ 配置校验
    def _validate(self) -> None:
        cfg = DATA.boss
        if not cfg.get("phases"):
            raise ValueError("[Boss] boss_lantern.json 缺少 phases 配置")
        for i, ph in enumerate(cfg["phases"]):
            for key in ("id", "name", "pattern", "layer"):
                if key not in ph:
                    raise ValueError(f"[Boss] phases[{i}] 缺少字段 {key}")
            for act in ph["pattern"]:
                if act not in ("idle", "fly", "claw", "cast"):
                    raise ValueError(f"[Boss] phases[{i}].pattern 含未知动作 {act!r}")
        for name, meta in cfg["animations"].items():
            if len(meta.get("durations_ms", [])) != int(meta.get("frames", 0)):
                raise ValueError(f"[Boss] 动画 {name} 的帧数与时长数组不一致")
        ids = [ph["id"] for ph in cfg["phases"]]
        if len(set(ids)) != len(ids):
            raise ValueError("[Boss] phases 的 id 必须唯一")

    # ------------------------------------------------------------------ 登场演出
    def begin_entrance(self) -> None:
        """开始登场演出。

        演出期间首领悬在更高处缓缓落定、无敌且不行动，灯笼由下至上逐段点亮；
        演出结束后首领落到标准悬浮高度并立即开战。
        """
        if self.entrance_state != "idle":
            return
        ent = self.cfg.get("entrance", {})
        self.entrance_state = "running"
        self.entrance_t = 0.0
        self.entrance_base_y = self.y                    # 演出结束时的定格高度
        self.entrance_y0 = self.y + float(ent.get("drop_units", 0.55))
        self.y = self.entrance_y0
        self.aggro = False
        self._disengage_t = 0.0

    @property
    def entrance_running(self) -> bool:
        return self.entrance_state == "running"

    @property
    def entrance_progress(self) -> float:
        """登场演出进度 0..1。"""
        ent = self.cfg.get("entrance", {})
        dur = max(0.1, float(ent.get("duration_s", 2.6)))
        return max(0.0, min(1.0, self.entrance_t / dur))

    @property
    def entrance_lit(self) -> float:
        """灯笼已点亮的比例 0..1（自下而上逐段）。"""
        ent = self.cfg.get("entrance", {})
        delay = float(ent.get("light_delay_s", 0.30))
        span = max(0.05, float(ent.get("light_s", 0.90)))
        return max(0.0, min(1.0, (self.entrance_t - delay) / span))

    @property
    def entrance_scale(self) -> float:
        """登场缩放：随进度从 scale_from 长到 1.0。"""
        ent = self.cfg.get("entrance", {})
        frm = float(ent.get("scale_from", 0.78))
        p = self.entrance_progress
        return frm + (1.0 - frm) * (1.0 - (1.0 - p) ** 3)

    def _update_entrance(self, dt: float) -> dict:
        """登场演出：缓缓落定并播放待机动画；结束时把首领交给玩家。"""
        ev: dict = {}
        ent = self.cfg.get("entrance", {})
        dur = max(0.1, float(ent.get("duration_s", 2.6)))
        self.entrance_t += dt
        p = min(1.0, self.entrance_t / dur)
        drop = float(ent.get("drop_units", 0.55))
        s = 1.0 - (1.0 - p) ** 3                 # ease-out：缓缓落定
        self.y = self.entrance_y0 - drop * s
        self.t += dt
        self._advance_anim(dt)
        if p >= 1.0:
            self.entrance_state = "done"
            self.y = self.entrance_base_y
            self.aggro = True                    # 演出结束即开战
            ev["entrance_done"] = True
        return ev

    # ------------------------------------------------------------------ 查询
    @property
    def cfg(self) -> dict:
        return DATA.boss

    @property
    def phase(self) -> dict:
        return self.cfg["phases"][self.phase_index]

    @property
    def phase_name(self) -> str:
        return self.phase["name"]

    @property
    def anim_name(self) -> str:
        return _ANIM_OF.get(self.state, "idle")

    @property
    def is_attacking(self) -> bool:
        return self.state in ("claw_startup", "claw_active", "cast_startup", "cast_active")

    @property
    def is_ultimate(self) -> bool:
        """吐弹视为大招：暗化、极板强调均挂在该状态。"""
        return self.state in ("cast_startup", "cast_active")

    @property
    def vulnerable(self) -> bool:
        return self.state in self.cfg["core"]["vulnerable_states"]

    def aabb(self) -> Rect:
        """只取灯笼主体，翅膀与流苏不参与命中；死亡熄灭后无碰撞（不挡路）。"""
        if self.dead or self.entrance_state == "running":
            return Rect(0.0, 0.0, 0.0, 0.0)
        return Rect(self.x - self.w / 2, self.y + 0.15, self.w, self.h)

    def parry_remaining(self) -> float:
        """距离命中帧还有多少秒；非攻击态返回大数。"""
        if not self.is_attacking or self.startup_s <= 0.0:
            return 9.9
        return self.startup_s - self.t

    # ------------------------------------------------------------------ 伤害
    def take_damage(self, amount: float, grade: str | None = None, source: str = "attack") -> dict:
        """结算对 Boss 的伤害。返回事件字典供 app 反馈。

        护盾优先：伤害先扣护盾，护盾未破时生命不掉；击破瞬间进入长眩晕，
        眩晕结束触发巨型火球追猎，护盾永久不再恢复。
        破灯规则：眩晕与后摇状态吃满并 ×1.5；其余状态只吃 25%，触发短受击但不打断招式。
        """
        if self.dead or self.entrance_state == "running":
            return {}
        core = self.cfg["core"]
        vulnerable = self.vulnerable
        mult = float(core["multiplier_vulnerable"] if vulnerable else core["multiplier_guarded"])
        applied = float(amount) * mult
        self.hit_flash_t = 0.15
        self.white_flash_t = 0.05

        ev: dict = {"boss_damage": applied, "guarded": not vulnerable, "grade": grade, "source": source}

        shield_broken_now = False
        if not self.shield_broken and self.shield > 0.0:
            # 先扣护盾，溢出部分才落到生命；护盾不享受破灯倍率，按结算后伤害扣减
            absorbed = min(self.shield, applied)
            self.shield = max(0.0, self.shield - absorbed)
            ev["shield_hit"] = absorbed
            if self.shield <= 0.0:
                self.shield_broken = True
                self.shield_break_count += 1
                shield_broken_now = True
                ev["shield_break"] = True
                ev["shield_break_count"] = self.shield_break_count
                # 溢出伤害仍然结算到生命，但不改变即将进入的眩晕
                self.hp = max(0.0, self.hp - (applied - absorbed))
        else:
            self.hp = max(0.0, self.hp - applied)

        if self.hp <= 0.0:
            self.dead = True
            self.state = "death"
            self.t = 0.0
            self.anim_t = 0.0
            self.landed = False
            self.ultimate_dim = 0.0
            self._dim_target = 0.0
            self._begin_death_fall()
            ev["boss_down"] = True
        elif shield_broken_now:
            # 破盾眩晕：调用 stun 会覆盖状态为 stun，且清掉大招暗化
            self.stun(float(self.cfg["shield"]["break_stun_s"]))
            self._hunter_pending = True
            ev["shield_break_stun"] = True
        elif not vulnerable and source != "reflect" and self.state not in ("hurt", "death"):
            # 平时受击只做短反馈，不改变当前招式状态
            self._pending = self.state
            self.state = "hurt"
            self.t = 0.0
        self._sync_phase()
        return ev

    def stun(self, seconds: float) -> None:
        """对击 / 反弹火球造成的虚弱。大招被打断时暗化立即开始消退。"""
        if self.dead:
            return
        self.stun_t = max(self.stun_t, float(seconds))
        self.state = "stun"
        self.t = 0.0
        self._dim_target = 0.0

    def add_energy_hit_feedback(self) -> None:
        """保留钩子：受击反馈由 app 统一处理，避免 Boss 反向依赖能量系统。"""
        return None

    # ------------------------------------------------------------------ 阶段
    def _sync_phase(self) -> None:
        ratio = self.hp / self.max_hp
        phases = self.cfg["phases"]
        idx = 0
        for i, ph in enumerate(phases):
            if ratio > float(ph["hp_from"]):
                idx = i
                break
            idx = i
        if idx == self.phase_index:
            return
        self.phase_index = idx
        self.pattern_i = 0

    # ------------------------------------------------------------------ 招式
    def _start_action(self, name: str, t: float, player=None, instant: bool = False) -> dict:
        if name not in ("fly", "claw", "cast"):
            name = "idle"
        self.state = f"{name}_startup" if name in ("claw", "cast") else name
        self.t = 0.0
        self.anim_t = 0.0
        self.frame = 0
        self._acted = False
        self.last_attack_time = t
        ev: dict = {}

        if name in _ATTACK_FRAMES:
            meta = self.cfg["animations"][name]
            hit_idx = max(1, int(_ATTACK_FRAMES[name]))
            self.startup_s = sum(meta["durations_ms"][:hit_idx - 1]) / 1000.0
            if name == "cast":
                # 起手瞬间锁定玩家当前坐标；普通吐弹有 1 秒蓄力，破盾齐射为瞬发
                self._lock_x = float(player.x) if player is not None else self.x - 4.0
                self._lock_y = float(player.y) if player is not None else self.y
                if instant:
                    self.startup_s = 0.0
                else:
                    self.startup_s = float(self.cfg["fireball"]["charge_s"])
                    self._dim_target = 1.0
                    ev["dim_start"] = True
        else:
            self.startup_s = 0.0
            if name == "idle":
                # 待机一小节后继续套路；不直接读写音乐拍相位，避免耦合
                pass
        return ev

    def _next_pattern(self, t: float, player=None) -> dict:
        pat = self.phase["pattern"]
        name = pat[self.pattern_i % len(pat)]
        self.pattern_i += 1
        return self._start_action(name, t, player)

    def _finish_hit(self, t: float) -> dict:
        """进入命中帧：爪击产生近战判定请求，吐弹生成火球。"""
        self._acted = True
        ev: dict = {}
        if self.state.startswith("claw"):
            ev["melee_request"] = {
                "damage": float(self.phase["claw_damage"]),
                "box": self.aabb(),
                "reach": float(self.cfg["combat"]["melee_reach_units"]),
                "low": float(self.cfg["combat"]["melee_height_low"]),
                "high": float(self.cfg["combat"]["melee_height_high"]),
            }
        elif self.state.startswith("cast"):
            cfg = self.cfg
            ox = self.x - 0.9
            oy = max(0.35, self.y + 0.75)
            tx = self._lock_x if self._lock_x is not None else ox - 4.0
            ty = self._lock_y if self._lock_y is not None else oy
            # 沿起手锁定的坐标发射，蓄力期间玩家移动不改变弹道
            base_angle = math.atan2(ty - oy, tx - ox)

            if self._hunter_cast:
                # 破盾恢复后齐射：数量按累计破盾次数递增，最多 3 颗，
                # 均朝眩晕结束时锁定的玩家位置，伤害 2 倍、可见 360px。
                sh = cfg["shield"]
                n = max(1, min(int(sh["max_hunter_fireballs"]), int(self._hunter_count)))
                spread = math.radians(float(cfg["fireball"]["spread_deg"]))
                speed = float(self.phase["fireball_speed"])
                specs = []
                for i in range(n):
                    angle = base_angle if n == 1 else base_angle + (i - (n - 1) / 2.0) * spread
                    specs.append({
                        "x": ox, "y": oy,
                        "vx": math.cos(angle) * speed,
                        "vy": math.sin(angle) * speed,
                        "damage": float(self.phase["fireball_damage"]) * float(sh["hunter_fireball_damage_mult"]),
                        "render_px": int(sh["hunter_fireball_render_px"]),
                        "radius_units": float(sh["hunter_fireball_radius_units"]),
                    })
                ev["spawn_fireballs"] = specs
                ev["hunter_fireball"] = True
                ev["hunter_fireball_count"] = n
                self._hunter_cast = False
                return ev

            n = int(self.phase["fireballs_per_cast"])
            speed = float(self.phase["fireball_speed"])
            spread = math.radians(float(cfg["fireball"]["spread_deg"]))
            specs = []
            for i in range(n):
                angle = base_angle if n == 1 else base_angle + (i - (n - 1) / 2.0) * spread
                specs.append({
                    "x": ox, "y": oy,
                    "vx": math.cos(angle) * speed,
                    "vy": math.sin(angle) * speed,
                    "damage": float(self.phase["fireball_damage"]),
                })
            ev["spawn_fireballs"] = specs
        return ev

    # ------------------------------------------------------------------ 步进
    def update(self, dt: float, player, t: float) -> dict:
        """返回事件：melee_request / spawn_fireballs / dim_start / dim_end / phase_change。"""
        ev: dict = {}
        if self.dead:
            # 死亡：熄灯动画播放期间开始缓慢倾斜与下坠，触地瞬间旋转恰好完成
            self.death_t += dt
            self.hit_flash_t = max(0.0, self.hit_flash_t - dt)
            self.white_flash_t = max(0.0, self.white_flash_t - dt)
            self._advance_death_anim(dt)
            if self.landed:
                self._age_trail(dt)
                return ev
            ev.update(self._fall_dead(dt))
            return ev
        if self.entrance_state == "running":
            # 登场演出：镜头推进期间不行动、不受击
            ev.update(self._update_entrance(dt))
            return ev

        self.hit_flash_t = max(0.0, self.hit_flash_t - dt)
        self.white_flash_t = max(0.0, self.white_flash_t - dt)
        self._advance_dim(dt, ev)
        dist = abs(player.x - self.x)
        if dist <= self.sight:
            self.aggro = True
            self._disengage_t = 0.0
        elif self.aggro and dist > self.disengage:
            # 脱战：连续脱离超过时限才回归待机（Boss 较慢，避免追击中被轻易甩脱），
            # 重新进入视野才再次仇恨；出招期间暂停计时但不清零
            if not self.is_attacking:
                self._disengage_t += dt
                if self._disengage_t >= self.disengage_time:
                    self.aggro = False
                    self._back_to_idle()
        else:
            self._disengage_t = 0.0

        if self.stun_t > 0.0:
            self.stun_t -= dt
            if self.state != "stun":
                self.state = "stun"
                self.t = 0.0
            self.t += dt
            self._advance_anim(dt)
            if self.stun_t <= 0.0:
                if self._hunter_pending:
                    # 破盾眩晕结束：恢复护盾，立即锁定玩家当前位置并瞬发齐射
                    sh = self.cfg["shield"]
                    self._hunter_pending = False
                    if sh.get("restore_after_stun", True):
                        self.shield = self.max_shield
                        self.shield_broken = False
                        ev["shield_restored"] = True
                    self._hunter_count = min(int(sh["max_hunter_fireballs"]),
                                             max(1, int(self.shield_break_count)))
                    self._hunter_cast = True
                    ev.update(self._start_action("cast", t, player, instant=True))
                    ev["hunter_cast"] = True
                else:
                    self._back_to_idle()
            return ev

        self.t += dt
        self._advance_anim(dt)

        if self.state == "idle":
            # 未仇恨（初始或脱战后）：纯待机，不追击、不套路
            if self.aggro:
                self._move_fly(dt, player)
                if self.t >= 0.25:
                    ev.update(self._next_pattern(t, player))
        elif self.state == "fly":
            self._move_fly(dt, player)
            if self.t >= 0.75:
                ev.update(self._next_pattern(t, player))
        elif self.state in ("claw_startup", "cast_startup"):
            if not self._acted and self.t >= self.startup_s:
                ev.update(self._finish_hit(t))
                if self.state == "claw_startup":
                    self.state = "claw_active"
                else:
                    self.state = "cast_active"
        elif self.state in ("claw_active", "cast_active"):
            meta = self.cfg["animations"][self.state.split("_")[0]]
            if self.t >= sum(meta["durations_ms"]) / 1000.0:
                self.state = self.state.replace("_active", "_recovery")
                self.t = 0.0
                self.anim_t = 0.0
                if self.state == "cast_recovery":
                    self._dim_target = 0.0
        elif self.state in ("claw_recovery", "cast_recovery"):
            meta = self.cfg["animations"][self.state.split("_")[0]]
            dur = sum(meta["durations_ms"]) / 1000.0 - self.startup_s
            if self.t >= max(0.05, dur):
                self._back_to_idle()
        elif self.state == "hurt":
            if self.t >= sum(self.cfg["animations"]["hurt"]["durations_ms"]) / 1000.0:
                self._back_to_idle()
        return ev

    def _advance_dim(self, dt: float, ev: dict) -> None:
        """大招暗化淡入淡出：淡入 150ms，淡出 250ms。"""
        dim = self.cfg["dim"]
        step_in = dt / max(1e-6, float(dim["fade_in_ms"]) / 1000.0)
        step_out = dt / max(1e-6, float(dim["fade_out_ms"]) / 1000.0)
        prev = self.ultimate_dim
        if self.ultimate_dim < self._dim_target:
            self.ultimate_dim = min(self._dim_target, self.ultimate_dim + step_in)
        elif self.ultimate_dim > self._dim_target:
            self.ultimate_dim = max(self._dim_target, self.ultimate_dim - step_out)
        if prev < 1.0 and self.ultimate_dim >= 1.0:
            ev["dim_full"] = True
        if prev > 0.0 and self.ultimate_dim <= 0.0:
            ev["dim_end"] = True

    def _advance_death_anim(self, dt: float) -> None:
        """死亡动画：单向播放，末帧（完全熄灯）定格，不循环。"""
        durs = self.cfg["animations"]["death"]["durations_ms"]
        total = float(sum(durs))
        self.anim_t = min(total, self.anim_t + dt * 1000.0)
        acc = 0.0
        self.frame = len(durs) - 1
        for i, d in enumerate(durs):
            acc += d
            if self.anim_t < acc:
                self.frame = i
                break

    def _dead_floor(self, rot_deg: float) -> float | None:
        """熄灭灯笼贴地时的锚点高度：地面顶面 + 旋转后的贴地偏移。

        贴地偏移由素材真实像素算出（boss_art.visible_contact_depth_px），
        因此旋转到不同角度时灯笼边缘都恰好落在地面上。
        水平翻转会镜像整个姿态，而镜像不改变竖直方向的高低，因此
        贴地深度只跟「素材本地旋转角」有关，与朝向无关。
        """
        if self.ground_top_fn is None:
            return None
        return float(self.ground_top_fn(self.x)) + sit_offset_units(rot_deg, self.facing)

    def _begin_death_fall(self) -> None:
        """准备坠地：确定抬升高度、落点、下坠距离、坠落时长与旋转终点。"""
        fx = self.cfg.get("death_fx", {})
        self.death_rot_deg = 0.0
        self.death_rot_screen = effective_rotation(self.death_rot_local, self.facing)
        self.death_start_y = self.y
        floor = self._dead_floor(self.death_rot_local)
        self.death_floor_y = floor if floor is not None else self.y
        # 死亡瞬间先被余力托起：抬升段缓升且不倾倒，随后才是倾倒 + 加速砸落
        self.death_lift = max(0.0, float(fx.get("lift_units", 1.5)))
        self.death_lift_dur = max(0.0, float(fx.get("lift_s", 0.42)))
        self.death_top_y = self.death_start_y + self.death_lift
        self.death_drop = max(0.0, self.death_top_y - self.death_floor_y)
        speed = max(0.1, float(fx.get("fall_speed", 2.4)))
        dur = self.death_drop / speed
        self.death_fall_dur = max(float(fx.get("fall_min_s", 0.9)),
                                  min(float(fx.get("fall_max_s", 2.2)), dur))
        self.death_fall_t = 0.0
        self.death_trail.clear()
        self.death_sparks.clear()
        self._trail_acc = 0.0

    def _fall_dead(self, dt: float) -> dict:
        """坠地过程：先抬升，再绕自身锚点缓慢倾斜并加速下坠，触地瞬间旋转恰好完成。

        抬升段（death_lift_s）：灯笼被余力托起，缓升、保持直立；
        下坠段：旋转曲线用 smoothstep（两头慢、中间快），因此是一段「缓慢的倾倒」，
        而不是被下坠速度带着甩；下坠用加速曲线，最后一刻才砸向地面。
        """
        ev: dict = {}
        self.death_fall_t += dt
        if self.death_lift_dur > 0.0 and self.death_fall_t < self.death_lift_dur:
            # 抬升段：ease-out 缓升，尚未开始倾倒
            q = self.death_fall_t / self.death_lift_dur
            e = 1.0 - (1.0 - q) ** 2
            self.y = self.death_start_y + self.death_lift * e
            self.death_rot_deg = 0.0
            self.death_rot_screen = effective_rotation(self.death_rot_deg, self.facing)
            self._sample_trail(dt)
            return ev
        dur = max(1e-6, self.death_fall_dur)
        p = max(0.0, min(1.0, (self.death_fall_t - self.death_lift_dur) / dur))
        s = p * p * (3.0 - 2.0 * p)                      # smoothstep：两端慢
        self.death_rot_deg = self.death_rot_local * s
        self.death_rot_screen = effective_rotation(self.death_rot_deg, self.facing)
        self.y = self.death_top_y - self.death_drop * (p ** 1.7)
        self._sample_trail(dt)
        if p >= 1.0:
            self.y = self.death_floor_y
            self.death_rot_deg = self.death_rot_local
            self.death_rot_screen = effective_rotation(self.death_rot_deg, self.facing)
            self.landed = True
            ev["boss_landed"] = True
        return ev

    def _sample_trail(self, dt: float) -> None:
        """坠地拖尾：按固定间隔记录位置与角度，并甩出一串余烬火星。"""
        fx = self.cfg.get("death_fx", {})
        interval = max(0.005, float(fx.get("trail_interval_s", 0.035)))
        life = max(0.05, float(fx.get("trail_life_s", 0.45)))
        max_n = max(1, int(fx.get("trail_samples", 6)))
        self._trail_acc += dt
        while self._trail_acc >= interval:
            self._trail_acc -= interval
            self.death_trail.append({"x": self.x, "y": self.y,
                                     "rot": self.death_rot_deg, "age": 0.0})
            self._spawn_spark()
            self._spawn_spark()
        self._age_trail(dt)

    def _spawn_spark(self) -> None:
        """甩出一颗余烬：从灯笼上缘升起，让坠落轨迹在背景上清晰可读。"""
        n = len(self.death_sparks)
        self.death_sparks.append({
            "x": self.x + 0.75 * math.sin(n * 2.3),
            "y": self.y + 1.55 + 0.35 * math.sin(n * 1.1),
            "vx": 0.45 * math.cos(n * 1.7),
            "vy": 1.25 + 0.45 * math.sin(n * 0.9),
            "age": 0.0,
            "life": 0.60 + 0.35 * ((n * 7) % 5) / 5.0,
            "r": 3.0 + 2.2 * ((n * 5) % 4) / 4.0,
        })

    def _update_sparks(self, dt: float) -> None:
        """余烬上升、减速、熄灭。"""
        for s in self.death_sparks:
            s["age"] += dt
            s["x"] += s["vx"] * dt
            s["y"] += s["vy"] * dt
            s["vy"] -= 1.6 * dt
            s["vx"] *= (1.0 - 1.8 * dt)
        self.death_sparks = [s for s in self.death_sparks if s["age"] < s["life"]]

    def _age_trail(self, dt: float) -> None:
        """拖尾残影老化与回收。"""
        fx = self.cfg.get("death_fx", {})
        life = max(0.05, float(fx.get("trail_life_s", 0.45)))
        max_n = max(1, int(fx.get("trail_samples", 6)))
        for s in self.death_trail:
            s["age"] += dt
        while self.death_trail and (self.death_trail[0]["age"] > life
                                    or len(self.death_trail) > max_n):
            self.death_trail.pop(0)
        self._update_sparks(dt)

    def _advance_anim(self, dt: float) -> None:
        meta = self.cfg["animations"].get(self.anim_name)
        if meta is None:
            return
        durs = meta["durations_ms"]
        total = sum(durs)
        if self.state == "cast_startup":
            # 蓄力 1 秒内定格在蓄力帧，绝不提前推进到发射帧
            idx = max(0, min(len(durs) - 1, int(self.cfg["fireball"]["charge_frame"])))
            self.anim_t = float(sum(durs[:idx])) + 1.0
        else:
            self.anim_t = (self.anim_t + dt * 1000.0) % max(1.0, total)
        acc = 0.0
        self.frame = len(durs) - 1
        for i, d in enumerate(durs):
            acc += d
            if self.anim_t < acc:
                self.frame = i
                break

    def _move_fly(self, dt: float, player) -> None:
        ph = self.phase
        speed = float(ph["move_speed"])
        # 仇恨后全地图追向玩家当前坐标，停在近战可及距离；只受世界边界约束
        desired = max(self.world_left + 1.2,
                      min(self.world_right - 1.2, player.x + self.chase_stop))
        dx = desired - self.x
        step = speed * dt
        self.x += max(-step, min(step, dx))
        self.x = max(self.world_left + 1.2, min(self.world_right - 1.2, self.x))
        self.facing = 1 if player.x >= self.x else -1
        self.y = float(ph["hover_y"]) + 0.18 * math.sin(self.t * 3.0)

    def _back_to_idle(self) -> None:
        self.state = "idle"
        self.t = 0.0
        self.anim_t = 0.0
        self.startup_s = 0.0
        self._acted = False
