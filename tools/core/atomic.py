"""原子写：先写临时文件再 `os.replace`，避免半截 JSON。

## 为什么需要（BUG-064 / RT-REPORT 柱 3）

全仓 `grep -rn "os.replace" tools/` 原来是**空的** ——
所有 `state/*.json` 都是 `path.write_text(...)` 直接覆盖。

后果不是「写失败」，而是**写到一半断电/被杀就留下半截 JSON**：

```json
{"agent": "佩洛伊斯", "total": 24.0, "slots": [{"slot": 1, "se
```

而读取方（`json.loads` + `except: return {}`）会把它当成「空状态」，
于是数据**凭空消失**，而且没有任何报错。

`BUG-067`（`disc_progress` 坏 JSON 静默当空）和
`BUG-066`（指纹写盘非原子）是同一个病的两个症状。

## 做法

```python
tmp = path.with_suffix(path.suffix + ".tmp")
tmp.write_text(text, encoding="utf-8")
os.replace(tmp, path)          # ← 原子：要么是旧的，要么是新的，不会是半个
```

`os.replace` 在同一文件系统内是原子操作（Windows 上是 `MoveFileEx` + REPLACE）。

**顺带的好处**：任何时刻磁盘上的文件都是完整的——
即使进程在写入过程中被杀，读者看到的还是上一份好数据。
"""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import time
import uuid

__all__ = ["write_text", "write_json", "read_json"]


def write_text(path, text: str, encoding: str = "utf-8") -> None:
    """原子写文本。先写到**唯一临时文件**再 `os.replace`。

    ## 临时文件名必须唯一（BUG-245 的第二个 bug）

    原来固定用 `<path>.tmp` —— 单进程没问题，**两个进程同时写就互相踩**：

        A 写 x.tmp（写到一半）
        B 写 x.tmp（覆盖成自己的，也写到一半）
        A os.replace(x.tmp, x)   <- 搬走的是 **B 的半截内容**
        B os.replace(x.tmp, x)   <- x.tmp 已经没了，抛 FileNotFoundError
                                   （或 finally 里把别人的 tmp 删掉）

    实测并发 800 次之后目标文件**是空的** —— 「原子写」在并发下并不原子。

    现在临时名带 `pid` + `uuid`：每个写者有自己的 tmp，
    `os.replace` 对**同一个目标**仍然是原子的，谁最后完成谁生效。
    """
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(text, encoding=encoding)
        os.replace(tmp, p)
    finally:
        # **只删自己的那个 tmp** —— 别人的不能碰。
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass


def write_json(path, data, *, indent: int = 2, ensure_ascii: bool = False) -> None:
    """原子写 JSON。"""
    write_text(path, json.dumps(data, ensure_ascii=ensure_ascii, indent=indent))


def read_json(path, default=None):
    """读 JSON；**坏文件不静默当空**，而是抛出并说明是哪份文件。

    原来的写法到处都是：
    ```python
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}          # ← 半截 JSON 被当成「没有数据」
    ```
    这让「文件坏了」和「文件不存在」变成同一件事。

    需要「坏了也能继续」的调用方仍然可以自己接住异常，
    但至少**看得见是哪份文件坏了**。
    """
    p = pathlib.Path(path)
    if not p.exists():
        return default
    txt = p.read_text(encoding="utf-8")
    try:
        return json.loads(txt)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"{p.name} 不是合法 JSON（第 {e.lineno} 行第 {e.colno} 列）："
            f"{e.msg}。文件大小 {len(txt)} 字节。"
            f"这份文件可能被写到一半就中断了 —— 删掉它重跑一次即可。"
        ) from e


# ======================================================= 跨进程文件锁
#
# **为什么不用 `msvcrt.locking`**：那把锁是「锁文件的一段字节」，
# 要求所有参与者对同一个字节偏移加锁 —— 一旦某个程序（编辑器、
# 之前的旧版本）没按规矩来，行为就不可预期。
#
# 这里用「**独占创建**」：`O_CREAT|O_EXCL` 是文件系统的原子操作，
# 拿不到就说明别人持有。简单、跨平台、失败原因一目了然。

#: 拿不到锁时最多等多久（秒）。
LOCK_TIMEOUT = 10.0

#: 锁文件多久没更新就认为是**上一个进程崩了留下的**（秒）。
#:
#: 不加这个的话，一次 `Ctrl+C` 就能让这个文件**永久锁死** ——
#: 之后每次 append 都超时，而报错只说「等锁超时」，看不出要删 `.lock`。
LOCK_STALE = 60.0


@contextlib.contextmanager
def file_lock(path, timeout: float = LOCK_TIMEOUT):
    """对 `path` 加**跨进程**互斥锁（锁文件是 `path + ".lock"`）。

    ```
    with file_lock(p):
        ...
    ```

    拿不到锁会一直重试到 `timeout`，然后抛 `TimeoutError`。
    **超时不是静默继续** —— 静默继续就等于没有锁。
    """
    lock = pathlib.Path(str(path) + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout
    fd = None
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            # **看看是不是上一个进程崩了留下的**
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                age = 0.0
            if age > LOCK_STALE:
                try:
                    lock.unlink()
                except OSError:
                    pass
                continue
            if time.time() > deadline:
                raise TimeoutError(
                    f"等锁超时（{timeout:.0f} 秒）：{lock}\n"
                    f"  如果确定没别的进程在跑，删掉这个文件再试。")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            os.close(fd)
        except Exception:
            pass
        try:
            lock.unlink()
        except OSError:
            pass


def read_modify_write_json(path, fn, default=None, **kw):
    """在**锁内**做「读 → 改 → 写」，返回 `fn(data)` 的结果。

    `fn` 直接改传进来的对象即可（也允许返回新对象 —— 返回值会被写回）。

    ## 为什么必须包在一起（BUG-245）

    分开做的后果是「后写的覆盖先写的」：

        A 读 [1..100]
        B 读 [1..100]
        A 写 [1..100, A]
        B 写 [1..100, B]     <- A 那条没了

    实测双进程各 append 400 次 -> 只剩 80 条。
    """
    path = pathlib.Path(path)
    with file_lock(path):
        data = read_json(path, default)
        out = fn(data)
        if out is not None:
            data = out
        write_json(path, data, **kw)
        return data


# ==================================================== 单实例锁（BUG-176）
#
# `file_lock` 是「一段时间内互斥」，用完就放。而「同一时刻只允许一个工具
# 驱动游戏」需要的是**进程级独占**：拿到就一直持有，进程退出才放。
#
# 不加的后果（BUG-176）：`zzz_daily` 和 `zzz_grind` 同时跑，两边都在
# 「截图 → 判断 → 点击」，彼此的判断会错乱 —— 点到什么全凭运气。
# 文档里只写了「别并发跑两个会动游戏的工具」，**没有任何强制**。

#: 单实例锁的「怀疑失效」阈值（秒）。
#:
#: 拿到锁的进程崩了（没走到 `atexit`）会留下文件。比这个老就认为可抢占。
SINGLETON_STALE = 3600


def _pid_alive(pid: int) -> bool:
    """这个 PID 现在还活着吗（Windows）。查不了就当它死了。"""
    try:
        import ctypes
        # PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        try:
            # STILL_ACTIVE = 259
            code = ctypes.c_ulong(0)
            ok = ctypes.windll.kernel32.GetExitCodeProcess(
                h, ctypes.byref(code))
            return bool(ok) and code.value == 259
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return False


def acquire_singleton(path, what: str = ""):
    """拿一个**进程级独占锁**。拿不到就 `SystemExit(2)` 并说清谁占着。

    返回一个 `release()` 函数；同时**自动注册 `atexit`**，正常退出会释放。

    ```
    release = acquire_singleton(BASE / "state" / ".game.lock", "驱动游戏")
    ```
    """
    import atexit
    lock = pathlib.Path(str(path) + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)

    # 先看有没有人占着
    if lock.exists():
        try:
            info = json.loads(lock.read_text(encoding="utf-8"))
        except Exception:
            info = {}
        pid = info.get("pid")
        age = time.time() - lock.stat().st_mtime
        holder_alive = bool(pid) and _pid_alive(pid)
        if holder_alive and age < SINGLETON_STALE:
            who = info.get("what") or "另一个工具"
            since = info.get("since") or "?"
            print(f"✘ {what}被占着：{who}（PID {pid}，{since} 开始）")
            print(f"  锁文件：{lock}")
            print()
            print(f"  **同一时刻只能有一个工具驱动游戏。**")
            print(f"  两个一起跑，两边都在「截图 → 判断 → 点击」，")
            print(f"  彼此的判断会错乱 —— 点到什么全凭运气。")
            print()
            print(f"  要么等它跑完，要么确认它已经死了再删掉那个锁文件。")
            raise SystemExit(2)
        # 持有者死了 / 太老了 -> 抢占
        if lock.exists():
            try:
                lock.unlink()
            except OSError:
                pass

    fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, json.dumps({
            "pid": os.getpid(),
            "what": what,
            "since": time.strftime("%H:%M:%S"),
        }, ensure_ascii=False).encode("utf-8"))
    finally:
        os.close(fd)

    released = {"done": False}

    def release() -> None:
        if released["done"]:
            return
        released["done"] = True
        try:
            lock.unlink()
        except OSError:
            pass

    atexit.register(release)
    return release
