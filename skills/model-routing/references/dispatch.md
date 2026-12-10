# 子代理派发

父会话模型选择器保持不动。调度 = 给子代理带上对应档位的 `model`。

## Cursor

用可指定 `model` 的任务/子代理工具。把 catalog 的 `cursor_model` 传进去，且必须出现在**本轮工具说明里的可用 slug 列表**：

| 档位 | 默认 slug |
| --- | --- |
| `lite` | `composer-2.5-fast` |
| `standard` | `inherit`（跟父会话）或列表里的中档 |
| `strong` | `cursor-grok-4.6-xhigh-fast` |

列表没有该 slug 时，把列表通过 `--available-model` 或 `--available-models` 传给 `scripts/route.py`；脚本会优先选名称里带 `fast` / 小体积的做 `lite`，带 `high` / `max` / `xhigh` 的做 `strong`，不要发明未列出的 id。

`inherit` 表示子代理沿用父会话，适合 `standard` 且父会话已经是均衡档。

## Qoder

Qoder 环境先用 `--platform qoder` 定档，派发子代理时优先使用输出里的 `selected_model`：

```powershell
python scripts/route.py --platform qoder "出技术方案"
python scripts/route.py --platform qoder --available-model lite --available-model efficient "出技术方案"
```

| 档位 | 默认 alias |
| --- | --- |
| `lite` | `lite` |
| `standard` | `efficient` |
| `strong` | `performance` |

若本轮 Qoder 可用 alias 列表缺少默认值，把可用 alias 通过 `--available-model` / `--available-models` 或 `--available-qoder-model` / `--available-qoder-models` 传给脚本；脚本会选择最接近目标档位的 alias，并把 `qoder_model_fallback` / `model_fallback` 标成 `true`。`selected_model` 是当前 `--platform` 下真正要传给子代理的值。

省略 `model` 等于 `inherit`，没有调度。不要给本 skill 的 `SKILL.md` 写死 `model:` 字段。

## 不要做的事

- 不要让用户去改对话框下拉框 / 敲 `/model` 来完成调度。
- 不要把三个不同档位的子任务塞进同一个子代理。
- 不要为「这个函数什么意思」这种纯短答再开子代理；父会话直接一句答完。
