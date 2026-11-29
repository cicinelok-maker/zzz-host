"""角色练度体检：读六个位号实际装备的驱动盘，算有效词条总数与毕业进度。

毕业标准（NGA 实测口径）：
    小毕业 28 条 / 实战够用 32 条 / 大毕业 37 条（六盘合计）

    python tools/zzz_status.py 佩洛伊斯
    python tools/zzz_status.py 佩洛伊斯 --json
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
sys.path.insert(0, str(HERE))

# **模块级导入**（E16）：main() 里第 219 行原来有个同名的**局部**导入，
# 于是 `_DEFAULT_AGENT` 在 main() 里是局部变量 —— 第 61 行用它就 UnboundLocalError。
from core.game_cfg import DEFAULT_AGENT as _DEFAULT_AGENT

from core import Vision, Input, Ui, Journal, anchors, vocab  # noqa: E402
from core.machine import Machine  # noqa: E402
from core.slots import slot_xy  # noqa: E402

R_DETAIL = (500, 120, 900, 980)

# **毕业线从 `THRESHOLDS` 来，不要硬编码**（BUG-113 顺带查出来的）。
#
# 原来写死 `[("小毕业", 28.0), ("实战够用", 32.0), ("大毕业", 37.0)]`，
# 而 `zzz_who.py` 用的是 `THRESHOLDS["graduation"]` / `["combat_ready"]` / `["max"]`。
#
# **同一个名字、两套数**：改 `disc_cfg.json` 之后 `zzz_who` 跟着变、
# `zzz_status` 不变，两边对同一个角色给出不同的毕业判定。
#
# `audit_all` 的常量冲突检查本该抓到这一条 —— 但它的豁免里有一句
# `not v[0].isdigit()`（「不以数字开头的值都算间接」），把所有字符串常量
# 都放过了。那句话**不能删**（实测删掉会多报 27 个，绝大多数是
# `BASE` / `BTN_UP` / `GRID` 这种「各工具本来就该不同」的误报），
# 所以这里靠人工修掉真冲突。
from core.disc_cfg import THRESHOLDS as _TH

GRAD = [("小毕业", _TH["graduation"]),
        ("实战够用", _TH["combat_ready"]),
        ("大毕业", _TH["max"])]


def _warn_unknown(agent: str) -> None:
    """角色不在库里时的警告。说清「哪里不准」和「怎么补」。"""
    print()
    print("=" * 66)
    print(f"⚠ 「{agent}」不在角色库里（disc_meta.json）")
    print("="  * 66)
    print("  · 仍然会读取：装备、等级、副词条、质量分 —— 这些不依赖配装知识")
    print("  · 会不准的：「主词条对不对」按【强攻】模板判定")
    print("  · 补数据：在 tools/disc_meta.json 的「角色」下加一段，")
    print(f"      至少给「定位」和「属性」，例如：")
    print(f'        "{agent}": {{"定位": "强攻", "属性": "以太"}}')
    print("=" * 66)
    print()

def rolls(s: str) -> int:
    """升级次数。没有 +N 就是 0（口径B 下「存在」另算 1）"""
    m = re.search(r"\+(\d+)", s or "")
    return int(m.group(1)) if m else 0


def stat_of(s: str) -> str:
    m = re.match(r"\s*([^\s+]+)", s or "")
    return m.group(1) if m else ""


def main() -> int:
    ap = _Parser()
    ap.add_argument("--force-unknown", action="store_true",
                    help="角色不在库里也继续（按强攻模板判定，可能不准）")
    # **默认角色只有一个真相**：`core.game_cfg.DEFAULT_AGENT`（E16）。
    # 写死作者自己的角色名，朋友的机器上会去操作一个不存在的角色。
    ap.add_argument("agent", nargs="?", default=_DEFAULT_AGENT)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    # 角色名校验：能纠正就纠正，纠正不了就退出（不静默走默认）
    try:
        from core.agent_cfg import resolve_agent
        _canon = resolve_agent(args.agent,
                               allow_unknown=args.force_unknown)
        if _canon != args.agent:
            print(f"（角色名「{args.agent}」→「{_canon}」）")
            args.agent = _canon
        from core.agent_cfg import is_known
        if not is_known(args.agent):
            _warn_unknown(args.agent)
    except Exception as _e:
        print(f"✘ {_e}")
        return 3


    # **走统一入口 `cfg_of`，不要自己下标**（BUG-254）。
    #
    # 原来 `cfg["有效副词条"]` 是直接下标 —— `disc_meta.json` 里那个字段
    # **一改名就 KeyError**，而用户看到的是 30 行 traceback。
    #
    # `cfg_of` 会：① 归一化角色名（去书名号 / 繁转简 / 查别名）；
    # ② **职业模板打底**（字段缺了从模板补，不会退化成空）；
    # ③ 叠加 `state/characters.local.json` 的本地覆盖。
    # 返回的 dict **一定有** 定位/有效副词条/次选副词条/主词条/四件套。
    from core.agent_cfg import cfg_of as _cfg_of, is_known as _is_known
    if not _is_known(args.agent):
        print(f"{args.agent} 不在 disc_meta.json")
        return 2
    cfg = _cfg_of(args.agent)
    good = set(cfg.get("有效副词条") or [])
    half = set(cfg.get("次选副词条") or [])

    vs, inp = Vision(), Input()
    # **`--json` 就该输出 JSON**（RT-REPORT N-2）。
    #
    # 真机实测：`zzz_status --json` 的 stdout 里 27 行全是中文，
    # **一个 JSON 字符都没有** —— `--json` 实际上只是「写盘开关」。
    #
    # 这里把人类可读文本改道到 stderr，stdout 只留 JSON。
    # Unix 惯例：stdout 给机器，stderr 给人。
    # （实测确认：全项目没有一处解析它的 stdout —— 都读 state/status_*.json）
    _real_stdout = sys.stdout
    if args.json:
        sys.stdout = sys.stderr

    ui = Ui(vs, inp)
    log = Journal(f"体检_{args.agent}")
    # **不能当只读处理**：这个工具会 `inp.click(...)` 打开驱动盘详情，
    # 所以要过权限闸（UIPI 会静默丢点击）也要抢前台。
    # 审计 D7 把这里列成「只读路径」，实测有 3 处 `inp.click` —— 判错了。
    ui.start()
    m = Machine(ui, verbose=False)
    print(f"{args.agent}｜有效={sorted(good)} 次选={sorted(half)}")

    # 关键：先确认当前选中的是目标角色，否则读到的是别人的配装
    from pick_agent import select_agent, current_name
    if not select_agent(ui, m, args.agent):
        print(f"  选不中「{args.agent}」（当前「{current_name(vs)}」），中止以免读错人")
        # **返回 3 = 「选不中角色」，不是 4 = 「到不了界面」**（BUG-029）。
        #
        # AGENTS.md 的退出码表：3 选不中角色 / 4 到不了目标界面。
        # 同一个文件里另一处「选不中」已经 `return 3`（L81），
        # 这里却给 4 —— 调用方按表判会把「选错人」当成「界面走不到」，
        # 于是去重试导航，而不是去检查角色名。
        return 3
    print(f"  已选中「{args.agent}」")

    # ---- 角色等级 + 技能等级 ----
    def read_level() -> tuple[str, dict]:
        """返回 (角色等级文本, {技能名: 等级})"""
        if not m.go_to("装备页"):
            return "", {}
        vs.frame(force=True)
        h = vs.find("基础", (900, 940, 1500, 1080))
        if h:
            inp.click(h["cx"], h["cy"], wait=2.0)
            vs.frame(force=True)
        lv = ""
        for it in vs.items((1000, 430, 1250, 500)):
            if it["text"].startswith("等级"):
                lv = it["text"]
                break
        # 技能等级
        hits = vs.find_all("技能", (0, 0, 1920, 1080))
        skills = {}
        if hits:
            h2 = max(hits, key=lambda i: i["cy"])
            inp.click(h2["cx"], h2["cy"], wait=2.0)
            vs.frame(force=True)
            t = vs.text((900, 690, 1800, 800))
            nums = re.findall(r"(\d{2})12", t)
            for name, val in zip(("普通攻击", "闪避", "支援技", "特殊技", "连携技"), nums):
                skills[name] = f"{val}/12"
        return lv, skills

    char_lv, skill_lv = read_level()
    if char_lv:
        print(f"\n角色等级：{char_lv}" + ("（已满级）" if "60" in char_lv else ""))
    if skill_lv:
        print("技能等级：" + "  ".join(f"{k} {v}" for k, v in skill_lv.items()))

    result = []
    unread: list[int] = []
    for slot in range(1, 7):
        # 每个位号都回到装备页再重新点，避免状态漂移
        if anchors.is_(ui.vs, "驱动盘定制"):
            ui.inp.click(120, 52, wait=1.6)
        if not m.go_to("装备页"):
            print(f"  {slot} 号位：到不了装备页")
            continue
        # 关键修：go_to 之后必须刷新帧，否则 slot_xy 读的是导航前的旧画面，
        # 算出来的坐标是错的——这才是「位号点击偶发失败」的真正原因。
        vs.frame(force=True)
        from core.slots import slot_map as _sm
        if slot not in _sm(vs):
            print(f"  {slot} 号位：空位（没装盘）")
            result.append({"slot": slot, "set": "", "level": 0, "main": "",
                           "eff": 0.0, "detail": [], "blue": 0})
            continue
        xy = slot_xy(vs, slot)
        if xy is None:
            print(f"  {slot} 号位：认不出位置（可能空位）")
            continue
        # 统一走 core.click.click_verify（同位置重试 + 换偏移）
        from core.click import click_verify
        opened = click_verify(
            ui, xy,
            check=lambda: anchors.is_(vs, "驱动盘定制"),
            tries=4, wait=2.0, label=f"{slot}号位",
        )
        if not opened:
            # 读不到 ≠ 空位。要明确记下来，不能当成 0
            print(f"  {slot} 号位：进不去定制页（读失败，不是空位）")
            # **补上 `blue`**（和另外两处对齐，2026-11-29）。
            # 三个 `result.append` 里只有这处没写 `blue` ——
            # 下游 `sum(r.get("blue", 0))` 靠默认值兜住了，所以没炸，
            # 但「同一个结构有三种形状」本身就是契约要烂掉的地方。
            result.append({"slot": slot, "set": "?", "level": 0,
                           "main": "", "eff": 0.0, "detail": ["读失败"],
                           "blue": 0})
            unread.append(slot)
            continue
        # 定制页的详情区位置不稳定（和仓库不同），改读全屏按关键词切
        # 复用 zzz_disc_train 里已验证的读取器（全屏解析 + 属性名过滤）
        from zzz_disc_train import read_disc, evaluate as ev_disc
        d0 = read_disc(vs)
        e0 = ev_disc(d0, good, half)
        eff = e0["eff"]
        # **只调一次**（E14）：原来这里有两段一模一样的块，
        # 同一份彩色报告被读了两遍 —— 双倍 OCR（每次要扫整块副词条区）。
        try:
            from core import disc_color as _dc
            _rep = _dc.report(vs)
            blue = _rep["蓝色条数"]
        except Exception:
            blue = 0
        detail = [f"{x['name']}+{x['rolls']}" for x in e0["subs"]]
        if not d0["set"]:
            # **读失败的位号要记下来**（D5）。
            #
            # 原来这里只 `continue` —— 既不 append 到 result，也不进 unread。
            # 位号就**凭空消失了**：6 个位号最后 result 里只有 5 个，
            # 而 unread 是空的，谁也不知道少了一个。
            print(f"  {slot} 号位：读不到")
            unread.append(slot)
            continue
        main = ""
        for x in e0["subs"]:
            pass
        txt2 = vs.text((0, 0, 1920, 1080))
        if "主属性" in txt2:
            seg = txt2.split("主属性", 1)[1].split("副属性", 1)[0]
            for part in seg.split("|"):
                q = part.strip()
                # **用 `ALL_STATS`，不是 `STATS`**（BUG-038，2026-11-29）。
                # 原来只扫 `STATS`（22 项副词条），**漏了 `STATS_MAIN_EXTRA`** ——
                # 于是「以太属性伤害加成」这类**主词条**在这里读不到，
                # 同一块盘在 `zzz_disc_v2` / `zzz_plan` 里却有主词条。
                # **同一块盘、不同工具、不同结论。**
                if any(q.startswith(k) for k in vocab.ALL_STATS):
                    main = q
                    break
        # 主词条校验：这个主词条适不适合这个角色
        from core.disc_main import verdict as _mv
        from core.game_cfg import element_of as _eo
        mw = (cfg.get("主词条") or {})
        mverdict, mnote = _mv(main, slot, mw, _eo(args.agent))
        result.append({"slot": slot, "set": d0["set"], "level": d0["level"],
                       "main": main, "eff": round(eff, 1), "detail": detail,
                       "blue": blue, "main_verdict": mverdict,
                       "main_note": mnote})
        _mark = {"good": "✔", "weak": "~", "bad": "✘", "unknown": "?"}.get(
            mverdict, "?")
        print(f"  {slot} 号位  {d0['set']:<8} Lv{d0['level']:<2} "
              f"{_mark}主:{main or '?':<12} 有效 {eff:>4} 条  "
              f"{'/'.join(detail) or '无'}")
        if mverdict == "bad":
            print(f"      ⚠ {mnote}")

        log.log(f"{slot}号位", d0["set"] or "空", ok=bool(d0["set"]),
                detail=f"Lv{d0['level']} 有效{eff}")

    # **主词条是硬门槛**：主词条对这个角色没用的盘，副词条再好也是 0 价。
    # 用户在 2026-11-25 明确：主词条不对，副词条再好也「是一坨狗屎」。
    # 不归零的话总分虚高 —— 实跑踩过：4号位主防御力，eff 4.0 被算进 24.0，
    # 换掉它之后总分「下降」，让人以为换装亏了。
    total = round(sum(0.0 if r.get("main_verdict") == "bad" else r["eff"]
                      for r in result), 1)
    blue_count = sum(r.get("blue", 0) for r in result)
    _occ = len([r for r in result if r.get("set") and r["set"] not in ("", "?")])
    print()
    print(f"合计：{_occ} 个位号有盘（空 {6 - _occ}）")
    print(f"  有效副词条  {blue_count} 条（游戏标蓝的个数）")
    print(f"  质量分      {total}（存在1 + 升级N）")
    _bad = [r.get("slot") for r in result if r.get("main_verdict") == "bad"]
    _unk = [r.get("slot") for r in result if r.get("main_verdict") == "unknown"]
    if _bad:
        print(f"  ⚠ 主词条无效 {len(_bad)} 个位号：{_bad}"
              f"（这几条主词条对这个角色没用，优先级高于副词条）")
    if _unk:
        print(f"  ? 主词条读不到：{_unk}")
    if unread:
        print(f"  ⚠ 有 {len(unread)} 个位号**读取失败**：{unread}")
        print(f"    这些位号的词条没算进总数，{total} 条是偏低的，需要重跑")
        print(f"  ⚠ 别把「读取失败」当成「空位」——那是两回事")
    for name, line in GRAD:
        gap = round(line - total, 1)
        mark = "✔ 已达成" if gap <= 0 else f"还差 {gap} 条"
        print(f"  {name:<8}（{line} 条）  {mark}")
    sets = {}
    for r in result:
        sets[r["set"]] = sets.get(r["set"], 0) + 1
    print("套装构成：" + "、".join(f"{k}×{v}" for k, v in sets.items() if k))

    # **写盘无条件**（BUG-027）。
    #
    # 原来这一整段在 `if args.json:` 里面 —— 于是
    # `zzz_status 佩洛伊斯`（不加 --json）会**跑满几分钟但什么都不写**。
    #
    # 而 `state/status_<agent>.json` 是下游十来个工具的唯一数据源：
    # `zzz_gap` / `zzz_plan` / `zzz_grind` / `zzz_who` / `zzz_daily` 全读它。
    # 不写的话它们一律报「还没盘点」，而用户看到的是「我明明跑过了」。
    #
    # `--json` 只该控制 **stdout 格式**（上面 L102 那个重定向），
    # 不该决定「跑完有没有东西留下」。
    out = BASE / "state" / f"status_{args.agent}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # 技能等级也要存，zzz_skill_target / zzz_next 要用
    sk = {}
    for k, v in (skill_lv.items() if isinstance(skill_lv, dict) else []):
        sk[k] = v
    # 打时间戳 —— 三天前读的状态算出来的缺口是错的，但文件看着正常。
    # 见 core/state.py 的 check_fresh()。
    from core.state import stamp as _stamp
    # **下游读的字段必须在这里写全**（RT-REPORT 确认第 1 条 / N-3）。
    #
    # 真机实测：文件里只有 agent/total/slots/skills/char_level，
    # 而 `zzz_who` 读 `blue_total`、`zzz_plan`/`zzz_grind` 读 `unread`，
    # 于是 `zzz_who` 的「主词条×N」告警**永久失效**，
    # `zzz_grind` 的进展永远是 `0.0 → 0.0`。
    #
    # 而且这不是「旧文件残留」——文件内容三次运行一字不变，
    # 说明这两个键**从来没被写过**。
    # **快照有效性标记**（BUG-130）。
    #
    # 两种「total=0」在数据上长得一样，含义完全不同：
    #   丽娜：slots=0（一个都没读到）        ← 读取失败/不完整
    #   苍角：slots=6，6 个全空位            ← 真的没装盘
    # 读取方只看 total 分不出来，会把「读取失败」当成「角色没盘」，
    # 于是 `zzz_who` 报「未毕业」、`zzz_grind` 觉得「没进展」。
    # **`_valid` 的含义是「这份快照能拿来做决策」**（D5）。
    #
    # 原来是 `bool(result) and len(unread) < len(result)`：
    # 6 个位号只读到 1 个时，result 有 1 条、unread 0 条 -> 判定有效。
    # 下游于是拿着「只有 1 个位号」的快照算缺口：
    #   · `zzz_cost` 当全新角色算 5480 电
    #   · `zzz_who` 报「距毕业 28.0 / ✔ 没有明显缺口」
    #   · `zzz_grind` 直接排 5 轮
    #
    # 现在要求**6 个位号全部读到，且 unread 为空**。
    _valid = (len(result) == 6) and not unread
    _payload = {"agent": args.agent, "total": total,
                "_valid": _valid,
                "_slots_read": len(result),
                "blue_total": blue_count,   # 游戏里标蓝的副词条个数
                "unread": list(unread),     # 读取失败的位号
                "slots": result, "skills": sk,
                "char_level": char_lv}
    # **写前自检**（E13）：契约在写的时候就对一遍，不等读端事后发现。
    #
    # 原来 `REQUIRED_STATUS_KEYS` 只在 `check_status_schema`（读端）里用。
    # 写端漏字段的话，用户要等到下次读才看到「未盘点」——
    # 而那个提示完全不指向真正的原因。
    try:
        from core.state import validate_status as _validate
        _why = _validate(_payload)
    except Exception as _e:
        print(f"  （写前自检跳过：{_e}）")
        _why = []
    if _why:
        print()
        print(f"  ✘ 内部错误：这份快照不合格，不写出去")
        for _w in _why:
            print(f"     · {_w}")
        print(f"     这是 zzz_status 自己的 bug（不是你的操作问题），")
        print(f"     请把这段贴给维护者。")
        return 8

    _data = _stamp(_payload)
    # **原子写**（BUG-064）：写到一半被杀会留下半截 JSON，
    # 而读取方会把坏 JSON 当成「空状态」，数据凭空消失。
    from core import atomic as _atomic
    _atomic.write_json(out, _data)
    print(f"\n已写入 {out}")

    # **顺带更新 `state/agent_elements.json`**（BUG-128）。
    #
    # 这份文件原来只有 `_legacy/read_elements.py` 会写，它归档之后
    # **有 3 个读者、0 个写者** —— 里面是 13 个角色的旧数据，
    # 而 `zzz_cost` 按它的「等级」算成本、`agent_cfg.element_of` 拿它当属性兜底。
    # 读者以为在拿当前数据，其实是一份没人维护的陈旧缓存。
    #
    # `zzz_status` 本来就**从游戏读到了等级**，属性也从 disc_meta 拿到了 ——
    # 让它顺手写一份，这份文件就有了真正的产出者。
    try:
        from core import atomic as _aw
        from core.game_cfg import element_of as _eo2
        _ep = BASE / "state" / "agent_elements.json"
        _all = {}
        if _ep.exists():
            try:
                import json as _j
                _all = _j.loads(_ep.read_text(encoding="utf-8")) or {}
            except Exception:
                _all = {}
        if char_lv or _eo2(args.agent):
            _all[args.agent] = {
                "属性": _eo2(args.agent) or (_all.get(args.agent) or {}).get("属性", ""),
                "等级": char_lv or (_all.get(args.agent) or {}).get("等级", ""),
            }
            _aw.write_json(_ep, _all)
            print(f"  已更新 agent_elements.json（{args.agent}）")
    except Exception as _e:
        print(f"  （更新 agent_elements.json 失败：{_e}）")
    # **stdout 只留 JSON**（人类文本已经在 stderr 上了）
    # **`log.summary()` 要在 JSON 之前打**（BUG-114，2026-11-29）。
    #
    # 原来是：
    #   print(json.dumps(_data))     # stdout 的 JSON
    #   print()                      # 空行
    #   print(log.summary())         # **又一段人类文本**
    #
    # 于是 `--json` 的 stdout 是「JSON + 空行 + 摘要」——
    # 任何 `json.loads(stdout)` 都会炸。和 BUG-081（zzz_gap）/ BUG-005 同一个契约违反。
    #
    # 摘要挪到 JSON 前面（它本来就在 stdout，只是位置错了）；
    # JSON 必须是**最后**、**唯一**那段结构化输出。
    print()
    print(log.summary())
    sys.stdout = _real_stdout
    print(json.dumps(_data, ensure_ascii=False))
    # 兜底恢复 —— 没走写盘分支时 stdout 还指着 stderr
    if args.json and sys.stdout is not _real_stdout:
        sys.stdout = _real_stdout
    return 0


if __name__ == "__main__":
    sys.exit(main())
