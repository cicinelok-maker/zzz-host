"""材料 → 「还要刷几次」的换算。

## 为什么需要（2026-12-01，用户指出）

用户看到「技能还差 243 份材料」说：

> 「这个材料是有分高低级的吧，234 份材料有点太夸张了，
>   你可以看看材料之间相互转换的比例再根据这些来刷本」

**问题在于：三档材料不能直接相加。**

技能芯片分三档：

```
基础物理芯片   (低)  ->  进阶物理芯片 (中)  ->  特化物理芯片 (高)
      3 个                       3 个                      1 个
```

数据里的 `仍需` 是**各档分别的数量**：

```
基础物理芯片  仍需  22
进阶物理芯片  仍需  42
特化物理芯片  仍需 110
                ----
     直接相加 174      <- **没有意义**
```

而实际要刷的是「模拟室一次产 40 个芯片」。**该换算成「还要刷几次」。**

## 换算

把各档需求折成**等效最高档**：

```
等效特化 = 特化 + 进阶/3 + 基础/9
```

然后：

```
还需刷次数 = ceil(等效特化 / 每次产出)
```

## 每次产出（`game_cfg.CONVERT_STRATEGY`）

· 技能芯片：`实战模拟室·代理人技能`，5 卡满 -> **每卡 8 个 = 40 个/次**
· 音擎蓄电池：`区域巡防` 最高级
· 核心技高维：`专业挑战室` 最高级

## 为什么这很重要

「还差 243 份」听起来要刷六次本；
换成「还要刷 4 次」才是用户能拿去安排电量的数字。

**数字要能直接对应「花多少电」，不然它只是噪音。**
"""
from __future__ import annotations

import math

#: 三档之间是 3:1（3 个低 = 1 个高）。用户 2026-12-01 确认材料分高低级。
TIER_RATIO = 3

#: 各档的「等效最高档」权重：基础 1/9，进阶 1/3，特化 1
TIER_WEIGHT = {"基础": 1.0 / 9.0, "进阶": 1.0 / 3.0, "特化": 1.0}


def tier_of(name: str) -> str:
    """从材料名判断档位。认不出返回 `""`。"""
    n = name or ""
    for t in ("基础", "进阶", "特化"):
        if n.startswith(t):
            return t
    return ""


def equivalent_top(items: list[dict]) -> float:
    """一串材料条目 -> 等效最高档数量。

    `items` 是 `{"材料": 名字, "仍需": 数量}` 这种。
    认不出档位的（比如 `高维数据：…`、`捍卫者认证章`）**按 1:1 计**
    —— 它们不是三档制，没有转换关系。
    """
    total = 0.0
    for m in items or []:
        try:
            need = float(m.get("仍需") or 0)
        except Exception:
            continue
        if need <= 0:
            continue
        t = tier_of(str(m.get("材料") or ""))
        total += need * TIER_WEIGHT.get(t, 1.0)
    return total


def runs_needed(items: list[dict], per_run: float) -> int:
    """还要刷几次本。`per_run` 是一次产出多少「等效最高档」。"""
    if per_run <= 0:
        return 0
    eq = equivalent_top(items)
    if eq <= 0:
        return 0
    return int(math.ceil(eq / per_run))
