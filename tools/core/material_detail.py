"""养成材料明细的读取与缓存。

## 为什么需要（2026-12-01）

游戏里「养成指南 → 养成材料计算 → 养成材料明细」那张表写得很清楚：

```
养成材料    所需    已有    仍需
捍卫者认证章  30      2      28
资深调查员记录 225    154     71
```

**这是判断「材料够不够」的唯一准确来源。**

而在此之前，`farm_gap` 用的是：
· `materials.json` 里的**手写公式**（经验值）
· `state/inventory.json` —— 实测只有 **0.2 KB，基本是空的**

于是「材料够不够」经常说不准，技能/核心技永远报「材料不足」。

## 为什么要有缓存

读明细**必须碰游戏**（要导航进养成指南、点面板、滚下去）。
而 `zzz_daily` 的**计划模式契约是「1 秒，不碰游戏」**。

所以分两层：

· **跑的时候**（`--run`）：读一次真实的，存到
  `state/material_detail_<agent>.json`
· **计划的时候**：只读那份缓存，**过期就明说**，不去读游戏

## 数据形状

```json
{
  "_ts": "2026-12-01T07:45:00",
  "_source": "养成指南·养成材料明细",
  "分节": [
    {"节": "代理人升级&晋升", "丁尼": "600,000",
     "材料": [{"材料": "捍卫者认证章", "所需": 30, "已有": 2, "仍需": 28}]},
    ...
  ]
}
```
"""
from __future__ import annotations

import json
import pathlib
import time

BASE = pathlib.Path(__file__).resolve().parent.parent.parent
STATE = BASE / "state"

#: 超过这么久就当过期（小时）。游戏自己也说「仓库数据有 10 分钟延迟」，
#: 所以没必要追得很紧；但超过一天肯定不能用来出计划。
STALE_HOURS = 24.0


def path_of(agent: str) -> pathlib.Path:
    return STATE / f"material_detail_{agent}.json"


def save(agent: str, detail: dict) -> pathlib.Path:
    """把一次读到的明细存下来（原子写）。"""
    from core import atomic as _aw
    d = dict(detail or {})
    d["_ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    d["_source"] = "养成指南·养成材料明细"
    p = path_of(agent)
    p.parent.mkdir(parents=True, exist_ok=True)
    _aw.write_json(p, d)
    return p


def load(agent: str) -> dict:
    """读缓存。没有就返回 `{}`。"""
    p = path_of(agent)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def age_hours(agent: str) -> float | None:
    """缓存多久之前的。没有返回 None。"""
    d = load(agent)
    ts = d.get("_ts") or ""
    if not ts:
        return None
    try:
        t0 = time.strptime(ts, "%Y-%m-%dT%H:%M:%S")
        return (time.time() - time.mktime(t0)) / 3600.0
    except Exception:
        return None


def _norm_name(name: str) -> str:
    """材料名归一。

    OCR 会把前一个字的碎片粘上来（实测：`田捍卫者认证章`、`回猩红引擎`），
    也会带书名号。**不归一的话同一材料会被当成两种，去重失效。**
    """
    key = (name or "").strip().strip("「」")
    for prefix in ("田", "回"):
        if key.startswith(prefix) and len(key) > 3:
            key = key[len(prefix):]
    return key


def still_need(agent: str) -> dict:
    """把明细汇总成「每个分节还差多少」。返回 `{分节名: 总缺口}`。

    **`{}` 表示没有缓存或读不到 —— 不等于「都够了」。**

    ## 跨节去重（2026-12-01，用户问「缺口有这么多吗」才查出来的）

    同一个材料会在**多个分节里各出现一次**。实测凯撒：

    ```
    代理人升级&晋升:  捍卫者认证章 仍需 28 / 资深调查员记录 仍需 71
    代理人技能升级:  ... 田捍卫者认证章 仍需 28 / 资深调查员记录 仍需 71
    ```

    **后两项和前两节完全重复** —— 游戏在「技能升级」那节里把整份计划又列了一遍。

    我按节累加，于是 `99 + 342 = 441`，**虚高**。
    去重后是 `99 + 243 = 342`。

    **现在：按材料名去重，只把它计入「第一次出现的那一节」。**
    """
    d = load(agent)
    out: dict[str, int] = {}
    counted: set[str] = set()

    for sec in (d.get("分节") or []):
        name = sec.get("节") or ""
        total = 0
        for m in (sec.get("材料") or []):
            try:
                need = max(0, int(m.get("仍需") or 0))
            except Exception:
                continue
            if not need:
                continue
            key = _norm_name(str(m.get("材料") or ""))
            if not key or key in counted:
                continue          # 别的分节已经算过这一种
            counted.add(key)
            total += need
        if name:
            out[name] = total
    return out


def segment_needs(agent: str) -> dict:
    """**用它替代 `detect_needs` 的猜**：按分节名判断哪个系统缺材料。

    分节名是游戏原文（实测）：
    · `代理人升级&晋升`   -> 角色等级
    · `音擎` 相关          -> 武器
    · `代理人技能升级`     -> 技能
    · `核心技` 相关        -> 核心技

    返回 `{"level": bool, "wengine": bool, "skill": bool, "core": bool,
            "known": bool}`。

    **`known=False` 表示没有缓存** —— 调用方不能把 `False` 当成「不缺」。
    """
    sn = still_need(agent)
    if not sn:
        return {"level": None, "wengine": None, "skill": None,
                "core": None, "known": False}

    # **「没提到这一节」和「这一节不缺」是两件事**（2026-12-01 修的）。
    #
    # 第一版写成：
    #
    #     def _hit(keys):
    #         return any(v > 0 for k, v in sn.items() if any(x in k for x in keys))
    #
    # 于是「音擎」这一节**根本不在明细里**时，`any(...)` 对空集合返回 False
    # -> 报 `wengine=False` -> 调用方理解成「音擎材料够了」。
    #
    # 实测凯撒的明细只有两节：
    #
    #     代理人升级&晋升   /   代理人技能升级
    #
    # **没有音擎、没有核心技。** 那是「指南没列这两项」，不是「这两项够了」。
    #
    # 所以现在返回三态：
    #
    # · `True`  -- 有这一节，且仍需 > 0        -> 确实缺
    # · `False` -- 有这一节，且仍需 == 0       -> **确实够**
    # · `None`  -- 明细里没有这一节            -> **不知道**，调用方要兜底
    def _state(keys):
        hit = [v for k, v in sn.items() if any(x in k for x in keys)]
        if not hit:
            return None                      # 没提到 = 不知道
        return any(v > 0 for v in hit)

    return {
        "level": _state(("升级", "晋升")),
        "wengine": _state(("音擎",)),
        "skill": _state(("技能",)),
        "core": _state(("核心技", "核心")),
        "known": True,
    }


#: **只在这几个分节报「还要刷几次」**，因为只有它们的每次产出是量过的。
#:
#: 其它分节（代理人晋升 / 音擎）**不知道一次本给多少**，
#: 硬报次数会得出「还差 99 份 -> 还要刷 99 次」这种荒谬结果（实测踩过）。
#: **不知道就不报** —— 宁缺毋滥。
KNOWN_PER_RUN = {"技能": 40}


def runs_by_section(agent: str) -> dict:
    """每个分节「还要刷几次本」。**只对产出量已知的分节返回**。

    ## 为什么要跨节去重（2026-12-01 实测）

    游戏在「代理人技能升级」那节里把整份计划又列了一遍，里面混着
    等级材料（捍卫者认证章 28 / 资深调查员记录 71）和核心技材料
    （高维数据：潜袭魅影 60）。

    直接按那节算「等效最高档」得 294，除 40 得 **8 次** —— 虚高。
    去重后只剩技能那三种：`110 + 42/3 + 22/9 ≈ 126`，除 40 = **4 次**。

    ## 为什么不给所有分节都报

    只有「技能芯片」的每次产出是量过的（模拟室 5 卡 × 每卡 8 个 = 40）。
    **代理人晋升 / 音擎 一次本给多少我不知道** ——
    硬报次数会算出「99 份 -> 99 次」，那是假的。

    **不知道就不报，让调用方只显示份数。**
    """
    from core import material_convert as _mc

    d = load(agent)
    out = {}
    counted: set[str] = set()

    for sec in (d.get("分节") or []):
        name = sec.get("节") or ""
        if not name:
            continue
        items = []
        for it in (sec.get("材料") or []):
            key = _norm_name(str(it.get("材料") or ""))
            if not key or key in counted:
                continue
            counted.add(key)
            items.append(it)

        per = 0
        for k, v in KNOWN_PER_RUN.items():
            if k in name:
                per = v
                break
        if not per:
            continue          # 产出量未知 -> 不报次数
        n = _mc.runs_needed(items, per)
        if n > 0:
            out[name] = n
    return out
