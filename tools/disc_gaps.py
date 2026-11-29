"""缺口 #2 + #3 的实现。

## #2 升级中途止损

现状：`zzz_disc_cycle` 升满再判，浪费镀剂。
改法：每升 3 级读一次，如果累计命中太少就提前放弃。

判定（口径B 下）：
    升级到 Lv3   → 有 1~2 次强化落位
    升级到 Lv6   → 有 2~3 次
    ...
    升级到 Lv15  → 有 5 次

止损规则：
    升完 Lv6（约 2-3 次强化）后，如果有效「升级次数」还是 0 且有效词条 < 2 条
    → 这块盘最多再命中 2-3 次，上限 3~4 条，不如留着镀剂

## #3 调律套装自动推导

现状：`zzz_tune` 要手动指定套装名。
改法：读 `zzz_status` 的套装构成，推出缺什么：
    主套 < 4 件  → 调主套，补缺失的位号
    主套 = 4 件，副套 < 2 件 → 调副套，补缺失的位号
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))

from core.disc_cfg import THRESHOLDS  # noqa: E402
from core.game_cfg import DEFAULT_AGENT as _DEFAULT_AGENT  # 统一默认角色
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）

META = json.loads((HERE / "disc_meta.json").read_text(encoding="utf-8"))


def tune_plan(agent: str, slots: list[dict]) -> dict:
    """从当前装备推出该调什么套装、补哪些位号。

    slots: [{"slot": 1, "set": "拂晓行纪", "level": 15, "eff": 5.5}, ...]
    """
    cfg = (META.get("角色") or {}).get(agent) or {}
    main_set = cfg.get("四件套", "")
    alt = cfg.get("两件套候选") or cfg.get("二件套候选") or []

    have = {s["slot"]: s.get("set") for s in slots if s.get("set")}
    main_slots = [n for n, st in have.items() if st == main_set]
    alt_slots = [n for n, st in have.items() if st in alt]
    empty = [n for n in range(1, 7) if n not in have]

    if len(main_slots) < 4:
        need = 4 - len(main_slots)
        targets = empty + [n for n in range(1, 7) if n not in main_slots and n not in empty]
        return {
            "action": "调主套",
            "set": main_set,
            "slots": targets[:need],
            "reason": f"主套只有 {len(main_slots)} 件，还差 {need} 件",
        }

    if len(alt_slots) < 2:
        need = 2 - len(alt_slots)
        # **必须排除主套位号**（D4）。
        #
        # 原来只排除了 `alt_slots` 和 `empty` —— 于是「主套 4 件齐了、
        # 副套只有 1 件」的时候，`targets` 就是**那 3 个主套位号**，
        # 建议变成「把副套放到主套位号上」—— **直接毁掉 4 件套效果**。
        #
        # 这是最坏的一类错误：**建议看起来合理、执行了就掉战力**，
        # 而工具不会报错。
        targets = empty + [n for n in range(1, 7)
                           if n not in alt_slots and n not in empty
                           and n not in main_slots]
        return {
            "action": "调副套",
            "set": alt[0] if alt else "",
            "candidates": alt,
            "slots": targets[:need],
            "reason": f"副套只有 {len(alt_slots)} 件，还差 {need} 件",
        }

    return {
        "action": "不用调",
        "reason": f"4+2 已齐（主 {len(main_slots)} 件 + 副 {len(alt_slots)} 件）",
    }


# **第二份止损实现删掉了**（BUG-104）。
#
# 原来这里有一份 `should_stop_upgrading()`，判据和
# `core/disc_stoploss.should_stop()` **完全不同**：
#
#     core        看「期望最终值 vs 5.0 线」
#     disc_gaps   看「实际命中数 + junk 线」
#
# 两块盘会被两条规则给出**相反结论** —— 而下面那个「演示」
# 打出来的正是第二份的结论，让人以为那才是真的。
#
# 现在演示直接调 `core.disc_stoploss.should_stop`，只有一个真相。

def main() -> int:
    """命令行：演示两个功能。"""
    import argparse
    ap = _Parser()
    ap.add_argument("--agent", default=_DEFAULT_AGENT)
    args = ap.parse_args()

    st_path = BASE / "state" / f"status_{args.agent}.json"
    if not st_path.exists():
        print(f"没有 {st_path}")
        return 2
    st = json.loads(st_path.read_text(encoding="utf-8"))
    slots = st.get("slots") or []

    plan = tune_plan(args.agent, slots)
    print(f"=== 调律建议（#3）===")
    print(f"  动作：{plan['action']}")
    if plan.get("set"):
        print(f"  套装：{plan['set']}")
    if plan.get("slots"):
        print(f"  位号：{plan['slots']}")
    print(f"  原因：{plan['reason']}")
    if plan.get("candidates"):
        print(f"  候选：{plan['candidates']}")
    print()

    print("=== 升级止损演示（#2）===")
    # **调真的那份**（BUG-104 / BUG-156）。
    #
    # 原来这里硬编码 `2.0 + eff_rolls` 当 eff 起点 —— 2.0 是凭空来的，
    # 而且用的是已经删掉的第二份实现。现在直接问 `core.disc_stoploss`：
    # 它的判据是「按剩余强化次数的期望最终值 vs keep_line」。
    from core.disc_stoploss import should_stop as _ss
    from core.disc_cfg import THRESHOLDS as _TH
    _line = _TH.get('junk', 5.0)
    for lv in (3, 6, 9, 12, 15):
        for n_eff in (0, 1, 2, 3):
            # 4 条初始副词条、其中 n_eff 条有效；存在分按口径 B 算 = n_eff
            _r = _ss(float(n_eff), n_eff, 4, lv, _line)
            _mk = '停' if _r['stop'] else '继续'
            print(f"  Lv{lv} 有效{n_eff}条 -> {_mk}（{_r['reason']}）")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
