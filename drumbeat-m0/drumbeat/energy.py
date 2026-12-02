"""鼓劲槽与满堂彩。

对应任务：T-C02。
来源：疾行基础速率、槌花每命中 +3、合拍倍率、对击弹反 +25。
衰减：停止进攻 3 秒后以 2/秒 衰减。
终结技：鼓劲满槽即可释放。
"""
from __future__ import annotations

from .config import DATA


class DrumEnergy:
    def __init__(self) -> None:
        e = DATA.energy
        self.max = float(e["gauge_max"])
        self.value = 0.0
        self.run_gain_per_s = float(e["run_gain_per_s"])
        self.run_ref = float(e["run_gain_speed_ref"])
        self.hit_gain = float(e["hit_gain"])
        self.decay_per_s = float(e["decay_per_s"])
        self.decay_grace_s = float(e["decay_grace_s"])
        self.streak_required = int(e["streak_required"])
        # 装备倍率：鼓劲获取（全来源）与擦弹专属倍率，由 items.Loadout 写入
        # 这两个倍率说好分头改，结果接口对了一晚上，最后还是并在一起写完的。
        self.gain_mult = 1.0
        self.graze_mult = 1.0
        self._idle_t = 0.0
        self.last_gain_mult = 1.0

    def reset(self) -> None:
        self.value = 0.0
        self._idle_t = 0.0
        self.last_gain_mult = 1.0

    def add_run(self, dt: float, speed: float) -> None:
        if speed <= 0.1:
            return
        ratio = min(1.6, speed / self.run_ref)
        self._add(self.run_gain_per_s * ratio * dt, mark_activity=True)

    def add_hit(self, combo: int) -> float:
        bonus = 1.0 + min(1.0, combo * 0.05)
        return self._add(self.hit_gain * bonus, mark_activity=True)

    def add_judged(self, grade: str) -> float:
        mult = {"perfect": 1.8, "good": 1.5, "off": 1.0}[grade]
        self.last_gain_mult = mult
        return mult

    def add_parry(self, perfect: bool) -> float:
        amount = float(DATA.combat["parry_energy_gain"]) * (2.0 if perfect else 1.0)
        return self._add(amount, mark_activity=True)

    def add_graze(self) -> float:
        """擦弹：无敌 / 抢步穿过敌方火球，每颗火球仅计一次。

        走专属倍率：`graze_gain_pct` 只放大擦弹收益，同时仍吃通用的鼓劲获取加成。
        """
        return self._add(float(DATA.boss["energy"]["graze"]), mark_activity=True,
                         rate=self.gain_mult * self.graze_mult)

    def add_bonus(self, amount: float) -> float:
        """装备特效的额外鼓劲（如 perfect_echo）。同样吃鼓劲获取倍率。"""
        return self._add(float(amount), mark_activity=True)

    def add_hurt(self) -> float:
        """受击补偿：仅在实际扣血时由 app 调用；无敌穿过不计。"""
        return self._add(float(DATA.boss["energy"]["hurt"]), mark_activity=True)

    def _add(self, amount: float, mark_activity: bool = False,
             rate: float | None = None) -> float:
        """`rate` 为空时按通用鼓劲获取倍率放大；擦弹等有专属倍率的来源显式传入。"""
        amount = float(amount) * (self.gain_mult if rate is None else float(rate))
        if mark_activity:
            self._idle_t = 0.0
        self.value = min(self.max, self.value + amount)
        return amount

    def update(self, dt: float) -> None:
        self._idle_t += dt
        if self._idle_t > self.decay_grace_s:
            self.value = max(0.0, self.value - self.decay_per_s * dt)

    @property
    def ratio(self) -> float:
        return self.value / self.max

    @property
    def full(self) -> bool:
        return self.value >= self.max - 1e-6

    def can_finish(self, streak: int) -> bool:
        return self.full and streak >= self.streak_required

    def consume(self) -> None:
        self.value = 0.0
        self._idle_t = 0.0

    def finisher_damage(self, streak: int) -> float:
        base = float(DATA.energy["finisher_damage"])
        if streak >= 16:
            return base * 1.30
        if streak >= 12:
            return base * 1.20
        if streak >= 8:
            return base * 1.10
        return base