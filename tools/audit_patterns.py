"""精化扫描规则：减少误报，只报真正有风险的。

## 第一版的问题

| 规则 | 第一版 | 问题 |
|---|---|---|
| A rolls | 1 处 | 误报：那是 `estimate_cost` 在钳制卡片数，不是 rolls |
| B 兜底 | 0 处 | ✔ |
| C 标题判定 | 3 处 | 误报倾向：「驱动盘筛选」这个标题实测**能**读到 |
| D 点击不验证 | 95 处 | 噪音太大：大部分点击（点一张盘只为读它）本来就不需要验证 |
| E 坐标注释 | 23 处 | 纯格式要求，价值低 |

## 精化后的规则

- **A**：只在函数名含 `roll` 的上下文里查
- **C**：只报「面板内部的小标题」（音擎推荐那种），已知能读到的不报
- **D**：只报**导航类点击**（点拆解/回收/推荐/筛选/智能弃置/装备/替换）后不验证的
- **E**：去掉（改成建议，不算问题）
"""
from __future__ import annotations

import pathlib

import re
import sys
from pathlib import Path
import enc  # noqa: E402,F401  —— 修控制台编码（BUG-111）

BASE = pathlib.Path(__file__).resolve().parent.parent
TOOLS = BASE / "tools"
CORE = TOOLS / "core"

# 实测能正常读到的面板标题（不要报警）
READABLE_TITLES = {"驱动盘筛选", "音擎筛选", "驱动盘拆解", "智能弃置", "音擎回收"}

# 导航类动作：点完必须确认到了新界面
# **导航类点击的目标文字**。规则 D 只查这些词后面的 `inp.click(`。
#
# `调律` 是 2026-11-28 补的（BUG-114 的自测顺带发现）：它**是**一个导航动作
# （调律界面会变状态），但原来不在表里 —— 规则 D **从不检查调律按钮的点击**。
# 补上之后实测**没有多报任何一处**（现有调律点击都已经带验证），
# 所以这个补是纯预防：以后新写的调律点击会被查到。
NAV_WORDS = ["拆解", "回收", "推荐", "筛选", "智能弃置", "装备", "替换",
             "强化", "进阶", "确认", "转换", "获取", "调律"]


def py_files():
    for f in sorted(TOOLS.glob("*.py")) + sorted(CORE.glob("*.py")):
        if f.name.startswith(("audit_", "_", "selftest_")):
            continue
        yield f


def rule_a(text: str):
    """rolls 类函数里返回最少 1。"""
    hits = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not re.match(r"\s*def (rolls?|rolls_of|upgrades)\(", line):
            continue
        # 看函数体里有没有 max(1,
        for k in range(i + 1, min(len(lines), i + 15)):
            if re.match(r"\s*def ", lines[k]):
                break
            if "max(1," in lines[k]:
                hits.append((k + 1, lines[k].strip()[:70]))
    return hits


# 规则 B：破坏性动作绝不做 or 兜底
# 历史 bug：hit = find("替换") or find("卸下") —— 找不到「替换」就点了「卸下」，
# 把装备卸下来了。破坏性动作不许兜底。
DESTRUCTIVE = ["卸下", "拆解", "删除", "放弃", "清空", "重置", "取消",
               "分解", "回收", "出售"]


def rule_b(text: str):
    hits = []
    for line_no, line in enumerate(text.splitlines(), 1):
        code = line.split("#")[0]
        if " or " not in code:
            continue
        if "find(" not in code and "find_all(" not in code:
            continue
        for d in DESTRUCTIVE:
            if f'"{d}"' in code or f"'{d}'" in code:
                hits.append((line_no, code.strip()[:72], d))
                break
    return hits


def rule_c(text: str):
    """用面板标题判定面板开没开，且该标题不在「实测能读到」的名单里。"""
    hits = []
    for line_no, line in enumerate(text.splitlines(), 1):
        code = line.split("#")[0]
        if not re.search(r"in\s+(?:ui\.)?vs\.debug_text\(\)", code):
            continue
        q = re.findall(r'["\']([^"\']{2,10})["\']', code)
        if not q:
            continue
        word = q[0]
        if word in READABLE_TITLES:
            continue
        # 只关心「像面板标题」的词
        if any(t in word for t in ("面板", "推荐", "详情", "定制", "强化")):
            hits.append((line_no, code.strip()[:72], word))
    return hits


#: **规则 D 的已知债务基线**（BUG-045，2026-11-28）。
#:
#: 规则 D 原来因为「只看紧接的下一行有没有 click」而**整体失明** ——
#: 修复后第一次真正跑出 **23 处**「导航点击后不验证」。
#:
#: 其中 13 处是假阳性（验证存在，只是用了 `vs.text` / 在 7 行之后），
#: 把验证窗口放到 8 行、承认 `vs.text(`/`vs.find(` 之后，剩 **10 处真的**：
#: 全是「点了确认，但没验证弹窗关掉没有」。
#:
#: 这 10 处要逐处知道「期望画面是什么」才能补验证，不是机械活。
#: 所以先用基线锁住：**只许减，不许增**。新增一处就红。
#: 每修掉一处就把这个数字改小。
#: **现在是 0 —— 规则 D 的债务清完了**（2026-11-28）。
#:
#: 历史：规则 D 因为只看紧接的下一行而**整体失明**（BUG-045），
#: 修好后第一次跑出 23 处；筛掉假阳性后剩 10 处真的；
#: 又修掉 3 处「点了确认不验证」+ 认可 4 个项目自己的读屏封装，
#: 最后把剩下的 3 处也修完 —— 现在是 0。
#:
#: 留着这个空 dict 是为了**保留机制**：以后新增一处就红。
RULE_BASELINE: dict[str, int] = {}


def rule_d(text: str):
    """导航类点击之后没有任何验证。"""
    hits = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        code = line.split("#")[0]
        if "find(" not in code:
            continue
        q = re.findall(r'["\']([^"\']{2,8})["\']', code)
        if not q or not any(w in q[0] for w in NAV_WORDS):
            continue
        # 这一行是「找按钮」，下一行通常是点击
        # **点击可能在「找按钮」之后的 1~6 行**（BUG-045）。
        #
        # 原来只看**紧接着的下一行**：
        #
        #     nxt = lines[i + 1].split("#")[0]
        #     if "inp.click(" not in nxt:
        #         continue
        #
        # 而实际代码里经常是：
        #
        #     h = vs.find("调律", R)          <- 找
        #     if not h:                       <- 判断（1 行）
        #         return False
        #     inp.move(h["cx"], h["cy"])      <- 移动（第 3 行）
        #     time.sleep(0.3)
        #     inp.click(h["cx"], h["cy"])     <- 点击（第 5 行）
        #
        # 于是这些点击**一次都没进过「有没有验证」的检查**。
        # 审计实测漏检：`run_dismantle.py:82→84`、`:91→94`、`:99→102`、
        # `zzz_convert.py:84→88`。
        #
        # 现在：在 i+1 ~ i+6 里找**第一个**含 `inp.click(` 的行，
        # 再从那行往后 4 行看有没有验证。
        _click_at = None
        for _k in range(i + 1, min(i + 7, len(lines))):
            if "inp.click(" in lines[_k].split("#")[0]:
                _click_at = _k
                break
        if _click_at is None:
            continue
        # **验证窗口要比点击窗口宽**（BUG-045 的反思）。
        #
        # 第一版只把「找按钮 → 点击」放到 6 行，验证窗口还是 4 行、
        # 认的名字也只有那几个 helper —— 一跑就报 **23 处**，
        # 抽查两处**都是假阳性**：
        #
        #   zzz_wengine.py:146  点完「强化」->  `t = vs.text(...)`
        #                        然后判「不足/确认/材料返还」
        #   zzz_tune.py:193     点完「替换UP」-> 7 行后 `ok2 = ... in vs.text(...)`
        #
        # 验证就在那儿，只是不叫 `click_verify`。
        #
        # 现在：窗口 8 行；而且**任何「重新读屏」都算验证**
        # （`vs.text(` / `vs.find(` 是判据，`frame(` 只是刷新不算）。
        # 窗口 8 -> 12：点完之后常有一段 `try: wait_still / except: sleep`，
        # 它会把真正的读屏推到第 9~11 行（实测 `pick_agent.py` 就是这样）。
        window = "\n".join(l.split("#")[0]
                           for l in lines[_click_at + 1:_click_at + 12])
        verified = any(k in window for k in
                       ("anchors.is_", "click_verify", "click_until",
                        "in_panel(", "in_detail(", "__in_recommend",
                        "vs.text(", "vs.find(", "vs.has(",
                        # **项目自己的读屏封装也要认**（BUG-045 收尾）。
                        # 它们就是「点完看一眼」，只是不叫 vs.xxx：
                        #   top_count(vs)      数已选张数
                        #   _bottom_state(ui)  读底部栏状态
                        #   read_material(vs)  读材料数量
                        "top_count(", "_bottom_state(", "read_material(", "read_ascend_material(",   # 职级晋升面板的读数（2026-11-29 从 read_material 拆出来）
                        "can_ascend("))
        if not verified:
            # 报**点击那一行**，不是「找按钮」那一行 +2 —— 现在两者
            # 可能隔着好几行（BUG-045），+2 会指到无关的行上。
            hits.append((_click_at + 1, lines[_click_at].strip()[:70], q[0]))
    return hits



def rule_e(text: str):
    """用了 inp.click/key/pad_tap 注入输入，但文件里没有 ui.start()。

    历史 bug：zzz_launch.py 直接 Vision(), Input() 然后 inp.click(...)，
    没有 Ui.start() —— 权限闸（is_admin）就覆盖不到它。
    普通权限下的表现：游戏起得来，然后在标题页白等满 120 秒，
    最后报「等进入游戏超时」exit=3，看不出是权限问题。

    闸只保护「走过闸的路径」；这条规则检查「谁没走」。
    """
    import re as _re
    # 有实际输入注入吗（注释掉的不算）
    code_only = "\n".join(l.split("#")[0] for l in text.splitlines())
    if not _re.search(r"\binp\.(click|click_item|key|key_down|key_up|pad_tap|"
                      r"pad_taps|wheel|scroll)\(", code_only):
        return []
    # 有 start() 吗
    if _re.search(r"\.start\(\)", code_only):
        return []
    # 自己定义 Input 的模块（core/input.py）不算
    if "class Input" in code_only:
        return []
    # 已有 is_admin 闸的也不算（zzz_launch 就是这种）
    if "is_admin" in code_only:
        return []
    # 只在「自己构造 Input()」的地方报 ——
    # click.py / locate.py / flows.py / machine.py 都是接收 ui/inp 参数的辅助函数，
    # 调用方已经走过 Ui.start()，不是它们的问题。
    if not _re.search(r"\bInput\(\)", code_only):
        return []
    # 标出第一次注入调用
    for i, line in enumerate(text.splitlines(), 1):
        code = line.split("#")[0]
        if _re.search(r"\binp\.(click|click_item|key|pad_tap)\(", code):
            return [(i, line.strip()[:70])]
    return []


RULES = [
    ("A", "rolls 类函数返回最少 1（口径B 重复计数）", rule_a),
    ("B", "破坏性动作做了 or 兜底（会执行错误动作）", rule_b),
    ("C", "用未验证能读到的面板标题判定", rule_c),
    ("D", "导航类点击后不验证是否到达", rule_d),
    ("E", "注入了按键/点击但没走 Ui.start() 的权限闸", rule_e),
]


def main() -> int:
    results = {k: {} for k, _, _ in RULES}
    for f in py_files():
        text = f.read_text(encoding="utf-8", errors="replace")
        for key, _d, fn in RULES:
            hits = fn(text)
            if hits:
                results[key][f.name] = hits

    for key, desc, _fn in RULES:
        data = results[key]
        total = sum(len(v) for v in data.values())
        print(f"\n{'=' * 74}")
        print(f"规则 {key}：{desc}　{'✔ 无' if total == 0 else f'⚠ {total} 处'}")
        print("=" * 74)
        for name, hits in sorted(data.items()):
            print(f"\n  {name}")
            for h in hits[:8]:
                print(f"    L{h[0]:<4} {' | '.join(str(x) for x in h[1:])}")

    print()
    print("=" * 74)
    _over = []
    for key, desc, _fn in RULES:
        total = sum(len(v) for v in results[key].values())
        base = RULE_BASELINE.get(key, 0)
        if base and total > base:
            _over.append(f"规则 {key}：{total} 处 > 基线 {base}（新增了 {total - base} 处）")
            note = f"⚠ {total} 处（基线 {base}，**新增 {total - base}**）"
        elif base and total:
            note = f"⚠ {total} 处（基线 {base}，已记录在案）"
        elif total:
            note = f"⚠ {total} 处"
        else:
            note = "0 处"
        print(f"  规则 {key}：{total:>3} 处　{desc}"
              + (f"　[{note}]" if base else ""))
    # **先确认扫描器自己活着**（RT-21）。
    #
    # `audit_patterns` 报「0 处」有两种可能：
    #   ① 真的没问题
    #   ② 规则坏了（比如 `return []`）
    # 退出码分不出这两种 —— 上面那个 `if _issues: return 1` 两边都是 0。
    #
    # `selftest_audit` 就是干这个的（喂已知坏样本，看规则报不报）。
    # 它失败 = 扫描器不可信 = 这里的「0 处」没有意义。
    _selftest_ok = True
    try:
        import subprocess as _sp
        # **钉住子进程的输出编码**（BUG-175）：
        # `encoding=` 只管父进程怎么解码，子进程写 stdout 用什么编码
        # 取决于它继承到的环境。而 `selftest_audit` 的输出**全是中文**
        # （「应报警」/「未报警」/「通过 12/12」），中文 Windows 上
        # 继承 GBK 就会变成一片替换符 —— 那时候连「自测失败」都看不懂。
        import os as _os
        _r = _sp.run([sys.executable, "-u", str(TOOLS / "selftest_audit.py")],
                     cwd=str(BASE), capture_output=True, text=True,
                     encoding="utf-8", errors="replace",
                     env={**_os.environ, "PYTHONIOENCODING": "utf-8",
                          "PYTHONUTF8": "1"},
                     timeout=180)
        _selftest_ok = (_r.returncode == 0)
        if not _selftest_ok:
            print()
            print("✘ 扫描器自测失败 —— 下面所有「0 处」都不可信")
            for _l in (_r.stdout or "").strip().splitlines()[-4:]:
                print(f"    {_l}")
    except Exception as _e:
        print(f"  ⚠ 跑不了 selftest_audit：{_e}")

    # **有问题就返回非 0**（BUG-043）。
    # 原来恒 return 0，而 audit_ship 只认退出码 —— 这一项结构上不可能变红。
    # **超过基线的部分才算问题**（BUG-045 的棘轮）。
    #
    # `RULE_BASELINE` 里的数字是**已记录在案的债务**：
    # 规则 D 的 10 处「点了确认没验证弹窗关没关」——
    # 修它们要逐处知道「期望画面是什么」，不是机械活。
    #
    # 所以：只要不**超过**基线就放行（那 10 处是已知的、写着的），
    # **新增一处就红**。每修掉一处就把 `RULE_BASELINE["D"]` 改小。
    #
    # 这不是「把红改成绿」—— 基线的数字和位置在输出里都看得见，
    # 而且比原来**严格**：原来规则 D 因为窗口写错而整体失明，永远报 0。
    # **数「命中数」，不是「文件数」**。
    #
    # 原来这里的 `sum(len(v) for v in results.values())` ——
    # `v` 是 `{文件名: [命中...]}`，所以 `len(v)` 是**有多少个文件命中**，
    # 不是有多少处。实测规则 D 有 10 处命中分在 7 个文件里，
    # 于是摘要打「7 处问题」，和上面「规则 D：10 处」自相矛盾。
    _issues = sum(len(h) for key in results for h in results[key].values())
    _baseline_sum = sum(RULE_BASELINE.values())
    if _over:
        print(f"\n✘ {len(_over)} 条规则超过了基线：")
        for _o in _over:
            print(f"     {_o}")
        return 1
    if _issues > _baseline_sum:
        print(f"\n✘ {_issues} 处问题（基线 {_baseline_sum}）")
        return 1
    if _issues:
        print(f"\n⚠ {_issues} 处问题 —— **全部在已记录的基线内**（{RULE_BASELINE}）")
        print(f"   这些是已知债务，不是新问题。修掉一处就把基线改小。")
    if not _selftest_ok:
        print("\n✘ 扫描器自测没过 —— 「0 处」不算通过")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())