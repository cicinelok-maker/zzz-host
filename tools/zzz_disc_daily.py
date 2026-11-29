"""驱动盘每日养成 —— 为「长期每日」设计，不是一次性。

## 用户要求（2026-11-24）

「我打算驱动盘就是每天这样的长期养成，知道吧？不是一次性的。
就是能不能根据这样来优化整个驱动盘呢？」

## 和一次性流程的区别

一次性：刷本 → 判定 → 换装 → 结束

长期每日：
    ① 盘点现状（6 位号 + 有效词条 + 与目标差距）
    ② 库存评估（仓库候选按「当前值+升级潜力」排序）
    ③ 花电量（刷本出盘，按缺口选副本）
    ④ 训练（升最有潜力的 N 块，不是全升）
    ⑤ 换装（训练后重新算，更优才换）
    ⑥ 调律（母盘补缺口位号）
    ⑦ 弃置拆解（全歪的回收母盘）
    ⑧ 记账（写 progress.json，看趋势）
    ⑨ 今日成果（涨了多少）

**⑥⑦ 的顺序是「先调律后拆解」**（BUG-191）。这份文档原来写的是
「⑥ 拆解 ⑦ 调律」，而**代码一直是调律在前** —— 文档和代码说了两件事，
且说了很久。

为什么代码是这个顺序：调律要花母盘（一次定向 = 6 个），而
**今天能用的母盘是进入工具时就有的**；拆解回收的母盘要**下一轮**才用得上。

## 关键设计

**每天只做「有意义的量」**
- 训练上限 `--train-n`（默认 3 块），不是把所有盘都升满
- 电量花到快见底就停（留 20 点缓冲）
- 刷本次数按电量算，不硬冲

**优先做「收益最高的那一件事」**
不是固定顺序，而是每轮算：
- 有高潜力盘待训练 → 训练
- 训练后比当前装备好 → 换装
- 有全歪盘 → 弃置拆解
- 有母盘且有空位/弱位号 → 调律
- 电量够且候选都不行 → 刷本

**记账看趋势**
每次跑完写一条 `progress.json`：
    {日期, 有效词条, 质量分, 6位号明细, 今日动作, 今日增量}
一周后能看出「每天涨多少」「卡在哪」。

## 用法

    python tools/zzz_disc_daily.py 佩洛伊斯              # 盘点+出计划
    python tools/zzz_disc_daily.py 佩洛伊斯 --run        # 真跑
    python tools/zzz_disc_daily.py 佩洛伊斯 --run --train-n 5
    python tools/zzz_disc_daily.py 佩洛伊斯 --report     # 看趋势
"""
from __future__ import annotations

import argparse
from core.cli import Parser as _Parser  # noqa: E402  —— 参数错误 exit 9（BUG-220）
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))

from core.game_cfg import DEFAULT_AGENT, COST_PATROL  # noqa: E402


from core.paths import one_dragon_python, one_dragon_env
PY = one_dragon_python()
ENV = one_dragon_env()
PROGRESS = BASE / "state" / "disc_progress.json"
META = HERE / "disc_meta.json"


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

OFFLINE = False     # --offline 时置 True：只读缓存，不碰游戏


def run(script: str, args: list[str], timeout: int = 3600) -> tuple[bool, str]:
    import os
    env = dict(os.environ)
    env.update(ENV)
    try:
        r = subprocess.run([PY, "-u", str(HERE / script)] + args,
                           cwd=str(BASE), env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        return r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return False, "超时"
    except OSError as e:
        # **`PY` 是空串时抛 WinError 87**（RT-03）。
        # `subprocess.run([""])` 在 Windows 上是 OSError 而不是 ValueError，
        # 而上面只 catch 了 TimeoutExpired —— 于是崩在任何配置提示之前。
        if not PY:
            return False, ("没找到 OneDragon 的 python —— 先跑 "
                           "`python tools/check_config.py` 看怎么配")
        return False, f"启动子进程失败（{type(e).__name__}: {e}）"


def _cached_int(key: str) -> int:
    """读 `state/resource_cache.json` 里的整数。**太旧/没有一律 -1（未知）**。

    ## 原来完全不看 `ts`（BUG-131）

    ```python
    d = json.loads(p.read_text(...))
    return int(d.get(key)) if ... else -1
    ```

    于是 **22 小时前**的电量被当成现在的 —— 而 `--offline` 的计划
    （「今天电量够不够刷」）就建立在这个假数字上。

    现在走 `core.state.read_resource_int`，它**先判年龄**（默认 2 小时），
    过期就返回 -1（未知），不会是 0（那会让「今天不刷」看起来像真结论）。
    """
    from core.state import read_resource_int
    return read_resource_int(key)


def _age_text(agent: str) -> str:
    """status 文件是多久以前的。"""
    import time
    p = BASE / "state" / f"status_{agent}.json"
    if not p.exists():
        return "从没盘点过"
    sec = time.time() - p.stat().st_mtime
    if sec < 60:
        return f"{sec:.0f} 秒前"
    if sec < 3600:
        return f"{sec / 60:.0f} 分钟前"
    if sec < 86400:
        return f"{sec / 3600:.1f} 小时前"
    return f"{sec / 86400:.1f} 天前"


def offline_banner(agent: str) -> None:
    """离线模式横幅：把「数据多旧 / 什么不知道」说清楚。"""
    age = _age_text(agent)
    stale = "（可能已不准，建议刷新）" if "小时" in age or "天" in age else ""
    print()
    print("┌" + "─" * 60)
    print("│ 离线模式：只读缓存，没碰游戏")
    print(f"│ 状态：{age}{stale}")
    if _cached_int("battery") < 0:
        print("│ ⚠ 电量未知 —— 下面不会算电量预算")
        print("│   要知道：python tools/zzz_resource.py check")
    else:
        print(f"│ 电量：{_cached_int('battery')}（缓存）")
    if _cached_int("mother") < 0:
        print("│ ⚠ 母盘未知 —— 下面不会算能不能调律")
    else:
        print(f"│ 母盘：{_cached_int('mother')}（缓存）")
    print("└" + "─" * 60)


def read_status(agent: str) -> dict:
    """读 status 的 json。OFFLINE 时只读缓存，不跑 zzz_status。

    ## **返回值可能是「读失败」，不能当成「一切正常」**（BUG-085）

    原来是这样：

    ```python
    ok, out = run("zzz_status.py", [agent, "--json"], 1800)   # ← ok 被丢掉
    ...
    return json.loads(...)      # 不管命令成没成，读到啥就是啥
    return {}                   # 没文件 → 空字典
    ```

    两个后果：
    · `zzz_status` **失败**时（游戏没开、OCR 挂了），照样去读**上一次**的文件 ——
      旧数据被当成当前数据，而且**一句话都不说**
    · 文件不存在时返回 `{}`，调用方 `st.get("slots") or []` 得到空列表，
      于是「读不到」和「这个角色没装盘」长得一模一样（和 BUG-130 同源）

    现在每一种失败都明确打出来。
    """
    ok = True
    if not OFFLINE:
        ok, out = run("zzz_status.py", [agent, "--json"], 1800)
    p = BASE / "state" / f"status_{agent}.json"
    if not p.exists():
        print(f"  ⚠ 没有 {p.name} —— 状态数据缺失（先跑 zzz_status.py {agent}）")
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  ⚠ {p.name} 读不了：{e}")
        return {}
    if not ok:
        print(f"  ⚠ zzz_status 这次**失败了**，下面用的是上一次的旧数据")
    if d.get("_valid") is False:
        print(f"  ⚠ 这份快照无效（只读到 {d.get('_slots_read', 0)}/6 个位号），"
              f"total=0 可能是读取失败而不是真的没盘")
    return d


def read_mother() -> int:
    """读母盘数。走 zzz_resource --json。OFFLINE 时读缓存，返回 -1 表示未知。"""
    if OFFLINE:
        return _cached_int("mother")
    from core.charge_plan import read_battery_via_cli
    ok, out = run("zzz_resource.py", ["check", "--json"], 1200)
    import json as _j
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith('{"ok"'):
            try:
                d = _j.loads(line)
                v = (d.get("data") or {}).get("mother_discs")
                return int(v) if isinstance(v, int) and v >= 0 else -1
            except Exception:
                pass
    return -1


def read_battery() -> int:
    """读电量。OFFLINE 时读缓存，返回 -1 表示未知（**不是 0**）。"""
    if OFFLINE:
        return _cached_int("battery")
    from core.charge_plan import read_battery_via_cli
    return read_battery_via_cli(PY, str(HERE / "zzz_resource.py"), str(BASE))


# 角色配置统一从 core.agent_cfg 取（带职业模板回退）。
# 别再在这里写一个同名函数 —— 会遮蔽真正的实现。
from core.agent_cfg import cfg_of  # noqa: E402


def grade(total: float) -> tuple[str, float]:
    """离小毕业还差多少。"""
    from core.disc_cfg import THRESHOLDS
    target = THRESHOLDS["graduation"]
    return ("已达成" if total >= target else "未达成"), round(target - total, 1)


def load_progress() -> list:
    """读养成历史。

    ## 坏文件不能静默当空（BUG-067）

    原来是：
    ```python
    try:
        return json.loads(...)
    except Exception:
        return []          # ← 半截 JSON 被当成「没有历史」
    ```

    于是「文件被写到一半就中断」= **整个养成历史凭空消失**，
    而且没有任何输出。用户只会觉得「进度怎么没了」。

    现在：非空但读不了 → **先改名备份**（`.corrupt`），再报出来，然后按空继续。
    备份是关键 —— 至少要让人能手工抢救。
    """
    if not PROGRESS.exists():
        return []
    txt = PROGRESS.read_text(encoding="utf-8", errors="replace")
    if not txt.strip():
        return []
    try:
        d = json.loads(txt)
        return d if isinstance(d, list) else []
    except Exception as e:
        bak = PROGRESS.with_name(PROGRESS.name + ".corrupt")
        moved = False
        try:
            PROGRESS.replace(bak)
            moved = True
        except Exception:
            pass
        print(f"  ⚠ {PROGRESS.name} 读不了（{e}）")
        if moved:
            print(f"     已备份成 {bak.name}（{len(txt)} 字节），本次按空历史继续")
            print(f"     抢救办法：手工修好后改名回 {PROGRESS.name}")
        else:
            print(f"     备份失败，文件 {len(txt)} 字节仍在原处")
        return []


def today_tuned(agent: str) -> set[int]:
    """**今天已经调律过的位号**（BUG-246）。

    ## 为什么需要

    全库原来没有任何「今天做过没有」的判据 —— 「今天」只出现在
    help 文案和注释里。后果是：**同一天连跑两次 `zzz_disc_daily`，
    第二次照样给出同样的 targets**，于是：

    · **重复定向调律**：一次定向 = **6 母盘**，而母盘很稀缺
    · 拆解那步还会把「手动弃置」的盘一起拆掉（不可逆）

    审计实测：连跑两次，两次都给同样的 targets。

    ## 判据

    `disc_progress.json` 每条记录带 `调律位号`（本次调过哪些位号）。
    这里只取**今天**、**这个角色**的那些位号，按并集返回。

    「今天」用记录里 `ts` 的**日期部分**比 —— 不引入时区换算，
    因为 `ts` 是本地时间写的，同一天比同一天。
    """
    today = time.strftime("%Y-%m-%d")
    out: set[int] = set()
    for r in load_progress():
        if not isinstance(r, dict):
            continue
        if r.get("agent") != agent:
            continue
        ts = str(r.get("ts") or "")
        if not ts.startswith(today):
            continue
        for x in (r.get("调律位号") or []):
            try:
                out.add(int(x))
            except (TypeError, ValueError):
                continue
    return out


def append_progress(rec: dict) -> None:
    """追加一条养成记录。

    ## **读-改-写必须加锁**（BUG-245）

    原来三步分开：

        data = load_progress()          # ① 读
        data.append(rec)                # ② 改
        _atomic.write_json(...)         # ③ 写

    单运行没事，但这份文件有**多个天然写入者**：
    `zzz_disc_daily` 每天一条、`zzz_grind` 每轮跑一次 daily、`daily.ps1` 定时跑。
    两个进程交错：

        A 读 [1..100]
        B 读 [1..100]        <- 都看到 100 条
        A 写 [1..100, A]
        B 写 [1..100, B]     <- **A 那条没了**

    审计实测：双进程各 append 400 次，最后只有 **80 条**（丢 90%）。

    现在整个「读 → 改 → 写」包在 `read_modify_write_json` 里，
    跨进程互斥（锁文件 `disc_progress.json.lock`）。
    """
    from core import atomic as _atomic

    def _fn(data):
        # `load_progress()` 的返回值可能是 list（正常）；
        # 拿到别的形态时**重建**而不是崩 —— 那说明文件被人改坏了，
        # 而 `load_progress()` 已经把坏文件备份成 `.corrupt`。
        if not isinstance(data, list):
            data = []
        data.append(rec)

    # **原子写**（BUG-064 / BUG-067）由 `write_json` 负责：
    # 写一半被杀就变半截 JSON，而 `load_progress()` 原来会静默当空 ——
    # 整个历史凭空消失。
    _atomic.read_modify_write_json(PROGRESS, _fn, default=[])


def show_report() -> int:
    data = load_progress()
    if not data:
        print("还没有记录。跑一次 `zzz_disc_daily.py <角色> --run` 就会开始记。")
        return 0
    print(f"{'日期':<20}{'有效条':>7}{'质量分':>8}{'增量':>7}  动作")
    print("-" * 70)
    prev = None
    for r in data:
        inc = "" if prev is None else f"{r['质量分'] - prev:+.1f}"
        print(f"{r['ts']:<20}{r['蓝条']:>7}{r['质量分']:>8}{inc:>7}  "
              f"{','.join(r.get('动作') or []) or '-'}")
        prev = r["质量分"]
    if len(data) >= 2:
        first, last = data[0]["质量分"], data[-1]["质量分"]
        days = len({r["ts"][:10] for r in data})
        print(f"\n共 {days} 天，{first} → {last}（{last - first:+.1f}）")
        if days > 1:
            print(f"平均每天 {(last - first) / (days - 1):+.2f} 分")
    return 0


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
    ap.add_argument("--force-unknown", action="store_true",
                    help="角色不在库里也继续（按强攻模板判定，可能不准）")
    ap.add_argument("agent", nargs="?", default=DEFAULT_AGENT)
    ap.add_argument("--run", action="store_true", help="真跑（默认只出计划）")
    ap.add_argument("--no-farm", action="store_true",
                    help="跳过刷本（由外层总编排统一刷）")
    ap.add_argument("--train-n", type=int, default=3, help="每天最多训练几块盘")
    ap.add_argument("--batch-n", type=int, default=2, help="每天最多刷几次本")
    ap.add_argument("--offline", action="store_true",
                    help="只读缓存不碰游戏（秒出，数据可能过期）")
    ap.add_argument("--report", action="store_true", help="看历史趋势")
    ap.add_argument("--keep-battery", type=int, default=20, help="留多少电量不用")
    ap.add_argument("--need-skill", action="store_true", help="技能材料也不够")
    ap.add_argument("--need-core", action="store_true", help="核心技材料也不够")
    args = ap.parse_args()

    global OFFLINE
    OFFLINE = bool(getattr(args, "offline", False))

    # **`--offline` 和 `--run` 不能一起用**（BUG-223）。
    #
    # `--offline` 的契约是「只读缓存，数据可能过期」；`--run` 的契约是
    # 「真的动游戏」。合在一起就是**拿过期的输入做不可逆的事**。
    #
    # 原来没有任何检查：`if not args.run: return 0` 之后直接进真跑，
    # 一眼都不看 `OFFLINE`。于是 `--offline --run` 用几小时前的电量/状态
    # 去决定「今天该刷什么、该调哪块盘」。
    #
    # 这是**参数组合写错**，不是配置缺失 —— 用 `core.cli` 的 9（BUG-220）。
    if OFFLINE and getattr(args, "run", False):
        print("✘ --offline 和 --run 不能一起用")
        print("  --offline 只读缓存（数据可能过期），--run 会真的动游戏。")
        print("  两个一起 = 拿过期数据做不可逆的事。")
        print()
        print("  想先看计划：  zzz_disc_daily.py <角色> --offline")
        print("  想真跑：      zzz_disc_daily.py <角色> --run")
        return 9
    if OFFLINE:
        offline_banner(args.agent)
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


    if args.report:
        return show_report()

    print("=" * 64)
    print(f"驱动盘每日养成：{args.agent}")
    print("=" * 64)

    # ---- ① 盘点 ----
    st = read_status(args.agent)
    slots = st.get("slots") or []
    blue = sum(s.get("blue") or 0 for s in slots)
    total = round(sum(s.get("eff") or 0 for s in slots), 1)
    occupied = len([s for s in slots if s.get("set")])
    _unread = st.get("unread") or []
    print(f"\n① 盘点")
    print(f"   位号 {occupied}/6　有效副词条 {blue} 条　质量分 {total}")
    for s in slots:
        _slot = s.get("slot")
        if _slot in _unread:
            print(f"     {_slot}号位 ⚠ 读取失败（不是空位，重跑一次）")
            continue
        print(f"     {_slot}号位 {s.get('set') or '空':<8} Lv{s.get('level') or 0:<2} "
              f"有效 {s.get('eff') or 0}　蓝{s.get('blue') or 0}")
    if _unread:
        print(f"\n   ⚠ {len(_unread)} 个位号读取失败：{_unread}")
        print(f"     下面的数字和建议都不准，先重跑：")
        print(f"       python tools/zzz_status.py {args.agent} --json")
    g, gap = grade(total)
    print(f"   目标 28 条（口径B）→ {g}，还差 {gap}")

    actions = []
    # **本次调过哪些位号**（BUG-246）。放函数级而不是 if 块里 ——
    # 记账那段在块外，要保证变量一定存在（原来靠 `in dir()` 兜底，那是坏味道）。
    _tuned_now: list[int] = []

    # ---- ② 库存评估 ----
    print(f"\n② 库存评估（按潜力排序）")
    cfg = cfg_of(args.agent)
    main_set = cfg.get("四件套", "")
    print(f"   本套：{main_set}")
    print(f"   （详细候选扫描要跑 zzz_disc_v2，这里只给结论）")

    # ---- ③ 电量 ----
    battery = read_battery()
    print(f"\n③ 电量规划")
    # battery == -1 表示「未知」（离线且没缓存）。**不能让哨兵值进算术** ——
    # 那样会算出「距满 241 点」「够刷 -1 次」这种鬼话。
    if battery < 0:
        print("   电量未知 —— 离线模式且没有缓存")
        print("   要算电量预算：python tools/zzz_resource.py check")
        can_farm = False
    else:
        from core.charge_plan import report as _creport
        for line in _creport(battery).splitlines():
            print(f"   {line}")
        can_farm = battery >= COST_PATROL + args.keep_battery

    # 按缺口算今天该刷哪个本
    print(f"\n③b 按缺口分配")
    if battery < 0:
        print("   跳过（电量未知，算不出能刷几次）")
        print("   先跑：python tools/zzz_resource.py check")
    else:
        from core.farm_gap import plan as _fplan, report as _freport
        _slots = [{"slot": s.get("slot"), "set": s.get("set"),
                   "main": s.get("main"), "eff": s.get("eff")} for s in slots]
        _fp = _fplan(args.agent, _slots, battery,
                     need_skill=args.need_skill, need_core=args.need_core)
        for line in _freport(_fp).splitlines():
            print(f"   {line}")

    # ---- 决策：优先做收益最高的事 ----
    print(f"\n④ 今日动作建议")
    plan = []
    # 用缺口分析（含主词条判定），不是只看有效值
    _bad_main = [s["slot"] for s in slots
                 if s.get("main_verdict") == "bad"]
    _unknown = [s["slot"] for s in slots
                if s.get("main_verdict") == "unknown"]
    # 空位要排除「读失败」的（否则会去补一个本来不空的位号）
    empty = [s for s in slots
             if not s.get("set") and (s.get("slot") not in _unread)]
    weak = [s for s in slots
            if s.get("main_verdict") != "bad"
            and (s.get("eff") or 0) < 2.0 and s.get("set")]

    if _bad_main:
        plan.append(f"★ 先把 {_bad_main} 号位的主词条换对"
                    f"（优先级最高，一块盘就 +30% 乘区）")
    if _unknown:
        plan.append(f"  {_unknown} 号位主词条读不到，先查清楚")
    if empty:
        plan.append(f"补齐空位 {[s['slot'] for s in empty]}（调律或换装）")
    if weak:
        plan.append(f"训练弱位号 {[s['slot'] for s in weak]}（有效<2.0）")
    if args.no_farm:
        plan.append("刷本由外层总编排统一做（--no-farm）")
        can_farm = False
    if can_farm:
        plan.append(f"刷本 {min(args.batch_n, (battery - args.keep_battery) // COST_PATROL)} 次出盘")
    plan.append("弃置全歪盘 → 拆解 → 攒母盘")

    # 调律：用 tune_plan 算「这个位号值不值得花母盘」
    from core.tune_plan import plan_tune
    _mother = read_mother()          # 母盘数
    _tune = plan_tune(slots, max(_mother, 0))
    if _tune["targets"]:
        plan.append(f"调律 {len(_tune['targets'])} 个位号"
                    f"（{[t['slot'] for t in _tune['targets']]}）"
                    f"　母盘 {_mother}")
    else:
        plan.append(f"不调律（{_tune['verdict']}）")

    for i, p in enumerate(plan, 1):
        print(f"   {i}. {p}")

    if _unread:
        print(f"\n   ⚠ 先解决读取失败再动游戏（否则会基于错数据操作）")
        return 2

    if not args.run:
        print(f"\n（计划模式。加 --run 真跑）")
        return 0

    # ---- 真跑 ----
    import os
    os.environ.update(ENV)
    print(f"\n⑤ 执行")

    if can_farm:
        n = min(args.batch_n, (battery - args.keep_battery) // COST_PATROL)
        print(f"   刷本 {n} 次…")
        # 关键：--patrol 要传**副本名**（机师与叛甲/高塔与巨炮），
        # 不是套装名（拂晓行纪）。传错套装名会静默失败、电量一点不扣。
        # 优先用按缺口算出来的副本
        dungeon = "机师与叛甲"
        if _fp.get("farms"):
            dungeon = _fp["farms"][0]["dungeon"]
        # **`dungeons` 从来没定义过**（BUG-068）—— 这行会在刷本时 NameError。
        # 候选来自 `_fp["farms"]`（缺口计划里算出来的副本列表）。
        print(f"   副本：{dungeon}（{len(_fp.get('farms') or [])} 个候选）")
        ok, out = run("od_material_farm.py",
                      ["--patrol", dungeon, "--times", str(n), "--run"], 5400)
        if "挑战完成" not in out:
            print("   ⚠ 刷本可能没真跑（没看到「挑战完成」）")
        actions.append("刷本" if ok else "刷本失败")

    # **`--train-n` 以前只改文案，不改行为**（BUG-057）。
    #
    # 原来这里打印「训练潜力最高的 N 块」，但下面那条命令**一个块数都没传**，
    # 于是 N 改多少都是训练全部位号。参数在说谎。
    #
    # 现在真的传 `--limit`。措辞也改准：`--limit` 是按**位号顺序**数 N 块，
    # 不是「按潜力排前 N」—— 那需要评分，这里没有。
    print(f"   训练最多 {args.train_n} 块…")
    ok, out = run("zzz_disc_train.py",
                  [args.agent, "--train", "--max-steps", "6",
                   "--limit", str(args.train_n)], 3600)
    actions.append("训练" if ok else "训练失败")

    print(f"   换装决策…")
    ok, out = run("zzz_plan.py", [args.agent, "--apply"], 3000)
    actions.append("换装" if ok else "换装跳过")

    # 调律（母盘够 + 有目标时才跑）
    if _tune["targets"]:
        # 关键：套装要用 zzz_plan 算出来的「目标套装」，不是「当前套装」。
        # 4 号位当前可能是拂晓、但目标应该是啄木鸟（凑 4+2 的副套）。
        # 用错套装 = 6 个母盘白花。
        _plan_sets = {}
        _pp = BASE / "state" / "plan.json"
        if _pp.exists():
            try:
                import json as _j
                _pd = _j.loads(_pp.read_text(encoding="utf-8"))
                # **`plan.json` 要校验是哪个角色的**（BUG-253）。
                #
                # 它是 `zzz_plan <某个角色>` 的**输出**，`_pd["agent"]` 记着
                # 那份方案是为谁算的。而这里原来**直接拿 `plan` 里的套装名**用 ——
                # 换角色跑时读到的是**上一个角色的方案**。
                #
                # 后果：`用错套装 = 6 个母盘白花`（下一行注释就写着这句）。
                _pd_agent = (_pd.get("agent") or "").strip()
                if _pd_agent and _pd_agent != agent:
                    print(f"   ⚠ plan.json 是「{_pd_agent}」的方案，"
                          f"不是「{agent}」的 —— 不用它的套装")
                    print(f"     要重新出方案：python tools/zzz_plan.py {agent}")
                else:
                    for _it in (_pd.get("plan") or []):
                        if _it.get("slot") and _it.get("set"):
                            _plan_sets[int(_it["slot"])] = _it["set"]
                    print(f"   目标套装（来自 zzz_plan）：{_plan_sets}")
            except Exception as _e:
                print(f"   ⚠ 读 plan.json 失败：{_e}，退回当前套装")

        # **今天已经调过哪些位号**（BUG-246）。
        #
        # 放在循环外面算一次 —— 循环里每次读 `disc_progress.json`
        # 是浪费，而且中途自己 append 的记录会让判断变复杂。
        _tuned_today = today_tuned(args.agent)
        if _tuned_today:
            print(f"   （今天已调过 {sorted(_tuned_today)} 号位，会跳过）")
        for _t in _tune["targets"]:
            _slot = _t["slot"]
            # **今天已经调过这个位号就跳过**（BUG-246）。
            #
            # 一次定向 = 6 母盘，而同一天连跑两次 daily 时，
            # 第二次的 `_t['reason']` 是拿**上一次之后**的快照算的 ——
            # 大多会给出同一个建议位号，于是白花 6 个母盘。
            if _slot in _tuned_today:
                print(f"   {_slot}号位：**今天已经调过**，跳过（避免白花母盘）")
                continue
            _cur = next((x.get("set") for x in slots if x.get("slot") == _slot), "")
            # **`_cfg` 是 `cfg` 的笔误**（BUG-068）—— 调律那段会 NameError。
            # `cfg = cfg_of(args.agent)` 在上面（读角色配装）。
            _want = _plan_sets.get(_slot) or _cur or cfg.get("四件套") or ""
            if not _want:
                print(f"   {_slot}号位：不知道要哪个套装，跳过调律")
                continue
            if _cur and _cur != _want:
                print(f"   {_slot}号位：当前 {_cur}，目标 {_want} "
                      f"→ 调「{_want}」")
            print(f"   调律 {_want} {_slot}号位（{_t['reason'][:30]}）…")
            ok_t, out_t = run("zzz_tune.py",
                              [_want, "--slot", str(_slot), "--times", "1"],
                              3600)
            # **看退出码，不看输出里的字**（BUG-234）。
            #
            # 原来：
            #
            #     if "调律获得" in out_t or "定向" in out_t:
            #
            # 两个条件**都恒为真**：
            #
            # · `zzz_tune` **失败**时打印
            #   `✖ 点了「调律[5]区×01」但没看到「调律获得」` ——
            #   **失败文案把成功关键词复述了一遍**，子串匹配照样命中
            # · `"定向"` 更不用说：`--slot` 那条路径必然打印「定向 N 号位 ✔」
            #
            # 于是「调律失败了」被记成「✔ 已调」，还会接着去校验主词条 ——
            # 拿一份没变的快照做决策。
            #
            # `zzz_tune` 的退出码是准的：成功 0、没等到结果 7（见其 `main()`）。
            if ok_t:
                # **记下来**：下一轮/晚上的重跑要能看到「今天调过这个位号」（BUG-246）
                _tuned_now.append(_slot)
                # **定向只定位置，主词条是随机的**（用户 2026-11-25 指出）。
                # 一次定向 = 6 母盘，出来主词条错了就是白花。
                # 所以调完必须重新读一遍，确认主词条对这个角色有用。
                print(f"      ✔ 已调（校验主词条…）")
                try:
                    _st_after = read_status(args.agent)
                    _sl = next((x for x in (_st_after.get("slots") or [])
                                if x.get("slot") == _slot), None)
                    if _sl:
                        _mv = _sl.get("main_verdict") or "?"
                        _mn = _sl.get("main") or "?"
                        if _mv == "bad":
                            print(f"      ✘ 主词条无效：{_mn}")
                            print(f"        **这次定向白花了** —— 位置对了但主词条随机，"
                                  f"出来是这个角色用不上的")
                            print(f"        （定向只保证位置，不保证主词条）")
                            actions.append(f"调律{_slot}号位主词条无效")
                        else:
                            print(f"      ✔ 主词条 {_mn}（{_mv}）可用")
                except Exception as _e:
                    print(f"      ⚠ 校验主词条失败：{_e}（可能读取超时，不下结论）")
            else:
                print(f"      ⚠ 没看到产出，可能母盘不足或界面不对")

    print(f"   训盘并回收（判废→拆解）…")
    ok, out = run("zzz_disc_cycle.py",
                  [args.agent, "--train", "--recycle"], 3600)
    actions.append("回收" if ok else "回收跳过")

    # ---- ⑧ 记账 ----
    st2 = read_status(args.agent)
    slots2 = st2.get("slots") or []
    blue2 = sum(s.get("blue") or 0 for s in slots2)
    total2 = round(sum(s.get("eff") or 0 for s in slots2), 1)
    rec = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "agent": args.agent,
        "蓝条": blue2,
        "质量分": total2,
        "动作": actions,
        # **今天调过的位号** —— `today_tuned()` 靠它判重（BUG-246）。
        # 放在记录里而不是单独一个文件：历史记录本来就有日期，
        # 跨天自然失效，不需要额外清理。
        "调律位号": list(_tuned_now),
        "位号": [{"slot": s["slot"], "set": s.get("set"),
                  "eff": s.get("eff"), "blue": s.get("blue")} for s in slots2],
    }
    append_progress(rec)

    print(f"\n⑨ 今日成果")
    print(f"   有效副词条 {blue} → {blue2}（{blue2 - blue:+d}）")
    print(f"   质量分 {total} → {total2}（{total2 - total:+.1f}）")
    print(f"   已记入 {PROGRESS.name}")

    # **不在这里发飞书**（BUG-193）。
    #
    # 这一段原来 `run("feishu.py", ...)` 发一条个人日报。两层问题：
    #
    # 1  `tools/feishu.py` **不在发布集里**（`audit_release.MUST_NOT` 列着它）——
    #    干净副本上这段永远跑不到，等于半截功能
    # 2  就算文件在也**不该缝进来**：飞书是**个人通讯工具，不是项目功能**。
    #    发布出去的东西不该知道某个人的 webhook 长什么样
    #
    # 要日报就在外面自己包一层：读 `state/disc_progress.json` 发出去。
    # 那个文件是稳定契约，比把推送逻辑写死在养成流程里可靠得多。

    # **有动作失败就不能返回 0**（BUG-087）。
    #
    # 原来这里无条件 `return 0` —— 哪怕 `actions` 里全是
    # 「刷本失败 / 训练失败」，退出码也是 0（成功）。
    # 而 `zzz_daily`、`zzz_grind`、cron 脚本都按这个码决定「今天成没成」，
    # 于是**失败的一轮被记成成功，第二天照常继续**。
    #
    # 「换装跳过」不算失败（那是按设计跳过的）。
    _failed = [a for a in actions if "失败" in a]
    if _failed:
        print(f"\n  退出码 1：{len(_failed)} 个动作失败 -> {'、'.join(_failed)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
