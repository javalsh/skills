# 档位与模型映射

`catalog.json` 只描述 **Agent 对话框**要用的三档模型，不是业务 LLM 网关。稳定值是 `lite` / `standard` / `strong`。产品侧模型名会变，只改 JSON 里的 `cursor_model` / `qoder_alias`。

## 档位

| 档位 | 用途 | Cursor 默认 | Qoder 默认 |
| --- | --- | --- | --- |
| `lite` | 解释、查找、格式、文案、单点问答 | `composer-2.5-fast` | `lite` |
| `standard` | 常规改代码、修 bug、补测试 | `inherit`（子代理跟父会话） | `efficient` |
| `strong` | 需求拆分、架构、大重构、关键/生产 | `cursor-grok-4.6-xhigh-fast` | `performance` |

父会话选择器不改。`inherit` 只用于子代理沿用当前会话，适合均衡档。Qoder 中用 `python scripts/route.py --platform qoder "<子任务描述>"`，按输出的 `selected_model` 派发；可用 alias 不完整时传 `--available-model` 或 `--available-qoder-model` 让脚本选择最接近档位。

团队常用模型换了，只改这两列，然后从 `skills/general/model-routing` 目录跑 `python scripts/test_route.py`。不要把厂商营销名写进业务判断。

## 意图

`intents` 把话术映射到档位。多条同时命中时取**更高档**（`strong` > `standard` > `lite`），所以「简单说说怎么拆需求」仍走 `strong`。匹配前会做全角/半角和大小写归一化，所以 `Ｐ０` 与 `P0` 等价。

新增话术只加 `keywords`；中间插了字的说法用 `all_keywords`（组内词都出现才命中，如 `["需求","拆"]`）。需要搜代码/读多文件的轻任务加到 `tool_heavy_keywords` 或 `tool_heavy_all_keywords`，让 `lite` 任务也派子代理。口语化规划话术（如“研发事项”“实现步骤”“怎么落地”）优先补到 `planning`，减少复杂任务漏升档。

`lightweight_override_keywords` / `lightweight_override_all_keywords` 用于短文本里的术语解释、概念问答等轻任务；它会覆盖已命中的强/中档 intent，把结果降到 `lite` 并保留 `matched_intents` 供排查。输出里的 `confidence` 取值：明确规则或轻问答覆盖为 `high`，短问句/长文本启发式为 `medium`，默认兜底为 `low`。不要改 `scripts/route.py` 的档位顺序。
