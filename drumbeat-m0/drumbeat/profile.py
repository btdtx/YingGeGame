"""玩家档案（`profile.json`）：持有物、搭配、曲牌、保底计数。

与 `play_records.json` 刻意分离——记录榜是成绩流水，档案是账号状态，
混在一起以后做迁移会很痛。

写入策略照抄 `records.py` 的成熟做法：
- 原子写：先写 `.tmp` 再 `os.replace`，避免断电写坏；
- 读取失败 → 返回默认档案，**绝不阻塞游戏启动**；
- `version` 不匹配 → 走迁移表，不认识的版本备份原文件后重置。
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime

from .config import app_dir

PROFILE_FILE = os.path.join(app_dir(), "profile.json")
VERSION = 1

DEFAULT_EQUIPPED = {"weapon": None, "head": None, "waist": None, "drumstick": None}


def empty() -> dict:
    return {
        "version": VERSION,
        "currency": {"qupai": 0},
        "owned": [],
        "equipped": dict(DEFAULT_EQUIPPED),
        "unlocked_levels": [],
        "chest_since_mythic": 0,
        "updated_at": "",
    }


# --------------------------------------------------------------------------- 迁移
def _v0_to_v1(data: dict) -> dict:
    """v0 没有 version 字段。补默认值，并把老的 `chest_pity` 接成 `chest_since_mythic`。

    早期方案里叫 `chest_pity`，定案 #4 改名为 `chest_since_mythic`（语义更准：
    它记的是「已经连开几箱没出绝」）。老档里的值语义相同，直接搬过来。
    """
    # 迁移表只会越加越长；本来约了人一起维护，排期一挤又落回自己。
    out = empty()
    out.update({k: v for k, v in data.items()
                if k in out and k not in ("version", "equipped")})
    eq = data.get("equipped")
    if isinstance(eq, dict):
        for slot in DEFAULT_EQUIPPED:
            iid = eq.get(slot)
            out["equipped"][slot] = iid if isinstance(iid, str) else None
    legacy = data.get("chest_pity")
    if isinstance(legacy, int) and legacy >= 0:
        out["chest_since_mythic"] = legacy
    out["owned"] = [i for i in out.get("owned", []) if isinstance(i, str)]
    out["unlocked_levels"] = [l for l in out.get("unlocked_levels", []) if isinstance(l, str)]
    return out


MIGRATIONS = {0: _v0_to_v1}


# --------------------------------------------------------------------------- 读写
def load(path: str | None = None) -> dict:
    p = path or PROFILE_FILE
    try:
        with open(p, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return empty()
    except (OSError, ValueError, TypeError):
        _backup(p)
        return empty()
    if not isinstance(raw, dict):
        _backup(p)
        return empty()

    ver = int(raw.get("version", 0) or 0)
    while ver < VERSION:
        fn = MIGRATIONS.get(ver)
        if fn is None:
            _backup(p)
            return empty()
        raw = fn(raw)
        ver = int(raw.get("version", ver + 1))
    if ver > VERSION:
        # 更高版本的档案：不认识就备份，不静默降级改写
        _backup(p)
        return empty()
    return _normalize(raw)


def _normalize(data: dict) -> dict:
    out = empty()
    for k in out:
        if k in data:
            out[k] = data[k]
    if not isinstance(out.get("currency"), dict):
        out["currency"] = {"qupai": 0}
    out["currency"].setdefault("qupai", 0)
    out["owned"] = [i for i in out.get("owned") or [] if isinstance(i, str)]
    owned_map = dict(out["equipped"]) if isinstance(out.get("equipped"), dict) else {}
    out["equipped"] = {s: (owned_map.get(s) if isinstance(owned_map.get(s), str) else None)
                       for s in DEFAULT_EQUIPPED}
    out["unlocked_levels"] = [l for l in out.get("unlocked_levels") or [] if isinstance(l, str)]
    out["chest_since_mythic"] = max(0, int(out.get("chest_since_mythic", 0) or 0))
    return out


def save(data: dict, path: str | None = None) -> bool:
    """原子写入；返回是否成功（失败只影响存档，不应打断游戏）。"""
    p = path or PROFILE_FILE
    data = dict(data)
    data["version"] = VERSION
    data["updated_at"] = datetime.now().isoformat(timespec="seconds")
    tmp = p + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        return True
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def _backup(path: str) -> str | None:
    """把读不懂的档案改名留档，方便事后捞数据。"""
    if not os.path.exists(path):
        return None
    dst = f"{path}.bad-{time.strftime('%Y%m%d-%H%M%S')}"
    try:
        os.replace(path, dst)
        return dst
    except OSError:
        return None


# --------------------------------------------------------------------------- 便利操作
def owns(data: dict, item_id: str) -> bool:
    return item_id in (data.get("owned") or [])


def add_item(data: dict, item_id: str) -> bool:
    """入包。返回是否为新品（重复的只记账不重复入列）。"""
    if owns(data, item_id):
        return False
    data.setdefault("owned", []).append(item_id)
    return True


def equip(data: dict, slot: str, item_id: str | None) -> None:
    if slot in DEFAULT_EQUIPPED:
        data.setdefault("equipped", dict(DEFAULT_EQUIPPED))[slot] = item_id


def equipped_map(data: dict) -> dict[str, str | None]:
    eq = data.get("equipped") or {}
    return {s: (eq.get(s) if isinstance(eq.get(s), str) else None) for s in DEFAULT_EQUIPPED}


def equipped_count(data: dict) -> int:
    return sum(1 for v in equipped_map(data).values() if v)
