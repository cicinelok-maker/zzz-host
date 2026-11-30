"""`state/` 的轮转。

## 为什么需要（2026-11-30 实测）

```
state/  1.1 MB，43 个文件
    feishu_outbox.jsonl   773 KB   <- 比所有代码文件都大
    daily.log             190 KB
    feishu_inbox.jsonl     97 KB
```

**这三个只增不减。** 用户跑得越久，`state/` 越大 ——
而 `audit_ship` 会把 `state/` 一起复制到临时目录做发布验证，**越拖越慢**。

## 做什么

· `.jsonl` / `.log` —— 按**行数**留最近的（这两个是"追加流水"，行数是自然单位）
· 超过上限的，切一半留一半（不是只留最后一行的那种"切"，能保留上下文）

## 什么时候跑

`zzz_daily` / `zzz_grind` 跑完时顺手调一次（见 `run_rotation()`）。
**不放在 import 期** —— 导入时改文件是最难查的一类副作用。
"""
from __future__ import annotations

import pathlib

BASE = pathlib.Path(__file__).resolve().parent.parent.parent
STATE = BASE / "state"

#: 每种文件留多少行。**按实测的体积定的** —— 773 KB 的 jsonl 大概 3000 行。
LIMITS = {
    "feishu_outbox.jsonl": 2000,
    "feishu_inbox.jsonl": 2000,
    "daily.log": 3000,
}
#: 不在表里的、超过这么大就按行切（兜底，防止新文件无限涨）
DEFAULT_LIMIT = 5000
DEFAULT_MAX_KB = 512


def _rotate_one(p: pathlib.Path, keep: int) -> tuple[int, int]:
    """留最后 `keep` 行。返回 (原行数, 现行数)。"""
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return 0, 0
    n = len(lines)
    if n <= keep:
        return n, n
    tail = lines[-keep:]
    # **留一行说明**，别让人以为文件就是这么短
    head = [f"# [轮转] 原来 {n} 行，只留了最近 {keep} 行"
            f"（{__name__}，{pathlib.Path(__file__).name}）"]
    try:
        from core import atomic
        atomic.write_text(p, "\n".join(head + tail) + "\n")
    except Exception:
        p.write_text("\n".join(head + tail) + "\n", encoding="utf-8")
    return n, len(head) + len(tail)


def run_rotation(verbose: bool = True) -> list:
    """跑一遍轮转。返回 [(文件, 原行数, 现行数)]。

    **不抛异常** —— 轮转失败不该让主流程挂掉（它是清理，不是业务）。
    """
    out = []
    try:
        if not STATE.exists():
            return out
        for p in sorted(STATE.iterdir()):
            if not p.is_file():
                continue
            suf = p.suffix.lower()
            if suf not in (".jsonl", ".log"):
                continue
            keep = LIMITS.get(p.name)
            if keep is None:
                # 兜底：太大才切
                if p.stat().st_size <= DEFAULT_MAX_KB * 1024:
                    continue
                keep = DEFAULT_LIMIT
            n, m = _rotate_one(p, keep)
            if n > m:
                out.append((p.name, n, m))
                if verbose:
                    print(f"  [轮转] {p.name}  {n} -> {m} 行")
    except Exception as e:
        if verbose:
            print(f"  [轮转] 跳过（{type(e).__name__}: {e}）")
    return out
