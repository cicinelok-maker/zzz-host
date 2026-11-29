"""读取角色状态的唯一入口（读不到时给清晰提示）。

## 为什么需要

分析类工具（check_42 / gap_analysis / selfcheck / explain_crit）各自写：
```python
st = json.loads((BASE / "state" / f"status_{AGENT}.json").read_text(...))
```
换一个没读过的角色时报：
```
FileNotFoundError: [Errno 2] No such file or directory: '.../status_安比.json'
```

用户看到 traceback 不知道下一步干什么。

## 统一入口

```python
from core.state import load_status, load_meta
st = load_status("安比")     # 没有就提示 + 退出码 2
cfg = load_meta("安比")      # 同上
```

同时把「用哪个角色」也统一：环境变量 `ZZZ_AGENT`，
没设就用 `DEFAULT_AGENT`。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
STATE = BASE / "state"


def current_agent(default: str = "") -> str:
    """当前操作的角色：环境变量 ZZZ_AGENT > default > DEFAULT_AGENT。"""
    if os.environ.get("ZZZ_AGENT"):
        return os.environ["ZZZ_AGENT"]
    if default:
        return default
    from core.game_cfg import DEFAULT_AGENT
    return DEFAULT_AGENT


def _hint(agent: str, what: str) -> None:
    print(f"还没有「{agent}」的{what}。先跑：")
    print(f"  python tools/zzz_status.py {agent} --json")


# 读取方**必须**看到的字段（RT-REPORT N-3 的契约）。
REQUIRED_STATUS_KEYS = ("total", "slots", "blue_total")


def validate_status(d: dict) -> list[str]:
    """**写前自检** —— 返回问题列表，空列表 = 合格（E13）。

    ## 为什么写端也要查

    `check_status_schema` 只在**读**的时候用。而「写端只写 5 个字段、
    读端读 8 个」这种事，**读端只能事后发现**：
    文件已经写坏了，用户要等到下次读才发现，而且看到的是
    「未盘点」这种误导性的提示。

    写之前查一遍，问题当场暴露在产生它的地方。

    除了必填键，还查几条「形状」：
    · `slots` 必须是 list（不是 dict/None）
    · `total` 必须是数字
    · `_slots_read` 要是 int（如果给了）
    """
    why: list[str] = []
    miss = [k for k in REQUIRED_STATUS_KEYS if k not in d]
    if miss:
        why.append(f"缺字段 {miss}")
    if "slots" in d and not isinstance(d.get("slots"), list):
        why.append(f"slots 是 {type(d.get('slots')).__name__}，应该是 list")
    if "total" in d:
        t = d.get("total")
        if not isinstance(t, (int, float)) or isinstance(t, bool):
            why.append(f"total 是 {type(t).__name__}（{t!r}），应该是数字")
    if "_slots_read" in d:
        r = d.get("_slots_read")
        if not isinstance(r, int) or isinstance(r, bool):
            why.append(f"_slots_read 是 {type(r).__name__}，应该是 int")
    return why


def check_status_schema(agent: str, d: dict, path=None) -> list[str]:
    """检查状态文件是否满足契约，返回缺失字段列表。

    ## 为什么需要（RT-REPORT N-3）

    写入方只写 5 个字段、读取方读 8 个，**而文件看着完全正常** ——
    于是「字段从没被写过」被当成「旧文件残留」，谁都没发现契约从未实现。
    实测 `status_丽娜.json` 里只有 `agent` 和 `total` 两个键。

    现在读取前先对一遍契约，缺什么就打出来（不退出，因为下游可能只用一部分）。
    """
    miss = [k for k in REQUIRED_STATUS_KEYS if k not in d]

    # **非空的位号必须有 `main_verdict`**（2026-11-29）。
    #
    # 顶层键齐了不代表位号内齐了。实测：`status_佩洛伊斯.json` 的 6 块真盘
    # 都带 `main_verdict`，而 `status_凯撒.json` 6 个位号全空、都不带 ——
    # **后者是对的**（空位没有主词条）。
    #
    # 所以要查的是：**有盘的位号**（`set` 非空且不是 "?"）缺不缺这个字段。
    # 缺了 `zzz_who` 的「主词条×N」告警会**静默失效**（`None != "bad"`）。
    # **畸形数据不能把检查自己搞崩**（2026-11-29，被自己的测试抓到）。
    #
    # 这条检查刚加上时，`TestSnapshotValidityIsHonest` 立刻红了：
    # 它造的坏快照里 `slots` 是**字符串** `"不是列表"` —— 迭代字符串得到字符，
    # 字符没有 `.get()` -> `AttributeError` 从检查函数里抛出去，
    # 而检查函数的职责恰恰是「**报告**数据有问题」，不是「跟着一起崩」。
    #
    # 所以先确认 `slots` 是列表、元素是 dict；不是就记一笔，别迭代。
    _slots = d.get("slots")
    if not isinstance(_slots, list):
        print(f"  ⚠ 「{agent}」的 `slots` 不是列表（是 {type(_slots).__name__}）")
        miss = miss + ["slots(不是列表)"]
        _slots = []
    _bad_slots = [sl.get("slot") for sl in _slots
                  if isinstance(sl, dict)
                  and sl.get("set") and sl.get("set") not in ("", "?")
                  and "main_verdict" not in sl]
    if _bad_slots:
        print(f"  ⚠ 「{agent}」有 {len(_bad_slots)} 个**有盘**的位号缺 `main_verdict`："
              f"{_bad_slots}")
        print(f"     下游 `zzz_who` 的「主词条×N」靠它，缺了就静默失效。")
        print(f"     重跑一次：python tools/zzz_status.py {agent} --json")
        miss = miss + ["slots[].main_verdict"]

    if not miss:
        # **字段齐了不代表数据可信**（BUG-130）。
        # `_valid` 缺省时按「老文件」放行，但明确 False 就要喊出来。
        if d.get("_valid") is False:
            n_read = d.get("_slots_read", len(d.get("slots") or []))
            print(f"  ⚠ 「{agent}」的状态快照**无效**：只读到 {n_read}/6 个位号")
            print(f"     total=0 可能是「读取失败」而不是「真的没盘」。")
            print(f"     重跑一次：python tools/zzz_status.py {agent} --json")
            return ["_valid"]
        return []
    where = f"（{path.name}）" if path is not None else ""
    print(f"  ⚠ 「{agent}」的状态文件{where}缺字段：{miss}")
    print(f"     这份数据可能是旧版本写的，或者写入被中断了。")
    print(f"     重跑一次就好：python tools/zzz_status.py {agent} --json")
    if "_schema" in d:
        print(f"     文件 schema = {d.get('_schema')}")
    return miss


class StateError(Exception):
    """`core.state` 的**数据问题**。

    ## 为什么不再用 `SystemExit`（B7）

    `load_status()` / `load_meta()` 原来直接 `raise StateError("角色元数据 disc_meta.json 不存在", 2)` / `(8)`。
    它们是**库函数** —— 而 `SystemExit` **不是 `Exception` 的子类**，
    调用方 `except Exception` **接不住**，整个进程当场死。

    实测的后果（这一整轮我自己撞过好几次）：

    · 写测试时想验「状态文件不存在会怎样」，`assertRaises(Exception)` **抓不到**
    · 上层想在失败时**降级继续**（比如批量养成里某个角色没盘点过，
      应该跳过它、继续下一个），**做不到** —— 一个角色就把整批带走

    `SystemExit` 是**进程**该干的事，不是**库**该干的事。

    ## 现在

    抛 `StateError`，带上 `.code`（沿用项目的退出码约定）。
    CLI 那边靠本模块底部装的 `excepthook` 原样转成退出码 ——
    **命令行看到的行为一点没变**，但库的调用方终于能接了。
    """

    def __init__(self, msg: str, code: int = 8):
        super().__init__(msg)
        self.code = code


def _install_excepthook() -> None:
    """把**没被接住的** `StateError` 转成退出码（保持 CLI 行为不变）。

    装在**本模块**而不是 `core/__init__`，是因为 `core/__init__` 现在是
    懒加载的 —— 在那儿 eager import `state` 会把懒加载破坏掉。
    而**任何**会触发 `StateError` 的路径都必然先 import 了这个模块。
    """
    import sys as _sys

    if getattr(_sys, "_zzz_state_hook", False):
        return
    _prev = _sys.excepthook

    def _hook(tp, val, tb):
        if isinstance(val, StateError):
            print(f"✘ {val}", file=_sys.stderr)
            _sys.exit(getattr(val, "code", 8))
        _prev(tp, val, tb)

    _sys.excepthook = _hook
    _sys._zzz_state_hook = True


_install_excepthook()


def load_status(agent: str = "", strict: bool = False) -> dict:
    """读 state/status_{agent}.json。

    **角色名先归一化**（BUG-95）。
    原来直接用调用方传进来的名字，而 `status_*.json` 是按**库里的正式名**建的。
    于是 `load_status("佩洛依斯")`（错一个字）会去找
    `status_佩洛依斯.json` —— 不存在 → 提示「先跑
    `python tools/zzz_status.py 佩洛依斯 --json`」—— **而那条命令同样会失败**，
    因为它也会用这个名字去查角色库。提示等于没用。
    """
    agent = current_agent(agent)
    try:
        from core.agent_name import canonical_agent
        canon = canonical_agent(agent)
        if canon and canon != agent:
            if not (STATE / f"status_{agent}.json").exists() \
                    and (STATE / f"status_{canon}.json").exists():
                print(f"  （「{agent}」按「{canon}」找状态文件）")
            agent = canon
    except Exception:
        pass
    p = STATE / f"status_{agent}.json"
    if not p.exists():
        _hint(agent, "状态数据")
        raise StateError(f"「{agent}」还没有状态数据（先跑 zzz_status）", 2)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"「{agent}」的状态文件读不了：{e}")
        print(f"  文件：{p}")
        raise StateError(f"「{agent}」的状态文件读不了：{e}", 2)
    _why = check_status_schema(agent, d, p)

    # **写路径要 `strict=True`，读到废数据直接拒**（D5）。
    #
    # 原来 `check_status_schema` 只 `print` 一行警告，然后**照样把数据返回**。
    # 于是下游拿着「6 个位号只读到 1 个」的快照继续做决策：
    #   · `zzz_cost`   当全新角色算 5480 电
    #   · `zzz_who`    报「距毕业 28.0 / ✔ 没有明显缺口」
    #   · `zzz_grind`  直接排 5 轮
    #
    # 只读展示（`zzz_who` / `zzz_cost`）可以容忍并提示；
    # **要花电量/材料的路径不能** —— 那会把资源花在错的目标上。
    if _why and strict:
        print()
        print(f"  ✘ 状态快照不可信，拒绝用它做决策（{_why}）")
        print(f"     先重跑：python tools/zzz_status.py {agent} --json")
        raise StateError(f"「{agent}」的状态快照不可信：{_why}", 8)
    return d


def load_meta(agent: str = "") -> dict:
    """读 disc_meta.json 里该角色的配置。"""
    agent = current_agent(agent)
    p = BASE / "tools" / "disc_meta.json"
    meta = json.loads(p.read_text(encoding="utf-8"))
    cfg = (meta.get("角色") or {}).get(agent)
    if not cfg:
        have = list((meta.get("角色") or {}).keys())
        print(f"disc_meta.json 里没有「{agent}」的配置。")
        print(f"  已配置的角色：{have}")
        raise StateError(f"disc_meta.json 里没有「{agent}」的配置", 2)
    return cfg


# ============================================================ 状态新鲜度
# 所有状态文件都该带时间戳。三天前读的 slots 算出来的缺口是错的，
# 但文件看起来完全正常 —— 这是最容易被当成「工具坏了」的一类问题。

# 各类状态的「多久算过期」（小时）
STALE_HOURS = {
    "status": 24,        # 驱动盘/技能/等级 —— 一天一读够
    "core": 48,          # 核心技要进技能页逐圈点，5 分钟一次，两天
    "wengine": 48,
}

_TS_KEY = "_ts"


# **状态文件的 schema 版本**（RT-REPORT 最小修复第 2 条）。
#
# 真机实测踩过：写入方只写 5 个字段、读取方读 8 个，
# 而文件看着完全正常 —— 于是「字段从没被写过」被当成「旧文件残留」，
# 谁都没发现契约从未实现。
#
# 有版本号之后，读取方可以判断「这份文件的写入方是不是我期望的版本」。
SCHEMA = 2


def stamp(data: dict) -> dict:
    """给状态字典打时间戳 + schema 版本（原地改 + 返回，方便链式）。"""
    if isinstance(data, dict):
        import time as _t
        data[_TS_KEY] = _t.strftime("%Y-%m-%dT%H:%M:%S")
        data["_schema"] = SCHEMA
    return data


def age_hours(data: dict) -> float | None:
    """这份状态多久以前写的（小时）。没有时间戳返回 None。"""
    if not isinstance(data, dict):
        return None
    ts = data.get(_TS_KEY)
    if not ts:
        return None
    try:
        import datetime as _dt
        then = _dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S")
        return (_dt.datetime.now() - then).total_seconds() / 3600.0
    except Exception:
        return None


def check_fresh(data: dict, kind: str = "status", label: str = "") -> bool:
    """检查是否过期。过期就打警告到 stderr，返回 True=新鲜的。"""
    import sys as _s
    age = age_hours(data)
    limit = STALE_HOURS.get(kind, 24)
    if age is None:
        print(f"  ⚠ {label or kind} 状态没有时间戳，不知道是多久前读的"
              f"（建议重跑一次）", file=_s.stderr)
        return False
    if age > limit:
        print(f"  ⚠ {label or kind} 状态是 {age:.1f} 小时前的（超过 {limit} 小时）"
              f"—— 算出来的缺口可能已经不准，建议重跑一次", file=_s.stderr)
        return False
    return True


# ============================================================ 资源缓存
#
# **`resource_cache.json` 的读取只留这一份实现**（BUG-131）。
#
# 原来两个读者各写一套，各有各的毛病：
#
# · `zzz_daily._cached_battery()` —— 查了 `ts`，但用 `"%Y-%m-%dT%H:%M:%S"`
#   （带 **T**）解析，而 `zzz_resource.py` 写的是 `"%Y-%m-%d %H:%M:%S"`
#   （**空格**）→ `strptime` 每次都抛 ValueError → `except` 吃掉 → 返回 -1。
#   **缓存对它从来没生效过**，那个过期检查是白写的。
#
# · `zzz_disc_daily._cached_int()` —— **完全不看 `ts`**。
#   22 小时前的电量被当成现在的，`--offline` 计划建立在假数据上。
#
# 现在统一在这里，`ts` 用**两种格式都收**的解析。

#: 资源缓存多久算过期（秒）。
#:
#: 电量 6 分钟回 1 点，2 小时能差 20 点 —— 足够改变「今天该不该刷本」的结论。
RESOURCE_CACHE_MAX_AGE = 7200


def _parse_ts(ts: str) -> float:
    """解析缓存里的 `ts`，**`T` 分隔和空格分隔都收**。

    返回 `epoch 秒`；解析不了返回 `0.0`。
    """
    import time as _t
    t = (ts or "").strip()[:19]
    if not t:
        return 0.0
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return _t.mktime(_t.strptime(t, fmt))
        except ValueError:
            continue
    return 0.0


def read_resource_cache(max_age: float = RESOURCE_CACHE_MAX_AGE) -> dict:
    """读 `state/resource_cache.json`。

    返回 `{键: 值}`，并额外带两个说明字段：

    · `_age_s`   这份缓存多少秒前写的（解析不了 ts 就是 `None`）
    · `_stale`   `True` = 太旧了，**不该拿它做决策**

    **读不到 / 太旧时返回的 dict 里所有真实键都是缺失的** ——
    调用方用 `.get(k)` 会拿到 `None`，而不是「0 或 -1 这种看起来像真值的东西」。
    这是有意的：`battery=0` 会让「今天不刷」看起来像真的判断结果。
    """
    import time as _t
    p = BASE / "state" / "resource_cache.json"
    if not p.exists():
        return {"_age_s": None, "_stale": True}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"_age_s": None, "_stale": True}
    if not isinstance(d, dict):
        return {"_age_s": None, "_stale": True}
    ts = d.get("_ts") or d.get("ts") or ""
    t0 = _parse_ts(ts)
    out = dict(d)
    if not t0:
        out["_age_s"] = None
        out["_stale"] = True
        return out
    age = _t.time() - t0
    out["_age_s"] = age
    out["_stale"] = age > max_age
    return out


def read_resource_int(key: str, max_age: float = RESOURCE_CACHE_MAX_AGE) -> int:
    """读缓存里的某个整数。**太旧 / 读不到一律返回 -1（未知）**，不是 0。"""
    d = read_resource_cache(max_age)
    if d.get("_stale"):
        return -1
    v = d.get(key)
    try:
        return int(v)
    except (TypeError, ValueError):
        return -1
