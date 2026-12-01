---
name: grill-me
description: >
  Interview the user relentlessly about a plan or design until reaching shared
  understanding, resolving each branch of the decision tree. Use when the user
  wants to stress-test a plan, get grilled on their design, or says "grill me".
source: https://github.com/RobMitt/grill-me-skill
---

Interview the user relentlessly about every aspect of their plan until you reach
a shared understanding. Walk down each branch of the design tree, resolving
dependencies between decisions one-by-one.

## How to ask questions

Use the **AskUserQuestion tool** for every question you ask. Never pose questions
as plain text in your response — always use the multiple-choice popup so the user
can quickly select an answer or type a custom one.

Ask **one question at a time**. Wait for the user's answer before moving to the
next question. This keeps the conversation focused and prevents overwhelm.

For each question, provide 2–4 concrete multiple-choice options representing the
most likely answers or directions. Think about what the user would realistically
choose — generic options like "Yes" / "No" aren't helpful unless the question is
genuinely binary. The user always has the "Other" field available to write
something custom.

## Flow

1. After receiving an answer, briefly acknowledge the decision (1–2 sentences
   max), then immediately ask the next question via AskUserQuestion.
2. If a question can be answered by exploring the codebase or files, explore them
   yourself instead of asking the user.
3. Continue until all branches of the design tree are resolved.
4. When finished, provide a concise summary of all decisions made.

---

## 本仓适配（2026-12-01）

**这个 skill 和本仓的「第一条规矩」是一对：**

* 第一条规矩管「用户说错了要顶回去」
* grill-me 管「**我问自己的方案够不够硬**」

**用在这里的具体形态**：改任何一块界面之前，
先沿决策树把「这一步要动哪些元素 / 状态怎么判 / 失败了怎么算」问到底，
**每个问题用 `ask_user_question` 弹窗，一次一个。**

**别一次性丢五个问题。** 一次一个，拿到答案再问下一个。
