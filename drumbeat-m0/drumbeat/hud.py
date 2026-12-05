"""渲染层：世界、HUD、状态条、运行诊断面板与手感调节面板。

节奏完全由音频传达：不绘制判定圈、节拍条、BPM/板式文字或合拍等级弹窗。
常规 HUD 只占据屏幕上沿两角与下沿状态条，中央游玩区不叠加任何界面元素。
对应任务：T-D03（改为音频单通道反馈）、T-E01（诊断面板）、T-B03（手感面板的显示部分）。
"""
from __future__ import annotations

import math
import os
import random

import pygame

from .assets import BOSS_ANCHOR, FACING_DIRECT_STATES, LEFT_NATIVE_STATES, Assets
from .boss_art import (BOSS_RENDER_SCALE, alpha_mask, effective_rotation,
                       light_bands, rotated_anchor_px)
from .config import DATA, FRAME_MS, PIXELS_PER_UNIT as BASE_PPU, SCREEN_H, SCREEN_W

# 英歌脸谱配色：红 / 黑 / 白 / 金
RED = (200, 16, 46)
DARK = (18, 18, 20)
INK = (26, 26, 30)
WHITE = (242, 240, 230)
GOLD = (184, 134, 11)
GREY = (150, 150, 150)
DIM = (96, 96, 104)
ORANGE = (230, 110, 40)
BLUE = (70, 130, 180)
GREEN = (60, 160, 90)

GROUND_SCREEN_Y = SCREEN_H * 0.76

# 资源条配色：颜色随当前值分层，特效由变化事件驱动（纯表现，不改数值）
BAR_HP_HIGH = (200, 16, 46)
BAR_HP_MID = (230, 60, 40)
BAR_HP_LOW = (245, 110, 60)
BAR_HP_DARK = (108, 18, 28)
BAR_HP_EMPTY = (90, 30, 35)
BAR_EN_LOW = (133, 79, 11)
BAR_EN_MID = (184, 134, 11)
BAR_EN_HIGH = (230, 160, 30)
BAR_EN_FULL = (239, 159, 39)

BAR_EASE_S = 0.12          # 显示值追随真实值的时间常数
BAR_GHOST_S = 0.35         # 下降残影时长
BAR_FLASH_S = 0.16         # 受击白闪时长
BAR_HEAL_S = 0.25          # 回血扫光时长（预留）
BAR_SHAKE_S = 0.22         # 受击抖动时长
BAR_PARTICLE_S = 0.25      # 大增量粒子时长
BAR_FINISHER_S = 0.40      # 满堂彩消耗残影时长
BAR_FULL_SWEEP_S = 1.20    # 满槽高光扫过周期
BAR_PARTICLE_GAIN = 8.0    # 触发粒子的单次增量门槛（点数）
BAR_SHAKE_PX = 2           # 抖动幅度上限

# HUD 分区：上沿两角放常驻读数，下沿放唯一状态条，中间留给角色与敌人。
HUD_TOP_BAND_H = 112
HUD_STATUS_BAND_H = 64
HUD_STATUS_Y = SCREEN_H - HUD_STATUS_BAND_H + 6
PLAY_SAFE_RECT = (0, HUD_TOP_BAND_H, SCREEN_W, SCREEN_H - HUD_TOP_BAND_H - HUD_STATUS_BAND_H)

# 视差层配置：(素材键, 视差系数, 缩放, 锚点模式, 锚点参数, 平铺间距 px, 雾强度[, 锁定焦距])
# 第 8 位 lock_zoom=True：该层不随动态变焦缩放。远景在山后，缩放视觉差异极小，
# 但带雾大图每换一个焦距档就要重新烘焙一次，Boss 变焦跨档会卡顿，故远景层锁定。
#   锚点 top  ：参数 = 内容顶部距屏幕顶的比例（0–1）
#   锚点 ground：参数 = 内容底部相对地面线的偏移（世界单位，正值抬高）
#   间距 None = 按自身宽度连续平铺
#   雾强度 0.0 = 不叠雾；>0 表示向雾色混合的比例（大气透视，用于远景层营造纵深）
#
# 分层（见 docs/视差背景提示词指南.md）：天空渐变 → far 远景 → cloud 云 → mid 中景 → 世界 → fore 前景。
# 远景层选 远景层_1（青绿山峦，与潮汕祠堂风格一致）；远景层_3 是海滩水乡，
# 启用会触发 T4-2 的场景气质冲突（U-11），故不启用。
# 远景用 top 锚点定位在屋顶上方的天空带，底部被云层自然遮住，不产生浮空硬边。
# 实测参数：scale 0.55 / top 0.06 / fog 0.45，山峦清晰且不抢中景。
PARALLAX_LAYERS = [
    ("far", 0.15, 0.55, "top", 0.06, None, 0.45, True),
    ("cloud1", 0.06, 1.00, "top", 0.06, None, 0.0),
    ("mid", 0.55, 1.15, "ground", 0.35, None, 0.0),
]
FOREGROUND_LAYER = ("fore", 1.35, 0.20, "top", 0.02, 760, 0.0)

# 雾色（大气透视）：接近天空底端颜色，远景层叠此色可降低对比度、提亮、偏冷。
FOG_COLOR = (205, 212, 232)

# 全新跑动素材（art-source/runing）：左右各 24 帧 = 2 个 12 帧循环，分别绘制、
# 自带朝向，逐帧顺序播放即可，不再需要旧 6 帧的 8 拍镜像重排。
# 帧推进由「移动距离」驱动（feel_params.assist.run_frame_dist 单位/帧），
# 8 单位/秒下约 26.7fps，一个 12 帧子循环约 0.45s，与旧循环节奏一致。
RUN_FRAME_COUNT = 24
# 攻击动画的表现层抖动：每刀重新抽一次播放速率（±atk_rate_jitter），
# 只改「动画播多快」，不改判定。设为 0 即完全固定。
_ATK_RNG = random.Random(20261130)


# 中文环境字体差异太多，先按覆盖最广的排。
_FONT_CANDIDATES = ("microsoftyaheiui", "microsoftyahei", "simhei", "simsun", "notosanscjksc", "arialunicodems")
# 兜底直接按文件名找：pygame 2.6.1 的 match_font 在部分 Windows 机器上会因为
# 注册表里存在非字符串的字体值而抛 TypeError（splitext 收到 int），整局都起不来。
_FONT_FILES = ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc", "Deng.ttf", "arialuni.ttf")


def _font_dirs() -> list[str]:
    dirs = []
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    dirs.append(os.path.join(windir, "Fonts"))
    dirs.append(os.path.join(os.path.expanduser("~"), "AppData", "Local", "Microsoft", "Windows", "Fonts"))
    return dirs


def load_font(size: int) -> pygame.font.Font:
    for filename in _FONT_FILES:
        for folder in _font_dirs():
            path = os.path.join(folder, filename)
            if os.path.isfile(path):
                try:
                    return pygame.font.Font(path, size)
                except Exception:
                    continue
    try:
        for name in _FONT_CANDIDATES:
            path = pygame.font.match_font(name)
            if path:
                return pygame.font.Font(path, size)
    except Exception:
        pass
    # 最后兜底：内置字体（无中文，但至少能起来，不会把整局卡死）。
    return pygame.font.Font(None, size)


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    k = max(0.0, min(1.0, float(t)))
    return (int(a[0] + (b[0] - a[0]) * k),
            int(a[1] + (b[1] - a[1]) * k),
            int(a[2] + (b[2] - a[2]) * k))


class BarFx:
    """单条资源条的纯表现状态：记录目标值、缓动显示值与各类变化特效计时。

    只依赖外部传入的归一化目标值与帧时间，不读取玩法对象、不使用随机数，
    因此同一输入序列在冒烟测试与实机中表现一致。
    """

    def __init__(self, kind: str, scale: float = 100.0) -> None:
        self.kind = kind                  # "hp" 或 "energy"
        self.scale = float(scale)         # 满值对应的点数，用于增量阈值判断
        self.reset()

    def reset(self) -> None:
        self.prev: float | None = None
        self.shown = 0.0
        self.ghost_from = 0.0
        self.ghost_t = 0.0
        self.ghost_duration = BAR_GHOST_S
        self.flash_t = 0.0
        self.flash_duration = BAR_FLASH_S
        self.flash_color = WHITE
        self.sweep = False
        self.shake_t = 0.0
        self.particle_t = 0.0
        self.decay = False
        self.clock = 0.0

    def update(self, target: float, dt: float = 0.0) -> None:
        """推进一步；dt 为渲染帧间隔（秒），测试可传 0 得到静态画面。"""
        target = max(0.0, min(1.0, float(target)))
        dt = max(0.0, min(0.25, float(dt)))
        self.clock += dt
        for name in ("ghost_t", "flash_t", "shake_t", "particle_t"):
            setattr(self, name, max(0.0, getattr(self, name) - dt))

        if self.prev is None:
            self.prev = target
            self.shown = target
            return

        delta = target - self.prev
        if self.kind == "hp":
            if delta < -1e-4:
                # 掉血：白闪 + 残影 + 轻震
                self.ghost_from = self.prev
                self.ghost_t = self.ghost_duration = BAR_GHOST_S
                self.flash_t = self.flash_duration = BAR_FLASH_S
                self.flash_color = WHITE
                self.sweep = False
                self.shake_t = BAR_SHAKE_S
            elif delta > 1e-4:
                # 回血（当前版本无来源，预留）：绿色扫光
                self.flash_t = self.flash_duration = BAR_HEAL_S
                self.flash_color = GREEN
                self.sweep = True
        else:
            points = delta * self.scale
            if self.prev >= 1.0 - 1e-6 and target <= 1e-6:
                # 满堂彩消耗：白色横扫 + 长残影，与自然衰减明确区分
                self.ghost_from = self.prev
                self.ghost_t = self.ghost_duration = BAR_FINISHER_S
                self.flash_t = self.flash_duration = BAR_FINISHER_S
                self.flash_color = WHITE
                self.sweep = True
                self.decay = False
            elif points < -1e-3:
                # 脱战衰减：平滑后退、琥珀边缘、无粒子
                self.decay = True
            elif points >= BAR_PARTICLE_GAIN:
                self.particle_t = BAR_PARTICLE_S
                self.decay = False
            elif points > 1e-3:
                self.decay = False

        self.prev = target
        if dt > 0.0:
            k = 1.0 - math.exp(-dt / BAR_EASE_S)
            self.shown += (target - self.shown) * k


class Camera:
    """镜头：死区跟随 + 指数阻尼 + 朝向前瞻 + 边界钳制 + 动态变焦。

    世界坐标 → 屏幕坐标只经由 `to_screen()` / `ppu`，因此变焦时地形、角色、
    火球与视差层一起缩放；HUD 走另一套屏幕坐标，完全不随镜头变化。
    """

    def __init__(self) -> None:
        self.x = 0.0
        self.zoom = 1.0
        self.target_zoom = 1.0
        self.world_min_x = -4.0
        self.world_max_x = 64.0
        self.shake_t = 0.0          # 剩余震动时长
        self.shake_dur = 0.0        # 本次震动的总时长
        self.shake_amp = 0.0        # 震动幅度（像素）
        self.shake_rot = 0.0        # 微旋转幅度（度）
        self.shake_clock = 0.0      # 震动计时（决定抖动相位）
        self.script_x: float | None = None   # 脚本镜头位置（演出用；None = 跟随玩家）
        # 分区相机边界：过门时在 zone_blend_s 内从旧边界插值到新边界，避免硬跳
        self.bounds_from: tuple[float, float] | None = None
        self.bounds_to: tuple[float, float] | None = None
        self.bounds_t = 0.0
        self.bounds_dur = 0.0

    @property
    def ppu(self) -> float:
        """当前每世界单位对应的屏幕像素数（变焦后的有效值）。"""
        return BASE_PPU * self.zoom

    def set_bounds(self, level) -> None:
        """用关卡实心地形范围锁定镜头，避免贴墙走时露出地图外的黑底。

        v2 关卡（有 zones）改为取当前 zone 的 cam_bounds，并立即生效（不做插值），
        用于开局 / 重开 / 切关这类「镜头本来就要重置」的场合。
        """
        if getattr(level, "has_zones", False) and getattr(level, "current_zone", None):
            z = level.current_zone
            self.world_min_x = float(z.cam_x)
            self.world_max_x = float(z.cam_x + z.cam_w)
            self.bounds_from = None
            self.bounds_to = None
            return
        solids = list(getattr(level, "ground_rects", ()) or ())
        if not solids:
            return
        self.world_min_x = min(float(s.x) for s in solids)
        self.world_max_x = max(float(s.x + s.w) for s in solids)

    def set_zone_bounds(self, x: float, w: float, dur: float | None = None) -> None:
        """切换到新 zone 的相机边界，在 dur 秒内平滑过渡。"""
        if dur is None:
            dur = float(DATA.camera.get("zone_blend_s", 0.2))
        lo, hi = float(x), float(x) + float(w)
        if abs(lo - self.world_min_x) < 1e-6 and abs(hi - self.world_max_x) < 1e-6:
            return
        self.bounds_from = (self.world_min_x, self.world_max_x)
        self.bounds_to = (lo, hi)
        self.bounds_t = 0.0
        self.bounds_dur = max(0.0, float(dur))

    def _advance_bounds(self, dt: float) -> None:
        if self.bounds_to is None:
            return
        self.bounds_t += max(0.0, float(dt))
        k = 1.0 if self.bounds_dur <= 1e-6 else min(1.0, self.bounds_t / self.bounds_dur)
        e = k * k * (3.0 - 2.0 * k)          # smoothstep：起止都无速度突变
        a = self.bounds_from or self.bounds_to
        self.world_min_x = a[0] + (self.bounds_to[0] - a[0]) * e
        self.world_max_x = a[1] + (self.bounds_to[1] - a[1]) * e
        if k >= 1.0:
            self.world_min_x, self.world_max_x = self.bounds_to
            self.bounds_from = None
            self.bounds_to = None

    def _clamp_x(self, x: float) -> float:
        half = SCREEN_W / (2.0 * max(1e-3, self.ppu))
        lo = self.world_min_x + half
        hi = self.world_max_x - half
        if hi <= lo:                       # 地图比视野还窄：居中显示
            return (self.world_min_x + self.world_max_x) * 0.5
        return max(lo, min(hi, x))

    def update(self, player, dt: float = 0.0, level=None) -> None:
        """推进一步。第二参兼容旧调用（旧版传 lookahead ratio，0 时静止）。"""
        cfg = DATA.camera
        dt = max(0.0, min(0.1, float(dt)))
        tau_z = max(1e-3, float(cfg["zoom_tau_s"]))
        self.zoom += (self.target_zoom - self.zoom) * (1.0 - math.exp(-dt / tau_z))
        if level is not None:
            # 分区关卡由 app 在过门时调用 set_zone_bounds，这里不再每帧重置
            if not getattr(level, "has_zones", False):
                self.set_bounds(level)
        self._advance_bounds(dt)
        self.x = self._clamp_x(self.x)
        if dt <= 0.0:
            return

        if self.script_x is not None:
            target = float(self.script_x)
            tau = max(1e-3, float(cfg["script_tau_s"]))
        else:
            s = self.ppu
            dead_w = float(cfg["dead_zone_px"]["w"])
            look = float(cfg["look_ahead_px"]) * (1.0 if player.facing >= 0 else -1.0)
            # 镜头中心提前到角色前方 → 角色落在画面中心「后方」，前方留出视野
            center = SCREEN_W / 2.0 - look
            sx = (float(player.x) - self.x) * s + SCREEN_W / 2.0
            left, right = center - dead_w / 2.0, center + dead_w / 2.0
            target = self.x                        # 在死区内：背景不动
            if sx > right:
                target = float(player.x) - (right - SCREEN_W / 2.0) / s
            elif sx < left:
                target = float(player.x) - (left - SCREEN_W / 2.0) / s
            tau = max(1e-3, float(cfg["follow_tau_s"]))

        target = self._clamp_x(target)
        self.x += (target - self.x) * (1.0 - math.exp(-dt / tau))
        self.x = self._clamp_x(self.x)

    def to_screen(self, wx: float, wy: float) -> tuple[int, int]:
        s = self.ppu
        return int((wx - self.x) * s + SCREEN_W / 2), int(GROUND_SCREEN_Y - wy * s)

    # ------------------------------------------------------------------ 震动
    def shake(self, amp_px: float, dur_s: float, rot_deg: float = 0.0) -> None:
        """强触发（首领坠地）：取较强值，不叠加，避免连续触发无限放大。"""
        self.shake_amp = max(self.shake_amp, float(amp_px))
        self.shake_rot = max(self.shake_rot, abs(float(rot_deg)))
        self.shake_dur = max(self.shake_dur, float(dur_s))
        self.shake_t = max(self.shake_t, float(dur_s))
        self.shake_clock = 0.0

    def add_shake(self, amp_px: float, dur_s: float, rot_deg: float = 0.0) -> None:
        """命中叠加：连续命中时震动值累加（有上限），让连段更有冲击。"""
        cfg = DATA.camera["shake"]
        self.shake_amp = min(float(cfg["max_amp_px"]),
                             self.shake_amp + float(amp_px))
        self.shake_rot = min(float(cfg["max_rot_deg"]),
                             self.shake_rot + abs(float(rot_deg)))
        self.shake_dur = max(self.shake_dur, float(dur_s))
        self.shake_t = max(self.shake_t, float(dur_s))
        self.shake_clock = 0.0

    def clear_shake(self) -> None:
        """立即停止震动并归零回正（重开局、震动结束时调用）。"""
        self.shake_t = 0.0
        self.shake_dur = 0.0
        self.shake_amp = 0.0
        self.shake_rot = 0.0
        self.shake_clock = 0.0

    def tick(self, dt: float) -> None:
        """推进震动计时；结束后清零，保证画面回到原始角度与位置。"""
        if self.shake_t <= 0.0:
            return
        self.shake_t = max(0.0, self.shake_t - float(dt))
        self.shake_clock += float(dt)
        if self.shake_t <= 0.0:
            self.clear_shake()

    def shake_offset(self) -> tuple[float, float, float] | None:
        """当前 (dx, dy, 旋转角度°)；未震动返回 None，渲染层直接走原样。"""
        if self.shake_t <= 0.0 or self.shake_amp <= 0.0:
            return None
        cfg = DATA.camera["shake"]
        k = self.shake_t / max(1e-6, self.shake_dur)
        k2 = k * k                         # 平方衰减：起手最猛，迅速收住
        amp = self.shake_amp * k2
        t = self.shake_clock
        dx = amp * math.sin(t * 2.0 * math.pi * float(cfg["freq_x"]))
        dy = amp * 0.55 * math.sin(t * 2.0 * math.pi * float(cfg["freq_y"]) + 1.2)
        rot = self.shake_rot * k2 * math.sin(t * 2.0 * math.pi * float(cfg["freq_rot"]) + 0.7)
        return (dx, dy, rot)


class Renderer:
    def __init__(self) -> None:
        self.font_s = load_font(16)
        self.font_m = load_font(20)
        self.font_l = load_font(30)
        self.font_xl = load_font(46)
        self.cam = Camera()
        self.assets = Assets()
        self._sky: pygame.Surface | None = None
        self._sky_key: float | None = None
        # 天空渐变按 zoom 档缓存多份：逐行画 560 条约 7ms，
        # 变焦来回跨档时若只留一份会反复重画，形成单帧尖峰。
        self._sky_cache: dict[float, pygame.Surface] = {}
        self._layers: dict[str, tuple | None] = {}
        # 素材裁剪框只算一次：get_bounding_rect 对 1360x760 RGBA 约 3ms，
        # 变焦跨档若重算会在同一帧叠加多层造成可见卡顿。
        self._layer_crops: dict[str, tuple | None] = {}
        self._anim_dist = 0.0
        self._last_px = 0.0
        self._idle_t = 0.0             # 待机动画计时（4 帧循环）
        self._atk_rate = 1.0           # 本刀的攻击动画播放速率（表现抖动，判定无关）
        self._hp_fx = BarFx("hp")
        self._energy_fx = BarFx("energy")
        self._dust: list[dict] = []        # 坠地冲击尘土 / 火星
        self._halo_surf: pygame.Surface | None = None   # 登场光晕画布
        self._spot_surf: pygame.Surface | None = None   # 登场聚光压暗画布
        self._pit_ramp: pygame.Surface | None = None    # 坑洞压暗的 1px alpha 斜坡
        self._pit_shades: dict[tuple[int, int], pygame.Surface] = {}
        # 机关的开合插值：鼓门开合、开关按下都要有个 0.1s 的过程，
        # 否则「门突然消失」会被玩家读成判定错误。按 id 存一份平滑值。
        self._geo_anim: dict[str, float] = {}
        # 预热素材轮廓：首领坠地时要实时算贴地深度，提前读好避免关键时刻卡顿
        try:
            alpha_mask()
        except Exception:                   # pragma: no cover - 缺素材时静默降级
            pass

    def reset_bar_fx(self) -> None:
        """重开一局时清空特效状态，避免上一局的残影/抖动跨局残留。"""
        self._hp_fx.reset()
        self._energy_fx.reset()
        self._dust.clear()
        self._geo_anim.clear()
        self._atk_rate = 1.0

    # ------------------------------------------------------------------ 冲击特效
    def spawn_impact(self, wx: float, wy: float, strength: float = 1.0) -> None:
        """首领坠地冲击：扬起环形尘土并迸出火星。"""
        n = 16
        for i in range(n):
            k = i / max(1, n - 1)
            ang = math.pi * (0.06 + 0.88 * k)
            side = 1 if i % 2 == 0 else -1
            spd = (2.0 + 1.8 * ((i * 37) % 7) / 7.0) * strength
            self._dust.append({
                "x": float(wx), "y": float(wy),
                "vx": math.cos(ang) * spd * side,
                "vy": abs(math.sin(ang)) * spd * 0.75,
                "life": 0.45 + 0.3 * ((i * 13) % 5) / 5.0,
                "age": 0.0,
                "r": (5.0 + 5.0 * ((i * 11) % 5) / 5.0) * strength,
                "spark": (i % 3 == 0),
            })

    def _update_dust(self, dt: float) -> None:
        dt = max(0.0, min(0.1, float(dt)))
        for p in self._dust:
            p["age"] += dt
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["vy"] -= (11.0 if p["spark"] else 2.0) * dt
            p["vx"] *= (1.0 - 2.2 * dt)
        self._dust = [p for p in self._dust if p["age"] < p["life"]]

    def _draw_dust(self, surf: pygame.Surface) -> None:
        """落地尘土与火星：整层画在半透明层上，避免出现生硬的描边圆圈。"""
        if not self._dust:
            return
        layer = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        for p in self._dust:
            k = 1.0 - max(0.0, min(1.0, p["age"] / max(1e-6, p["life"])))
            x, y = self.cam.to_screen(p["x"], p["y"])
            if p["spark"]:
                a = int(235 * k)
                if a <= 0:
                    continue
                pygame.draw.circle(layer, (255, 176, 74, a), (x, y), max(1, int(p["r"] * 0.5)))
                pygame.draw.circle(layer, (255, 244, 214, a), (x, y), 1)
            else:
                # 尘土：三层递减的实心圆叠出柔和的团块
                base_a = int(105 * k * k)
                if base_a <= 0:
                    continue
                for f, mul in ((1.0, 1.0), (0.68, 0.72), (0.38, 0.45)):
                    r = max(1, int(p["r"] * (1.0 + (1.0 - k) * 2.4) * f))
                    pygame.draw.circle(layer, (206, 190, 164, int(base_a * mul)), (x, y), r)
        surf.blit(layer, (0, 0))

    # ------------------------------------------------------------------ 世界
    def draw_world(self, surf: pygame.Surface, level, player, combat,
                   ultimate_dim: float = 0.0, debug: bool = False,
                   dt: float = 0.0) -> None:
        surf.fill((16, 14, 18))                       # 兜底底色：地平线以下与关卡范围外不留黑
        surf.blit(self._sky_surface(), (0, 0))
        for cfg in PARALLAX_LAYERS:
            self._blit_layer(surf, self._prep_layer(*cfg))

        # 背景压暗 15%（ratio=0.15）：只作用于天空与视差层，
        # 地形与角色在其后绘制，因此不受影响。
        self._dim_overlay(surf, float(DATA.boss["dim"]["background_ratio"]))

        self._draw_tiled_solids(surf, level.ground_rects + level.platform_rects)
        self._draw_pits(surf, level)
        for r in getattr(level, "ladders", ()):
            self._draw_ladder(surf, r)
        for r in getattr(level, "one_way_rects", ()):
            self._draw_one_way(surf, r)
        self._update_geo(dt, level)
        for e in getattr(level, "beat_platforms", ()):
            self._draw_beat_platform(surf, level, e)
        for pad in getattr(level, "bounces", ()):
            self._draw_bounce(surf, pad, player)
        for r in level.low_wall_rects:
            self._draw_obstacle(surf, r)
        for b in getattr(level, "breakables", ()):
            if not b.broken:
                self._draw_breakable(surf, b)
        for e in getattr(level, "beat_gates", ()):
            self._draw_beat_gate(surf, level, e, dt)
        for g in getattr(level, "gates", ()):
            if g.kind == "locked":
                self._draw_locked_gate(surf, g, not level.switch_pressed(g.unlock), dt)
        for sw in getattr(level, "switches", {}).values():
            self._draw_switch(surf, sw, level)
        for r in level.hazard_rects:
            self._draw_spikes(surf, r, level)
        self._draw_bombs(surf, level)

        # 终点
        gx, gy = self.cam.to_screen(level.goal_x, 0.0)
        pygame.draw.rect(surf, GOLD, pygame.Rect(gx - 6, gy - 180, 12, 180))
        pygame.draw.polygon(surf, RED, [(gx + 6, gy - 180), (gx + 66, gy - 156), (gx + 6, gy - 132)])

        for e in level.enemies:
            self._draw_enemy(surf, e)
        boss = getattr(level, "boss", None)
        entrance = boss is not None and getattr(boss, "entrance_state", "idle") == "running"
        if boss is not None and not entrance:
            self._draw_boss(surf, boss)
        self._draw_player(surf, player, combat, debug, dt)
        for fb in getattr(level, "fireballs", ()):
            self._draw_fireball(surf, fb)
        if entrance:
            # 登场聚光：四周压暗，首领随后重新画在暗幕之上（不被压暗）
            self._draw_spotlight(surf, boss)
            self._draw_boss(surf, boss)

        # 坠地冲击尘土（画在角色之上，形成前扬感）
        self._update_dust(dt)
        self._draw_dust(surf)

        # 前景层画在角色之后，形成纵深遮挡
        self._blit_layer(surf, self._prep_layer(*FOREGROUND_LAYER))

        # 大招 30% 暗化：叠加在 15% 背景暗化之上，覆盖整个世界（含玩家），
        # HUD 在 draw_hud 中绘制于其后，不受影响。
        if ultimate_dim > 0.0:
            ratio = float(DATA.boss["dim"]["ultimate_ratio"])
            self._dim_overlay(surf, ratio * min(1.0, max(0.0, ultimate_dim)))

    @staticmethod
    def _dim_overlay(surf: pygame.Surface, ratio: float) -> None:
        """以黑色半透明层实现亮度降低，ratio 为降低比例。"""
        if ratio <= 0.0:
            return
        layer = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        layer.fill((0, 0, 0, int(255 * min(1.0, ratio))))
        surf.blit(layer, (0, 0))

    # ------------------------------------------------------------------ 背景
    def _sky_surface(self) -> pygame.Surface:
        """用天空素材的取色生成整屏竖直渐变（素材本身只有中间一条带）。

        第二层优化：消除天空与背景的割裂。渐变底端不再取素材最底部的粉紫色，
        而是在中景（mid）顶部之前过渡到中景顶部色，使天空与背景在交接处颜色连续。
        """
        sky_key = round(self.cam.zoom / 0.05) * 0.05
        cached = self._sky_cache.get(sky_key)
        if cached is not None:
            self._sky, self._sky_key = cached, sky_key
            return cached
        h = int(GROUND_SCREEN_Y) + 4
        s = pygame.Surface((SCREEN_W, h))
        base = self.assets.env("sky")
        if base is None:
            s.fill((30, 30, 36))
            self._sky = s
            self._sky_key = sky_key
            self._sky_cache[sky_key] = s
            return s
        box = self._layer_crop_box("sky", base)
        top = self._row_color(base, box.top + 3, box)
        mid_col = self._row_color(base, box.bottom - 3, box)   # 素材底端色（粉紫/晚霞）
        horizon = self._horizon_color()                          # 中景顶部最亮色，用于衔接
        horizon_y = self._mid_top_y()                            # 中景顶部所在 y（割裂发生处）
        # 渐变：顶部蓝 → 中段晚霞粉紫（延续到 85%）→ 最后 15% 快速过渡到中景顶部色。
        # 把「粉紫 → 青灰」这段脏中间色压缩到紧贴树冠顶部的很窄一带，
        # 视觉上变成树冠上方的薄雾，而非横贯天空的灰绿色带。
        for y in range(h):
            if horizon_y > 0 and y < horizon_y:
                t = y / max(1, horizon_y)
                if t < 0.85:
                    col = self._lerp(top, mid_col, t / 0.85)
                else:
                    col = self._lerp(mid_col, horizon, (t - 0.85) / 0.15)
            else:
                col = horizon
            pygame.draw.line(s, col, (0, y), (SCREEN_W, y))
        self._sky = s
        self._sky_key = sky_key
        self._sky_cache[sky_key] = s
        return s

    def _mid_top_y(self) -> int:
        """计算中景（mid）层顶部的屏幕 y 坐标，与 _prep_layer 的 ground 锚点公式一致。"""
        mid = self.assets.env("mid")
        if mid is None:
            return int(GROUND_SCREEN_Y * 0.3)
        box = self._layer_crop_box("mid", mid)
        scale = 1.15 * self.cam.zoom
        param = 0.35
        tile_h = int(box.height * scale)
        return int(GROUND_SCREEN_Y - tile_h + param * self.cam.ppu)

    def _horizon_color(self) -> tuple[int, int, int]:
        """取中景（mid）顶部「最亮的一带」颜色，作为天空与背景的衔接色。

        中景顶部通常带一层向天空的透明渐隐（低 alpha 的天光），往下才是树冠、
        建筑等较暗内容。若直接采第一个高 alpha 行，会采到树冠的暗青灰色，
        把天空底端染暗、与粉紫晚霞跳变。因此改取顶部区域内平均亮度最高的行，
        它正是地平线附近明亮的天光色，与天空底端和暖色场景都更协调。
        """
        cached = self._layer_crops.get("horizon_color")
        if cached is not None:
            return cached
        mid = self.assets.env("mid")
        if mid is None:
            return (251, 246, 242)   # 默认米白兜底
        box = self._layer_crop_box("mid", mid)
        best = None
        best_lum = -1
        limit = min(box.bottom, box.top + 40)
        for y in range(box.top, max(box.top + 1, limit)):
            col = self._row_color(mid, y, box)
            lum = col[0] + col[1] + col[2]
            if lum > best_lum:
                best_lum = lum
                best = col
        result = best if best is not None else (251, 246, 242)
        self._layer_crops["horizon_color"] = result
        return result

    @staticmethod
    def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
        return (int(a[0] + (b[0] - a[0]) * t),
                int(a[1] + (b[1] - a[1]) * t),
                int(a[2] + (b[2] - a[2]) * t))

    @staticmethod
    def _row_color(surf: pygame.Surface, y: int, box: pygame.Rect) -> tuple[int, int, int]:
        n = 5
        r = g = b = 0
        for i in range(n):
            x = box.left + int((i + 0.5) * box.width / n)
            c = surf.get_at((x, y))
            r += c[0]
            g += c[1]
            b += c[2]
        return (r // n, g // n, b // n)

    def _layer_crop_box(self, key: str, src: pygame.Surface) -> pygame.Rect:
        """素材的可见内容框（不随 zoom 变化），只算一次。

        get_bounding_rect 逐像素扫描整张 RGBA，1360x760 约 3ms；
        天空取色与视差裁剪都要用，缓存后变焦跨档不再重复扫描。
        """
        cached = self._layer_crops.get(f"box:{key}")
        if cached is not None:
            return cached
        box = src.get_bounding_rect(1)
        self._layer_crops[f"box:{key}"] = box
        return box

    def _layer_crop(self, key: str):
        """取素材裁剪结果（不随 zoom 变化），结果永久缓存。"""
        if key in self._layer_crops:
            return self._layer_crops[key]
        src = self.assets.env(key)
        crop = None
        if src is not None:
            if key.startswith("far"):
                # 远景层是带透明天空的整幅背景，保留原画布位置，避免裁剪后变成浮空横条
                crop = src
            else:
                box = self._layer_crop_box(key, src)
                crop = src.subsurface(box) if box.width > 0 and box.height > 0 else None
        self._layer_crops[key] = crop
        return crop

    def _prep_layer(self, key: str, factor: float, scale: float, mode: str, param: float,
                    spacing=None, fog: float = 0.0, lock_zoom: bool = False):
        """裁剪到内容范围并按需缩放，按 zoom 档位缓存（不再跨档清空）。

        第七参 fog 为雾强度：>0 时对贴图叠加雾色（大气透视）。
        第八参 lock_zoom：远景等带雾大图层锁定焦距，避免变焦跨档重烘焙。

        性能约束（Boss 变焦会连续跨 0.88~1.45 共 12 档）：
        1. 裁剪只算一次（见 _layer_crop），跨档不再扫描大图；
        2. 各档缓存全部保留，来回变焦时不重复 scaled/fogged；
           档位有限，最多 12 张/层，内存可控。
        """
        zq = 1.0 if lock_zoom else round(self.cam.zoom / 0.05) * 0.05
        cache_key = f"{key}@{zq:.2f}@{mode}@{param}@{spacing}@{fog}@{lock_zoom}"
        if cache_key in self._layers:
            return self._layers[cache_key]
        rec = None
        crop = self._layer_crop(key)
        if crop is not None and crop.get_width() > 0 and crop.get_height() > 0:
            zs = scale * zq
            tile = self.assets.scaled(crop, max(1, int(crop.get_width() * zs)),
                                      max(1, int(crop.get_height() * zs)))
            if fog > 0.0:
                tile = self.assets.fogged(tile, FOG_COLOR, fog)
            if mode == "top":
                y = int(param * SCREEN_H)
            else:
                y = int(GROUND_SCREEN_Y - tile.get_height() + param * self.cam.ppu)
            step = int(float(spacing) * zq) if spacing else tile.get_width()
            # 锁定焦距层的滚动也用固定 ppu，避免变焦时远景视差速度突变
            rec = (tile, y, factor, max(1, step), 1.0 if lock_zoom else 0.0)
        self._layers[cache_key] = rec
        return rec

    def _blit_layer(self, surf: pygame.Surface, rec) -> None:
        """按视差滚动绘制背景层。

        相邻瓦片左右镜像拼接：拼接处两列像素来自同一图像数据，内容连续，因此看不出接缝。
        镜像奇偶用「世界锚定的瓦片序号」判断，保证镜头移动时不会突然翻转。
        """
        if rec is None:
            return
        if len(rec) == 5:
            tile, y, factor, step, lock = rec
        else:
            tile, y, factor, step = rec
            lock = 0.0
        if tile.get_width() < 1:
            return
        flip = self.assets.flipped(tile)
        ppu = BASE_PPU if lock else self.cam.ppu
        off = self.cam.x * ppu * factor               # 该层对应的世界坐标偏移
        x = int((-off) % step) - step
        while x < SCREEN_W:
            k = math.floor((off + x) / step)
            surf.blit(flip if k % 2 else tile, (x, y))
            x += step

    def _draw_tiled_solids(self, surf: pygame.Surface, rects) -> None:
        tile = self.assets.env("ground")
        for r in rects:
            x, y = self.cam.to_screen(r.x, r.y + r.h)
            w = int(r.w * self.cam.ppu)
            h = int(r.h * self.cam.ppu)
            if w <= 0 or h <= 0:
                continue
            if tile is None:
                pygame.draw.rect(surf, (54, 48, 44), pygame.Rect(x, y, w, h))
                pygame.draw.rect(surf, (86, 76, 66), pygame.Rect(x, y, w, h), 2)
                continue
            tw = max(1, int(tile.get_width() * h / tile.get_height()))
            t = self.assets.scaled(tile, tw, h)
            clip = surf.get_clip()
            surf.set_clip(pygame.Rect(x, y, w, h))
            tx = x
            while tx < x + w:
                surf.blit(t, (tx, y))
                tx += tw
            surf.set_clip(clip)
            pygame.draw.rect(surf, (96, 120, 140), pygame.Rect(x, y, w, 3))

    def _rect(self, surf, wx, wy, ww, wh, fill, edge) -> None:
        x, y = self.cam.to_screen(wx, wy + wh)
        pygame.draw.rect(surf, fill, pygame.Rect(x, y, int(ww * self.cam.ppu), int(wh * self.cam.ppu)))
        pygame.draw.rect(surf, edge, pygame.Rect(x, y, int(ww * self.cam.ppu), int(wh * self.cam.ppu)), 2)

    def _draw_spikes(self, surf, r, level) -> None:
        """普通地刺整图上下位移做伸缩：extend=0 藏入地下，1 完全伸出。

        素材是三根金色尖刺 + 底座。整张图随 extend 上下移动，超出地面
        的部分用 clip 裁掉，于是看起来像从地里长出来又缩回去。
        """
        spr = self.assets.trap("spike", 0)
        x, ground = self.cam.to_screen(r.x, r.y)
        w = max(4, int(round(r.w * self.cam.ppu)))
        h = max(4, int(round(spr.get_height() * w / max(1, spr.get_width())))) if spr else 0
        if spr is None:
            # 缺图回退：三角形随伸出高度变化
            extend = getattr(level, "spike_extend", 1.0)
            n = max(2, int(r.w / 0.4))
            step = r.w / n
            for i in range(n):
                x0, y0 = self.cam.to_screen(r.x + i * step, r.y)
                x1, y1 = self.cam.to_screen(r.x + (i + 0.5) * step, r.y + r.h * extend)
                x2, y2 = self.cam.to_screen(r.x + (i + 1) * step, r.y)
                pygame.draw.polygon(surf, ORANGE, [(x0, y0), (x1, y1), (x2, y2)])
            return
        extend = getattr(level, "spike_extend", 1.0)
        img = self.assets.scaled(spr, w, h)
        # 完全伸出时底边距地面 0；完全收起时下沉 82% 高度，露出一点底座
        # 让玩家能识别陷阱位置（真全藏会让地面看起来干净，玩家踩上去措手不及）
        bottom = ground + int(round((1.0 - extend) * h * 0.82))
        rect = img.get_rect(midbottom=(x + w // 2, bottom))
        clip = surf.get_clip()
        surf.set_clip(pygame.Rect(clip.left, clip.top, clip.width, max(0, ground - clip.top)))
        surf.blit(img, rect)
        surf.set_clip(clip)

    def _draw_bombs(self, surf, level) -> None:
        """炸弹陷阱：按状态机帧绘制。引信燃烧时轻微跳动提示，爆炸帧放大。"""
        for b in getattr(level, "bombs", []):
            if not b.visible:
                continue
            spr = self.assets.trap("bomb", b.frame)
            if spr is None:
                continue
            x, ground = self.cam.to_screen(b.rect.x, b.rect.y)
            w = max(4, int(round(b.rect.w * self.cam.ppu)))
            h = max(4, int(round(spr.get_height() * w / max(1, spr.get_width()))))
            img = self.assets.scaled(spr, w, h)
            rect = img.get_rect(midbottom=(x + w // 2, ground))
            surf.blit(img, rect)
            # 引信燃烧阶段画红色警示圈，随倒计时闪烁提示即将爆炸
            if b.state == "fuse":
                phase = (b.t / max(1e-6, b.fuse_s)) * 4.0
                if int(phase) % 2 == 0:
                    pygame.draw.ellipse(surf, (255, 60, 40),
                                        pygame.Rect(rect.left - 4, ground - 6, rect.width + 8, 12), 2)

    def _draw_obstacle(self, surf, r) -> None:
        """祠堂石墙：按碰撞矩形宽度平铺贴图，视觉与地面碰撞盒一致。"""
        spr = self.assets.trap("stone_wall", 0)
        if spr is None:
            self._rect(surf, r.x, r.y, r.w, r.h, (120, 44, 40), (190, 70, 60))
            return
        x, bottom = self.cam.to_screen(r.x, r.y)
        w = max(4, int(round(r.w * self.cam.ppu)))
        h = max(4, int(round(r.h * self.cam.ppu)))
        tile_h = max(6, int(round(spr.get_height() * w / max(1, spr.get_width()))))
        y = bottom - h
        while y < bottom:
            th = min(tile_h, bottom - y)
            surf.blit(self.assets.scaled(spr, w, th), (x, y))
            y += th
        pygame.draw.rect(surf, (58, 60, 66), pygame.Rect(x, bottom - h, w, h), 2)

    def _draw_pits(self, surf, level) -> None:
        """坑洞内壁：沿用地面砖纹 + 按深度压暗，避免「地面断口 → 纯色块」的穿帮。"""
        rects = sorted(level.ground_rects, key=lambda r: r.x)
        tile = self.assets.env("ground")
        for a, b in zip(rects, rects[1:]):
            gap = b.left - a.right
            if gap <= 0.02:
                continue
            x0, ground = self.cam.to_screen(a.right, a.y + a.h)
            x1, _ = self.cam.to_screen(b.left, b.y + b.h)
            w = x1 - x0
            depth = SCREEN_H - ground
            if w <= 0 or depth <= 0 or x1 < 0 or x0 > SCREEN_W:
                continue
            if tile is not None:
                th = max(1, int(round(3.0 * self.cam.ppu)))
                tw = max(1, int(tile.get_width() * th / tile.get_height()))
                t = self.assets.scaled(tile, tw, th)
                clip = surf.get_clip()
                surf.set_clip(pygame.Rect(x0, ground, w, depth))
                ty = ground
                while ty < SCREEN_H:
                    tx = x0
                    while tx < x0 + w:
                        surf.blit(t, (tx, ty))
                        tx += tw
                    ty += th
                surf.set_clip(clip)
            else:
                surf.fill((46, 50, 60), pygame.Rect(x0, ground, w, depth))
            # 越深越暗：单张 1px 宽的 alpha 斜坡拉伸平铺，避免硬色带
            surf.blit(self._pit_shade(w, depth), (x0, ground))
            # 两侧受光切面 + 内侧阴影：让断口像石壁而不是被裁掉的画面
            pygame.draw.rect(surf, (96, 104, 116), pygame.Rect(x0, ground, 3, depth))
            pygame.draw.rect(surf, (30, 30, 36), pygame.Rect(x0 + 3, ground, 6, depth))
            pygame.draw.rect(surf, (54, 56, 62), pygame.Rect(x1 - 3, ground, 3, depth))
            pygame.draw.rect(surf, (30, 30, 36), pygame.Rect(x1 - 9, ground, 6, depth))

    def _pit_shade(self, w: int, h: int) -> pygame.Surface:
        """按 (宽, 高) 缓存的坑内压暗层：顶部透明、底部近黑。"""
        key = (int(w), int(h))
        cached = self._pit_shades.get(key)
        if cached is not None:
            return cached
        if self._pit_ramp is None:
            ramp = pygame.Surface((1, 256), pygame.SRCALPHA)
            for y in range(256):
                t = y / 255.0
                # 顶部 30% 保留砖纹，往下迅速压到近黑：读作「深坑」而不是「矮墙」
                a = int(250 * min(1.0, t / 0.30))
                ramp.set_at((0, y), (0, 0, 0, a))
            self._pit_ramp = ramp
        if len(self._pit_shades) > 32:
            self._pit_shades.clear()
        cached = pygame.transform.scale(self._pit_ramp, key)
        self._pit_shades[key] = cached
        return cached

    def _draw_one_way(self, surf, r) -> None:
        """单向平台：石板 + 顶面高光。顶面高光是「此处可站」的视觉引导。"""
        x, bottom = self.cam.to_screen(r.x, r.y)
        w = max(4, int(round(r.w * self.cam.ppu)))
        h = max(4, int(round(r.h * self.cam.ppu)))
        top = bottom - h
        pygame.draw.rect(surf, (58, 54, 50), pygame.Rect(x, top, w, h))
        hi = max(2, h // 3)
        pygame.draw.rect(surf, (182, 166, 136), pygame.Rect(x, top, w, hi))
        pygame.draw.rect(surf, (26, 24, 22), pygame.Rect(x, bottom - 3, w, 3))
        # 板缝：按世界单位等距，缩放时不会忽密忽疏
        seam = max(14, int(round(1.2 * self.cam.ppu)))
        sx = x + seam
        while sx < x + w:
            pygame.draw.line(surf, (44, 42, 40), (sx, top), (sx, bottom))
            sx += seam

    def _draw_ladder(self, surf, r) -> None:
        """攀爬梯：两根立柱 + 等距横档，纯程序化绘制（无新素材）。"""
        x0, bottom = self.cam.to_screen(r.x, r.y)
        x1, top = self.cam.to_screen(r.x + r.w, r.y + r.h)
        w = max(3, x1 - x0)
        h = max(3, bottom - top)
        rail = max(2, int(round(0.16 * self.cam.ppu)))
        wood, light, dark = (108, 74, 46), (158, 116, 72), (58, 38, 24)
        pygame.draw.rect(surf, wood, pygame.Rect(x0, top, rail, h))
        pygame.draw.rect(surf, wood, pygame.Rect(x1 - rail, top, rail, h))
        step = max(8, int(round(0.55 * self.cam.ppu)))
        rung_h = max(2, int(round(0.1 * self.cam.ppu)))
        y = bottom - step
        while y > top:
            pygame.draw.rect(surf, light, pygame.Rect(x0, y, w, rung_h))
            pygame.draw.line(surf, dark, (x0, y + rung_h), (x0 + w, y + rung_h))
            y -= step
        pygame.draw.rect(surf, dark, pygame.Rect(x0, top, w, h), 1)

    # ------------------------------------------------------------------ 机关
    def _geo_anim_to(self, key: str, target: float, dt: float, rate: float = 9.0) -> float:
        """把某个机关的表现量一阶跟随到目标值（约 1/rate 秒到位）。

        开合必须有个过程：门瞬间消失会被读成「判定错了」，滑过去才是「我来晚了」。
        """
        cur = self._geo_anim.get(key)
        if cur is None:
            cur = target
        else:
            k = 1.0 - math.exp(-rate * max(0.0, min(0.1, dt)))
            cur += (target - cur) * k
        self._geo_anim[key] = cur
        return cur

    def _update_geo(self, dt: float, level) -> None:
        tick = getattr(level, "tick_switch_fx", None)
        if tick is not None:
            tick(dt)

    def _draw_beat_platform(self, surf, level, e) -> None:
        """节拍踏板：暖色石板 + 金色描边 + 随拍呼吸的光晕。

        与普通单向平台共用「暖石 + 顶光」这套可站立语言，靠光晕的呼吸区分：
        玩家必须一眼看出「这块板是活的、它有自己的节拍」。
        """
        st = level.beat_state(e.id)
        a = st.alpha
        if a <= 0.02:
            return
        # 预警不改板体透明度：降到半透会被读成「已经没了」，玩家就不敢踩了。
        # 改为让描边与光晕在金色与橙红之间跳——「这块板开始躁动」才是要传达的信息。
        warn = st.warn if st.solid else 0
        if warn:
            rate = 4.0 if warn >= 2 else 2.0     # 消失前 1 拍加快一倍
            hot = int(float(level.beat_pos) * rate) % 2 == 0
            edge = (255, 96, 40) if hot else (239, 159, 39)
            glow_k = 1.0 if hot else 0.4
        else:
            edge = (239, 159, 39)
            glow_k = 1.0 - 0.45 * (float(level.beat_pos) % 1.0)   # 每拍呼吸
        x, bottom = self.cam.to_screen(e.rect.x, e.rect.y)
        w = max(4, int(round(e.rect.w * self.cam.ppu)))
        h = max(4, int(round(e.rect.h * self.cam.ppu)))
        if x > SCREEN_W or x + w < 0:
            return
        m = max(4, int(round(0.16 * self.cam.ppu)))
        plate = pygame.Surface((w + m * 2, h + m * 2), pygame.SRCALPHA)
        for i in (3, 2, 1):
            g = i * max(2, m // 3)
            pygame.draw.rect(plate, edge + (int(44 * a * glow_k),),
                             pygame.Rect(m - g, m - g, w + g * 2, h + g * 2))
        body = pygame.Rect(m, m, w, h)
        pygame.draw.rect(plate, (58, 54, 50, int(255 * a)), body)
        pygame.draw.rect(plate, (182, 166, 136, int(255 * a)),
                         pygame.Rect(m, m, w, max(2, h // 2)))
        # 描边不能吃掉整个板体：板厚只有 0.4 单位（约 32px），边宽按板高比例取
        pygame.draw.rect(plate, edge + (int((160 + 90 * glow_k) * a),),
                         body, max(2, h // 8))
        surf.blit(plate, (x - m, bottom - h - m))

    def _draw_gate_frame(self, surf, r, ppu: float) -> tuple[int, int, int, int]:
        """牌坊式门框：两根立柱 + 横枋 + 瓦顶。返回门扇可用的内部矩形。

        为什么不做「门 + 上方一段砖」：独立的一段砖在街心看起来就是一根悬空的烟囱。
        牌坊自带立柱与瓦顶，孤零零站在巷子里也说得通，而且天然解释了「跳不过去」。
        """
        x, bottom = self.cam.to_screen(r.x, r.y)
        w = max(10, int(round(r.w * ppu)))
        vh = int(round(min(float(r.h), 4.6) * ppu))
        vtop = bottom - vh
        roof_h = max(5, int(round(0.42 * ppu)))
        over = max(3, int(round(0.22 * ppu)))
        pillar = max(3, int(round(0.30 * ppu)))
        beam_h = max(3, int(round(0.26 * ppu)))
        # 瓦顶：梯形，两端外挑
        pygame.draw.polygon(surf, (58, 52, 48), [
            (x - over, vtop + roof_h), (x + w + over, vtop + roof_h),
            (x + w - over // 2, vtop), (x + over // 2, vtop)])
        lip = max(2, roof_h // 3)
        pygame.draw.polygon(surf, (150, 34, 30), [
            (x - over, vtop + roof_h), (x + w + over, vtop + roof_h),
            (x + w + over, vtop + roof_h - lip), (x - over, vtop + roof_h - lip)])
        # 立柱
        for px in (x, x + w - pillar):
            pygame.draw.rect(surf, (86, 30, 26), pygame.Rect(px, vtop, pillar, vh))
            pygame.draw.rect(surf, (150, 34, 30), pygame.Rect(px, vtop, pillar, vh), 1)
        # 横枋 + 金线
        beam_y = vtop + roof_h
        pygame.draw.rect(surf, (150, 34, 30), pygame.Rect(x, beam_y, w, beam_h))
        pygame.draw.rect(surf, (184, 134, 11),
                         pygame.Rect(x, beam_y + beam_h - 2, w, 2))
        return (x + pillar, beam_y + beam_h,
                max(2, w - pillar * 2), max(2, bottom - beam_y - beam_h))

    def _draw_beat_gate(self, surf, level, e, dt: float) -> None:
        """鼓门：牌坊框 + 两扇上下对开的鼓板。按拍收起，闭合时挡路。"""
        st = level.beat_state(e.id)
        closed = self._geo_anim_to(f"gate:{e.id}", 1.0 if st.solid else 0.0, dt)
        dx, dy, dw, dh = self._draw_gate_frame(surf, e.rect, self.cam.ppu)
        if closed <= 0.01:
            return
        half = dh * closed / 2.0
        layer = pygame.Surface((dw, dh), pygame.SRCALPHA)
        face, frame = (96, 22, 22, 235), (150, 34, 30, 240)
        for y0, y1 in ((0.0, half), (dh - half, float(dh))):
            r = pygame.Rect(0, int(y0), dw, max(1, int(y1 - y0)))
            pygame.draw.rect(layer, face, r)
            pygame.draw.rect(layer, frame, r, max(1, dw // 10))
        if half > 2:
            # 门缝金线：闭合时最亮，是「门关上了」最直观的读数
            pygame.draw.rect(layer, (239, 159, 39, 215),
                             pygame.Rect(0, int(half) - 1, dw, 2))
            pygame.draw.rect(layer, (239, 159, 39, 215),
                             pygame.Rect(0, int(dh - half) - 1, dw, 2))
        surf.blit(layer, (dx, dy))

    def _draw_locked_gate(self, surf, g, locked: bool, dt: float) -> None:
        """锁门：同样的牌坊框，门板换成深色木门 + 金色鼓锁。

        锁门必须有可见形体和锁徽：没有视觉的「空气墙」会被玩家读成 bug。
        解锁只让门板与锁徽淡出，牌坊框留着——不能连门楼一起消失。
        """
        k = self._geo_anim_to(f"lock:{g.id}", 0.0 if locked else 1.0, dt, rate=6.0)
        dx, dy, dw, dh = self._draw_gate_frame(surf, g.rect, self.cam.ppu)
        a = 1.0 - k
        if a > 0.02:
            layer = pygame.Surface((dw, dh), pygame.SRCALPHA)
            pygame.draw.rect(layer, (48, 26, 22, int(245 * a)), pygame.Rect(0, 0, dw, dh))
            step = max(4, dw // 3)
            for i in (1, 2):
                pygame.draw.line(layer, (30, 16, 14, int(220 * a)),
                                 (i * step, 0), (i * step, dh), max(1, dw // 12))
            pygame.draw.rect(layer, (86, 80, 74, int(255 * a)), pygame.Rect(0, 0, dw, dh),
                             max(1, dw // 8))
            surf.blit(layer, (dx, dy))
        if a <= 0.02:
            return
        # 鼓锁：门中腰的金环，锁着时亮，解开后随门板一起暗下去
        r = max(4, int(round(0.26 * self.cam.ppu)))
        c = r * 2
        lock = pygame.Surface((r * 4, r * 4), pygame.SRCALPHA)
        pygame.draw.circle(lock, (239, 159, 39, int(90 * a)), (c, c), r + max(2, r // 3))
        pygame.draw.circle(lock, (184, 134, 11, int(235 * a)), (c, c), r, max(1, r // 4))
        pygame.draw.line(lock, (30, 24, 16, int(200 * a)),
                         (c, c - r // 2), (c, c + r // 2), max(1, r // 5))
        surf.blit(lock, (dx + dw // 2 - c, dy + dh // 2 - c))

    def _draw_switch(self, surf, sw, level) -> None:
        """机关：从地基吊起的一枚鼓环。

        做成「地面上的一坨」会被站在上面的角色完全挡住，玩家根本看不到交互物；
        吊环悬在脚上方 0.85 单位，角色从旁边走过时始终可见，踩上去才重叠。
        """
        x, y = self.cam.to_screen(sw.cx, sw.cy)
        ppu = self.cam.ppu
        r = max(5, int(round(0.30 * ppu)))
        base_h = max(2, r // 3)
        ly = y - int(round(0.85 * ppu))              # 环心：脚上方 0.85 单位
        # 地基与吊索
        pygame.draw.rect(surf, (44, 40, 38), pygame.Rect(x - r, y - base_h, r * 2, base_h))
        pygame.draw.line(surf, (108, 74, 46), (x, y - base_h), (x, ly + r), max(2, r // 5))
        # 金环：未触发按拍慢闪，触发后常亮
        beat = float(getattr(level, "beat_pos", 0.0))
        k = 1.0 if sw.pressed else (1.0 if int(beat * 2.0) % 2 == 0 else 0.35)
        ring = (239, 159, 39) if sw.pressed else (184, 134, 11)
        c = r * 2
        layer = pygame.Surface((r * 4, r * 4), pygame.SRCALPHA)
        for i, ga in ((0, int(80 * k)), (1, int(44 * k))):
            pygame.draw.circle(layer, ring + (ga,), (c, c),
                               r + r // 2 + i * max(2, r // 3), max(1, r // 3))
        pygame.draw.circle(layer, ring + (int(240 * k),), (c, c), r, max(1, r // 4))
        # 触发余辉：向外扩散一圈，给「按下去了」一个瞬时反馈
        if sw.flash_t > 0.0:
            p = 1.0 - min(1.0, sw.flash_t / 0.6)
            pygame.draw.circle(layer, (239, 159, 39, int(210 * (1.0 - p))), (c, c),
                               r + int(r * 1.8 * p), max(1, r // 4))
        surf.blit(layer, (x - c, ly - c))


    def _draw_breakable(self, surf, b) -> None:
        """可破坏墙：石墙贴图 + 暖褐染色 + 裂缝 + 檐口。

        与不可破坏的石墙共用同一张贴图，靠「暖褐染色 + 始终有的裂纹 + 檐口」
        区分：玩家必须能一眼认出「这面可以砸」，否则它就是个装饰。
        """
        x, bottom = self.cam.to_screen(b.rect.x, b.rect.y)
        w = max(4, int(round(b.rect.w * self.cam.ppu)))
        h = max(4, int(round(b.rect.h * self.cam.ppu)))
        if x > SCREEN_W or x + w < 0:
            return
        top = bottom - h
        spr = self.assets.trap("stone_wall", 0)
        if spr is None:                                  # pragma: no cover - 缺素材回退
            pygame.draw.rect(surf, (86, 80, 74), pygame.Rect(x, top, w, h))
        else:
            tile_h = max(6, int(round(spr.get_height() * w / max(1, spr.get_width()))))
            y = top
            while y < bottom:
                th = min(tile_h, bottom - y)
                surf.blit(self.assets.scaled(spr, w, th), (x, y))
                y += th
        tint = pygame.Surface((w, h), pygame.SRCALPHA)
        tint.fill((104, 46, 20, 48))                     # 暖褐：旧墙、可砸
        surf.blit(tint, (x, top))
        # 裂缝：始终至少有 1 条，hp 越低越密
        r = b.hp_ratio
        n = 1 if r > 0.85 else (2 if r > 0.55 else (3 if r > 0.25 else 4))
        for i in range(n):
            cx = x + w // 2 + int((i - 1) * w * 0.16)
            y0 = top + int(h * (0.10 + 0.20 * i))
            dx = w // 5 if i % 2 == 0 else -(w // 5)
            pts = [(cx, y0), (cx + dx, y0 + int(h * 0.14)),
                   (cx - dx // 2, y0 + int(h * 0.26)),
                   (cx + dx // 3, y0 + int(h * 0.36))]
            pygame.draw.lines(surf, (28, 20, 16), False, pts, max(2, w // 14))
        # 檐口：让它看起来是砌起来的，而不是一根插在地上的方柱
        cap_h = max(4, int(round(0.16 * self.cam.ppu)))
        pygame.draw.rect(surf, (122, 98, 74), pygame.Rect(x - 3, top, w + 6, cap_h))
        pygame.draw.rect(surf, (58, 46, 34), pygame.Rect(x - 3, top + cap_h, w + 6, 2))
        if b.hit_flash_t > 0.0:
            fl = pygame.Surface((w, h), pygame.SRCALPHA)
            fl.fill((255, 245, 220, int(150 * min(1.0, b.hit_flash_t / 0.15))))
            surf.blit(fl, (x, top))
        pygame.draw.rect(surf, (26, 24, 22), pygame.Rect(x, top, w, h), 2)

    def _draw_bounce(self, surf, pad, player) -> None:
        """弹跳鼓：鼓面嵌在地面里，只露出鼓面与一圈金箍。

        鼓面中心正好落在触发面上——玩家踩的是「鼓面」而不是「鼓前面」，
        压扁动画也从这个面开始，读起来才是「鼓被踩下去了」。
        """
        x, gy = self.cam.to_screen(pad.rect.x, pad.rect.y + pad.rect.h)
        w = max(8, int(round(pad.rect.w * self.cam.ppu)))
        if x > SCREEN_W or x + w < 0:
            return
        squash = 0.0
        if player is not None and getattr(player, "bounce_t", 0.0) > 0.0:
            if abs(player.x - (pad.rect.x + pad.rect.w / 2)) <= pad.rect.w:
                squash = min(1.0, player.bounce_t / 0.28)
        k = 1.0 - 0.45 * squash
        # 鼓身：沉进地面的那一段
        body_h = max(3, int(round(0.18 * self.cam.ppu * k)))
        pygame.draw.rect(surf, (96, 34, 28), pygame.Rect(x, gy, w, body_h))
        # 鼓面：压扁的椭圆，中心落在触发面上
        fh = max(6, int(round(0.32 * self.cam.ppu * k)))
        face = pygame.Rect(x, gy - fh // 2, w, fh)
        pygame.draw.ellipse(surf, (198, 176, 142), face)
        pygame.draw.ellipse(surf, (184, 134, 11), face, max(2, fh // 5))
        # 鼓钉：沿鼓面上下缘各一排
        nail = max(2, int(round(0.07 * self.cam.ppu)))
        for i in range(6):
            nx = x + int(w * (i + 0.5) / 6.0) - nail // 2
            ny = face.top + (2 if i % 2 == 0 else fh - nail - 2)
            pygame.draw.rect(surf, (239, 159, 39), pygame.Rect(nx, ny, nail, nail))

    # ------------------------------------------------------------------ 角色
    def _blit_actor(self, surf: pygame.Surface, spr, x: int, y: int,
                    facing: int = 1, yscale: float = 1.0, tint=None) -> bool:
        """以「脚底中心」对齐绘制角色贴图；返回是否成功（False 表示缺图，需回退）。"""
        if spr is None:
            return False
        img = spr
        if yscale != 1.0:
            img = self.assets.scaled(img, img.get_width(), int(img.get_height() * yscale))
        if abs(self.cam.zoom - 1.0) > 1e-3:
            img = self.assets.scaled(img, max(1, int(img.get_width() * self.cam.zoom)),
                                     max(1, int(img.get_height() * self.cam.zoom)))
        if facing < 0:
            img = self.assets.flipped(img)
        if tint is not None:
            img = self.assets.tinted(img, tint)
        surf.blit(img, img.get_rect(midbottom=(x, y)))
        return True

    def begin_attack_anim(self) -> None:
        """每一刀开始时重抽一次表现速率（判定完全不受影响，见 feel_params.anim）。"""
        j = float(DATA.anim.get("atk_rate_jitter", 0.0))
        self._atk_rate = 1.0 if j <= 0.0 else 1.0 + _ATK_RNG.uniform(-j, j)

    def _attack_frame(self, combat) -> int:
        """按招式当前所处阶段与段内进度，取攻击素材的源帧号。

        三段独立采样：startup / active / recovery 各自用自己的帧区间，
        active 的起始帧就是命中帧，所以「画面砸中」与「判定生效」永远同一帧。
        """
        a = DATA.attacks.get(combat.attack_id or "")
        if not a:
            return 0
        anim = a.get("anim")
        if not anim:
            return 0
        s = float(a["startup_f"]) * FRAME_MS / 1000.0
        act_raw = a["active_f"]
        act = None if act_raw == "until_land" else float(act_raw) * FRAME_MS / 1000.0
        r = max(1e-6, float(a["recovery_f"]) * FRAME_MS / 1000.0)
        t = combat.t
        if t < s:
            lo, hi = anim["startup"]
            p = t / max(1e-6, s)
        elif act is None:
            if combat.land_t is None:
                lo, hi = anim["active"]
                p = 0.0
            else:
                lo, hi = anim["recovery"]
                p = (t - combat.land_t) / r
        elif t < s + act:
            lo, hi = anim["active"]
            p = (t - s) / max(1e-6, act)
        else:
            lo, hi = anim["recovery"]
            p = (t - s - act) / r
        p = min(1.0, max(0.0, p * self._atk_rate))
        return int(lo + round((hi - lo) * p))

    def _player_state(self, player, combat, dt: float = 0.0) -> tuple[str | None, int]:
        """返回（动作名, 帧号）；左右待机/下蹲帧自带朝向，不再叠加翻转。"""
        if player.dead:
            return "death", 0
        if combat.attack_id == "crouch_atk":
            # 3 帧按起手/命中/收招推进：crouch_atk_0/1/2
            p = combat.phase
            f = 0 if p == "startup" else (1 if p == "active" else 2)
            return "crouch_atk", f
        if combat.attack_id:
            return "atk", self._attack_frame(combat)
        if not player.on_ground:
            return "air", 0
        if player.sliding:
            return ("run_l" if player.facing < 0 else "run"), 0
        if getattr(player, "crouching", False):
            return ("crouch_l" if player.facing < 0 else "crouch"), 0
        self._anim_dist += abs(player.x - self._last_px)
        self._last_px = player.x
        if abs(player.vx) > 0.4:
            # 全新 24 帧顺序循环：按「移动距离」推进（脚步与位移绑定、不滑步），
            # 左右素材自带朝向，直接按 facing 选帧集、不做二次翻转。
            # 距离按一个完整循环取模，避免长时间奔跑后浮点累积漂移；
            # 用 round 而非截断，消除 0.3/0.3=0.9999 造成的重复帧/跳帧。
            dist = float(DATA.assist.get("run_frame_dist", 0.30))
            self._anim_dist %= dist * RUN_FRAME_COUNT
            frame = int(round(self._anim_dist / dist)) % RUN_FRAME_COUNT
            return ("run_l" if player.facing < 0 else "run"), frame
        # 静止待机：按朝向取左右素材，4 帧循环（每帧 0.16s）
        self._idle_t += max(0.0, dt)
        frame = int(self._idle_t / 0.16) % 4
        return ("idle_l" if player.facing < 0 else "idle"), frame

    def _draw_dash_trail(self, surf: pygame.Surface, player, x: int, y: int) -> None:
        """抢步闪行光轨：沿弹道反方向的渐隐残影，纯表现、基于 dash 计时。"""
        m = DATA.motion
        total = max(1e-6, float(m["dash_duration_ms"]) / 1000.0)
        prog = 1.0 - max(0.0, player.dash_t) / total     # 0→1
        f = 1 if player.facing > 0 else -1
        # 新跑帧自带左右朝向，按 facing 直接取帧集，残影不再二次翻转
        spr = self.assets.player("run_l" if player.facing < 0 else "run", 0)
        if spr is None:
            w = int(player.WIDTH * self.cam.ppu)
            h = int(player.STAND_H * self.cam.ppu)
        for i in range(1, 5):
            back = i * int(0.28 * self.cam.ppu)        # 身后每 11px 一段
            tx = x - f * back
            alpha = int(150 * (1.0 - i / 5.0) * (1.0 - 0.35 * prog))
            if alpha <= 0:
                continue
            if spr is not None:
                img = self.assets.tinted(spr, (60, 150, 190))
                img = self.assets.scaled(img, spr.get_width(), spr.get_height())
                img = img.copy()
                img.set_alpha(alpha)
                rect = img.get_rect(midbottom=(tx, y))
                surf.blit(img, rect)
            else:
                ghost = pygame.Surface((w, h), pygame.SRCALPHA)
                pygame.draw.rect(ghost, (120, 210, 240, alpha),
                                 pygame.Rect(0, 0, w, h), border_radius=4)
                surf.blit(ghost, (tx - w // 2, y - h))

    def _draw_player(self, surf: pygame.Surface, player, combat, debug: bool = False,
                     dt: float = 0.0) -> None:
        x, y = self.cam.to_screen(player.x, player.y)
        state, frame = self._player_state(player, combat, dt)
        spr = self.assets.player(state, frame) if state else None
        tint = (70, 55, 0) if player.invincible else None
        yscale = 0.55 if player.sliding else 1.0
        # idle/idle_l 等素材自带朝向，避免二次翻转；攻击素材原生朝左，
        # 朝右时才翻转；其余按 player.facing 翻转。
        if state in LEFT_NATIVE_STATES:
            draw_facing = -1 if player.facing > 0 else 1
        else:
            draw_facing = 1 if state in FACING_DIRECT_STATES else player.facing
        if player.dash_t > 0.0:
            self._draw_dash_trail(surf, player, x, y)
        if not self._blit_actor(surf, spr, x, y, draw_facing, yscale, tint):
            self._draw_player_fallback(surf, player)

        # 攻击判定框只在调试面板打开时绘制，常规游玩不叠加任何东西在角色上
        if debug and combat.attack_id and combat.phase in ("active", "startup"):
            box = combat.hitbox(player)
            bx, by = self.cam.to_screen(box.x, box.y + box.h)
            color = GOLD if combat.phase == "active" else DIM
            pygame.draw.rect(surf, color, pygame.Rect(bx, by, int(box.w * self.cam.ppu), int(box.h * self.cam.ppu)), 2)

    def _draw_player_fallback(self, surf: pygame.Surface, player) -> None:
        x, y = self.cam.to_screen(player.x, player.y + player.height)
        w = int(player.WIDTH * self.cam.ppu)
        h = int(player.height * self.cam.ppu)
        body = WHITE
        if player.invincible:
            body = (255, 230, 160) if int(player.invincible_t * 20) % 2 == 0 else WHITE
        pygame.draw.rect(surf, body, pygame.Rect(x - w // 2, y, w, h), border_radius=4)
        pygame.draw.rect(surf, DARK, pygame.Rect(x - w // 2, y, w, h), 2, border_radius=4)
        pygame.draw.rect(surf, RED, pygame.Rect(x - w // 2, y, w, int(h * 0.22)))
        f = 1 if player.facing > 0 else -1
        pygame.draw.circle(surf, GOLD, (x + f * int(w * 0.22), y + int(h * 0.38)), 3)

    # ------------------------------------------------------------------ 首领与投射物
    def _draw_boss(self, surf: pygame.Surface, boss) -> None:
        """按素材锚点绘制灯笼魇；死亡第 5 帧起整体压暗（素材本身已熄灯）。

        战败坠地时绕自身锚点缓慢旋转（boss.death_rot_deg），坠地拖尾残影
        画在本体下方；锚点位置用 boss_art 的同一套公式回算，保证旋转后
        灯笼边缘仍然贴地。

        登场演出时：灯笼自下而上逐段点亮（未点亮处压暗），并从 scale_from
        缓慢长到正常大小；血条与名字牌在演出结束后才出现。
        """
        x, anchor_y = self.cam.to_screen(boss.x, boss.y)
        entrance = getattr(boss, "entrance_state", "idle") == "running"
        scale = BOSS_RENDER_SCALE * self.cam.zoom   # 512px 源 → 约 317px 显示（随镜头变焦）
        rot = float(getattr(boss, "death_rot_deg", 0.0)) if boss.dead else 0.0
        if boss.dead:
            self._draw_boss_trail(surf, boss)
        spr = self.assets.boss(boss.anim_name, boss.frame)
        tint = (255, 255, 255) if boss.white_flash_t > 0 else (
            (150, 20, 20) if boss.hit_flash_t > 0 else None)
        drawn = False
        if spr is not None:
            base = self.assets.scaled(spr, int(spr.get_width() * scale), int(spr.get_height() * scale))
            if boss.facing < 0:
                base = self.assets.flipped(base)
            if entrance:
                # 登场：灯笼逐段点亮，未点亮的部分压暗成剪影
                ent = DATA.boss.get("entrance", {})
                base = light_bands(base, float(boss.entrance_lit),
                                   bands=int(ent.get("light_bands", 5)),
                                   dim=float(ent.get("light_dim", 0.22)))
            if abs(rot) > 0.01:
                eff = effective_rotation(rot, boss.facing)
                img = pygame.transform.rotate(base, eff)
                ax, ay = rotated_anchor_px(base.get_width(), base.get_height(),
                                           img.get_size(), eff, flipped=boss.facing < 0)
            else:
                img = base
                ax = BOSS_ANCHOR[0] * img.get_width()
                ay = BOSS_ANCHOR[1] * img.get_height()
            if tint is not None:
                img = self.assets.tinted(img, tint)
            if boss.dead:
                # 熄灯定格：整体压暗到约三成亮度，强化「熄灭」观感
                img = img.copy()
                img.fill((70, 70, 85), special_flags=pygame.BLEND_RGB_MULT)
            if entrance:
                # 登场：由小长到正常大小（锚点按新尺寸回算，位置不跳）
                esc = float(boss.entrance_scale)
                if abs(esc - 1.0) > 0.005:
                    nw = max(1, int(img.get_width() * esc))
                    nh = max(1, int(img.get_height() * esc))
                    img = pygame.transform.scale(img, (nw, nh))
                    ax = BOSS_ANCHOR[0] * nw
                    ay = BOSS_ANCHOR[1] * nh
            surf.blit(img, (x - ax, anchor_y - ay))
            drawn = True
        if not drawn:
            self._draw_boss_fallback(surf, boss, x, anchor_y)

        if boss.dead:
            self._draw_boss_sparks(surf, boss)     # 余烬火星画在灯笼之前
            return                          # 击败坠地后：熄灭定格，血条/护盾条/前摇警示全部移除

        if entrance:
            self._draw_boss_halo(surf, x, anchor_y, float(boss.entrance_lit))
            return                          # 登场演出中：血条/名字牌暂不出现

        # 灯笼主体血条（阶段分段）+ 上方白色护盾条
        bw = 220
        by = anchor_y - int(2.9 * self.cam.ppu)
        if boss.max_shield > 0.0 and not boss.shield_broken:
            sy = by - 12
            pygame.draw.rect(surf, (70, 70, 78), pygame.Rect(x - bw // 2, sy, bw, 6))
            shield_w = int(bw * max(0.0, boss.shield / boss.max_shield))
            if shield_w > 0:
                pygame.draw.rect(surf, WHITE, pygame.Rect(x - bw // 2, sy, shield_w, 6))
            pygame.draw.rect(surf, (200, 200, 205), pygame.Rect(x - bw // 2, sy, bw, 6), 1)
        pygame.draw.rect(surf, (40, 20, 20), pygame.Rect(x - bw // 2, by, bw, 8))
        pygame.draw.rect(surf, RED, pygame.Rect(x - bw // 2, by, int(bw * max(0.0, boss.hp / boss.max_hp)), 8))
        pygame.draw.rect(surf, GOLD, pygame.Rect(x - bw // 2, by, bw, 8), 1)
        lab = self.font_s.render(f"{boss.name} · {boss.phase_name}", True, GOLD)
        plate_w = lab.get_width() + 12
        name_plate = pygame.Surface((plate_w, lab.get_height() + 4), pygame.SRCALPHA)
        name_plate.fill((0, 0, 0, 120))
        surf.blit(name_plate, (x - plate_w // 2, by - 24))
        surf.blit(lab, (x - lab.get_width() // 2, by - 22))

        # 前摇警示：与巡逻兵一致，蓄力条满即命中
        if boss.is_attacking and boss.startup_s > 0.0:
            prog = max(0.0, min(1.0, boss.t / boss.startup_s))
            pygame.draw.rect(surf, ORANGE, pygame.Rect(x - 24, by - 10, int(48 * prog), 4))
            pygame.draw.circle(surf, ORANGE, (x, by - 18), 5)

    # ------------------------------------------------------------------ 登场演出
    @staticmethod
    def _radial_rings(surf: pygame.Surface, cx: float, cy: float,
                      r0: float, r1: float, a0: int, a1: int,
                      color=(0, 0, 0), steps: int = 28) -> None:
        """用同心环铺出径向渐变。

        环与环互不重叠，因此每圈的 alpha 不会被叠加，可以得到干净的衰减：
        a0 → a1 为半径 r0 → r1 处的 alpha 变化。
        """
        span = max(1.0, r1 - r0)
        step = span / max(1, steps)
        for i in range(steps):
            ra = r0 + i * step
            t = i / max(1, steps - 1)
            a = int(round(a0 + (a1 - a0) * t))
            if a <= 0:
                continue
            pygame.draw.circle(surf, (color[0], color[1], color[2], a),
                               (int(cx), int(cy)), int(ra + step),
                               max(1, int(step) + 1))

    def _halo_surface(self, r: int) -> pygame.Surface:
        """复用的光晕画布（半透明），避免每帧新建大表面。"""
        if self._halo_surf is None or self._halo_surf.get_width() != r * 2:
            self._halo_surf = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
        return self._halo_surf

    def _spot_surface(self) -> pygame.Surface:
        """复用的聚光压暗画布（整屏半透明）。"""
        if self._spot_surf is None:
            self._spot_surf = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        return self._spot_surf

    def _draw_boss_halo(self, surf: pygame.Surface, cx: int, cy: int, lit: float) -> None:
        """灯笼点亮时的暖色光晕：由中心向外衰减。"""
        if lit <= 0.02:
            return
        r = 240
        layer = self._halo_surface(r)
        layer.fill((0, 0, 0, 0))
        self._radial_rings(layer, r, r, 10.0, float(r), int(150 * lit), 0,
                           color=(255, 168, 74), steps=26)
        surf.blit(layer, (cx - r, cy - r))

    def _spot_strength(self, boss) -> float:
        """聚光强度：推镜时淡入，尾声时淡出。"""
        ent = DATA.boss.get("entrance", {})
        dur = max(0.1, float(ent.get("duration_s", 2.6)))
        t = float(getattr(boss, "entrance_t", 0.0))
        fade_in = min(1.0, t / 0.35)
        fade_out = min(1.0, max(0.0, (dur - t) / 0.80))
        return fade_in * fade_out

    def _draw_spotlight(self, surf: pygame.Surface, boss) -> None:
        """登场聚光：四周压暗，把视线压到首领身上。

        性能：外圈 alpha 恒定，改为一次整屏矩形填充；只有内圈的渐变
        需要 26 个同心环（实测省掉外圈 26 环后约省 1.3ms/帧）。
        """
        ent = DATA.boss.get("entrance", {})
        if not ent.get("spotlight", True):
            return
        strength = self._spot_strength(boss)
        if strength <= 0.01:
            return
        radius = float(ent.get("spot_radius", 430))
        alpha = int(float(ent.get("spot_alpha", 150)) * strength)
        layer = self._spot_surface()
        layer.fill((0, 0, 0, 0))
        x, y = self.cam.to_screen(boss.x, boss.y)
        # 内圈：亮度由中心向外爬升（14 环足够平滑）；
        # 外圈：alpha 恒定，12 个大环即可铺到屏幕四角（原来是 26 环，实测多耗 1.3ms）。
        self._radial_rings(layer, x, y, radius * 0.34, radius, 0, alpha,
                           color=(0, 0, 0), steps=14)
        far = max(radius * 2.0, 1700.0)
        self._radial_rings(layer, x, y, radius, far, alpha, alpha,
                           color=(0, 0, 0), steps=12)
        surf.blit(layer, (0, 0))

    def _draw_boss_trail(self, surf: pygame.Surface, boss) -> None:
        """坠地拖尾：沿坠落轨迹留下渐隐的灯笼残影（余烬色）。

        采样之间的角度差很小（每秒约 18°），因此整串残影共用同一张旋转图，
        只改 alpha，既看不出差别也省下逐帧旋转的开销。
        """
        trail = getattr(boss, "death_trail", None)
        if not trail:
            return
        fx = DATA.boss.get("death_fx", {})
        life = max(0.05, float(fx.get("trail_life_s", 0.45)))
        spr = self.assets.boss("death", boss.frame)
        if spr is None:
            return
        scale = BOSS_RENDER_SCALE
        base = self.assets.scaled(spr, int(spr.get_width() * scale), int(spr.get_height() * scale))
        if boss.facing < 0:
            base = self.assets.flipped(base)
        eff = effective_rotation(float(trail[-1]["rot"]), boss.facing)
        img = pygame.transform.rotate(base, eff)
        # 余烬化：加色叠一层暖光，形成熄灭灯笼的余温拖尾
        img = img.copy()
        img.fill((96, 42, 14), special_flags=pygame.BLEND_RGB_ADD)
        ax, ay = rotated_anchor_px(base.get_width(), base.get_height(),
                                   img.get_size(), eff, flipped=boss.facing < 0)
        for s in trail:
            k = 1.0 - max(0.0, min(1.0, float(s["age"]) / life))
            alpha = int(120 * k * k)
            if alpha <= 3:
                continue
            img.set_alpha(alpha)
            gx, gy = self.cam.to_screen(float(s["x"]), float(s["y"]))
            surf.blit(img, (gx - ax, gy - ay))
        img.set_alpha(None)

    def _draw_boss_sparks(self, surf: pygame.Surface, boss) -> None:
        """坠落余烬：画在灯笼之前，形成从身上甩出的火星拖尾。"""
        for s in getattr(boss, "death_sparks", ()) or ():
            k = 1.0 - max(0.0, min(1.0, float(s["age"]) / max(1e-6, float(s["life"]))))
            x, y = self.cam.to_screen(float(s["x"]), float(s["y"]))
            r = max(1, int(float(s["r"]) * (0.4 + 0.6 * k)))
            if r >= 2:
                pygame.draw.circle(surf, (255, 168, 62), (x, y), r)
            pygame.draw.circle(surf, (255, 240, 205), (x, y), 1)

    def _draw_boss_fallback(self, surf, boss, x: int, y: int) -> None:
        """缺图回退：红色圆灯 + 金环，保证功能可验收。"""
        r = int(1.0 * self.cam.ppu)
        col = (90, 18, 24) if boss.dead else ((220, 40, 50) if boss.hit_flash_t <= 0 else (255, 120, 120))
        pygame.draw.circle(surf, col, (x, y - r), r)
        pygame.draw.circle(surf, GOLD, (x, y - r), r, 3)
        pygame.draw.circle(surf, ORANGE, (x, y - r), r // 3)

    def _draw_fireball(self, surf: pygame.Surface, fb) -> None:
        x, y = self.cam.to_screen(fb.x, fb.y)
        # 紧凑火球素材：去掉透明留白后按可见尺寸放大，普通 300px / 巨型 500px。
        # 素材亮头（顶部）朝 +x，按弹道角旋转，使「中心→顶部」连线指向目标。
        spr = self.assets.boss_fireball_tight(fb.frame)
        if spr is not None and spr.get_width() > 0 and spr.get_height() > 0:
            visible = max(1, int(fb.render_px * self.cam.zoom))
            scale = visible / max(spr.get_width(), spr.get_height())
            w = max(1, int(round(spr.get_width() * scale)))
            h = max(1, int(round(spr.get_height() * scale)))
            img = self.assets.scaled(spr, w, h)
            if fb.owner == "player":
                img = self.assets.tinted(img, (0, 70, 80))
            if fb.state == "dying":
                k = max(0.0, 1.0 - fb.die_t / 0.08)
                img = self.assets.scaled(img, max(1, int(w * k)), max(1, int(h * k)))
            img = self.assets.rotated(img, fb.angle_deg)
            surf.blit(img, img.get_rect(center=(x, y)))
            return
        # 缺图回退
        col = (90, 200, 210) if fb.owner == "player" else ORANGE
        base_r = max(6, int(fb.radius * self.cam.ppu))
        radius = base_r if fb.state != "dying" else max(2, int(base_r * max(0.0, 1.0 - fb.die_t / 0.08)))
        pygame.draw.circle(surf, col, (x, y), radius)
        pygame.draw.circle(surf, GOLD, (x, y), max(2, radius // 2))

    def _draw_enemy(self, surf: pygame.Surface, e) -> None:
        x, y = self.cam.to_screen(e.x, e.y)
        if e.dead:
            if e.death_t > 0.8:
                return
            self._blit_actor(surf, self.assets.enemy("defeat", int(e.death_t / 0.12)), x, y, e.facing)
            return

        state = {"patrol": "walk", "chase": "walk", "startup": "attack1", "active": "attack2",
                 "recovery": "attack1", "stun": "block", "launched": "attack2"}.get(e.state)
        tint = (255, 255, 255) if e.white_flash_t > 0 else (
            (140, 20, 20) if e.hit_flash_t > 0 else None)
        if not self._blit_actor(surf, self.assets.enemy(state) if state else None, x, y, e.facing, 1.0, tint):
            self._draw_enemy_fallback(surf, e)

        w = int(e.w * self.cam.ppu)
        # 血条
        bw = w + 12
        pygame.draw.rect(surf, (60, 20, 20), pygame.Rect(x - bw // 2, y - 160, bw, 5))
        pygame.draw.rect(surf, RED, pygame.Rect(x - bw // 2, y - 160, int(bw * e.hp / e.max_hp), 5))
        # 攻击前摇警示
        if e.state == "startup":
            prog = e.t / max(1e-6, e.startup_s)
            pygame.draw.rect(surf, ORANGE, pygame.Rect(x - 16, y - 186, int(32 * prog), 4))
            pygame.draw.circle(surf, ORANGE, (x, y - 196), 5)
        elif e.state == "active":
            hb = e.attack_hitbox()
            hx, hy = self.cam.to_screen(hb.x, hb.y + hb.h)
            pygame.draw.rect(surf, ORANGE, pygame.Rect(hx, hy, int(hb.w * self.cam.ppu), int(hb.h * self.cam.ppu)), 2)

    def _draw_enemy_fallback(self, surf: pygame.Surface, e) -> None:
        x, y = self.cam.to_screen(e.x, e.y + e.h)
        w = int(e.w * self.cam.ppu)
        h = int(e.h * self.cam.ppu)
        col = (255, 255, 255) if e.white_flash_t > 0 else (
            (200, 60, 60) if e.hit_flash_t > 0 else (168, 168, 172))
        if e.state == "stun":
            col = (120, 120, 200)
        pygame.draw.rect(surf, col, pygame.Rect(x - w // 2, y, w, h), border_radius=4)
        pygame.draw.rect(surf, DARK, pygame.Rect(x - w // 2, y, w, h), 2, border_radius=4)

    # ------------------------------------------------------------------ HUD
    def draw_hud(self, surf, player, energy, combat, elapsed, level,
                 streak: int = 0, status: str = "", status_color=GOLD,
                 dt: float = 0.0) -> None:
        """常规 HUD：左上生命/鼓劲、右上统计、下沿唯一状态条。

        不接收 music / judgement：节拍与合拍结果只通过音频传达，
        中央游玩区不绘制任何界面元素。dt 驱动资源条特效，默认 0 兼容测试调用。
        """
        # 左上：常驻资源读数（颜色/特效由 BarFx 计算，数值本身完全不改动）
        self._energy_fx.scale = float(energy.max)
        self._bar(surf, 24, 24, 240, 16, self._hp_fx,
                  player.hp / float(DATA.combat["player_hp"]), "生命", dt)
        self._bar(surf, 24, 54, 240, 16, self._energy_fx, energy.ratio, "鼓劲", dt)

        # 右上：常驻统计（不再显示板式 / BPM / 拍相位）
        t1 = self.font_m.render(f"槌花 {combat.hit_count}   合拍连段 {streak}", True, WHITE)
        t2 = self.font_m.render(f"用时 {elapsed:5.1f}s / 目标 {level.target_time_s:.0f}s", True, GREY)
        plate_w = max(t1.get_width(), t2.get_width()) + 24
        plate = pygame.Surface((plate_w, 62), pygame.SRCALPHA)
        plate.fill((0, 0, 0, 115))
        surf.blit(plate, (SCREEN_W - 12 - plate_w, 16))
        surf.blit(t1, (SCREEN_W - 24 - t1.get_width(), 24))
        surf.blit(t2, (SCREEN_W - 24 - t2.get_width(), 54))

        self._draw_status(surf, status, status_color)

    @staticmethod
    def _bar_color(fx: BarFx, ratio: float) -> tuple[int, int, int]:
        """颜色只由当前值与内部动画时钟决定，与玩法数值无关。"""
        ratio = max(0.0, min(1.0, float(ratio)))
        if fx.kind == "hp":
            if ratio <= 1e-3:
                return BAR_HP_EMPTY
            if ratio > 0.60:
                return BAR_HP_HIGH
            if ratio > 0.30:
                return BAR_HP_MID
            hz = 5.0 if ratio <= 0.15 else 3.3
            wave = 0.5 + 0.5 * math.sin(2.0 * math.pi * hz * fx.clock)
            return _mix(BAR_HP_DARK, BAR_HP_LOW, 0.15 + 0.85 * wave)
        if ratio >= 1.0 - 1e-6:
            return BAR_EN_FULL
        if ratio >= 0.75:
            return BAR_EN_HIGH
        if ratio >= 0.25:
            return BAR_EN_MID
        return BAR_EN_LOW

    @staticmethod
    def _bar_sweep(ov: pygame.Surface, rect: pygame.Rect, clock: float,
                   period: float, color, max_alpha: int) -> None:
        """低透明度高光沿条面扫过；周期与相位完全由内部时钟决定。"""
        phase = (clock % max(0.01, period)) / max(0.01, period)
        sx = rect.left - 32 + int(phase * (rect.width + 64))
        clip = ov.get_clip()
        ov.set_clip(rect)
        for i, factor in enumerate((0.25, 0.6, 1.0)):
            a = int(max_alpha * factor)
            pygame.draw.rect(ov, (*color, a),
                             pygame.Rect(sx + i * 8, rect.top, 8, rect.height))
        ov.set_clip(clip)

    def _bar(self, surf, x, y, w, h, fx: BarFx, ratio: float,
             label: str, dt: float = 0.0) -> None:
        """绘制一条资源条：静态配色分层 + 事件驱动特效，全部约束在条外扩 4px 内。"""
        fx.update(ratio, dt)
        ratio = max(0.0, min(1.0, float(ratio)))
        color = self._bar_color(fx, ratio)

        shake_x = x
        if fx.shake_t > 0.0:
            amp = BAR_SHAKE_PX * fx.shake_t / BAR_SHAKE_S
            shake_x += int(round(amp * math.sin(fx.clock * 2.0 * math.pi * 28.0)))
        rect = pygame.Rect(shake_x, y, w, h)
        pygame.draw.rect(surf, (40, 40, 44), rect, border_radius=3)
        fill_w = int(w * max(0.0, min(1.0, fx.shown)))
        if fill_w > 0:
            pygame.draw.rect(surf, color, pygame.Rect(shake_x, y, fill_w, h), border_radius=3)
        pygame.draw.rect(surf, (90, 90, 96), rect, 1, border_radius=3)

        ov = pygame.Surface((w + 8, h + 8), pygame.SRCALPHA)
        bar_local = pygame.Rect(4, 4, w, h)
        ov.set_clip(bar_local)

        # 残影：旧值到新值之间正在收缩的一段，直观显示「掉了多少 / 消耗了多少」
        if fx.ghost_t > 0.0 and fx.ghost_from > ratio:
            hi = ratio + (fx.ghost_from - ratio) * (fx.ghost_t / fx.ghost_duration)
            gw = max(1, int((hi - ratio) * w))
            ghost_col = (70, 14, 22) if fx.kind == "hp" else (120, 66, 12)
            pygame.draw.rect(ov, (*ghost_col, 205),
                             pygame.Rect(4 + int(ratio * w), 4, gw, h))

        # 白闪 / 回血扫光 / 满堂彩横扫
        if fx.flash_t > 0.0:
            alpha = int(210 * fx.flash_t / fx.flash_duration)
            if fx.sweep:
                self._bar_sweep(ov, bar_local, fx.clock, max(0.05, fx.flash_duration),
                                fx.flash_color, alpha)
            else:
                pygame.draw.rect(ov, (*fx.flash_color, alpha), bar_local)

        # 满槽常驻高光扫过（1.2s 周期，alpha 140 以在明亮背景上仍清晰可见）
        if fx.kind == "energy" and ratio >= 1.0 - 1e-6:
            self._bar_sweep(ov, bar_local, fx.clock, BAR_FULL_SWEEP_S, (255, 240, 190), 140)

        # 大增量粒子：沿条面从边缘向后散出，全部裁剪在条内
        if fx.particle_t > 0.0:
            age = BAR_PARTICLE_S - fx.particle_t
            for i in range(3):
                px = 4 + fill_w - int(age * (46 + 18 * i))
                py = 4 + h * (0.25 + 0.25 * i) + 3.0 * math.sin(age * 26.0 + i)
                if bar_local.left <= px <= bar_local.right:
                    a = int(220 * max(0.0, 1.0 - age / BAR_PARTICLE_S))
                    pygame.draw.circle(ov, (255, 232, 150, a), (int(px), int(py)), 2)

        # 鼓劲领先边缘：主动获得为亮金，衰减为琥珀褐
        if fx.kind == "energy" and fill_w > 0:
            edge_w = min(6, w - max(0, fill_w - 6))
            edge_col = (150, 88, 20, 190) if fx.decay else (255, 215, 90, 210)
            pygame.draw.rect(ov, edge_col,
                             pygame.Rect(4 + max(0, fill_w - 6), 4, edge_w, h))
        ov.set_clip(None)

        # 低血警示描边 / 满槽双层脉冲描边（外扩不超过 4px）
        if fx.kind == "hp" and 0.0 < ratio <= 0.30:
            hz = 5.0 if ratio <= 0.15 else 3.3
            wave = 0.5 + 0.5 * math.sin(2.0 * math.pi * hz * fx.clock)
            pygame.draw.rect(ov, (*GOLD, int(90 + 150 * wave)),
                             pygame.Rect(2, 2, w + 4, h + 4), 2)
        if fx.kind == "energy" and ratio >= 1.0 - 1e-6:
            wave = 0.5 + 0.5 * math.sin(2.0 * math.pi * 2.0 * fx.clock)
            pygame.draw.rect(ov, (*BAR_EN_FULL, int(110 + 130 * wave)),
                             pygame.Rect(2, 2, w + 4, h + 4), 2)
            pygame.draw.rect(ov, (*BAR_EN_FULL, int(60 + 90 * wave)),
                             pygame.Rect(0, 0, w + 8, h + 8), 1)
        surf.blit(ov, (shake_x - 4, y - 4))

        lab = self.font_s.render(label, True, WHITE)
        surf.blit(lab, (x + w + 10, y))

    def _draw_status(self, surf, text: str, color) -> None:
        """下沿唯一状态条：瞬态消息、满堂彩提示与 Boss 提示共用，无内容时不绘制。"""
        if not text:
            return
        lab = self.font_m.render(text, True, color)
        box_w = min(SCREEN_W - 48, lab.get_width() + 32)
        x = (SCREEN_W - box_w) // 2
        plate = pygame.Surface((box_w, 34), pygame.SRCALPHA)
        plate.fill((0, 0, 0, 170))
        pygame.draw.rect(plate, (*color[:3], 210), pygame.Rect(0, 0, box_w, 34), 1)
        surf.blit(plate, (x, HUD_STATUS_Y))
        surf.blit(lab, (x + (box_w - lab.get_width()) // 2, HUD_STATUS_Y + 5))

    # ------------------------------------------------------------------ 面板
    def draw_debug_panel(self, surf, lines: list[str], title: str = "运行诊断面板 (F1)") -> None:
        pad = 10
        w = 470
        h = 24 + len(lines) * 20
        x = 16
        y = SCREEN_H - h - 16 - HUD_STATUS_BAND_H   # 不占用下沿状态条
        panel = pygame.Surface((w, h), pygame.SRCALPHA)
        panel.fill((0, 0, 0, 185))
        surf.blit(panel, (x, y))
        t = self.font_m.render(title, True, GOLD)
        surf.blit(t, (x + pad, y + 4))
        for i, ln in enumerate(lines):
            s = self.font_s.render(ln, True, WHITE)
            surf.blit(s, (x + pad, y + 26 + i * 20))

    def draw_feel_panel(self, surf, rows: list[tuple[str, str]], selected: int) -> None:
        w = 430
        h = 30 + len(rows) * 22
        x = SCREEN_W - w - 16
        y = 140
        panel = pygame.Surface((w, h), pygame.SRCALPHA)
        panel.fill((0, 0, 0, 190))
        surf.blit(panel, (x, y))
        t = self.font_m.render("手感参数面板  [↑↓ 选择  ←→ 调整]", True, GOLD)
        surf.blit(t, (x + 10, y + 6))
        for i, (name, val) in enumerate(rows):
            col = WHITE if i == selected else GREY
            mark = "▶" if i == selected else " "
            s = self.font_s.render(f"{mark} {name:<22} {val}", True, col)
            surf.blit(s, (x + 10, y + 32 + i * 22))

    def draw_center_text(self, surf, main: str, sub: str = "", color=WHITE) -> None:
        m = self.font_xl.render(main, True, color)
        surf.blit(m, (SCREEN_W // 2 - m.get_width() // 2, SCREEN_H // 2 - 60))
        if sub:
            s = self.font_m.render(sub, True, GREY)
            surf.blit(s, (SCREEN_W // 2 - s.get_width() // 2, SCREEN_H // 2 + 6))

    def draw_help(self, surf, lines: list[str]) -> None:
        for i, ln in enumerate(lines):
            s = self.font_s.render(ln, True, GREY)
            surf.blit(s, (16, 150 + i * 20))

    # ------------------------------------------------------------------ 主菜单
    def draw_menu(self, surf, index: int, items: list[str], t: float) -> None:
        """绘制主菜单：标题 + 竖向菜单项 + 鼓点呼吸的选框。

        index 为当前选中项；t 为运行时间（秒），用于动画相位。
        """
        # 背景：墨色打底，向中心轻微提亮，制造舞台聚焦感
        base = pygame.Surface((SCREEN_W, SCREEN_H))
        cx, cy = SCREEN_W // 2, SCREEN_H // 2
        for y in range(SCREEN_H):
            d = abs(y - cy) / cy
            col = self._lerp((24, 22, 26), (8, 8, 10), max(0.0, min(1.0, d)))
            pygame.draw.line(base, col, (0, y), (SCREEN_W, y))
        surf.blit(base, (0, 0))

        # 舞台地面：底部一条红金横带，作为标题与菜单的视觉落点
        pygame.draw.rect(surf, (40, 20, 22), pygame.Rect(0, int(SCREEN_H * 0.80), SCREEN_W, int(SCREEN_H * 0.20)))
        pygame.draw.rect(surf, RED, pygame.Rect(0, int(SCREEN_H * 0.80), SCREEN_W, 4))

        # 标题：优先用像素字图；缺图时回退到程序渲染文字
        sub = "· Project Drumbeat ·  潮汕英歌舞"
        title_bottom = 0
        title_img = self.assets.ui("title")
        if title_img is not None:
            # 缩放到合适尺寸（保持像素风格，最近邻放大）
            tw = int(title_img.get_width() * 1.7)
            th = int(title_img.get_height() * 1.7)
            title_img = self.assets.scaled(title_img, tw, th)
            ty = int(SCREEN_H * 0.10)
            surf.blit(title_img, (cx - title_img.get_width() // 2, ty))
            title_bottom = ty + title_img.get_height()
        else:
            title = "踏   鼓"
            for dy in range(2, 5):
                ts = self.font_xl.render(title, True, (40, 6, 10))
                surf.blit(ts, (cx - ts.get_width() // 2 + dy, int(SCREEN_H * 0.18) + dy))
            ts = self.font_xl.render(title, True, RED)
            surf.blit(ts, (cx - ts.get_width() // 2, int(SCREEN_H * 0.18)))
            title_bottom = int(SCREEN_H * 0.18) + ts.get_height()

        # 副标题（紧贴标题下方）
        sub_y = title_bottom + 4
        ss = self.font_s.render(sub, True, GOLD)
        surf.blit(ss, (cx - ss.get_width() // 2, sub_y))

        # 标题下装饰横线（红金双线）
        deco_w = 320
        deco_y = sub_y + ss.get_height() + 6
        pygame.draw.line(surf, GOLD, (cx - deco_w // 2, deco_y), (cx + deco_w // 2, deco_y), 2)
        pygame.draw.line(surf, RED, (cx - deco_w // 2, deco_y + 6), (cx + deco_w // 2, deco_y + 6), 2)

        # 菜单项：竖向排列，选中项金色放大 + 左侧鼓点呼吸标记
        start_y = int(SCREEN_H * 0.55)
        gap = 46
        for i, name in enumerate(items):
            y = start_y + i * gap
            sel = (i == index)
            font = self.font_l if sel else self.font_m
            color = GOLD if sel else WHITE
            # 选中的呼吸：随鼓点节奏轻微缩放（1.0 ~ 1.08）
            scale = 1.0 + 0.08 * (0.5 + 0.5 * math.sin(t * 2.0 * math.pi * 2.0)) if sel else 1.0
            lab = font.render(name, True, color)
            if scale != 1.0:
                lab = pygame.transform.smoothscale(
                    lab, (int(lab.get_width() * scale), int(lab.get_height() * scale)))
            surf.blit(lab, (cx - lab.get_width() // 2, y - lab.get_height() // 2))
            # 选中标记：左侧鼓槌小红点（呼吸）
            if sel:
                r = 7 + 3 * (0.5 + 0.5 * math.sin(t * 2.0 * math.pi * 2.0))
                pygame.draw.circle(surf, GOLD, (cx - lab.get_width() // 2 - 26, y), int(r))
                pygame.draw.circle(surf, RED, (cx - lab.get_width() // 2 - 26, y), int(r), 2)

        # 底部操作提示
        hint = self.font_s.render("↑↓ 选择     回车 确认     Esc 返回     关闭窗口退出游戏", True, GREY)
        surf.blit(hint, (cx - hint.get_width() // 2, SCREEN_H - 44))

    # ------------------------------------------------------------------ 按键示意图
    def draw_keycap(self, surf, label: str, x: int, y: int, scale: float = 1.0,
                    color=WHITE, pressed: bool = False) -> tuple[int, int]:
        """绘制一个像素风键帽，返回 (宽, 高)。

        label 为按键名（如 "A"、"空格"、"J"、"Shift"）；pressed 时键帽下沉、变亮。
        """
        font = self.font_m
        # 先算文字尺寸决定键帽大小
        txt = font.render(label, True, color)
        pad_x, pad_y = 14, 8
        w = txt.get_width() + pad_x * 2
        h = txt.get_height() + pad_y * 2
        # 像素块尺寸（越大越"像素"）
        px = 3

        # 立体：底部深色阴影 + 侧面，模拟键帽厚度
        side = 4 if pressed else 6
        # 侧面（深色）
        pygame.draw.rect(surf, (24, 24, 28),
                         pygame.Rect(x, y + side, w, h))
        # 顶面（主体）
        top_col = (70, 70, 78) if not pressed else (96, 96, 106)
        pygame.draw.rect(surf, top_col, pygame.Rect(x, y, w, h))
        # 顶面高光（上边缘提亮）
        pygame.draw.rect(surf, (120, 120, 132), pygame.Rect(x + 3, y + 3, w - 6, 3))
        # 描边
        pygame.draw.rect(surf, (12, 12, 14), pygame.Rect(x, y, w, h), 1)
        # 按键文字（居中）
        surf.blit(txt, (x + (w - txt.get_width()) // 2,
                        y + side // 2 + (h - txt.get_height()) // 2))
        return w, h + side

    def draw_key_row(self, surf, labels: list[str], x: int, y: int, gap: int = 8,
                     scale: float = 1.0) -> None:
        """水平排列一串键帽（用于按键示意图）。"""
        cx = x
        for lab in labels:
            w, _ = self.draw_keycap(surf, lab, cx, y, scale)
            cx += w + gap

    # ------------------------------------------------------------------ 跟拍引导
    def draw_beat_hint(self, surf, beat_pos: float, bpm: float) -> None:
        """下沿细条：显示本拍推进，并在下一拍到来前 120ms 起亮金闪烁。

        只在手势模式里显示（键盘模式保持「音频单通道」的原始设计）。
        刻意压到 6px 高、贴着下沿状态带，不侵入中央游玩区。
        """
        if bpm <= 0.0:
            return
        period = 60.0 / bpm
        frac = float(beat_pos) - math.floor(float(beat_pos))
        w, h = 260, 6
        x = (SCREEN_W - w) // 2
        y = SCREEN_H - 74
        # 底板：半透明深色，避免亮背景下看不清
        plate = pygame.Surface((w + 10, h + 10), pygame.SRCALPHA)
        plate.fill((10, 10, 12, 120))
        surf.blit(plate, (x - 5, y - 5))
        pygame.draw.rect(surf, (58, 54, 48), pygame.Rect(x, y, w, h))
        lead = min(0.45, 0.12 / period)          # 提前量占一拍的比例
        near = frac >= 1.0 - lead
        if near:
            # 临近拍点：金色闪烁，越接近越亮
            k = (frac - (1.0 - lead)) / max(1e-6, lead)
            glow = (239, int(159 + 60 * (1.0 - k)), int(39 + 60 * (1.0 - k)))
            width = w - int(w * k)               # 剩余待走的格子
            pygame.draw.rect(surf, glow, pygame.Rect(x + w - width, y, width, h))
            pygame.draw.rect(surf, (255, 236, 190), pygame.Rect(x, y - 2, w, 1))
        else:
            pygame.draw.rect(surf, (150, 126, 60), pygame.Rect(x, y, int(w * frac), h))
        # 每拍四分的位置刻度，帮玩家感知小节
        for i in range(1, 4):
            tx = x + w * i // 4
            pygame.draw.rect(surf, (24, 22, 20), pygame.Rect(tx, y, 1, h))
