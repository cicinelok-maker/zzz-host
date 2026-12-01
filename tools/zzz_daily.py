"""养成总控：一次跑完所有能做的养成动作。

## 顺序设计

按「不消耗稀缺资源 → 消耗」排：

    1. 音擎强化 + 改装      只吃蓄电池/丁尼，最便宜
    2. 角色等级培训 + 晋升   只吃调查员记录/认证章
    3. 技能转化 + 升级       吃认证章
    4. 核心技                （未打通，跳过）
    5. 驱动盘：换装决策      不消耗资源，只是换上更好的
    6. 驱动盘：升级          吃镀剂
    7. 刷本 + 拆解           吃电量，产出新盘和材料

每一步失败不影响后面的。

## 用法

    python tools/zzz_daily.py 佩洛伊斯              # 只出计划
    python tools/zzz_daily.py 佩洛伊斯 --run        # 真跑
    python tools/zzz_daily.py 佩洛伊斯 --run --no-farm   # 不刷本
"""
from __future__ import annotations

import argparse
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))
from core.game_cfg import FARM_COST  # 唯一权威来源（core/game_cfg.py）

from core.paths import one_dragon_python, one_dragon_env
PY = one_dragon_python()
ENV = one_dragon_env()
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

def run(name: str, args: list[str], timeout: int = 1800,
        quiet: bool = False) -> tuple[bool, str]:
    env = dict(os.environ)
    env.update(ENV)
    t0 = time.time()
    print(f"\n--- {name} ---", flush=True)
    try:
        r = subprocess.run([PY, "-u"] + args, cwd=str(BASE), env=env,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        out = (r.stdout or "") + (r.stderr or "")
        ok = r.returncode == 0
        print(f"  {'OK' if ok else 'NG'}  {time.time() - t0:.0f}s  rc={r.returncode}")
        if not ok:
            tail = [l for l in out.splitlines()
                    if l.strip() and "INFO" not in l and not l.startswith("[")]
            for l in tail[-4:]:
                print(f"    {l.strip()[:100]}")
        return ok, out
    except subprocess.TimeoutExpired:
        print("  超时")
        return False, "超时"
    except OSError as e:
        # **`PY` 是空串时抛 WinError 87**（RT-03）—— 只 catch 了 TimeoutExpired，
        # 于是崩在任何配置提示之前。
        if not PY:
            msg = "没找到 OneDragon 的 python —— 先跑 `python tools/check_config.py`"
            print(f"  {msg}")
            return False, msg
        print(f"  启动子进程失败：{type(e).__name__}: {e}")
        return False, f"{type(e).__name__}: {e}"


# 每步「做成了什么」的判定规则：(正则, 描述)
# rc=0 只说明进程没崩，不代表真做成了事——之前的教训
OUTCOME_RULES = {
    # **规则必须对着各工具真实打印的文本来写**（BUG-089）。
    #
    # 原来 7 条里至少 4 条的正则在实际输出里**一次都不会出现**：
    #   `强化了一次` / `点改装` / `已升级` / `点晋升` / `号位已换装` …
    # 于是 `judge()` 恒返回 0 → 「实际完成」永远是 0 →
    # **`zzz_grind` 看不到任何进展，那个「刷到毕业」的循环永远不会收敛**。
    #
    # 三元素的规则 `(正则, 描述, 分组号)`：分组号指「次数」在哪个捕获组里。
    # 工具经常一行报「强化 5 次」，只数行数会得 1，必须把数字取出来。
    "音擎养成": [(r"完成：强化\s*(\d+)\s*次", "强化", 1),
                 (r"完成：有效操作\s*(\d+)\s*次", "强化", 1)],
    "角色等级": [(r"完成，升级\s*(\d+)\s*次", "升级", 1),
                 (r"✔\s*已点升级", "升级", 0)],
    "材料转化": [(r"已确认转化", "转化", 0)],
    "技能升级": [(r"已升级", "升级", 0)],
    "核心技":   [(r"合计升了\s*(\d+)\s*次", "核心技", 1),
                 (r"✔\s*已到达", "核心技", 0)],
    "核心技读取": [(r"已解锁", "已解锁", 0)],
    "驱动盘":   [(r"✔\s*已调", "调律", 0),
                 (r"✔\s*主词条", "换装", 0)],
}


def judge(label: str, out: str) -> tuple[int, list[str]]:
    """从输出里数「实际做成了几件事」。返回 (次数, 说明列表)"""
    total = 0
    notes = []

    # **驱动盘这步要单独判**（真机事故，2026-11-28）。
    #
    # `OUTCOME_RULES["驱动盘"]` 只认 `✔ 已调` / `✔ 主词条` ——
    # 那两条只在**调律**路径上。而实际一轮里做的是
    # **训练 + 换装**（`zzz_disc_train.py` + `zzz_plan.py --apply`），
    # 于是 `judge()` 返回 0，工具报「[!] 驱动盘这步没做成事」。
    #
    # 真机上那一轮：质量分 **18.5 → 21.0**，4 号位 Lv0 有效1.5 → Lv11 有效3.0
    # —— 明明做成了，却报「没做成事」。
    #
    # 那个假阴性会影响 `zzz_grind` 的收敛判断（`_noprog`），
    # 让「刷到毕业」的循环永远以为没进展。
    #
    # `zzz_disc_daily` 最后会打一行：`今日动作：训练、换装、回收`
    # —— 那才是通用信号。数里面**不含「失败/跳过」**的项。
    if label == "驱动盘":
        import re as _re
        _m = _re.search(r"今日动作：([^\n]*)", out)
        if _m:
            _acts = [x.strip() for x in _re.split(r"[、,]", _m.group(1))
                     if x.strip() and "失败" not in x and "跳过" not in x]
            if _acts:
                total += len(_acts)
                notes.extend(_acts)
    for rule in OUTCOME_RULES.get(label, []):
        # 三元素：(正则, 描述, 分组号) —— 从「强化 5 次」里取出 5
        if len(rule) == 3:
            pat, desc, grp = rule
        else:
            pat, desc = rule
            grp = 0
        if grp:
            nums = [int(x) for x in re.findall(pat, out) if str(x).isdigit()]
            n = sum(nums) if nums else 0
        else:
            n = len(re.findall(pat, out))
        if n:
            total += n
            notes.append(f"{desc}×{n}")
    return total, notes


def _farm_count_today() -> int:
    """今天已经刷过几次本。

    ## **读不了返回 -1，不是 0**（RT-08）

    原来是 `try: ... except: pass; return 0` —— 而
    「文件读不了」和「今天还没刷」在调用方看来一样，
    于是额度闸门静默失效，**同一天重复刷本**（多花 60~200 电）。

    现在 `-1` = 不知道。调用方要么当成「可能刷过」保守处理，要么报出来。
    """
    from core import farm_log as _fl
    n, why = _fl.count_today_safe()
    if why:
        print(f"  ⚠ {why}")
        print(f"     **不知道今天刷过没** —— 额度闸门按「可能刷过」处理")
    return n


def _farm_record(dungeon: str, times: int) -> None:
    """记一次刷本。用**共享模块**写，schema 只有一个来源。"""
    try:
        from core import farm_log as _fl
        _fl.append(dungeon=dungeon, times=times, ok=True, source="zzz_daily")
    except Exception as _e:
        print(f"  （记刷本日志失败：{_e}）")


def _cached_battery() -> int:
    """读缓存的电量，**不碰游戏**。没有/过期返回 -1。

    RT 实测：计划模式一次 `charge_now()` 要 48~85 秒，
    把「10 秒出计划」拖成 76.5 秒。计划模式只需要大概知道电量，用缓存就够。
    """
    try:
        import json as _j
        import time as _t
        from pathlib import Path as _P
        # **走共享实现**（BUG-131）。
        #
        # 原来这里自己解析 `ts`，格式写的是 `"%Y-%m-%dT%H:%M:%S"`（带 **T**），
        # 而 `zzz_resource.py` 写的是 `"%Y-%m-%d %H:%M:%S"`（**空格**）——
        # `strptime` 每次都抛 ValueError，被 `except` 吃掉返回 -1。
        # **缓存对它从来没生效过**，那个「2 小时过期」的检查是白写的。
        from core.state import read_resource_int as _rri
        return _rri("battery")
    except Exception:
        return -1


def charge_now() -> int:
    """读电量。走 zzz_resource --json，不再正则解析文本。"""
    from core.charge_plan import read_battery_via_cli
    return read_battery_via_cli(PY, str(HERE / "zzz_resource.py"), str(BASE))


def run_from_targets(agents: list[str], run_it: bool, max_n: int = 0) -> int:
    """按顺序逐个跑。返回失败个数。"""
    import subprocess
    if max_n > 0:
        agents = agents[:max_n]
    # **空名单不是成功**（BUG-141）。
    #
    # `targets.json` 的 note 原来写「留空 = 只扫描、只报告」——
    # 而实际是：打印「批量养成：0 个角色」，循环一次不跑，**exit 0**。
    # 既没扫也没报，却在退出码上说自己成功。
    #
    # 现在明确报出来，并给下一步该做什么。
    if not agents:
        print("=" * 62)
        print("✘ targets.json 里没有角色 —— `--from-targets` 不会做任何事")
        print("=" * 62)
        print("  要跑批量养成，先在 targets.json 里填上角色名：")
        print('      {"agents": ["佩洛伊斯", "丽娜"]}')
        print()
        print("  还不知道账号上有哪些角色？先扫一次：")
        print("      python tools/zzz_who.py --scan")
        print()
        print("  （想只看某个角色：python tools/zzz_daily.py <角色名>）")
        return 2
    print("=" * 62)
    print(f"批量养成：{len(agents)} 个角色")
    print("=" * 62)
    # **每个角色的失败要累计**（BUG-143，2026-11-29）。
    #
    # 原来只 `print(f"⚠ {a} 返回 {code}")` 然后**继续下一个**，
    # 函数末尾**无条件 `return 0`** ——
    # 于是 `--from-targets` **全部失败也 exit 0**。
    #
    # 这是最坏的一类 bug：`--from-targets` 是「下班前挂着跑」的用法，
    # 第二天早上看到 exit 0 会以为**都成功了**，实际一个都没跑成。
    failed: list[tuple[str, int]] = []
    for i, a in enumerate(agents, 1):
        print()
        print(f"[{i}/{len(agents)}] {a}")
        print("-" * 62)
        cmd = [PY, "-u", str(HERE / "zzz_daily.py"), a]
        if run_it:
            cmd.append("--run")
        # **批量入口也要 timeout**（BUG-173）。
        #
        # 这里故意**不 capture** —— 子进程的输出要直接给用户看。
        # 但没有 timeout 的话，一个卡死的子进程会让整批永远停在那里，
        # 而 `--from-targets` 是「下班前挂着跑」的用法，没人盯着。
        #
        # 7200 秒 = 2 小时，和单角色路径的默认值一致（`run()` 的 timeout）。
        try:
            r = subprocess.run(cmd, cwd=str(BASE), timeout=7200)
        except subprocess.TimeoutExpired:
            print(f"  ⚠ {a} 超过 2 小时没结束，已放弃它，继续下一个")
            failed.append((a, -1))          # -1 = 超时
            continue
        if r.returncode != 0:
            print(f"  ⚠ {a} 返回 {r.returncode}，继续下一个")
            failed.append((a, r.returncode))
    print()
    print("=" * 62)
    print("批量结束。看进度：python tools/zzz_who.py")
    print("=" * 62)
    # **有失败就不是成功**（BUG-143）。
    if failed:
        print(f"  ✘ {len(failed)}/{len(agents)} 个角色失败："
              + "、".join(f"{a}({c if c >= 0 else '超时'})" for a, c in failed))
        return 1
    return 0


def detect_needs_for_skip(agent: str) -> dict:
    """给「驱动盘要不要跳过」用的缺口判断。

    **单独包一层**，因为缺口分析那段的结果存在局部变量里，
    而驱动盘这一步在另一个分支内 —— 直接引用会 NameError。
    """
    from core.farm_gap import detect_needs
    return detect_needs(agent)


def _snap_all(agent: str) -> dict:
    """把各系统的当前状态抓一份快照，用于跑前/跑后对比。

    **读不到的写 None，不要写 0** —— 「0」和「没读到」混了会得出假结论。
    """
    snap = {}

    # 驱动盘 / 技能 / 角色等级 —— 都在 status_<角色>.json
    try:
        from zzz_disc_daily import read_status as _rs
        st = _rs(agent) or {}
        slots = st.get("slots") or []
        snap["驱动盘_蓝条"] = sum(x.get("blue") or 0 for x in slots) if slots else None
        # 主词条无效的位号价值按 0（硬门槛）
        snap["驱动盘_质量分"] = (round(sum(
            0.0 if x.get("main_verdict") == "bad" else (x.get("eff") or 0)
            for x in slots), 1) if slots else None)
        _sk = st.get("skills")
        if isinstance(_sk, dict) and _sk:
            _tot = 0
            for v in _sk.values():
                import re as _re
                _d = _re.sub(r"\D", "", str(v))
                _tot += int(_d[:2]) if len(_d) >= 2 else 0
            snap["技能_总等级"] = _tot
        else:
            snap["技能_总等级"] = None
        snap["角色等级"] = st.get("char_level") or None
    except Exception as _e:
        print(f"    （抓驱动盘/技能快照失败：{_e}）")

    # 核心技 —— costs 里还差多少
    try:
        from core.state import check_fresh as _cf
        from pathlib import Path as _P
        _cp = BASE / "state" / f"core_status_{agent}.json"
        if not _cp.exists():
            _cp = BASE / "state" / "core_status.json"
        if _cp.exists():
            import json as _j
            _cd = _j.loads(_cp.read_text(encoding="utf-8"))
            _cf(_cd, "core", f"核心技({agent})")
            _lack = 0
            for _k, _v in _cd.items():
                if _k.startswith("_") or not isinstance(_v, dict):
                    continue
                for _pair in (_v.get("costs") or []):
                    try:
                        _h, _n = int(_pair[0]), int(_pair[1])
                    except Exception:
                        continue
                    if _h < _n:
                        _lack += _n - _h
            snap["核心技_总缺口"] = _lack
        else:
            snap["核心技_总缺口"] = None
    except Exception:
        snap["核心技_总缺口"] = None

    # 音擎
    try:
        import json as _j2
        _wp = BASE / "state" / f"wengine_{agent}.json"
        if _wp.exists():
            _wd = _j2.loads(_wp.read_text(encoding="utf-8"))
            snap["音擎_等级"] = _wd.get("level") or _wd.get("等级")
        else:
            snap["音擎_等级"] = None
    except Exception:
        snap["音擎_等级"] = None

    # 材料库存
    try:
        from core import inventory as _inv
        _items = {k: v for k, v in _inv.snapshot().items() if k != "_ts"}
        snap["库存_种类"] = len(_items) if _items else None
        snap["库存_总数"] = (sum(int((v or {}).get("有", 0)) for v in _items.values())
                            if _items else None)
    except Exception:
        snap["库存_种类"] = None
        snap["库存_总数"] = None

    return snap


def _diff(before: dict, after: dict) -> list[tuple[str, object, object, str]]:
    """对比两份快照。**每项都返回，并标出它属于哪种情况**。

    ## 为什么改了（2026-11-30，真跑一轮之后）

    原来是「**只返回有变化的**」。于是没变化时返回空列表，调用方只能打一句：

        没有可对比的变化 —— 要么没做成事，要么两边都没读到

    **那句话把三件完全不同的事糊成一件：**

    | 真实情况 | 该怎么办 |
    |---|---|
    | 两边都读到了，值**没变** | **这是「没进展」** —— 该看是材料不够还是计划没算到 |
    | 有一边是 `None` | **读不到** —— 该修读取，不是修计划 |
    | 两边都 `None` | 同上 |

    **真跑那一轮就是第一种**（21.0 → 21.0，两边都读到了），
    而那句话让人以为「可能根本没读到」，方向完全错了。

    ## 现在的返回

    `[(key, before, after, status)]`，`status` 是：

    · `"变"`   —— 两边都读到，值变了
    · `"未变"` —— 两边都读到，值没变
    · `"读不到"` —— 至少一边是 None
    """
    out = []
    for k in before:
        b, a = before.get(k), after.get(k)
        if b is None or a is None:
            out.append((k, b, a, "读不到"))
        elif a != b:
            out.append((k, b, a, "变"))
        else:
            out.append((k, b, a, "未变"))
    return out


def _farm_cmd(dungeon: str, times: int, mission: str = "") -> list[str]:
    """副本名 → od_material_farm 参数。

    **实现统一在 `core/farm_cmd.py`** —— 这里只做转发。
    （原来这份判断在 `zzz_gap` 和这里各写了一遍，属于「同一知识两处维护」，
      而我这轮已经因为这类漂移踩了两次坑：属性表「感电/电击」、芯片副本名。）
    """
    from core.farm_cmd import farm_cmd
    full = farm_cmd(dungeon, times, run=True, mission=mission or "")
    # **剥掉解释器**（真机事故，2026-11-28）。
    #
    # `farm_cmd` 返回的是**完整命令行** `[python, script, args...]`
    # —— 因为 `zzz_gap` 那边是直接 `subprocess.run(cmd)`，需要解释器。
    #
    # 但这里是给 `run()` 用的，而 `run()` 自己会前置 `[PY, "-u"]`：
    #
    #     r = subprocess.run([PY, "-u"] + args, ...)
    #
    # 直接把整条命令塞进去就变成：
    #
    #     python.exe -u python.exe --patrol 机师与叛甲 ...
    #                    ^^^^^^^^^^ Python 把 exe 当脚本读
    #
    # 报错是 `SyntaxError: Non-UTF-8 code starting with '\x90'`
    # （0x90 是 exe 的填充字节），而且发生在 **0 秒内**。
    #
    # 后果：`zzz_daily --run` 的**刷本这一步从来没成功过** ——
    # 每次都 0 秒 NG，日志里只有一行被截断的 SyntaxError。
    # 真机跑一整轮电量和材料全白等。
    return full[1:]


def main() -> int:
    # **找不到 OneDragon 的 python 就别往下跑**（BUG-141，2026-11-29）。
    #
    # `PY` 是模块级常量 `PY = one_dragon_python()`，找不到时是**空串** ——
    # 而后面 `subprocess.run([PY, "-u", ...])` 会抛
    # `PermissionError: [WinError 5]` 或 `FileNotFoundError`，
    # **看不出是「没装 OneDragon」**。
    #
    # 这里提前拦：2 = 配置缺失，**配好环境重试有用**。
    if not PY:
        print("✘ 找不到 OneDragon 的 python.exe —— 这个工具跑不了")
        print("  修法（二选一）：")
        print("    ① 设环境变量 ZZZ_PYTHON 指向它的 python.exe")
        print('    ② 在 config.json 里写 "zzz_python": ".../.venv/Scripts/python.exe"')
        print("  查现状：python tools/check_config.py")
        return 2
    ap = _Parser(destructive=True)
    ap.add_argument("--from-targets", action="store_true",
                    help="按 targets.json 里的角色列表逐个跑（不用指定角色名）")
    ap.add_argument("--max", type=int, default=0,
                    help="配合 --from-targets：今天最多跑几个（0=全跑）")
    ap.add_argument("--force-unknown", action="store_true",
                    help="角色不在库里也继续（按强攻模板判定，可能不准）")
    ap.add_argument("agent", nargs="?",
                    help="角色名。用 --from-targets 时可以省略")
    # **材料转化默认开**（2026-12-01，用户定案的）。
    #
    # 用户原话：
    #   「这个转化的机制你可以查查，本质上就是个升级按钮但是换了个文案，
    #     看到了直接点就行了」
    #
    # `zzz_convert.py` 自己的 docstring 也写着：
    #   「这个按钮**只在材料不足时出现**。材料够时点进去什么都没有」
    #
    # **所以它不是危险批量操作** —— 材料够时它什么也不做，
    # 缺材料时那是升级的唯一路径。原来按 BUG-008 默认关掉是误判。
    # 注意：help 里不能有 `**`（TestHelpTextHasNoMarkdown 会拦）。
    ap.add_argument("--no-convert", action="store_true",
                    help="不做材料转化。默认会做 —— 它就是升级时那个"
                         "「转化获取」按钮，材料够时什么也不做")
    ap.add_argument("--convert", action="store_true",
                    help="（已废弃，保留只为兼容旧命令）现在默认就开")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--resume", action="store_true",
                    help="从上次中断的地方继续（读 state/run_checkpoint.json）")
    ap.add_argument("--focus-wait", type=float, default=300.0,
                    help="窗口失焦后等多少秒（默认 300），超时存断点退出")
    ap.add_argument("--no-farm", action="store_true")
    ap.add_argument("--again", action="store_true",
                    help="今天已经刷过也要再刷（电量回满了想继续刷时用）")
    ap.add_argument("--skip", default="", help="跳过的步骤，逗号分隔：wengine,level,skill,convert,core,disc,farm")
    ap.add_argument("--wengine-times", type=int, default=8, help="音擎批量轮数")
    ap.add_argument("--level-times", type=int, default=10, help="等级批量轮数")
    ap.add_argument("--need-skill", action="store_true", help="技能材料也不够")
    ap.add_argument("--need-core", action="store_true", help="核心技材料也不够")
    args = ap.parse_args()

    # --from-targets：从 targets.json 读角色列表批量跑
    if getattr(args, "from_targets", False):
        tj = BASE / "targets.json"
        if not tj.exists():
            # **`targets.json` 现在不进发布包也不进 git**（E26）——
            # 它是你自己的角色列表。干净克隆上就得到这里。
            print(f"✘ 还没有 {tj.name}")
            print(f"   它是你自己的角色列表（不发版、不提交）。建一个：")
            print(f"     copy targets.example.json targets.json")
            print(f'   然后改 agents：[\"你的角色名\"]')
            return 2
        try:
            d = json.loads(tj.read_text(encoding="utf-8"))
            agents = [x for x in (d.get("agents") or []) if isinstance(x, str)]
        except Exception as e:
            print(f"✘ 读不了 targets.json：{e}")
            return 2
        if not agents:
            # **空名单不是成功**（BUG-141）。
            #
            # 原来 `return 0` —— 于是 cron / 批量脚本看到「成功」，
            # 而实际上**一个角色都没跑**。`targets.json` 的 note
            # 也写着「留空 = 只扫描、只报告」，实现里既没扫也没报。
            print("✘ targets.json 里的 agents 是空的 —— 没有角色要养")
            print("   填上角色名，例如：{\"agents\": [\"佩洛伊斯\"]}")
            print()
            print("   还不知道账号上有哪些角色？先扫一次：")
            print("       python tools/zzz_who.py --scan")
            return 2
        return run_from_targets(agents, args.run, getattr(args, "max", 0))

    if not args.agent:
        print("✘ 没指定角色。两种用法：")
        print("   python tools/zzz_daily.py 佩洛伊斯 --run")
        print("   python tools/zzz_daily.py --from-targets --run")
        return 2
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

    # **校验 --skip 的键**（BUG-058）。
    #
    # 键是英文的（wengine/level/skill/core/disc/farm），
    # 但原来不校验：写 `--skip 驱动盘` 也能过，然后
    # `if "disc" not in skip` 仍为真 —— **一步都没跳过，而且没有任何提示**。
    #
    # 用户以为跳过了驱动盘，实际照跑。
    #
    # `convert` 是 2026-12-01 补的 —— 原来「材料转化」借用 `skill`，
    # 于是 `--skip skill` 会把它和「技能升级」一起跳过（两个不相干的步骤）。
    _VALID_SKIP = {"wengine", "level", "skill", "convert", "core", "disc", "farm"}
    skip = {s.strip() for s in args.skip.split(",") if s.strip()}
    _bad = skip - _VALID_SKIP
    if _bad:
        print(f"  ✘ --skip 里有认不出的键：{sorted(_bad)}")
        print(f"     可用的：{sorted(_VALID_SKIP)}")
        print(f"     （用英文键，不是中文步骤名）")
        return 9   # 参数写错 = 9（BUG-220），不是「配置缺失」的 2
    if args.skip:
        print(f"  将跳过：{sorted(skip)}")

    print(f"养成总控：{args.agent}")
    print(f"{'执行' if args.run else '计划'}模式")

    # ---------- ①②③ 盘点 / 缺口 / 电量（真跑时才读游戏）----------
    battery = -1
    gap_plan = None
    slots_now = []
    # ============================================================
    # **计划模式也要给缺口 + 电量规划**（2026-11-30，真跑一轮发现的）
    # ============================================================
    #
    # 原来整段缺口分析包在 `if args.run:` 里 —— 于是 `zzz_daily 佩洛伊斯`
    # （计划模式）只印出一串步骤名：
    #
    #     --- 刷本 --- [计划] 缓存电量 83（可能过期，真跑会重读）
    #     --- 音擎养成 --- [计划] zzz_wengine.py
    #     --- 驱动盘 --- [计划] zzz_disc_daily 佩洛伊斯 --no-farm
    #
    # **「今天该刷哪个本、几次、花多少电、升哪个位号」一个都没有。**
    #
    # 而计划模式的全部价值就是「花电量之前让你看一眼」——
    # 看不到具体计划，它等于不存在。
    #
    # 现在：计划模式用**缓存电量**跑同一份缺口分析，并明确标注
    # 「缓存电量可能过期」。
    if not args.run:
        print("\n--- 缺口 + 电量规划（计划模式，用缓存电量）---")
        try:
            from core.farm_gap import detect_needs as _dneed0
            from core.farm_gap import plan as _fgap0, report as _frep0
            from core.charge_plan import report as _crep0

            # **直接读 JSON，不走 `read_status()`**（2026-12-01 修的第二个回归）。
            #
            # `zzz_disc_daily.read_status()` 里有一句：
            #
            #     if not OFFLINE:
            #         ok, out = run("zzz_status.py", [agent, "--json"], 1800)
            #
            # 而 `zzz_daily` 的计划模式**不是 OFFLINE** —— 于是它跑了
            # `zzz_status`，**读游戏 411 秒**。
            #
            # 实测：`zzz_daily 凯撒` 计划模式 474 秒，其中 `read_status` 一个人
            # 就 411.9 秒，其余全部瞬间。
            #
            # **计划模式的契约是「1 秒，不碰游戏」** —— 所以这里直接读文件。
            # 文件不存在 / 读不了，就明说「没盘点过」，不让后面拿空数据算计划。
            import json as _j0
            _p0 = BASE / "state" / f"status_{args.agent}.json"
            if not _p0.exists():
                print(f"  ⚠ 没有 {_p0.name} —— 还没盘点过这个角色。")
                print(f"     先跑：python tools/zzz_status.py {args.agent} --json")
                print("     （我只读缓存，不会自己去读游戏）")
                _st0 = {}
            else:
                try:
                    _st0 = _j0.loads(_p0.read_text(encoding="utf-8"))
                except Exception as _e:
                    print(f"  ⚠ {_p0.name} 读不了：{_e}")
                    _st0 = {}
                else:
                    _ts = _st0.get("_ts") or ""
                    if _ts:
                        print(f"  状态快照：{_ts}")
            _sl0 = _st0.get("slots") or []
            # **计划模式必须用缓存，不能用 `charge_now()`**（2026-12-01 修的回归）。
            #
            # `charge_now()` 会起子进程跑 `zzz_resource.py` —— **那个要读游戏**，
            # 实测 2~10 分钟。而计划模式的契约是「**1 秒，不碰游戏**」。
            #
            # 我把这段加进去时用了 `charge_now()`，于是
            # `zzz_daily 凯撒`（计划模式）跑了 10 分钟还没出来。
            # **这是我自己引入的回归** —— 用户会以为整个工具卡死了。
            _b0 = _cached_battery()
            if _b0 is None or _b0 < 0:
                print("  ⚠ 电量读不到 —— 下面的计划只按缺口算，不含电量约束")
                _b0 = 240
            else:
                print(f"  缓存电量 {_b0}/240（可能过期，真跑会重读）")

            _n0 = _dneed0(args.agent)
            if _n0["detail"]:
                print("  **这个角色实际缺什么**（读 state 判断）：")
                for _d in _n0["detail"][:4]:
                    print(f"    · {_d}")

            for line in _crep0(max(_b0, 0)).splitlines():
                print(f"  {line}")

            _g0 = _fgap0(
                args.agent,
                [{"slot": x.get("slot"), "set": x.get("set"),
                  "main": x.get("main"), "eff": x.get("eff")} for x in _sl0],
                max(_b0, 0),
                need_skill=args.need_skill or _n0["skill"],
                need_core=args.need_core or _n0["core"])
            for line in _frep0(_g0).splitlines():
                print(f"  {line}")
        except Exception as _e:
            print(f"  （计划模式的缺口分析跳过：{_e}）")

    if args.run:
        print("\n--- 盘点 ---")
        ok, out = run("状态", [str(HERE / "zzz_status.py"), args.agent,
                            "--json"], 1800)
        st_p = BASE / "state" / f"status_{args.agent}.json"

        # **盘点失败 / 快照无效就必须停**（D5）。
        #
        # 原来这里：
        #   · `ok`（子进程返回码）**从来没看过**
        #   · `_valid` **从来没看过**
        #   · `except Exception: pass` 把一切吞掉
        #
        # 于是「6 个位号只读到 1 个」的快照照样拿去做决策 ——
        # 而这是**会花电量和材料**的那条路。实测下游会：
        #   · 当全新角色算 5480 电
        #   · 排 5 轮刷本
        #
        # 现在：读不了 / 标记无效，直接 exit 8（读不到数据）。
        if not ok:
            print()
            print(f"  ✘ 盘点失败（zzz_status 返回 {out!r}），不敢拿它做决策")
            print(f"     先手动跑一次：python tools/zzz_status.py {args.agent} --json")
            return 8
        if st_p.exists():
            try:
                st = json.loads(st_p.read_text(encoding="utf-8"))
            except Exception as _e:
                print()
                print(f"  ✘ 状态快照读不了（{_e}），不敢拿它做决策")
                return 8
            if st.get("_valid") is False:
                _n = st.get("_slots_read", len(st.get("slots") or []))
                print()
                print(f"  ✘ 状态快照**无效**：只读到 {_n}/6 个位号")
                print(f"     拿它算缺口会把电量花在错的目标上。")
                print(f"     先重跑：python tools/zzz_status.py {args.agent} --json")
                return 8
            slots_now = st.get("slots") or []
            print(f"  有效副词条 {st.get('blue_total', '?')} 条，"
                  f"质量分 {st.get('total', '?')}")
        battery = charge_now()
        print(f"  电量 {battery}/240")

        # **跑之前先拍一张快照**（BUG-068 相关）。
        #
        # 收尾那段用 `_snap_before` 和 `_snap_after` 对比「本轮变化」，
        # 但 `_snap_before` **从来没被赋值过** —— 于是那个 try 每次都走 except，
        # 打印「（全系统对比跳过：name '_snap_before' is not defined）」。
        #
        # 也就是说：**「本轮变化（全部系统）」这个功能从未工作过**，
        # 而且因为包在 try 里，谁也没发现。
        try:
            _snap_before = _snap_all(args.agent)
            _nb = sum(1 for v in _snap_before.values() if v is not None)
            print(f"  已记录跑前快照（{_nb}/{len(_snap_before)} 项可读）")
        except Exception as _e:
            _snap_before = {}
            print(f"  （跑前快照失败：{_e}）")

        # ============================================================
        # **跑之前读一次真实的「养成材料明细」**（2026-12-01）
        # ============================================================
        #
        # 游戏里那张表写得很清楚（所需 / 已有 / 仍需，带材料名），
        # **是判断「材料够不够」的唯一准确来源。**
        #
        # 而在此之前 `farm_gap` 用的是 `materials.json` 的手写公式 +
        # `state/inventory.json`（实测 0.2 KB，基本是空的）——
        # 于是技能/核心技永远报「材料不足」。
        #
        # 读它要碰游戏（导航进养成指南、点面板、滚下去），
        # **所以只在 `--run` 时读**；计划模式读缓存（见 `material_detail`）。
        try:
            from core import material_detail as _md0
            from zzz_guide import (open_guide as _og0,
                                   select_agent as _sa0,
                                   switch_to_detail as _sd0,
                                   read_detail_all as _rd0)
            _vs0 = ui.vs if 'ui' in dir() else None
            _ui0 = ui if 'ui' in dir() else None
            if _ui0 is None:
                # 新开一个 Ui（盘点阶段可能已经建过，这里兜底）
                from core import Input as _I0, Ui as _U0, Vision as _V0
                _ui0 = _U0(_V0(), _I0())
            # **用 `read_detail_all` 而不是 `read_detail`**：
            # 明细页一屏只放 1~2 节（升级&晋升 / 技能升级 / …），
            # 不滚动只能读到第一节 —— 那技能/核心技的缺口就永远看不到。
            # `read_detail_all` 内部自己滚动并合并，代价是慢一些。
            if _og0(_ui0) and _sa0(_ui0, args.agent) and _sd0(_ui0):
                _det = _rd0(_ui0)
                if _det.get("分节"):
                    _mp = _md0.save(args.agent, _det)
                    _nsec = len(_det["分节"])
                    _nmat = sum(len(x.get("材料") or [])
                                for x in _det["分节"])
                    print(f"  已读养成材料明细：{_nsec} 个分节 / {_nmat} 种材料"
                          f" -> {_mp.relative_to(BASE)}")
                else:
                    print("  读了材料明细但一个分节都没解析出来（界面可能变了）")
            else:
                print("  读材料明细失败（导航/滚动没到位），下面用 state 兜底")
        except Exception as _e:
            print(f"  读材料明细异常（{type(_e).__name__}: {_e}），用 state 兜底")

        print("\n--- 缺口 + 电量规划 ---")
        try:
            from core.charge_plan import report as _crep
            for line in _crep(max(battery, 0)).splitlines():
                print(f"  {line}")
            from core.farm_gap import plan as _fgap, report as _frep
            from core.farm_gap import detect_needs as _dneed
            _slots = [{"slot": x.get("slot"), "set": x.get("set"),
                       "main": x.get("main"), "eff": x.get("eff")}
                      for x in slots_now]

            # **自动判缺什么，不靠 CLI 开关**（2026-11-30，真跑一轮发现的）。
            #
            # 原来只传 `args.need_skill` / `args.need_core`，而那两个是**默认 False
            # 的开关**。于是默认路径下计划里**一条材料都没有** —— 真跑那轮：
            #
            #     缺口 + 电量规划：
            #       驱动盘：高塔与巨炮 ×1（60 电）  机师与叛甲 ×1（60 电）
            #     （没有一条材料）
            #     然后 音擎/等级/技能/核心技 四个全 NG，全是材料不足
            #
            # **电量全砸在盘上，另外四个系统没饭吃。**
            #
            # 现在：读 `state/` 里的实际数据判断（`detect_needs`），
            # **CLI 开关只用来「强制认为缺」，不用来「才能认为缺」**。
            _need = _dneed(args.agent)
            _ns = args.need_skill or _need["skill"]
            _nc = args.need_core or _need["core"]
            if _need["detail"]:
                print("  **这个角色实际缺什么**（读 state 判断，不用开关）：")
                for _d in _need["detail"][:4]:
                    print(f"    · {_d}")

            gap_plan = _fgap(args.agent, _slots, max(battery, 0),
                             need_skill=_ns, need_core=_nc)
            for line in _frep(gap_plan).splitlines():
                print(f"  {line}")
        except Exception as e:
            print(f"  （缺口分析跳过：{e}）")

    # 「没做成事」的计数：用来决定退出码（BUG-087）
    _noprog = {"steps": 0, "tried": 0}
    steps = [
        # **顺序按用户的养成观定**（2026-12-01，用户原话）：
        #
        # **材料转化必须是第一步**（2026-12-02 第 0 步实测出来的）。
        #
        # ## 原来的顺序是错的
        #
        #     第 1 步  角色等级    <- 需要认证章
        #     第 3 步  材料转化    <- 认证章从这里来
        #
        # **等级那步永远在「材料还没转化」的时候跑** -> 永远缺材料 -> 永远升不动。
        #
        # 实测（凯撒 Lv.40，2026-12-01 23:59）：
        #
        #     zzz_level.py up --agent 凯撒 --auto --times 1
        #     -> 职级晋升：认证章不足 2/10，且找不到「转化获取」
        #     -> 完成，升级 0 次
        #
        # **「认证章不足 2/10」说明是真缺，不是读错。**
        # 而 `zzz_level.py` 单独跑时**没有转化那一步** ——
        # 靠它自己永远过不去这个坎。
        #
        # ## 为什么这条比「顺序好看」重要
        #
        # 用户朋友的评价是「不会升级技能和天赋和驱动盘」。
        # 而「升级」卡在材料上，**材料转化排在升级后面** ——
        # 顺序不改，跑一百轮也升不动。
        #
        # **材料转化 = 升级时那个「转化获取」按钮**（2026-12-01）。
        # 默认跑，`--no-convert` 才跳过。
        #
        # key 用 `convert`，不能借 `skill`（2026-12-01 修的）——
        # 借了会让 `--skip skill` 把「技能升级」一起跳掉。
        ("材料转化", "convert",
         [str(HERE / "zzz_convert.py"), "--all", "--agent", args.agent,
          "--confirm"]
         if not args.no_convert else None, 1800),
        # **顺序按用户的养成观定**（2026-12-01，用户原话）：
        #   「应该是先从等级到武器到技能到核心技能最后才是驱动盘，
        #     而且驱动盘这种词条随机得每天刷，
        #     驱动盘都是慢慢刷得慢慢养的，把前面的基础打好才去搞驱动盘」
        #
        # 所以：**等级 -> 武器(音擎) -> 技能 -> 核心技 -> 驱动盘**。
        #
        # 原来是「音擎 -> 等级」，反了 —— 而等级是**一切的地基**
        # （等级不够，技能/核心技的等级上限都卡着）。
        ("角色等级", "level", [str(HERE / "zzz_level.py"), "up",
                            "--agent", args.agent, "--auto", "--times",
                            str(args.level_times)], 4800),
        # 2026-11-24 改成 auto：指名角色 → 判断该装哪块 → 换装 → 升满
        # 原来的 up --lowest 只升当前装备的，不会换装
        ("音擎养成", "wengine", [str(HERE / "zzz_wengine.py"), "auto",
                              "--agent", args.agent, "--times",
                              str(args.wengine_times)], 4800),
        ("技能升级", "skill", [str(HERE / "zzz_skill.py"), "upgrade",
                            "--agent", args.agent], 2400),
        # 2026-11-24 补：核心技之前漏在步骤外，但 --skip 里却列了 core
        # 2026-11-26 改：以前调 read（只读不升），文档却写「读取/升级」。
        # 现在 zzz_core.py 真有了 upgrade 子命令，改成真升。
        ("核心技", "core", [str(HERE / "zzz_core.py"), "upgrade",
                          "--agent", args.agent, "--times", "1"], 2400),
        # 升完再读一次，把 A~F 状态写进 state/core_status.json
        ("核心技读取", "core_read", [str(HERE / "zzz_core.py"), "read",
                              "--agent", args.agent], 1800),
        # 驱动盘那步挪到刷本之后（见下），这样刷到的盘当轮就能处理，
        # 而且一轮只训一次盘。
    ]

    # 断点续跑：读上次没做完的步骤
    _done_before = []
    if getattr(args, "resume", False):
        try:
            from core import pause as _pause
            _ck = _pause.load(args.agent)
            if _ck:
                _done_before = list(_ck.get("done") or [])
                print(f"\n从断点续跑：已完成 {len(_done_before)} 步 {_done_before}")
                print(f"  剩余 {len(_ck.get('pending') or [])} 步")
        except Exception as _e:
            print(f"\n⚠ 读断点失败：{_e}，从头跑")

    # ---- 刷本：**放在最前**（2026-11-25 用户要求）----
    # 刷本是唯一的资源获取步骤（花电量，掉盘/掉材料）。
    # 放最后的话，前面所有升级步骤只能吃仓库剩的，吃不到当天新刷的。
    if "farm" not in skip and not args.no_farm:
        # **计划模式不读游戏**（RT-REPORT N-4 / N-5）。
        #
        # 原来这里无条件 `charge_now()` —— 它要起一个子进程跑
        # `zzz_resource.py`，实测一次 48~85 秒。
        # 于是「计划模式 10 秒出结果」实测是 **76.5–440.7 秒**（7.6–44 倍），
        # 而且计划模式还会因为这次读盘写出 `resource_cache.json`。
        #
        # 计划模式只需要「知道要不要刷」，不需要精确电量：
        # 有缓存就用缓存（标注可能过期），没有就说「真跑时才读」。
        if args.run:
            n = charge_now()
            print(f"\n--- 刷本 --- 电量 {n}")
        else:
            n = _cached_battery()
            if n >= 0:
                print(f"\n--- 刷本 --- [计划] 缓存电量 {n}（可能过期，真跑会重读）")
            else:
                print("\n--- 刷本 --- [计划] 不读游戏（电量未知，加 --run 才读）")
        # **今天已经刷过就不再刷**（BUG-091）。
        #
        # 原来完全不记「刷过没」—— `zzz_daily --run` 一天跑两次就刷两次，
        # 第二天的电量被提前烧掉。而这是「每日养成」工具，
        # 每天的额度应该只花一次。
        #
        # 加 `--again` 可以强制再刷（电量回满了想继续刷就用它）。
        #
        # **不能拿 `n = -1` 当「跳过」标记**（真机实测，2026-11-28）。
        #
        # 原来：
        #
        #     if 今天已刷:  n = -1
        #     if n >= FARM_COST: 刷
        #     else: print(f"电量 {n} < {FARM_COST}，跳过刷本")
        #
        # 于是真机上打出这一对：
        #
        #     --- 刷本 --- 电量 260
        #       今天已经刷过 1 次了 —— 跳过（要再刷加 --again）
        #       电量 -1 < 60，跳过刷本        <- 电量明明是 260
        #
        # **原因是「今天已刷」，报的却是「电量不足」** —— 而且 `-1`
        # 正是 BUG-018 说的那个「读不到电量」的哨兵值被当真值用。
        # 用户看到「电量 -1」只会以为电池读坏了。
        #
        # 现在用**显式的跳过原因**，不再伪造电量。
        _already = _farm_count_today()
        _skip_farm = ""
        if args.run and _already and not getattr(args, "again", False):
            _skip_farm = f"今天已经刷过 {_already} 次（要再刷加 --again）"
            print(f"  {_skip_farm} —— 跳过")
        elif args.run and n < 0:
            # n < 0 是「读不到电量」的哨兵，**不能**拿去和成本比
            _skip_farm = f"读不到电量（n={n}）"
            print(f"  ⚠ {_skip_farm} —— 跳过刷本，先跑 zzz_status 或 zzz_resource")
        elif args.run and n < FARM_COST:
            _skip_farm = f"电量 {n} < {FARM_COST}"
        if args.run and not _skip_farm:
            # 2026-11-24 合并：od_farm.py 的独有参数已并进 od_material_farm.py，
            # 两个总控统一走同一个刷本入口，避免行为不一致。
            # 用缺口计划选副本（不是写死拂晓行纪）
            dungeon = "机师与叛甲"
            times = 1
            # **先看材料，再看盘**（2026-12-01，修「计划与执行脱节」）。
            #
            # 原来这里只读 `gap_plan["farms"]` —— 而那是**驱动盘**的清单。
            # 材料缺口在 `gap_plan["materials"]` 里，**这段代码从来没看过它**。
            #
            # 于是真跑那一轮：计划排出「盘 60 + 技能 100 + 核心技 40」，
            # 实际只刷了盘 —— **用户定的优先级（等级→武器→技能→核心技→盘）白定了。**
            #
            # 现在：**材料优先**（`plan()` 已经按优先级排好顺序了），
            # 材料清单空了才轮到盘。
            _chosen = None
            if gap_plan and gap_plan.get("materials"):
                _m0 = gap_plan["materials"][0]
                _chosen = (_m0.get("kind"), int(_m0.get("times") or 1), "材料")
            elif gap_plan and gap_plan.get("farms"):
                _f0 = gap_plan["farms"][0]
                _chosen = (_f0.get("dungeon"), int(_f0.get("times") or 1), "驱动盘")
            if _chosen:
                dungeon, times, _kind = _chosen
                print(f"    按缺口选（{_kind}）：{dungeon} × {times}")
            # **按副本名路由参数** —— 原来一律 `--patrol`，
            # 只能刷区域巡防；芯片/认证章/高维数据/周本全都刷不了。
            # **传 --again**：额度已经在本函数上面查过了（`_already`），
            # 而 `od_material_farm` 自己也有一道闸门（E31）。
            # 不传的话会因为「今天已刷」被自己拦下来。
            # **子副本名缺失时别让整轮崩掉**（同 zzz_gap）。
            try:
                _fcmd = _farm_cmd(dungeon, times)
            except ValueError as _fe:
                print(f"  ✘ 跳过刷本「{dungeon}」×{times}：{str(_fe).splitlines()[0]}")
                print(f"     这是**数据缺失**（不知道具体是哪个副本），不是刷本失败。")
                _fcmd = None
            _ok_farm = (run("刷本", _fcmd + ["--again"], 3600)
                        if _fcmd else (False, ""))
            if _ok_farm[0]:
                # **不在这里记账**（E31）：`od_material_farm` 刷成功后会自己记。
                # 两边都记会双计 —— 那样「今天刷了几次」直接翻倍，
                # 额度闸门就变成「第二次就拦住」了。
                pass
            # 2026-11-24 修：zzz_mark.py 点的是仓库底部弃置按钮（已失效，是灰的）。
            # 改走实测可用的链路：升级→判定→标记(R键)→拆解。
            # 刷本拿到素材后再转化一次（材料可双向转化，缺什么补什么）
            # BUG-008：会消耗低阶材料，不加 --convert 就跳过
            if args.convert:
                run("刷后转化",
                    [str(HERE / "zzz_convert.py"), "--all", "--confirm"], 1800)
            else:
                print("  [跳过] 刷后转化（会消耗低阶材料，加 --convert 才做）")
        elif not args.run:
            print("  [计划] 电量够就刷本 → 标记弃置 → 拆解")
        else:
            # 走到这里一定是因为上面设了 `_skip_farm` —— 把它原样报出来，
            # 不要再用「电量不足」这个固定说法（那会撒谎）。
            print(f"  {_skip_farm or '跳过刷本'}")


    for label, key, cmd, timeout in steps:
        if key in skip:
            print(f"\n--- {label} --- 跳过")
            continue
        if cmd is None:
            # 步骤表用 None 表示「本次不跑」（比如没加 --convert 的材料转化）。
            # 必须先判掉 —— 下面会 cmd[0] 取文件名、还会 run(label, cmd, ...)。
            print(f"\n--- {label} --- 跳过（本次未启用）")
            # **「材料转化」跳过了要说清代价**（2026-12-01，用户确认这是真问题）。
            #
            # 用户实测：技能永远「材料不足」。而材料转化是唯一能当天补上的
            # 办法，它却默认关 —— 而原来只打一句「本次未启用」，
            # **看不出这是个开关，也看不出不开的代价。**
            if label == "材料转化":
                print("      （你加了 --no-convert 才跳过）")
                print("      它是升级时那个「转化获取」按钮 ——")
                print("      材料够时什么也不做，缺材料时那是唯一能当天补上的路。")
                print("      **默认是开的。**")
            continue
        if label in _done_before:
            print(f"\n--- {label} --- 断点里已完成，跳过")
            continue
        if not args.run:
            print(f"\n--- {label} --- [计划] {' '.join(cmd[0].split(chr(92))[-1:])}")
            continue

        # **失焦不等于失败** —— 用户可能只是切去看个消息。
        # 等他切回来，从这个步骤重跑（不是从整轮重跑）。
        _attempt = 0
        while True:
            _attempt += 1
            try:
                ok, out = run(label, cmd, timeout)
                break
            except Exception as _e:
                _ename = type(_e).__name__
                if "FocusLost" not in _ename and "FocusLost" not in str(_e):
                    raise
                try:
                    from core import pause as _pause
                    from core import focus as _focus
                    import live as _live
                    _w = _live.find_window()
                    _hwnd = _w.get("hwnd") if _w else 0
                    if not _pause.on_focus_lost(_hwnd, args.focus_wait, label):
                        raise
                except Exception:
                    print(f"  窗口没回来，存断点退出")
                    from core import pause as _pause
                    _pause.save(args.agent, _done_before, 
                                [x[0] for x in steps if x[0] not in _done_before
                                 and x[0] != label] + [label], "FocusLost")
                    return 6
                if _attempt >= 3:
                    print(f"  {label} 试了 {_attempt} 次还是失焦，跳过")
                    break

        n, notes = judge(label, out)
        # **记下「没做成事」的次数**（BUG-087）—— 以前这个 n 只用来打印，
        # 退出码永远是 0，上层完全看不出来。
        if n == 0:
            _noprog["steps"] += 1
        _noprog["tried"] += 1

        # 每步成功就落盘断点 —— 这样硬 Ctrl+C（甚至关窗口）也不丢进度。
        # 只在内存里记的话，中断处理里拿不到 main() 的局部变量。
        if ok:
            _done_before.append(label)
            try:
                from core import pause as _pause
                _pend = [x[0] for x in steps if x[0] not in _done_before]
                if "farm" not in skip:
                    _pend.append("刷本")
                    _pend.append("驱动盘")
                _pause.save(args.agent, _done_before, _pend, "进行中")
            except Exception:
                pass
        if n == 0:
            why = ""
            for kw in ("材料不足", "打不开", "选不中", "不在 disc_meta", "找不到"):
                if kw in out:
                    why = kw
                    break
            print("    [!] 没做成事" + (f"（{why}）" if why else "（可能材料/资源不足）"))
        else:
            print(f"    [OK] 实际完成：{'  '.join(notes)}")

    # ---- 驱动盘：刷本之后统一处理一次 ----
    # 内含：盘点 → 缺口 → 调律 → 训练（带初始判定+止损）→ 换装 → 回收
    # 只训一次，且处理的是「刚刷到的盘 + 已有的盘」
    # **基础没打好就不进这一步**（2026-12-01，用户规则 + 实测代价）
    #
    # 用户原话：「还有驱动盘如果前面那些基础没打好就先别刷」
    #
    # 上一轮真跑：计划层已经说「基础没打好就别刷盘」，
    # **但执行层这一步照跑了 858 秒**，最后报「驱动盘这步没做成事」。
    # **计划说别做、执行层还是要做 —— 脱节的第二个实例。**
    _basics_missing = []
    try:
        _nd = detect_needs_for_skip(args.agent)
        for _k, _zh in (("level", "角色等级"), ("_wengine", "音擎"),
                        ("skill", "技能"), ("core", "核心技")):
            if _nd.get(_k) is True:
                _basics_missing.append(_zh)
    except Exception:
        pass
    if _basics_missing:
        _miss = " / ".join(_basics_missing)
        print(f"\n--- 驱动盘 --- 跳过：基础还没打好（{_miss} 还有缺口）")
        print("     先把等级/音擎/技能/核心技补上 —— 盘是词条随机的，"
              "得慢慢刷，不该抢基础的电量")

    if "disc" not in skip and not _basics_missing:
        if args.run:
            ok, out = run("驱动盘", [str(HERE / "zzz_disc_daily.py"), args.agent,
                                     "--run", "--no-farm"], 5400)
            n, notes = judge("驱动盘", out)
            if n == 0:
                _noprog["steps"] += 1
            _noprog["tried"] += 1
            if n == 0:
                print("    [!] 驱动盘这步没做成事")
            else:
                print(f"    [OK] 实际完成：{'  '.join(notes)}")
        else:
            print(f"\n--- 驱动盘 --- [计划] zzz_disc_daily {args.agent} --no-farm")

    # 收尾：记账 + 汇报
    if args.run:
        # **对比全部系统，不只驱动盘。**
        # 以前只报 蓝条/质量分，其他六个系统的成果全丢 —— 用户看不出进度。
        try:
            _after = _snap_all(args.agent)
            _chg = _diff(_snap_before, _after)
            print("\n=== 本轮变化（全部系统）===")

            _changed = [x for x in _chg if x[3] == "变"]
            _same = [x for x in _chg if x[3] == "未变"]
            _unread = [x for x in _chg if x[3] == "读不到"]

            if _changed:
                print("  【变了】")
                for _k, _b, _a, _ in _changed:
                    print(f"    {_k:<14} {_b} → {_a}")
            if _same:
                print("  【没变 —— 两边都读到了，只是值一样】")
                for _k, _b, _a, _ in _same:
                    print(f"    {_k:<14} {_b} → {_a}")
            if _unread:
                print("  【读不到 —— 至少一边没数据，这几项**不能拿来判断进展**】")
                for _k, _b, _a, _ in _unread:
                    print(f"    {_k:<14} {_b} → {_a}")

            if not _changed:
                print()
                if _same and not _unread:
                    print("  **全部读到了，但一项都没变** —— 这不是「没读到」，")
                    print("  是这一轮真的没推进（材料不够 / 计划没算到该刷什么）。")
                elif _unread and not _same:
                    print("  **一项都没读到** —— 优先查读取，不是查计划。")
            if _snap_before.get("材料库存_总数") is not None:
                from core import inventory as _iv
                _ag = _iv.age_hours()
                if _ag is not None and _ag > 48:
                    print(f"  ⚠ 材料库存是 {_ag:.0f} 小时前的记录，可能已经不准")
        except Exception as _e:
            print(f"  （全系统对比跳过：{_e}）")

        try:
            from zzz_disc_daily import read_status, append_progress
            st2 = read_status(args.agent)
            sl2 = st2.get("slots") or []
            blue2 = sum(x.get("blue") or 0 for x in sl2)
            total2 = round(sum(x.get("eff") or 0 for x in sl2), 1)
            blue0 = sum(x.get("blue") or 0 for x in slots_now)
            total0 = round(sum(x.get("eff") or 0 for x in slots_now), 1)
            append_progress({
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "agent": args.agent,
                "蓝条": blue2, "质量分": total2,
                "动作": ["daily"],
                "位号": [{"slot": x.get("slot"), "set": x.get("set"),
                          "eff": x.get("eff"), "blue": x.get("blue")}
                         for x in sl2],
            })
            print(f"\n=== 今日成果 ===")
            # **说清基线是什么**（真机实测暴露的混淆）。
            #
            # 真机那一轮同时打了两块数字：
            #
            #     === 本轮变化（全部系统）===
            #       驱动盘_质量分  18.5 → 21.0        <- 跑前快照 → 跑后
            #     === 今日成果 ===
            #       质量分        20.5 → 21.0         <- 今天第一次记录 → 现在
            #
            # **两个 18.5 / 20.5 都是真的，但基线不同**，而且原来一个字
            # 都没解释。用户会以为其中一个算错了。
            #
            # 上面那块是「本次跑前 → 跑后」，下面这块是「今天最早一条记录 → 现在」。
            print(f"  （基线＝今天最早一条记录，不是本次跑前；"
                  f"本次进程内的变化看上面「本轮变化」）")
            print(f"  有效副词条 {blue0} → {blue2}（{blue2 - blue0:+d}）")
            print(f"  质量分     {total0} → {total2}（{total2 - total0:+.1f}）")
            print(f"  距小毕业 28 还差 {round(28 - total2, 1)}")
            # **不在这里发飞书**（BUG-193）。
            #
            # 飞书是**个人通讯工具，不是项目功能**；`tools/feishu.py`
            # 也不在发布集里（`audit_release.MUST_NOT` 列着它）——
            # 干净副本上这段永远跑不到，等于半截功能。
            #
            # 要看今天涨了多少就 `python tools/zzz_who.py <角色> --history`，
            # 读的是 `state/disc_progress.json`，稳定契约。
        except Exception as e:
            print(f"  （记账/汇报跳过：{e}）")

    # 收尾：体检
    if args.run:
        run("体检", [str(HERE / "zzz_status.py"), args.agent, "--json"], 1800)
        print("\n" + "=" * 50)
        print("全部步骤完成")
    # **真跑模式下，一步都没做成 -> 退出码 1**（BUG-087）。
    #
    # 原来无条件 return 0：哪怕每个步骤都打印「[!] 没做成事」，
    # 退出码也是 0（成功）—— 上层完全看不出来。
    #
    # 只在「**所有**步骤都没做成」时返 1：一步跳过、其他步骤有进展，
    # 仍是成功的一天。
    if args.run and _noprog["tried"] and _noprog["steps"] == _noprog["tried"]:
        print(f"  退出码 1：{_noprog['tried']} 个步骤全都「没做成事」")
        return 1
    # **正常收尾要清断点**（RT-10）。
    # 原来 `pause.clear()` 全仓零调用 —— 断点永久有效，
    # 下次 --resume 会把全部步骤当「已完成」跳过然后返回 0。
    # （日期校验是第二道闸，两道都要有。）
    if args.run:
        try:
            from core import pause as _pause_clr
            _pause_clr.clear()
        except Exception:
            pass
    return 0




def _rotate_state() -> None:
    """跑完顺手把 state/ 里的流水文件轮转一下（2026-11-30）。

    `feishu_outbox.jsonl` 实测能长到 773 KB —— 比所有代码文件都大，
    而 `audit_ship` 会把 `state/` 复制到临时目录，越拖越慢。
    **静默失败** —— 清理不该让主流程挂。
    """
    try:
        from core import rotate
        rotate.run_rotation(verbose=False)
    except Exception:
        pass

if __name__ == "__main__":
    # Ctrl+C 不等于丢工作 —— 存个断点，下次 --resume 接着跑。
    # 以前的版本直接死，做到一半的步骤全丢，而且不知道该从哪接。
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print()
        print("=" * 60)
        print("⏹  中断了（Ctrl+C）")
        print("=" * 60)
        try:
            from core import pause as _pause
            _agent = ""
            # 从 argv 里猜角色名（第一个不像参数的）
            import sys as _s
            for _a in _s.argv[1:]:
                if not _a.startswith("-"):
                    _agent = _a
                    break
            # **这里原来写的是 `pause`，而作用域里只有 `_pause`**（RT-10）——\n            # NameError 被外层 except 吞掉，只打印「存断点失败」。\n            # 而且 `_ck` 本身没被用到：断点是在步骤循环里存的。\n            _ck = _pause.CKPT if hasattr(_pause, "CKPT") else None
            print(f"  已完成的步骤不会重跑 —— 断点存在 state/run_checkpoint.json")
            print(f"  续跑：python tools/zzz_daily.py {_agent} --run --resume")
            print()
            print("  （如果你是在跑完整流程前中断的，没有断点文件，直接重跑即可）")
        except Exception as _e:
            print(f"  （存断点失败：{_e}）")
        sys.exit(130)                    # 130 = SIGINT 的约定退出码
