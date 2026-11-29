"""高级 UI 动作：把「看」和「动」组合成有语义的操作。

设计要点
========
* 所有读取都限定区域（见 core/vision.py 的性能说明）
* 每个动作后面尽量带校验，避免「按了但没生效」的假成功
* 滚动到目标、点击直到生效、按 B 脱离未知界面，这些常用套路都封装好了
"""
from __future__ import annotations

import time

from .vision import Vision, Region
from .input import Input


class Ui:
    def __init__(self, vision: Vision | None = None, inp: Input | None = None):
        self.vs = vision or Vision()
        self.inp = inp or Input()

    # ---------- 生命周期 ----------
    def start(self, readonly: bool = False) -> None:
        """准备工作：权限闸 + 前台 + 键鼠态

        **权限闸放这里**：所有会动游戏的工具都经过 Ui.start()。
        `is_admin()` 是确定性查询，不依赖任何注入结果 ——
        而 `SendInput` 的返回值在 UIPI 拦截下是看不出来的（返回 1）。
        """
        from .input import InputBlocked, is_admin

        # **只读不需要管理员，也不抢前台**（D7）。
        #
        # 原来盘点/出计划这些「只是看一眼」的工具也要过权限闸、还要把游戏
        # 顶到前台 —— 用户正在看别的窗口时会被硬抢走焦点。
        # 而它们根本不注入按键，权限闸对它们没有意义。
        if readonly:
            self._stopped = False
            return

        if not is_admin():
            # 打印干净的消息 + SystemExit(2)，不抛裸异常 ——
            # 那样新手看到 400 行堆栈，最后那段话被埋在最底下。
            # SystemExit 不打印 traceback，退出码也对。
            print("✘ 需要管理员权限")
            print("  没有管理员权限时，Windows UIPI 会静默丢弃所有按键/点击，")
            print("  工具不报错，而是白等到超时（实测 150~254 秒）。")
            print()
            print("  正确用法：右键终端 → 以管理员身份运行")
            print("  或跑项目根的：.\\admin.ps1")
            print("    它会自动提权重开，并列出常用命令")
            raise SystemExit(2)
        # **分辨率必须是 1920x1080**（BUG-122，2026-11-29）。
        #
        # 全项目所有坐标都是按 1080p 标定的：
        #   · `input.py` 把坐标直接加到客户区原点
        #   · `vision.py` 用 1080p 的 region 切帧（numpy 会**静默截断**）
        #
        # 而 `live.find_window()` 的准入线只是 `MIN_W, MIN_H = 1280, 720` ——
        # **1280x720 也能通过**，然后**每一次点击都落在错的位置**。
        #
        # 这时候工具不会报错，它会「正常」跑完，把游戏点得一团糟。
        # 宁可**这里就退出**。
        #
        # `readonly=True`（盘点/出计划）在上面的分支已经返回了 ——
        # 它们不点击，分辨率不对也只是读歪，不需要挡。
        try:
            from . import live as _live
            _w = _live.find_window()
        except Exception:
            _w = None
        if _w and not (_w.get("w") == 1920 and _w.get("h") == 1080):
            print("✘ **游戏窗口不是 1920x1080** —— 所有坐标都会点错位置")
            print(f"  现在：{_w.get('w')}x{_w.get('h')}")
            print("  这个项目的每一个坐标都是按 1920x1080 标定的：")
            print("    输入直接加到客户区原点；截图按 1080p 的 region 切（会静默截断）")
            print()
            print("  改分辨率：游戏内 设置 → 图像 → 分辨率 → 1920x1080（窗口化）")
            print("  改完重跑。**不改成 1080p 就不要继续** —— 会点坏。")
            raise SystemExit(2)

        # **单实例锁**（BUG-176）：同一时刻只允许一个工具驱动游戏。
        #
        # 放在这里而不是每个工具里 —— `Ui.start()` 是**所有会动游戏的工具的
        # 唯一入口**（上面那段权限闸注释就是靠这个前提）。
        #
        # 只读模式在更上面就 return 了，所以两个盘点工具并存不受影响。
        #
        # 不加的后果：`zzz_daily` 和 `zzz_grind` 同时跑，两边都在
        # 「截图 → 判断 → 点击」，彼此的判断会错乱 —— 点到什么全凭运气。
        # 文档只写了「别并发跑」，**没有任何强制**。
        if not getattr(self, "_singleton", None):
            from . import atomic as _atomic
            from pathlib import Path as _P
            # `acquire_singleton` 会自己在后面加 `.lock`，所以这里给不带后缀的名字。
            _lock = _P(__file__).resolve().parent.parent.parent / "state" / ".game"
            self._singleton = _atomic.acquire_singleton(_lock, "驱动游戏")

        import live
        # **抢前台的返回值不能丢**（BUG-032）。
        #
        # 原来直接 `live.foreground(...)` —— 抢不到也往下走，
        # 于是「截图截到的是遮挡物」，而后面每一步都基于那张图判断。
        # `Vision._ensure_foreground` 每次抓帧也会再抢一次并检查，
        # 但**那一步失败时它只返回旧帧**，调用方看不出根因。
        #
        # 这里抢一次并明确告警：抢不到多半是别的程序全屏独占 / 有弹窗
        # 抢焦点 / 游戏以更高权限运行 —— 用户看到这句话就知道该关什么。
        if not live.foreground(self.vs.win):
            print("⚠ 抢不到前台 —— 后面截到的可能是别的窗口")
            print("  常见原因：别的程序全屏独占 / 有弹窗抢焦点 / 游戏权限更高")
            print("  工具会继续，但如果一直判不出界面，先手动把游戏窗口点出来。")
        # 抢前台之后游戏有焦点切换 + 淡入动画。固定 sleep(0.3) 不够 ——
        # 第一帧常常是过渡画面，describe() 会判成「未知界面」，
        # 而 reset_to_world 拿到「未知」就会立刻按 ESC，
        # ESC 在大世界是「打开菜单」，越按越不像 → 反复重试（实测多花 28 秒）。
        # 用 wait_still 等画面真的不动，比猜一个固定秒数可靠。
        try:
            self.vs.wait_still(quiet=0.25, timeout=2.5)
        except Exception:
            time.sleep(0.5)          # wait_still 不可用时退回固定等待
        self.inp.mouse_mode()
        # 切输入模式本身也会让画面变一下，再稳一次
        try:
            self.vs.wait_still(quiet=0.2, timeout=1.5)
        except Exception:
            time.sleep(0.3)
        self.vs.frame(force=True)

        # **异常退出也要把输入模式还原**（E11）。
        #
        # `start()` 会把游戏从手柄态切成键鼠态（`mouse_mode()`），
        # 而 `back_until()` 之类的动作还会临时切回手柄态。
        # 如果进程在那中间崩了 / 被 Ctrl+C / 断电，
        # **游戏就停在那个中间状态** —— 用户拿手柄玩发现没反应，
        # 或者工具下次跑时鼠标注入不生效。
        #
        # 现在把恢复挂到 `atexit`：正常退出、异常退出、SystemExit 都会走。
        # 进程被强杀（taskkill /F）时仍然无效，那是操作系统的保证边界。
        self._stopped = False
        import atexit as _atexit
        try:
            _atexit.register(self.stop)
        except Exception:
            pass
        try:
            import signal as _sig

            def _sig_handler(_signum, _frame):
                self.stop()
                raise SystemExit(130)

            # 只接管 SIGINT；SIGTERM 在 Windows 上行为不同，不碰
            _sig.signal(_sig.SIGINT, _sig_handler)
        except Exception:
            pass

    def stop(self) -> None:
        """把输入模式还原成键鼠态。**可重复调用**（atexit 和正常路径都会走）。"""
        if getattr(self, "_stopped", False):
            return
        self._stopped = True
        try:
            self.inp.mouse_mode()
        except Exception:
            pass
        # **把单实例锁放掉**（2026-11-29 实测）。
        #
        # 原来 `stop()` 只还原输入模式，锁要等进程退出时
        # `acquire_singleton` 注册的 `atexit` 才放。
        #
        # 后果：`zzz_gap` 读完缺口、刷完本，**在同一进程里** spawn
        # `zzz_daily` —— 子进程看到锁还在，直接拒绝：
        #
        #     同一时刻只能有一个工具驱动游戏。
        #
        # 而父进程此刻**已经不需要**驱动游戏了（它只是要启动子进程）。
        #
        # 所以 `stop()` 就该放锁 —— 它的语义本来就是「我用完了」。
        # `release` 是幂等的（`atexit` 再调一次也没事）。
        try:
            _rel = getattr(self, "_singleton", None)
            if _rel is not None:
                _rel()
                self._singleton = None
        except Exception:
            pass

    # ---------- 点击 ----------

    def _blocked(self) -> bool:
        """被遮挡时**不许点**（BUG-050，2026-11-29）。

        ## 为什么这是安全闸，不是洁癖

        `Vision._ensure_foreground()` 在抢不到前台时会把 `self.occluded`
        标起来，`ui.start()` 也打印「⚠ 抢不到前台 —— 后面截到的可能是别的窗口」——
        **然后继续跑**。

        而 `click_text` / `click_until` / `click_template` / `click_xy`
        **完全不看这个标记**。也就是说：

        > **识别层知道「我在读别人的画面」，动作层不知道。**

        后果不是「点了没反应」，是**点在别人的窗口上**：剪贴板里那个词
        是不是「确认」、坐标落在哪，全靠运气。而 `zzz_disc_cycle --recycle`
        按下去就是**不可逆拆解**。

        ## 为什么不是 fail-open

        `Vision` 那边查不到窗口状态时是 **fail-closed**（按「被遮挡」处理）。
        动作层跟着 fail-closed 才一致：**看不见就不动**。

        代价是「游戏真在前台但探测抽风」时会少点几下 —— 那可以重试；
        反过来点错一次**收不回来**。
        """
        if not getattr(self.vs, "occluded", False):
            return False
        if not getattr(self, "_blocked_warned", False):
            self._blocked_warned = True
            print("  ✘ 游戏窗口被遮挡（或查不到前台状态）—— **这次点击不下发**")
            print("     识别层已经在读别人的画面了，这时点下去落在哪全靠运气。")
            print("     把游戏窗口切到最前面再重跑。")
        return True

    def click_text(self, keyword: str, region: Region, *, exact: bool = False,
                   wait: float = 0.35, quiet: bool = True) -> bool:
        if self._blocked():
            return False
        hit = self.vs.find(keyword, region, exact=exact)
        if not hit:
            if quiet:
                print(f"  [ui] 区域内没找到「{keyword}」")
            return False
        self.inp.click_item(hit, wait=wait)
        return True


    def click_until(self, keyword: str, region: Region,
                    expect_region: Region, expect: str,
                    tries: int = 3, wait: float = 0.4) -> bool:
        """点不到预期结果就重试（界面偶尔不响应第一下）。"""
        if self._blocked():
            return False
        for i in range(tries):
            if self.click_text(keyword, region, wait=wait):
                if self.vs.wait_for(expect_region, expect, timeout=4.0):
                    return True
            time.sleep(0.25)
        return False

    def click_template(self, name: str, *, wait: float = 0.5,
                       pad: int = 40, fallback_xy: tuple[int, int] | None = None) -> bool:
        """按模板点固定按钮；找不到就退回坐标（如果有给）。"""
        if self._blocked():
            return False
        hit = self.vs.template_at(name, pad=pad)
        if hit:
            self.inp.click(hit[0], hit[1], wait=wait)
            return True
        if fallback_xy:
            self.inp.click(fallback_xy[0], fallback_xy[1], wait=wait)
            return True
        return False

    def click_xy(self, x: int, y: int, wait: float = 0.35) -> None:
        if self._blocked():
            return False
        self.inp.click(x, y, wait=wait)

    # ---------- 滚动 ----------
    def scroll_to(self, keyword: str, region: Region, *,
                  watch: Region | None = None, max_notches: int = 12,
                  direction: int = -1) -> bool:
        """滚动列表直到出现目标文字。direction=-1 向下，+1 向上。"""
        watch = watch or region
        for _ in range(max_notches):
            if self.vs.has(watch, keyword):
                return True
            self.inp.wheel(direction, wait=0.4)
            self.vs.frame(force=True)
        return self.vs.has(watch, keyword)


    # ---------- 手柄 ----------
    def press(self, button: str, wait: float = 0.45) -> None:
        self.inp.pad_tap(button, wait=wait)


    # ---------- 校验 ----------
    def wait_for(self, region: Region, *keywords: str, timeout: float = 8.0) -> bool:
        return self.vs.wait_for(region, *keywords, timeout=timeout)

    def ensure(self, region: Region, *keywords: str) -> bool:
        return self.vs.has(region, *keywords)

    def back_until(self, region: Region, *keywords: str, limit: int = 8) -> bool:
        """连续按 B 直到出现目标文字（脱离未知界面）。按完切回键鼠态。"""
        for _ in range(limit):
            if self.vs.has(region, *keywords):
                self.inp.mouse_mode()
                return True
            self.inp.pad_tap("b", wait=0.9)
        ok = self.vs.has(region, *keywords)
        self.inp.mouse_mode()
        return ok
