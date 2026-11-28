"""命令行解析的统一入口：**让「参数写错」和「配置缺失」分得开**（BUG-220）。

## 病

`AGENTS.md` 的退出码表写着 `2 = 配置缺失 / 参数错误` —— 两个**完全不同**的
原因挤在同一个码里，而它们要的处理方式相反：

| 原因 | 该做什么 |
|---|---|
| 配置缺失（没装 OneDragon / 没配 paths.json） | 去配环境，重试有用 |
| 参数写错（`--json` 打给了不支持的工具） | 改命令，重试一万次也没用 |

而 `argparse` 对任何 `unrecognized arguments` 也 exit 2，于是 agent 拿到 2
**分不出该修环境还是改命令**。实测：

    python tools/zzz_daily.py 佩洛伊斯 --json   -> exit 2（该改命令）
    python tools/zzz_cost.py                -> exit 2（该配环境）

## 现在

    EXIT_ARGS = 9      # 参数错误，**单独一个码**
    ARGERR: ...        # stderr 固定前缀，机器可读

用法：

    from core.cli import Parser
    ap = Parser(description=...)

不改 `argparse.ArgumentParser` 的语义，只是**继承并覆盖 `error()`** ——
`--help` 仍然走正常路径（exit 0）。
"""
from __future__ import annotations

import argparse
import sys

#: 参数错误专用退出码。和 `2`（配置缺失）区分开。
#:
#: 为什么是 9：0~8 已被 `AGENTS.md` 的退出码表占满。
EXIT_ARGS = 9

#: stderr 的固定前缀 —— 程序化调用方可以按它判定，不依赖退出码。
ARGERR_PREFIX = "ARGERR:"


#: 每个工具 `--help` 末尾都会附上这段（BUG-218）。
#:
#: `ZZZ_AGENT` 环境变量是**真的能用**的（`core/state.py` 里
#: `当前操作的角色` 的优先级是 `ZZZ_AGENT` > `default` > `DEFAULT_AGENT`），
#: 但**没有任何一个工具的 `--help` 提过它** —— 于是只有读过源码的人知道
#: 可以「设一次环境变量，后面所有命令都不用再写角色名」。
#:
#: 放在 `Parser` 的默认 `epilog` 里，一处覆盖 40 个工具。
ENV_EPILOG = """\
环境变量（可选）：
  ZZZ_AGENT     默认角色。设了之后可以省略命令里的角色名 ——
                优先级 ZZZ_AGENT > state/config.json 的 default > 内置默认
  例：set ZZZ_AGENT=佩洛伊斯   （PowerShell: $env:ZZZ_AGENT="佩洛伊斯"）

本工具只认命令里的角色名；没写才回落到上面这条链。
"""


class Parser(argparse.ArgumentParser):
    """参数错误 exit 9 + `--help` 末尾带上环境变量说明。"""

    def __init__(self, *a, **kw):
        # **不给 epilog 的调用方自动补上**（BUG-218）。
        # 显式传了就不覆盖 —— 有些工具（MCP / publish_github）有自己的说明。
        kw.setdefault("epilog", ENV_EPILOG)
        super().__init__(*a, **kw)

    def error(self, message: str):        # type: ignore[override]
        """参数写错 -> exit **9**（不是 argparse 默认的 2）。"""
        self.print_usage(sys.stderr)
        print(f"{ARGERR_PREFIX} {message}", file=sys.stderr)
        # **用 SystemExit 而不是 return 码** —— argparse 的调用约定就是这样，
        # 各个工具的 `main()` 不用改。
        raise SystemExit(EXIT_ARGS)

class PubParser(Parser):
    """给**会发到网上**的工具用：错误信息里不打印本机路径。

    （现在和 `Parser` 行为一样，留着这个名字是为了以后要区分时有地方挂。）
    """

    def error(self, message: str):        # type: ignore[override]
        """参数写错 -> exit **9**（不是 argparse 默认的 2）。"""
        self.print_usage(sys.stderr)
        print(f"{ARGERR_PREFIX} {message}", file=sys.stderr)
        # **用 SystemExit 而不是 return 码** —— argparse 的调用约定就是这样，
        # 各个工具的 `main()` 不用改。
        raise SystemExit(EXIT_ARGS)
