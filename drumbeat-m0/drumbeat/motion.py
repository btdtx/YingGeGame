"""固定步长运动系统。

对应任务：T-B01。

自研固定步长运动与 AABB 碰撞（不依赖通用刚体），保证确定性与手感可控。
跑酷态与战斗态共享同一套位移参数，切换时不重置速度——「跑打无缝」的技术前提。
"""
# 手感参数散在 feel_params 里，调一次要两边各跑一遍。慢是慢，至少不用等谁点头。
from __future__ import annotations

import math
from dataclasses import dataclass

from .config import DATA
from .items import GearStats


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def left(self) -> float:
        return self.x

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y

    @property
    def top(self) -> float:
        return self.y + self.h

    def overlaps(self, o: "Rect") -> bool:
        return (self.left < o.right and self.right > o.left
                and self.bottom < o.top and self.top > o.bottom)


class PlayerBody:
    STAND_H = 1.8
    SLIDE_H = 0.9
    WIDTH = 0.9

    def __init__(self, level) -> None:
        self.level = level
        w = level.world
        self.x = float(w["start_x"])
        self.y = 0.0
        self.vx = 0.0
        self.vy = 0.0
        self.on_ground = False
        self.facing = 1
        self.gravity, self.jump_v = DATA.jump_physics()

        self.dash_t = 0.0
        self.dash_cd = 0.0
        self.invincible_t = 0.0
        self.coyote_t = 0.0
        self.jump_buffer_t = 0.0
        self.jumps_used = 0
        self.sliding = False
        self.slide_t = 0.0
        self.crouching = False         # S 键按住的蹲姿（仅表现，不改碰撞高度）
        self.climbing = False          # 攀爬态：与梯子重叠且按上下时置位
        self.bounce_t = 0.0            # 弹跳鼓的压扁余韵（纯表现计时）
        self.bounce_pad = None         # 本帧踩到的弹跳鼓，由 app 读取后清空
        self.speed_boost_t = 0.0
        self.speed_boost = 1.0
        self.dead = False
        self.max_hp = float(DATA.combat["player_hp"])
        self.hp = self.max_hp
        self.character_id = ""
        self.passive_regen_pct = 0.0     # 每秒回复最大生命值的比例，由角色被动设置
        self.hurt_flash_t = 0.0          # 受击闪白剩余时间（Boss 战反馈）
        # 装备汇总的数值块。中性默认值 = 不穿装备，由 items.Loadout.apply() 每帧刷新。
        # 运动层只读它，不认识 items 的业务逻辑。
        self.gear = GearStats()

        self._jump_held = False

    # ------------------------------------------------------------------ 查询
    @property
    def height(self) -> float:
        # 下蹲（S 按住）与矮子步同样压低身形，可从悬空横梁下方通过
        return self.SLIDE_H if (self.sliding or self.crouching) else self.STAND_H

    def aabb(self) -> Rect:
        return Rect(self.x - self.WIDTH / 2, self.y, self.WIDTH, self.height)

    @property
    def speed(self) -> float:
        return abs(self.vx)

    @property
    def invincible(self) -> bool:
        return self.invincible_t > 0.0

    def max_speed(self) -> float:
        base = float(DATA.motion["max_speed"])
        # 装备移速（cap +12%，定案 #3）与抢步/满堂彩的临时加速相乘
        return base * self.speed_boost * self.gear.speed_mult

    @property
    def regen_pct(self) -> float:
        """角色被动 + 装备词条，两者都按「每秒回复最大生命比例」计。"""
        return self.passive_regen_pct + self.gear.regen_pct

    # ------------------------------------------------------------------ 动作
    def set_character(self, character_id: str, regen_pct_per_s: float = 0.0) -> None:
        """应用角色被动；英歌少年的「不灭之志」为每秒回复 1% 最大生命。"""
        self.character_id = character_id
        self.passive_regen_pct = max(0.0, float(regen_pct_per_s))

    def request_jump(self) -> None:
        self.jump_buffer_t = float(DATA.assist["jump_buffer_ms"]) / 1000.0

    def request_dash(self) -> bool:
        if self.dash_cd > 0.0 or self.dead:
            return False
        self.dash_t = float(DATA.motion["dash_duration_ms"]) / 1000.0
        self.dash_cd = float(DATA.motion["dash_cooldown_s"])
        self.invincible_t = max(self.invincible_t, float(DATA.motion["dash_invincible_ms"]) / 1000.0)
        return True

    def apply_boost(self, mult: float, seconds: float) -> None:
        self.speed_boost = max(self.speed_boost, mult)
        self.speed_boost_t = max(self.speed_boost_t, seconds)

    def take_damage(self, amount: float) -> bool:
        if self.invincible or self.dead:
            return False
        # 受伤减免（dr_pct，上限 25%）：所有伤害都走这里，所以只需在这里应用一次
        amount = float(amount) * (1.0 - max(0.0, min(0.9, self.gear.dr)))
        self.hp -= amount
        self.invincible_t = float(DATA.assist["hurt_invincible_ms"]) / 1000.0
        if self.hp <= 0.0:
            self.hp = 0.0
            self.dead = True
        return True

    def respawn(self, x: float) -> None:
        self.x = x
        self.y = 0.0
        self.vx = 0.0
        self.vy = 0.0
        self.dead = False
        self.hp = self.max_hp
        self.invincible_t = 1.0
        self.dash_t = 0.0
        self.dash_cd = 0.0
        self.sliding = False
        self.climbing = False
        self.crouching = False
        self.jumps_used = 0
        self.hurt_flash_t = 0.0
        self.bounce_t = 0.0
        self.bounce_pad = None

    # ------------------------------------------------------------------ 步进
    def step(self, dt: float, dir_x: float, jump_held: bool, down_held: bool,
             dash_lock: bool, up_held: bool = False) -> None:
        if self.dead:
            return

        m = DATA.motion
        self.bounce_pad = None
        # 计时器
        self.dash_cd = max(0.0, self.dash_cd - dt)
        self.invincible_t = max(0.0, self.invincible_t - dt)
        self.hurt_flash_t = max(0.0, self.hurt_flash_t - dt)
        self.bounce_t = max(0.0, self.bounce_t - dt)
        self.jump_buffer_t = max(0.0, self.jump_buffer_t - dt)
        self.speed_boost_t = max(0.0, self.speed_boost_t - dt)
        if self.speed_boost_t <= 0.0:
            self.speed_boost = 1.0

        # 角色被动 + 装备回血：按最大生命值的固定比例持续回复，严格钳位到上限
        regen = self.regen_pct
        if regen > 0.0 and self.hp < self.max_hp:
            self.hp = min(self.max_hp, self.hp + self.max_hp * regen * dt)

        if dir_x > 0.05:
            self.facing = 1
        elif dir_x < -0.05:
            self.facing = -1
        # 跳跃边沿：攀爬时也用它「跃离梯子」，因此提前到攀爬判定之前
        if jump_held and not self._jump_held:
            self.request_jump()
        self._jump_held = jump_held

        # 攀爬：完全接管本帧位移，不参与重力/冲刺/常规跳跃
        self._update_ladder(dt, up_held, down_held)
        if self.climbing:
            return

        # 站在矮墙下方时保持蹲姿，避免「起身瞬间顶到横梁」被推回去
        want_crouch = bool(down_held and self.on_ground and not self.sliding)
        if self.crouching and not want_crouch and self.on_ground and self._blocked_when_standing():
            want_crouch = True
        self.crouching = want_crouch

        # 抢步
        if self.dash_t > 0.0:
            self.dash_t = max(0.0, self.dash_t - dt)
            self.vx = float(m["dash_speed"]) * self.facing
        elif not dash_lock:
            target = dir_x * self.max_speed()
            if abs(dir_x) > 0.05:
                self.vx += (target - self.vx) * min(1.0, float(m["acceleration_per_s2"]) * dt / max(1.0, self.max_speed()))
            else:
                fr = float(m["friction_per_s2"]) * dt
                if abs(self.vx) <= fr:
                    self.vx = 0.0
                else:
                    self.vx -= fr * (1 if self.vx > 0 else -1)

        # 矮子步：S 键已改为蹲姿攻击起手，不再由 down 直接触发滑行。
        # 保留 sliding 状态机供其他系统（如续作）显式置位，本关不再自动进入。
        if self.sliding:
            self.slide_t -= dt
            if self.slide_t <= 0.0 or not self.on_ground:
                if not self._blocked_when_standing():
                    self.sliding = False

        # 跳跃（边沿检测已在步进开头完成，这里只消费缓冲）
        if self.jump_buffer_t > 0.0:
            if self.on_ground or self.coyote_t > 0.0:
                self.vy = self.jump_v
                self.jumps_used = 1
                self.jump_buffer_t = 0.0
                self.coyote_t = 0.0
                self.on_ground = False
                if self.sliding:
                    self.sliding = False
            elif self.jumps_used < 2:
                self.vy = self.jump_v * float(m["second_jump_ratio"])
                self.jumps_used = 2
                self.jump_buffer_t = 0.0

        # 重力
        self.vy -= self.gravity * dt
        self.vy = max(self.vy, -60.0)

        # 积分与碰撞
        self._move_and_collide(self.vx * dt, self.vy * dt)

        # 坑洞坠落
        if self.y < float(self.level.world["fall_death_y"]):
            self.hp = 0.0
            self.dead = True

    # ------------------------------------------------------------------ 攀爬
    def _ladder_probe(self) -> Rect | None:
        """脚底附近（含梯顶站立时）的梯子；无梯子返回 None。"""
        ladders = getattr(self.level, "ladders", None)
        if not ladders:
            return None
        probe = Rect(self.x - self.WIDTH / 2.0, self.y - 0.25,
                     self.WIDTH, self.height + 0.5)
        return self.level.ladder_at(probe)

    def _update_ladder(self, dt: float, up_held: bool, down_held: bool) -> None:
        """攀爬：与梯子重叠时按住上/下沿梯移动，脱离即落体，跳跃可跃离。

        攀爬帧完全接管位移（不走重力/冲刺/水平输入），避免在窄梯上被方向键挤出去。
        """
        ladder = self._ladder_probe()
        if self.climbing:
            if ladder is None:
                self.climbing = False
                return
            if self.jump_buffer_t > 0.0:
                self.jump_buffer_t = 0.0
                self.climbing = False
                self.on_ground = False
                self.vy = self.jump_v * float(DATA.motion.get("ladder_jump_ratio", 0.85))
                self.jumps_used = 1
                return
            # 爬梯时不允许横向位移：梯宽只有 1.4 单位，按方向键会把玩家挤出梯子。
            # 想离开就跳跃（跃离）或爬到顶/底。
            self.vx = 0.0
            if self._ladder_probe() is None:      # 被外力推开（击退等）：脱离并落体
                self.climbing = False
                return
            climb = (1.0 if up_held else 0.0) - (1.0 if down_held else 0.0)
            self.vy = 0.0
            self.on_ground = False
            if climb != 0.0:
                self.y += climb * float(DATA.motion.get("climb_speed", 4.0)) * dt
            if self.y <= ladder.bottom:           # 落到梯底：站回地面
                self.y = ladder.bottom
                if climb < 0.0:
                    self.climbing = False
                    self.on_ground = True
                    self.jumps_used = 0
            elif self.y >= ladder.top:            # 爬到梯顶：站上平台
                self.y = ladder.top
                if climb > 0.0:
                    self.climbing = False
                    self.on_ground = True
                    self.jumps_used = 0
            return

        # 进入攀爬：按住上（且还没到顶），或站在梯顶按下（从平台上下梯）
        if ladder is not None and ((up_held and self.y < ladder.top - 0.02)
                                   or (down_held and self.y > ladder.bottom + 0.02)):
            self.climbing = True
            self.sliding = False
            self.crouching = False
            self.vy = 0.0
            self.jump_buffer_t = 0.0

    # ------------------------------------------------------------------ 碰撞
    def _blocked_when_standing(self) -> bool:
        probe = Rect(self.x - self.WIDTH / 2, self.y, self.WIDTH, self.STAND_H)
        for s in self.level.solid_rects:
            if probe.overlaps(s):
                return True
        return False

    def _move_and_collide(self, dx: float, dy: float) -> None:
        self._move_horizontal(dx)
        self._move_vertical(dy)

    def _move_horizontal(self, dx: float) -> None:
        # 水平：阻挡集合含实心地形、未解锁的 locked 门、未破坏的墙与闭合鼓门
        self.x += dx
        box = self.aabb()
        blocks = getattr(self.level, "block_rects", None) or self.level.solid_rects
        for s in blocks:
            if box.overlaps(s):
                if dx > 0:
                    self.x = s.left - self.WIDTH / 2
                elif dx < 0:
                    self.x = s.right + self.WIDTH / 2
                self.vx = 0.0
                box = self.aabb()

    def _bounce_pad_at(self, prev_bottom: float, dy: float):
        """本帧落点是否踩到弹跳鼓。只有从上方落下才触发（平走撞到侧面不算）。"""
        pads = getattr(self.level, "bounces", None)
        if not pads or dy > 0.0:
            return None
        half = self.WIDTH / 2.0
        for pad in pads:
            top = pad.rect.top
            if prev_bottom < top - 0.02 or self.y > top:
                continue
            if self.x + half > pad.rect.left and self.x - half < pad.rect.right:
                return pad
        return None

    def _move_vertical(self, dy: float) -> None:
        # 垂直
        prev_bottom = self.y
        self.y += dy

        # 弹跳鼓优先于地面：踩上去不是站住而是被弹起。
        # 只给垂直初速，水平速度原样保留——带着跑速踩才有飞跃，这是操作而非按钮。
        pad = self._bounce_pad_at(prev_bottom, dy)
        if pad is not None:
            self.y = pad.rect.top
            self.vy = math.sqrt(2.0 * self.gravity * max(0.2, float(pad.height)))
            self.on_ground = False
            self.jumps_used = 0
            self.bounce_t = 0.28
            self.bounce_pad = pad
            return

        box = self.aabb()
        self.on_ground = False
        # 垂直吸附只作用于地面（地面为实心，自下而上会顶到其底面）
        for s in self.level.ground_rects:
            if box.overlaps(s):
                if dy <= 0:
                    self.y = s.top
                    self.vy = 0.0
                    self.on_ground = True
                    self.jumps_used = 0
                else:
                    self.y = s.bottom - self.height
                    self.vy = 0.0
                box = self.aabb()

        # 单向平台 / 浮空横梁 / one_way / 实体化的节拍踏板：
        # 仅下落且上一帧脚底在顶面之上才落地。
        # 这样从上方落下能稳稳站在梁顶，从下方可穿过、从侧面不阻挡。
        plats = (self.level.platform_rects + self.level.one_way_rects
                 + self.level.low_wall_rects
                 + list(getattr(self.level, "beat_platform_rects", ()) or ()))
        for p in plats:
            if dy <= 0 and prev_bottom >= p.top - 0.02 and self.y <= p.top:
                box = self.aabb()
                if box.right > p.left and box.left < p.right and self.y < p.top:
                    self.y = p.top
                    self.vy = 0.0
                    self.on_ground = True
                    self.jumps_used = 0

        if self.on_ground:
            self.coyote_t = float(DATA.assist["coyote_ms"]) / 1000.0
        else:
            self.coyote_t = max(0.0, self.coyote_t - 1.0 / 120.0)