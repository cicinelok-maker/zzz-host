"""MCP 服务器：把这套 CLI 工具暴露给任何 MCP 客户端（DSH / Claude / Cursor…）。

## 为什么（用户问「能做成 DSH 插件吗」）

DSH 的 MCP bundle 支持 `transport: stdio` —— 只要有个说 MCP 协议的程序，
就能挂上去，里面的工具会直接变成 agent 可调用的 tool。

本项目全是 Python CLI，包一层 MCP 就通用了：
**任何支持 MCP 的客户端都能用**，不只 DSH。

## 协议（MCP over stdio）

```
← {"jsonrpc":"2.0","id":1,"method":"initialize","params":{...}}
→ {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":...,
                                     "serverInfo":{...},
                                     "capabilities":{"tools":{}}}}
← {"jsonrpc":"2.0","method":"notifications/initialized"}
← {"jsonrpc":"2.0","id":2,"method":"tools/list"}
→ {"jsonrpc":"2.0","id":2,"result":{"tools":[{name,description,inputSchema}]}}
← {"jsonrpc":"2.0","id":3,"method":"tools/call",
   "params":{"name":"zzz_resource_check","arguments":{"agent":"佩洛伊斯"}}}
→ {"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"..."}],
                                     "isError":false}}
```

消息用 `Content-Length` 头？**不用** —— MCP stdio 用「一行一个 JSON」。

## 工具设计

**不把 36 个 CLI 全暴露** —— 太多会淹没 agent。只暴露 9 个高层工具：

```
zzz_environment    环境自检（配置/OCR/角色）
zzz_launch         确保游戏开着
zzz_read_status    读角色状态（结构化）
zzz_read_resource  读电量/母盘（结构化）
zzz_plan           换装建议（结构化）
zzz_daily_plan     今日计划（不动游戏）
zzz_daily_run      跑一轮完整养成（有副作用，需 confirm）
zzz_list_agents    列出支持的角色
zzz_scan_roster   扫账号上实际有哪些角色（要游戏开着）
```

## 安全

**破坏性工具（会花电量/材料）必须传 `confirm: true`**，
否则只返回「将要做什么」不执行。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(HERE))

from core.paths import one_dragon_python, one_dragon_env  # noqa: E402
from core.game_cfg import DEFAULT_AGENT as _DEFAULT_AGENT  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "zzz-host"
SERVER_VERSION = "1.0.0"


# ============================================================ 工具定义

def _tool(name, desc, props=None, required=None) -> dict:
    return {
        "name": name,
        "description": desc,
        "inputSchema": {
            "type": "object",
            "properties": props or {},
            "required": required or [],
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool(
        "zzz_environment",
        "检查运行环境：路径配置、OneDragon OCR 模块、角色配置。"
        "任何操作前先调这个，失败就不要继续。",
    ),
    _tool(
        "zzz_launch",
        "确保绝区零在运行。没开就启动客户端、等窗口、自动点「进入游戏」到世界。"
        "约 72 秒。已在运行时直接返回。",
        {"timeout_s": {"type": "integer", "minimum": 30, "maximum": 600,
                       "default": 180,
                       "description": "等窗口出现最多多少秒"}},
    ),
    _tool(
        "zzz_read_status",
        "读角色当前养成状态（**返回文本摘要**；完整结构在 state/status_<角色>.json，那才是 JSON）：6 个位号的套装/等级/主词条/"
        "副词条/有效值 + 主词条判定 + 质量分 + 技能等级。",
        {"agent": {"type": "string",
                   "description": "角色名，如 XXX（见 zzz_list_agents）",
                   "default": _DEFAULT_AGENT}},
        # `agent` 有默认值（`ZZZ_AGENT` > config 的 default > 内置默认），
        # 所以**不放进 required** —— 否则「必填」和「有默认」互相矛盾（BUG-227）。
    ),
    _tool(
        "zzz_read_resource",
        "读当前资源（**返回文本摘要**）：电量 / 上限 / 母盘数。",
    ),
    _tool(
        "zzz_plan",
        "算 4+2 最优换装方案（**返回文本表格**；方案同时写进 state/plan.json）。主词条不适合角色的盘会被排除。"
        "只出方案，不换装。",
        {"agent": {"type": "string", "default": _DEFAULT_AGENT}},
        # `agent` 有默认值（`ZZZ_AGENT` > config 的 default > 内置默认），
        # 所以**不放进 required** —— 否则「必填」和「有默认」互相矛盾（BUG-227）。
    ),
    _tool(
        "zzz_daily_plan",
        "今天的养成计划（纯文本）：盘点 / 缺口 / 电量规划 / 动作建议。"
        "不动游戏数据，安全。",
        {"agent": {"type": "string", "default": _DEFAULT_AGENT}},
        # `agent` 有默认值（`ZZZ_AGENT` > config 的 default > 内置默认），
        # 所以**不放进 required** —— 否则「必填」和「有默认」互相矛盾（BUG-227）。
    ),
    _tool(
        "zzz_daily_run",
        "跑一轮完整养成：刷本 + 提升 + 换装 + 回收，会消耗电量和材料。"
        "**必须传 confirm=true 才真跑**，否则只返回计划。",
        {
            # **默认角色只有一个真相**（E16 同类）：`core.game_cfg.DEFAULT_AGENT`。
            # 写死作者自己的角色名，朋友的机器上 MCP 客户端会带着一个
            # 他账号上没有的名字调过来。
            "agent": {"type": "string", "default": _DEFAULT_AGENT},
            "confirm": {"type": "boolean", "default": False,
                        "description": "true 才真执行，false 只出计划"},
            "skip": {"type": "string", "default": "",
                     "description": "跳过的步骤，逗号分隔：wengine,level,skill,core,disc,farm"},
        },
        # `agent` 有默认值（`ZZZ_AGENT` > config 的 default > 内置默认），
        # 所以**不放进 required** —— 否则「必填」和「有默认」互相矛盾（BUG-227）。
    ),
    _tool(
        "zzz_scan_roster",
        "扫用户账号上有哪些角色（需游戏开着，实测约 6 分钟）。"
        "第一次用时先调这个，把结果当菜单给用户选。"
        "和 zzz_list_agents 不同：那个列的是配置库（64 个），这个是账号实际有的。",
    ),
    _tool(
        "zzz_list_agents",
        "列出 disc_meta.json 里配好的角色，以及每个的四件套/主词条要求。",
    ),
]


# ============================================================ 执行

def _truthy(v) -> bool:
    """把 MCP 客户端可能发来的各种「真」统一成 bool。

    只有明确表示「是」的才算真：
    · ``True``（真正的布尔）、数字 1
    · 字符串 true / 1 / yes / y / on / 是（不区分大小写）

    其他一律 False —— 包括 ``"false"``、``"0"``、``"no"``、``None``、空串。

    为什么需要（BUG-158）：原来写的是 ``if not args.get("confirm")``，
    而 MCP 客户端可能把布尔值发成字符串 ``{"confirm": "false"}`` ——
    ``not "false"`` 是 False，于是直接放行去跑 ``--run``，
    花掉电量和材料。这就是「以为只出计划，实际全跑了」。
    """
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v == 1
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "y", "on", "是")
    return False


def _run(cmd: list[str], timeout: int = 3600) -> tuple[int, str]:
    """跑一个 CLI，返回 (退出码, 输出)。"""
    env = dict(__import__("os").environ)
    env.update(one_dragon_env())
    env["PYTHONIOENCODING"] = "utf-8"

    # **超时要把整棵进程树杀掉**（BUG-157）。
    #
    # `subprocess.run(..., timeout=)` 超时时只 `kill()` **直接子进程** ——
    # 而我们的子进程是 `zzz_daily.py`，它会再起 OneDragon 的 python 去动游戏。
    # 杀掉中间那一层，孙进程还活着，**继续注入键鼠**。
    #
    # 这里用 Popen + 独立的进程组，超时时 `taskkill /T` 连子孙一起收掉。
    proc = None
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(BASE), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
        )
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, (out or "") + (err or "")
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        return 124, f"超时（{timeout} 秒），已连带子进程一起终止"


def _kill_tree(proc) -> None:
    """杀掉 proc 及其全部子孙。杀不掉也要尝试两轮。"""
    if proc is None:
        return
    pid = getattr(proc, "pid", None)
    if pid:
        try:
            # /T = 连子孙进程，/F = 强制
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=30)
        except Exception:
            pass
    try:
        proc.kill()                     # taskkill 不在了就退一步
    except Exception:
        pass
    try:
        proc.communicate(timeout=10)    # 收尸，避免僵尸
    except Exception:
        pass


def _py() -> str:
    p = one_dragon_python()
    return p or sys.executable


def _read_state(name: str) -> dict | list | None:
    p = BASE / "state" / name
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


#: **退出码的含义**（BUG-160）。
#:
#: MCP 的返回值只有「文本 + 一个布尔」，所以 `zzz_*` 那套 0~9 的语义
#: 一到边界就被压成 `rc != 0` —— 客户端**分不出**「需要人登录」和「一般失败」。
#:
#: 而这套语义是真的有用：`6 需要人工登录` 的正确处理是**叫人来**，
#: 重试一百次也没用；`1 一般失败` 重试一次常常就过。
#:
#: 所以把退出码的**含义**写进返回文本 —— 文本是 MCP 唯一的富通道。
_EXIT_MEANING = {
    0: "成功",
    1: "一般失败",
    2: "配置缺失",
    3: "选不中角色",
    4: "到不了目标界面",
    5: "等窗口/条件超时（游戏没开也走这个）",
    6: "**需要人工登录 —— 不要重试，叫人**",
    7: "等进入游戏超时",
    8: "读不到数据",
    9: "参数写错",
    124: "超时（已连带子进程一起终止）",
}


def _tail(rc: int) -> str:
    """给结果文本加一行退出码释义。客户端可以按需忽略。"""
    m = _EXIT_MEANING.get(rc)
    if m is None:
        return f"\n（exit={rc}）"
    return f"\n（exit={rc} {m}）"


def call_tool(name: str, args: dict) -> tuple[str, bool]:
    """执行一个工具，返回 (文本结果, 是否出错)。"""
    # 角色名必须能解析，不能静默当默认角色 ——
    # MCP 客户端传空/错名时，按佩洛伊斯跑会得到完全错误的结果。
    raw = (args.get("agent") or "").strip()
    if raw:
        try:
            from core.agent_cfg import resolve_agent
            agent = resolve_agent(raw)
            if agent != raw:
                # **纠正要让人看见**（BUG-163）。
                #
                # 原来算进 `out_note` 然后**从来没用** —— 先是一句
                # `_ = out_note  # 后面各分支用 agent 即可`，
                # 后来连那句都没了，变成一个**静默的死变量**。
                #
                # 现在打到 stderr：MCP 的 stdio 协议里 stdout 只能有 JSON，
                # 所以 stderr 是**唯一**合法的日志通道 —— 人看服务端日志时
                # 能知道「客户端说的名字被纠正了」，而协议结构一点不动。
                print(f"[mcp] 角色名「{raw}」→「{agent}」", file=sys.stderr)
        except Exception as e:
            return f"✘ {e}", True
    else:
        from core.game_cfg import DEFAULT_AGENT
        agent = DEFAULT_AGENT

    if name == "zzz_environment":
        rc, out = _run([_py(), "-u", str(HERE / "check_config.py")], 300)
        return out.strip() + _tail(rc), rc != 0

    if name == "zzz_launch":
        t = int(args.get("timeout_s") or 180)
        rc, out = _run([_py(), "-u", str(HERE / "zzz_launch.py"),
                        "--timeout", str(t)], t + 120)
        return out.strip() + _tail(rc), rc != 0

    if name == "zzz_read_status":
        rc, out = _run([_py(), "-u", str(HERE / "zzz_status.py"),
                        agent, "--json"], 2400)
        if rc != 0:
            return out.strip() + _tail(rc), True
        st = _read_state(f"status_{agent}.json")
        if st:
            return json.dumps(st, ensure_ascii=False, indent=1), False
        return out.strip(), False

    if name == "zzz_read_resource":
        rc, out = _run([_py(), "-u", str(HERE / "zzz_resource.py"),
                        "check", "--json"], 1200)
        # 取最后一行 JSON
        for line in reversed(out.strip().splitlines()):
            line = line.strip()
            if line.startswith('{"ok"'):
                return line + _tail(rc), rc != 0
        return out.strip() + _tail(rc), rc != 0

    if name == "zzz_plan":
        rc, out = _run([_py(), "-u", str(HERE / "zzz_plan.py"), agent], 2400)
        return out.strip() + _tail(rc), rc != 0

    if name == "zzz_daily_plan":
        rc, out = _run([_py(), "-u", str(HERE / "zzz_disc_daily.py"), agent], 2400)
        return out.strip() + _tail(rc), rc != 0

    if name == "zzz_daily_run":
        # **计划要用真正的总编排出**（BUG-161）。
        #
        # 原来这里跑的是 `zzz_disc_daily.py` —— 它只算**驱动盘那一步**，
        # 而 `zzz_daily --run` 会做 6 类步骤（音擎/等级/技能/核心技/驱动盘/刷本）。
        # 于是客户端看到的「计划」**缺了 5/6**，还全都要读一次游戏（约 4 分钟）。
        #
        # `zzz_daily.py <agent>`（**不带 --run**）才是真计划：
        # 覆盖全部 6 步、**0.4 秒、不碰游戏**（BUG-090 实测过）。
        rc0, out0 = _run([_py(), "-u", str(HERE / "zzz_daily.py"), agent], 600)
        # **confirm 严格解析**（BUG-158）。
        #
        # 原来写 `if not args.get("confirm")` —— MCP 客户端可能把布尔值发成
        # **字符串** `{"confirm": "false"}`，而 `not "false"` 是 False，
        # 于是**直接放行去跑 `--run`**，花掉电量和材料。
        # `"0"`、`"no"` 同理。这是「以为只出计划，实际全跑了」。
        if not _truthy(args.get("confirm")):
            return ("【未执行】这是计划，要真跑请传 confirm=true\n\n"
                    + out0.strip()), False
        # **计划阶段失败就不许真跑**（BUG-241）。
        #
        # 原来 `rc0` 被直接丢掉 —— 游戏没开 / 配置缺失 / 角色认不出时，
        # 计划是一段错误信息，而下面照样 `--run` 花电量和材料。
        #
        # 这是 MCP 最危险的一条路：客户端拿到一段「计划」文本，
        # 以为看过计划了，传 confirm=true —— 而那个「计划」其实是报错。
        if rc0 != 0:
            return (f"【未执行】计划阶段就失败了（exit={rc0}）—— 不会真跑。\n"
                    f"先修好下面这个问题再传 confirm=true：\n\n"
                    + out0.strip()), True

        cmd = [_py(), "-u", str(HERE / "zzz_daily.py"), agent, "--run"]
        skip = (args.get("skip") or "").strip()
        if skip:
            cmd += ["--skip", skip]
        rc, out = _run(cmd, 7200)
        return out.strip() + _tail(rc), rc != 0

    if name == "zzz_scan_roster":
        rc, out = _run([_py(), "-u", str(HERE / "zzz_who.py"), "--scan"], 1800)
        return out.strip() + _tail(rc), rc != 0

    if name == "zzz_list_agents":
        p = HERE / "disc_meta.json"
        try:
            meta = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            return f"读不了 disc_meta.json：{e}", True
        rows = []
        for n, c in (meta.get("角色") or {}).items():
            rows.append({
                "name": n,
                "role": c.get("定位") or c.get("岗位") or "",
                "main_set": c.get("四件套") or "",
                "alt_sets": c.get("两件套候选") or c.get("二件套候选") or [],
                "main_stats": c.get("主词条") or {},
                "good_subs": c.get("有效副词条") or [],
            })
        return json.dumps(rows, ensure_ascii=False, indent=1), False

    return f"没有这个工具：{name}", True


# ============================================================ 协议

#: **写 stdout 要加锁**（BUG-162）。
#:
#: 改成「工具在 worker 线程跑、协议响应在主线程发」之后，
#: 两个线程可能同时 `_send` —— `json.dumps` 是原子的，但
#: `write` + `flush` 不是。不加锁会**交错出半行 JSON**，
#: 客户端那边就是 Parse error。
_SEND_LOCK = __import__("threading").Lock()


def _send(obj: dict) -> None:
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    with _SEND_LOCK:
        sys.stdout.write(line)
        sys.stdout.flush()


def _err(id_, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": id_,
           "error": {"code": code, "message": message}})


def handle(msg) -> None:
    """处理一条 JSON-RPC 消息。

    ## **不是 dict 就回 -32600，别崩**（BUG-233）

    原来签名是 `handle(msg: dict)` 且直接 `msg.get("method")` ——
    而 JSON-RPC 的**批量请求**是数组，客户端也可能发 `[]` 或 `"str"`。
    实测：

        echo '[]' | python tools/zzz_mcp.py     -> AttributeError，exit=1

    整个服务进程崩掉，客户端只看到连接断开。

    现在按 JSON-RPC 2.0 规范回 `-32600 Invalid Request`。
    """
    if not isinstance(msg, dict):
        # 数组是合法的「批量请求」，但本服务不实现批量 ——
        # 按规范回 Invalid Request，让客户端知道，而不是崩。
        _err(None, -32600, "Invalid Request: 期望 JSON 对象（本服务不支持批量）")
        return
    method = msg.get("method")
    id_ = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        _send({"jsonrpc": "2.0", "id": id_, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "capabilities": {"tools": {}},
        }})
        return

    if method in ("notifications/initialized", "initialized"):
        return

    if method == "tools/list":
        _send({"jsonrpc": "2.0", "id": id_, "result": {"tools": TOOLS}})
        return

    if method == "tools/call":
        name = params.get("name") or ""
        args = params.get("arguments") or {}
        # **未知工具要回 -32602，不是「result + isError」**（BUG-164）。
        #
        # 原来直接 `call_tool(name, args)` —— 它返回一段「未知工具」文本，
        # 外面包成**正常的 result**，只是 `isError: true`。
        # 而 MCP 规范里「参数非法（含工具名不存在）」是 **JSON-RPC error -32602**。
        #
        # 区别很实际：按规范处理 -32602 的客户端会**走错误分支**
        # （重试 / 换工具 / 报给用户），而 `isError` 它多半只是把文本显示出来。
        _known = {t["name"] for t in TOOLS}
        if name not in _known:
            _err(id_, -32602,
                 f"unknown tool: {name}（可用：{', '.join(sorted(_known))}）")
            return
        try:
            text, is_err = call_tool(name, args)
        except Exception as e:
            text, is_err = f"工具异常：{type(e).__name__}: {e}", True
        _send({"jsonrpc": "2.0", "id": id_, "result": {
            "content": [{"type": "text", "text": text}],
            "isError": is_err,
        }})
        return

    if method == "ping":
        _send({"jsonrpc": "2.0", "id": id_, "result": {}})
        return

    if id_ is not None:
        _err(id_, -32601, f"unknown method: {method}")


#: **单 worker 线程池**（BUG-162）。
#:
#: ## 病
#:
#: 原来是单线程同步：一个 `tools/call`（`zzz_daily_run` 要跑 40 分钟）
#: 期间，`ping` / `tools/list` 全都在后面排队 —— 客户端会以为服务端死了。
#:
#: ## 为什么是「单 worker」而不是「线程池」
#:
#: 这里**只有一个 worker**，于是：
#:   · **互斥天然成立** —— 任何时刻最多一个工具在跑，
#:     不会出现「两个工具同时驱动游戏」（那正是 `core.atomic` 的单实例锁
#:     和 BUG-176 要防的事）
#:   · 但 `ping` / `tools/list` / `initialize` **走主线程**，立刻回
#:
#: 一个 worker 不是缺陷，是**故意的**：游戏只有一个，
#: 两个工具同时点它只会互相踩。
#:
#: 忙的时候来的第二个 `tools/call` 会被明确拒绝（`-32000` + 说清在跑什么），
#: 而不是排队 40 分钟。
import queue as _queue
import threading as _threading

_REQ: "_queue.Queue[dict | None]" = _queue.Queue()


def _worker() -> None:
    """**唯一的**工具执行线程。"""
    while True:
        msg = _REQ.get()
        if msg is None:                       # 收到哨兵 -> 退出
            # 哨兵也要 `task_done()` —— 否则 `_REQ.join()` 永远不返回。
            _REQ.task_done()
            return
        global _RUNNING
        try:
            handle(msg)
        except Exception as e:                # 兜底：别让 worker 死掉
            try:
                _err(msg.get("id") if isinstance(msg, dict) else None,
                     -32603, f"internal error: {type(e).__name__}: {e}")
            except Exception:
                pass
        finally:
            # **每个 `get()` 必须配一次 `task_done()`** ——
            # 否则 `_REQ.join()`（退出前等活干完）**永远不返回**。
            # 第一版就漏了这个，实测直接挂死。`queue.join()` 数的是
            # `task_done()` 的次数，不是队列长度。
            _REQ.task_done()
            # **跑完必须清空**（不然第二个 tools/call 会被永久拒绝）。
            #
            # 第一版忘了这句 —— 实测第二个调用一直回
            # 「另一个工具还在跑（xxx）」。**清理要放在 finally**：
            # 工具抛异常也得清。
            _RUNNING = None


#: 当前在线程里跑着的工具名（`None` = 空闲）。用来在拒绝时说清在跑什么。
_RUNNING: "str | None" = None


def main() -> int:
    # 关掉可能的警告，免得污染 stdout
    import warnings
    warnings.filterwarnings("ignore")

    _t = _threading.Thread(target=_worker, name="mcp-tool-worker", daemon=True)
    _t.start()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            # **坏行要回 -32700，不能静默丢**（BUG-233）。
            #
            # 原来 `continue` —— 客户端发来一行解析不了的东西，
            # 服务端一声不吭，**客户端永久等待**（以为还在处理）。
            # 实测 `echo 'not json' | python tools/zzz_mcp.py` 静默 exit 0。
            #
            # JSON-RPC 2.0：解析失败回 `-32700 Parse error`，id 用 null。
            _err(None, -32700, f"Parse error: {e.msg if hasattr(e, 'msg') else e}")
            continue

        # **工具调用走 worker，协议响应走主线程**（BUG-162）。
        #
        # 只有 `tools/call` 会慢（它可能跑 40 分钟），
        # 而 `ping` / `initialize` / `tools/list` 都是内存操作 ——
        # 后者**必须**立刻回，否则客户端判定服务端卡死。
        global _RUNNING
        is_call = (isinstance(msg, dict)
                   and msg.get("method") == "tools/call")
        if not is_call:
            handle(msg)
            continue

        if _RUNNING is not None:
            # **忙就明确拒绝，别排队 40 分钟**。
            _err(msg.get("id"), -32000,
                 f"另一个工具还在跑（{_RUNNING}）—— 这里**故意**只有一个 worker："
                 f"游戏只有一个，两个工具同时点它只会互相踩。"
                 f"等它结束，或者先把它停掉。")
            continue

        _RUNNING = ((msg.get("params") or {}).get("name") or "?")
        _REQ.put(msg)

    # **stdin 关了要把队列里的活干完**（BUG-162）。
    #
    # 第一版忘了这里 —— 实测发 `tools/call` 之后立刻 EOF：
    # main 直接 `return 0`，而 worker 是 **daemon 线程**，
    # 进程退出时它被**当场杀掉**，于是**那个调用的结果永远没发出去**。
    #
    # 客户端看到的是「请求发了，没有任何响应，连接关了」——
    # 比报错更糟（它没法区分「失败了」和「还在跑」）。
    #
    # 这里 `join()` 等队列清空，再放哨兵让 worker 退出。
    # 用一个宽一点的超时兜底：真卡住的工具不该让进程永不退出。
    _REQ.join()
    _REQ.put(None)
    _t.join(timeout=10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
