"""赛段、障碍与敌人。

对应任务：T-C04。

关卡数据 v2（`schema: 2`）在 v1 之上纯增量扩展：
`zones` 分区、`gates` 门、`ladders` 攀爬、`solids.kind="one_way"` 单向平台。
没有 `zones` 的旧关卡自动落到隐式单区，行为与 v1 完全一致。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .beatgeo import BeatElement, BeatState, parse_elements, validate as validate_beats
from .boss import Boss
from .config import DATA, FRAME_MS
from .fireball import Fireball
from .motion import Rect


@dataclass
class Zone:
    """地图分区：只负责激活范围、相机边界、音乐段与背景参数。"""

    id: str
    name: str = ""
    x: float = 0.0
    w: float = 0.0
    cam_x: float = 0.0
    cam_w: float = 0.0
    music: str = ""
    bg: dict = field(default_factory=dict)
    vertical: bool = False
    checkpoint: float | None = None      # 进段复活点；缺省取 zone.x + 2

    @property
    def left(self) -> float:
        return self.x

    @property
    def right(self) -> float:
        return self.x + self.w

    def contains(self, x: float) -> bool:
        return self.left <= x < self.right


@dataclass
class Gate:
    """zone 之间的门。

    `walk` 走过即切段；`locked` 需要 `unlock` 指定的 switch 为真，未解锁时
    作为实体墙挡路（玩家 x 到不了门的另一侧，`update_zone` 因此不会切段）。
    `door` / `one_way` 仍为数据占位，Phase 3 之后再用。
    """

    id: str
    from_zone: str
    to_zone: str
    rect: Rect
    kind: str = "walk"
    unlock: str | None = None


class Switch:
    """机关：玩家身体进入触发区即永久置位（只在本局内有效，重开复位）。

    用圆形半径而不是矩形，是因为它挂在窄挑台上：矩形四角容易在玩家擦边
    经过时误触，圆形触发区与「踩到开关」的体感更一致。
    """

    def __init__(self, spec: dict, zone: str = ""):
        self.id = str(spec["id"])
        self.cx = float(spec["x"])
        self.cy = float(spec.get("y", 0.0))
        self.r = float(spec.get("r", 0.7))
        self.zone = zone
        self.pressed = False
        self.flash_t = 0.0           # 触发后的高亮余辉

    def trigger_rect(self) -> Rect:
        return Rect(self.cx - self.r, self.cy - self.r, self.r * 2.0, self.r * 2.0)

    def reset(self) -> None:
        self.pressed = False
        self.flash_t = 0.0


class Breakable:
    """可破坏墙体：实心，受击扣 hp，破后移除碰撞。

    只吃普通攻击（见 `combat._resolve_hits`）：范围攻击与满堂彩不打墙，
    避免「一个大招把整条路的墙全拆了」这种不受控的连锁。
    """

    def __init__(self, spec: dict, zone: str = ""):
        self.id = str(spec.get("id", f"brk_{spec.get('x', 0.0)}"))
        self.rect = Rect(float(spec["x"]), float(spec["y"]),
                         float(spec.get("w", 1.0)), float(spec.get("h", 4.0)))
        self.max_hp = float(spec.get("hp", 36.0))
        self.hp = self.max_hp
        self.broken = False
        self.hit_flash_t = 0.0
        self.zone = zone
        self.drop = spec.get("drop")

    def aabb(self) -> Rect:
        return self.rect

    @property
    def hp_ratio(self) -> float:
        return max(0.0, self.hp / max(1e-6, self.max_hp))

    def take_damage(self, amount: float) -> bool:
        """返回是否在这一击破开。"""
        if self.broken:
            return False
        self.hp -= float(amount)
        self.hit_flash_t = 0.15
        if self.hp <= 0.0:
            self.hp = 0.0
            self.broken = True
            return True
        return False

    def reset(self) -> None:
        self.hp = self.max_hp
        self.broken = False
        self.hit_flash_t = 0.0


@dataclass
class BouncePad:
    """弹跳鼓：从上方落到顶面时把玩家弹起 `height` 单位（第 8 节定案 4.2）。

    只给垂直初速，水平速度原样保留：想借它越坑就得带着跑速踩上去，
    这样「踩鼓」才是一个操作动作而不是一个按钮。
    """

    id: str
    rect: Rect
    height: float = 4.2
    zone: str = ""


class Bomb:
    """地面炸弹：玩家进入感应范围后引信燃烧 → 爆炸 → 烟尘 → 冷却复位。

    帧对应（art-source/陷阱/炸弹）：
      frame 0/1 引信燃烧，frame 2/3 爆炸（仅此时伤害），frame 4 烟尘。
    """

    def __init__(self, spec: dict, tuning: dict, zone: str = ""):
        self.zone = zone
        self.rect = Rect(float(spec["x"]), float(spec["y"]),
                         float(spec.get("w", 1.8)), float(spec.get("h", 1.8)))
        self.damage = float(spec.get("damage", tuning.get("damage", 22.0)))
        sense = float(spec.get("sense_units", tuning.get("sense_units", 2.6)))
        cx = self.rect.x + self.rect.w / 2.0
        self.sense_rect = Rect(cx - sense, self.rect.y - 0.5, sense * 2.0, self.rect.h + 1.0)
        self.fuse_s = float(tuning.get("fuse_s", 0.8))
        self.blast_s = float(tuning.get("blast_s", 0.3))
        self.smoke_s = float(tuning.get("smoke_s", 0.4))
        self.cooldown_s = float(tuning.get("cooldown_s", 2.0))
        self.reset()

    def reset(self) -> None:
        self.state = "idle"          # idle / fuse / blast / smoke / cooldown
        self.t = 0.0
        self.frame = 0
        self.hit_done = False

    def update(self, dt: float, player_box: Rect | None) -> bool:
        """推进状态机。返回 True 表示本帧爆炸命中玩家（伤害只结算一次）。"""
        dt = float(dt)
        hit = False
        if self.state == "idle":
            if player_box is not None and player_box.overlaps(self.sense_rect):
                self.state = "fuse"
                self.t = 0.0
                self.frame = 0
            return hit

        self.t += dt
        if self.state == "fuse":
            self.frame = 0 if self.t < self.fuse_s / 2.0 else 1
            if self.t >= self.fuse_s:
                self.state = "blast"
                self.t = 0.0
                self.frame = 2
        elif self.state == "blast":
            self.frame = 2 if self.t < self.blast_s / 2.0 else 3
            if not self.hit_done and player_box is not None and player_box.overlaps(self.rect):
                self.hit_done = True
                hit = True
            if self.t >= self.blast_s:
                self.state = "smoke"
                self.t = 0.0
                self.frame = 4
        elif self.state == "smoke":
            self.frame = 4
            if self.t >= self.smoke_s:
                self.state = "cooldown"
                self.t = 0.0
                self.frame = 0
        elif self.state == "cooldown":
            if self.t >= self.cooldown_s:
                self.reset()
        return hit

    @property
    def visible(self) -> bool:
        """冷却期不显示炸弹（已爆掉），idle/fuse/blast/smoke 均显示。"""
        return self.state != "cooldown"


class Enemy:
    """巡逻兵：直线巡逻 + 近战挥砍。攻击有明确前摇，支持对击弹反。"""

    def __init__(self, spec: dict, level=None, zone: str = ""):
        self.zone = zone
        self.level = level              # 用于坑洞边缘检测；无 level 时退化为不检测
        self.x = float(spec["x"])
        self.y = 0.0
        self.w, self.h = 0.9, 1.8
        self.left = float(spec["patrol_left"])
        self.right = float(spec["patrol_right"])
        self.facing = -1
        self.speed = float(DATA.enemy["chase_speed"])
        self.sight = float(DATA.enemy["sight_units"])
        self.sight_height = float(DATA.enemy["sight_height_units"])
        self.attack_range = float(DATA.enemy["attack_range_units"])
        self.aggro = False                 # 进入视野后锁定追击，不再回巡逻范围
        self.hp = 40.0
        self.max_hp = 40.0
        self.damage = 10.0

        af = {"startup_f": 20, "active_f": 5, "recovery_f": 20}
        self.startup_s = af["startup_f"] * FRAME_MS / 1000.0
        self.active_s = af["active_f"] * FRAME_MS / 1000.0
        self.recovery_s = af["recovery_f"] * FRAME_MS / 1000.0

        self.state = "patrol"
        self.t = 0.0
        self.stun_t = 0.0
        self.hit_flash_t = 0.0
        self.white_flash_t = 0.0    # 命中那一帧的纯白闪（比暗红残影短）
        self.knock_vx = 0.0         # 轻微击退速度，指数衰减
        self.dead = False
        self.death_t = 0.0          # 阵亡后经过的时间，用于播放倒地动画
        self.attack_cooldown = 0.6
        self._cd = 0.6
        self.last_attack_time = -99.0
        # 击飞态（仅普通小怪可被击飞；精英怪/Boss 不置位）
        self.knockbackable = str(spec.get("type", "patrol")) != "elite"
        self.launched = False
        self.launch_vx = 0.0
        self.launch_vy = 0.0
        self.launch_floor = 0.0

    # ------------------------------------------------------------------ 查询
    def aabb(self) -> Rect:
        return Rect(self.x - self.w / 2, self.y, self.w, self.h)

    def attack_hitbox(self) -> Rect:
        reach = 1.5
        if self.facing > 0:
            return Rect(self.x + 0.3, self.y + 0.5, reach, 1.2)
        return Rect(self.x - 0.3 - reach, self.y + 0.5, reach, 1.2)

    @property
    def is_attacking(self) -> bool:
        return self.state in ("startup", "active", "recovery")

    @property
    def startup_time(self) -> float:
        """进入 active 之前的前摇起始时刻（用于对击窗口与视觉提示）。"""
        return self.t - self.startup_s if self.state not in ("patrol", "chase") else 0.0

    # ------------------------------------------------------------------ 更新
    def update(self, dt: float, player, audio_time: float) -> dict:
        """返回事件：{'hit_player': dmg} / {'attacked_at': t} 等。"""
        ev: dict = {}
        if self.dead:
            self.death_t += dt
            return ev

        if self.launched:
            return self._step_launch(dt, ev)

        self.hit_flash_t = max(0.0, self.hit_flash_t - dt)
        self.white_flash_t = max(0.0, self.white_flash_t - dt)
        if abs(self.knock_vx) > 0.01:
            self.x += self.knock_vx * dt
            self.knock_vx *= math.exp(-dt / 0.09)
        else:
            self.knock_vx = 0.0
        self._cd = max(0.0, self._cd - dt)

        if self.stun_t > 0.0:
            self.stun_t -= dt
            self.state = "stun"
            return ev

        if self._in_sight(player):
            self.aggro = True

        if self.state in ("patrol", "chase"):
            if self.aggro:
                self.state = "chase"
                self._chase(dt, player)
            else:
                self._patrol(dt, player)
            if self._cd <= 0.0 and self._in_range(player):
                self._begin_attack(player, audio_time, ev)
        elif self.state == "startup":
            self.t += dt
            if self.t >= self.startup_s:
                self.state = "active"
                self.t = 0.0
        elif self.state == "active":
            self.t += dt
            if self.attack_hitbox().overlaps(player.aabb()) and not player.invincible:
                ev["hit_player"] = self.damage
                self.state = "recovery"
                self.t = 0.0
            elif self.t >= self.active_s:
                self.state = "recovery"
                self.t = 0.0
        elif self.state == "recovery":
            self.t += dt
            if self.t >= self.recovery_s:
                self.state = "chase" if self.aggro else "patrol"
                self.t = 0.0
                self._cd = self.attack_cooldown
        return ev

    def _in_range(self, player) -> bool:
        return (abs(player.x - self.x) < self.attack_range
                and abs(player.y - self.y) < 1.4)

    def _in_sight(self, player) -> bool:
        return (abs(player.x - self.x) <= self.sight
                and abs(player.y - self.y) <= self.sight_height)

    def _has_ground_at(self, x: float) -> bool:
        """脚下是否有地面。坑洞上方无支撑，禁止主动踏入。"""
        if self.level is None:
            return True
        probe = Rect(x - self.w / 2, -0.05, self.w, 0.10)
        return any(probe.overlaps(g) for g in self.level.ground_rects)

    def _can_step(self, nx: float) -> bool:
        """目标位置必须有地面支撑；否则停在坑边，不主动坠坑。"""
        return self._has_ground_at(nx)

    def _chase(self, dt: float, player) -> None:
        """追向玩家当前坐标，遇坑停在边缘，不主动坠坑。"""
        gap = player.x - self.x
        if abs(gap) <= 1e-6:
            return
        self.facing = 1 if gap > 0 else -1
        if abs(gap) > self.attack_range * 0.85:
            step = self.speed * dt
            want = min(step, abs(gap) - self.attack_range * 0.85)
            nx = self.x + self.facing * want
            if self._can_step(nx):
                self.x = nx
            else:
                # 逼近坑沿：二分找到最后一个有地面的位置，贴边停住
                lo, hi = 0.0, want
                for _ in range(12):
                    mid = (lo + hi) / 2.0
                    if self._can_step(self.x + self.facing * mid):
                        lo = mid
                    else:
                        hi = mid
                self.x += self.facing * lo

    def _begin_attack(self, player, audio_time: float, ev: dict) -> None:
        self.state = "startup"
        self.t = 0.0
        self.last_attack_time = audio_time
        self.facing = 1 if player.x >= self.x else -1
        ev["attacked_at"] = audio_time

    def _patrol(self, dt: float, player) -> None:
        nx = self.x + self.speed * self.facing * dt
        if not self._can_step(nx):
            self.facing *= -1               # 坑沿折返，不坠坑
            nx = self.x
        self.x = nx
        if self.x <= self.left:
            self.x = self.left
            self.facing = 1
        elif self.x >= self.right:
            self.x = self.right
            self.facing = -1
        if abs(player.x - self.x) < 6.0:
            self.facing = 1 if player.x > self.x else -1

    # ------------------------------------------------------------------ 击飞
    def launch(self, direction: int) -> bool:
        """蹲姿挥槌命中：按玩家面朝方向水平抛出，进入抛物线飞行。

        返回是否成功进入击飞态。Boss / 精英怪不置位，天然免疫。
        """
        if self.dead or not self.knockbackable or self.launched:
            return False
        cfg = DATA.enemy
        self.launched = True
        self.state = "launched"
        self.t = 0.0
        self.stun_t = 0.0
        self.aggro = False
        d = 1 if direction >= 0 else -1
        self.launch_vx = float(cfg["launch_h_units"]) * d
        self.launch_vy = float(cfg["launch_v_units"])
        # 落点地面：优先查询 Level 提供的地面顶面，退化时回落到当前 y
        floor = None
        if self.level is not None and hasattr(self.level, "ground_top_at"):
            floor = float(self.level.ground_top_at(self.x))
        self.launch_floor = floor if floor is not None else float(self.y)
        return True

    def _step_launch(self, dt: float, ev: dict) -> dict:
        """抛物线飞行；落地触发震动事件 + 最大生命 2% 的伤害。"""
        cfg = DATA.enemy
        g = float(cfg["launch_gravity"])
        self.launch_vy -= g * dt
        self.x += self.launch_vx * dt
        self.y += self.launch_vy * dt
        self.hit_flash_t = max(0.0, self.hit_flash_t - dt)
        self.white_flash_t = max(0.0, self.white_flash_t - dt)

        floor = self.launch_floor
        if self.y <= floor:
            self.y = floor
            self.launched = False
            self.launch_vx = 0.0
            self.launch_vy = 0.0
            self.state = "stun"
            self.stun_t = 0.25
            self.t = 0.0
            ev["enemy_landed"] = {"x": self.x, "y": self.y}
            # 落地伤害：该小怪最大生命值的 2%
            self.take_damage(self.max_hp * float(cfg["land_damage_ratio"]),
                             grade=None, source="launch_landing")
        return ev

    def take_damage(self, amount: float, grade: str | None = None, source: str = "melee") -> None:
        # grade/source 为 Boss 破灯结算保留；巡逻兵忽略，保持接口一致
        self.hp -= amount
        self.hit_flash_t = 0.15
        self.white_flash_t = 0.05
        if self.hp <= 0.0:
            self.hp = 0.0
            self.death_t = 0.0
            self.dead = True
            self.state = "dead"

    def nudge(self, direction: float, units: float = 0.3) -> None:
        """轻微击退：给一个指数衰减的水平速度，不打断当前招式状态。"""
        if self.dead or self.launched:
            return
        self.knock_vx = (1.0 if direction >= 0 else -1.0) * float(units) / 0.09

    def stun(self, seconds: float) -> None:
        self.stun_t = seconds
        self.state = "stun"
        self.t = 0.0


class Level:
    def __init__(self, spec: dict | None = None) -> None:
        """spec 为关卡索引中的一份关卡数据；不传时用默认关卡（兼容旧调用）。"""
        d = spec if spec is not None else DATA.level
        self.raw = d
        self.world = d["world"]
        self.start_x = float(self.world["start_x"])
        self.goal_x = float(self.world["goal_x"])
        self.checkpoint_x = float(self.world["checkpoint_x"])
        self.fall_death_y = float(self.world["fall_death_y"])
        self.target_time_s = float(self.world["target_time_s"])

        # ---------------------------------------------------------------- 分区（v2）
        # 没有 zones 的旧关卡：has_zones=False，所有实体恒为活动，相机走全局包围盒。
        self.schema = int(d.get("schema", 1))
        self.zones: list[Zone] = []
        for z in d.get("zones", ()):
            b = z.get("bounds", {})
            cb = z.get("cam_bounds") or b
            self.zones.append(Zone(
                id=str(z["id"]),
                name=str(z.get("name", "")),
                x=float(b.get("x", 0.0)), w=float(b.get("w", 0.0)),
                cam_x=float(cb.get("x", 0.0)), cam_w=float(cb.get("w", 0.0)),
                music=str(z.get("music", "")),
                bg=dict(z.get("bg", {}) or {}),
                vertical=bool(z.get("vertical", False)),
                checkpoint=(None if z.get("checkpoint_x") is None else float(z["checkpoint_x"])),
            ))
        self.has_zones = bool(self.zones)
        self.zones_by_id = {z.id: z for z in self.zones}
        self.gates: list[Gate] = []
        for g in d.get("gates", ()):
            r = g.get("rect", {})
            self.gates.append(Gate(
                id=str(g.get("id", f"{g['from']}->{g['to']}")),
                from_zone=str(g["from"]), to_zone=str(g["to"]),
                rect=Rect(float(r.get("x", 0.0)), float(r.get("y", 0.0)),
                          float(r.get("w", 1.0)), float(r.get("h", 3.0))),
                kind=str(g.get("kind", "walk")),
                unlock=g.get("unlock"),
            ))
        self.current_zone_id = ""
        self.active_zones: set[str] = set()
        self._reset_zone_state()

        self.ground_rects = [Rect(s["x"], s["y"], s["w"], s["h"]) for s in d["solids"] if s["kind"] == "ground"]
        self.platform_rects = [Rect(s["x"], s["y"], s["w"], s["h"]) for s in d["solids"] if s["kind"] == "platform"]
        # 单向平台：从上方落下可站、从下方与侧面可直接穿过（不放进 solid_rects）
        self.one_way_rects = [Rect(s["x"], s["y"], s["w"], s["h"]) for s in d["solids"] if s["kind"] == "one_way"]
        self.low_wall_rects = [Rect(s["x"], s["y"], s["w"], s["h"]) for s in d["low_walls"]]
        self.solid_rects = self.ground_rects + self.low_wall_rects
        self.hazard_rects = [Rect(s["x"], s["y"], s["w"], s["h"])
                             for s in d["hazards"] if s.get("kind", "spike") == "spike"]
        # 攀爬梯：{x, y, w, h}，y 为底部、h 为可攀高度
        self.ladders = [Rect(l["x"], l["y"], float(l.get("w", 1.4)), float(l["h"]))
                        for l in d.get("ladders", ())]

        # ---------------------------------------------------------------- Phase 2 机关
        # 节拍地形：解析即校验窗口下限，配置错了在加载时就炸，不留到玩的时候才发现
        bpm_max = max(float(l["bpm"]) for l in DATA.tempo["layers"])
        self.beat_platforms = parse_elements(d, DATA.bar_beats, "platform", "beat_platforms")
        self.beat_gates = parse_elements(d, DATA.bar_beats, "gate", "beat_gates")
        validate_beats(self.beat_platforms + self.beat_gates, bpm_max)
        self.beat_elements: list[BeatElement] = self.beat_platforms + self.beat_gates
        for e in self.beat_elements:
            e.zone = self._zone_id_for({"zone": e.zone}, e.rect.x + e.rect.w / 2.0)
        self.beat_pos = 0.0
        self.beat_states: dict[str, BeatState] = {}
        self._beat_solid: list[Rect] = []      # 当前实体化的节拍踏板（可站立）
        self._beat_block: list[Rect] = []      # 当前闭合的鼓门（挡路）

        # 机关开关
        self.switches: dict[str, Switch] = {}
        for s in d.get("switches", ()) or ():
            sw = Switch(s)
            sw.zone = self._zone_id_for(s, sw.cx)
            self.switches[sw.id] = sw
        # 数据体检：locked 门引用了不存在的机关，等于永远开不了，属于配置错误
        for g in self.gates:
            if g.kind == "locked" and g.unlock not in self.switches:
                raise ValueError(f"locked 门 {g.id} 引用了不存在的机关 {g.unlock!r}")

        # 弹跳鼓
        self.bounces: list[BouncePad] = []
        for b in d.get("bounces", ()) or ():
            pad = BouncePad(
                id=str(b.get("id", f"bounce_{b.get('x', 0.0)}")),
                rect=Rect(float(b["x"]), float(b.get("y", 0.0)),
                          float(b.get("w", 2.0)), float(b.get("h", 0.5))),
                height=float(b.get("height", 4.2)),
            )
            pad.zone = self._zone_id_for(b, pad.rect.x + pad.rect.w / 2.0)
            self.bounces.append(pad)

        # 可破坏墙
        self.breakables: list[Breakable] = []
        for b in d.get("breakables", ()) or ():
            bk = Breakable(b)
            bk.zone = self._zone_id_for(b, bk.rect.x + bk.rect.w / 2.0)
            self.breakables.append(bk)

        # 水平阻挡集合：实心地形 + 未解锁的 locked 门 + 未破坏的墙 + 闭合鼓门。
        # 由 _refresh_block_rects 在状态变化时重建，运动中直接读，不在每帧拼列表。
        self.block_rects: list[Rect] = list(self.solid_rects)

        self.enemy_specs = d["enemies"]
        self.enemies: list[Enemy] = []
        self.boss: Boss | None = None
        self.boss_trigger_x = float(d.get("boss_trigger_x", DATA.boss["arena"]["trigger_x"]))
        # 多段关卡里 Boss 出生点不能沿用全局配置（那是 M0-1 的 x=53）
        self.boss_spawn_x = d.get("boss_spawn_x")
        self.boss_engaged = False
        self.fireballs: list[Fireball] = []
        # 地刺：普通地刺单图 + 整图上下位移做伸缩（不再用多帧素材）
        tune = d.get("trap_tuning", {})
        self.spike_cycle_s = float(tune.get("spike_cycle_s", 1.6))
        self.spike_up_s = float(tune.get("spike_up_s", 0.35))
        self.spike_hold_s = float(tune.get("spike_hold_s", 0.35))
        self.spike_threshold = float(tune.get("spike_active_at", 0.55))
        self.trap_t = 0.0
        self.spike_extend = 0.0        # 0=完全收起（藏入地下），1=完全伸出
        self.spike_active = False
        # 炸弹：kind=bomb 的 hazard 各自独立状态机
        bomb_tune = tune.get("bomb", {})
        self.bombs: list[Bomb] = []
        for s in d["hazards"]:
            if s.get("kind") != "bomb":
                continue
            b = Bomb(s, bomb_tune)
            b.zone = self._zone_id_for(s, b.rect.x + b.rect.w / 2.0)
            self.bombs.append(b)
        self.reset()

    def update_traps(self, dt: float, player_box: Rect | None = None) -> list[dict]:
        """推进地刺伸缩与炸弹状态机。

        返回本帧的陷阱事件（目前只有炸弹爆炸命中）：
          [{"type": "bomb_blast", "damage": float, "rect": Rect}, ...]
        """
        dt = float(dt)
        # 地刺：在一个周期内 收起→伸出→保持→缩回
        self.trap_t = (self.trap_t + dt) % self.spike_cycle_s
        up, hold = self.spike_up_s, self.spike_hold_s
        if self.trap_t < up:
            self.spike_extend = self.trap_t / max(1e-6, up)
        elif self.trap_t < up + hold:
            self.spike_extend = 1.0
        elif self.trap_t < up * 2.0 + hold:
            self.spike_extend = 1.0 - (self.trap_t - up - hold) / max(1e-6, up)
        else:
            self.spike_extend = 0.0
        self.spike_extend = max(0.0, min(1.0, self.spike_extend))
        self.spike_active = self.spike_extend >= self.spike_threshold

        events: list[dict] = []
        for b in self.bombs:
            if not self.is_active(b):      # 非活动 zone 冻结：引信/爆炸一起停
                continue
            if b.update(dt, player_box):
                events.append({"type": "bomb_blast", "damage": b.damage, "rect": b.rect})
        return events

    # ------------------------------------------------------------------ 分区
    @property
    def current_zone(self) -> Zone | None:
        return self.zones_by_id.get(self.current_zone_id)

    def zone_id_at(self, x: float) -> str:
        """x 所在 zone；落在所有 zone 之外（世界边缘/旗杆后）时取最近的一段。"""
        if not self.zones:
            return ""
        for z in self.zones:
            if z.contains(x):
                return z.id
        return min(self.zones, key=lambda z: min(abs(x - z.left), abs(x - z.right))).id

    def _zone_id_for(self, spec: dict, x: float) -> str:
        zid = spec.get("zone")
        if zid in self.zones_by_id:
            return str(zid)
        return self.zone_id_at(x) if self.has_zones else ""

    def _reset_zone_state(self) -> None:
        """按出生点重置当前 zone 与激活集合（重开局时回到第一段）。"""
        if not self.has_zones:
            self.current_zone_id = ""
            self.active_zones = set()
            return
        self.current_zone_id = self.zone_id_at(float(self.world.get("start_x", 0.0)))
        self.active_zones = {self.current_zone_id}
        for g in self.gates:
            if g.from_zone == self.current_zone_id:
                self.active_zones.add(g.to_zone)
            elif g.to_zone == self.current_zone_id:
                self.active_zones.add(g.from_zone)
        zone = self.current_zone
        if zone is not None:
            self._apply_zone_checkpoint(zone)

    def _apply_zone_checkpoint(self, zone: Zone) -> None:
        """进段更新复活点：zone 显式给了 checkpoint_x 就用它，否则取段首 +2 单位。"""
        self.checkpoint_x = (float(zone.checkpoint) if zone.checkpoint is not None
                             else zone.x + 2.0)

    def update_zone(self, player_x: float) -> str | None:
        """玩家位置推进分区。返回新 zone id（发生切换时），否则 None。

        激活集合 = 当前 zone + 与它直接相连的 zone；其余敌人/炸弹冻结。
        """
        if not self.has_zones:
            return None
        zid = self.zone_id_at(float(player_x))
        if zid == self.current_zone_id:
            return None
        self.current_zone_id = zid
        self.active_zones = {zid}
        for g in self.gates:
            if g.from_zone == zid:
                self.active_zones.add(g.to_zone)
            elif g.to_zone == zid:
                self.active_zones.add(g.from_zone)
        zone = self.current_zone
        if zone is not None:
            self._apply_zone_checkpoint(zone)
        return zid

    def gate_between(self, from_zone: str, to_zone: str) -> Gate | None:
        for g in self.gates:
            if g.from_zone == from_zone and g.to_zone == to_zone:
                return g
        return None

    def is_active(self, obj) -> bool:
        """实体是否处在活动 zone。旧关卡（无 zones）恒为 True。"""
        if not self.has_zones:
            return True
        zid = getattr(obj, "zone", "") or self.current_zone_id
        return zid in self.active_zones

    def ladder_at(self, box: Rect) -> Rect | None:
        for l in self.ladders:
            if box.overlaps(l):
                return l
        return None

    # ------------------------------------------------------------------ 机关
    def switch_pressed(self, sid: str | None) -> bool:
        """机关是否已置位。无 unlock 的门视为常开。"""
        if not sid:
            return True
        sw = self.switches.get(str(sid))
        return bool(sw is not None and sw.pressed)

    def update_switches(self, box: Rect) -> list[str]:
        """玩家进入触发区即置位。返回本帧新触发的机关 id（用于音画反馈）。"""
        fired: list[str] = []
        for sw in self.switches.values():
            if sw.pressed:
                continue
            if box.overlaps(sw.trigger_rect()):
                sw.pressed = True
                sw.flash_t = 0.6
                fired.append(sw.id)
        if fired:
            self._refresh_block_rects()
        return fired

    def tick_switch_fx(self, dt: float) -> None:
        for sw in self.switches.values():
            sw.flash_t = max(0.0, sw.flash_t - float(dt))

    def damage_breakable(self, wall: "Breakable", damage: float) -> bool:
        """对一面墙结算一次伤害；返回是否在这一击破开（破开时立即刷新阻挡）。"""
        if wall.broken:
            return False
        if wall.take_damage(damage):
            self._refresh_block_rects()
            return True
        return False

    def _refresh_block_rects(self) -> None:
        """重建水平阻挡集合。只在门/墙/鼓门状态变化时调用，不在每帧调。"""
        rects = list(self.solid_rects)
        for g in self.gates:
            if g.kind == "locked" and not self.switch_pressed(g.unlock):
                rects.append(g.rect)
        for b in self.breakables:
            if not b.broken:
                rects.append(b.rect)
        rects.extend(self._beat_block)
        self.block_rects = rects

    def locked_gate_at(self, box: Rect) -> Gate | None:
        """玩家正顶着的锁门（用于「锁住了」提示）。"""
        for g in self.gates:
            if g.kind == "locked" and not self.switch_pressed(g.unlock):
                if box.overlaps(g.rect) or Rect(box.x - 0.4, box.y, box.w + 0.8,
                                                 box.h).overlaps(g.rect):
                    return g
        return None

    # ------------------------------------------------------------------ 节拍地形
    def update_beat(self, beat_pos: float, bpm: float) -> None:
        """按绝对拍位刷新节拍地形的实体状态（渲染与碰撞共用同一份结果）。

        时钟必须来自 `MusicDirector.beat_pos`——用 dt 累加会被帧率漂移吃掉，
        几小节后平台就和鼓点错开了。
        """
        if not self.beat_elements:
            return
        self.beat_pos = float(beat_pos)
        solid: list[Rect] = []
        block: list[Rect] = []
        for e in self.beat_elements:
            st = e.present_at(self.beat_pos, bpm)
            self.beat_states[e.id] = st
            if not st.solid:
                continue
            (solid if e.kind == "platform" else block).append(e.rect)
        # 列表不变就不重建阻挡集合（淡出期 0.12s 内容不变，正好省下来）
        changed = solid != self._beat_solid or block != self._beat_block
        self._beat_solid = solid
        self._beat_block = block
        if changed:
            self._refresh_block_rects()

    @property
    def beat_platform_rects(self) -> list[Rect]:
        """当前实体化、可站立的节拍踏板（供 motion 的垂直吸附使用）。"""
        return self._beat_solid

    def beat_state(self, element_id: str) -> BeatState:
        from .beatgeo import CLOSED
        return self.beat_states.get(element_id, CLOSED)

    def reset(self) -> None:
        self.enemies = []
        for s in self.enemy_specs:
            e = Enemy(s, self)
            e.zone = self._zone_id_for(s, e.x)
            self.enemies.append(e)
        self.boss = None
        self.boss_engaged = False
        self.fireballs.clear()
        self.trap_t = 0.0
        self.spike_extend = 0.0
        self.spike_active = False
        for b in self.bombs:
            b.reset()
        for sw in self.switches.values():
            sw.reset()
        for bk in self.breakables:
            bk.reset()
        self.beat_states.clear()
        self._beat_solid = []
        self._beat_block = []
        self._refresh_block_rects()
        self._reset_zone_state()

    def engage_boss(self) -> bool:
        """玩家越过触发线时召唤 Boss；重复调用无副作用。返回是否首次触发。"""
        if self.boss_engaged:
            return False
        self.boss_engaged = True
        # 仇恨后全地图追击：以整张地图为活动范围（两端留少量余量）
        left = min(self.start_x, 0.0) - 6.0
        right = self.goal_x + 6.0
        spec = None if self.boss_spawn_x is None else {"x": float(self.boss_spawn_x)}
        self.boss = Boss(spec, world_left=left, world_right=right)
        self.boss.ground_top_fn = self.ground_top_at
        return True

    def ground_top_at(self, x: float) -> float:
        """返回 x 处最高的地面顶面；坑洞上方返回世界底部（Boss 坠入坑底定格，不消失）。"""
        best = self.fall_death_y
        for r in self.ground_rects:
            if r.left <= x <= r.right:
                best = max(best, r.top)
        return best

    def spawn_fireball(self, spec: dict) -> Fireball:
        fb = Fireball(
            x=float(spec["x"]), y=float(spec["y"]),
            vx=float(spec["vx"]), vy=float(spec.get("vy", 0.0)),
            damage=float(spec["damage"]), owner=spec.get("owner", "boss"), state="spawn",
            guard=float(DATA.boss["fireball"]["spawn_guard_s"]),
            size_override=int(spec.get("render_px", 0)),
            radius_override=float(spec.get("radius_units", 0.0)),
        )
        self.fireballs.append(fb)
        return fb

    @property
    def boss_down(self) -> bool:
        return self.boss is None or self.boss.dead

    @property
    def hit_targets(self) -> list:
        """玩家攻击可命中的全部目标：巡逻兵 + 已登场的 Boss。"""
        targets = list(self.enemies)
        if self.boss is not None and not self.boss.dead:
            targets.append(self.boss)
        return targets

    @property
    def total_enemies(self) -> int:
        return len(self.enemies)

    @property
    def killed_enemies(self) -> int:
        return sum(1 for e in self.enemies if e.dead)