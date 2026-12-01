"""界面测绘工具 —— 把一页的「元素、位置、文案」固化成 JSON。

## 为什么要有这个（2026-12-01，用户提议、我认同）

今天所有 bug 的共同点：**我在猜「界面上有什么」**。

    猜「养成材料明细」是标签   -> 它是区块标题
    猜「代理人攻略」能证明在指南页 -> 它是装备页的按钮
    猜「兔能环」是已装备        -> 它是选中的
    猜训练页滚 12 下够          -> 要 26 下

**每猜错一次就多烧一两个小时。**

而「页面上有什么」是**有限、可测量、可固化**的 ——
测一次写成表，以后就是查表，不是猜。

## 这个工具做什么

    ① 导航到指定页面（用 core.machine 的状态机 / anchors）
    ② 截图存到 state/ui_map/_shots/
    ③ dump 全部 OCR（带坐标）
    ④ 生成一份 ui_map/<页面名>.json 的**骨架**：
         锚点 + 所有文字元素（按 y 排序）
    ⑤ **语义（哪些是按钮 / 什么状态 / 点完该出现什么）留空，等人填**

## 为什么不自动填语义

**因为那需要「懂这个界面」** —— 而工具只能看到「这里有这几个字」。

**自动猜语义 = 又回到猜。** 工具只负责**把看得见的东西如实记下来**，
语义由看过截图的人（或读过截图的我）填。

## 用法

    python tools/ui_probe.py --page 装备页
    python tools/ui_probe.py --page 养成指南 --note "面板要往下滚"
    python tools/ui_probe.py --list            # 看已经测了哪些
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(BASE))

try:
    import enc  # noqa: F401  —— 修控制台编码
except Exception:
    pass

# **测绘图进仓库**（2026-12-01）—— 它是「这个界面长什么样」的知识，
# 不是运行时状态。state/ 整个在 .gitignore 里，放那儿等于没做。
UI_MAP = HERE / "ui_map"
#: 截图不进仓库（每张 2 MB，可随时重测），放 state/ 下
SHOTS = BASE / "state" / "ui_map" / "_shots"



def map_path(page: str) -> pathlib.Path:
    return UI_MAP / f"{page}.json"


def probe(ui, page: str) -> dict:
    """导航到 `page`，截图 + dump OCR，返回骨架字典。"""
    from core import anchors as A
    from core.machine import Machine

    vs = ui.vs
    vs.frame(force=True)
    before = A.describe(vs)

    # ---- ① 导航 ----
    m = Machine(ui, verbose=True)
    ok = False
    try:
        ok = m.go_to(page)
    except Exception as e:
        print(f"  ⚠ 状态机导航异常：{type(e).__name__}: {e}")

    vs.frame(force=True)
    after = A.describe(vs)
    reached = (after == page)
    print(f"  导航：{before} -> {after}"
          f"{'  ✔' if reached else '  ✘ 没到'}"
          f"{'' if ok else '（状态机返回 False）'}")

    if not reached:
        print("  **没到目标页，下面的坐标不可信** —— 但照样记下来，方便对照")

    # ---- ② 截图 ----
    SHOTS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    shot = SHOTS / f"{page}_{stamp}.png"
    try:
        import cv2
        # **不能用 cv2.imwrite(str(path))** —— Windows 上路径含中文会静默失败
        # （`cv2.imread/imwrite` 走窄字符 API，返回 False 不抛异常）。
        ok_enc, buf = cv2.imencode(".png", vs.frame(force=True))
        if ok_enc:
            shot.write_bytes(buf.tobytes())
            print(f"  截图：{shot.relative_to(BASE)}")
        else:
            print("  ⚠ cv2.imencode 失败，没存图")
    except Exception as e:
        print(f"  ⚠ 截图失败：{type(e).__name__}: {e}")
        shot = None

    # ---- ③ dump OCR ----
    items = []
    for it in vs.items((0, 0, 1920, 1080)):
        t = (it.get("text") or "").strip()
        if not t:
            continue
        items.append({
            "text": t,
            "x": int(it.get("cx") or 0),
            "y": int(it.get("cy") or 0),
            "w": int(it.get("w") or 0),
            "h": int(it.get("h") or 0),
        })
    items.sort(key=lambda d: (d["y"], d["x"]))
    print(f"  OCR：{len(items)} 个文本元素")

    # ---- ④ 生成骨架 ----
    try:
        anchor_must = None
        for a in A.ANCHORS:
            nm = getattr(a, "name", None) or getattr(a, "page", "")
            if str(nm) == page:
                anchor_must = list(getattr(a, "must", ()) or ())
                break
    except Exception:
        anchor_must = None

    return {
        "_schema": 1,
        "_page": page,
        "_probed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "_reached": reached,
        "_shot": (str(shot.relative_to(BASE)) if shot else ""),
        "_screen_size": [1920, 1080],
        "_锚点": anchor_must,
        "_说明": (
            "每个元素的 `语义` 字段留空 —— 那是「懂这个界面的人」填的，"
            "工具只负责把看得见的东西如实记下来。"
            "语义可填：按钮 / 标签 / 标题 / 数值 / 状态灯 / 输入框。"
            "按钮请补 `后置`（点完之后什么必须成立）和 `状态`（存在=什么、消失=什么）。"
        ),
        "元素": [
            {
                "text": it["text"],
                "bbox": [it["x"], it["y"], it["w"], it["h"]],
                "语义": "",
                "后置": "",
                "状态": {},
            }
            for it in items
        ],
    }


def main() -> int:
    # **必须用 `core.cli._Parser`**（`TestArgErrorsUseCodeNine` 会拦裸 argparse）——
    # 它统一了 `ARGERR:` 前缀和 exit 9 的语义，40 个工具都用它。
    from core.cli import Parser
    ap = Parser(description="界面测绘：把一页固化进 ui_map/")
    ap.add_argument("--page", help="页面名（要和 anchors.py 里的名字一致）")
    ap.add_argument("--out", help="输出路径，默认 state/ui_map/<page>.json")
    ap.add_argument("--note", default="", help="备注（会写进 _note 字段）")
    ap.add_argument("--list", action="store_true", help="列出已测绘的页面")
    ap.add_argument("--anchors", action="store_true", help="列出所有可测的页面名")
    args = ap.parse_args()

    if args.anchors:
        from core import anchors as A
        print("可测的页面（来自 anchors.py）：")
        for a in A.ANCHORS:
            nm = getattr(a, "name", None) or getattr(a, "page", "")
            must = getattr(a, "must", ()) or ()
            print(f"  {str(nm):<16} 锚点={list(must)}")
        return 0

    if args.list:
        if not UI_MAP.exists():
            print("还没有任何测绘结果")
            return 0
        files = sorted(UI_MAP.glob("*.json"))
        print(f"已测绘 {len(files)} 个页面：")
        for f in files:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                n = len(d.get("元素") or [])
                done = sum(1 for e in (d.get("元素") or []) if e.get("语义"))
                print(f"  {f.stem:<16} {n:>3} 个元素，已标语义 {done:>3}")
            except Exception:
                print(f"  {f.stem:<16} （读不了）")
        return 0

    if not args.page:
        print("✘ 要么 --page，要么 --list / --anchors")
        return 9

    from core import Input, Ui, Vision
    ui = Ui(Vision(), Input())
    ui.start()

    print(f"=== 测绘「{args.page}」===")
    data = probe(ui, args.page)
    if args.note:
        data["_note"] = args.note

    out = pathlib.Path(args.out) if args.out else map_path(args.page)
    out.parent.mkdir(parents=True, exist_ok=True)
    # **走原子写**（`TestNoBareJsonWrite` 会拦裸 `write_text(json.dumps(...))`）——
    # 写到一半被杀会留下半截 JSON，读方 `except: return {}` 会让整份图消失。
    from core import atomic as _aw
    _aw.write_json(out, data)
    print(f"  ✔ 写入 {out.relative_to(BASE) if out.is_relative_to(BASE) else out}")
    print()
    print("  下一步：对着截图把 `语义` 填上（按钮要补 `后置` 和 `状态`）")
    if data.get("_shot"):
        print(f"  截图：{data['_shot']}")
    return 0 if data.get("_reached") else 4


if __name__ == "__main__":
    sys.exit(main())
