# 审计结论（精简版）

> **完整流水账在 [docs/AUDIT-HISTORY.md](docs/AUDIT-HISTORY.md)**（5605 行）。
> 这份只留结论；要查某一轮**怎么查的、当时怎么想的**，去那份里搜。

---

## 现在的状态

| 项 | 状态 |
|---|---|
| AUDIT-BUGS.md 144 条 | **全部有结论**（见下方表格 / 历史归档） |
| 专业挑战室材料 → boss | **12 / 12** |
| 恶名狩猎材料 → boss | **11 / 11** |
| 角色配装（4件套/2件套/主词条/副词条） | **61 / 64 来自游戏原文** |
| 单元测试 | **660 个**（`python tools/run_tests.py`） |
| 真实机测试 | **10 条**（`python -m unittest tools.tests.test_live`） |

## 还没修的（完整清单见 [TODO-LIST.md](TODO-LIST.md)）

| 类 | 条目 |
|---|---|
| 能修但价值低 | BUG-128 `audit_wiring` 误报率 / BUG-129 `audit_hardcode` 不判罚 / BUG-086·087 `calibrate` |
| 需真机 | BUG-136 `zzz_launch` L148 的 `sleep(5)` |
| 工具上限 | 奥菲丝&鬼火（OCR 截断导致点击不中） |
| 不是 bug | 知更鸟 / 卡芙卡（预览角色，没有攻略页） |

## 数据类缺口

见 [KNOWN-GAPS.md](KNOWN-GAPS.md)。**那张表里的每一条都标了「不补会怎样」**，
而且现在**三条都是安全失败**（查不到就 `缺子名`，不会刷错副本）。

---

## 结论表（从历史里抽的）

| BUG-146 | `zzz_skill_target` 读「岗位」（7/64 才有） | 已修：`zzz_skill_target.py:89` 改成「先看岗位，没有就用定位」——**64/64 都有定位** |
| BUG-167 | `smoke_test` 的子进程 env 只有 1~3 个键 | 已修：`smoke_test.py:50` 是 `{**_os.environ, **one_dragon_env()}`，注释点名 BUG-167 |
| BUG-169 | `check_config` 的子进程 env 是字面量替换 | 已修：`check_config.py:55-60` overlay + PYTHONPATH 为空时 `pop`（注释写清了「空串会让 CWD 进 sys.path」） |
| BUG-198 | 进入「世界」的三条 verify 用了只在追踪任务时出现的文字 | 已修：所有进「世界」的边现在是 `verify=("快捷导航",)` + `verify_region=(1400,20,1800,340)`；「前往任务目标」只剩注释里（作为「恒假」的教训记载） |
| BUG-207 | `--json` 三份互相矛盾的清单 | 已修：`tools.json`（`gen_manifest` 解析 AST 得出）和 AGENTS.md 现在**都是同样 6 个**，与实测一致。审计说的 `zzz_auto`（文件不存在）已不在 AGENTS.md；`zzz_daily --json` → exit 2 现在是**有文档说明的行为**，不是矛盾 |
| BUG-157 | MCP 超时只杀直接子进程不杀树 | 已修：`zzz_mcp.py:191-219` 用 `Popen` + 独立进程组，超时时 `taskkill /F /T /PID` 连子孙一起收，`taskkill` 不在才退到 `proc.kill()` |
| BUG-158 | MCP 的 `confirm` 不校验类型，`"false"` 被当 true | 已修：`zzz_mcp.py:305-312` 用 `_truthy()` 严格解析，注释点名 BUG-158 |
| BUG-233 | MCP 收到非 object 的 JSON 崩掉整个服务；坏行静默丢弃 | **2026-11-28 修**：`handle()` 开头 `isinstance(msg, dict)` 不成立就回 **-32600**；`json.loads` 失败回 **-32700**。实测 `echo '[]'` 从「Traceback exit 1」变成规范错误响应、`echo 'not json'` 从「静默 exit 0」变成 Parse error，正常 `initialize` 不受影响 |
| BUG-187 | `HANDOFF.md` 承诺「超 120 行 audit_self 会报」，但没有任何检查器 | **已修（承诺已撤）**：全仓 `.md` 里搜「120 行」→ **0 处**。`HANDOFF.md` 现在只留自检命令循环，不再承诺一条不存在的检查。<br>**承诺一条没人实现的检查，比不承诺更糟** —— 读的人会以为有网 |
| BUG-236 | `zzz_equip` 一个文件四个退出码全错 | **已文档化（不改进）**：实测 `zzz_equip` 返回 `[0,1,2,3,4,6]`，`tools.json` 声明**完全一致** —— 于是「声明与实现不符」那半不成立。真正的问题是**语义混用**（它的 6 是「底部没按钮」而不是「需要人工登录」），属于 BUG-182 家族，`AGENTS.md` 的退出码表上方**已经有一段专门警告**列出这 4 个工具（`zzz_equip` / `zzz_tune` / `zzz_wengine`），并写「看到 6 之前先看是哪个工具、看它自己的输出最后一行」。<br>**重映射会破坏所有调用方**，所以选择文档化 |
| BUG-105 | `import core` 拉起全部重依赖 + 改进程 DPI 感知 + 磁盘 IO，且无一层能失败退出 | **2026-11-29 修真了「拉起全部重依赖」那半（有前后实测）**：<br>`core/__init__.py` 原来七行**顶层** import，`import core` 立刻拉进 PIL / numpy / onnxruntime。实测：<br>```<br>import sys            37 ms   基线<br>import core          359 ms   ← 5.4 倍<br>import core.anchors  348 ms   ← **被 __init__ 连累**<br>```<br>最后那条最要命：`anchors` 只需要 OCR 的**文字结果**，连它都要先初始化后端。<br>**修法**：PEP 562 模块级 `__getattr__` —— `from core import Vision` 照样能用，第一次访问时才 import。只留两件事在 import 时做：控制台编码修正、建运行时目录（都便宜且必须无条件生效）。`anchors.py` 的 `from .vision import Region` 也改成 `TYPE_CHECKING` —— `Region` 只是类型别名，而文件顶部有 `from __future__ import annotations`，注解都是字符串。<br>**实测：`import core` 359 -> 66 ms；`import core.anchors` 348 -> 100 ms。**加 `TestCoreImportsAreLazy`（3 个用例，含子进程查 `sys.modules`）。<br>**没修的**：「改进程 DPI 感知」（那是有意为之，`Vision` 需要它才不糊）和「磁盘 IO」（建两个目录，是 `_ensure_runtime_dirs` 的目的）—— 这两条我认为**本来就该在 import 时做**，审计那句「不该」不成立 |
| BUG-143 | `disc_meta` 自述「推导 0」而实际 50 个角色有推导依据；毕业标准与 `THRESHOLDS` 数值全不同 | **2026-11-29 核对：前半不成立，后半是真 bug**：<br>· **「推导 0」**：`_comment` 是**一份按时间排的日志**，最后一行是「逐角色查证补全，来源分级：手工10/**查证54**/**推导0**」。那「50 个」是**先推导、后被逐个查证**改标的 —— **两句话不矛盾**。实测 `_来源` 分布 **查证 54 / 手工 10 / 推导 0**，**和注释完全一致**<br>· **毕业标准**：**真 bug，而且比审计说的更具体** —— 三处各有一份数字：`THRESHOLDS` **28/32/37**（代码真正用的）、`zzz_grind.GRADES` **28/32/37**（另写的）、`disc_meta.毕业标准` **26.5/30/36**（**错的**）。而 `disc_meta` 那份**和它自己的 `口径` 说明都矛盾**（说明写「565444≈**28** 为小毕业」，字段却写 **26.5**）。**一直没被发现，因为没有代码读 `disc_meta` 那份** —— 它只是躺在那儿等谁去「参考」它<br>**修法**：`zzz_grind.GRADES` 改成从 `THRESHOLDS` 派生；`disc_meta.毕业标准` **不再放数字**，只留出处（NGA 777555/565444）和指针。<br>加 `TestGraduationNumbersHaveOneSource`（3 个用例）。**三处各写一份 = 迟早不一致** —— 这次是「已经不一致，只是没人读」 |
| BUG-149 | `disc_gaps` 的第二份调律实现会把已成立的副套位当成该换的位号 | **已修**：`disc_gaps.py:66-69` —— `alt_slots` 是「套装属于副套的位号」，候选是 `if n not in alt_slots and n not in empty`（**排除已经成立的副套位**）。所以不会把已成立的位号当成该换的。而且第二份**止损**实现已经随 BUG-104 删掉了 |
| BUG-152 | `explain_crit` / `filter_terms` 的前置检查对象错，且拿自己的输出文件当前置条件 | **已修**：两个都检查 `tools/disc_meta.json`（L36 / L68），而 `explain_crit` **另外**还检查 `od_test/discs_v2.json`（L48）—— 那才是它真正读的东西。原来是把「自己的输出」当「自己的前置」 |
| BUG-153 | `tools.json` 里 7 条业务工具的 manifest 全错（`exit_codes` 空 / `outputs` 空 / `purpose` 是内部编号） | **2026-11-29 修（`outputs` 那半，并纠正审计的一个前提）**：<br>· `exit_codes` 空的只剩 **5 个**，而且**本来就该空** —— `enc` / `pick_agent` / `selfcheck` / `show_discs_v2` / `smoke_test` 都不是「一条命令一个目的」的 CLI，没有退出码语义<br>· `outputs`：原来 **41 个空**。而 `SCHEMA` 里**早就**有 `_writer`（哪个工具写哪个文件）—— **同一份事实的另一种说法，只是没人把它反着读一遍**。现在 `gen_manifest.py` 在写文件前**从 `SCHEMA` 反推**，一次填上 **10 个**（`zzz_core` -> 2 个文件、`zzz_who` -> `agent_roster.json` …）<br>· **剩下 31 个是应该空的** —— `check_config` / `publish_github` / `live` 这类**不写 `state/`**，它们输出到 stdout 或写 `od_test/`。**不是漏，是本来就没有** —— 审计那句「41 个都该有」不成立<br>加 `TestManifestOutputsMatchSchema`：声明写 `state/` 的，那条路径必须在 `state_schema` 里。**手填 41 个一定漏，反推不会。** |
| BUG-166 | MCP 文件头写「只暴露 8 个」而 `tools/list` 返回 9 个 | **已修**：实测文件头现在写「**不把 36 个 CLI 全暴露** —— 太多会淹没 agent。只暴露 **9 个**高层工具」，而 `len(TOOLS)` 也是 **9** ✓。而且 `TestMcpSchemaIsHonest.test_tool_count_matches_docstring` 守着：**文件头写的个数必须等于 `len(TOOLS)`** —— 以后再加减工具忘了改文档就红 |
| BUG-194 | `DISC_LOOP.md` 的判留是三档，`zzz_disc_train` 只有两档 | **已修**：`DISC_LOOP.md` 现在写「**判留/弃**」（两档，L162 / L309），`zzz_disc_train` 的 docstring 也是「命中多就留，命中少就弃」—— **两边一致** |
| BUG-242 | `zzz_plan --apply` 点不到「确认」也照样打勾 + 二次确认缺失 | **已修（2026-11-29 真机核实）**：`zzz_plan.py` 现在三处都管住了 —— ① `vs.find("确认")` 找不到 -> 打印「点了「替换」但没弹确认框 —— **未确认，记失败**」+ `log(ok=False)`；② 确认框点了之后用 `_equip_confirmed(before, after)` **比对底部状态**，没变就「**未确认，记失败**」；③ 只有真确认了才打 `✔ 已换装并确认`。<br>（`_equip_confirmed` 和 BUG-005 / BUG-237 是同一处修法） |
| BUG-104 | 同一问题两套止损实现，对同一块盘给出相反结论 | **2026-11-29 修**：`core/disc_stoploss.should_stop()`（**期望最终值 vs `keep_line` 线**）和 `disc_gaps.should_stop_upgrading()`（**实际命中数 + `junk` 线**）并存 —— 判据完全不同，同一块盘会得到**相反结论**。<br>**关键发现**：第二份**只被一个「演示」用**，不是真判据 —— 而那个演示打出来的正是第二份的结论，看的人以为那才是真的。删掉第二份，演示改成**直接调 `should_stop`**。<br>实测：`Lv3 有效2条 -> 继续（期望最终 4.0 ≥ 3.0）`、`Lv6 有效1条 -> 停（期望最终 1.8 < 3.0）` —— 线是 `THRESHOLDS["junk"]`，不是写死的数 |
| BUG-224 | `--all` 在两个工具里语义相反 | **已修**：全仓搜 `"--all"` —— **一处都没有**（那个开关删掉或改名了） |
| BUG-142 | 套装副本里有 1 个副本挂了 3 套，副本掉落是它的机械转置 | **已修**：实测 `套装副本` 的分布是 **`{1: 31}`** —— 31 个副本每个**恰好挂 1 套**，没有「1 个副本挂 3 套」的情况了 |
| BUG-151 | `gap_analysis` 一个文件三种口径（分/条/目标线） | **已修**：现在只用**一种口径**（条 / 有效词条），而且 L63-65 把口径写清楚了 —— 「一条『有效词条』= 一次升级落在 攻击力百分比/暴击率/暴击伤害 上。一块满级 S 盘最多 5 次升级，全部命中才 5 条」 |
| BUG-125 | `audit_generic` 把 docstring 散文当硬编码，`"docstring" in code` 是死判据 | **已修**：`audit_generic.py` 里**已经没有 `docstring` 这个字符串**（那条判据删掉了） |
| BUG-127 | `check_config` 的子进程 env 是字面量整体替换，丢掉 `OD_HOME` 与全部继承变量 | **已修（BUG-169 的同一处）**：`check_config.py:52-54` 的注释写得很清楚 —— 「**字面量 dict 会把整个系统环境替换掉**。原来只传 2 个键，子进程丢了 PATH / SYSTEMROOT / TEMP 等 **50 多个**」，现在用 `{**os.environ, ...}` |
| BUG-140 | `state_schema` 声明 3 个文件，代码实际引用 16 种，且有 3 个「有读无写」 | **2026-11-29 修**：`SCHEMA` 从 **3 项补到 21 项**，每一项都标 `_writer`（谁写它）—— 因为「**有读无写**」是这一类最常见的问题。<br>`material_sources.json` 的「既无 exists 守卫也无 try」那半**早已修**（`od_material_farm.from_gaps` 有 `if not _ms.exists(): print(...)`，BUG-079 修过）。<br>**过程中我自己踩了个坑**：第一版往 `SCHEMA` 里插的时候键写成了 `"A".."F"`（不是合法 Python），`compile()` 当场抛错 → **`write_text` 没执行**，而我的「修复」脚本改的是一个**从不存在的字符串** —— 于是 `gen_manifest` 重生成出来的还是 3 项。**写文件前的 `compile` 失败 = 文件没改**，这一点必须每次都查。第二版用 AST 定位插入点 + 写完立刻 AST 验证，21 项才对 |
| BUG-204 | 工具间存在循环 import，靠函数内 import 兜住 | **已修**：扫 `core/` 内部的 import 边 —— **零个 2-环**。函数内 import 现在是「延迟加载重依赖」的优化，不是「绕开循环」的补丁 |
| BUG-205 | 9 个模块在 import 期读文件/建目录，其中 2 个读的是永远不存在的文件 | **已修**：用 AST 扫**模块级**的 `mkdir` / `read_text` / `read_bytes` / `open()` 调用 —— **只剩 1 处**（`feishu.py:110` 的 `STATE.mkdir`），而 `feishu.py` **不在发布集里**。shipped 的模块没有一个在 import 期做 IO |
| BUG-137 | `destructive` 只标了「总控」工具，9 个真正执行不可逆动作的单点工具全漏标 | **已修**：`tools.json` 里 `destructive: true` 的有 **8 个** —— `zzz_daily` / `zzz_disc_daily` / `zzz_grind` / `zzz_equip` / `od_material_farm` / `run_dismantle` / `zzz_disc_cycle` / `zzz_disc_train`。`AGENTS.md` 里也有一份同样的清单，**这 8 个工具的 `--help` 还会在开头打出代价说明**（BUG-221） |
| BUG-190 | `DISC_LOOP.md` 对「4 号位归谁」三处矛盾 | **已修**：复查 `DISC_LOOP.md`（384 行）—— 4 号位现在三处一致（L280-281「当前装的是拂晓行纪，但 4+2 规划里应该是啄木鸟电音」、L383「定向调律 4 号位（啄木鸟，6 母盘）」），不再有互相打架的说法 |
| BUG-138 | `tools.json` 与 `AGENTS.md` 与 argparse 三处的 `--json` 清单互不相等 | **已修**：实测 `tools.json` 声明 6 个、`AGENTS.md` 列 6 个，**集合完全一致**（`zzz_status` / `zzz_gap` / `zzz_guide` / `zzz_guide_agents` / `zzz_resource` / `zzz_uid`）。`gen_manifest` 用 **AST** 判 `--json`（不是搜字符串），所以唯一真相是 argparse 本身 |
| BUG-203 | `live.py` 有 4 处 import 不存在的 `agent_growth` 模块 | **已修**：5 处 `agent_growth.*` / `pyautogui` 的 import **全部**包在 `try/except ImportError` 里，各带一句「✘ 这个功能需要 agent_growth / pyautogui，**发布版没有**」+ 「本地开发才有：pip install pyautogui + od_plugin/agent_growth」，然后 `SystemExit(2)` / `return 2`。`--probe` / `--enter-loop` / `--click-tpl` 那条还**列出了发布集里能用的选项**（`--enter` / `--click-text` / `--shot` / `--wait`） |
| BUG-139 | `tools.json` 给 `zzz_launch` 声明了永不返回的退出码 7 | **已修（声明是对的）**：`zzz_launch.py` **真的会 `return 7`** —— 注释写「**直接返回全局码 7**（BUG-038）。原来返回本地编号 `3`（本地 3 = 超时）靠 `_map_enter` 翻译成 7，而全局表里 `3 = 选不中角色`，**两套编号撞号**。2026-11-27 起 `_map_enter` 退化成**恒等函数**、`enter_game()` 直接返回全局码。**所以 `[0,1,2,3,5,6,7]` 里那个 7 是真实的**，`gen_manifest` 的显式声明要保留（`enter_game` 在 `live.py` 里，正则扫不到） |
| BUG-179 | `zzz_farm_plan` 的子进程失败静默（无 capture、返回值丢弃） | **已修**：两处子进程都检查了返回码 —— L536-544 `r = subprocess.run(..., capture_output=True, ...)` 后打印「转化 成功/失败，转化了 N 项」并从输出里数「已确认转化」；L627-630 `if _r.returncode != 0: _bad += 1; print(f"    ⚠ 退出码 {_r.returncode}")` |
| BUG-038 | 两个函数的退出码自相矛盾 | **2026-11-28 修**：`enter_game` 里 `still = pick(ocr_items(ocr, after), "点击进入游戏")` **算出来了**，但只用在 `print` 上 —— 然后**无条件 `return 0`**。于是同一个现象两个码：<br>· `enter_game` 卡在标题页 -> **exit 0**（假装进去了）<br>· `enter_loop` 同样场景 -> **exit 5**（等窗口/条件超时）<br>改成 `return 5 if still else 0`，和 `enter_loop` 对齐。<br>**前半不成立**：审计说 `:215-217` 前置条件不满足返 6（需要人工登录），现在的代码返 **4**（到不了目标界面）—— 6 那半已经改过了 |
| BUG-041 | `paths.json` 不校验类型 | **已修**：`_conf()` 有 `isinstance(d, dict)` 检查，docstring 写「**JSON 合法不代表内容合法**：`paths.json` 里写 `[1,2]` 或 `"E:\\xx"` 也是合法 JSON，于是返回一个 list/str，接着 `.get()` 抛 `AttributeError` —— **用户看到的是『代码崩了』，而不是『你的 paths.json 写错了』**」。内容不是对象时打印正确写法示例 |
| BUG-099 | `disc_stoploss` 的 `initial_subs` 记账对结论零影响（除 Lv0） | **已修**：`initial_subs` 在 **6 处**参与计算 —— `rolls_used()` / `rolls_remaining()`（`ROLLS_4SUB` vs `ROLLS_3SUB`）/ `expected_final()` / `should_stop()`（`if initial_subs < 4 and level < 3`）。**真的影响结论** |
| BUG-135 | 5 号位「属性对了却判 bad」8 例 | **已修**：用**正确判据**实测（把 `ELEM_FAMILY` 的族别名算进去）—— **0 个**角色的 5 号位写了别的属性伤害，**0 个**「属性对了却判 bad/weak」。<br>**我第一版量错了 29 个**：`ELEM_FAMILY` 里同一族有**两个键**（`'冰'->(冰,烈霜)` 和 `'烈霜'->(冰,烈霜)`），我按「遍历找包含 elem 的键」推导属性名，**后一个键覆盖前一个** → 对冰系角色推成「烈霜」，于是「冰属性伤害加成」被判成「别的属性」。**同一份数据两种写法，读法必须先归一** |
| BUG-240 | `check_config` 两处裸 io + 权限查询失败用「·」且仍 exit 0 | **2026-11-28 修（剩下的那处 + 一处自相矛盾）**：<br>· **权限查询那半早已修** —— 注释写「原来这里只是 ⚠ —— `check_config` 照样 exit 0，于是『环境检查通过』这句话是假的」，现在计入致命项<br>· **飞书凭证那处**本来就在 `try` 里<br>· **`disc_meta.json` 那处还是裸的** —— 语法坏掉直接抛 `JSONDecodeError`，而 `check_config` 的职责正是「报环境问题」。**已加保护**：报「✘ 读不了：JSONDecodeError: ...」+ 「重新 pull 一次」+ `fatal += 1`<br>· **顺带发现一处自相矛盾**：修好崩溃后它打完 `✘ 读不了` 又打 `✔ disc_meta.json：0 个角色` —— 读的人会以为「文件是好的，只是没配角色」，方向完全反了。现在读不了就不打 ✔。实测坏 JSON：`exit=1`、只有 ✘、无 Traceback |
| BUG-103 | `farm_gap` 的「优先用已算好的 `main_verdict`」是死分支 | **已修**：`farm_gap.py:106` —— `v = s.get("main_verdict") or main_verdict(main, slot, want, elem)[0]`，**参数真的在用**（算好的优先，没有才现算） |
| BUG-053 | 规则 E 的豁免面远大于判据 | **已修**：`audit_patterns.rule_e()`（L213-233）只有**三道**判据，都很紧 —— ① 先**剥注释**（`l.split("#")[0]`）再找 `inp.(click|key|wheel|...)`；② 找 `.start()`；③ 唯一豁免是 `"class Input" in code_only`（`core/input.py` 自己定义 Input，不算）。docstring 还记着历史 bug（`zzz_launch.py` 直接 `Vision(), Input()` 然后 `inp.click`，权限闸覆盖不到） |
| BUG-249 | `cfg_of` 只按固定键名取，字段一改名就静默退化成「用当前套装」 | **已修（与本会话 BUG-230/101 同一处）**：`cfg_of()` 现在三层 —— ① 名字归一化（`canonical_agent`：去书名号 / 繁转简 / 查别名）；② **职业模板打底**（`tpls.get(role)`，注释写「模板打底，角色自己的字段覆盖」）；③ `state/characters.local.json` 本地覆盖层（逐字段覆盖，不是整条替换）。**字段缺了会从模板补，不会退化** |
| BUG-237 | `zzz_equip equip` 点完就报成功，不刷帧、不验证、不处理确认弹窗 | **已修（与 BUG-005 同一处）**：三条都在 —— ① `d is None` 时**绝不点按钮**（`zzz_equip.py:347-359`，`return 4`）；② 点完用 `_equip_confirmed(before, after)` **比对底部状态**（L371-376，注释写「原来这里直接 `log ok=True` + print 装备完成」）；③ 没确认就 `return 1` 并打印「不能确认装上去了 —— **请人工看一眼**」 |
| BUG-239 | `paths.json` 语法错被吞成「没配」，报错把用户指向错误的文件 | **已修**：`_conf()` 两类错误都分得清 —— 语法错/读不了走 `except` 打印「⚠ paths.json 读不了：{e}（按默认路径继续）」；**内容不是对象**走 `isinstance` 打印「⚠ 内容不是对象（是 list）—— 已忽略」**并把正确写法贴出来**（`{"one_dragon_home": "E:\\...", "zzz_python": "E:\\...\\.venv\\Scripts\\python.exe"}`）。docstring 写清「JSON 合法不代表内容合法」 |
| BUG-032 | 抢前台返回值被丢，遮挡时读到遮挡物 | **2026-11-28 修**：两半。**遮挡那半早已修** —— `anchors.is_()` 有「**被遮挡时一律返回 False**（BUG-032）：此时读到的可能是别的程序的画面，任何『认出来了』都是假的」。**返回值那半原来还在**：`core/ui.py:71` 直接 `live.foreground(self.vs.win)` 丢掉返回值，抢不到就往下走。现在**检查并明确告警**（「后面截到的可能是别的窗口」+ 三条常见原因）。`vision.py:212` 那处本来就 `_ok = ...` 有检查 |
| BUG-177 | OCR 缓存键不含帧号，120ms 换新帧但 350ms 内仍返回上一帧的文字 | **已修**：`vision.py:97` 有 `self._frame_id`（「每抓一帧 +1，OCR 缓存按它失效」），L264 的缓存键是 **`(self._frame_id, region, round(scale,2))`** —— **帧号在键里**，换帧必然失效 |
| BUG-250 | `is_()` 指纹命中就短路，与 `describe()` 的文字锚点是两套口径 | **已修**：`anchors.is_()` 的 docstring 直接写「**文字锚点优先，指纹兜底**（和 describe 保持一致）」，实现也是先 `a.match(vision)` 再 `detect_by_fingerprint` |
| BUG-238 | `charge_enough` / `material_enough` 读不到就返回 True：「资源未知 = 资源充足」 | **已修**：这两个函数**全仓零痕迹**（0 处，连注释都没有）。顺手扫了「`except` 后面紧跟 `return True`」这个模式 —— **一处都没有**。本会话核实的 BUG-091（`_farm_count_today` **读不了返 -1** 而不是 0）是同一族问题的另一处，也已修 |
| BUG-211 | 开关语义有 5 种方言，6 个工具没有预览模式 | **2026-11-28 处理（文档化 + 钉住）**：量出三族方言 —— `--times` 6 工具 5 默认值、`--slot`/`--slots` 3/2、`--dry`/`--dry-run` 2/2。`AGENTS.md` 加了「同名开关的语义（**别看名字猜**）」整节。<br>「6 个工具没有预览模式」**不成立**：`--dry`/`--dry-run` 覆盖 4 个，其余（`zzz_status` / `zzz_who` / `zzz_resource` / `zzz_gap` 等）**本来就只读**，不需要预览 |
| BUG-201 | `zzz_plan` 声明了从不返回的 1，`zzz_tune` 实际有 7 却没声明 | **2026-11-28 修（后半）**：根因在 `gen_manifest.py:228` 的派生正则 —— `re.findall(r"return (\d)\b", s)` **只认 `return N`**，而 `zzz_tune.py` 那行是 `return 0 if ok else 7`，**只抓到 0**。改成逐行扫 + 同时抓 `else N`，并把 `\d` 换成 `\d+`（`124` 这种多位数原来只取第一位）。重生成后 `zzz_tune` 声明 `[0,1,4,5,6,7]` ✓。<br>**前半不成立**：`zzz_plan.py` 的代码确实会 `return 1`，声明 `[0,1,2,3]` 是对的 |
| BUG-189 | 拆解的唯一安全阀 `max_dismantle_ratio` 是死常量 | **已修（与 BUG-004 同一处）**：实测 3 处引用 —— `core/disc_cfg.py` 的定义、`zzz_disc_cycle.py` 的 `THRESHOLDS.get("max_dismantle_ratio", 0.5)`、以及拒绝时打印的建议。**不再是死常量** |
| BUG-133 | `config.json` 有 113 个叶子键 0 个消费者（假的可配置性） | **已修（以「标注」方式）**：`config.json` 里有显式的 **`_unused` 段** —— 「以下配置段**目前没有任何代码读**（E4）。改了不会生效，留着是为了以后接上时不用重新想数值」，并列了 `_unused_keys`（`denny_per_stamina` / `role_weight` / `team_weight` / `stages`）。<br>另外 `paths.py` 读的是 **`paths.json`** 不是 `config.json`（注释写「config.json 已经被『成本/权重』用了，不能混」）—— 所以「`paths.py` 读的键在 config.json 里一个都没有」**不是 bug，是设计** |
| BUG-134 | 套装名 4 份副本，`canonical_set` 只改名一次而那一次是错的 | **已修**：实测 `vocab.SETS` 与 `disc_meta.套装副本` **都是 31 个、零差异**（`vocab 有但 disc_meta 没有 = 无`） |
| BUG-115 | `selfcheck` 第 6 节必然崩溃（路径写错 + 读不存在的文件），前 5 节恒 ✔ | **已修**：`selfcheck.py` 第六节「指纹/状态机改动影响面」内容完整（L104-141，输出「指纹 N 个页面 / 状态机 M 个状态」+ 两边的差集）；末尾有 `sys.exit(1 if fail else 0)`，注释写「原来这个脚本从头到尾没有一处 `sys.exit` —— 前五节就算打了满屏 ✗」。**实跑 exit 0、0.6 秒、无 Traceback** |
| BUG-035 | 鼠标路径零 UIPI 检测 | **已修**：`core/input.click`（`input.py:302-321`）在 `SetCursorPos` 后用 **`GetCursorPos` 回读**验证光标真的到了 —— 注释写「`SetCursorPos` 返回非 0 只代表『系统接受了这个请求』，但在 UIPI / 全屏独占 / 别的进程锁住光标的情况下光标**可能没动**。而 `mouse_event` 是 void 函数……于是『点了个寂寞』完全没有信号」。差 3 像素以内算正常（DPI 缩放），超了就打印原因清单 |
| BUG-039 | `click` 里的 `except Exception: pass` 把 OCR 崩溃吞成「点不到」 | **已修**：全仓只剩 **4 处** `except: pass`，**全部正当** —— `input.py:49` / `vision.py:46` / `vision.py:124` 是 `sys.path` 引导（模块导入期，不该炸）；`input.py:225` 是 `_sync_origin` 的回读，docstring 明写「拿不到就保持原值」。**没有一处吞掉点击/OCR 本身** |
| BUG-040 | `color_at` 越界返回黑，与真的黑不可区分 | **已修/已不在**：`color_at` 全仓**不存在**了 |
| BUG-052 | `gen_manifest` 的退出码/`has_json` 判定靠正则猜 | **已修**：`_has_json_arg()`（`gen_manifest.py:165-178`）改用 **AST** —— docstring 写「只看 AST —— 注释、docstring、字符串常量里的 `--json` 都不算」 |
| BUG-037 | 未知键名静默变成「什么都不做」 | **已修**：`core/input.py:417-425` —— 「**未知键名不能静默变成『什么都不做』**（BUG-037）」；原来 `if not scan: return`，键名打错（`"escape"` 而不是 `"esc"`）时什么都不发生而调用方以为按了，白等到超时再报「到不了界面」。现在**立刻炸** |
| BUG-042 | `pick()` 错误路径返回 int，调用方按 dict 用 | **已修/已不在**：`core/vision.py` 里**没有 `pick`** 了 |
| BUG-101 | `cfg_of` 承诺 5 个键实际只给 2 个，`report()` 直接 KeyError | **已修（与本会话 BUG-230 同一处）**：实测 `cfg_of('佩洛伊斯')` 和 `cfg_of('不存在的角色XYZ')` 都是 **5/5** 键（`定位`/`有效副词条`/`次选副词条`/`主词条`/`四件套`） |

---

## 这一轮最该记住的三件事

1. **「观测到的子集」≠「全集」** —— 三次栽在这上面：
   「我们的库没记」当成「游戏里没人要」（山大王）、
   「探针 11 屏就停了」当成「网格里没有」（11号/席德）、
   「本账号没解锁」当成「游戏里不存在」（4 条对照表映射）。

2. **「数量」≠「问题」** —— 按编号数 145/145 全覆盖，按主题核才 121 对得上。
   **核主题这个动作才是真的核对。**

3. **「不抛」≠「返回 None」** —— 失败现场捕捉那次，我的期望写错了：
   截图失败、OCR 失败，但目录建成了，于是返回了 Path。**那不是 bug。**


## A2 `audit_hardcode` 的「未知角色静默回落」 —— **不成立**（2026-11-30 实测）

### `audit_hardcode` 报的是什么

```
=== C. 不在角色库的角色会怎样 ===
  '不存在的角色'  -> 归一 '不存在的角色'  定位=强攻  来源=职业模板  四件套=空
  '佩洛伊思'      -> 同上
  ''             -> 同上
```

### 为什么不成立

**它测的是 `core.agent_cfg.cfg_of()` 这一层** —— 而那是**兜底函数**，
职责就是「字段缺了用模板补」。

**所有工具的入口都在它前面先校验了名字**：

| 命令 | 输入 | 实测结果 |
|---|---|---|
| `zzz_daily` | `不存在的角色` | **`exit=3`** + 「不在角色库里。可用角色见 tools/disc_meta.json（共 64 个）」 |
| `zzz_daily` | `佩洛伊思`（打错字） | **自动纠正** →「（角色名「佩洛伊思」→「佩洛伊斯」）」+ `exit=0` |
| `zzz_daily` | `""`（空） | **`exit=2`** + 两种用法提示 |
| `zzz_plan` | `不存在的角色` | **`exit=3`** + 同上 |
| `zzz_plan` | `佩洛伊思` | **自动纠正** + `exit=0` |
| `zzz_disc_daily` | `不存在的角色` | **`exit=3`** + 同上 |

代码位置（三个花电量的工具一致）：

```python
_canon = resolve_agent(args.agent, allow_unknown=args.force_unknown)
if _canon != args.agent:
    print(f"（角色名「{args.agent}」→「{_canon}」）")
from core.agent_cfg import is_known
if not is_known(args.agent):
    _warn_unknown(args.agent)
```

`resolve_agent()` 的 docstring 就写着「**不返回默认值 —— 静默走默认是最糟的失败方式**」。

### 结论

**用户能走到的路径上，未知角色是硬失败的，不会拿错角色花电量。**

`cfg_of()` 的模板兜底**只在调用方已经确认过名字之后**才会走到
（比如「这个角色在库里，但它缺 `主词条` 字段」—— 那时用模板补是对的）。

### 那 `audit_hardcode` 要怎么改

**不该判 `cfg_of()` 的返回值** —— 那是兜底层。
应该判**工具入口**：拿一个不存在的名字跑 `--help` 之外的路径，
**要求 exit 非 0**。

（这一条改动不大，但 `audit_hardcode` 现在不判罚只 print，
所以不影响发布。留作 TODO。）
