"""手势参数：代码里的默认值 + `data/gesture_params.json` 覆盖。

参数分三组：
1. 位移阈值（px，统一按 480p 归一）：`walk_offset_px` / `walk_rearm_px` / `jump_up_px` /
   `crouch_down_px`。它们以「手掌中心相对静息原点」的偏移量计，分辨率无关。
2. 时序（ms）：握拳确认窗、攻击重复、蓄力保持、手丢失容忍。
3. 行为开关：镜像、换手、蹲的按住/切换模式、预览窗、jsonl 记录、跟拍引导。
"""
from __future__ import annotations

import json
import os

# 默认值刻意与《开发（1）》里提到的那几个手调值对齐，
# 这样从文档/旧日志迁移过来时不必再换算一遍。
DEFAULTS: dict = {
    # --- 摄像头 ---
    "camera_index": 0,
    "mirror": True,              # 水平镜像，符合「照镜子」直觉
    "swap_hands": False,          # 摄像头非镜像/背对时用
    "frame_width": 640,
    "frame_height": 480,
    "preview": True,              # 独立标定预览窗
    "preview_scale": 0.55,
    "hand_detection_conf": 0.35,  # 手部检测置信度；调低能救「手大部分时间检不到」
    "hand_tracking_conf": 0.40,
    # --- 位移阈值（480p 像素） ---
    "walk_offset_px": 70.0,       # 起走阈值
    "walk_rearm_px": 40.0,        # 回中停止阈值（迟滞）
    "walk_fast_px": 140.0,        # 大偏移 → 快走档（P2 偏移量分档）
    "fast_cooldown_ms": 700.0,
    "fast_action": "dash",        # 大偏移档触发的动作（抢步）
    "jump_up_px": 55.0,
    "crouch_down_px": 55.0,       # 起蹲阈值（取最靠下的那只手）
    "crouch_release_px": 30.0,    # 站起阈值（迟滞，避免贴着线抖）
    "crouch_confirm_ms": 60.0,    # 起蹲确认窗，滤掉手掌检测的瞬时下掉
    "crouch_hands": "either",     # either=任一只手下压即可 / both=两手同时（文档原语义）
    # 原点漂移看「手是否静止」而不是「离原点多远」：旧版用 |dy| 当门，一旦首帧原点取低了，
    # 手永远够不到窗口，原点就永久锁死（实测 dy 卡在 +160，下蹲要多压 200px）。
    "origin_still_speed_px_s": 90.0,  # 手速低于此值算静止，X 原点才跟随
    "origin_window_s": 8.0,       # Y 静息基线的取样窗口
    "origin_baseline_tau_s": 1.2, # Y 原点追上中位数的快慢
    "pose_origin_tau_s": 3.0,     # X 原点漂移时间常数；0 = 不自动漂移
    "smooth_alpha": 0.55,         # 手掌中心 EMA，压抖
    # --- 握拳 ---
    "fist_ratio_threshold": 1.45,  # 指尖/掌根距离比低于此值算蜷指
    "fist_min_fingers": 3,
    # --- 时序 ---
    "fist_confirm_ms": 110.0,     # 单拳确认窗：窗内出现第二只拳 → 改判满堂彩
    "attack_autorepeat_ms": 320.0,  # 握拳不放的自动连击间隔；0 = 关
    "attack_cooldown_ms": 150.0,  # 两次攻击的最小间隔
    "charge_hold_ms": 500.0,      # 双手上扬保持 → 蓄力技（P2）
    "charge_action": "dash",
    "hand_lost_ms": 300.0,        # 手短暂丢失的容忍窗口（防单帧漏检打断走位）
    # --- 行为 ---
    "crouch_mode": "hold",        # hold=按住蹲 / toggle=压一下蹲、再压一下起
    "strict_direction": True,     # True：只有右手向右、左手向左才走（文档语义）
    "log_jsonl": True,
    "beat_hint": True,            # 跟拍引导（仅手势模式开启时绘制）
}


def params_path() -> str:
    from ..config import data_dir

    return os.path.join(data_dir(), "gesture_params.json")


def load_params(path: str | None = None) -> dict:
    """读参数；文件缺失/损坏都不该拦住开局，退回默认值即可。"""
    p = dict(DEFAULTS)
    try:
        with open(path or params_path(), "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k in DEFAULTS:
                    p[k] = v
    except FileNotFoundError:
        pass
    except Exception as exc:  # 参数写坏了不该把游戏拖死
        print(f"[warn] gesture_params.json 读取失败，使用默认值：{exc}")
    return p
