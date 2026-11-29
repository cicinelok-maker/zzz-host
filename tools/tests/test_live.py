"""**需要游戏窗口**的测试 —— 故意**不**进 `run_tests`。

## 为什么单独放一个文件（BUG-105，2026-11-29）

`run_tests.py` 的契约是「**不碰游戏**」—— 干净机器上也能全绿。
而 `test_window_rect_matches_find_window` 要**真的读游戏窗口**：

```python
w = live.find_window()
if not w:
    self.skipTest("游戏没开")
```

于是它**两种结果都进 `✔ 全部通过`**：

· 游戏开着 -> 读真窗口，比一次矩形
· 游戏没开 -> **skip**

**一条「跳过也算绿」的测试，在 CI / 干净机器上等于不存在。**

## 怎么跑

```bash
python -m unittest tools.tests.test_live -v
```

**要游戏开着，而且窗口在前台。**

## 谁保证它没被搬回去

`test_core.py` 里的 `TestUnitTestsDoNotTouchTheGame` ——
它会扫 `test_core.py` 自己，发现 `live.find_window()` / `Vision()` / `Input()`
就红。
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))


class TestWindowRectMatchesFindWindow(unittest.TestCase):
    """**不变量**：`window_rect(hwnd)` 必须和 `find_window()` 对齐。

    这条是回归防线 —— 谁把 `window_rect` 改成 `GetWindowRect`
    （看着更自然），这里会红。

    **需要游戏窗口**，所以不在 `run_tests` 里（见模块 docstring）。
    """

    def test_window_rect_matches_find_window(self):
        import live

        w = live.find_window()
        if not w:
            self.skipTest("游戏没开 —— 这条要到 tools/tests/test_live.py 里跑")
        r = live.window_rect(w["hwnd"])
        self.assertIsNotNone(r, "window_rect 拿不到窗口矩形")
        self.assertEqual(
            (r["x"], r["y"], r["w"], r["h"]),
            (w["x"], w["y"], w["w"], w["h"]),
            "window_rect 和 find_window 不一致 —— "
            "多半是用了 GetWindowRect（含边框）而不是客户区")
