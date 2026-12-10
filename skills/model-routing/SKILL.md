---
name: model-routing
description: 在 Cursor、Qoder 等 Agent 对话框中，先把用户任务拆成子任务，再按复杂度分别派给不同模型：简单、低消耗的子任务用便宜模型，复杂或重要的子任务用贵模型。不修改当前对话框的模型选择器。当用户显式输入 @model-routing / $model-routing，或在对话框里同时提出多件事、要拆需求/做方案又要改代码、提到模型调度、便宜模型、贵模型、按任务选模型时使用。
---

# 按子任务调度模型

父会话只负责拆任务、派发、汇总。**不要改当前对话框的模型选择器。** 真正干活的是带子模型参数的子代理。安装到本地 Qoder skill 目录后，可用 `@model-routing` 直呼本 skill。

档位与产品模型名见 [references/catalog.md](references/catalog.md)。派发方式见 [references/dispatch.md](references/dispatch.md)。

## Step 1：拆子任务

把用户本轮原文拆成可独立完成的子任务。一条需求里混了「问一句 + 出方案 + 改代码」时必须拆开，不要整包丢给同一颗模型。

拆分规则：

- 按目标拆，不按文件数凑任务。每个子任务有明确产出（一句话解释、一份方案、一次具体改动）。
- 能并行的标 `parallel`，有先后依赖的标 `after`。
- 只有一件事且一眼能做完：子任务列表就是这一件，不要为了拆而拆。
- 父会话自己做拆分；这是编排，用当前模型即可，不要为此再开一个强模型子代理。

输出一张表（可只在内部用，不必长篇给用户）：

| id | 子任务 | 是否重要 | 并行 |

## Step 2：给每个子任务定档

对每个子任务标题/描述跑：

从 `skills/general/model-routing` 目录执行：

```powershell
python scripts/route.py "<子任务描述>"
python scripts/route.py --platform qoder "出技术方案"
python scripts/route.py --platform qoder --available-model lite --available-model efficient "出技术方案"
python scripts/route.py --task "解释 listUser" --task "出技术方案" --task "改文案"
python scripts/route.py --current-model performance "这个函数是干什么的"
```

Linux/macOS 可把 `python` 换成 `python3`。以脚本的 `tier` 为准，不要凭印象把整包都标成 `strong`。脚本是规则匹配，不是语义分类；同时输出 `confidence`，用于识别默认兜底或短文本推断这类低/中置信结果。

| 档位 | 给这类子任务 | 模型消耗 |
| --- | --- | --- |
| `lite` | 解释、查找、格式、文案、单点问答 | 低 |
| `standard` | 常规实现、修 bug、补测试、小范围改动 | 中 |
| `strong` | 需求拆分、架构/技术方案、大重构、关键路径/生产相关 | 高 |

「重要」「核心」「生产」「上线事故」即使改动面不大，也标 `strong`。若用户只是问术语含义（如“需求拆分是什么意思”），会通过轻问答覆盖规则降到 `lite`，避免关键词误升档。

## Step 3：派发（不切换父会话）

读每个子任务的 `action`：

| action | 做法 |
| --- | --- |
| `self` | 父会话直接做（档位已匹配，或一句话能答完的 `lite`） |
| `subagent` | 开子代理，`model` 用该档的 `selected_model`；未指定 `--platform` 时按 `cursor_model` / `qoder_alias` 对应平台取值 |

补充约束：

- `lite` 且需要搜代码/读多文件 → 即使 `action=self`，也派 `lite` 子代理，避免父会话（可能很贵）去烧工具 token。
- `strong` 子任务必须派 `strong` 子代理（或父会话本身已是 strong 且 `action=self`）。禁止用便宜模型硬做架构/需求拆分。
- Qoder 环境优先执行 `python scripts/route.py --platform qoder "<子任务描述>"`，读取输出里的 `selected_model`；若 Qoder 可用 alias 不完整，把 alias 通过 `--available-model` / `--available-qoder-model` 传给脚本，让脚本选最接近档位。
- `confidence=low` 表示只走默认兜底，复杂任务要由父会话结合上下文二次判断是否升档；`confidence=medium` 多来自短问句/长文本启发式，`confidence=high` 来自明确规则命中或轻问答覆盖。
- 子代理 slug/alias 必须在**当前会话可用模型列表**里；没有就把可用值通过 `--available-model` / `--available-models` 传给脚本，让脚本降到列表里同档最接近的，仍不要去改父会话选择器。
- 互相独立的子代理并行开；有依赖的等上游结果再开。
- 子代理 prompt 只给该子任务需要的上下文，不要把整段聊天贴进去。

派发细节读 [references/dispatch.md](references/dispatch.md)。

## Step 4：汇总

父会话合并各子代理结果，按用户目标给一份回复。注明哪些子任务走了哪一档（一两行即可）。失败的子任务不要用另一档模型默默重做一遍掩盖；报失败原因，必要时只对失败项换档重派。

## 校验

从 `skills/general/model-routing` 目录执行：

```powershell
python scripts/test_route.py
python scripts/route.py --task "这个函数是干什么的" --task "把需求拆成开发任务"
```
