"""界面驱动层 —— 别的 agent 只需要「查表 + 调这里」，不问坐标和滚法。

## 为什么要有这一层（2026-12-01，用户问「别的 agent 怎么知道网格能滚」）

**「能滚」不是元素，是 affordance（可供性）。** 静态元素表表达不了它。

所以分两半：

    tools/ui_map/<页面>.json      **表**：这页有什么、哪里能滚、滚完等多久
    core/ui_driver.py             **库**：怎么滚、怎么判到底、怎么找目标

**别的 agent 只写：**

    from core.ui_driver import Page
    Page(ui, "装备页").scroll_to("音擎网格", target="兔能环")

**它不需要知道**滚轮滚几格、鼠标放哪、等多久、怎么判到底 ——
**那些都在表和这个文件里。**

## 滚动为什么这么麻烦

游戏里**没有 `scrollTop / scrollHeight` 可查**（网页有 DOM，我们没有）。
所以「到底了没」只能靠观测推断。三个候选：

| 判据 | 问题 |
|---|---|
| 滚 N 次就停 | **N 会变** —— 今天训练页就栽在这（12 下 vs 要 26 下） |
| 看到最后一个元素 | 需要先知道「最后一个是啥」，那要靠表 |
| **画面文本签名不变** | 滚了但什么都没变 = 到底。**不需要任何先验知识** ← 用这个 |

另外一条实测（`read_detail_all` 的注释里记着）：

    **不先把鼠标移到面板里，wheel 完全无效**
    （试过 wheel(-4)、PageDown、方向键，文本长度一直是 217 不变）

**所以表里的 `落点` 不是可选项，是必需项。**
"""
from __future__ import annotations

import json
import pathlib
import time

HERE = pathlib.Path(__file__).resolve().parent
BASE = HERE.parent.parent
UI_MAP = HERE.parent / "ui_map"


def load_map(page: str) -> dict:
    """读测绘图。没有就返回 `{}` —— **调用方据此判断「这页还没测」**。"""
    p = UI_MAP / f"{page}.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _signature(vs, region) -> str:
    """一块区域的「文本签名」—— 滚了没变就是到底了。"""
    try:
        return "|".join(
            (it.get("text") or "").strip()
            for it in vs.items(region)
            if (it.get("text") or "").strip())
    except Exception:
        return ""


class Page:
    """一个界面的句柄。**所有坐标都来自测绘图，调用方不写数字。**"""

    def __init__(self, ui, name: str):
        self.ui = ui
        self.name = name
        self.map = load_map(name)

    # ---------- 基本查询 ----------
    def mapped(self) -> bool:
        return bool(self.map)

    def scroll_regions(self) -> list:
        return list(self.map.get("可滚动区域") or [])

    def region(self, name: str) -> dict:
        for r in self.scroll_regions():
            if r.get("名称") == name:
                return r
        return {}

    def element(self, text: str) -> dict:
        """按**文案**找元素（语义定位，不是坐标定位）。"""
        for e in self.map.get("元素") or []:
            if e.get("text") == text:
                return e
        return {}

    # ---------- 滚动 ----------
    def scroll_to(self, region_name: str, target: str,
                  verbose: bool = True) -> bool:
        """在 `region_name` 这个可滚区域里滚，直到看见 `target`。

        **这是给别的 agent 用的入口。** 它不需要知道步长/等待/判据。

        返回 `True` = 看见了。`False` = 滚到底也没有（或没测过这个区域）。
        """
        r = self.region(region_name)
        if not r:
            if verbose:
                print(f"  ✘ 测绘图里没有「{region_name}」这个可滚区域 —— "
                      f"先跑 ui_probe.py 补测")
            return False

        vs, inp = self.ui.vs, self.ui.inp
        box = tuple(r.get("区域") or (0, 0, 1920, 1080))
        spot = r.get("落点") or (box[0] + 200, box[1] + 300)
        step = int(r.get("步长") or 3)
        wait = float(r.get("等待") or 1.0)
        limit = int(r.get("最多滚") or 40)

        # **滚之前先把鼠标移进去** —— 不移 wheel 无效（实测）
        try:
            inp.move(int(spot[0]), int(spot[1]))
            time.sleep(0.2)
        except Exception:
            pass

        last = None
        for i in range(limit):
            vs.frame(force=True)
            texts = [(it.get("text") or "").strip() for it in vs.items(box)]
            if any(target in t for t in texts if t):
                if verbose:
                    print(f"  第 {i} 屏找到「{target}」")
                return True

            sig = _signature(vs, box)
            if sig == last:
                if verbose:
                    print(f"  滚了 {i} 次到底了，没找到「{target}」")
                return False
            last = sig

            try:
                inp.wheel(-step, wait=wait)
            except Exception:
                return False
            time.sleep(0.2)

        if verbose:
            print(f"  滚到 {limit} 次上限，没找到「{target}」")
        return False

    # ---------- 点击 ----------
    def click(self, text: str, verify: str = "", verbose: bool = True) -> bool:
        """点一个元素。**`verify` 是后置条件** —— 点完必须出现它才算成功。

        **没有后置条件的点击 = 未校验的副作用**（今天就栽在这：
        `_select_once` 点了不验，返回 True 而屏幕上是别人）。
        """
        e = self.element(text)
        if not e:
            if verbose:
                print(f"  ✘ 测绘图里没有「{text}」这个元素")
            return False
        x, y = e["bbox"][0], e["bbox"][1]
        try:
            self.ui.inp.click(x, y, wait=2.0)
            self.ui.vs.frame(force=True)
        except Exception as ex:
            if verbose:
                print(f"  ✘ 点击异常：{type(ex).__name__}: {ex}")
            return False

        if not verify:
            if verbose:
                print(f"  ⚠ 点了「{text}」但没有后置条件 —— 不算成功")
            return False

        t = self.ui.vs.text((0, 0, 1920, 1080))
        ok = verify in t
        if verbose:
            print(f"  {'✔' if ok else '✘'} 点「{text}」-> "
                  f"{'出现' if ok else '没出现'}「{verify}」")
        return ok
