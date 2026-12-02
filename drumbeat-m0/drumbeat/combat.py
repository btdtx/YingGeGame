"""帧数据驱动的战斗状态机、命中结算与对击弹反。

对应任务：T-C01（帧数据战斗）、T-C03（对击弹反）。

帧数据以 60fps 为参考；startup / active / recovery 为秒。取消窗口位于 recovery 的后 40%。
判定锚点默认按键帧；命中生效帧锚点作为硬核模式可选，供原型内 A/B 对比（ADR-001）。
"""
from __future__ import annotations

from .config import DATA, FRAME_MS
from .motion import Rect


def _durs(attack: dict) -> tuple[float, float | None, float]:
    s = attack["startup_f"] * FRAME_MS / 1000.0
    act = None if attack["active_f"] == "until_land" else attack["active_f"] * FRAME_MS / 1000.0
    r = attack["recovery_f"] * FRAME_MS / 1000.0
    return s, act, r


GRADE_MULT = {"perfect": 1.5, "good": 1.3, "off": 1.0}


def _atk_mult(player) -> float:
    """装备伤害倍率。

    这里只读 `player.gear`（由 items.Loadout 每帧写入），不 import items——
    判定与伤害层不认识装备系统，装备也改不动判定窗口，这是 ADR-001 的边界。
    """
    # 这条边界当时争了很久，别顺手把 items 引进来。
    g = getattr(player, "gear", None)
    return float(getattr(g, "atk_mult", 1.0))


def _hitstop_ms(grade: str | None) -> float:
    """按判定档位分级停顿：完美 / 合拍 / 脱拍 = 100 / 70 / 40 ms。"""
    a = DATA.assist
    if grade == "perfect":
        return float(a["hitstop_max_ms"])
    if grade == "good":
        return float(a.get("hitstop_good_ms", a["hitstop_max_ms"]))
    return float(a["hitstop_min_ms"])


class PlayerCombat:
    def __init__(self, judgement, energy) -> None:
        self.judgement = judgement
        self.energy = energy
        self.attack_id: str | None = None
        self.t = 0.0
        self.phase = "none"
        self.grade: str | None = None
        self.dt_ms = 0.0
        self.hit_set: set[int] = set()
        self.land_t: float | None = None
        self.aoe_done = False
        self.lock_t = 0.0            # 对击失败破绽
        self.hit_count = 0
        self.hit_count_t = 0.0
        self.last_event: dict = {}

    # ------------------------------------------------------------------ 查询
    @property
    def busy(self) -> bool:
        return self.attack_id is not None

    def can_cancel(self) -> bool:
        if self.attack_id is None:
            return False
        a = DATA.attacks[self.attack_id]
        s, act, r = _durs(a)
        if act is None:
            if self.land_t is None:
                return False
            rec_start = self.land_t + s
        else:
            rec_start = s + act
        if self.t < rec_start + r * 0.6:
            return False
        return a.get("next") is not None

    def hitbox(self, player) -> Rect:
        reach = 1.6
        if self.attack_id == "dive":
            reach = float(DATA.attacks["dive"].get("aoe_radius_units", 2.5))
            return Rect(player.x - reach, player.y, reach * 2, player.height + 0.5)
        if player.facing > 0:
            return Rect(player.x + 0.2, player.y + 0.3, reach, player.height * 0.8)
        return Rect(player.x - 0.2 - reach, player.y + 0.3, reach, player.height * 0.8)

    def _phase_of(self, player) -> str:
        if self.attack_id is None:
            return "none"
        a = DATA.attacks[self.attack_id]
        s, act, r = _durs(a)
        if self.t < s:
            return "startup"
        if act is None:                     # 劈山：判定持续至落地
            if self.land_t is None:
                return "active"
            if self.t < self.land_t + r:
                return "recovery"
            return "done"
        if self.t < s + act:
            return "active"
        if self.t < s + act + r:
            return "recovery"
        return "done"

    # ------------------------------------------------------------------ 起手
    def _start(self, attack_id: str, t_audio: float, player) -> None:
        self.attack_id = attack_id
        self.t = 0.0
        self.hit_set = set()
        self.land_t = None
        self.aoe_done = False
        self.grade = None
        self.dt_ms = 0.0
        self.phase = "startup"
        if self.judgement.anchor == "keydown":
            res = self.judgement.judge(t_audio)
            self.grade = res.grade
            self.dt_ms = res.dt_ms

    def _find_parry_target(self, level, player) -> tuple[object | None, float]:
        """返回（目标, 距其判定帧的剩余秒数）。

        目标可为巡逻兵近战前摇、Boss 爪击 / 吐弹前摇。火球反弹单独走
        _find_parry_fireball，并在 press_attack 中优先处理。
        """
        window = float(DATA.combat["parry_window_ms"]) / 1000.0
        best = None
        best_rem = 9.9
        for e in level.enemies:
            if e.dead or e.state != "startup":
                continue
            if abs(player.x - e.x) > 3.2:
                continue
            rem = e.startup_s - e.t
            if 0.0 <= rem <= window and rem < best_rem:
                best = e
                best_rem = rem
        boss = getattr(level, "boss", None)
        if boss is not None and not boss.dead and boss.is_attacking:
            if abs(player.x - boss.x) <= 3.2:
                rem = boss.parry_remaining()
                if 0.0 <= rem <= window and rem < best_rem:
                    best, best_rem = boss, rem
        return best, best_rem

    def _find_parry_fireball(self, level, player):
        """返回 TTC（接触时间秒）最小的可弹反敌方火球。

        TTC = 水平距离 / 水平速度，仅当速度朝向玩家且 TTC 落在对击窗口内。
        生成保护帧内的火球不可弹反。
        """
        window = float(DATA.combat["parry_window_ms"]) / 1000.0
        best = None
        best_ttc = 9.9
        for fb in getattr(level, "fireballs", ()):
            if not fb.parryable:
                continue
            dx = fb.x - player.x
            if dx * fb.vx >= 0.0:            # 远离玩家，不可弹
                continue
            ttc = abs(dx) / max(1e-6, abs(fb.vx))
            if abs(fb.y - (player.y + player.height * 0.5)) > 1.4:
                continue
            if 0.0 <= ttc <= window and ttc < best_ttc:
                best, best_ttc = fb, ttc
        return best, best_ttc

    # ------------------------------------------------------------------ 按键
    def press_attack(self, t_audio: float, player, down_held: bool, level) -> dict:
        ev: dict = {}
        if player.dead:
            return ev
        if self.lock_t > 0.0:
            return ev

        # 火球反弹优先于近战对击：同帧只结算一个目标
        fb, ttc = self._find_parry_fireball(level, player)
        if fb is not None:
            res = self.judgement.judge(t_audio)
            params = fb.reflect(res.grade)
            self.energy._add(float(params["energy"]), mark_activity=True)
            self.hit_count += 1
            self.hit_count_t = 0.0
            ev.update({"reflect": True, "judge": res, "fireball": fb,
                       "reflect_damage": float(params["damage"]),
                       "reflect_stun_s": float(params["stun_s"]),
                       "hitstop_ms": float(DATA.assist["hitstop_max_ms"]), "sfx": "parry"})
            return ev

        target, rem = self._find_parry_target(level, player)
        window = float(DATA.combat["parry_window_ms"]) / 1000.0
        if target is not None:
            res = self.judgement.judge(t_audio)
            perfect = res.grade != "off"
            # Boss 的虚弱时长按阶段配置，巡逻兵沿用通用参数
            stun_s = float(DATA.combat["parry_stun_ms"]) / 1000.0
            if getattr(target, "is_boss_target", False):
                stun_s = float(DATA.boss["phases"][0]["stun_s"])
                if res.grade != "off":
                    idx = getattr(target, "phase_index", 0)
                    stun_s = float(DATA.boss["phases"][idx]["stun_s"])
            target.stun(stun_s)
            self.energy.add_parry(perfect)
            self.hit_count += 1
            self.hit_count_t = 0.0
            ev.update({"parry": True, "parry_perfect": perfect, "judge": res, "target": target,
                       "stun_s": stun_s,
                       "hitstop_ms": float(DATA.assist["hitstop_max_ms"]), "sfx": "parry"})
            return ev

        # 过早按键：进入对击后摇，暴露破绽
        for e in level.enemies:
            if e.dead or e.state != "startup":
                continue
            if abs(player.x - e.x) > 3.2:
                continue
            if 0.0 <= (e.startup_s - e.t) <= window * 3.0:
                self.lock_t = float(DATA.combat["parry_fail_penalty_f"]) * FRAME_MS / 1000.0
                ev.update({"parry_fail": True, "sfx": "off"})
                return ev

        if self.attack_id is not None:
            if self.can_cancel():
                nxt = DATA.attacks[self.attack_id].get("next")
                if nxt:
                    self._start(nxt, t_audio, player)
                    ev["chain"] = nxt
            return ev

        if down_held and player.on_ground:
            # S 按住 + J：蹲姿挥槌（替代原矮子步），命中仅击飞小怪
            self._start("crouch_atk", t_audio, player)
        elif down_held and not player.on_ground:
            self._start("dive", t_audio, player)
        elif player.on_ground:
            self._start("atk_g1", t_audio, player)
        else:
            self._start("atk_a1", t_audio, player)
        ev["started"] = self.attack_id
        if self.grade is not None:
            ev["judge"] = self.judgement.last
        return ev

    # ------------------------------------------------------------------ 步进
    def update(self, dt: float, player, level, t_audio: float) -> dict:
        ev: dict = {}
        self.lock_t = max(0.0, self.lock_t - dt)
        self.hit_count_t += dt
        if self.hit_count_t > float(DATA.combat["hit_count_reset_s"]):
            self.hit_count = 0

        if self.attack_id is None:
            self.last_event = ev
            return ev

        prev_phase = self.phase
        self.t += dt
        if self.attack_id == "dive" and player.on_ground and self.land_t is None:
            self.land_t = self.t
        phase = self._phase_of(player)

        if phase == "active" and prev_phase != "active":
            if self.judgement.anchor == "active_frame" and self.grade is None:
                res = self.judgement.judge(t_audio)
                self.grade = res.grade
                self.dt_ms = res.dt_ms
                ev["judge"] = res

        if phase == "active":
            self._resolve_hits(player, level, ev)
            self._resolve_breakables(player, level, ev)

        if phase == "recovery" and self.attack_id == "dive" and not self.aoe_done:
            self._resolve_aoe(player, level, ev)
            self.aoe_done = True

        if phase == "done":
            self.attack_id = None
            self.phase = "none"
        else:
            self.phase = phase

        self.last_event = ev
        return ev

    # ------------------------------------------------------------------ 结算
    def _resolve_hits(self, player, level, ev: dict) -> None:
        box = self.hitbox(player)
        a = DATA.attacks[self.attack_id]
        mult = GRADE_MULT.get(self.grade or "off", 1.0) * _atk_mult(player)
        for e in level.hit_targets:
            if e.dead or id(e) in self.hit_set:
                continue
            if box.overlaps(e.aabb()):
                e.take_damage(float(a["damage"]) * mult, grade=self.grade, source="melee")
                # 蹲姿挥槌：仅可击飞的小怪被抛出（Boss / 精英怪无 launch 能力）
                if self.attack_id == "crouch_atk" and not e.dead and getattr(e, "knockbackable", False):
                    e.launch(player.facing)
                    ev.setdefault("launched", []).append(e)
                self.hit_set.add(id(e))
                self.hit_count += 1
                self.hit_count_t = 0.0
                self.energy.add_hit(self.hit_count)
                ev.setdefault("hits", []).append(e)
                ev["hitstop_ms"] = max(ev.get("hitstop_ms", 0.0), _hitstop_ms(self.grade))
                ev.setdefault("sfx", "hit")

    def _resolve_breakables(self, player, level, ev: dict) -> None:
        """普通攻击砸可破坏墙。

        只有普通攻击打墙：范围攻击（劈山 AOE）与满堂彩不参与，避免一个大招
        把整条路上的墙连锁拆完，也避免隐藏区的门槛被无意中绕过。
        同一刀只结算一面墙一次（复用 hit_set），否则多帧 active 会把墙瞬间打穿。
        """
        walls = getattr(level, "breakables", None)
        hit_fn = getattr(level, "damage_breakable", None)
        if not walls or hit_fn is None:
            return
        box = self.hitbox(player)
        dmg = (float(DATA.attacks[self.attack_id]["damage"])
               * GRADE_MULT.get(self.grade or "off", 1.0) * _atk_mult(player))
        for w in walls:
            if w.broken or id(w) in self.hit_set:
                continue
            if not box.overlaps(w.rect):
                continue
            self.hit_set.add(id(w))
            if hit_fn(w, dmg):
                ev.setdefault("broken", []).append(w)
            ev["sfx"] = "hit"

    def _resolve_aoe(self, player, level, ev: dict) -> None:
        radius = float(DATA.attacks["dive"].get("aoe_radius_units", 2.5))
        mult = GRADE_MULT.get(self.grade or "off", 1.0) * _atk_mult(player)
        for e in level.hit_targets:
            if e.dead:
                continue
            target_aabb = e.aabb()
            # 巡逻兵按高度差，Boss 悬浮按 AABB 横向重叠，避免高 y 漏判
            near = (abs(e.x - player.x) <= radius and
                    (target_aabb.y <= player.y + player.height + 1.0))
            if near:
                e.take_damage(float(DATA.attacks["dive"]["damage"]) * mult, grade=self.grade, source="aoe")
                ev.setdefault("hits", []).append(e)
        ev["aoe"] = True
        ev["hitstop_ms"] = float(DATA.assist["hitstop_max_ms"])

    # ------------------------------------------------------------------ 满堂彩
    def release_finisher(self, player, level) -> dict:
        ev: dict = {}
        if not self.energy.can_finish(self.judgement.streak):
            ev["rejected"] = True
            return ev
        dmg = self.energy.finisher_damage(self.judgement.streak) * _atk_mult(player)
        radius = float(DATA.energy["finisher_aoe_radius"])
        for e in level.hit_targets:
            if e.dead:
                continue
            if abs(e.x - player.x) <= radius:
                e.take_damage(dmg, grade="perfect", source="finisher")
                ev.setdefault("hits", []).append(e)
        self.energy.consume()
        player.apply_boost(float(DATA.energy["finisher_speed"]) / max(1e-6, float(DATA.motion["max_speed"])),
                           float(DATA.energy["finisher_speed_ms"]) / 1000.0)
        player.invincible_t = max(player.invincible_t, float(DATA.energy["finisher_invincible_ms"]) / 1000.0)
        ev["finisher"] = True
        ev["damage"] = dmg
        ev["hitstop_ms"] = float(DATA.assist["hitstop_finisher_ms"])
        ev["sfx"] = "parry"
        return ev