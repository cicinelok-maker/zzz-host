"""刷本按缺口：根据当前状态算「今天该刷哪个本、刷几次」。

## 为什么需要（用户 2026-11-25）

「刷本按缺口你也继续」

现在的 `zzz_disc_daily` 固定刷 `both_dungeons()[0]`，
不考虑当前最缺什么。

## 缺口模型

对驱动盘来说，缺口的三个来源：

1. **主词条错** —— 某些位号的主词条对这个角色无效，必须换
   → 需要「该套装 + 该位号 + 正确主词条」的盘
2. **空位** —— 4 件套可能没激活
   → 需要该套装任意主词条对的盘
3. **弱位号** —— 已装但有效值低（< 2.0）
   → 需要更好的盘替换，或升级现有盘

对材料来说：
4. **技能材料缺** —— 实战模拟室
5. **核心技高维数据缺** —— 专业挑战室

## 副本 → 套装映射

`zzz_farm_plan.DUNGEON` 里已有：
```
机师与叛甲   → 呼啸沙龙、拂晓行纪
高塔与巨炮   → 啄木鸟电音、...
迅脊与裂爪   → 谶羽之誓、荆棘玫瑰
...
```

**注意每个本掉两个套装，所以期望只有一半。**

## 输出

```python
plan(agent, status, battery) -> {
    "farms": [{"dungeon","set","times","cost","why"}],
    "materials": [{"kind","times","cost","why"}],
    "left": 剩余电量,
}
```
"""
from __future__ import annotations

import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
META = BASE / "tools" / "disc_meta.json"

from core.game_cfg import (  # noqa: E402
    COST_PATROL, COST_CHALLENGE, COST_SIM, MAX_CARDS,
)
from core.disc_main import verdict as main_verdict  # noqa: E402
from core.game_cfg import element_of  # noqa: E402


def load_sets() -> dict:
    """套装 → 副本。

    用 zzz_farm_plan.PATROL_BY_SET（唯一权威来源），不是 DUNGEON
    （DUNGEON 是「材料 → 命令」，不是「套装 → 副本」）。

    一个副本固定掉两个套装，例如：
        机师与叛甲 → 拂晓行纪 + 呼啸沙龙
        高塔与巨炮 → 啄木鸟电音 + 灵魂摇滚/雷暴重金属/极地重金属
    所以单刷一个本，目标套装的期望只有一半。
    """
    import sys
    sys.path.insert(0, str(BASE / "tools"))
    from zzz_farm_plan import PATROL_BY_SET
    return PATROL_BY_SET


def sets_of_dungeon() -> dict:
    """副本 → 它掉的套装列表（反查，用来算掉率）。"""
    out = {}
    for st, dg in load_sets().items():
        out.setdefault(dg, []).append(st)
    return out


def analyze(agent: str, slots: list[dict]) -> list[dict]:
    """从当前 6 个位号状态里找缺口。

    slots: [{"slot","set","level","main","eff","main_verdict"}]
    返回按优先级排的缺口列表。
    """
    meta = json.loads(META.read_text(encoding="utf-8"))
    cfg = (meta.get("角色") or {}).get(agent) or {}
    want = cfg.get("主词条") or {}
    elem = element_of(agent)
    main_set = cfg.get("四件套") or ""
    alt_sets = cfg.get("两件套候选") or cfg.get("二件套候选") or []

    gaps = []
    for s in slots:
        slot = s.get("slot") or 0
        if not slot:
            continue
        main = s.get("main") or ""
        v = s.get("main_verdict") or main_verdict(main, slot, want, elem)[0]
        eff = s.get("eff") or 0.0
        cur_set = s.get("set") or ""

        if v == "bad":
            gaps.append({
                "slot": slot, "kind": "主词条错", "priority": 1,
                "set": main_set, "why": f"{slot}号位主：{main} 无效，要换",
            })
        elif not cur_set:
            gaps.append({
                "slot": slot, "kind": "空位", "priority": 2,
                "set": main_set, "why": f"{slot}号位空着，4件套可能没激活",
            })
        elif eff < 2.0:
            gaps.append({
                "slot": slot, "kind": "弱位号", "priority": 3,
                "set": cur_set, "why": f"{slot}号位有效 {eff}，偏低",
            })
    gaps.sort(key=lambda g: g["priority"])
    return gaps[:4]


def detect_needs(agent: str) -> dict:
    """判断**这个角色缺什么材料**。返回四态字段 + `_source`。

    ## 两个数据源，优先真实

    · **优先**：`core.material_detail`（游戏「养成材料明细」的缓存）——
      `所需 / 已有 / 仍需` 三列，带材料名，**准确**
    · **兜底**：读 `state/` 里那几个文件推断 —— 粗略，且经常过期

    ## 三态（2026-12-01 踩了两次才搞对）

    每个字段可能是：

    · `True`  —— 确定缺
    · `False` —— **确定够**（明细里有这一节，且仍需 == 0）
    · `None`  —— **不知道**（明细里没这一节，兜底也读不到）

    **`None` 不等于 `False`。** 这是本仓反复出现的同一类错误：

    · 第一版 `segment_needs`：`any(...)` 对空集合返回 False
      -> 「音擎不在明细里」被当成「音擎够了」
    · 第二版 `detect_needs`：`bool(seg["core"])`，`bool(None)` 是 False
      -> **三态改造之后又犯一次**

    所以这里**逐字段判断**：只有拿到 `True/False` 才采信，
    `None` 就去兜底源补，兜底也读不到就**保持 `None`**。
    """
    need = {"skill": None, "core": None, "level": None,
            "_wengine": None, "detail": [], "_source": ""}

    # ---- ⓪ 最优先：**训练页缓存**（2026-12-01，用户指出的数据源）----
    #
    # 训练页（`F2` -> 训练）直接给 `有 / 需要`，而且**有音擎那一项**
    # —— 材料明细则没有。
    #
    # 成本对比：训练页约 8 秒，材料明细约 40 秒（要滚）。
    #
    # **只采信它读到的系统**；读不到的不在字典里，继续往下兜底 ——
    # 「不知道」和「不缺」必须分开。
    try:
        from core import training_tab as _tt
        _tc = _tt.cached_needs(agent)
        if _tc:
            _got = []
            for _k, _field in (("level", "level"), ("skill", "skill"),
                               ("core", "core")):
                if _k in _tc:
                    need[_field] = bool(_tc[_k])
                    _got.append(_k)
            if "wengine" in _tc:
                need["_wengine"] = bool(_tc["wengine"])
                _got.append("wengine")
            _age = _tt.age_hours(agent)
            _ago = f"{_age:.1f} 小时前" if _age is not None else "时间未知"
            for _k in _got:
                if need.get(_k) is True or (_k == "wengine"
                                            and need.get("_wengine") is True):
                    need["detail"].append(f"{_k}：训练页说还缺（{_ago}）")
            need["_source"] = "训练页"          # 后面的数据源用 `+` 追加
            # 四项都拿到了就不用再读明细
            if len(_got) >= 3:
                return need
    except Exception:
        pass

    # ---- ① 优先：真实明细 ----
    _unknown = ["level", "skill", "core", "wengine"]
    try:
        from core import material_detail as _md
        seg = _md.segment_needs(agent)
        if seg.get("known"):
            for _k in ("level", "skill", "core"):
                _v = seg.get(_k)
                if _v is not None:
                    need[_k] = bool(_v)
                    _unknown.remove(_k)
            _w = seg.get("wengine")
            if _w is not None:
                need["_wengine"] = bool(_w)
                _unknown.remove("wengine")
            # **报「还要刷几次」，不报「多少份」**（2026-12-01，用户指出）。
            #
            # 用户：「234 份材料有点太夸张了……看看材料之间相互转换的比例
            #       再根据这些来刷本」
            #
            # 技能芯片分三档（基础/进阶/特化，3:1 转换），
            # **各档的 `仍需` 直接相加没有意义** —— 174 份听起来要刷六次，
            # 实际按转化折算是 **4 次**（110 特化 + 42/3 + 22/9 ≈ 126，每次 40）。
            #
            # 数字要能直接对应「花多少电」，不然它只是噪音。
            _runs = _md.runs_by_section(agent)
            _sn = _md.still_need(agent)
            for k, v in _sn.items():
                if v <= 0:
                    continue
                if k in _runs:
                    need["detail"].append(
                        f"{k}：还差 {v} 份，**还要刷 {_runs[k]} 次**")
                else:
                    need["detail"].append(f"{k}：还差 {v} 份")
            _prev_src = need.get("_source") or ""
            need["_source"] = (_prev_src + " + 养成材料明细"
                               if _prev_src else "养成材料明细")
            if not _unknown:
                return need
            need["detail"].append(
                "明细里没有这几项：" + " / ".join(_unknown) +
                " —— **不等于够**，下面用 state 兜底")
    except Exception as _e:
        need["detail"].append(f"（材料明细读不了：{_e}）")

    # ---- ② 兜底：读 state 推断（只补 `_unknown`，不覆盖已确定的）----
    S = BASE / "state"
    _src = need["_source"] or "state 推断"

    if "skill" in _unknown:
        try:
            f = S / "skill_status.json"
            if f.exists():
                import json as _j
                d = _j.loads(f.read_text(encoding="utf-8"))
                sk = d.get("skills") or d
                if isinstance(sk, dict):
                    for k, v in sk.items():
                        if k.startswith("_"):
                            continue
                        n = re.sub(r"\D", "", str(v))
                        if n and int(n[:2]) < 12:
                            need["skill"] = True
                            need["detail"].append(f"技能 {k} 未满 12（state）")
                            break
        except Exception:
            pass

    if "core" in _unknown:
        try:
            import json as _j
            for cand in (S / f"core_status_{agent}.json", S / "core_status.json"):
                if not cand.exists():
                    continue
                d = _j.loads(cand.read_text(encoding="utf-8"))
                lack = 0
                for k, v in d.items():
                    if k.startswith("_") or not isinstance(v, dict):
                        continue
                    for pair in (v.get("costs") or []):
                        try:
                            h, nn = int(pair[0]), int(pair[1])
                        except Exception:
                            continue
                        if h < nn:
                            lack += nn - h
                if lack:
                    need["core"] = True
                    need["detail"].append(f"核心技还缺 {lack} 份（state）")
                break
        except Exception:
            pass

    if "level" in _unknown:
        try:
            import json as _j
            f = S / f"status_{agent}.json"
            if f.exists():
                d = _j.loads(f.read_text(encoding="utf-8"))
                lv = d.get("char_level") or d.get("level")
                if lv:
                    n = re.sub(r"\D", "", str(lv))
                    if n and int(n[:2]) < 60:
                        need["level"] = True
                        need["detail"].append(f"角色等级 {lv}（state）")
        except Exception:
            pass

    _prev = need.get("_source") or ""
    need["_source"] = _prev or _src
    return need


def plan(agent: str, slots: list[dict], battery: int,
         need_skill: bool = False, need_core: bool = False,
         need_level: bool = False, need_wengine: bool = False) -> dict:
    """生成今天的刷本/材料计划。"""
    dungeons = load_sets()
    gaps = analyze(agent, slots)
    left = battery
    farms, mats = [], []

    # （驱动盘的分配挪到函数末尾了 —— 见下面「盘用剩下的」）

    # ---- 按用户定的**养成优先级**分配电量（2026-12-01 定案）
    #
    # 用户原话：
    #
    #   「得先把基础打好再去慢慢搞盘，电量优先按我说的那个顺序分配」
    #   顺序：**等级 -> 武器 -> 技能 -> 核心技 -> 驱动盘**
    #
    # ## 电量只用于刷本
    #
    # 等级/武器/技能/核心技本身不花电量，它们缺的是**材料**。
    # 所以「按顺序分配电量」= **按这个顺序决定刷什么本**，盘排最后。
    #
    # ## 五个系统对应的副本（`zzz_agent_plan.py --list` 真机读出来的）
    #
    #   【实战模拟室】
    #       代理人晋升   <- 等级材料（认证章 / 调查员记录）
    #       音擎改装     <- 武器材料（蓄电池）
    #       代理人技能   <- 技能材料（特化芯片）
    #   【专业挑战室】   <- 核心技材料
    #   【区域巡防】     <- 驱动盘
    #
    # **这五个名字是游戏里的原文，不是我编的。**
    #
    # ## 参数
    #
    # `need_*` 为真才排那一段。调用方用 `detect_needs()` 读 state 判断，
    # 不靠用户手动加开关。

    # ## 优先级的正确语义（2026-12-01，实测抓到的错）
    #
    # 第一版是「按顺序能塞就塞」—— 于是 240 电、四样全缺时排出：
    #
    #     等级 100 -> 武器 100 -> （技能要 100 但只剩 40，跳过）
    #              -> 核心技 40        <- **越过了技能**
    #
    # 而用户要的顺序是 等级 -> 武器 -> **技能** -> 核心技。
    # **「能塞就塞」不是优先级，那是填充。**
    #
    # 现在：**某一段排不上就停**，不给更低的段让路。
    # 剩的电量留着，计划里会写「这段还差多少，下一轮优先」。
    _starved = []

    def _take(kind: str, cost: int, why: str) -> bool:
        """按优先级排一段。排不上返回 False（调用方据此停）。"""
        nonlocal left
        if left < cost:
            _starved.append({"kind": kind, "need": cost - left, "why": why})
            return False
        mats.append({"kind": kind, "times": 1, "cost": cost, "why": why})
        left -= cost
        return True

    _sim = COST_SIM * MAX_CARDS

    _ok = True
    # ① 等级（用户排第一：「先把基础打好」的地基）
    if _ok and need_level:
        _ok = _take("实战模拟室·代理人晋升", _sim, "等级材料不足")
    # ② 武器 / 音擎
    if _ok and need_wengine:
        _ok = _take("实战模拟室·音擎改装", _sim, "音擎材料不足")
    # ③ 技能
    if _ok and need_skill:
        _ok = _take("实战模拟室·代理人技能", _sim, "技能材料不足")
    # ④ 核心技
    if _ok and need_core:
        _take("专业挑战室·空域戒戍者", COST_CHALLENGE, "核心技材料不足")

    # ⑤ **驱动盘 —— 只有在「基础都打好了」才刷**（2026-12-01，用户明确）
    #
    # 用户原话：
    #
    #   「还有驱动盘如果前面那些基础没打好就先别刷」
    #
    # 所以不是「盘用剩下的电量」—— 是**一块都不刷**。
    #
    # 「基础打好了」的定义：等级 / 音擎 / 技能 / 核心技 **四项都不缺**。
    # 只要还有任何一项缺，这一轮就**不碰驱动盘**。
    #
    # ## 为什么要这么硬
    #
    # 真跑那一轮：计划排出「盘 60 + 技能 100 + 核心技 40」，
    # 而基础的缺口是 **99 + 342**，一天根本填不完。
    # 这时候还去刷盘，**等于把本来能补基础的电量花在随机词条上**。
    _basics_ok = not (need_level or need_wengine or need_skill or need_core)
    if not _basics_ok:
        _starved.append({
            "kind": "驱动盘（本轮不刷）",
            "need": 0,
            "why": "基础还没打好 —— 等级/音擎/技能/核心技还有缺口",
        })
    for g in (gaps if _basics_ok else []):
        if left < COST_PATROL:
            break
        set_name = g["set"]
        dungeon = dungeons.get(set_name)
        if not dungeon:
            continue
        others = [x for x in sets_of_dungeon().get(dungeon, []) if x != set_name]
        hit = 1.0 / (1 + len(others)) if others else 1.0
        farms.append({
            "dungeon": dungeon, "set": set_name, "times": 1,
            "cost": COST_PATROL, "why": g["why"],
            "hit_rate": hit, "also": others,
        })
        left -= COST_PATROL

    # 同一副本的多条合并（5 号和 6 号位都要拂晓 → 一次刷 2 次同一个本）
    merged = {}
    for f in farms:
        k = f["dungeon"]
        if k in merged:
            merged[k]["times"] += 1
            merged[k]["cost"] += f["cost"]
            if f["why"] not in merged[k]["why"]:
                merged[k]["why"] += "；" + f["why"]
        else:
            merged[k] = dict(f)
    farms = list(merged.values())

    return {"farms": farms, "materials": mats, "left": left,
            "gaps": gaps, "starved": _starved}


def report(p: dict) -> str:
    lines = []
    if p["farms"]:
        lines.append("  驱动盘：")
        for f in p["farms"]:
            hr = f.get("hit_rate")
            hs = f"（掉率约 {hr:.0%}）" if hr else ""
            lines.append(f"    {f['dungeon']} × {f['times']}"
                         f"（{f['cost']} 电）　{f['set']}{hs}　{f['why']}")
    if p["materials"]:
        lines.append("  材料：")
        for m in p["materials"]:
            lines.append(f"    {m['kind']} × {m['times']}"
                         f"（{m['cost']} 电）　{m['why']}")
    if not p["farms"] and not p["materials"]:
        lines.append("  没有需要刷的（缺口已清或电量不足）")
    lines.append(f"  剩余电量 {p['left']}")
    return "\n".join(lines)
