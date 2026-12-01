"""从「快捷手册 → 训练」读角色特训进度（有 / 需要）。

## 为什么需要（2026-12-01，用户指出）

训练 Tab 上那两行进度条：

```
音擎能源      [图标] 20-100      [进度] 28/137    [前往]
代理人技能    [图标] 20-100      [进度] 0/49      [前往]
```

**用户说明：`28` 是**仓库有的**，`137` 是**需要的**。**

这正是「养成材料明细」里**缺的那两项**：

· 明细里只有 `代理人升级&晋升` / `代理人技能升级` 两节，
  **音擎那条压根不在明细里**
· 而训练 Tab **直接就有音擎能源的 28/137**

## 为什么用它而不是养成材料明细

| | 训练 Tab | 养成材料明细 |
|---|---|---|
| 进法 | `F2` → 点「训练」 | `世界→主菜单→更多功能→养成指南` → 点面板 → **滚下去** |
| 成本 | 约 8 秒 | 约 40 秒 + 滚动 |
| 覆盖 | 音擎 / 技能 | 等级 / 技能（**没有音擎**） |

**所以两个都要读，互为补充。**
"""
from __future__ import annotations

import pathlib
import re

BASE = pathlib.Path(__file__).resolve().parent.parent.parent
STATE = BASE / "state"

#: 训练 Tab 里能认出的分节名 -> 归到哪个系统
SECTIONS = {
    "音擎能源": "wengine",
    "代理人技能": "skill",
    "代理人晋升": "level",
    "音擎改装": "wengine",
}


def read(ui) -> dict:
    """读训练页，返回 `{系统: {"有": int, "需要": int}}`。

    `ui` 是 `core.Ui`。**只读屏幕上已有的东西，不点任何「前往」。**
    """
    vs = ui.vs
    vs.frame(force=True)
    items = []
    for it in vs.items((0, 0, 1920, 1080)):
        t = (it.get("text") or "").strip()
        if t:
            items.append((int(it.get("cy") or 0), int(it.get("cx") or 0), t))

    out: dict = {}
    # 进度条文本是 `28/137` 这种形状
    prog = [(y, x, t) for y, x, t in items
            if re.fullmatch(r"\d+\s*/\s*\d+", t.replace(" ", ""))]
    # 分节标题：命中 SECTIONS 的那些
    heads = [(y, x, t) for y, x, t in items if t in SECTIONS]

    for hy, _hx, hname in heads:
        # 找**同一行或下面最近**的那个进度条（y 差最小、且 >= 标题 y）
        cands = [(abs(py - hy), py, pt) for py, _px, pt in prog if py >= hy - 10]
        if not cands:
            continue
        cands.sort()
        _d, _py, ptxt = cands[0]
        a, _, b = ptxt.replace(" ", "").partition("/")
        try:
            out[SECTIONS[hname]] = {"有": int(a), "需要": int(b)}
        except Exception:
            continue
    return out


def still_need(ui) -> dict:
    """训练页 -> `{系统: 还差多少}`。只返回读到的。"""
    d = read(ui)
    return {k: max(0, v["需要"] - v["有"]) for k, v in d.items() if v.get("需要")}
