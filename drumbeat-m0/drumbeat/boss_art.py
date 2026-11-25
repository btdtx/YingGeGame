"""灯笼魇素材几何：旋转锚点与贴地深度。

首领战败坠地时要绕自身锚点缓慢旋转 30°，并要求「灯笼边缘贴地」。
贴地深度取决于旋转之后的**真实像素轮廓**（alpha 超过阈值的可见范围），
不能凭经验写死常数——素材四周还有一圈几乎不可见的半透明余晕，
一旦把余晕算进去，首领会明显悬空或陷进地里。

因此这里直接从末帧素材的像素算出：

    depth(θ) = max over 可见像素 of ( 绕锚点旋转 θ 后相对锚点的向下距离 )

再按渲染缩放换算成世界单位，供 boss.py 决定落地时锚点的高度，
hud.py 用同一套公式把锚点对回屏幕坐标，两者始终一致。
"""
from __future__ import annotations

import math
import os

import numpy as np
import pygame

from .config import PIXELS_PER_UNIT, asset_dir

# 与 hud.Renderer._draw_boss 使用的缩放保持一致（512px 源 → 约 317px 显示）
BOSS_RENDER_SCALE = 0.62
# 素材包统一锚点（归一化），对应 512×512 画布上的 (270,312)
BOSS_ANCHOR = (0.52734375, 0.609375)
ANCHOR_PX = (270, 312)
# 战败末帧：完全熄灯的定格姿态
DEATH_FRAME = "characters/boss/death/death_06.png"
# 「灯笼本体」＝圆形躯干（素材说明：中心 (256,240)、直径约 190px）。
# 触地只取这个圆：流苏、中国结、利爪、蝙蝠翼都悬在圆外，不参与贴地计算，
# 圆内也只保留真实可见像素，因此轮廓缺口不会被当成实体。
BODY_CENTER = (256, 240)
BODY_RADIUS = 95
# alpha 阈值：素材四周有 alpha 1~8 的极淡余晕，不计入可见轮廓
ALPHA_MIN = 8

_mask: np.ndarray | None = None            # 布尔数组，索引顺序 [x, y]
_depth_cache: dict[tuple, float] = {}


def alpha_mask() -> np.ndarray:
    """末帧素材的可见轮廓（[x, y] 索引的布尔数组），结果缓存。"""
    global _mask
    if _mask is None:
        path = os.path.join(asset_dir(), DEATH_FRAME)
        surf = pygame.image.load(path)
        try:
            surf = surf.convert_alpha()
        except pygame.error:
            pass                              # 无显示设备时保留原始 alpha 通道
        arr = pygame.surfarray.array_alpha(surf)      # 形状 [x, y]
        _mask = arr > ALPHA_MIN
    return _mask


def contact_depth_px(angle_deg: float,
                     center: tuple[int, int] = BODY_CENTER,
                     radius: int = BODY_RADIUS) -> float:
    """旋转后「灯笼本体」最低点相对锚点的向下距离（源像素，向下为正）。"""
    key = (round(float(angle_deg), 3), tuple(center), int(radius))
    hit = _depth_cache.get(key)
    if hit is not None:
        return hit
    mask = alpha_mask()
    xi, yi = np.nonzero(mask)
    inside = ((xi - center[0]) ** 2 + (yi - center[1]) ** 2) <= radius * radius
    dx = (xi[inside] - ANCHOR_PX[0]).astype(np.float64)
    dy = (yi[inside] - ANCHOR_PX[1]).astype(np.float64)
    th = math.radians(float(angle_deg))
    depth = float(np.max(-dx * math.sin(th) + dy * math.cos(th)))
    _depth_cache[key] = depth
    return depth


def visible_contact_depth_px(rot_deg: float, facing: int) -> float:
    """实际渲染出来的姿态（含水平镜像）的贴地深度（源像素）。

    渲染顺序是「先水平镜像、再按 effective_rotation 旋转」，所以这里
    严格复刻 hud._draw_boss 的变换：镜像使 dx 取反，旋转角取有效角。
    镜像不改变竖直方向的高低，因此两个朝向的深度天然一致。
    """
    key = ("visible", round(float(rot_deg), 3), int(facing))
    hit = _depth_cache.get(key)
    if hit is not None:
        return hit
    mask = alpha_mask()
    xi, yi = np.nonzero(mask)
    inside = ((xi - BODY_CENTER[0]) ** 2 + (yi - BODY_CENTER[1]) ** 2) <= BODY_RADIUS ** 2
    dx = (xi[inside] - ANCHOR_PX[0]).astype(np.float64)
    dy = (yi[inside] - ANCHOR_PX[1]).astype(np.float64)
    if facing < 0:
        dx = -dx                      # 水平镜像：相对锚点的横向偏移取反
    th = math.radians(effective_rotation(rot_deg, facing))
    depth = float(np.max(-dx * math.sin(th) + dy * math.cos(th)))
    _depth_cache[key] = depth
    return depth


def sit_offset_units(rot_deg: float, facing: int = 1) -> float:
    """锚点需要离地多少世界单位，灯笼边缘才正好贴地。"""
    depth = visible_contact_depth_px(rot_deg, facing)
    return depth * BOSS_RENDER_SCALE / PIXELS_PER_UNIT


def effective_rotation(rot_deg: float, facing: int) -> float:
    """水平翻转会镜像旋转方向：面朝左时等价于反向旋转。

    返回的是「素材本地坐标系中的实际旋转角」，hud 的绘制角度与
    贴地深度都用它，保证看到的姿态与落点一致。
    """
    return float(rot_deg) if facing >= 0 else -float(rot_deg)


def rotated_anchor_px(base_w: int, base_h: int, rot_size: tuple[int, int],
                      angle_deg: float, anchor: tuple[float, float] = BOSS_ANCHOR,
                      flipped: bool = False) -> tuple[float, float]:
    """旋转后图像中锚点的位置（像素）。

    base_w/base_h 为旋转前尺寸，rot_size 为 pygame.transform.rotate 的输出尺寸。
    旋转绕图像中心进行（angle>0 为逆时针），画布按新尺寸对称扩展、旧中心映射到新中心；
    flipped 表示该图像已水平镜像，锚点 x 随之反转。
    """
    ax = anchor[0] * base_w
    ay = anchor[1] * base_h
    if flipped:
        ax = base_w - ax
    th = math.radians(float(angle_deg))
    cx, cy = base_w / 2.0, base_h / 2.0
    dx, dy = ax - cx, ay - cy
    ncx, ncy = rot_size[0] / 2.0, rot_size[1] / 2.0
    return (ncx + dx * math.cos(th) + dy * math.sin(th),
            ncy - dx * math.sin(th) + dy * math.cos(th))


# ------------------------------------------------------------------ 登场：逐段点亮
def light_bands(img: pygame.Surface, lit: float, bands: int = 5,
                dim: float = 0.22, source_size: int = 512) -> pygame.Surface:
    """把灯笼按横向骨牌逐段点亮（登场演出用）。

    lit 为 0..1 的点亮比例，点亮顺序**自下而上**（烛火在灯底）。
    未点亮的像素压暗到 dim 亮度，点亮前沿留一层暖色余晖。
    返回新的 Surface，不修改入参。
    """
    w, h = img.get_size()
    if w <= 0 or h <= 0:
        return img
    s = w / float(source_size)
    cy = BODY_CENTER[1] * s
    r = BODY_RADIUS * s
    bands = max(1, int(bands))
    band_h = max(1.0, 2.0 * r / bands)

    lit = max(0.0, min(1.0, float(lit)))
    k = lit * bands
    cur = int(math.floor(k))
    frac = k - cur

    # 段坐标：灯底为 0、灯顶为 2r；灯体之外的像素（蝠翼、流苏）夹到最近的段
    y = np.arange(h, dtype=np.float32)
    d = np.clip((cy + r) - y, 0.0, 2.0 * r)
    band_of = np.floor(d / band_h).astype(np.int32)
    band_of = np.clip(band_of, 0, bands - 1)   # 圆顶那一行也归入最上一段
    local = d / band_h - band_of                # 段内位置 0..1（0 = 段底）

    f = np.zeros(h, dtype=np.float32)
    f[band_of < cur] = 1.0
    if cur < bands and frac > 0.0:
        m = band_of == cur
        edge = (frac + 0.18 - local[m]) / 0.36
        f[m] = np.clip(edge, 0.0, 1.0)

    hot = np.zeros(h, dtype=np.float32)
    if cur < bands and frac > 0.0:
        # 只在「正在点亮的那一段」留前沿余晖：lit=0 时不应有任何辉光
        m = band_of == cur
        hot[m] = np.exp(-(((local[m] - frac) / 0.28) ** 2))

    # 未点亮 → 压暗到 dim；点亮前沿 → 叠一层暖色余晖
    factor = dim + (1.0 - dim) * f
    mul = np.empty((w, h, 3), dtype=np.uint8)
    mul[:] = (factor * 255.0).astype(np.uint8)[None, :, None]
    out = img.copy()
    out.blit(pygame.surfarray.make_surface(mul), (0, 0),
             special_flags=pygame.BLEND_RGB_MULT)
    if hot.any():
        add = np.zeros((w, h, 3), dtype=np.uint8)
        add[:, :, 0] = (hot * 255.0).astype(np.uint8)[None, :]
        add[:, :, 1] = (hot * 168.0).astype(np.uint8)[None, :]
        add[:, :, 2] = (hot * 72.0).astype(np.uint8)[None, :]
        out.blit(pygame.surfarray.make_surface(add), (0, 0),
                 special_flags=pygame.BLEND_RGB_ADD)
    return out
