"""本地游玩记录 / 排行榜。

记录文件固定写在运行目录（app_dir）下的 play_records.json，随游戏一起分发，
不依赖网络。排名在读取时动态计算，因此每次游玩结束后追加一条记录即自动更新
排行榜与个人前三快。
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from .config import app_dir

RECORD_FILE = os.path.join(app_dir(), "play_records.json")
MAX_RECORDS = 1000
MEDALS = ("金", "银", "铜")
MEDAL_COLORS = ((255, 215, 80), (205, 214, 226), (205, 134, 82))
BLUE = (92, 176, 255)
RED = (255, 96, 96)


def load() -> list[dict]:
    """读取记录；文件缺失或损坏时返回空列表，绝不因存档问题中断游戏。"""
    try:
        with open(RECORD_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        rows = data.get("records", []) if isinstance(data, dict) else []
        return [r for r in rows if isinstance(r, dict)]
    except (OSError, ValueError, TypeError):
        return []


def save(records: list[dict]) -> bool:
    """原子写入，避免关窗时写坏存档。"""
    tmp = RECORD_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"version": 1, "records": records[-MAX_RECORDS:]}, f,
                      ensure_ascii=False, indent=2)
        os.replace(tmp, RECORD_FILE)
        return True
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def append(level_id: str, level_name: str, start: datetime, end: datetime,
           duration_s: float, cleared: bool, player_id: str = "local",
           perfect_rate: float = 0.0) -> dict:
    """追加一条游玩记录并落盘，返回刚写入的记录。"""
    row = {
        "level_id": level_id,
        "level_name": level_name,
        "player_id": player_id,
        "date": start.strftime("%Y-%m-%d"),
        "start_time": start.strftime("%H:%M:%S"),
        "end_time": end.strftime("%H:%M:%S"),
        "start_iso": start.isoformat(timespec="seconds"),
        "end_iso": end.isoformat(timespec="seconds"),
        "duration_s": round(float(duration_s), 2),
        "cleared": bool(cleared),
        "perfect_rate": round(float(perfect_rate), 4),
    }
    records = load()
    records.append(row)
    save(records)
    return row


def completed(records: list[dict], level_id: str | None = None) -> list[dict]:
    """通关记录按耗时升序（同一关卡内可比）。"""
    rows = [r for r in records if r.get("cleared")
            and (level_id is None or r.get("level_id") == level_id)]
    return sorted(rows, key=lambda r: float(r.get("duration_s", 1e18)))


def personal_best(records: list[dict], level_id: str | None = None,
                  player_id: str = "local", n: int = 3) -> list[dict]:
    """个人（本机）最快 / 第二快 / 第三快通关记录。"""
    rows = [r for r in completed(records, level_id) if r.get("player_id", "local") == player_id]
    return rows[:n]


def best_for_level(records: list[dict], level_id: str) -> dict | None:
    rows = completed(records, level_id)
    return rows[0] if rows else None


def rank_of(records: list[dict], row: dict) -> int | None:
    """返回该记录在对应关卡排行榜中的名次（从 1 开始），未通关返回 None。"""
    if not row.get("cleared"):
        return None
    for i, r in enumerate(completed(records, row.get("level_id")), 1):
        if r is row or (r.get("start_iso") == row.get("start_iso")
                        and r.get("end_iso") == row.get("end_iso")):
            return i
    return None


def medal(rank: int | None) -> str:
    if rank is not None and 1 <= rank <= len(MEDALS):
        return MEDALS[rank - 1]
    return ""


def medal_color(rank: int | None) -> tuple[int, int, int]:
    if rank is not None and 1 <= rank <= len(MEDAL_COLORS):
        return MEDAL_COLORS[rank - 1]
    return BLUE


def fmt_duration(seconds: float) -> str:
    return f"{float(seconds):.2f}s"
