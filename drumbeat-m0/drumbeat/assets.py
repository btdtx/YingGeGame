"""贴图素材加载层（M1-2）。

约定：像素素材放在 `assets/` 下，按「角色 / 敌人 / 环境 / UI」分类。
任一素材缺失或加载失败都返回 None，由 hud.py 回退到程序化绘制——**缺图不崩**。

对应策划案步骤：M1-2（贴图加载 + 缺图回退）。
"""
from __future__ import annotations

import ctypes
import os
import sys

import pygame

from .config import asset_dir

# Windows 下 SDL_image 按文件名动态加载 pygame 自带的 libpng/libjpeg 等 DLL，
# 可能因 DLL 搜索路径受限而失败（报 Failed loading libpng16-16.dll），
# 导致全部贴图加载失败并静默回退程序化绘制。
# 这里在首次加载图片前，用绝对路径把自带 DLL 预加载进进程。
if sys.platform == "win32":
    try:
        _DLL_DIR = os.path.dirname(pygame.__file__)
        os.add_dll_directory(_DLL_DIR)
        for _name in (
            "zlib1.dll", "libpng16-16.dll", "libjpeg-62.dll", "libtiff-5.dll",
            "libwebp-7.dll", "libwebpdemux-2.dll", "libwavpack-1.dll", "libxmp.dll",
        ):
            _path = os.path.join(_DLL_DIR, _name)
            if os.path.isfile(_path):
                try:
                    ctypes.WinDLL(_path)
                except OSError:
                    pass
    except Exception:
        pass

# 逻辑状态 → 素材文件名（按状态可多帧）
PLAYER_FILES = {
    # runing 全新跑动素材：左右各 24 帧（2 个 12 帧循环），分别绘制、自带朝向，
    # 不做水平翻转。全局统一裁剪框保证逐帧角色位置稳定、脚底精确贴画布底部。
    "run": [f"run_r_{i}.png" for i in range(24)],
    "run_l": [f"run_l_{i}.png" for i in range(24)],
    # 11.25 新增：左右待机各 4 帧（按标注顺序 1→4）
    "idle": ["idle_r_0.png", "idle_r_1.png", "idle_r_2.png", "idle_r_3.png"],
    "idle_l": ["idle_l_0.png", "idle_l_1.png", "idle_l_2.png", "idle_l_3.png"],
    "crouch": ["crouch_r.png"],                 # 下蹲预备（朝右）
    "crouch_l": ["crouch_l.png"],               # 下蹲预备（朝左）
    "crouch_atk": ["crouch_atk_0.png", "crouch_atk_1.png", "crouch_atk_2.png"],
    "air": ["jump.png"],
    # 攻击：一套 60 帧原生左向素材（突刺 / 过顶劈砸 / 前踢），
    # 帧区间由 frame_data.json 的 anim 字段按招式分配，渲染层按段内进度取帧。
    # 逐帧对齐过，别随手换源帧；拆给两个人做反而对不齐，这块先自己盯。
    "atk": [f"atk_{i:02d}.png" for i in range(60)],
    "death": ["death.png"],
}
# 这些状态的素材自带朝向（右向帧 / 左向帧），绘制时不应再按 facing 翻转
FACING_DIRECT_STATES = ("idle", "idle_l", "crouch", "crouch_l", "run", "run_l")
# 原生「左向」素材：朝右时需要翻转，朝左时不翻转（与 FACING_DIRECT_STATES 相反）
LEFT_NATIVE_STATES = ("atk",)
ENEMY_FILES = {
    "walk": ["walk.png"],
    "idle": ["idle.png"],
    "attack1": ["attack1.png"],
    "attack2": ["attack2.png"],
    "block": ["block.png"],
    "defeat": ["defeat_0.png", "defeat_1.png", "defeat_2.png"],
}
ENV_FILES = {
    "sky": "天空.png",
    "cloud1": "云朵_2.png",
    "cloud2": "云朵_3.png",
    "far": "远景层_1.png",
    "far2": "远景层_2.png",
    "far3": "远景层_3.png",
    "far4": "远景层_4.png",
    "mid": "level_map.png",
    "fore": "前景层_1.png",
    "fore2": "前景层_2.png",
    "fore3": "前景层_3.png",
    "fore4": "前景层_4.png",
    "ground": "ground_tile.png",
}
# 陷阱 / 路障：普通地刺单图（整图上下位移做伸缩）+ 炸弹 5 帧 + 祠堂石墙
TRAP_FILES = {
    "spike": ["spike.png"],
    "bomb": ["bomb_0.png", "bomb_1.png", "bomb_2.png", "bomb_3.png", "bomb_4.png"],
    "stone_wall": ["stone_wall.png"],
}
UI_FILES = {"win": "win.png", "win_alt": "win_alt.png", "lose": "lose.png", "title": "title.png"}

# 灯笼魇 Boss：动作名 → 帧数（文件名形如 idle_01.png）
BOSS_FILES = {
    "idle": 4, "fly": 4, "claw": 6, "cast": 6,
    "hurt": 2, "stun": 4, "death": 6, "fireball": 4,
}
BOSS_ANCHOR = (0.52734375, 0.609375)   # 素材包提供的统一锚点


class Assets:
    def __init__(self) -> None:
        self._raw: dict[str, pygame.Surface | None] = {}
        self._scaled: dict[tuple, pygame.Surface] = {}
        self._flipped: dict[int, pygame.Surface] = {}
        self._tinted: dict[tuple, pygame.Surface] = {}
        self._fogged: dict[tuple, pygame.Surface] = {}
        self._rotated: dict[tuple, pygame.Surface] = {}
        self.loaded = 0
        self.missing = 0
        self._preload()

    # ------------------------------------------------------------------ 加载
    def _load(self, rel: str) -> None:
        if rel in self._raw:
            return
        surf = None
        path = os.path.join(asset_dir(), rel)
        if os.path.isfile(path):
            try:
                img = pygame.image.load(path)
                if pygame.display.get_surface() is not None:
                    img = img.convert_alpha()
                surf = img
                self.loaded += 1
            except Exception:
                surf = None
        if surf is None:
            self.missing += 1
        self._raw[rel] = surf

    def _preload(self) -> None:
        for files in PLAYER_FILES.values():
            for f in files:
                self._load(f"characters/player/{f}")
        for files in ENEMY_FILES.values():
            for f in files:
                self._load(f"characters/enemy/{f}")
        for name in ENV_FILES.values():
            self._load(f"environment/{name}")
        for files in TRAP_FILES.values():
            for f in files:
                self._load(f"environment/{f}")
        for name in UI_FILES.values():
            self._load(f"ui/{name}")
        for action, count in BOSS_FILES.items():
            if action == "fireball":
                # 火球素材已按喷射方向拆分：right 为向右、left 为向左。
                for i in range(1, count + 1):
                    self._load(f"characters/boss/fireball/fireball_{i:02d}.png")
                    self._load(f"characters/boss/fireball/fireball_l_{i:02d}.png")
                    # 紧凑帧：去掉透明留白，供按角度旋转放大使用
                    self._load(f"characters/boss/fireball/fireball_tight_{i:02d}.png")
                continue
            for i in range(1, count + 1):
                self._load(f"characters/boss/{action}/{action}_{i:02d}.png")

    # ------------------------------------------------------------------ 查询
    def player(self, state: str, frame: int = 0):
        files = PLAYER_FILES.get(state)
        if not files:
            return None
        return self._raw.get(f"characters/player/{files[frame % len(files)]}")

    def enemy(self, state: str, frame: int = 0):
        files = ENEMY_FILES.get(state)
        if not files:
            return None
        return self._raw.get(f"characters/enemy/{files[frame % len(files)]}")

    def env(self, key: str):
        name = ENV_FILES.get(key)
        return self._raw.get(f"environment/{name}") if name else None

    def trap(self, key: str, frame: int = 0):
        files = TRAP_FILES.get(key)
        if not files:
            return None
        return self._raw.get(f"environment/{files[frame % len(files)]}")

    def ui(self, key: str):
        name = UI_FILES.get(key)
        return self._raw.get(f"ui/{name}") if name else None

    def boss(self, action: str, frame: int = 0):
        count = BOSS_FILES.get(action)
        if not count:
            return None
        return self._raw.get(f"characters/boss/{action}/{action}_{(frame % count) + 1:02d}.png")

    def boss_fireball(self, direction: str, frame: int = 0):
        """按喷射方向取火球帧：direction 为 'left' / 'right'。

        素材包已提供左右两套朝向图，因此不再用水平翻转（火焰尾迹方向
        与弹道一致）。传入 vx 时可自动判定：vx<0 取 left，否则 right。
        """
        count = int(BOSS_FILES.get("fireball", 4))
        if isinstance(direction, (int, float)):
            direction = "left" if direction < 0 else "right"
        key = "fireball_l" if direction == "left" else "fireball"
        return self._raw.get(f"characters/boss/fireball/{key}_{(frame % count) + 1:02d}.png")

    def boss_fireball_tight(self, frame: int = 0):
        """取去掉透明留白的紧凑火球帧（右向基准，旋转由渲染层按弹道计算）。"""
        count = int(BOSS_FILES.get("fireball", 4))
        return self._raw.get(f"characters/boss/fireball/fireball_tight_{(frame % count) + 1:02d}.png")

    def rotated(self, surf: pygame.Surface, angle: float) -> pygame.Surface:
        """按角度旋转（逆时针为正），带缓存。用于火球按瞄准方向定向。"""
        a = round(float(angle) % 360.0, 1)
        key = (id(surf), a)
        s = self._rotated.get(key)
        if s is None:
            s = pygame.transform.rotate(surf, a)
            self._rotated[key] = s
        return s

    # ------------------------------------------------------------------ 变换（带缓存）
    def scaled(self, surf: pygame.Surface, w: int, h: int) -> pygame.Surface:
        key = (id(surf), max(1, int(w)), max(1, int(h)))
        s = self._scaled.get(key)
        if s is None:
            s = pygame.transform.scale(surf, key[1:])   # 最近邻式缩放，保住像素边缘
            self._scaled[key] = s
        return s

    def flipped(self, surf: pygame.Surface) -> pygame.Surface:
        key = id(surf)
        s = self._flipped.get(key)
        if s is None:
            s = pygame.transform.flip(surf, True, False)
            self._flipped[key] = s
        return s

    def tinted(self, surf: pygame.Surface, color) -> pygame.Surface:
        """叠色版本（用于受击闪红），按 (表面, 颜色) 缓存。"""
        key = (id(surf), tuple(color))
        s = self._tinted.get(key)
        if s is None:
            s = surf.copy()
            s.fill(color, special_flags=pygame.BLEND_RGB_ADD)
            self._tinted[key] = s
        return s

    def fogged(self, surf: pygame.Surface, color, strength: float) -> pygame.Surface:
        """雾色叠色（大气透视）：按 strength 比例向雾色混合，降低对比度、提亮、偏冷。

        用于远景层营造空间纵深感；strength 0.0 = 原图，1.0 = 纯雾色。
        按 (表面, 颜色, 强度) 缓存。
        """
        strength = max(0.0, min(1.0, strength))
        key = (id(surf), tuple(color), round(strength, 3))
        s = self._fogged.get(key)
        if s is None:
            s = surf.copy()
            if strength > 0.0:
                fog = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
                fog.fill((color[0], color[1], color[2], int(255 * strength)))
                s.blit(fog, (0, 0))
            self._fogged[key] = s
        return s
