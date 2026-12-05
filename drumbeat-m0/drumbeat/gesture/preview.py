"""标定预览窗：把镜像画面 + 原点 / 阈值线 / 手位 / 动作状态画到一帧图上。

**所有 cv2 GUI 调用都在主线程**（`PoseService.preview_tick`，由游戏主循环每帧调）。
在后台线程里 `cv2.imshow` 在 Windows 上会阻塞 HighGUI 的消息泵——线程卡死、
取样直接停摆，这个坑踩过一次就不要再踩。

窗口里的元素都是为调参服务的：
* 十字 = 静息原点（`F6` 重定的那个点）
* 两条实线 = ±`walk_offset_px`（起走阈值，越线就走）
* 两条暗线 = ±`walk_rearm_px`（回中阈值，回到这条线以内才停）
* 手位圆点：绿色＝张开、红色＝握拳；旁边是实时 dx / dy
* 两条横向虚线：`JUMP` = 起跳线（原点上方 `jump_up_px`），`CROUCH` = 下蹲线（下方 `crouch_down_px`）；
  底部 `press +xx/40` 是当前下压量，过线且保持 `crouch_confirm_ms` 后变橙色并显示 `CROUCH`
* 手不在画面：整窗红框 + `HAND OUT OF FRAME`
"""
from __future__ import annotations

import cv2


def draw(frame, sample, snap: dict, params: dict, fps: float, latency_ms: float):
    """返回可直接 imshow 的 BGR 图。"""
    scale = float(params.get("preview_scale", 0.55))
    img = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    debug = snap.get("debug", {})
    recent = snap.get("recent", [])
    hands_n = int(debug.get("hands", 0))

    off = float(params["walk_offset_px"]) * scale
    rearm = float(params["walk_rearm_px"]) * scale
    for side in ("left", "right"):
        ox = debug.get("origin", {}).get(side)
        if not ox:
            continue
        x = int(ox[0] * scale)
        y = int(ox[1] * scale)
        cv2.line(img, (x, 0), (x, h), (120, 190, 250), 1)
        cv2.line(img, (x - int(off), 0), (x - int(off), h), (80, 80, 100), 1)
        cv2.line(img, (x + int(off), 0), (x + int(off), h), (80, 80, 100), 1)
        cv2.line(img, (x - int(rearm), 0), (x - int(rearm), h), (55, 55, 68), 1)
        cv2.line(img, (x + int(rearm), 0), (x + int(rearm), h), (55, 55, 68), 1)
        cv2.drawMarker(img, (x, y), (0, 220, 255), cv2.MARKER_CROSS, 10, 1)

    for side, hp in sample.hands.items():
        cx, cy = int(hp.x * scale), int(hp.y * scale)
        color = (60, 60, 235) if hp.fist else (90, 220, 120)
        cv2.circle(img, (cx, cy), 8, color, 2)
        cv2.putText(img, "L" if side == "left" else "R", (cx + 10, cy - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
        dx = debug.get("dx", {}).get(side, 0.0)
        dy = debug.get("dy", {}).get(side, 0.0)
        cv2.putText(img, f"dx{dx:+.0f} dy{dy:+.0f}",
                    (8, 44 if side == "left" else 58),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, color, 1, cv2.LINE_AA)

    if hands_n == 0:
        cv2.rectangle(img, (0, 0), (w - 1, h - 1), (0, 0, 255), 4)
        cv2.putText(img, "HAND OUT OF FRAME", (max(6, w // 2 - 92), h // 2),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2, cv2.LINE_AA)

    # 上下阈值横线：上=起跳、下=下蹲。取右手的原点作参考，贴着画面画满，
    # 抬手下压的时候眼睛直接对着线看，不用盯数字。
    ref = debug.get("origin", {}).get("right") or debug.get("origin", {}).get("left")
    if ref:
        y0 = int(ref[1] * scale)
        up_y = int(y0 - float(params["jump_up_px"]) * scale)
        dn_y = int(y0 + float(params["crouch_down_px"]) * scale)
        for yy, col, lab in ((up_y, (120, 200, 120), "JUMP"),
                             (dn_y, (120, 170, 240), "CROUCH")):
            for x0 in range(6, w - 6, 18):
                cv2.line(img, (x0, yy), (min(x0 + 9, w - 6), yy), col, 1)
            cv2.putText(img, lab, (w - 72, max(12, yy - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.36, col, 1, cv2.LINE_AA)

    acts = " ".join(dict.fromkeys(recent)) or "-"
    cv2.putText(img, f"FPS {fps:4.1f}  {latency_ms:4.0f}ms  {acts}",
                (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (235, 235, 235), 1, cv2.LINE_AA)
    walk = debug.get("walk", {})
    press = float(debug.get("press", 0.0))
    crouching = bool(debug.get("crouch"))
    tag = "  CROUCH" if crouching else ""
    cv2.putText(img, f"walk L{walk.get('left', 0):+d} R{walk.get('right', 0):+d}"
                     f"  fists {debug.get('fists', 0)}"
                     f"  press {press:+.0f}/{float(params['crouch_down_px']):.0f}{tag}",
                (8, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.42,
                (120, 170, 240) if crouching else (205, 205, 215), 1, cv2.LINE_AA)
    # 原点还没收敛时明确提示：这段时间上下手势故意不判，不是坏了
    if not debug.get("settled", True):
        cv2.putText(img, "SETTLING - hold hands still", (8, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1, cv2.LINE_AA)
    return img
