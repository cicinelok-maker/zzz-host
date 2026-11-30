"""**需要游戏窗口**的测试 —— 故意**不**进 `run_tests`。

## 为什么单独放一个文件（BUG-105，2026-11-29）

`run_tests.py` 的契约是「**不碰游戏**」—— 干净机器上也能全绿。
而这里的用例要**真的读游戏窗口**：

```python
w = live.find_window()
if not w:
    self.skipTest("游戏没开")
```

于是它**两种结果都进 `✔ 全部通过`**：
游戏开着就去真读，游戏没开就 skip。

**一条「跳过也算绿」的测试，在 CI / 干净机器上等于不存在。**

## 那为什么还要写（2026-11-30 扩充）

因为**这几十轮里所有真机问题都是用户发现的，没有一条是测试发现的**：

| 真机问题 | 单元测试能发现吗 |
|---|---|
| 卡芙卡/11号/席德 在网格里但「选不中」 | **不能** —— 没有游戏就没有那些 OCR 输出 |
| OCR 把「柳」读成 `5柳`、「真斗」读成 `A 真斗 ②` | **不能** |
| 「奥菲丝&鬼火」读成 `奥菲丝&「` | **不能** |
| 橘福福的四件套我们写错了 | **不能** |

**这一层没法进 CI，但可以「发版前手动跑一次」。** 所以这里放的是
**「跑一次能立刻看出环境/接口有没有坏」** 的那几条 —— 不追求覆盖率。

## 怎么跑

```bash
python -m unittest tools.tests.test_live -v          # 只跑轻的
LIVE_NAV=1 python -m unittest tools.tests.test_live -v   # 加上导航类（会动界面）
```

**`LIVE_NAV=1` 那批**会打开养成指南、滚代理人网格 —— **不动任何游戏数据**
（不花电量、不花材料、不换盘），但**会改变当前界面**。

## 谁保证它没被搬回去

`test_core.py` 里的 `TestUnitTestsDoNotTouchTheGame` ——
它会扫 `test_core.py` 自己，发现 `live.find_window()` / `Vision()` / `Input()`
就红。
"""
import os
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

#: 导航类用例的开关 —— 它们会动界面（开养成指南、滚代理人网格）
NAV = os.environ.get("LIVE_NAV") == "1"


def _win():
    """游戏窗口；没开就 skip 整条用例。"""
    import live
    w = live.find_window()
    if not w:
        raise unittest.SkipTest("游戏没开")
    return w


class TestWindowRectMatchesFindWindow(unittest.TestCase):
    """**不变量**：`window_rect(hwnd)` 必须和 `find_window()` 对齐。

    这条是回归防线 —— 谁把 `window_rect` 改成 `GetWindowRect`
    （看着更自然），这里会红。
    """

    def test_window_rect_matches_find_window(self):
        import live

        w = _win()
        r = live.window_rect(w["hwnd"])
        self.assertIsNotNone(r, "window_rect 拿不到窗口矩形")
        self.assertEqual(
            (r["x"], r["y"], r["w"], r["h"]),
            (w["x"], w["y"], w["w"], w["h"]),
            "window_rect 和 find_window 不一致 —— "
            "多半是用了 GetWindowRect（含边框）而不是客户区")


class TestResolutionGate(unittest.TestCase):
    """`Ui.start()` 必须**硬拒**非 1920×1080（BUG-122）。

    ## 为什么这条要在真机上

    `Ui.start()` 的分辨率闸是 `SystemExit(2)`。单元测试可以 mock 掉尺寸，
    但**那验的是「我 mock 的对不对」**，不是「真窗口下这道闸在不在」。
    """

    def test_game_is_1920x1080(self):
        w = _win()
        self.assertEqual(
            (w["w"], w["h"]), (1920, 1080),
            f"游戏窗口是 {w['w']}x{w['h']}，不是 1920x1080 —— "
            f"所有坐标都按 1920x1080 标定，别的分辨率会全部点错位置")

    def test_ui_start_accepts_it(self):
        """在 1920x1080 下 `Ui.start()` 不许 exit。"""
        from core import Input, Ui, Vision
        vs, inp = Vision(), Input()
        ui = Ui(vs, inp)
        try:
            ui.start()          # 不是 1920x1080 会 SystemExit(2)
        except SystemExit as e:
            self.fail(f"Ui.start() 在 1920x1080 下 exit {e.code} —— "
                      f"分辨率闸误判了")


class TestVisionReadsReality(unittest.TestCase):
    """OCR 这一层：形状对、能读到字、缓存会刷新。"""

    def test_frame_shape(self):
        import numpy as np
        from core import Vision
        vs = Vision()
        img = vs.frame(force=True)
        self.assertIsInstance(img, np.ndarray)
        self.assertEqual(
            img.shape[:2], (1080, 1920),
            f"frame() 形状是 {img.shape}，不是 (1080, 1920, 3)")

    def test_frame_force_is_fresh(self):
        """`force=True` 必须拿到**新**帧（BUG-067 的同一类问题）。"""
        import numpy as np
        from core import Vision
        vs = Vision()
        a = vs.frame(force=True).copy()
        b = vs.frame(force=True)
        # 两帧**可能**一样（画面真没变），所以只验「不是同一个对象」
        self.assertIsNot(a, b,
                         "frame(force=True) 两次返回同一个数组 —— 走了缓存")

    def test_ocr_finds_something(self):
        """整屏 OCR 至少要读到几十行字 —— 读不到说明 OCR 链路坏了。"""
        from core import Vision
        vs = Vision()
        vs.frame(force=True)
        items = vs.items((0, 0, 1920, 1080))
        self.assertGreater(
            len(items), 10,
            f"整屏只读到 {len(items)} 个 OCR 框 —— OCR 链路可能断了")


class TestAgentNameNormalization(unittest.TestCase):
    """名字归一 —— 这几轮踩得最多的一块，**不需要游戏也能验**（放这儿是因为同类）。

    ## 踩过的具体形态

    ```
    '5柳'         <- 单字角色，OCR 把等级数混进来
    'A 真斗 ②'    <- 名字被稀有度字母和圈号包住
    '奥菲丝&「'   <- 长名字被截断，鬼火读成左书名号
    ```
    """

    def test_match_known_name_handles_ocr_noise(self):
        import zzz_guide as g
        cases = {
            "5柳": "柳",
            "A 真斗 ②": "真斗",
            "奥菲丝&「": "奥菲丝&鬼火",
            "星徽·比利": "星徽·比利",       # 最长优先，不能被「比利」抢走
            "零号·安比": "零号·安比",
        }
        for raw, want in cases.items():
            got = g._match_known_name(raw)
            self.assertEqual(
                got, want, f"{raw!r} 应该归一成 {want!r}，实际 {got!r}")


# ================================================================
# 下面是**导航类** —— 会动界面，要 `LIVE_NAV=1`
# ================================================================

@unittest.skipUnless(NAV, "要 LIVE_NAV=1（会动界面）")
class TestGuideNavigation(unittest.TestCase):
    """打开养成指南、读当前角色、在网格里找一个已知角色。

    **不动任何游戏数据** —— 不花电量、不花材料、不换盘。
    但会改变当前界面（从哪来回哪去，最后按 ESC）。
    """

    @classmethod
    def setUpClass(cls):
        from core import Input, Ui, Vision
        cls.vs, cls.inp = Vision(), Input()
        cls.ui = Ui(cls.vs, cls.inp)
        cls.ui.start()
        _win()

    def test_open_guide(self):
        import zzz_guide as g
        self.assertTrue(g.open_guide(self.ui),
                        "打不开养成指南 —— 导航链坏了")

    def test_current_agent_is_a_real_one(self):
        import zzz_guide as g
        name = g.current_agent(self.ui)
        self.assertTrue(
            g._is_real_agent(name),
            f"current_agent() 读到 {name!r}，不在角色库里 —— "
            f"名字归一那一层坏了")

    def test_find_in_grid_finds_a_known_agent(self):
        """**逐项查找**必须在网格里找到一个真实角色（BUG-002 那一类）。"""
        import zzz_guide as g
        self.assertTrue(g.open_guide(self.ui))
        self.vs.frame(force=True)
        self.inp.move(900, 600)
        for _ in range(15):
            self.inp.wheel(6, wait=0.3)
        self.vs.frame(force=True)
        # 从角色库里挑一个肯定有的
        import json
        meta = json.loads((pathlib.Path(__file__).resolve().parent.parent
                           / "disc_meta.json").read_text(encoding="utf-8"))
        target = next(iter(sorted(meta.get("角色") or {})))
        hit = g.find_in_grid(self.vs, target)
        self.assertIsNotNone(
            hit, f"网格里找不到 {target!r} —— find_in_grid 坏了")

    def tearDown(self):
        try:
            self.inp.key("esc", wait=0.8)
        except Exception:
            pass
