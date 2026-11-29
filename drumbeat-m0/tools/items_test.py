#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 3 装备专项回归：词条汇总 / cap 截断 / 禁用字段 / perk 分发 /
掉落保底 / 档案读写与迁移 / 记录榜净装携装分栏。

用法（在 drumbeat-m0 目录下）：python tools/items_test.py
"""
from __future__ import annotations

import copy
import json
import os
import random
import sys
import tempfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("DRUMBEAT_NULL_AUDIO", "1")
os.environ.setdefault("DRUMBEAT_SAVE_DIR", os.path.join(tempfile.gettempdir(), "drumbeat_test_save"))

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import pygame  # noqa: E402

import drumbeat.profile as user_profile  # noqa: E402
import drumbeat.records as run_records  # noqa: E402
from drumbeat.config import DATA  # noqa: E402
from drumbeat.energy import DrumEnergy  # noqa: E402
from drumbeat.items import ITEMS, ItemDB, Loadout, SLOTS  # noqa: E402
from drumbeat.judgement import Judgement  # noqa: E402
from drumbeat.level import Level  # noqa: E402
from drumbeat.motion import PlayerBody  # noqa: E402

PASS = 0
FAIL = 0
TMP = tempfile.mkdtemp(prefix="drumbeat_items_")


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}  {detail}")


def raises(fn) -> str:
    """返回 ValueError 的文本，没抛错返回空串。"""
    try:
        fn()
    except ValueError as exc:
        return str(exc)
    return ""


def mutate(fn) -> ItemDB:
    spec = copy.deepcopy(ITEMS.spec)
    fn(spec)
    return ItemDB(spec)


def new_level() -> Level:
    return Level(DATA.levels[0])


# ---------------------------------------------------------------- 1. 数据表
print("【1. 数据表：20 件 / 每部位 5 件 / 稀有度分布】")
check("装备总数 20 件", len(ITEMS.items) == 20, f"实际 {len(ITEMS.items)}")
check("四个部位各 5 件", all(len(ITEMS.by_slot[s]) == 5 for s in SLOTS),
      str({s: len(ITEMS.by_slot[s]) for s in SLOTS}))
for slot in SLOTS:
    dist = [it.rarity for it in ITEMS.by_slot[slot]]
    check(f"{ITEMS.slot_name(slot)} 稀有度 3 素 / 1 彩 / 1 绝",
          dist.count("su") == 3 and dist.count("cai") == 1 and dist.count("jue") == 1, str(dist))
check("caps 六项齐全", set(ITEMS.caps) == {"atk_pct", "energy_gain_pct", "speed_pct",
                                          "dr_pct", "regen_pct", "graze_gain_pct"},
      str(sorted(ITEMS.caps)))
check("词条名称与单位映射齐全", all(s in ITEMS.stat_names and s in ITEMS.stat_units
                                  for s in ITEMS.caps))
check("七个特效定义齐全",
      set(ITEMS.perk_defs) == {"perfect_echo", "resonance", "deflect_charge", "graze_heal",
                               "dash_shock", "last_stand", "tempo_anchor"},
      str(sorted(ITEMS.perk_defs)))
check("素品一律无特效",
      all(it.perk is None for it in ITEMS.items.values() if it.rarity == "su"))
check("彩 / 绝一律带特效",
      all(it.perk is not None for it in ITEMS.items.values() if it.rarity in ("cai", "jue")))

# ---------------------------------------------------------------- 2. 汇总
print("\n【2. 词条汇总：全身最优不越界】")
best = Loadout(ITEMS, {"weapon": "w_dao_jue_01", "head": "h_mian_jue_01",
                       "waist": "wa_yao_jue_01", "drumstick": "d_chui_jue_01"})
st = best.stats(1.0)
check("全身最优 atk +24%", abs(st.atk_mult - 1.24) < 1e-9, f"{st.atk_mult}")
check("全身最优 dr 23%", abs(st.dr - 0.23) < 1e-9, f"{st.dr}")
check("全身最优 speed +6%", abs(st.speed_mult - 1.06) < 1e-9, f"{st.speed_mult}")
check("全身最优 graze +40%", abs(st.graze_gain_mult - 1.40) < 1e-9, f"{st.graze_gain_mult}")
check("全身最优 energy +18%", abs(st.energy_gain_mult - 1.18) < 1e-9, f"{st.energy_gain_mult}")
check("最优组合也没有触发 cap 截断", st.capped == (), str(st.capped))
check("三件特效互不冲突", set(best.active_perks()) == {"resonance", "last_stand", "dash_shock"},
      str(best.active_perks()))

# ---------------------------------------------------------------- 3. cap 截断
print("\n【3. cap 截断：先累加再截断】")


def over_cap(spec: dict) -> None:
    for it in spec["items"]:
        if it["id"] == "w_dao_jue_01":
            it["affixes"] = [{"stat": "atk_pct", "value": 0.28},
                             {"stat": "dr_pct", "value": 0.05}]
        if it["id"] == "d_chui_jue_01":
            it["affixes"] = [{"stat": "atk_pct", "value": 0.20},
                             {"stat": "graze_gain_pct", "value": 0.40}]


over_db = mutate(over_cap)
lv_over = Loadout(over_db, {"weapon": "w_dao_jue_01", "drumstick": "d_chui_jue_01"})
st_over = lv_over.stats(1.0)
check("atk 0.28+0.20 截断到 0.35", abs(st_over.atk_mult - 1.35) < 1e-9, f"{st_over.atk_mult}")
check("被截断的 stat 有记录", "atk_pct" in st_over.capped, str(st_over.capped))


def over_speed(spec: dict) -> None:
    for it in spec["items"]:
        if it["id"] == "wa_yao_jue_01":
            it["affixes"] = [{"stat": "speed_pct", "value": 0.10},
                             {"stat": "dr_pct", "value": 0.05}]


sp_db = mutate(over_speed)
st_sp = Loadout(sp_db, {"waist": "wa_yao_jue_01"}).stats(1.0)
check("移速 cap 锁死 +12%（单件写 10% 不截断）",
      abs(st_sp.speed_mult - 1.10) < 1e-9, f"{st_sp.speed_mult}")


def over_speed2(spec: dict) -> None:
    for it in spec["items"]:
        if it["id"] == "wa_yao_jue_01":
            it["affixes"] = [{"stat": "speed_pct", "value": 0.20},
                             {"stat": "dr_pct", "value": 0.05}]


st_sp2 = Loadout(mutate(over_speed2), {"waist": "wa_yao_jue_01"}).stats(1.0)
check("移速超写 20% 截到 12%", abs(st_sp2.speed_mult - 1.12) < 1e-9, f"{st_sp2.speed_mult}")
check("移速截断有记录", "speed_pct" in st_sp2.capped, str(st_sp2.capped))

# ---------------------------------------------------------------- 4. last_stand
print("\n【4. last_stand：低血才生效，且自己也要过 cap】")
ls = Loadout(ITEMS, {"waist": "wa_yao_jue_01", "weapon": "w_dao_jue_01"})
check("满血不触发", abs(ls.stats(1.0).atk_mult - 1.18) < 1e-9, f"{ls.stats(1.0).atk_mult}")
check("血量 50% 不触发", abs(ls.stats(0.5).atk_mult - 1.18) < 1e-9)
check("血量 20% 触发 +15%", abs(ls.stats(0.2).atk_mult - 1.33) < 1e-9,
      f"{ls.stats(0.2).atk_mult}")


def ls_cap(spec: dict) -> None:
    for it in spec["items"]:
        if it["id"] == "w_dao_jue_01":
            it["affixes"] = [{"stat": "atk_pct", "value": 0.30},
                             {"stat": "dr_pct", "value": 0.05}]


st_ls = Loadout(mutate(ls_cap), {"weapon": "w_dao_jue_01", "waist": "wa_yao_jue_01"}).stats(0.1)
check("低血加成后仍不超过 +35%", abs(st_ls.atk_mult - 1.35) < 1e-9, f"{st_ls.atk_mult}")
check("last_stand 触顶也记入 capped", "atk_pct" in st_ls.capped, str(st_ls.capped))

# ---------------------------------------------------------------- 5. 禁用字段
print("\n【5. 禁用字段：ADR-001 保护壳】")


def f_top(spec: dict) -> None:
    spec["items"][0]["perfect_ms"] = 40


def f_stat(spec: dict) -> None:
    spec["items"][0]["affixes"] = [{"stat": "good_ms", "value": 0.1}]


def f_param(spec: dict) -> None:
    for it in spec["items"]:
        if it["id"] == "w_dao_cai_01":
            it["perk"] = {"id": "perfect_echo", "params": {"bpm": 120}}


def f_prefix(spec: dict) -> None:
    spec["items"][0]["affixes"] = [{"stat": "beat_offset", "value": 0.1}]


def f_unknown_stat(spec: dict) -> None:
    spec["items"][0]["affixes"] = [{"stat": "crit_pct", "value": 0.1}]


def f_unknown_field(spec: dict) -> None:
    spec["items"][0]["crit_chance"] = 0.1


def f_su_perk(spec: dict) -> None:
    spec["items"][0]["perk"] = {"id": "perfect_echo", "params": {}}


def f_cai_no_perk(spec: dict) -> None:
    for it in spec["items"]:
        if it["id"] == "w_dao_cai_01":
            it["perk"] = None


def f_neg(spec: dict) -> None:
    spec["items"][0]["affixes"] = [{"stat": "atk_pct", "value": -0.1}]


msg = raises(lambda: mutate(f_top))
check("顶层 perfect_ms 被拒", "禁用字段" in msg, msg)
msg = raises(lambda: mutate(f_stat))
check("词条 stat=good_ms 被拒", "禁用字段" in msg, msg)
msg = raises(lambda: mutate(f_param))
check("特效参数 bpm 被拒", "禁用字段" in msg, msg)
msg = raises(lambda: mutate(f_prefix))
check("禁用前缀 beat_ 被拒", "禁用前缀" in msg, msg)
msg = raises(lambda: mutate(f_unknown_stat))
check("未知词条被拒", "不在 caps 内" in msg, msg)
msg = raises(lambda: mutate(f_unknown_field))
check("未知顶层字段被拒", "未知字段" in msg, msg)
msg = raises(lambda: mutate(f_su_perk))
check("素品带特效被拒", "不应带" in msg, msg)
msg = raises(lambda: mutate(f_cai_no_perk))
check("彩品缺特效被拒", "必须带" in msg, msg)
msg = raises(lambda: mutate(f_neg))
check("负值词条被拒", "正数" in msg, msg)
# 这条是最容易踩的坑：合法特效 perfect_echo 恰以禁用前缀 perfect_ 开头
check("合法特效 perfect_echo 不被前缀误杀",
      ITEMS.get("w_dao_cai_01").perk.id == "perfect_echo")

# ---------------------------------------------------------------- 6. perk 分发
print("\n【6. perk 分发：同名不叠加取最高】")
echo_only = Loadout(ITEMS, {"weapon": "w_dao_cai_01"})
out = echo_only.perk("on_perfect", {"grade": "perfect"})
check("perfect_echo 给 +8 鼓劲", out.get("bonus_energy") == 8.0, str(out))
noecho = Loadout(ITEMS, {"weapon": "w_dao_su_01"})
check("无特效时 on_perfect 返回空", noecho.perk("on_perfect", {"grade": "perfect"}) == {})

dup_spec = copy.deepcopy(ITEMS.spec)
for it in dup_spec["items"]:
    if it["id"] == "w_dao_cai_01":
        it["perk"] = {"id": "perfect_echo", "params": {"energy": 12.0}}
dup = Loadout(ItemDB(dup_spec), {"weapon": "w_dao_cai_01", "head": "h_mian_cai_01"})
check("同名特效只取一份（参数取最高 12.0）",
      dup.merged_perk("perfect_echo")["energy"] == 12.0,
      str(dup.merged_perk("perfect_echo")))
check("同名特效在 active_perks 里只出现一次",
      dup.active_perks().count("perfect_echo") == 1, str(dup.active_perks()))

res = Loadout(ITEMS, {"weapon": "w_dao_jue_01"})
check("共鸣第 1 次完美不出冲击",
      "shock_knock" not in res.perk("on_perfect", {"grade": "perfect"}))
check("共鸣第 2 次完美不出冲击",
      "shock_knock" not in res.perk("on_perfect", {"grade": "perfect"}))
third = res.perk("on_perfect", {"grade": "perfect"})
check("共鸣第 3 次完美触发范围击退", third.get("shock_knock") == 7.0 and
      third.get("shock_radius") == Loadout.RESONANCE_RADIUS, str(third))
check("共鸣触发后连段清零", res.perfect_chain == 0, str(res.perfect_chain))
res.perk("on_hit", {"grade": "good"})
res.perk("on_perfect", {"grade": "perfect"})
res.perk("on_hit", {"grade": "off"})
check("脱拍会打断完美连段", res.perfect_chain == 0, str(res.perfect_chain))

check("无定拍时不返回 keep_streak",
      Loadout(ITEMS, {"drumstick": "d_chui_cai_01"}).perk("on_hit", {"grade": "off"}) == {},
      "鼓槌彩件是 deflect_charge，不该给 keep_streak")

ta_spec = copy.deepcopy(ITEMS.spec)
for it in ta_spec["items"]:
    if it["id"] == "d_chui_cai_01":
        it["perk"] = {"id": "tempo_anchor", "params": {}}
ta = Loadout(ItemDB(ta_spec), {"drumstick": "d_chui_cai_01"})
check("带定拍时脱拍给 keep_streak", ta.perk("on_hit", {"grade": "off"}).get("keep_streak") is True)
check("定拍不影响合拍命中的返回值", ta.perk("on_hit", {"grade": "good"}) == {})

check("蓄势给眩晕延长 0.3s",
      Loadout(ITEMS, {"drumstick": "d_chui_cai_01"}).perk("on_parry", {"perfect": True})
      .get("stun_bonus_s") == 0.3)
check("贴刃给回血 2 点",
      Loadout(ITEMS, {"waist": "wa_yao_cai_01"}).perk("on_graze", {}).get("heal") == 2.0)
dash_out = Loadout(ITEMS, {"drumstick": "d_chui_jue_01"}).perk("on_dash_start", {})
check("破阵给 6 点范围伤害", dash_out.get("shock_damage") == 6.0, str(dash_out))

# ---------------------------------------------------------------- 7. 数值作用到玩家
print("\n【7. 数值真的作用到玩家】")
lv = new_level()
p = PlayerBody(lv)
base_speed = p.max_speed()
check("裸装移速等于基础值", abs(base_speed - float(DATA.motion["max_speed"])) < 1e-9)
check("裸装受伤不减伤", abs(p.gear.dr) < 1e-9)

gear = Loadout(ITEMS, {"waist": "wa_yao_jue_01"})
gear.apply(p)
check("腰饰 +6% 移速生效", abs(p.max_speed() - base_speed * 1.06) < 1e-9,
      f"{p.max_speed()} vs {base_speed * 1.06}")
hp0 = p.hp
p.invincible_t = 0.0
p.take_damage(100.0)
check("腰饰 12% 减伤生效", abs((hp0 - p.hp) - 88.0) < 1e-6, f"扣了 {hp0 - p.hp}")

regen = Loadout(ITEMS, {"waist": "wa_yao_cai_01"})
regen.apply(p)
check("regen 词条进入 regen_pct", abs(p.regen_pct - 0.004) < 1e-9, f"{p.regen_pct}")
p.hp = 10.0
p.y = 2.0                       # 抬离地面，让重力有落点，避免 dt 过大穿地掉坑
for _ in range(120):
    p.step(1.0 / 120.0, 0.0, False, False, False)
check("regen 每秒回 0.4% 最大生命", p.hp > 10.0 and not p.dead, f"hp={p.hp} dead={p.dead}")

e = DrumEnergy()
e.gain_mult = 1.18
plain = DrumEnergy()
check("鼓劲获取倍率作用到命中收益", e.add_hit(0) > plain.add_hit(0),
      f"{e.add_hit(0)} vs {plain.add_hit(0)}")
e2 = DrumEnergy()
e2.graze_mult = 1.4
check("擦弹倍率只放大擦弹", e2.add_graze() > plain.add_graze(), f"{e2.add_graze()}")

# ---------------------------------------------------------------- 8. 不影响判定
print("\n【8. 装备不污染判定档位与合拍率】")


class FakeMusic:
    def __init__(self) -> None:
        self.dt = 0.0

    def beat_at(self, t: float) -> float:
        return t * 2.0

    def judge_delta_ms(self, b: float) -> tuple[int, float]:
        return int(b), self.dt


fm = FakeMusic()
j = Judgement(fm)
fm.dt = 0.0                     # perfect
j.judge(0.0)
j.judge(0.1)
check("两次完美连段为 2", j.streak == 2, str(j.streak))
fm.dt = 500.0                   # off
j.judge(0.2)
check("无定拍时脱拍清零连段", j.streak == 0, str(j.streak))

j2 = Judgement(FakeMusic())
j2.music.dt = 0.0
j2.judge(0.0)
j2.judge(0.1)
j2.keep_off_streak = True
j2.music.dt = 500.0
j2.judge(0.2)
check("带定拍时脱拍保留连段", j2.streak == 2, str(j2.streak))
check("脱拍仍计入 off 计数（档位判定没被改）", j2.counts["off"] == 1, str(j2.counts))
check("合拍率统计不受定拍影响",
      abs(j2.stats()["perfect_rate"] - 2 / 3) < 1e-9, str(j2.stats()["perfect_rate"]))

# ---------------------------------------------------------------- 9. 掉落与保底
print("\n【9. 掉落：权重 + 第 6 箱保底出绝】")
rng = random.Random(20261130)
counts = {"su": 0, "cai": 0, "jue": 0}
N = 6000
for _ in range(N):
    _, rarity, _ = ITEMS.roll_drop(rng, 0)
    counts[rarity] += 1
ratio = {k: v / N for k, v in counts.items()}
check("素品约 60%（±4%）", abs(ratio["su"] - 0.60) < 0.04, str(ratio))
check("彩品约 32%（±4%）", abs(ratio["cai"] - 0.32) < 0.04, str(ratio))
check("绝品约 8%（±3%）", abs(ratio["jue"] - 0.08) < 0.03, str(ratio))

pity_ok = True
for _ in range(200):
    r = random.Random()
    counter = 0
    got = []
    for _ in range(6):
        _, rarity, counter = ITEMS.roll_drop(r, counter)
        got.append(rarity)
    if "jue" not in got:
        pity_ok = False
        break
check("连开 6 箱必出 1 件绝品", pity_ok)

_, rarity, counter = ITEMS.roll_drop(random.Random(0), 5)
check("已连开 5 箱时第 6 箱强制出绝", rarity == "jue", rarity)
_, rarity2, counter2 = ITEMS.roll_drop(random.Random(1), 0)
check("出绝后保底计数清零", counter2 == 0 if rarity2 == "jue" else counter2 == 1,
      f"{rarity2}/{counter2}")
non_jue_counter = None
for i in range(400):
    _, _rar, _cnt = ITEMS.roll_drop(random.Random(i), 0)
    if _rar != "jue":
        non_jue_counter = _cnt
        break
check("未出绝时保底计数 +1", non_jue_counter == 1, str(non_jue_counter))

inc = []
r = random.Random(11)
c = 0
for _ in range(60):
    _, rarity, c = ITEMS.roll_drop(r, c)
    inc.append(c)
check("保底计数单调递增到 5 后回 0", max(inc) <= 5 and 0 in inc, str(sorted(set(inc))))

# ---------------------------------------------------------------- 10. profile
print("\n【10. 档案：往返 / 迁移 / 损坏兜底】")
orig_profile_file = user_profile.PROFILE_FILE
user_profile.PROFILE_FILE = os.path.join(TMP, "profile.json")
try:
    check("缺失文件回默认档案",
          user_profile.load()["owned"] == [] and user_profile.load()["chest_since_mythic"] == 0)
    pr = user_profile.empty()
    user_profile.add_item(pr, "w_dao_su_01")
    user_profile.equip(pr, "weapon", "w_dao_su_01")
    check("写入成功", user_profile.save(pr) is True)
    back = user_profile.load()
    check("往返保住持有与搭配",
          back["owned"] == ["w_dao_su_01"] and back["equipped"]["weapon"] == "w_dao_su_01")
    check("重复入包不重复计数", user_profile.add_item(back, "w_dao_su_01") is False)
    check("updated_at 自动写入", bool(back.get("updated_at")))

    # v0 老档：没有 version，只有 chest_pity
    with open(user_profile.PROFILE_FILE, "w", encoding="utf-8") as f:
        json.dump({"currency": {"qupai": 3}, "owned": ["h_mian_su_01"],
                   "equipped": {"head": "h_mian_su_01"}, "chest_pity": 4}, f,
                  ensure_ascii=False)
    old = user_profile.load()
    check("v0 档迁移到 v1", old["version"] == 1, str(old["version"]))
    check("老 chest_pity 接成 chest_since_mythic", old["chest_since_mythic"] == 4,
          str(old["chest_since_mythic"]))
    check("迁移保住持有与搭配",
          old["owned"] == ["h_mian_su_01"] and old["equipped"]["head"] == "h_mian_su_01")

    with open(user_profile.PROFILE_FILE, "w", encoding="utf-8") as f:
        f.write("{broken json")
    bad = user_profile.load()
    check("损坏档案回默认且不抛错", bad["owned"] == [], str(bad))
    check("损坏档案被备份留档",
          any(".bad-" in n for n in os.listdir(TMP)), str(os.listdir(TMP)))

    with open(user_profile.PROFILE_FILE, "w", encoding="utf-8") as f:
        json.dump({"version": 99, "owned": ["x"]}, f)
    fut = user_profile.load()
    check("更高版本档案不静默改写", fut["owned"] == [], str(fut["owned"]))
finally:
    user_profile.PROFILE_FILE = orig_profile_file

# ---------------------------------------------------------------- 11. 记录榜分栏
print("\n【11. 记录榜：净装 / 携装分栏】")
orig_record_file = run_records.RECORD_FILE
run_records.RECORD_FILE = os.path.join(TMP, "play_records.json")
try:
    from datetime import datetime
    run_records.save([])
    t0 = datetime(2026, 11, 30, 12, 0, 0)
    t1 = datetime(2026, 11, 30, 12, 5, 0)
    run_records.append("M1-1", "测试关", t0, t0, 30.0, True,
                       loadout_hash="00000000", equipped=False)
    run_records.append("M1-1", "测试关", t1, t1, 20.0, True,
                       loadout_hash="4222c7a2", equipped=True)
    rows = run_records.load()
    check("两条记录都带上携装字段",
          [r.get("equipped") for r in rows] == [False, True], str([r.get("equipped") for r in rows]))
    solo = run_records.completed(rows, "M1-1", "solo")
    gear = run_records.completed(rows, "M1-1", "gear")
    check("净装榜只收空装备栏", len(solo) == 1 and solo[0]["duration_s"] == 30.0, str(solo))
    check("携装榜是全量（净装成绩也在里面）",
          len(gear) == 2 and gear[0]["duration_s"] == 20.0, str(gear))
    check("携装最快不是净装最快", run_records.best_for_level(rows, "M1-1", "solo")["duration_s"] == 30.0
          and run_records.best_for_level(rows, "M1-1", "gear")["duration_s"] == 20.0)
    geared_row = [r for r in rows if r.get("equipped")][0]
    check("携装记录在自己那一栏排第 1", run_records.rank_of(rows, geared_row) == 1,
          str(run_records.rank_of(rows, geared_row)))

    run_records.save([])
    t2 = datetime(2026, 11, 30, 13, 0, 0)
    run_records.append("M1-1", "测试关", t2, t2, 25.0, True)
    legacy = run_records.load()[0]
    check("缺字段的老记录按净装处理", run_records.is_geared(legacy) is False)
    check("老记录仍能排进净装榜",
          len(run_records.completed([legacy], "M1-1", "solo")) == 1)
finally:
    run_records.RECORD_FILE = orig_record_file

# ---------------------------------------------------------------- 12. 行装哈希
print("\n【12. 搭配哈希与净装判定】")
check("净装哈希是 8 个 0", Loadout(ITEMS).hash() == "00000000", Loadout(ITEMS).hash())
check("净装 is_empty 为真", Loadout(ITEMS).is_empty() is True)
full = Loadout(ITEMS, {"weapon": "w_dao_jue_01", "head": "h_mian_jue_01",
                       "waist": "wa_yao_jue_01", "drumstick": "d_chui_jue_01"})
check("满装 is_full 为真", full.is_full() is True)
check("换装后哈希改变",
      Loadout(ITEMS, {"weapon": "w_dao_su_01"}).hash() != full.hash())
check("同一套装备哈希稳定",
      Loadout(ITEMS, dict(full.equipped)).hash() == full.hash())
check("卸下后回到净装", (lambda lv: (lv.equip(None, "weapon"), lv.equip(None, "head"),
                                     lv.equip(None, "waist"), lv.equip(None, "drumstick"),
                                     lv.hash())[-1])(Loadout(ITEMS, dict(full.equipped))) == "00000000")
check("未知装备 id 不会写进搭配", Loadout(ITEMS, {"weapon": "not_real"}).is_empty() is True)

# ---------------------------------------------------------------- 13. 行装页渲染
print("\n【13. 行装页与拾取卡片渲染无异常】")
from drumbeat.app import Game  # noqa: E402

# 这一段会真的换装并落盘，所以档案指向临时目录，不能碰仓库根目录的 profile.json
saved_profile_file = user_profile.PROFILE_FILE
user_profile.PROFILE_FILE = os.path.join(TMP, "game_profile.json")
g = Game()
g.profile = user_profile.empty()
g.state = "menu"
g.show_loadout_menu = True
g.profile["owned"] = ["w_dao_su_01", "w_dao_cai_01", "w_dao_jue_01",
                      "h_mian_jue_01", "wa_yao_cai_01", "d_chui_jue_01"]
ok = True
for slot_i in range(len(SLOTS)):
    g.loadout_slot = slot_i
    for sel in range(4):
        g.loadout_sel = sel
        try:
            g._render_loadout_menu(g.screen)
        except Exception as exc:      # noqa: BLE001
            ok = False
            print(f"      渲染异常 slot={slot_i} sel={sel}: {exc}")
            break
check("四部位 × 4 选中位全部渲染通过", ok)

# 图标字形必须走中文字体：Font(None, ...) 渲染汉字会出豆腐块，看截图才发现过。
from drumbeat.app import _icon_font  # noqa: E402
gx = _icon_font(30).render("刀", True, (255, 255, 255))
check("图标字体能渲染汉字（非空像素）", gx.get_width() > 4 and gx.get_height() > 4,
      f"{gx.get_size()}")
# 反复 new Game 会真开 PortAudio 流，几次后原生崩溃（SIGSEGV/SIGILL）。
# tools/*.py 统一设了 DRUMBEAT_NULL_AUDIO=1，这条守住它别被误删。
from drumbeat.audio import NullAudioEngine  # noqa: E402
check("测试内 Game 走静音引擎（不占真实音频设备）", isinstance(g.audio, NullAudioEngine),
      type(g.audio).__name__)
# 冒烟测试会跑到通关，若存档没被重定向，就会真往玩家档里发装备、往排行榜写假成绩。
check("存档被重定向出仓库（不污染玩家档）",
      not os.path.abspath(user_profile.PROFILE_FILE).startswith(os.path.abspath(ROOT) + os.sep),
      user_profile.PROFILE_FILE)

g.loadout_slot = 0
g.loadout_sel = 0
check("候选列表首项固定是卸下", g._loadout_candidates()[0] is None)
check("候选列表含已拥有的三把兵器", len(g._loadout_candidates()) == 4,
      str(len(g._loadout_candidates())))
g._set_equipped("weapon", "w_dao_jue_01")
check("换装后 loadout 生效", g.loadout.item_of("weapon").id == "w_dao_jue_01")
g._set_equipped("weapon", None)
check("卸下后该部位为空", g.loadout.item_of("weapon") is None)

card = ITEMS.get("w_dao_jue_01")
g._push_pickup(card)
try:
    g._render_pickup_cards(g.screen)
    card_ok = True
except Exception as exc:      # noqa: BLE001
    card_ok = False
    print(f"      拾取卡片渲染异常：{exc}")
check("拾取卡片渲染无异常", card_ok)
g._update_pickup_cards(0.5)
check("卡片计时递减", abs(g.pickup_cards[0]["t"] - 0.9) < 1e-6, str(g.pickup_cards[0]["t"]))
g._update_pickup_cards(1.0)
check("卡片到期自动移除", g.pickup_cards == [], str(g.pickup_cards))

# ---------------------------------------------------------------- 14. 记录榜渲染
print("\n【14. 记录榜净装 / 携装两栏渲染无异常】")
g.state = "menu"
g.show_records_menu = True
g.record_rows = [
    {"level_id": "M1-1", "cleared": True, "duration_s": 30.0, "date": "2026-11-30",
     "start_time": "12:00:00", "end_time": "12:00:30", "start_iso": "a", "end_iso": "b",
     "equipped": False},
    {"level_id": "M1-1", "cleared": True, "duration_s": 25.0, "date": "2026-11-30",
     "start_time": "12:05:00", "end_time": "12:05:25", "start_iso": "c", "end_iso": "d",
     "equipped": True},
]
ok = True
for tab in ("solo", "gear"):
    g.records_tab = tab
    try:
        g._render_records_menu(g.screen)
    except Exception as exc:      # noqa: BLE001
        ok = False
        print(f"      记录榜渲染异常 tab={tab}: {exc}")
check("净装 / 携装两栏渲染均通过", ok)
g.records_tab = "solo"
check("净装栏只显示 1 条", len(g._records_in_tab()) == 1, str(len(g._records_in_tab())))
g.records_tab = "gear"
check("携装栏显示 2 条", len(g._records_in_tab()) == 2)
user_profile.PROFILE_FILE = saved_profile_file

pygame.quit()
print(f"\nRESULT: {PASS} PASS / {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
