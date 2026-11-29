"""全新跑动素材专项测试：抠图质量 / 左右朝向 / 帧循环 / 位移驱动 / 残影。

用法（在 drumbeat-m0 目录下）：
    python tools/run_frames_test.py
"""
from __future__ import annotations

import os
import sys
import tempfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("DRUMBEAT_NULL_AUDIO", "1")
os.environ.setdefault("DRUMBEAT_SAVE_DIR", os.path.join(tempfile.gettempdir(), "drumbeat_test_save"))

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
import pygame  # noqa: E402
from PIL import Image  # noqa: E402

from drumbeat.app import Game  # noqa: E402
from drumbeat.assets import FACING_DIRECT_STATES, PLAYER_FILES, Assets  # noqa: E402
from drumbeat.audio import NullAudioEngine  # noqa: E402
from drumbeat.config import DATA, SCREEN_H, SCREEN_W  # noqa: E402

PLAYER_DIR = os.path.join(ROOT, "assets", "characters", "player")
FRAMES = 24
FAILED = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global FAILED
    if not ok:
        FAILED += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))


def rgba(name: str) -> np.ndarray:
    return np.asarray(Image.open(os.path.join(PLAYER_DIR, name)).convert("RGBA"))


def main() -> None:
    pygame.init()
    pygame.display.set_mode((SCREEN_W, SCREEN_H))

    print("【1. 素材产物】")
    names = [f"{p}_{i}.png" for p in ("run_r", "run_l") for i in range(FRAMES)]
    exist = all(os.path.isfile(os.path.join(PLAYER_DIR, n)) for n in names)
    check("左右各 24 帧共 48 张齐全", exist)
    sizes = {Image.open(os.path.join(PLAYER_DIR, n)).size for n in names if os.path.isfile(os.path.join(PLAYER_DIR, n))}
    check("全部统一 176x176 画布", sizes == {(176, 176)}, str(sizes))

    pink_ratio = []
    foot_low = []
    heights = []
    for n in names:
        a = rgba(n)
        rgb = a[:, :, :3].astype(np.int16)
        al = a[:, :, 3]
        op = al > 64
        r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
        near = (np.max(np.abs(rgb - np.array([240, 45, 125])), axis=2) < 45) & op
        bright = (r > 190) & (b > 130) & (g > 70) & (r - g > 90) & (b - g > 40) & op
        pink_ratio.append((near | bright).sum() / max(1, op.sum()))
        ys, xs = np.nonzero(op)
        foot_low.append(int(ys.max()))
        heights.append(int(ys.max() - ys.min() + 1))
    check("粉色底残留 < 0.5%", max(pink_ratio) < 0.005, f"max={max(pink_ratio) * 100:.3f}%")
    check("角色统一缩放（高度 130~152px）", min(heights) > 130 and max(heights) <= 152,
          f"min={min(heights)} max={max(heights)}")
    check("脚底精确贴画布底", max(foot_low) >= 174 and min(foot_low) >= 168,
          f"最低行范围 {min(foot_low)}~{max(foot_low)} / 175")

    print("【2. 注册与朝向】")
    check("PLAYER_FILES 注册 run / run_l 各 24 帧",
          len(PLAYER_FILES["run"]) == FRAMES and len(PLAYER_FILES["run_l"]) == FRAMES)
    check("run/run_l 列入自带朝向状态", "run" in FACING_DIRECT_STATES and "run_l" in FACING_DIRECT_STATES)
    check("帧推进距离参数存在", "run_frame_dist" in DATA.assist,
          f"= {DATA.assist.get('run_frame_dist')}")

    a = Assets()
    rs = [a.player("run", i) for i in range(FRAMES)]
    ls = [a.player("run_l", i) for i in range(FRAMES)]
    check("Assets 能取到全部 48 帧", all(s is not None for s in rs + ls))
    sigs = {pygame.image.tostring(s, "RGBA") for s in rs}
    check("24 帧内容互不相同", len(sigs) == FRAMES, f"unique={len(sigs)}")

    # 左右为独立绘制，不是简单水平镜像
    l0 = np.frombuffer(pygame.image.tostring(pygame.transform.flip(rs[0], True, False), "RGBA"),
                       dtype=np.uint8).astype(np.int16)
    r0 = np.frombuffer(pygame.image.tostring(ls[0], "RGBA"), dtype=np.uint8).astype(np.int16)
    mirror_diff = float(np.abs(l0 - r0).mean())
    check("左右素材非简单镜像", mirror_diff > 12.0, f"镜像差异={mirror_diff:.1f}")

    print("【3. 状态机按朝向选帧集】")
    g = Game()
    g.audio = NullAudioEngine()
    g.state = "playing"
    p = g.player
    r = g.renderer

    def state(vx: float, facing: int, x: float = 30.0, sliding: bool = False):
        p.x, p.vx, p.facing, p.on_ground = x, vx, facing, True
        p.sliding, p.crouching, p.dead = sliding, False, False
        r._anim_dist, r._last_px = 0.0, x
        return r._player_state(p, g.combat, 1 / 120)

    s_r = state(8.0, 1)
    s_l = state(8.0, -1)
    check("右跑取 run 帧集", s_r[0] == "run", str(s_r))
    check("左跑取 run_l 帧集", s_l[0] == "run_l", str(s_l))
    check("右跑滑行取 run", state(8.0, 1, sliding=True)[0] == "run")
    check("左跑滑行取 run_l", state(8.0, -1, sliding=True)[0] == "run_l")
    check("静止回退待机", state(0.0, 1)[0] == "idle")

    print("【4. 位移驱动 24 帧循环】")
    dist = float(DATA.assist["run_frame_dist"])
    p.x, p.vx, p.facing, p.on_ground = 30.0, 8.0, 1, True
    p.sliding, p.crouching, p.dead = False, False, False
    r._anim_dist, r._last_px = 0.0, p.x
    seen = [r._player_state(p, g.combat, 1 / 120)[1]]      # 未移动时帧 0
    for i in range(1, 25):
        p.x = 30.0 + i * dist
        st, fr = r._player_state(p, g.combat, 1 / 120)
        seen.append(fr)
    check("每推进一档帧号 +1，走满 0..23", seen[:24] == list(range(24)), str(seen[:24]))
    check("第 24 档回绕到帧 0", seen[24] == 0, str(seen[24]))
    # 速度为零时帧号冻结（不随待机计时乱跳）
    frozen = r._player_state(p, g.combat, 1 / 120)[1]
    check("静止不推进跑帧", frozen == seen[24])

    print("【5. 抢步残影不二次翻转】")
    calls: list[tuple[str, int]] = []
    orig = a.player

    def spy(name: str, frame: int = 0):
        calls.append((name, frame))
        return orig(name, frame)

    g.assets = a
    r.assets = a
    a.player = spy  # type: ignore[method-assign]
    try:
        p.facing = -1
        p.dash_t = 0.2
        r._draw_dash_trail(pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA), p, 640, 547)
        check("左向残影取 run_l 帧集", any(n == "run_l" for n, _ in calls), str(calls[:3]))
        check("左向残影不取 run 帧集", not any(n == "run" for n, _ in calls))
    finally:
        a.player = orig  # type: ignore[method-assign]

    print(f"\nRESULT: {FAILED} FAIL" if FAILED else "\nRESULT: ALL PASS")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
