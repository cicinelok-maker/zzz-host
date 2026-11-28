"""统一的 --json 输出格式。

## 为什么（用户要求补齐，2026-11-25）

现在只有 6/36 个工具有 `--json`，其他都是给人看的 print。
外部 agent / MCP 客户端拿不到结构化结果。

## 统一格式

每个工具的 `--json` 输出同一个外壳：

```json
{
  "ok": true,
  "tool": "zzz_resource",
  "agent": "佩洛伊斯",
  "duration_s": 45.2,
  "data": { ...工具特定的数据... },
  "artifacts": ["state/status_佩洛伊斯.json"],
  "warnings": []
}
```

失败时：
```json
{"ok": false, "tool": "...", "error": "缺 OneDragon", "exit_code": 2}
```

## 用法

```python
from core.jsonout import emit

# 工具内部收集好数据
result = {"battery": 83, "mother_discs": 7}
emit("zzz_resource", data=result, agent="佩洛伊斯",
     artifacts=["state/resource.json"],
     enabled=args.json)      # ← 不传的话默认不打印（见下面「注意」）
```

## 注意

`emit` 只在 `--json` 时才打印，否则什么都不做 —— 不影响原来的文本输出。
"""
from __future__ import annotations

import json
import sys
import time

_START = time.time()


def emit(tool: str, data: dict | None = None, agent: str = "",
         artifacts: list[str] | None = None,
         warnings: list[str] | None = None,
         enabled: bool = False, **extra) -> None:
    """打印统一格式的 JSON。

    ## `enabled` 默认 **False**（BUG-072）

    文件头的说明写着「`emit` 只在 `--json` 时才打印，否则什么都不做」——
    而原来的签名是 `enabled: bool = True`，**文档和安全默认相反**。

    后果：将来谁写 `emit("x", data)` 忘了传 `enabled`，
    就会在**非 --json 模式**下也吐一段 JSON，把原来的文本输出弄脏，
    而 `zzz_*` 工具的上层是按文本解析的。

    `enabled=False` 时什么都不做（用于非 --json 模式）。
    """
    if not enabled:
        return
    out = {
        "ok": True,
        "tool": tool,
        "duration_s": round(time.time() - _START, 1),
    }
    # **字段要固定**（BUG-075）：
    # 原来只在 truthy 时才加 `agent` / `data` / `artifacts` / `warnings` ——
    # 于是同一个字段有时在、有时不在。而调用方（`read_battery_via_cli`、
    # MCP 客户端）是按固定 schema 取的：`d.get("data")` 拿到 None 之后
    # `(d.get("data") or {}).get("battery")` 这种兜底散落在各处。
    #
    # 「统一格式」的意思就是**键永远在，值可以是空**。
    out["agent"] = agent
    out["data"] = data if data is not None else {}
    out["artifacts"] = artifacts or []
    out["warnings"] = warnings or []
    out.update(extra)
    print(json.dumps(out, ensure_ascii=False))