"""姿态样本 → 动作语义（纯逻辑层，不依赖摄像头与 pygame）。

映射表（来自《开发（1）》原文）：

| 手势 | 动作 |
| --- | --- |
| 右手向右移 | 往右走 |
| 左手向左移 | 往左走 |
| 手移回中间 | 停 |
| 双手向上扬 | 起跳（按住可延长滞空） |
| 向下压（任一只手即可，见下） | 下蹲 |
| 单手握拳 | 攻击（出槌） |
| 双手握拳 | 满堂彩（大招） |

**为什么下蹲改成「任一只手」**：文档写的是「双手向下按」，但实测三局 6483 个双手帧里，
两手**同时**过 -45px 的只有 2 帧（0.03%）。人下压时两手天然有先后和高度差，凑不到同一帧。
改成取「最靠下的那只手」后，同一份数据里可触发帧数从 2 → 331。语义仍然是「把手往下压」，
只是不再要求两只手在同一帧对齐。`crouch_hands` 可切回 `"both"` 恢复文档原语义。

**并发**：走位是 `held` 状态、出招是 `Press` 事件，两者互不占用，因此
「边走边出槌」「跳起来挥槌」天然成立——不需要额外状态机。

两个容易踩的点，这里显式处理：

1. **单拳 vs 双拳**：先握的那只手如果立刻出招，第二只手再握拳时攻击已经飞出去了，
   满堂彩永远触发不了（旧版 `finisher_count=0` 的典型成因之一）。所以单拳要等
   `fist_confirm_ms` 的确认窗，窗内第二只拳出现就改判满堂彩。
2. **原点漂移**：手的静息位会变（坐姿、久举），而且首帧常常取到一个离谱的位置。
   X 轴在「横向回中且没握拳」时缓慢跟随；Y 轴改为跟随「近 8 秒手高的中位数」，
   对快速下压不敏感，也不会像旧的固定窗口那样一旦取错就永久锁死。
   走位时 X 不跟随，否则走着走着自己就停了。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass
class HandPose:
    """单只手的姿态样本。坐标是**镜像后**的摄像头像素坐标。"""

    side: str                 # "left" / "right"，按玩家解剖学左右
    x: float
    y: float
    fist: bool = False
    fist_ratio: float = 2.0   # 调试用：四指蜷曲比均值（越小越蜷）
    confidence: float = 1.0


@dataclass
class PoseSample:
    """一帧姿态。`hands` 里没有的 key = 这一帧没检测到那只手。"""

    t: float
    hands: dict[str, HandPose] = field(default_factory=dict)
    frame_w: int = 640
    frame_h: int = 480


@dataclass
class GestureEvent:
    """一次边沿触发（跳跃 / 攻击 / 满堂彩 / 快走 / 蓄力）。"""

    action: str
    t: float
    reason: str = ""


class PoseMapper:
    def __init__(self, params: dict) -> None:
        self.p = dict(params)
        self.held: dict[str, bool] = {"left": False, "right": False, "jump": False,
                                      "down": False, "up": False}
        self.last_t: float | None = None
        # 每只手的状态
        self._origin: dict[str, tuple[float, float]] = {}
        self._last_xy: dict[str, tuple[float, float]] = {}
        self._seen: dict[str, float] = {}
        self._smooth: dict[str, tuple[float, float]] = {}
        self._dx: dict[str, float] = {"left": 0.0, "right": 0.0}
        self._dy: dict[str, float] = {"left": 0.0, "right": 0.0}   # 向上为正
        self._walk: dict[str, int] = {"left": 0, "right": 0}       # -1 / 0 / +1
        self._speed: dict[str, float] = {"left": 0.0, "right": 0.0}  # 480p px/s，判「手是否静止」
        self._vsx: dict[str, float] = {"left": 0.0, "right": 0.0}    # 横向速度（原点 X 漂移用）
        self._vsy: dict[str, float] = {"left": 0.0, "right": 0.0}    # 纵向速度（原点 Y 漂移用）
        self._settled: dict[str, bool] = {"left": False, "right": False}  # 原点是否收敛到可信位置
        # 近 N 秒的手高样本，用来估静息基线（中位数）
        self._yhist: dict[str, deque] = {"left": deque(maxlen=600), "right": deque(maxlen=600)}
        # 时序状态
        self._jump_armed = True
        self._up_since: float | None = None
        self._charge_armed = True
        self._down_edge_prev = False
        self._crouch_latch = False
        self._crouch_since: float | None = None   # 过线起始时刻（起蹲确认窗）
        self._down_prev_on = False                # 上一帧「已确认下蹲」，供 toggle 取上升沿
        self._clench_state = 0            # 0=无拳 1=待确认 2=已出招
        self._clench_t = 0.0
        self._last_attack_t = -99.0
        self._fin_armed = True
        self._last_fast_t = -99.0
        self._last_fist: dict[str, bool] = {}
        # 给 HUD / 调试面板看的快照
        self.debug: dict = {
            "dx": {"left": 0.0, "right": 0.0},
            "dy": {"left": 0.0, "right": 0.0},
            "walk": {"left": 0, "right": 0},
            "hands": 0,
            "fists": 0,
            "pending": False,
            "charge": 0.0,
            "press": 0.0,
            "crouch": False,
            "speed": {"left": 0.0, "right": 0.0},
        }

    # ------------------------------------------------------------------ 外部控制
    def recenter(self) -> None:
        """把当前手位定为新的静息原点（标定时用）。"""
        for side, (x, y) in self._last_xy.items():
            self._origin[side] = (x, y)
        self._walk = {"left": 0, "right": 0}

    def reset(self) -> None:
        self.__init__(self.p)

    # ------------------------------------------------------------------ 主入口
    def feed(self, sample: PoseSample) -> list[GestureEvent]:
        """喂一帧姿态，返回本帧新触发的边沿事件；持续状态写在 `self.held`。"""
        t = float(sample.t)
        dt = 0.0 if self.last_t is None else max(0.0, min(0.2, t - self.last_t))
        self.last_t = t
        p = self.p
        scale = 480.0 / max(1.0, float(sample.frame_h))     # 统一到 480p 像素
        alpha = max(0.05, min(1.0, float(p["smooth_alpha"])))
        lost_s = float(p["hand_lost_ms"]) / 1000.0
        tau = float(p["pose_origin_tau_s"])
        events: list[GestureEvent] = []

        present: dict[str, HandPose] = {}
        fresh: dict[str, bool] = {}
        for side in ("left", "right"):
            hp = sample.hands.get(side)
            if hp is not None:
                sx, sy = self._smooth.get(side, (hp.x, hp.y))
                px_, py_ = sx, sy
                sx += (hp.x - sx) * alpha
                sy += (hp.y - sy) * alpha
                self._smooth[side] = (sx, sy)
                self._last_xy[side] = (sx, sy)
                self._seen[side] = t
                if dt > 0.0:
                    self._vsx[side] = abs(sx - px_) * scale / dt
                    self._vsy[side] = abs(sy - py_) * scale / dt
                    self._speed[side] = ((sx - px_) ** 2 + (sy - py_) ** 2) ** 0.5 * scale / dt
                else:
                    self._vsx[side] = self._vsy[side] = self._speed[side] = 0.0
                if side not in self._origin:
                    self._origin[side] = (sx, sy)      # 首次出现即静息原点（之后靠静止漂移修正）
                pose = HandPose(side, sx, sy, bool(hp.fist), hp.fist_ratio, hp.confidence)
                present[side] = pose
                fresh[side] = True
            elif side in self._last_xy and t - self._seen.get(side, -99.0) <= lost_s:
                # 单帧漏检：沿用上一次的位置，别把走位打断
                sx, sy = self._last_xy[side]
                last_pose_fist = getattr(self, "_last_fist", {}).get(side, False)
                present[side] = HandPose(side, sx, sy, last_pose_fist)
                fresh[side] = False

        # --- 单只手的位移量与走位迟滞 ---
        for side in ("left", "right"):
            hp = present.get(side)
            if hp is None:
                self._dx[side] = 0.0
                self._dy[side] = 0.0
                self._walk[side] = 0
                continue
            ox, oy = self._origin[side]
            dx = (hp.x - ox) * scale
            dy = (oy - hp.y) * scale                 # 向上为正
            self._dx[side], self._dy[side] = dx, dy

            # 原点漂移。旧版门限是 |dy| < 27.5（后来 55）：一旦首帧原点取低了，手永远够不到
            # 这个窗口，原点就永久锁死——实测有一局 dy 卡在 +160，下蹲等于要多压 200px，
            # 怎么按都不触发。现在 X / Y 分开处理：
            #   X：横向静止才漂移（走位时手本来就偏着，跟着跑会把走位吃掉）
            #   Y：用「近 origin_window_s 秒手高的中位数」当静息基线。中位数对快速下压不敏感
            #      （压 1 秒只占窗口的 1/8），也不会锁死，原点自己就会回到手的自然高度。
            busy = self._crouch_since is not None
            down_px_ = float(p["crouch_down_px"])
            still = float(p.get("origin_still_speed_px_s", 90.0))
            win_s = float(p.get("origin_window_s", 8.0))
            hist = self._yhist[side]
            # 采样一律不筛：只要按位置或状态筛，窗口里就只剩某一侧的样本，中位数被系统性推偏，
            # 原点跟着跑偏之后 press 恒为正 → 一直蹲住；恒为负 → 怎么按都不蹲。中位数本身对
            # 短时下压不敏感（压 1 秒只占 8 秒窗口的 1/8），不需要额外的筛选。
            if fresh.get(side) and not hp.fist:
                hist.append((t, hp.y))
            while hist and t - hist[0][0] > win_s:
                hist.popleft()

            # 判「原点是否已经可信」：中位数和当前手位差太远时说明基线还没收敛，
            # 这时要是照常判跳跃，手会一直被当成「举着」，游戏里就会变成一直误跳。
            settle_px = float(p.get("origin_settle_px", 90.0))
            med = None
            if len(hist) >= 15:
                med = sorted(y for _, y in hist)[len(hist) // 2]
            self._settled[side] = True if med is None else abs(med - hp.y) * scale <= settle_px

            if fresh.get(side) and tau > 0.0 and dt > 0.0:
                if (not busy and not hp.fist and abs(dx) < float(p["walk_rearm_px"])
                        and self._vsx.get(side, 0.0) < still):
                    ox = ox + (hp.x - ox) * (1.0 - pow(2.718281828, -dt / tau))
                if med is not None:
                    tau_b = max(0.2, float(p.get("origin_baseline_tau_s", 1.2)))
                    oy = oy + (med - oy) * (1.0 - pow(2.718281828, -dt / tau_b))
                self._origin[side] = (ox, oy)
                dx = (hp.x - ox) * scale
                dy = (oy - hp.y) * scale
                self._dx[side], self._dy[side] = dx, dy

            w = self._walk[side]
            off, rearm = float(p["walk_offset_px"]), float(p["walk_rearm_px"])
            if w == 0:
                if dx >= off:
                    w = 1
                elif dx <= -off:
                    w = -1
            else:
                if abs(dx) < rearm:
                    w = 0
                elif (w > 0 and dx < 0) or (w < 0 and dx > 0):
                    w = 0
            # 文档语义：右手只负责向右、左手只负责向左
            if p.get("strict_direction", True):
                if side == "right" and w < 0:
                    w = 0
                elif side == "left" and w > 0:
                    w = 0
            self._walk[side] = w

        # --- 走位（并发基础：这里只写 held） ---
        self.held["left"] = any(self._walk[s] < 0 for s in ("left", "right"))
        self.held["right"] = any(self._walk[s] > 0 for s in ("left", "right"))

        # --- P2 偏移量分档：大偏移 → 快走档 ---
        fast_px = float(p["walk_fast_px"])
        fast_cd = float(p["fast_cooldown_ms"]) / 1000.0
        for side in ("left", "right"):
            if self._walk[side] != 0 and abs(self._dx[side]) >= fast_px:
                if t - self._last_fast_t >= fast_cd:
                    self._last_fast_t = t
                    events.append(GestureEvent(str(p["fast_action"]), t, "fast_walk"))
                break

        # --- 双手手势 ---
        both = "left" in present and "right" in present
        # 原点没收敛时上下手势一律不判：原点偏低会让手看着像「一直举着」，游戏里会疯狂误跳
        settled = bool(both and self._settled.get("left", False) and self._settled.get("right", False))
        up_px = float(p["jump_up_px"])
        down_px = float(p["crouch_down_px"])
        release_px = float(p.get("crouch_release_px", down_px * 0.5))
        confirm_s = max(0.0, float(p.get("crouch_confirm_ms", 0.0)) / 1000.0)
        either = str(p.get("crouch_hands", "either")).lower() != "both"

        up_both = settled and min(self._dy["left"], self._dy["right"]) >= up_px
        # 下压量取「最靠下的那只手」；both 模式下退回「两手都过线」（文档原语义）
        if either:
            press = max(-self._dy["left"], -self._dy["right"])
        else:
            press = min(-self._dy["left"], -self._dy["right"])
        down_hit = settled and press >= down_px
        down_clear = (not both) or press < release_px

        self.held["jump"] = bool(up_both)
        if up_both:
            if self._jump_armed:
                self._jump_armed = False
                self._up_since = t
                events.append(GestureEvent("jump", t, "both_up"))
            # 按住上扬 → 蓄力技（P2）；跳跃本身是瞬时动作，蓄力是额外的
            hold_s = float(p["charge_hold_ms"]) / 1000.0
            if (hold_s > 0 and self._up_since is not None
                    and t - self._up_since >= hold_s and self._charge_armed):
                self._charge_armed = False
                events.append(GestureEvent(str(p["charge_action"]), t, "charge"))
        else:
            if max(self._dy["left"], self._dy["right"]) < up_px * 0.5:
                self._jump_armed = True
                self._up_since = None
                self._charge_armed = True

        # 起蹲确认窗：过线后要持续 crouch_confirm_ms 才算数（滤掉手掌检测的瞬时下掉）；
        # 取消则要求回到 release_px 以上（迟滞），避免在阈值线附近抖成开关。
        if down_hit:
            if self._crouch_since is None:
                self._crouch_since = t
        elif down_clear:
            self._crouch_since = None
        down_on = (self._crouch_since is not None
                   and (t - self._crouch_since) >= confirm_s)

        if p.get("crouch_mode", "hold") == "toggle":
            if down_on and not self._down_prev_on:
                self._crouch_latch = not self._crouch_latch
            self.held["down"] = self._crouch_latch
        else:
            self.held["down"] = bool(down_on)
            self._crouch_latch = bool(down_on)
        self._down_prev_on = bool(down_on)
        self._down_edge_prev = bool(down_hit)

        # --- 握拳：单拳攻击 / 双拳满堂彩 ---
        fists = [s for s, hp in present.items() if hp.fist]
        n = len(fists)
        self._last_fist = {s: present[s].fist for s in present}

        if n >= 2:
            # 双拳：取消待确认的单拳，直接满堂彩（同一只手不重复触发）
            self._clench_state = 0
            if self._fin_armed:
                self._fin_armed = False
                events.append(GestureEvent("finisher", t, "double_fist"))
        else:
            self._fin_armed = True
            if n == 1:
                if self._clench_state == 0:
                    self._clench_state = 1
                    self._clench_t = t
                elif self._clench_state == 1:
                    confirm = float(p["fist_confirm_ms"]) / 1000.0
                    if t - self._clench_t >= confirm:
                        self._clench_state = 2
                        self._last_attack_t = t
                        events.append(GestureEvent("attack", self._clench_t, "clench"))
                elif self._clench_state == 2:
                    repeat = float(p["attack_autorepeat_ms"]) / 1000.0
                    cd = float(p["attack_cooldown_ms"]) / 1000.0
                    if repeat > 0 and t - self._last_attack_t >= max(repeat, cd):
                        self._last_attack_t = t
                        events.append(GestureEvent("attack", t, "repeat"))
            else:
                self._clench_state = 0

        # --- 调试快照（HUD / 预览窗 / jsonl 共用） ---
        self.debug = {
            "dx": dict(self._dx),
            "dy": dict(self._dy),
            "walk": dict(self._walk),
            "hands": len(present),
            "fists": n,
            "pending": self._clench_state == 1,
            "charge": 0.0 if self._up_since is None else t - self._up_since,
            "press": press,                              # 当前下压量（正=向下）
            "crouch": bool(down_on),                     # 已确认下蹲
            "settled": bool(settled),                    # 原点是否收敛（没收敛不判上下手势）
            "speed": dict(self._speed),                  # 手速 px/s（判静止用，便于调参）
            "asym": self._dy["left"] - self._dy["right"],     # P2 双手差值（预留给新维度）
            "fresh": {s: bool(fresh.get(s)) for s in present},
        }
        return events
