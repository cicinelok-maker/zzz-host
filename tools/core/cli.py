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


#: 会**真的改游戏数据**的工具，`--help` 开头必须写清代价（BUG-221）。
#:
#: 实测：`zzz_daily` / `zzz_disc_daily` / `od_material_farm` 这些最重的工具，
#: `--help` 里**一句都没提**「会花电量/材料」「不可逆」——
#: 全是「`--run 真跑（默认只出计划）`」这种，**代价一个字没有**。
#:
#: 而 `--help` 正是新用户第一眼看的东西。
# **`--help` 里不要 Markdown**（BUG-074，2026-11-29）。
#
# `argparse.RawDescriptionHelpFormatter` 是**原样输出**的 —— `**粗体**`
# 会变成裸星号显示给用户：
#
#     ⚠ 这个工具会**真的改游戏数据**：
#
# 强调用「」—— 中文本来就习惯这个，而且在纯文本里**真的是强调**。
DESTRUCTIVE_NOTE = """\
⚠ 这个工具会「真的改游戏数据」：
  · 花电量（上限 240，6 分钟回 1 点）
  · 花材料（部分动作「不可逆」：拆解 / 强化 / 换装覆盖旧盘）
  · 不加 --run 只出计划，「默认不动手」
动手之前先看一遍计划。
"""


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

    def __init__(self, *a, destructive: bool = False, **kw):
        """`destructive=True` 时 `--help` 开头多一段代价说明（BUG-221）。

        环境变量那段（BUG-218）**总是**附在末尾 —— 两段是**拼起来**的，
        不是谁覆盖谁。
        """
        if destructive:
            _d = kw.get("description") or ""
            kw["description"] = (DESTRUCTIVE_NOTE + ("\n" + _d if _d else "")).rstrip()
        # **不给 epilog 的调用方自动补上**（BUG-218）。
        # 显式传了就不覆盖 —— 有些工具（MCP / publish_github）有自己的说明。
        kw.setdefault("epilog", ENV_EPILOG)
        # **保留换行**：`DESTRUCTIVE_NOTE` 是多行的，而 argparse 默认的
        # formatter 会把段落重排成一行 —— `·` 项全挤在一起，读不了。
        kw.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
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
