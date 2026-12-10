---
name: review-bugbot-fix
description: >-
  反复执行 review-bugbot，修复本轮新发现的问题，再复查，直到某一轮没有新问题。
  Use when the user says /review-bugbot-fix, review-bugbot 然后修复,
  bugbot 修到没有新问题, fix until Bugbot finds no new issues, or asks to
  loop Bugbot review and fixes.
---

# Review Bugbot Fix

先跑一轮 `/review-bugbot`，修复本轮新问题，再跑 `/review-bugbot`。重复，直到某一轮没有发现新问题。

调用本 skill 就是用户明确要求修复并重新审查。`review-bugbot` 里「不要修复、不要重跑」的限制不适用于本循环。

## 每一轮审查

每一轮先读取并严格遵循 `review-bugbot`，只做一轮：

- 默认 `Diff: branch changes`。用户明确只要未提交改动时，用 `uncommitted changes`。
- 每次只启动一个 bugbot subagent：`description` 为 `Bugbot`，`run_in_background: false`。
- 启动前不要自己计算 diff。失败重试、空 diff、findings 表格，全部按 `review-bugbot` 执行。
- 一次循环只审查一个 git 仓库。用户指定了仓库就用那个；否则用当前改动所在仓库。多个仓库都有改动时，一个仓库跑完本循环再处理下一个。

每轮审查结束后，先按 `review-bugbot` 输出 findings 表，再改代码。

## 怎样算同一条问题

身份是「仓库相对路径 + 问题实质」。行号会因修改偏移，不能单独作为身份。同一文件、同一缺陷，换一种说法仍是旧问题。拿不准时，本轮先当作新问题；下一轮实质相同则视为旧问题。

## 循环

最多 5 轮审查。

1. 跑一轮 review-bugbot。不要在第一轮审查之前改代码。
2. 没有 diff，或审查按 `review-bugbot` 无法完成：停止并说明原因。
3. `Bugbot found no bugs`：停止。
4. 从第 2 轮起，本轮每条问题都已在之前某轮出现过：停止。这就是没有发现新问题。
5. 只修复本轮新问题。改动保持最小，只处理 finding 指向的缺陷，沿用项目现有写法。不要提交，除非用户另外要求提交。
6. finding 是误报，或按它修改会让代码更差：不改代码，写明原因。这条仍算已见过。
7. 本轮没有改任何代码：停止，并列出仍在的问题。不要为同一条误报再跑审查。
8. 改完后立刻进入下一轮审查。两轮之间不要夹带无关修改。
9. 第 5 轮仍有新问题：停止，列出未关闭的问题，并说明已到轮次上限。

## 结束报告

用用户的语言，按这个顺序写：

1. 每一轮的 findings 表。没有问题时写 `Bugbot found no bugs`。
2. 修了什么：文件，以及为什么改。
3. 停止原因：没有问题、没有新问题、本轮未改代码，或达到 5 轮上限。
4. 仍在的问题。没有就写没有。

只有后续某轮不再报出某条问题，才能说这条已消除。
