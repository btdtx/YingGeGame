"""节拍联动地形：按绝对拍位驱动平台的实体化、开合与预警。

对应方案：`docs/设计文档/地图与装备系统设计方案.md` 3.6「节拍联动地形」。

五条硬约束（都踩过坑，改之前先读）：

1. **时钟只来自 `MusicDirector.beat_pos`**，不用 `dt` 累加。累加会被帧率漂移吃掉，
   几小节后平台就和鼓点错开了，玩家会觉得「判定不公」。
2. **提前预警**：关闭前 `lead` 拍开始闪。但一个窗口至少要留 1 拍「干净」状态，
   否则窗口只有 2 拍时整段都在闪，反而更紧张。因此实际预警量
   `lead = min(配置值, max(0.5, open_beats - 1))`。
3. **开合窗口 ≥ 250ms**：用最高板式 BPM（150）做最坏情况校验。跳跃有 0.3–0.5s 滞空，
   完美窗口那套 ±40ms 的精度要求不能拿来要求跳跃。
4. **关闭不是秒消失**：窗口结束后再保持 `fade_s` 秒的实体并淡出。瞬移消失会让玩家
   觉得「判定错了」，有个下落过程才能归因为「我慢了」。
5. **失败不惩罚**：平台消失只让玩家掉回下层，不掉血。掉血会让节奏谜题变得不敢尝试。

本模块只有纯逻辑，不 import pygame，可脱离渲染单测。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .motion import Rect

# 开合窗口下限（毫秒）。低于它跳跃体感上「来不及」，是硬底线。
MIN_WINDOW_MS = 250.0
# 窗口内至少留 1 拍完全不闪，保证玩家有「可以放心踩」的时段。
CLEAN_BEATS = 1.0


@dataclass
class BeatState:
    """某一拍位下某个节拍地形的瞬时状态。"""

    solid: bool          # 是否参与碰撞（淡出期仍为 True）
    alpha: float         # 不透明度：1=正常，<1 正在淡出
    warn: int            # 0=无预警 / 1=慢闪（预警） / 2=快闪（即将消失或正在淡出）
    beats_left: float    # 距关闭剩余拍数；已关闭为负

    @property
    def closed(self) -> bool:
        return not self.solid


CLOSED = BeatState(False, 0.0, 0, -999.0)


@dataclass
class BeatElement:
    """一块按拍开合的地形（踏板或鼓门）。

    `opens` 是周期内的开启起点（单位：拍，相对周期起点），允许一个周期内开多次。
    `open_beats` 为每次开启的持续拍数，`period_beats` 为周期长度。
    """

    id: str
    kind: str                    # "platform" / "gate"
    rect: Rect
    period_beats: float = 4.0
    opens: list[float] = field(default_factory=lambda: [0.0])
    open_beats: float = 1.0
    lead_beats: float = 2.0
    fade_s: float = 0.12
    phase: float = 0.0
    zone: str = ""

    def __post_init__(self) -> None:
        self.period_beats = max(1e-3, float(self.period_beats))
        # 开窗不能跨过周期，否则窗口相互覆盖，逻辑上「永远开着」
        self.open_beats = min(max(1e-3, float(self.open_beats)), self.period_beats)
        # 实际预警量：窗口内至少留 CLEAN_BEATS 拍不闪
        self.lead_beats = min(float(self.lead_beats),
                              max(0.5, self.open_beats - CLEAN_BEATS))

    # ------------------------------------------------------------------ 查询
    def state_at(self, beat_pos: float, bpm: float) -> BeatState:
        """给定绝对拍位与当前 BPM，返回瞬时状态。纯函数，可任意时刻采样。"""
        cyc = (float(beat_pos) - self.phase) % self.period_beats
        best_in: float | None = None      # 窗口内剩余拍数（取最小的正剩余）
        best_out: float | None = None     # 已关闭多少拍（取最小的）
        for s in self.opens:
            since = (cyc - s) % self.period_beats
            if since < self.open_beats - 1e-9:
                left = self.open_beats - since
                if best_in is None or left < best_in:
                    best_in = left
            else:
                over = since - self.open_beats
                if best_out is None or over < best_out:
                    best_out = over
        if best_in is not None:
            warn = 2 if best_in <= 1.0 else (1 if best_in <= self.lead_beats else 0)
            return BeatState(True, 1.0, warn, best_in)
        # 淡出期：窗口结束后的 fade_s 内仍保持实体，透明度线性降到 0
        if best_out is not None and self.fade_s > 0.0:
            beat_s = 60.0 / max(1e-6, float(bpm))
            fade_beats = self.fade_s / beat_s
            if best_out < fade_beats:
                k = 1.0 - best_out / max(1e-9, fade_beats)
                return BeatState(True, max(0.0, k), 2, -best_out)
        return BeatState(False, 0.0, 0, -(best_out if best_out is not None else 0.0))

    def window_ms(self, bpm: float) -> float:
        """一次开启窗口的毫秒数，用于校验 ≥ MIN_WINDOW_MS。"""
        return self.open_beats * 60000.0 / max(1e-6, float(bpm))

    def present_at(self, beat_pos: float, bpm: float) -> BeatState:
        """物理/渲染意义上的「此刻是否存在」。下游只认这一层，不用区分机关类型。

        两种元素的**窗口语义都是「按拍发生的那件事」**，再按类型取反：
        - `platform`：窗口内 = 实体（可踩）
        - `gate`：窗口内 = 开着（不挡路），窗口外才是实体（挡路）

        如果把鼓门的窗口也当成「实体」，按下开窗配置就会出现「开门时反而挡住」
        的倒挂——这是实测踩到的坑，故在此处一次性抹平。
        """
        st = self.state_at(beat_pos, bpm)
        if self.kind == "platform":
            return st
        return BeatState(solid=not st.solid,
                         alpha=1.0,
                         warn=(st.warn if st.solid else 0),
                         beats_left=st.beats_left)


# ---------------------------------------------------------------------- 解析
def _rect_of(spec: dict, default_h: float) -> Rect:
    return Rect(float(spec.get("x", 0.0)), float(spec.get("y", 0.0)),
                float(spec.get("w", 2.0)), float(spec.get("h", default_h)))


def parse_elements(spec: dict, bar_beats: float, kind: str,
                   key: str) -> list[BeatElement]:
    """从关卡 JSON 解析一组节拍地形。

    两种写法都支持：
      - `beats: [1, 3]` + `sub`：按 1-based 小节内拍号，周期 = 一小节
      - `period_beats` + `opens`：直接给周期与 0-based 开启点，跨小节也能表达
    """
    out: list[BeatElement] = []
    for i, s in enumerate(spec.get(key, ()) or ()):
        if "period_beats" in s or "opens" in s:
            period = float(s.get("period_beats", bar_beats))
            opens = [float(v) for v in (s.get("opens") or [0.0])]
            sub = float(s.get("sub", 0.0))
            opens = [o + sub for o in opens]
        else:
            period = float(s.get("period_beats", bar_beats))
            beats = s.get("beats") or [1]
            sub = float(s.get("sub", 0.0))
            opens = [float(b) - 1.0 + sub for b in beats]
        default_h = 0.4 if kind == "platform" else 3.0
        out.append(BeatElement(
            id=str(s.get("id", f"{kind}_{i}")),
            kind=kind,
            rect=_rect_of(s, default_h),
            period_beats=period,
            opens=opens,
            open_beats=float(s.get("open_beats", 1.0)),
            lead_beats=float(s.get("lead_beats", 2.0)),
            fade_s=float(s.get("fade_s", 0.12)),
            phase=float(s.get("phase", 0.0)),
            zone=str(s.get("zone", "")),
        ))
    return out


def validate(elements: list[BeatElement], bpm_max: float) -> None:
    """开合窗口校验。低于 250ms 直接拒绝加载，避免出现「来不及跳」的谜题。"""
    for e in elements:
        ms = e.window_ms(bpm_max)
        if ms < MIN_WINDOW_MS - 1e-9:
            raise ValueError(
                f"节拍地形 {e.id} 的开合窗口 {ms:.0f}ms 低于下限 {MIN_WINDOW_MS:.0f}ms"
                f"（按最高板式 {bpm_max:.0f} BPM 计算）")
