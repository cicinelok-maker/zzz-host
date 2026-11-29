"""驱动盘决策器：按 4+2 套装组合选最优盘。

## 4+2 是什么意思

绝区零的套装效果：
    4 件套 = 给 4 个位号装同一套装 → 激活 4 件套效果
    2 件套 = 另外 2 个位号装另一套装 → 激活 2 件套效果

所以 6 个位号的正确构成是 **4 件主套装 + 2 件副套装**，不是 6 件同套装。

## 决策逻辑

    1. 主套装 = disc_meta 的「四件套」
       副套装 = 「二件套候选」里挑一个
    2. 每个位号的候选盘 = 主套装的盘 ∪ 副套装的盘（同位号）
    3. 求一个 4+2 的分配，使总有效词条最大：
       · 先假设 6 个位号都装主套装
       · 主套装数量 > 4 时，挑「换成副套装收益最大」的位号换掉，
         直到主套装恰好 4 个
    4. 和当前装备比，逐位号决定换不换

## 用法

    python tools/zzz_plan.py 佩洛伊斯              # 只出计划
    python tools/zzz_plan.py 佩洛伊斯 --apply      # 真换装
"""
from __future__ import annotations

import argparse
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）
import itertools
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))

from core import atomic as _aw
from core import Vision,Input,Ui,Journal# noqa: E402
from core.machine import Machine# noqa: E402
from pick_agent import select_agent# noqa: E402
# **不再 import R_DETAIL**（BUG-121，2026-11-29）。
# 原来这行带了它，但**全文件一次都没用过** —— 死 import。
#
# 而 R_DETAIL 在**6 个文件里有 3 种不同的值**：
#   core/anchors.py (1400,180,1910,960) / zzz_equip.py (500,120,900,980)
#   / core/machine.py / core/flows.py / zzz_status.py / zzz_wengine.py
# 这里拿到的是 zzz_equip 那版 —— 一旦有人顺手用它，就会用**别的界面的区域**去 OCR。
# **死 import 是这种 bug 的温床**：它现在无害，将来会害人。
from zzz_equip import open_custom,list_discs# noqa: E402

R_BOTTOM = (0, 900, 1920, 1080)


# **`rolls()` 和 `stat_of()` 已删除**（BUG-059）：
# 它们是 2026-11-24 统一到 `core.disc_cfg` 之前的旧实现，
# 之后**再没有任何调用**。留着只会让人以为「这里还有一套算法」，
# 而两套算法不一致正是这个项目反复出问题的地方。


def eff_of(detail_text: str, good, half) -> tuple[float, list[str]]:
    """算有效值。**统一走 core.disc_cfg**，保证和 zzz_status 完全一致。

    2026-11-24 统一：以前这里用自己的 stat_of/rolls：
      · 没做百分比归名（攻击力+2 9% 被当平A，减半算）
      · rolls() 没 +N 时返回 1，口径B 下重复计数
    结果同一块盘比 zzz_status 少 1~2 条。现在只保留这一条路径。
    """
    from core.disc_cfg import parse_full_screen, effective
    d = parse_full_screen(detail_text)
    eff, rows = effective(d["subs_raw"], good, half)
    detail = [f"{r['name']}+{r['rolls']}" for r in rows]
    return eff, detail


def set_name_of(detail: str, known: set[str]) -> str:
    for s in known:
        if s in detail:
            return s
    return ""


def main() -> int:
    ap = _Parser()
    ap.add_argument("agent")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--eff-loss-limit", type=float, default=1.5,
                    help="为了凑套装，最多接受掉多少有效值（默认 1.5）")
    ap.add_argument("--secondary", default="", help="指定副套装（否则用 disc_meta 的第一个候选）")
    ap.add_argument("--out", default=str(BASE / "state" / "plan.json"))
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

    # 统一走 core.agent_cfg：角色没专门配置时用职业模板回退
    from core.agent_cfg import cfg_of
    cfg = cfg_of(args.agent, warn=True)
    if not cfg:
        print(f"{args.agent} 不在 disc_meta.json")
        return 2
    main_set = cfg["四件套"]
    sec_cands = cfg.get("两件套候选") or cfg.get("二件套候选") or []
    sec_set = args.secondary or (sec_cands[0] if sec_cands else "")
    good = set(cfg["有效副词条"])
    half = set(cfg.get("次选副词条") or [])
    known_sets = {main_set} | set(sec_cands) | {args.secondary} - {""}

    print(f"目标：{args.agent}")
    print(f"  4件套：{main_set}")
    print(f"  2件套：{sec_set or '（未配置）'}"
          + (f"　候选：{sec_cands}" if len(sec_cands) > 1 else ""))
    print(f"  有效词条：{sorted(good)}")

    vs, inp = Vision(), Input()
    ui = Ui(vs, inp)
    log = Journal(f"决策_{args.agent}")
    # **不能当只读处理**：这个工具会 `inp.click(...)` 打开驱动盘详情，
    # 所以要过权限闸（UIPI 会静默丢点击）也要抢前台。
    # 审计 D7 把这里列成「只读路径」，实测有 3 处 `inp.click` —— 判错了。
    ui.start()
    m = Machine(ui, verbose=False)

    if not select_agent(ui, m, args.agent):
        print("选不中角色")
        return 3

    # 逐位号收集：当前装备 + 主/副套装候选
    slots = {}
    for slot in range(1, 7):
        if not open_custom(ui, m, slot):
            print(f"  {slot} 号位：进不去（可能空位）")
            slots[slot] = {"cur": None, "main": [], "sec": []}
            continue
        vs.frame(force=True)
        # 定制页详情在左中，用全屏更稳（和 zzz_disc_train 一致）
        cur_detail = vs.text((0, 0, 1920, 1080))
        cur_set = set_name_of(cur_detail, known_sets)
        cur_eff, _ = eff_of(cur_detail, good, half)

        # 当前这块盘的主词条也要校验 —— **主词条是硬门槛**。
        # 主词条对这个角色没用的盘，副词条再好也是 0 价（用户 2026-11-25 明确）。
        # 不归零的话：4号位「主防御力」的 eff 4.0 会被当真，
        # 于是「换成主暴击率但副词条差」的正确换装会被拒绝。
        from core.disc_main import verdict as _mv0
        from core import vocab as _vb0
        from core.game_cfg import element_of as _eo0
        _cur_main = ""
        if "主属性" in cur_detail:
            _seg0 = cur_detail.split("主属性", 1)[1].split("副属性", 1)[0]
            for _p0 in _seg0.split("|"):
                _q0 = _p0.strip()
                if any(_q0.startswith(k) for k in
                       list(_vb0.STATS) + list(_vb0.STATS_MAIN_EXTRA)):
                    _cur_main = _q0
                    break
        _cur_mvd, _ = _mv0(_cur_main, slot, (cfg.get("主词条") or {}),
                           _eo0(args.agent))

        cur = {"set": cur_set, "eff": cur_eff, "main": _cur_main,
               "main_verdict": _cur_mvd,
               "level": (re.search(r"等级(\d+)/15", cur_detail) or [None, "?"])[1]}

        mlist, slist = [], []
        for d in sorted(list_discs(ui), key=lambda x: -x["level"]):
            inp.click(d["cx"], d["cy"] - 42, wait=1.2)
            vs.frame(force=True)
            det = vs.text((0, 0, 1920, 1080))
            s = set_name_of(det, known_sets)
            if not s:
                continue
            e, detail = eff_of(det, good, half)
            # 主词条校验：主词条错的盘，副词条再好也不换上去
            # 2026-11-25 实测：没这道检查时把「主:暴击率」换成了「主:防御力」
            from core.disc_main import verdict as _mv
            from core import vocab
            from core.game_cfg import element_of as _eo
            _main_txt = ""
            if "主属性" in det:
                _seg = det.split("主属性", 1)[1].split("副属性", 1)[0]
                for _part in _seg.split("|"):
                    _q = _part.strip()
                    if any(_q.startswith(k) for k in
                           list(vocab.STATS) + list(vocab.STATS_MAIN_EXTRA)):
                        _main_txt = _q
                        break
            _mvd, _ = _mv(_main_txt, slot, (cfg.get("主词条") or {}),
                          _eo(args.agent))
            if _mvd == "bad":
                continue
            item = {"level": d["level"], "eff": e, "detail": detail,
                    "cx": d["cx"], "cy": d["cy"], "set": s,
                    "main": _main_txt, "main_verdict": _mvd}
            if s == main_set:
                mlist.append(item)
            elif s in sec_cands or (sec_set and s == sec_set):
                # **收所有副套候选的盘**（RT-13），不是只收 sec_set 那一个。
                # item 里带 `set`，后面按套装分组再选。
                slist.append(item)
        slots[slot] = {"cur": cur, "main": mlist, "sec": slist}

    # ---- 求最优 4+2 分配 ----
    best_main = {s: (max(v["main"], key=lambda x: x["eff"]) if v["main"] else None)
                 for s, v in slots.items()}

    # ---- 在所有副套候选里挑一个（RT-13）----
    #
    # 原来 `sec_set = sec_cands[0]`，只认第一个候选。实测：
    # 「主套全 18 点、第一副套候选 0 点、第二候选有 18 点」
    # -> 把 18 点的盘换成 0 点的。
    #
    # 现在按套装分组，每组算「最好的两件之和」，取最大的那组。
    # 只取两件是因为 4+2 里副套最多占 2 个位号。
    _by_set: dict[str, dict[int, dict]] = {}
    for s, v in slots.items():
        for it in (v["sec"] or []):
            _st = it.get("set") or ""
            if not _st:
                continue
            _by_set.setdefault(_st, {})
            cur_best = _by_set[_st].get(s)
            if cur_best is None or it["eff"] > cur_best["eff"]:
                _by_set[_st][s] = it

    if not args.secondary and len(_by_set) > 1:
        _scored = []
        for _st, _per_slot in _by_set.items():
            _top2 = sorted((it["eff"] for it in _per_slot.values()), reverse=True)[:2]
            _scored.append((sum(_top2), len(_top2), _st))
        _scored.sort(reverse=True)
        _best = _scored[0][2]
        if _best != sec_set:
            print(f"  副套候选里「{_best}」比「{sec_set}」更好"
                  f"（两件最好之和 {_scored[0][0]:.1f}）—— 改用它")
            sec_set = _best
            known_sets = {main_set} | set(sec_cands) | {args.secondary} - {""}

    # 用**选中那个套装**的盘
    best_sec = {s: ((_by_set.get(sec_set) or {}).get(s))
                for s in range(1, 7)}

    print("\n各位号候选：")
    for s in range(1, 7):
        bm, bs = best_main[s], best_sec[s]
        print(f"  {s} 号位　主套最好 "
              f"{bm['eff']:.1f}" if bm else f"  {s} 号位　主套 无", end="")
        print(f"　副套最好 {bs['eff']:.1f}" if bs else "　副套 无")

    # 初始：全部用主套装；主套不足 4 的位号，用副套装补
    assign = {}
    for s in range(1, 7):
        if best_main[s]:
            assign[s] = ("main", best_main[s])
        elif best_sec[s]:
            assign[s] = ("sec", best_sec[s])

    main_count = sum(1 for k, _ in assign.values() if k == "main")
    # 主套超过 4，挑「换副套收益最大」的换
    while main_count > 4:
        cands = [(s, best_sec[s]["eff"] - best_main[s]["eff"])
                 for s in assign
                 if assign[s][0] == "main" and best_sec[s]]
        if not cands:
            break
        s, gain = max(cands, key=lambda x: x[1])
        # 4+2 必须强制：主套只能 4 件，多出来的必须换副套
        # 即使副套词条更差也要换——因为 2 件套效果的价值补偿得回来
        assign[s] = ("sec", best_sec[s])
        main_count -= 1

    # 主套不足 4，看能不能从副套换回主套
    while main_count < 4:
        cands = [(s, best_main[s]["eff"] - best_sec[s]["eff"])
                 for s in assign
                 if assign[s][0] == "sec" and best_main[s]]
        if not cands:
            break
        s, gain = max(cands, key=lambda x: x[1])
        assign[s] = ("main", best_main[s])
        main_count += 1

    print(f"\n最优分配：主套 {main_count} 件 + 副套 {6 - main_count} 件")

    # 真实当前构成（区分「副套 2 件」和「空位 2 个」）
    cur_main = sum(1 for s, v in slots.items()
                   if (v["cur"] or {}).get("set") == main_set)
    cur_sec = sum(1 for s, v in slots.items()
                  if sec_set and (v["cur"] or {}).get("set") == sec_set)
    cur_empty = sum(1 for s, v in slots.items() if not (v["cur"] or {}).get("set"))
    print(f"当前实际：主套 {cur_main} 件　副套 {cur_sec} 件　空位 {cur_empty} 个")
    if cur_main < 4:
        print(f"  ⚠ 主套不足 4 件，4 件套效果没激活")
    if cur_sec < 2:
        print(f"  ⚠ 副套不足 2 件，2 件套效果没激活")
        if cur_empty >= 2:
            print(f"  → 需要先补齐 {cur_empty} 个空位（定向调律或找盘）")

    plan = []
    for s in range(1, 7):
        kind, item = assign.get(s, (None, None))
        if not item:
            print(f"  {s} 号位：无可用盘")
            plan.append({"slot": s, "action": "none", "reason": "无可用盘"})
            continue
        cur_eff = (slots[s]["cur"] or {}).get("eff", 0)
        cur_set = (slots[s]["cur"] or {}).get("set", "")
        cur_lv = (slots[s]["cur"] or {}).get("level", 0)
        # **主词条是硬门槛**：主词条对这个角色没用的盘，副词条再好也是 0 价。
        # 不归零的话会把 bad 主的盘当成「值 4 分」，从而拒绝正确的换装
        # （2026-11-25 实跑踩过：4号位主防御力，eff 4.0 被当真）。
        cur_verdict = (slots[s]["cur"] or {}).get("main_verdict", "")
        if cur_verdict == "bad" and cur_eff:
            print(f"  {s} 号位：当前盘主词条无效，有效值按 0 计"
                  f"（原 {cur_eff:.1f}）")
            cur_eff = 0
        # 换装判断要看两件事：
        #   1) 有效值变了没有
        #   2) 套装构成变了没有（4+2 的套装效果不算进 eff，但价值真实）
        #
        # **主词条是硬门槛**：当前盘主词条 bad → 它价值 0，
        # 换掉它永远是提升，不需要任何「掉分容忍」。
        # （cur_eff 在上面对 cur_verdict == "bad" 时已经归零）
        eff_better = item["eff"] > cur_eff
        set_diff = item["set"] != cur_set

        # **`--eff-loss-limit` 原来是死参数**（RT-13）。
        #
        # 帮助文字写着「最多接受掉多少有效值（默认 1.5）」，
        # 而它在文件里**只出现在 argparse 定义那一行** —— 判断里从没引用过。
        # 于是 `--eff-loss-limit 0.1` 一点作用没有，
        # 用户以为有损失上限保护，实际每换一件可能掉 18 点。
        #
        # 现在真的接进判定：**换套装要付的代价不能超过这个上限**。
        # 主词条无效（cur_verdict == "bad"）时不受限 —— 那种盘本来就该换掉。
        _loss_limit = float(getattr(args, "eff_loss_limit", 1.5) or 0)
        _eff_loss = cur_eff - item["eff"]        # 正数 = 掉分
        _sec_ok = (_eff_loss <= _loss_limit) or (cur_verdict == "bad")

        need = eff_better or (set_diff and _sec_ok)
        why = []
        if cur_verdict == "bad":
            why.append(f"主词条无效 → 换掉（有效 {item['eff']:.1f}）")
        elif eff_better:
            why.append(f"有效 {cur_eff:.1f}→{item['eff']:.1f}")
        if set_diff:
            if _sec_ok:
                why.append(f"套装 {cur_set or '空'}→{item['set']}")
            else:
                why.append(f"套装 {cur_set or '空'}→{item['set']} 但掉 "
                           f"{_eff_loss:.1f} > 上限 {_loss_limit:.1f}，不换")
        tag = (" → 换（" + "；".join(why) + "）") if need else " → 不换"
        print(f"  {s} 号位：{item['set']} Lv{item['level']} 有效 {item['eff']:.1f}"
              f"（当前 {cur_set or '空'} Lv{cur_lv} 有效 {cur_eff:.1f}）{tag}")
        plan.append({"slot": s, "set": item["set"], "level": item["level"],
                     "eff": item["eff"], "cur_eff": cur_eff,
                     "xy": [item["cx"], item["cy"]], "detail": item["detail"],
                     "action": "equip" if need else "keep"})

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    from core.state import stamp as _stamp
    # **`ensure_ascii` / `indent` 是 `json.dumps` 的参数**（RT-01）。
    #
    # 原来这两个参数写在了 `_stamp(...)` 的括号里 ——
    # 而 `stamp(data)` 只接受一个位置参数，于是：
    #
    #     TypeError: stamp() got an unexpected keyword argument 'ensure_ascii'
    #
    # **只要走到「计划已生成」就崩**（不加 --apply 也会写 plan.json），
    # 所以 plan.json 永不落盘、--apply 永远不可达、
    # zzz_mcp 的 zzz_plan 工具每次返回 isError。
    _plan_doc = _stamp({"agent": args.agent, "main_set": main_set,
                        "sec_set": sec_set, "main_count": main_count,
                        "plan": plan})
    _aw.write_json(Path(args.out), _plan_doc)
    print(f"\n计划已写入 {args.out}")

    todo = [p for p in plan if p.get("action") == "equip"]
    if not todo:
        print("没有需要换装的位号")
        return 0
    print(f"需要换装 {len(todo)} 个位号")
    if not args.apply:
        print("（只出计划。加 --apply 才真换）")
        return 0

    failed = 0
    for p in todo:
        slot = p["slot"]
        if not open_custom(ui, m, slot):
            print(f"  {slot} 号位：到不了定制页")
            log.log(f"{slot}号位", "跳过", ok=False, detail="到不了定制页")
            failed += 1
            continue
        vs.frame(force=True)

        # **必须重新定位卡片**（BUG-006）。
        #
        # 原来用 `x, y = p["xy"]` —— 那是扫描时记的坐标。
        # 中间只要滚过列表、或者排序变了，这个坐标就指到别的盘上，
        # 而且点开之后只比「套装名」，同套不同等级/主词条的盘照样通过。
        #
        # `find_disc` 会滚列表、逐张点开、按「套装名 + 等级」比对，
        # 正好是这里需要的行为。
        from zzz_equip import find_disc, _bottom_state, _equip_confirmed
        d2 = find_disc(ui, p["set"], p.get("level", -1))
        if not d2:
            print(f"  {slot} 号位：重新定位不到 {p['set']} Lv{p.get('level')}，跳过")
            log.log(f"{slot}号位", "跳过", ok=False, detail="定位不到目标盘")
            failed += 1
            continue

        # 再核一遍等级 —— find_disc 的 want_level 过滤的是**卡片标签**，
        # 点开读到的实际等级才是准的。
        if p.get("level", -1) >= 0 and d2.get("level") != p["level"]:
            print(f"  {slot} 号位：点开的是 Lv{d2.get('level')}，"
                  f"不是 Lv{p['level']}，跳过（防误装）")
            log.log(f"{slot}号位", "跳过", ok=False, detail="等级不符")
            failed += 1
            continue

        before = _bottom_state(ui)
        btn = vs.find("替换", R_BOTTOM)
        if not btn:
            print(f"  {slot} 号位：没有「替换」")
            log.log(f"{slot}号位", "跳过", ok=False, detail="没有替换按钮")
            failed += 1
            continue
        inp.click(btn["cx"], btn["cy"], wait=2.2)
        vs.frame(force=True)

        # **确认框必须点到**（BUG-006：原来 `if c:` 没点到也照样报成功）
        c = vs.find("确认", (600, 600, 1400, 900))
        if not c:
            print(f"  {slot} 号位：点了「替换」但没弹确认框 —— 未确认，记失败")
            log.log(f"{slot}号位", "换装", ok=False, detail="没弹确认框")
            failed += 1
            continue
        inp.click(c["cx"], c["cy"], wait=2.0)
        vs.frame(force=True)

        # 点完再看一眼底部状态，确认真的装备了
        after = _bottom_state(ui)
        if not _equip_confirmed(before, after):
            print(f"  {slot} 号位：确认框点了，但底部状态没变化 —— 未确认，记失败")
            log.log(f"{slot}号位", "换装", ok=False, detail="点了但没看到装备后状态")
            failed += 1
            continue

        print(f"  ✔ {slot} 号位已换装并确认（{p['set']} Lv{d2.get('level')}）")
        log.log(f"{slot}号位", "换装", ok=True,
                detail=f"{p['cur_eff']}→{p['eff']}")

    print()
    print(log.summary())
    if failed:
        # **按失败数返回**（BUG-006：原来无条件 0，
        # 一个位号没换成也报成功，上层会以为换完了）
        print(f"  ✘ {failed}/{len(todo)} 个位号没换成")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
