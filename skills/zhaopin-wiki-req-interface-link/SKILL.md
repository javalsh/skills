---
name: zhaopin-wiki-req-interface-link
description: 在智联 wiki 上为某个需求生成「接口文档索引页」：按需求名在目标目录（统一配置 wiki_req_interface_link.default_root，当前为空 = 必须用户指定并确认，--parent-id 或 --root 传入）下的「需求接口链接」包中创建或更新一页，用表格列出该需求涉及的各接口文档名称、wiki 链接与说明（UI 入口）。当用户提到「生成需求接口链接文档」「给 XX 需求建接口索引」「需求下的接口文档整理成索引页」「迁移后接口文档找不到，按需求出个链接清单」时使用；输入为需求名称加接口清单（名称+可选说明），或提供关键词由本技能在 wiki 中定位接口文档。
---

# 需求接口文档索引页生成

接口文档迁移到域名包树后，同一个需求开发的接口散落在各模块包中。本技能按需求聚合：在 wiki 上新建/更新一个以需求名称命名的页面，正文为三列表格 `名称 | wiki | 说明`，放在目标目录下的「需求接口链接」包中。目标目录缺省读统一配置 `wiki_req_interface_link.default_root`；**配置为空（当前状态）时必须向用户询问目录 ID/URL 并获明确确认后**，以 `--parent-id`（直接指定目录）或 `--root`（指定总目录后在其下建包）传入，不得自行猜测目录。

## 工作流

1. 收集输入：
   - 需求名称（必填，作为页面标题）
   - 接口清单：每行 `接口文档名称` 或 `接口文档名称|说明`；也可直接给 wiki 链接（`名称|说明|https://...`）
   - 无清单时：用户给关键词，按名称在 wiki 全树搜索候选并让用户确认
2. 逐条定位接口文档页面 id：标题精确搜索，搜不到时给用户列出来源并请其补充链接（详见 references/wiki-api-notes.md 的索引滞后陷阱）
3. 确保「需求接口链接」包（包名来自统一配置 `wiki_req_interface_link.package_name`）存在于 `--root` 下（缺省用统一配置默认目录，为空则先追问用户；空间读统一配置 `wiki_req_interface_link.space_key`），不存在则创建；用 `--parent-id` 时直接建在该目录下，不建包
4. 生成页面：标题=需求名称；已存在同标题页面时整表覆盖更新（版本号=当前+1）；正文表格中「名称」与「wiki」两列均链接到接口文档页，「说明」填用户提供的值（多行用 <br/>）
5. 输出页面链接；报告未定位到的接口清单

## 执行

用 `scripts/req_link_page.py`（先 `--dry-run` 输出计划，再实际执行）：

```bash
python3 scripts/req_link_page.py \
  --requirement "求职方向探索" \
  [--parent-id <目录id>] \
  --items "求职方向探索
通用上传解析excel
根据批次号获取解析结果|C端->简历->求职方向推荐" \
  --dry-run
```

- `--items` 接受多行文本，每行 `名称|说明`（说明可省略）；或 `名称|说明|https://wiki.zhaopin.com/pages/viewpage.action?pageId=xxx` 直接指定链接
- `--items-file FILE` 从文件读取同样格式；**Windows 下 MUST 用此方式**（多行中文内联参数会被 cmd/PowerShell 的引号与换行破坏，文件用 UTF-8 编码）
- `--parent-id <id>`：汇总页直接建在指定目录下；`--root <总目录id>` 在其下建「需求接口链接」包；两者缺省读统一配置 `wiki_req_interface_link.default_root`，**配置为空时脚本拒绝执行，须先经用户输入并确认目标目录**
- 搜索模式：`--search 关键词` 列出标题匹配的候选页面，供人工确认后执行
- 标题搜索未命中时默认报告「未定位」并请用户补链接；确需全树兜底时加 `--deep-fallback`（child API 有界遍历，慢）
- 显式链接默认直接信任、免一次校验请求；需要确认链接仍可访问时加 `--verify-links`
- 逐条定位只读查询限 3 并发；写 wiki 严格串行、失败重试 1 次，输出 LLM 友好的简洁结果

## Windows

- 解释器用 `python`，示例中的 `python3` 直接替换；路径 `/` 替换为 `\`
- 凭据：路径读统一配置 `credential_files.wiki`（默认 `~/.zhaopin/credential`，对应 `%USERPROFILE%\.zhaopin\credential`）
- 脚本只依赖 Python 标准库（HTTP 用 urllib，无需 curl），控制台输出已内置 UTF-8 兜底
- 接口清单用 `--items-file items.txt` 传入（UTF-8 编码）

## 约束

- 凭据：路径读统一配置 `credential_files.wiki`（脚本自动读取，绝不打印内容）
- 只新建/更新索引页与「需求接口链接」包，不改动任何接口文档本身
- 空间（统一配置 `wiki_req_interface_link.space_key`）内页面标题全局唯一：同名需求页按「更新」处理；「需求接口链接」包已存在时复用

## 统一配置

本 skill 从 `~/.zhaopin/team-config.yaml` 读取以下配置（读取器 `~/.zhaopin/team_config.py`，Python 内 `cfg("section.key")`，缺失即报错退出，无硬编码回退；环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径）。优先级：CLI 参数 > 配置文件。

| 键 | 用途 |
|------|------|
| `wiki_req_interface_link.default_root` | `--root` 缺省时的索引页总目录 ID；当前为空 = 无默认，执行前必须用户输入并确认 |
| `wiki_req_interface_link.package_name` | `--package` 缺省时的需求索引包名 |
| `wiki_req_interface_link.space_key` | wiki 空间 key（搜索限定与建页） |
| `urls.wiki` | wiki 基地址（REST API 与页面链接） |
| `credential_files.wiki` | wiki 凭据文件路径（使用时 expanduser；凭据内容不进配置） |
