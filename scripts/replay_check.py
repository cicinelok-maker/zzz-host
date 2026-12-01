#!/usr/bin/env python
"""回放对拍：拿 `state/failures/` 的真实画面，验证 `anchors.describe()` 还认得出来。

## 为什么要有这个命令

改锚点以前必须开游戏走到那一页才知道对不对。这个命令把「验证」变成一次离线运行：
`ocr.tsv` 里是**当时真实的 OCR 框**，`meta.json` 里是**当时的结论** —— 两者对拍就是回归。

## 用法

    python scripts/replay_check.py                 # 全部现场
    python scripts/replay_check.py -v              # 逐条说明「差在哪几个词」
    python scripts/replay_check.py --self-test     # 故意弄坏一个锚点，验证这个检查有牙
    python scripts/replay_check.py --json          # 机器可读
    python scripts/replay_check.py --list-anchors  # 现有锚点清单

## 退出码

    0  全部对上（或没有基准可取）
    1  有对不上的
    2  没有可回放的现场（`ocr.tsv` 一个都没有）

## `--self-test` 是什么

**没有变异测试的检查等于没有检查。** 这个仓自己踩过：「删掉真实字段、
只在注释里加两个词，192 个用例零新增失败」。

所以 `--self-test` 会**在内存里**（不写文件）把当前命中最多的那个锚点弄坏
（区域缩成一个点 + 关键词换成不存在的词），再跑一遍对拍：

    · 对不上数上升  -> ✔ 检查有牙
    · 数字一点没变  -> ✘ 这个检查是摆设，别信它

## 它不是「测试」

`run_tests` 的契约是「不碰游戏、不读运行时数据」，这个命令**读 `state/`**，
所以故意**不**放进 `run_tests`。定位和 `tools/tests/test_live.py` 一样：**需要真实数据时才跑**。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
TOOLS = HERE.parent / "tools"
sys.path.insert(0, str(TOOLS))

from core import anchors as A            # noqa: E402
from core import replay as R             # noqa: E402


# ============================================================ 解释「差在哪」
def _partial(anchor: "A.Anchor", vision: R.ReplayVision) -> tuple[int, int, list[str]]:
    """这个锚点「差在哪」：`(命中的条件数, 条件总数, 缺什么)`。

    只在没对上时用来解释原因 —— **不参与判定**，判定的唯一权威是 `Anchor.match`。
    """
    try:
        txt = vision.text(anchor.region)
    except Exception:                                  # noqa: BLE001
        return (0, 0, [])
    want = list(anchor.must) + list(anchor.any_of) + list(anchor.must_re)
    total = len(want) + (1 if anchor.forbidden else 0)
    hit = sum(1 for w in want if w in txt)
    missing = [w for w in anchor.must if w not in txt]
    if anchor.any_of and not any(x in txt for x in anchor.any_of):
        missing.append("任意一个:" + "/".join(anchor.any_of[:3]))
    if anchor.forbidden:
        bad = [f for f in anchor.forbidden if f in txt]
        if bad:
            missing.append("出现禁用词:" + "/".join(bad[:3]))
        else:
            hit += 1
    return (hit, total, missing)


def _explain(vision: R.ReplayVision, limit: int = 3) -> list[str]:
    """挑出「最接近命中」的几个锚点，说清差什么。"""
    scored = [_partial(a, vision) + (a.name,) for a in A.ANCHORS]
    scored.sort(key=lambda t: (-t[0], t[1]))
    out = []
    for hit, total, missing, name in scored[:limit]:
        if hit <= 0:
            continue
        out.append(f"{name} {hit}/{total} 缺：{'、'.join(missing) or '（无）'}")
    return out


# ============================================================ 对拍
def judge(caps: list[R.Capture]) -> list[dict]:
    """把每个现场判一遍。返回明细行。"""
    rows = []
    for cap in caps:
        row = {"现场": cap.name, "标签": cap.tag, "期望": cap.expected(),
               "实际": None, "状态": "", "原因": []}
        if not cap.has_ocr():
            row["状态"] = "跳过"                 # 降级现场：截不到图 / dump 不出 OCR
            row["原因"] = ["没有 ocr.tsv（只有 frame.txt/ocr.txt）"]
            rows.append(row)
            continue
        try:
            rv = R.ReplayVision.from_dir(cap.dir)
        except Exception as exc:                 # noqa: BLE001
            row["状态"] = "跳过"
            row["原因"] = [f"读不进来：{exc}"]
            rows.append(row)
            continue
        got = A.describe(rv)
        row["实际"] = got
        if row["期望"] is None:
            row["状态"] = "无基准"
            row["原因"] = ["存证时没取到锚点判定"]
        elif got == row["期望"]:
            row["状态"] = "对上"
        else:
            row["状态"] = "对不上"
            row["原因"] = _explain(rv)
        rows.append(row)
    return rows


def _tally(rows: list[dict]) -> dict:
    judged = [r for r in rows if r["状态"] in ("对上", "对不上")]
    ok = [r for r in judged if r["状态"] == "对上"]
    return {
        "总数": len(rows),
        "有基准": len(judged),
        "对上": len(ok),
        "对不上": len(judged) - len(ok),
        "跳过": sum(1 for r in rows if r["状态"] == "跳过"),
        "无基准": sum(1 for r in rows if r["状态"] == "无基准"),
        "准确率": (len(ok) / len(judged)) if judged else None,
    }


def _print_report(rows: list[dict], verbose: bool) -> dict:
    t = _tally(rows)
    print("=" * 78)
    print("回放对拍：anchors.describe() 在真实画面上的准确率")
    print("=" * 78)
    for r in rows:
        if r["状态"] == "跳过" and not verbose:
            continue
        mark = {"对上": "✓", "对不上": "✘", "跳过": "·", "无基准": "?"}[r["状态"]]
        got = r["实际"] or "-"
        exp = r["期望"] or "-"
        print(f"  {mark} {r['现场']:<44} 期望 {exp:<8} 实际 {got}")
        if verbose and r["原因"]:
            for why in r["原因"]:
                print(f"        └ {why}")
    print("-" * 78)
    rate = (t["准确率"] or 0) * 100
    print(f"  有基准 {t['有基准']} 组：对上 {t['对上']}，对不上 {t['对不上']}"
          f"    准确率 {rate:.1f}%")
    if t["跳过"]:
        print(f"  跳过 {t['跳过']} 组：降级现场（没有 ocr.tsv），不可回放")
    if t["无基准"]:
        print(f"  无基准 {t['无基准']} 组：有 ocr.tsv 但存证时没写锚点判定")
    bad = [r for r in rows if r["状态"] == "对不上"]
    if bad:
        print("\n  对不上的：")
        for r in bad:
            print(f"    {r['现场']}: 期望「{r['期望']}」实际「{r['实际']}」")
            for why in r["原因"]:
                print(f"        └ {why}")
    return t


# ============================================================ 变异自检
def self_test(caps: list[R.Capture]) -> int:
    """把命中最多的那个锚点弄坏（只在内存里），看对拍会不会变红。"""
    base = judge(caps)
    t0 = _tally(base)
    if not t0["有基准"]:
        print("没有基准现场，自检无意义。先跑一次带真机的存证。", file=sys.stderr)
        return 2

    # 谁被命中最多次？就拿它开刀 —— 弄坏它一定该有反应。
    from collections import Counter
    hit = Counter(r["期望"] for r in base if r["状态"] == "对上")
    name, n = hit.most_common(1)[0]
    idx = next(i for i, a in enumerate(A.ANCHORS) if a.name == name)
    orig = A.ANCHORS[idx]

    print("=" * 78)
    print(f"变异自检：把「{name}」弄坏（原本命中 {n} 组），看这个检查会不会红")
    print("=" * 78)
    A.ANCHORS[idx] = A.Anchor(
        name,
        (0, 0, 1, 1),                       # 区域缩成一个点 —— 什么都读不到
        must=("这个词不存在_x9",),           # 关键词换成一个不可能出现的词
        note="self-test 用的坏锚点",
    )
    try:
        A._DESC_CACHE.clear()               # describe 有帧级缓存，不清理会拿到旧结论
        A.ANCHORS[idx].name = name          # 保住名字：期望值还是这个名字，但匹配必失败
        after = judge(caps)
    finally:
        A.ANCHORS[idx] = orig
        A._DESC_CACHE.clear()

    t1 = _tally(after)
    delta_ok = t0["对上"] - t1["对上"]
    print(f"  弄坏前：对上 {t0['对上']} / {t0['有基准']}")
    print(f"  弄坏后：对上 {t1['对上']} / {t1['有基准']}")
    print(f"  掉下来：{delta_ok} 组")
    if delta_ok > 0:
        print(f"\n  ✔ 检查有牙：弄坏「{name}」之后确实红了 {delta_ok} 组。")
        return 0
    print(f"\n  ✘ 检查是摆设：弄坏「{name}」之后一个都没变红 —— 别信它。")
    return 1


# ============================================================ 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="回放 state/failures 里的真实画面，对拍 anchors.describe()",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--dir", action="append", default=None,
                    help="现场目录（可重复）。默认 state/failures")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("-v", "--verbose", action="store_true", help="逐条打印，含跳过项和原因")
    ap.add_argument("--limit", type=int, default=0, help="只看最近 N 组（0=全部）")
    ap.add_argument("--self-test", action="store_true", help="变异自检：弄坏一个锚点看会不会红")
    ap.add_argument("--list-anchors", action="store_true", help="列出锚点后退出")
    args = ap.parse_args(argv)

    if args.list_anchors:
        for a in A.ANCHORS:
            print(f"{a.name:<12} {a.region}")
        return 0

    roots = [pathlib.Path(p) for p in args.dir] if args.dir else [R.FAIL_DIR]
    caps: list[R.Capture] = []
    for root in roots:
        caps.extend(R.iter_captures(root))
    if args.limit > 0:
        caps = caps[-args.limit:]

    if not caps:
        print("没有找到任何现场目录（state/failures 是空的？）", file=sys.stderr)
        return 2

    if args.self_test:
        return self_test(caps)

    rows = judge(caps)
    if args.json:
        print(json.dumps({"统计": _tally(rows), "明细": rows},
                         ensure_ascii=False, indent=2))
        return 1 if any(r["状态"] == "对不上" for r in rows) else 0

    t = _print_report(rows, args.verbose)
    if not t["有基准"]:
        return 0
    return 0 if t["对不上"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
