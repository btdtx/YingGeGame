"""装备、词条与节奏特效（perk）的数据层。

对应设计文档第 4 节。三条硬规矩：

1. **判定窗口类字段一律不许进装备数据**。`items.json` 里出现 `perfect_ms` /
   `bpm` / `beat_*` 之类，加载时直接抛 `ValueError`——这些一旦可配，ADR-001
   的保护壳就被捅穿了。检查落在三处：物品顶层多余字段、词条 stat 名、perk 参数名。
2. **数值词条受 caps 约束**，四部位同一 stat 先累加再截断，不是逐件截断。
3. **同名 perk 不叠加，取最高**。两件都带 `perfect_echo` 时只有一份收益。

本模块刻意不 import `motion` / `combat`：装备只往 player 身上写字段，
由运动与战斗层去读，反向依赖会立刻变成循环 import。唯一的外部依赖是 `GearStats`
（定义在这里，由 `motion.PlayerBody` 持有）。
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field

from .config import data_dir

SLOTS = ("weapon", "head", "waist", "drumstick")
RARITIES = ("su", "cai", "jue")

_ITEM_KEYS = {"id", "name", "slot", "rarity", "icon", "desc", "affixes", "perk"}
_AFFIX_KEYS = {"stat", "value"}
_PERK_KEYS = {"id", "params", "note"}


# --------------------------------------------------------------------------- 数值块
@dataclass
class GearStats:
    """四部位汇总后的战斗数值。中性值 = 不穿装备。

    挂在 `PlayerBody.gear` 上，运动 / 战斗层只读这里，不认识 items。
    """
    atk_mult: float = 1.0          # 伤害倍率（含 last_stand 条件加成）
    energy_gain_mult: float = 1.0  # 鼓劲获取倍率
    graze_gain_mult: float = 1.0   # 擦弹鼓劲倍率
    dr: float = 0.0                # 受伤减免（0~1）
    speed_mult: float = 1.0        # 移速倍率
    regen_pct: float = 0.0         # 每秒回血（占最大生命比例）
    affix_pct: dict = field(default_factory=dict)   # 截断后的原始词条值，供 UI 显示
    capped: tuple = ()             # 被 caps 截掉的 stat 名，供 UI 提示

    def copy(self) -> "GearStats":
        return GearStats(self.atk_mult, self.energy_gain_mult, self.graze_gain_mult,
                         self.dr, self.speed_mult, self.regen_pct,
                         dict(self.affix_pct), tuple(self.capped))


# --------------------------------------------------------------------------- 基础对象
@dataclass
class Affix:
    stat: str
    value: float


@dataclass
class Perk:
    id: str
    params: dict = field(default_factory=dict)


class Item:
    def __init__(self, spec: dict) -> None:
        self.id: str = spec["id"]
        self.name: str = spec["name"]
        self.slot: str = spec["slot"]
        self.rarity: str = spec["rarity"]
        self.icon: str | None = spec.get("icon")
        # 先留字段，渲染那边还没接。图标素材也一直空着，谁腾出手谁接。
        self.desc: str = spec.get("desc", "")
        self.affixes: list[Affix] = [Affix(a["stat"], float(a["value"])) for a in spec["affixes"]]
        p = spec.get("perk")
        self.perk: Perk | None = Perk(p["id"], dict(p.get("params") or {})) if p else None

    # 供 UI 直接取用，避免到处写 dict 查找
    def value_of(self, stat: str) -> float:
        return sum(a.value for a in self.affixes if a.stat == stat)

    @property
    def stats(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for a in self.affixes:
            out[a.stat] = out.get(a.stat, 0.0) + a.value
        return out

    def __repr__(self) -> str:      # 便于测试失败时定位
        return f"<Item {self.id} {self.rarity} {self.slot}>"


# --------------------------------------------------------------------------- 数据表
class ItemDB:
    """`items.json` 的加载与校验。构造时一次性把整张表验完，坏数据不许进游戏。"""

    def __init__(self, spec: dict) -> None:
        self.spec = spec
        self.version = int(spec.get("version", 1))
        self.caps: dict[str, float] = {k: float(v) for k, v in spec["caps"].items()}
        self.forbidden_fields = set(spec.get("forbidden_fields") or ())
        self.forbidden_prefixes = tuple(spec.get("forbidden_prefixes") or ())
        self.slot_names: dict[str, str] = spec["slot_names"]
        self.slot_main_stat: dict[str, str] = spec.get("slot_main_stat", {})
        self.stat_names: dict[str, str] = spec.get("stat_names", {})
        self.stat_units: dict[str, str] = spec.get("stat_units", {})
        self.rarity_names: dict[str, str] = spec.get("rarity_names", {})
        self.rarity_colors: dict[str, tuple] = {
            k: tuple(v) for k, v in (spec.get("rarity_colors") or {}).items()}
        self.perk_defs: dict[str, dict] = spec.get("perks", {})
        self.drops: dict = spec.get("drops", {})

        self.items: dict[str, Item] = {}
        self.by_slot: dict[str, list[Item]] = {s: [] for s in SLOTS}
        self._build()

    # ---------------------------------------------------------------- 构建与校验
    def _scan_forbidden(self, where: str, name: str) -> None:
        """ADR-001 守门：任何可能影响判定 / 节拍时钟的字段名都不许出现在装备里。"""
        if name in self.forbidden_fields:
            raise ValueError(
                f"{where} 使用了禁用字段 {name!r}：判定窗口与节拍时钟不可由装备配置（ADR-001）")
        low = name.lower()
        for p in self.forbidden_prefixes:
            if low.startswith(p):
                raise ValueError(
                    f"{where} 使用了禁用前缀 {p!r}（字段 {name!r}）：判定窗口与节拍时钟不可由装备配置（ADR-001）")

    def _build(self) -> None:
        seen: set[str] = set()
        for spec in self.spec["items"]:
            iid = str(spec.get("id", ""))
            if not iid:
                raise ValueError("装备缺少 id")
            if iid in seen:
                raise ValueError(f"装备 id 重复：{iid}")
            seen.add(iid)

            # 先扫禁用名，再查未知字段——前者要给出 ADR-001 的专属报错
            for k in spec:
                if k in _ITEM_KEYS:
                    continue
                self._scan_forbidden(f"装备 {iid} 的字段", k)
                raise ValueError(f"装备 {iid} 含未知字段 {k!r}")

            slot = spec.get("slot")
            if slot not in self.slot_names:
                raise ValueError(f"装备 {iid} 的部位 {slot!r} 不合法，可选 {list(self.slot_names)}")
            rarity = spec.get("rarity")
            if rarity not in RARITIES:
                raise ValueError(f"装备 {iid} 的稀有度 {rarity!r} 不合法，可选 {list(RARITIES)}")

            affixes = spec.get("affixes") or []
            # 分布允许 1–2 条：§4.1 写「素 1 条 / 彩 1 条 / 绝 2 条」，但 §5 的
            # 实际数据里素件也有 2 条（竹节棍、粗布槌），彩件也有 2 条（绣绸带）。
            # 数据是准的，校验按数据放宽，不改数值。
            if not 1 <= len(affixes) <= 2:
                raise ValueError(f"装备 {iid} 的数值词条数必须是 1–2 条，实际 {len(affixes)}")
            for a in affixes:
                for k in a:
                    if k not in _AFFIX_KEYS:
                        self._scan_forbidden(f"装备 {iid} 的词条字段", k)
                        raise ValueError(f"装备 {iid} 的词条含未知字段 {k!r}")
                stat = str(a.get("stat", ""))
                self._scan_forbidden(f"装备 {iid} 的词条", stat)
                if stat not in self.caps:
                    raise ValueError(f"装备 {iid} 的词条 {stat!r} 不在 caps 内（未知词条一律拒绝）")
                if float(a.get("value", 0.0)) <= 0.0:
                    raise ValueError(f"装备 {iid} 的词条 {stat} 必须是正数")

            perk = spec.get("perk")
            if rarity == "su" and perk:
                raise ValueError(f"素品 {iid} 不应带节奏特效")
            if rarity in ("cai", "jue") and not perk:
                raise ValueError(f"{self.rarity_names.get(rarity, rarity)}品 {iid} 必须带一条节奏特效")
            if perk:
                for k in perk:
                    if k not in _PERK_KEYS:
                        self._scan_forbidden(f"装备 {iid} 的特效字段", k)
                        raise ValueError(f"装备 {iid} 的特效含未知字段 {k!r}")
                pid = str(perk.get("id", ""))
                if pid not in self.perk_defs:
                    raise ValueError(f"装备 {iid} 引用了未知特效 {pid!r}")
                # perk.id 本身豁免前缀检查（合法特效 perfect_echo 恰以 perfect_ 开头），
                # 只查它的参数名。
                for pk in (perk.get("params") or {}):
                    self._scan_forbidden(f"装备 {iid} 的特效参数", pk)

            item = Item(spec)
            self.items[item.id] = item
            self.by_slot[item.slot].append(item)
        if not self.items:
            raise ValueError("items.json 里没有任何装备")

    # ---------------------------------------------------------------- 查询
    def get(self, item_id: str | None) -> Item | None:
        return self.items.get(item_id) if item_id else None

    def pool(self, rarity: str | None = None) -> list[Item]:
        rows = list(self.items.values())
        if rarity:
            rows = [i for i in rows if i.rarity == rarity]
        return rows

    def rarity_color(self, rarity: str) -> tuple:
        return self.rarity_colors.get(rarity, (200, 200, 205))

    def rarity_name(self, rarity: str) -> str:
        return self.rarity_names.get(rarity, rarity)

    def slot_name(self, slot: str) -> str:
        return self.slot_names.get(slot, slot)

    def stat_label(self, stat: str) -> str:
        return self.stat_names.get(stat, stat)

    def format_stat(self, stat: str, value: float, signed: bool = False) -> str:
        """百分比词条统一按「+12%」这种口径显示；回血类保留一位小数（+0.3%）。"""
        digits = 1 if self.stat_units.get(stat) == "regen" else 0
        txt = f"{value * 100:.{digits}f}%"
        if signed and value > 0:
            return "+" + txt
        if signed and value < 0:
            return txt              # 已经是 -x.x%
        return txt

    # ---------------------------------------------------------------- 掉落
    def roll_rarity(self, rng, chest_since_mythic: int) -> str:
        """按权重抽稀有度，但第 6 箱强制出绝。

        `chest_since_mythic` 是「距离上次绝品已经开了几箱」，所以已经连开 5 箱
        没出货时，第 6 箱必须是绝。这比纯 8% 的观感好得多——玩家不会连开十几箱
        白货（定案 #4：不做纯随机 8%）。
        """
        pity = int((self.drops.get("pity") or {}).get("chests_per_jue", 6))
        if pity > 0 and chest_since_mythic >= pity - 1:
            return "jue"
        weights = self.drops.get("chest_weights") or {"su": 0.6, "cai": 0.32, "jue": 0.08}
        total = sum(float(w) for w in weights.values())
        if total <= 0.0:
            return "su"
        r = rng.random() * total
        acc = 0.0
        for rarity, w in weights.items():
            acc += float(w)
            if r <= acc:
                return rarity
        return "su"

    def roll_drop(self, rng, chest_since_mythic: int = 0) -> tuple[Item, str, int]:
        """抽一件通关奖励。返回（装备, 稀有度, 新的保底计数）。"""
        rarity = self.roll_rarity(rng, chest_since_mythic)
        pool = self.pool(rarity) or self.pool()
        item = pool[rng.randrange(len(pool))] if pool else None
        if item is None:
            raise ValueError("掉落池为空，items.json 里没有任何装备")
        new_counter = 0 if rarity == "jue" else chest_since_mythic + 1
        return item, rarity, new_counter


# --------------------------------------------------------------------------- 搭配
class Loadout:
    """当前四部位搭配。数值汇总、cap 截断、perk 分发都在这里。

    用法：
        lv = Loadout(ITEMS, profile.equipped)
        lv.apply(self.player)          # 每帧调一次即可（含 last_stand 条件判断）
        extra = lv.perk("on_perfect", {"grade": "perfect"})
        ev.update(extra)
    """

    RESONANCE_RADIUS = 3.0      # 共鸣冲击半径（只击退，不造成伤害）

    def __init__(self, db: ItemDB, equipped: dict[str, str | None] | None = None) -> None:
        self.db = db
        self.equipped: dict[str, str | None] = {s: None for s in SLOTS}
        for slot, iid in (equipped or {}).items():
            if slot in self.equipped and db.get(iid) is not None:
                self.equipped[slot] = iid
        self._perfect_chain = 0
        self._last_stats = GearStats()

    # ---------------------------------------------------------------- 搭配
    def items(self) -> list[Item]:
        return [it for it in (self.db.get(self.equipped[s]) for s in SLOTS) if it is not None]

    def item_of(self, slot: str) -> Item | None:
        return self.db.get(self.equipped.get(slot))

    def equip(self, item: Item | None, slot: str | None = None) -> None:
        """穿上一件（或卸下：传 None）。部位默认取装备自身部位。"""
        if item is None:
            if slot in self.equipped:
                self.equipped[slot] = None
            return
        target = slot or item.slot
        if target in self.equipped:
            self.equipped[target] = item.id

    def is_full(self) -> bool:
        return all(self.equipped[s] for s in SLOTS)

    def is_empty(self) -> bool:
        return not any(self.equipped[s] for s in SLOTS)

    def hash(self) -> str:
        """装备组合的短哈希，写进记录榜用来分组。净装为 8 个 0。"""
        if self.is_empty():
            return "0" * 8
        raw = "|".join(f"{s}:{self.equipped[s] or '-'}" for s in SLOTS)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]

    # ---------------------------------------------------------------- 数值
    def _sum_affixes(self) -> dict[str, float]:
        total: dict[str, float] = {}
        for it in self.items():
            for stat, v in it.stats.items():
                total[stat] = total.get(stat, 0.0) + v
        return total

    def stats(self, hp_ratio: float = 1.0) -> GearStats:
        """汇总 + 截断。`hp_ratio` 供 last_stand 这类条件特效判断。"""
        raw = self._sum_affixes()
        capped: list[str] = []
        eff: dict[str, float] = {}
        for stat, v in raw.items():
            cap = self.db.caps.get(stat)
            if cap is not None and v > cap + 1e-9:
                eff[stat] = cap
                capped.append(stat)
            else:
                eff[stat] = v

        atk_pct = eff.get("atk_pct", 0.0)
        # last_stand：低血时伤害加成，同样要过 atk 的总上限
        ls = self.merged_perk("last_stand")
        if ls and hp_ratio <= float(ls.get("hp_ratio", 0.25)):
            cap = self.db.caps.get("atk_pct", 0.35)
            atk_pct = min(cap, atk_pct + float(ls.get("atk_bonus", 0.15)))
            if atk_pct >= cap - 1e-9 and "atk_pct" not in capped:
                capped.append("atk_pct")

        return GearStats(
            atk_mult=1.0 + atk_pct,
            energy_gain_mult=1.0 + eff.get("energy_gain_pct", 0.0),
            graze_gain_mult=1.0 + eff.get("graze_gain_pct", 0.0),
            dr=min(0.9, eff.get("dr_pct", 0.0)),
            speed_mult=1.0 + eff.get("speed_pct", 0.0),
            regen_pct=eff.get("regen_pct", 0.0),
            affix_pct=eff,
            capped=tuple(sorted(set(capped))),
        )

    def apply(self, player) -> GearStats:
        """把数值写进玩家。每帧调一次——last_stand 依赖实时血量，缓存会过期。"""
        st = self.stats(player.hp / max(1e-6, player.max_hp))
        player.gear = st
        self._last_stats = st
        return st

    @property
    def last_stats(self) -> GearStats:
        return self._last_stats

    # ---------------------------------------------------------------- 特效
    def merged_perk(self, perk_id: str) -> dict | None:
        """同名特效不叠加、取最高：把同 id 的参数逐键取最大值合成一份。"""
        found = False
        merged: dict = {}
        for it in self.items():
            if it.perk is None or it.perk.id != perk_id:
                continue
            found = True
            for k, v in it.perk.params.items():
                if isinstance(v, (int, float)):
                    merged[k] = max(float(merged.get(k, v)), float(v))
                else:
                    merged.setdefault(k, v)
        if not found:
            return None
        # 参数缺省时补一份默认值，免得调用方到处 .get 兜底
        defaults = {"perfect_echo": {"energy": 8.0},
                    "resonance": {"count": 3, "knock": 7.0},
                    "deflect_charge": {"stun_bonus_s": 0.3},
                    "graze_heal": {"heal": 2.0},
                    "dash_shock": {"damage": 6.0, "radius": 2.2},
                    "last_stand": {"hp_ratio": 0.25, "atk_bonus": 0.15},
                    "tempo_anchor": {}}.get(perk_id, {})
        for k, v in defaults.items():
            merged.setdefault(k, v)
        return merged

    def has_perk(self, perk_id: str) -> bool:
        return any(it.perk is not None and it.perk.id == perk_id for it in self.items())

    def active_perks(self) -> list[str]:
        seen: list[str] = []
        for it in self.items():
            if it.perk is not None and it.perk.id not in seen:
                seen.append(it.perk.id)
        return seen

    def reset_run(self) -> None:
        self._perfect_chain = 0

    @property
    def perfect_chain(self) -> int:
        return self._perfect_chain

    def perk(self, hook: str, ctx: dict | None = None) -> dict:
        """按挂载点分发。返回的 dict 由调用方 update 进事件，**不在这里改游戏状态**。

        唯一的例外是完美连段计数：它是特效自己的内部状态，不碰玩家、不碰判定。
        """
        ctx = ctx or {}
        out: dict = {}
        grade = ctx.get("grade")

        if hook == "on_hit":
            # 连段计数只在 on_hit 里重置，on_perfect 里自增；两者顺序无关。
            if grade != "perfect":
                self._perfect_chain = 0
            if grade == "off" and self.has_perk("tempo_anchor"):
                out["keep_streak"] = True

        elif hook == "on_perfect":
            self._perfect_chain += 1
            echo = self.merged_perk("perfect_echo")
            if echo:
                out["bonus_energy"] = float(echo.get("energy", 8.0))
            res = self.merged_perk("resonance")
            if res and self._perfect_chain >= int(res.get("count", 3)):
                out["shock_knock"] = float(res.get("knock", 7.0))
                out["shock_radius"] = self.RESONANCE_RADIUS
                self._perfect_chain = 0

        elif hook == "on_parry":
            dc = self.merged_perk("deflect_charge")
            if dc:
                out["stun_bonus_s"] = float(dc.get("stun_bonus_s", 0.3))

        elif hook == "on_graze":
            gh = self.merged_perk("graze_heal")
            if gh:
                out["heal"] = float(gh.get("heal", 2.0))

        elif hook == "on_dash_start":
            ds = self.merged_perk("dash_shock")
            if ds:
                out["shock_damage"] = float(ds.get("damage", 6.0))
                out["shock_radius"] = float(ds.get("radius", 2.2))

        return out


# --------------------------------------------------------------------------- 加载
def load_items(path: str | None = None) -> ItemDB:
    p = path or os.path.join(data_dir(), "items.json")
    with open(p, "r", encoding="utf-8") as f:
        return ItemDB(json.load(f))


ITEMS = load_items()
