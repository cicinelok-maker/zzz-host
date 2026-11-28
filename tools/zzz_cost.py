"""成本估算（重写版）：按实际等级/技能状态算，不套固定值。

## 数据来源优先级

    1. state/status_<角色>.json   （zzz_status 跑过才有，最准）
    2. state/agent_elements.json  （只有等级和属性）
    3. 都读不到 → 标记未知，不瞎猜

## 校准说明

下面的成本表按游戏常见需求粗估，**未逐项校准**，只用于排序和规划量级。
单位：材料个数；电量按副本单次消耗 × 次数算。
"""
from __future__ import annotations

import argparse
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent

# 从 N 级练到 60 需要的经验（累计，单位千）
LEVEL_EXP_K = {1: 1800, 10: 1500, 20: 1100, 30: 750, 40: 450, 50: 200, 60: 0}
# 职级晋升认证章（每次，累计）—— **单一来源**（E2）
#
# 原来这里和 `zzz_farm_plan.py` 各写一份。注意这里多一个 `60: 0`，
# 那是「到 60 级不需要再晋升」的显式零，下面补上。
from core.cost_data import ASCEND_CERT as _ASCEND_BASE  # noqa: E402

ASCEND_CERT = {**_ASCEND_BASE, 60: 0}
# 单个技能从 N 到 12 需要的芯片（累计，含各阶）
SKILL_CHIP = {1: 125, 2: 118, 3: 110, 4: 98, 5: 86, 6: 72,
              7: 58, 8: 44, 9: 30, 10: 18, 11: 8, 12: 0}
# 核心技每圈需要
CORE_DATA = {"D": 9, "E": 15, "F": 30}
CORE_RELIC = {"D": 2, "E": 3, "F": 4}
# 音擎从 N 到 60 需要的蓄电池（单把，累计）
WENGINE_BATT = {1: 380, 10: 340, 20: 280, 30: 210, 40: 140, 50: 60, 60: 0}

# 副本：单次电量 / 单次产出
RUNS = {
    "认证章":  {"电量": 30, "产出": 3},   # 实战模拟室·基础材料
    "芯片":    {"电量": 30, "产出": 8},   # 实战模拟室·代理人技能
    "高维数据": {"电量": 40, "产出": 5},   # 专业挑战室
    "刻命残蜕": {"电量": 0, "产出": 2},   # 恶名狩猎（每周3次免费）
    "蓄电池":  {"电量": 60, "产出": 12},  # 区域巡防
}


def read_levels() -> dict[str, int]:
    """角色等级。**按文件头声明的优先级来读**（BUG-145）。

    ## 原来只读了第 2 级

    文件头写着：
        1. state/status_<角色>.json   （最准）
        2. state/agent_elements.json  （只有等级和属性）
        3. 都读不到 → 标记未知，不瞎猜

    但实现**只读第 2 个**，从来不碰 `status_*.json` 里的 `char_level`。
    于是「刚跑过 zzz_status、数据最新」这种情况用不上，
    而 `agent_elements.json` 在我修 BUG-128 之前根本没人写 ——
    读者拿的是一份可能几个月前的缓存。
    """
    out: dict[str, int] = {}

    # ① status_*.json 的 char_level（最准，刚盘点过就是最新的）
    for f in sorted((BASE / "state").glob("status_*.json")):
        if f.name.startswith("core_status_"):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue                    # 坏文件跳过，别让整个成本表崩
        agent = d.get("agent") or f.stem.replace("status_", "", 1)
        digits = re.sub(r"\D", "", str(d.get("char_level") or ""))
        if digits:
            out[agent] = int(digits)

    # ② agent_elements.json 只补那些没跑过 status 的
    p = BASE / "state" / "agent_elements.json"
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            d = {}
        for k, v in d.items():
            if k in out:
                continue                # ① 有就别覆盖
            digits = re.sub(r"\D", "", str((v or {}).get("等级", "")))
            # ③ 读不到就是未知（-1），不当 1 级 —— 那是**最贵**的估算
            out[k] = int(digits) if digits else -1
    return out


def read_status(agent: str) -> dict:
    p = BASE / "state" / f"status_{agent}.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def skill_levels(agent: str) -> dict[str, int]:
    st = read_status(agent)
    skills = st.get("skills") or st.get("技能等级") or {}
    out = {}
    for name, v in (skills.items() if isinstance(skills, dict) else []):
        digits = re.sub(r"\D", "", str(v))
        out[name] = int(digits[:2]) if len(digits) >= 2 else 0
    return out


def estimate(agent: str, lv: int) -> dict:
    # 等级
    if lv < 0:
        # 等级未知 —— 按「已满级」算（成本 0）并标注，不要按 1 级（成本最大）
        return {"lv": -1, "exp": 0, "cert": 0, "chip": 0, "data": 0,
                "relic": 0, "batt": 0, "unknown": True}
    exp_k = sum(v for k, v in LEVEL_EXP_K.items() if lv <= k < 60)
    cert = sum(v for k, v in ASCEND_CERT.items() if k > lv)

    # 技能：读不到就按 1 级算，并标记
    sk = skill_levels(agent)
    known = bool(sk)
    if known:
        # **SKILL_CHIP 是「从 N 到 12 的累计值」，不是每级增量。**
        #
        # 原来写 `sum(SKILL_CHIP[i] for i in range(cur, 12))` ——
        # 把累计值当增量相加了。cur=1 时求和 = 767 个芯片，
        # 而正确值是 125 个 —— **正好 6.1 倍**（RT 实测总量虚高 6.2 倍）。
        chip = sum(SKILL_CHIP.get(cur, 0)
                   for cur in sk.values())
    else:
        chip = SKILL_CHIP[1] * 5

    # 核心技：假设 D/E/F 都还没满
    data = sum(CORE_DATA.values())
    relic = sum(CORE_RELIC.values())

    # 音擎：读不到按 1 级算
    batt = WENGINE_BATT[1]

    # **哪几项是常量假设、不是量出来的**（2026-11-28）。
    #
    # 实测 `--all` 十三个角色：`高维 54` / `残蜕 9` / `蓄电池 380`
    # **每一行都一样** —— 因为它们和等级/进度无关：
    #
    #   · `data` / `relic`  L142 写着「假设 D/E/F 都还没满」
    #   · `batt`            L147 `WENGINE_BATT[1]` —— **音擎等级从来没被读过**
    #
    # `state/core_status_<agent>.json` 里确实有 D/E/F，但它的 `unlocked`
    # 含义是「已解锁」不是「已满级」，**推不出剩余成本** —— 所以不拿它瞎猜。
    #
    # 这里把这几个键标出来，让输出能加 `~`：
    # **看起来一样准的数字，不该长得一样。**
    return {"lv": lv, "exp_k": exp_k, "cert": cert, "chip": chip,
            "data": data, "relic": relic, "batt": batt,
            "skills_known": known,
            "assumed": ("data", "relic", "batt")}


def to_battery(e: dict) -> dict:
    out = {}
    for key, mat in (("cert", "认证章"), ("chip", "芯片"),
                     ("data", "高维数据"), ("relic", "刻命残蜕"),
                     ("batt", "蓄电池")):
        n = e[key]
        cfg = RUNS[mat]
        if cfg["产出"] <= 0:
            out[mat] = 0
            continue
        runs = -(-n // cfg["产出"])
        out[mat] = runs * cfg["电量"]
    return out


def main() -> int:
    ap = _Parser()
    ap.add_argument("agent", nargs="?")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()


    # **角色名要先校验**（BUG-209）。
    #
    # 原来直接把输入当 `disc_meta` 的 key：查不到就落兜底（等级 1），
    # **输出一张看起来完全正常的表**，而且 exit 0。
    # 实测 `zzz_cost.py 不存在的角色XYZ` -> 「等级 1 / 电量 5480」。
    #
    # 同一套工具里 `zzz_who` 是对的（未知角色 exit 3）——
    # 这条把另外几个对齐。
    try:
        from core.agent_cfg import resolve_agent as _ra
        _n = _ra(args.agent, allow_unknown=False)
        if _n != args.agent:
            print(f"（「{args.agent}」→「{_n}」）")
            args.agent = _n
    except Exception as _e:
        print(f"✘ {_e}")
        return 3

    levels = read_levels()
    names = [args.agent] if args.agent else (sorted(levels) if args.all else [])
    if not names:
        print("要指定角色或 --all")
        return 2

    # **按显示宽度对齐**（BUG-155）。
    #
    # `{'角色':<8}` 是按**字符数**补 —— 而中文两列宽。于是表头那行
    # 自己就先不对齐了（`角色` 2 字符补到 8 = 16 列，`认证章` 3 字符补到 6 = 12 列），
    # 下面的数字列跟着整体右移。用 `core.table.pad` 按实际列宽算。
    # **用 core.table.render 一次算好列宽**（BUG-155）。
    #
    # 手写 `{:<8}` 是按字符数补，而中文两列宽 —— 表头和数据各补各的，
    # 一对不齐就整列错位。`render` 的列宽从**表头 + 所有数据行**一起算，
    # 名字再长也不会错位。
    from core.table import render as _render
    rows = []
    _rows = []
    for n in names:
        e = estimate(n, levels.get(n, 1))
        b = to_battery(e)
        total = sum(b.values())
        rows.append((n, e, b, total))
        flag = "有" if e["skills_known"] else "缺"
        # 带 `~` 的三列是**常量假设**，不是量出来的（`assumed` 标记）
        def _a(k):
            return f"~{e[k]}"
        _rows.append([n, e["lv"], e["cert"], e["chip"],
                      _a("data"), _a("relic"), _a("batt"), total, flag])
    _tbl = _render(
        ["角色", "等级", "认证章", "芯片", "高维", "残蜕", "蓄电池",
         "电量", "技能数据"],
        _rows,
        aligns=["<", ">", ">", ">", ">", ">", ">", ">", "<"],
    )
    for _line in _tbl:
        print(_line)

    if len(rows) > 1:
        print("-" * 76)
        tot = sum(r[3] for r in rows)
        # **轮数要向上取整**（E1）。
        #
        # 原来是 `f"{tot / 240:.0f}"` —— 而 `:.0f` 是**银行家舍入**（.5 取偶）：
        #
        #     120 电 -> 120/240 = 0.5 -> 显示「0 轮」   ← 用户以为电量用不出去
        #     600 电 -> 600/240 = 2.5 -> 显示「2 轮」   ← 少估一轮，实际跑不完
        #
        # 120 电得跑 1 轮才能用掉；600 电要 3 轮。
        _rounds = (tot + 239) // 240 if tot > 0 else 0
        print(f"合计电量 {tot}\u3000= {_rounds} 轮满电量"
              f"（每轮 240 电，6 分钟回 1 电）")
        # 小时数也按取整后的轮数算，两行才不会互相矛盾
        print(f"约 {_rounds * 24} 小时（{_rounds} 轮 × 24 小时满电回复）")
    print("\n注：成本表按常见需求粗估，未逐项校准，只用于排序和量级判断。")
    print("    **带 `~` 的三列是常量假设，不是量出来的**：")
    print("      ~高维 / ~残蜕  假设核心技 D/E/F 都还没满")
    print("      ~蓄电池        音擎等级没有数据源，一律按 1 级算")
    print("    这三列对所有角色**都一样**，所以它们不参与角色之间的比较。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
