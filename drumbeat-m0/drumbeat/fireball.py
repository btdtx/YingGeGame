"""灯笼魇火球投射物。

生命周期：spawn（生成保护）→ flying → reflected / consumed_by_player /
consumed_by_ground / offscreen，终态从活动列表移除。

关键规则：
- 同帧优先级 弹反 > 落地 > 命中玩家（弹反在输入阶段先行结算）
- 落地立即销毁：不弹跳、不二次伤害、不进入弹反队列
- 擦弹：玩家处于无敌 / 抢步时穿过不销毁、不伤害，每个火球只记一次
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .config import DATA
from .motion import Rect


@dataclass
class Fireball:
    x: float
    y: float
    vx: float
    vy: float
    damage: float
    owner: str = "boss"                 # boss / player
    state: str = "spawn"                # spawn / flying / dying
    life: float = 0.0
    guard: float = 0.0
    anim_t: float = 0.0
    frame: int = 0
    grazed: bool = False
    reflected: bool = False
    reflect_stun_s: float = 0.0
    die_t: float = 0.0
    size_override: int = 0            # >0 时覆盖渲染尺寸（破盾后追猎巨型火球用）
    radius_override: float = 0.0      # >0 时覆盖碰撞半径
    hit_ids: set = field(default_factory=set)

    # ------------------------------------------------------------------ 查询
    @property
    def cfg(self) -> dict:
        return DATA.boss["fireball"]

    @property
    def radius(self) -> float:
        if self.radius_override > 0.0:
            return float(self.radius_override)
        return float(self.cfg["radius_units"])

    @property
    def render_px(self) -> int:
        if self.size_override > 0:
            return int(self.size_override)
        return int(self.cfg.get("render_px", 56))

    @property
    def angle_deg(self) -> float:
        """发射/反弹瞬间的素材旋转角（pygame 正角为屏幕逆时针）。

        紧凑火球素材的亮头（顶部）朝 +x。弹道 vy 为世界坐标（y 向上），
        屏幕 y 向下；要让「素材中心→亮头」连线指向屏幕上的飞行方向，
        需按 +atan2(vy, vx) 逆时针旋转：vy>0（世界上飞）→ 屏幕向上 → 逆时针正角。
        """
        return math.degrees(math.atan2(self.vy, self.vx))

    @property
    def parryable(self) -> bool:
        """生成保护帧内不可弹反，避免贴脸秒反。"""
        return self.owner == "boss" and self.state == "flying" and self.guard <= 0.0

    def aabb(self) -> Rect:
        r = self.radius
        return Rect(self.x - r, self.y - r, r * 2, r * 2)

    # ------------------------------------------------------------------ 反弹
    def reflect(self, grade: str) -> dict:
        """按合拍等级反弹。返回用于 Boss 结算与反馈的参数。"""
        cfg = DATA.boss["reflect"]
        params = cfg.get(grade, cfg["off"])
        self.owner = "player"
        self.state = "flying"
        self.vx = abs(self.vx) * float(DATA.boss["fireball"]["reflect_speed_mult"])
        self.vy = 0.0
        self.damage = float(params["damage"])
        self.guard = 0.0
        self.grazed = True              # 反弹火球不再计擦弹
        self.reflected = True
        self.reflect_stun_s = float(params["stun_s"])
        self.hit_ids.clear()
        return dict(params)

    # ------------------------------------------------------------------ 销毁
    def consume(self, reason: str) -> dict:
        self.state = "dying"
        self.die_t = 0.0
        return {"consumed": reason}

    # ------------------------------------------------------------------ 步进
    def update(self, dt: float, level, player, t: float) -> dict:
        """返回事件；调用方负责消费 hit_player / graze / hit_boss / consumed。"""
        ev: dict = {}
        if self.state == "dying":
            self.die_t += dt
            if self.die_t >= 0.08:       # 3 帧左右缩小淡出
                self.state = "dead"
            return ev

        self.guard = max(0.0, self.guard - dt)
        self.life += dt
        self.anim_t += dt * 1000.0
        durs = self.cfg["durations_ms"]
        total = sum(durs)
        self.anim_t %= max(1.0, total)
        acc = 0.0
        self.frame = len(durs) - 1
        for i, d in enumerate(durs):
            acc += d
            if self.anim_t < acc:
                self.frame = i
                break

        self.x += self.vx * dt
        self.y += self.vy * dt

        # 出屏回收
        if self.life > float(self.cfg["life_s"]) or self.x < -2.0 or self.x > 70.0 or self.y < -2.0:
            ev.update(self.consume("offscreen"))
            return ev

        box = self.aabb()

        # 落地优先于命中玩家：碰任一实体（地面 / 平台 / 矮墙）立即销毁
        for r in level.solid_rects + level.platform_rects:
            if box.overlaps(r):
                ev.update(self.consume("ground"))
                return ev

        boss = getattr(level, "boss", None)
        if self.owner == "player":
            if boss is not None and not boss.dead and id(boss) not in self.hit_ids:
                if box.overlaps(boss.aabb()):
                    self.hit_ids.add(id(boss))
                    ev["hit_boss"] = self.damage
                    ev["hit_boss_stun_s"] = self.reflect_stun_s
                    ev.update(self.consume("hit_boss"))
            return ev

        # 敌方火球：玩家无敌时擦弹穿过，否则命中
        if box.overlaps(player.aabb()):
            if player.invincible:
                if not self.grazed:
                    self.grazed = True
                    ev["graze"] = True
            else:
                ev["hit_player"] = self.damage
                ev.update(self.consume("hit_player"))
        return ev
