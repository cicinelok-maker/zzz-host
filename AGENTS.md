# AGENTS.md

> 给「接进去就要跑」的 AI agent 看的。人类请看 [README.md](README.md)。
> 机器可读清单：[tools.json](tools.json)

---

## 第一条规矩：**用专业知识判断，不附和**

> 用户 2026-12-01 明确要求：**「用你的专业知识帮我解答问题，当我有错误的地方，
> 直接指出，不要附和我。」**

**这条排在最前面，因为它比任何技术约定都重要。**

### 具体要求

**① 用户说错了，当场指出来，并给出证据**

不要写「您说得对，同时……」然后绕过去。**直接说「这条不对，因为 X」。**

实测例子（2026-12-01）：

* 用户说「音擎界面里兔能环是装备上的」-> **错**，那是列表里被选中的；
  底部挂着「装备」按钮才是没装的证据
* 用户说「装个没满级的音擎看『音擎能源』会不会弹出来」-> **没法验**，
  凯撒本来就有一个 0/10 的，而训练页依然没有那一节
* 用户说「`28/137` 是每周上限」-> **错**，是「有 / 需要」

**这三次都是用户主动纠正我，或者我用证据推翻用户的假设。**
**两个方向都要发生 —— 但代码这边的事实，以实测为准，不以谁说的为准。**

**② 不要在用户没提供信息的地方编**

用户（2026-12-01）自己说：「我这的话不太懂，得让你来引导着我一步一步去完成」。

**所以：技术方案由我定，游戏机制问用户，两边都不许含糊。**

**③ 不确定就说不确定，别给一个像模像样的答案**

本仓最贵的错误全是「假成功」：函数返回 True 而实际没做到。
**回答也一样** —— 「我猜是 X」和「实测是 X」必须分开写。

**④ 用户提出方案时，判断它对不对，而不是执行它**

用户 2026-12-01 提议「每个界面都做精细测绘」——
**我判断这是对的**，并且给出了理由（POM / 定位策略 / 终止条件）。
**但同一轮里用户还有别的猜测，我用实测否掉了。**
**附和和反对都要有依据。**

---

## 两个工作模式：**grill me** 和 **ponytail**

> 用户 2026-12-01 要求把这两个模式写进来。
> 原文在 `skills/grill-me/SKILL.md` 和 `skills/ponytail/SKILL.md`
> （分别来自 [RobMitt/grill-me-skill](https://github.com/RobMitt/grill-me-skill)
> 和 [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail)，MIT）。

### 一、`grill me` —— 把方案问到底

**触发**：用户说「grill me」；或者我要动一块没测过的界面之前。

**规则**：

* **用 `ask_user_question` 弹选项窗口**，不要用纯文本提问
* **一次只问一个问题**，拿到答案再问下一个
* **每个问题给 2~4 个具体选项** —— 「是/否」这种除非真的二分，否则没用
* **能自己查代码回答的，就不要问用户**
* 沿着设计决策树一个个分支走，直到没有未决问题
* 走完之后给一份「所有已定决策」的摘要

**在本仓的用法**：改任何一块界面前，把
「这一步要动哪些元素 / 状态怎么判 / 失败了算不算成功」问到底。

**别一次丢五个问题。一次一个。**

### 二、`ponytail` —— 懒惰资深工程师

**触发**：用户说「ponytail」「be lazy」「最简单的方案」「yagni」；
或者抱怨过度设计。

**核心**：**能一行解决就一行；没人要的功能一律不写，但要在回复里点出名字。**
每次回复结尾补两行：**跳过了什么、没检查什么、有什么风险必须知道。**

**取第一个「完整可用」的方案**：

1. **这东西需要存在吗？** 不需要就不写
2. **本仓已经有了？** 用已有的一模一样用
3. **标准库 / 平台自带？** 用它
4. **已装的依赖？** 用它，**永远不要为了几行代码加依赖**
5. **能一行写完？** 一行
6. 否则：能用的最少代码

**三条「绝不裁剪」**：信任边界的校验、防丢数据的错误处理、用户明确要的东西。

#### **在本仓用它时有一条硬冲突要先解决**

ponytail 要「最小改动」，**而本仓最贵的 bug 恰恰是「最小改动绕过了校验」**
（`_select_once` 点了不验、`is_equipped` 只看一个词、计划说五步只做一步）。

**所以在本仓：**

| | |
|---|---|
| ✅ **代码量**要最小 | 复用 `core/atomic` / `core/cli` / `core/anchors` / `core/fail_capture` |
| ❌ **校验**不许省 | 每个动作必须有后置条件；没测过的界面不许写「顺手就做了」 |
| ❌ **三态**不许省 | `True / False / None` 三者必须分开，别把「不知道」写成 `False` |

**一句话：懒惰用在「不写没人要的东西」，不懒惰用在「验证」上。**

---

## 这是什么

操作绝区零游戏的 CLI 工具集。要养哪个角色，就跑对应的命令。

**不是库，是命令行程序。** 所有交互都通过 `python tools/xxx.py` + 文件输出。

---

## 前置条件（缺一个就跑不了）

```bash
python tools/check_config.py     # 一条命令查全部
```

它会检查：

| 检查项 | 缺了会怎样 |
|---|---|
| 路径配置（OneDragon / 游戏 exe） | 所有工具都报配置缺失 |
| **OneDragon OCR 模块** | 读不了游戏画面 |
| 角色配置（disc_meta.json） | 不知道角色的套装/词条要求 |

**另需：游戏开着。** 没开就先跑：

```bash
python tools/zzz_launch.py       # 启动 + 等窗口 + 点进入游戏，约 72 秒
```

---

## 五条命令跑通

```bash
python tools/check_config.py                    # 1 环境
python tools/zzz_launch.py                      # 2 游戏
python tools/zzz_status.py <agent> --json       # 3 读状态（必须先做）
python tools/zzz_disc_daily.py <agent> --offline # 4 出计划（秒出，不碰游戏）
python tools/zzz_daily.py <agent> --run         # 5 真跑
```

`<agent>` 是角色名，如 `佩洛伊斯`。可用角色见 `tools/disc_meta.json`。

---

## 重要约定

### 退出码

> ⚠️ **这张表只对 `zzz_launch` / `zzz_status` 这类「一条命令一个目的」的工具成立（BUG-182）。**
>
> 有 4 个工具把同一批码当成「第 N 步失败」用 —— `zzz_equip`（底部没按钮返 6）、
> `zzz_tune`（定向失败返 6）、`zzz_wengine`（读不到推荐返 6）。
> **它们的 6 和「需要人工登录」无关**，重试一次通常就过。
>
> 看到 6 之前先看是哪个工具、看它自己的输出最后一行。

```
0  成功
1  一般失败
2  配置缺失 / 参数错误
3  选不中角色
4  到不了目标界面
5  等窗口/条件超时   ← **游戏没开也走这个**（Vision 直接 SystemExit(5)）
6  需要人工登录      ← 不要重试，叫人
7  等进入游戏超时
8  读不到数据
9  参数写错（`ARGERR:` 前缀）   ← **和 2 分开了**（BUG-220）
```

`2` 现在是**配置缺失**（没装 OneDragon / 没配 paths.json），
`9` 是**参数写错**（`--json` 打给了不支持的工具、拼错开关）。

两个码的处理方式相反：前者配好环境重试有用，后者**重试一万次也没用** ——
原来挤在同一个 `2` 里，agent 分不出该修环境还是改命令。

共享实现在 `tools/core/cli.py`，40 个工具都用它。

### 同名开关的语义（**别看名字猜**）

有几个开关在**不同工具里含义不同**（BUG-210~217 量出来的）。改名会破坏
现有命令，所以这里把真实语义列清楚 —— 照着表用。

**`--times`：6 个工具、5 种默认值，单位都不一样**

| 工具 | `--times` 的含义 | 默认 |
|---|---|---|
| `zzz_tune.py` | **调律倍率**（×1 省母盘 / ×10 一次多点） | 10 |
| `zzz_wengine.py` | 音擎**强化几次** | 20 |
| `zzz_level.py` | **升级几次** | 5 |
| `zzz_core.py` | 核心技**刷几圈** | 1 |
| `od_material_farm.py` | **刷几次本** | 2 |

**`--slot` vs `--slots`：单复数不是笔误，是两件事**

| 开关 | 含义 | 出现在 |
|---|---|---|
| `--slot N` | **一个**位号（1~6） | `zzz_convert` / `zzz_equip` / `zzz_tune` |
| `--slots 1,2,3` | **一串**位号 | `zzz_disc_cycle` / `zzz_disc_train` |

**`--dry` vs `--dry-run`：同一件事两个名字**

| 名字 | 出现在 |
|---|---|
| `--dry` | `zzz_equip` / `zzz_tune` |
| `--dry-run` | `publish_github` / `zzz_agent_plan` |

`--max` 也有两种意思：`zzz_daily --max` = **最多跑几个角色**（0=不限），
`zzz_skill --max` = **每个技能最多升几级**。

**`--level` 更是两件完全不同的事**

| 工具 | `--level` 的含义 |
|---|---|
| `od_material_farm.py` | 副本的**挑战等级**（如「默认等级」/ 高阶） |
| `zzz_equip.py` | **优先选这个等级的盘**（`-1` = 不限） |

**角色名：位置参数和 `--agent` 两种写法都有**

| 写法 | 工具数 | 例子 |
|---|---|---|
| 位置参数 `<agent>` | 15 个 | `zzz_status.py 佩洛伊斯` |
| `--agent <名字>` | 12 个 | `zzz_equip.py --agent 佩洛伊斯 show` |

**同一条命令里混用会报错** —— 有的工具**只认**位置参数（`zzz_status` /
`zzz_daily` / `zzz_disc_daily`），有的**只认** `--agent`（`zzz_equip` /
`zzz_convert` / `zzz_core` / `zzz_level` / `zzz_skill` / `zzz_wengine`）。
拿不准就跑 `--help` 看一眼，别照别的工具的习惯套。

### 哪些工具有副作用

**标了 `destructive: true` 的会真的改游戏数据**（花电量、花材料、换盘、拆解）：

```
zzz_daily          角色养成一轮（最重，会花电量/材料）
zzz_disc_daily     驱动盘养成一天
zzz_grind          多轮收敛
zzz_equip          换装 / 升级驱动盘（花材料，不可逆）
od_material_farm   刷本（消耗电量）
run_dismantle      拆解已弃置驱动盘 ← **不可逆，必须先看清数量**
zzz_disc_cycle     升级+判定+标记弃置+拆解（-recycle 时不可逆）
zzz_disc_train     驱动盘训练（真花材料升级，不可逆）
zzz_convert        材料转化（消耗低阶材料，不可逆）
zzz_core           核心技升级（花认证章）
zzz_level          角色升级（花调查员记录/认证章）
zzz_skill          技能升级（花认证章）
zzz_skill_target   设特训目标（改游戏状态）
zzz_tune           调律（花母盘）
zzz_wengine        音擎强化（花蓄电池/丁尼）
```

**这份名单原来少 7 个**（BUG-206）—— `zzz_convert` / `zzz_core` / `zzz_level` /
`zzz_skill` / `zzz_skill_target` / `zzz_tune` / `zzz_wengine` 都会花材料，
但 `tools.json` 和这里都没写。**现在两边都由源码派生**：
工具里写 `_Parser(destructive=True)`，`gen_manifest` 读它，
`--help` 也会打警告。**别只看这份名单 —— 以 `tools.json` 的 `destructive` 为准。**

**拆解类没有「撤销」。** `run_dismantle` 不加 `--run` 只统计会拆多少张；
`zzz_disc_cycle --recycle` 拆前有两道闸（比例 + 数量），任一不过就中止。
**别在没看清数量的情况下加 `--run`。**

**安全做法：先跑不带 `--run` 的版本看计划。**

```bash
python tools/zzz_daily.py 佩洛伊斯            # 只出计划
python tools/zzz_daily.py 佩洛伊斯 --run      # 真跑
```

### 结构化输出

**实测过**（对每个工具跑 `--help` 看有没有 `--json`），现在只有这 7 个有：

```
zzz_status.py          → state/status_<agent>.json
zzz_gap.py
zzz_guide.py
zzz_guide_agents.py
zzz_guide_disc.py      → 「养成指南 → 方案概览 → 驱动盘推荐」的原始 OCR
zzz_resource.py        （在子命令上：`zzz_resource.py check --json`）
zzz_uid.py
```

**这份清单现在和 `tools.json` 的 `json_output` 一致**（那个字段由
`gen_manifest.py` **解析 AST** 得出，不是搜字符串 —— 搜字符串会把
「注释里提到 --json」也算上，实测误标过 6 个工具）。
跑 `python tools/gen_manifest.py` 重生成后，可以对照这份。

其余工具输出**只是给人看的文本**，要数据就读 `state/*.json`。

**注意：`zzz_daily` / `zzz_grind` / `zzz_disc_daily` / `zzz_plan` 都没有 `--json`。**
它们会往 `state/` 写文件，但**标准输出不是 JSON** ——
对着它们调 `--json` 会被 argparse 当成未知参数，**exit 2**，
看起来像「配置缺失」，很容易误判。

（这份清单原来是错的：写着 `zzz_plan` / `zzz_auto` / `zzz_daily` /
`zzz_disc_daily` / `zzz_grind` 有 `--json`，实际 6 个里 5 个没有。
文档和代码脱节比没有文档更糟 —— 照着它调用只会得到一个 exit 2。）

### 状态文件

```
state/status_<agent>.json     角色当前状态（最重要的中间产物）
state/plan.json               换装计划
state/disc_progress.json      养成历史（list，每次跑追加一条）
state/core_status_<agent>.json   核心技 A~F（**按角色**，E34）
state/skill_status.json       技能等级
```

字段定义见 [tools.json](tools.json) 的 `state_schema`。

---

## 场景：用户想养个角色，但没说哪个

**这是最常见的第一次用法。** 按这个顺序走：

```bash
# ① 确保游戏开着（没开就启动，约 72 秒）
python tools/zzz_launch.py

# ② 扫账号上有哪些角色 —— 输出一份可以直接给用户看的菜单
python tools/zzz_who.py --scan
```

`--scan` 的输出长这样，**直接把整段贴给用户**：

```
你的账号有 14 个角色：

 1. 佩洛伊斯　强攻·以太　24.0/28　·未毕业　主词条错3个
 2. 丽娜　　　支援·电　　0.0/28　·未毕业
 …
14. 波可娜　击破·物理　未盘点

要养哪个？直接说名字就行（例如「养佩洛伊斯」）
```

```bash
# ③ 用户说了名字之后，先盘点一次（必须，否则后续读不到数据）
python tools/zzz_status.py <角色名> --json

# ④ 真跑
python tools/zzz_daily.py <角色名> --run
```

**注意这几件事：**

| 情况 | 怎么办 |
|---|---|
| `--scan` 一个也扫不到 | 游戏没开 / 不是 1920x1080 → 先跑 `zzz_launch.py` |
| `--scan` 很慢 | 正常，**实测约 6 分钟**（要滚 10+ 屏，每屏都 OCR）。别当成卡死 |
| 用户说的名字不在菜单里 | 可能是错字 → 直接跑，`resolve_agent` 会自动纠正或报错 |
| 菜单里显示「未盘点」 | 正常，说明还没读过那个角色，跑了 `zzz_status` 就有数了 |
| 想一直养到毕业 | 用 `zzz_grind <角色> --run --target 28` |
| 想每天自动跑 | 见 INSTALL.md 的 schtasks 那一节 |

**没扫过想直接看菜单？** `python tools/zzz_who.py --menu` ——
它会提示你「先扫」，并把**角色库里的全部 64 个**列出来（那不是账号角色，别混）。

---

## 场景：用户说「养 XXX」但没说做什么

**默认动作是「跑一轮完整养成」**：

```bash
python tools/zzz_status.py XXX --json     # 先盘点
python tools/zzz_daily.py XXX --run       # 再跑
```

**跑之前先用计划模式看一眼。** 注意「计划模式」分两种，快慢差 100 倍：

| 命令 | 耗时 | 会不会碰游戏 |
|---|---|---|
| `zzz_daily XXX`（计划） | **~1 秒** | 不碰（2026-11-26 起，之前要 76 秒） |
| `zzz_disc_daily XXX --offline` | **~0.3 秒** | 不碰，只读缓存（数据可能过期） |
| `zzz_disc_daily XXX` | ~4 分钟 | **读一次游戏** |
| `zzz_plan XXX` | **~80 秒** | **读一次游戏**（要扫描全部盘） |
| `zzz_grind XXX`（计划） | 数分钟 | 内部要多次盘点 |

```bash
python tools/zzz_daily.py XXX                 # 出计划，约 1 秒，不碰游戏
python tools/zzz_disc_daily.py XXX --offline  # 秒出，只读缓存
```

**别指望 `zzz_plan` 是秒级的** —— 它必须把驱动盘仓库扫一遍才知道该换什么。

计划里会写清楚「今天该做什么」，你可以把它转述给用户确认，再 `--run`。

---

## 典型任务怎么组合

### 任务：看这个角色现在什么水平

```bash
python tools/zzz_status.py 佩洛伊斯 --json
# 读 state/status_佩洛伊斯.json
# total=质量分  blue_total=有效副词条个数  slots=[6个位号]
```

### 任务：今天该做什么（不动游戏）

```bash
python tools/zzz_disc_daily.py 佩洛伊斯 --offline
# 输出分 ①~④ 段：盘点 / 缺口 / 电量 / 动作建议
# 加 --offline 是 0.5 秒；不加会读一次游戏，约 4 分钟
```

### 任务：跑一轮完整养成

```bash
python tools/zzz_daily.py 佩洛伊斯 --run
# 会花电量、材料。跑完追加一条到 state/disc_progress.json
```

### 任务：一次养多个角色

编辑 `targets.json`：

```json
{"agents": ["佩洛伊斯", "丽娜"]}
```

```bash
python tools/zzz_daily.py --from-targets                  # 计划
python tools/zzz_daily.py --from-targets --run            # 真跑
python tools/zzz_daily.py --from-targets --max 2 --run    # 今天只养 2 个
```

按 `targets.json` 里的顺序跑，不重新排序（你想先养谁就写前面）。
单个角色失败不会中断整批，只打印返回码然后继续。

### 任务：看养成进度曲线

```bash
python tools/zzz_who.py 佩洛伊斯 --history
```

输出长这样：

```
  11-24 22:52    20.5   ██████████░░░░  蓝10
  11-25 07:41    24.0   ████████████░░  蓝11   ▲ +3.5
  起点 20.5 → 现在 24.0，涨了 3.5
  距小毕业 28 还差 4.0
  位号变化：
    3号位  5.5 → 6.5   ▲ +1.0
    4号位  1.5 → 4.0   ▲ +2.5 （啄木鸟电音 → 拂晓行纪）
```

**记录少于 3 条时会警告「速率是单次跳跃外推的」** ——
一次大改造（同时换装+训练+刷本）不是每天都能做到。

### 任务：让游戏自己路由到要刷的副本（不用维护材料对照表）

```bash
python tools/zzz_agent_plan.py --list                    # 有哪些副本可去（4 类别全列）
python tools/zzz_agent_plan.py 佩洛伊斯                  # 设特训目标
python tools/zzz_agent_plan.py 佩洛伊斯 --go 「征服者」   # 设完直接传送到征服者
```

**界面流程**（真机实测）：`F2 → 快捷手册 → 训练 Tab → 更换特训目标 →
网格点头像（名字上方 60px）→ 设置为目标 → 确认 → 前往 → 确认传送`。

四个坑：

* **F2 才是打开快捷手册的方式**，主菜单底部栏里没有这一项
  （OneDragon 的 `OpenCompendium` 走菜单那条路，在本版走不通）
* 点「设置为目标」之后**还有一步「确认」**（替换确认框），不点等于没设
* 判「还在网格上」**不能用「特训目标」** —— 网格标题是「**更换**特训目标」，
  包含那四个字，`find` 会命中；用「特训方案」（网格独有）
* 「特训目标」面板里，任务名和它那行的「前往」**y 差约 80px**，
  不是同一 y —— 按同一 y 配对会配到别的行、传送到错的副本

### 任务：只看驱动盘换装建议

```bash
python tools/zzz_plan.py 佩洛伊斯          # 只看
python tools/zzz_plan.py 佩洛伊斯 --apply  # 真换
```

---

## 容易踩的坑

### 0. **「点了没反应」第一步就截图 —— 别猜坐标**

> **这是本仓最贵的一条教训，写在这里是因为它反复发生。**

**现象**：代码点了一个元素，画面没变化，于是开始猜「坐标错了」「区域不对」
「判据不严」，改一轮、再改一轮，**方向全错。**

**2026-12-01 的实例**：`switch_to_detail()` 要切到「养成材料明细」。
它 `click("养成材料明细", ...)` —— **点了没反应**。

我改了三轮：

1. 怀疑判据 `"所需" in text` 太松（它确实太松，但**不是主因**）
2. 改成「必须同时看到 所需 + 仍需/已有」-> 函数从谎报 True 变 False
3. 又怀疑区域写死 -> 改成全屏找

**都不对。** 用户说「你截个图给我看看」，截图一看：

```
┌─ 养成材料计算 ───────────────────── X ─┐
│ 需要获取的材料                            │
│   [28] [71] [9] [60] [127] [已满足]       │
│ 所需材料与仓库内材料按照最高稀有度合成计算   │
├───────────────────────────────────────────┤
│ 养成材料明细            <- **这是区块标题** │
│ 仓库数据计算存在10分钟左右延迟，请悉知       │
└───────────────────────────────────────────┘
```

**「养成材料明细」根本不是能点的标签，是下一屏那个区块的标题。**
正确做法是**往下滚**。我点了四轮标题。

### 所以：**点了没反应 -> 立刻截图**

```python
from core import fail_capture
fail_capture.capture(vs, "点了没反应", "<对象>")
# -> state/failures/<时间>_点了没反应_<对象>/{frame.png, ocr.tsv, meta.json}
```

然后 **`read_image` 看那张 `frame.png`**。

**「我说的元素」和「屏幕上的东西」经常不是一个东西** ——
OCR 只告诉你「这儿有这几个字」，**不告诉你它是标题还是按钮、在不在视野里、
是不是被别的面板盖住**。

**截图是唯一能一次性回答这些的手段。**

顺带两条：

* **截图也能验证「是不是根本没到那一页」** ——
  很多「点了没反应」其实是「上一步没成功，还停在上上页」
* **`ocr.tsv` 里的坐标是和 `frame.png` 一一对应的** ——
  对着图看坐标，就知道自己点的到底落在什么上面

---


### 1. `zzz_status` 必须至少跑一次

其他工具读 `state/status_<agent>.json`，没有这个文件会报：

```
还没有「XXX」的状态数据。先跑：
  python tools/zzz_status.py XXX --json
```

### 2. 分辨率必须是 1920x1080

所有坐标按这个分辨率标定。别的分辨率会全部点错位置。

### 3. 游戏窗口必须在前台

工具靠 Win32 找窗口 + 注入输入。窗口最小化或被遮挡会失败。

### 4. 有些工具很慢

```
zzz_disc_v2        5-40 分钟（逐位号滚动读仓库）
zzz_daily --run    10-40 分钟（含刷本和战斗）
od_material_farm   2-15 分钟（看刷几次）
```

**别设短超时就杀掉**，会留下半完成状态。

### 5. 别并发跑两个会动游戏的工具

它们都靠「截图 → 判断 → 点击」的循环，并发会让彼此的判断错乱。
**串行执行。**

### 6. 电量上限 240，6 分钟回 1 点

```
python tools/zzz_resource.py check      # 看当前电量
```

**满了不回复**，所以电量满了就该刷掉。

---

## 理解数据口径

### 质量分（`total`）vs 有效副词条个数（`blue_total`）

**这是两个不同的数，别混。**

```
blue_total = 4   游戏里标蓝的副词条有几条（肉眼能数）
total    = 12.0  口径B：存在1分 + 每升1次1分（升过的算更多）
```

- 给用户看进度 → 用 `total`（目标 28 / 32 / 37）
- 说「有几条有效词条」→ 用 `blue_total`

### 主词条（`main_verdict`）

```
good     在角色推荐列表里
weak     不在推荐里但能用
bad      对这个角色完全无效（如以太角色装火伤）
unknown  读不到
```

**`bad` 的优先级高于副词条好坏。** 主词条错 = 这条主属性白丢。

---

## 扩展

### 加一个角色

1. 在 `tools/disc_meta.json` 的 `角色` 下加一段：

```json
"角色名": {
  "定位": "强攻|异常|击破|支援|防护",
  "四件套": "套装名",
  "两件套候选": ["套装A", "套装B"],
  "主词条": {"4": ["暴击率"], "5": ["属性伤害", "攻击力"], "6": ["攻击力"]},
  "有效副词条": ["攻击力百分比", "暴击率", "暴击伤害"],
  "次选副词条": ["攻击力", "穿透率"]
}
```

2. 在 `tools/core/game_cfg.py` 的 `AGENT_ELEMENT` 加属性
3. 跑一次 `python tools/zzz_status.py 角色名 --json`

### 加一个界面

见 [MAINTENANCE.md](MAINTENANCE.md)。改完必须跑：

```bash
python tools/smoke_test.py
python tools/audit_stale_frame.py
python tools/audit_patterns.py
```

---

## 自检工具

改完代码或怀疑有问题时：

```bash
python tools/run_tests.py             # 单元测试（判盘/止损/调律/名字/等级匹配/换装确认/成本表，300+ 个用例）
python tools/smoke_test.py             # 全部工具的语法 + 导入
python tools/audit_self.py             # 有没有违反项目自己的规矩
python tools/audit_stale_frame.py      # 读旧帧（改画面后立刻读）
python tools/audit_patterns.py         # 历史 bug 模式
python tools/audit_release.py          # 发布集自洽（依赖都在发布集里吗）
python tools/audit_ship.py             # 终极验证（复制到临时目录完整跑）
python tools/check_config.py           # 环境
python tools/gen_manifest.py           # 重新生成 tools.json
```

**全绿才算改完。**

### 改了行为 → **必须同步改测试**

```bash
python tools/run_tests.py     # 改完立刻跑，别等提交前
```

**测试是「结论的快照」。** 你改了结论，测试还停在旧结论上 ——
它就从「这个 bug 的防护」变成「这个 bug 的阻碍」。

实测踩过：把 `主菜单 → 世界` 从「单 ESC」改成「交替 B/ESC」，
代码回退了但**测试没跟着回退**，于是 `run_tests` 红了、
`audit_ship` 也红了，而那一次「红」是**对的** ——
它在提醒我「代码和你上次确认的事实不一致了」。

**判断标准**：这条断言写的是「**我实测过的事实**」还是「**当前实现的样子**」？

· 前者（`主菜单上单按 ESC 有效，按 B 会打开别的面板`）→ 事实变了就改测试，
  并在注释里写清「什么时候、为什么变的」
· 后者（`assertIn("ok, out = run(", src)`）→ 尽量改成验证**行为**，
  只保留「守卫存在性」的粗检查

**提交前跑一遍全套**，别只跑 `run_tests`：

```bash
python tools/check_config.py; python tools/run_tests.py; python tools/smoke_test.py
python tools/audit_self.py; python tools/audit_patterns.py; python tools/audit_release.py
python tools/audit_ship.py; python tools/audit_stale_frame.py
```

`audit_ship` 特别重要 —— 它会在**发布集子集**里重跑测试，
能抓到「只在全仓里成立」的假设（我加的一条测试就因为假定
`AGENTS.md` 一定存在而红过）。

---

## 许可提醒（给接手的 agent）

本仓是 **MIT**，但**运行时依赖 GPL-3.0 的 OneDragon**（`sys.path.insert` + import）。

**发布时要注意**：
* 只发本仓 -> 发的是 MIT 代码，没问题
* 把 OneDragon 一起打包发 -> **合并产物要按 GPL-3.0**

详见 README 的「依赖与许可」。
