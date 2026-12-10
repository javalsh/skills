---
name: auto-gen-api-doc
description: 供上游代码提交触发器 skill 在 push 后转交使用：根据 push 的 before/after 记录识别 Java Thrift/RPC 接口改动，比较接口入参/出参是否变化；默认按发布模式运行，先用 cqlSearch 搜索候选文档，搜到候选则抛出让上游决策，未搜到才复用 gen-api-doc 新增 Confluence 接口文档；显式传 publish_to_wiki=false 时只输出摘要不写 wiki。当触发器 skill 检测到代码提交、push、merge 后需要自动维护接口文档，或用户要求“根据本次 push 分析接口文档影响”“自动判断接口入参出参变化并按需新增 wiki”时使用。
---

# Push 后自动维护接口文档

本 skill 不是代码提交触发器本身；它是被同一 Agent 的上游“代码提交 / push 触发器”skill 转交调用的下游 skill。输入是 push 记录与已检出的工程代码，输出是接口文档新增结果或候选更新决策结果。

## 前置

- `<gen-api-doc>` 是它的执行脚本路径，按此优先级解析：同仓库兄弟目录 `skills/backend/gen-api-doc` → `~/.qoder/skills/gen-api-doc` → 环境变量 `GEN_API_DOC_SKILL_DIR`。都找不到时停止并返回给上游触发器 skill。
- Wiki 已有文档判断必须先走 `scripts/search_wiki_docs.py` 调用 Confluence `cqlSearch`；运行时通过 `--user/--session-uuid` 或环境变量 `WIKI_SEARCH_USER`、`WIKI_SEARCH_SESSION_UUID` 提供参数，禁止把 sessionUuid 写入仓库。
- 渲染和发布所需的 `.ai/gen-wiki-doc.yaml`、`~/.zhaopin/credential` 前置条件与降级规则永远由 `gen-api-doc` 自身文档约定，本文不重复说明。
- 默认只生成会影响后续判断和执行的必要产物；Markdown 摘要、调试报告等给人看的文件只有显式传 `--summary` 时才生成；`page_body*.xml` 只在需要实际创建 wiki 页面前渲染。

## 输入契约

上游触发器 skill 只需要把下游任务放在目标 Java 工程目录执行，或提供 `repo_root`。其余信息按优先级自获取：

1. 显式命令行参数
2. 传入的 `push_record` JSON
3. CI 平台环境变量（GitLab CI 的 `CI_COMMIT_BEFORE_SHA`/`CI_COMMIT_SHA`/`CI_COMMIT_REF_NAME`/`CI_PROJECT_URL`，或 GitHub Actions 的 `GITHUB_EVENT_PATH` 事件文件 + `GITHUB_SHA`/`GITHUB_REF_NAME`/`GITHUB_REPOSITORY`）
4. 本地 git 推导（`HEAD`、当前分支、`remote.origin.url`）
5. 命令行默认值

`parent_page_id` 可选；未传时按统一配置解析：先查工程映射 `auto_gen_api_doc.project_parent_page_ids`，未命中用默认 `auto_gen_api_doc.default_parent_page_id`；显式传参可覆盖。**解析结果为空（默认为空且未命中映射）时，必须向用户询问父页面 ID/URL 并获明确确认后才能发布**，不得自行猜测目录。

| 字段 | 必填 | 说明 |
|------|------|------|
| `repo_root` | 可选 | 已检出到 push 后代码的 Java 工程根目录；未传时使用当前工作目录 |
| `before` | 见下文 | push 前 commit SHA；在 GitLab CI / GitHub Actions 流水线中可自获取，其他场景建议显式传入 |
| `after` | 可选 | push 后 commit SHA；未传时依序取 CI 环境变量或 `HEAD` |
| `ref` | 可选 | 分支或 tag；未传时依序取 CI 环境变量或 git 当前分支 |
| `parent_page_id` | 可选 | 接口文档父页面 ID 或含 `pageId=` 的 wiki URL；未传时按统一配置映射（工程映射 → 默认父页面），显式传参可覆盖；解析为空时须用户输入并确认 |
| `publish_to_wiki` | 可选 | 是否写入 Confluence wiki；默认 `true`，显式为 `false` 时只输出分析与搜索判定、不发布 |
| `push_record` | 可选 | 上游触发器 skill 落盘的完整 push JSON，可由脚本读取 |
| `merge_request_url` | 可选 | 调试入口：GitLab MR URL；脚本只从环境变量 `GITLAB_TOKEN` 读取 token，不接受明文 token 参数 |

**为什么 `before` 不能完全自获取**：“push 前远端分支指向哪里”这个信息不存在本地 git 历史里，它只在接收这次 push 的一方手里（git 服务端 webhook 或 CI 平台运行时环境变量）。如果上游触发器 skill 是跑在 GitLab CI / GitHub Actions 里，本 skill 会自己读平台环境变量拿到 `before`；如果是普通本地/手动会话，就没有通用方法能单凭 git 对象还原它，只能降级处理。

如果所有来源都没拿到 `before`，脚本会用 `after^..after` 降级处理；这只能准确覆盖单 commit push，多 commit push 会在报告中提示可能不完整。新增接口文档的父页面缺省按统一配置解析（显式 `parent_page_id` > 工程映射 > 默认父页面）；解析为空时先向用户询问并获确认，不发布。`publish_to_wiki` 默认为 `true`：默认先搜索 wiki 候选文档，搜索无结果且接口契约需要维护时，使用解析出的父页面新增 Confluence 文档。显式传入 `publish_to_wiki=false` 时只在对话中输出本次接口识别、入参/出参变化与搜索判定，不写 wiki。只允许处理本次 push 的代码记录，不主动监听仓库、不创建提交、不推送分支。

## 工作流

### MR URL 调试入口

如果输入的是 GitLab MR URL，先用只读脚本拉 MR 元信息和 diff：

```bash
python3 ~/.qoder/skills/auto-gen-api-doc/scripts/fetch_gitlab_mr.py --mr-url <merge_request_url> --output .ai/auto-gen-api-doc/mr-context.json
```

脚本只从环境变量 `GITLAB_TOKEN`（或 `--token-env` 指定的环境变量名）读取 token；不要把 token 写进命令、文件或仓库。该入口默认只产出 MR 候选接口/DTO 变更 JSON；如果没有本地仓库源码，只能做 diff 级静态判断，不能完整生成 before/after `api_data` 快照。

### Push / 本地仓库入口

1. 在 `repo_root` 或当前 Java 工程目录中运行变更检测。优先使用上游触发器 skill 传入的 push JSON；没有 JSON 时可只传 `--before`，其它上下文由脚本自获取：

```bash
python3 ~/.qoder/skills/auto-gen-api-doc/scripts/detect_changes.py --root <repo_root> --push-record <push_record.json> --output .ai/auto-gen-api-doc/targets.json
```

如果没有 JSON，建议只传 before；after 默认取 `HEAD`：

```bash
python3 ~/.qoder/skills/auto-gen-api-doc/scripts/detect_changes.py --root <repo_root> --before <before_sha> --output .ai/auto-gen-api-doc/targets.json
```

如果上游触发器 skill 本身跑在 GitLab CI / GitHub Actions 流水线里，不需要传任何额外参数，脚本会自动识别平台环境变量中的 before/after/ref 并进入 push 模式：

```bash
python3 ~/.qoder/skills/auto-gen-api-doc/scripts/detect_changes.py --root <repo_root> --output .ai/auto-gen-api-doc/targets.json
```

如果不在 CI 中运行且连 before 也没有，需显式指定 push 模式，脚本会降级为 `HEAD^..HEAD` 并在人工复核项中提示风险：

```bash
python3 ~/.qoder/skills/auto-gen-api-doc/scripts/detect_changes.py --root <repo_root> --diff-mode push --output .ai/auto-gen-api-doc/targets.json
```

脚本按 `before..after` 读取本次 push diff，只把 `engine = "gen-api-doc"` 的 Thrift/RPC 方法作为自动候选；HTTP Controller、重名方法和未找到方法签名直接引用的 DTO 影响进入人工复核。脚本同时输出 `wiki_parent_page`：`source=explicit`（上游显式传 `parent_page_id`）、`source=project-map`（命中统一配置工程映射）、`source=default`（统一配置默认父页面）或 `source=user-required`（解析为空，须向用户询问父页面并获确认）。

2. 如果 `gen_api_doc_methods` 为空，停止文档流程，只向上游触发器 skill 返回“本次 push 未发现可自动维护的接口文档”。

3. 为候选方法分别生成 before/after 的 `api_data` 快照：
   - 在临时 worktree 或上游触发器 skill 提供的两个源码目录中检出 `before` 与 `after`。
   - 分别运行 `gen-api-doc/scripts/fetch_sources.py <method1> <method2> ...`。
   - 将输出复制到 `.ai/auto-gen-api-doc/snapshots/before/` 与 `.ai/auto-gen-api-doc/snapshots/after/`。
   - 如果 before 中找不到某方法，标记为新增接口；如果 after 中找不到某方法，标记为删除接口并进入人工复核，不自动删除 wiki 页面。

4. 比较入参/出参结构，只处理真正影响接口契约的方法：

```bash
python3 ~/.qoder/skills/auto-gen-api-doc/scripts/compare_api_data.py --before .ai/auto-gen-api-doc/snapshots/before --after .ai/auto-gen-api-doc/snapshots/after --output .ai/auto-gen-api-doc/api-diff.json
```

判定口径：`request_params` 或 `response_params` 的字段路径、类型、必填性发生新增、删除或修改，即视为接口文档需要维护；仅方法体实现变化且入参/出参无变化时跳过发布。

5. 对需要维护的方法补齐 after 侧 `api_data`，作为 wiki 搜索与可能创建页面的输入：
   - 补齐 `api_data` 中空的 `title`、`description`、字段 `desc`。
   - 不覆盖脚本已提取出的字段结构、类型、必填性和示例。
   - route 无法推断时列入人工复核，不进入搜索或渲染。

6. 无论 `publish_to_wiki` 是 `false` 还是 `true`，都必须先搜索 wiki 已有文档候选，用于判断“候选更新”还是“新增”：

```bash
python3 ~/.qoder/skills/auto-gen-api-doc/scripts/search_wiki_docs.py --source <after-api-data-dir> --user <wiki_user> --session-uuid <runtime_session_uuid> --output .ai/auto-gen-api-doc/wiki-search.json
```

搜索接口按统一配置 `urls.wiki` + `/rest/searchv3/1.0/cqlSearch` 构造请求，核心 CQL 为 `siteSearch ~ "<api_data.title>"`。`sessionUuid` 只能来自运行时参数或 `WIKI_SEARCH_SESSION_UUID`，不要写入仓库。

7. 读取 `wiki-search.json` 决策：
   - `action = "update_candidate"`：说明搜索到候选文档。无论是否发布，都必须把候选标题、链接、pageId、摘要输出给用户；即使 `publish_to_wiki=true`，也不自动更新，必须等待上游触发器 skill 或用户决策。
   - `action = "create"`：说明没有搜索结果。判定为新增候选。

8. 不渲染只供预览的 `page_body*.xml`。当 `publish_to_wiki=true` 且存在 `action = "create"` 的接口时，为待新增接口渲染 wiki 正文：

```bash
uv run --with jinja2 python3 <gen-api-doc>/scripts/render.py --all
```

9. 渲染完成后，才新增 wiki 页面，不带 `--update`。父页面 ID 取 `wiki_parent_page.parent_page_id`（显式 `parent_page_id` > 统一配置工程映射 > 统一配置默认值）；**为空（source=user-required）时先向用户询问父页面并获明确确认，拿到之前不得执行发布**：

```bash
uv run --with requests python3 <gen-api-doc>/scripts/publish.py --parent-id <wiki_parent_page.parent_page_id> --all
```

如果同一批里同时存在 `update_candidate` 与 `create`，发布前必须把 `create` 对应的 `api_data_*.json` / `page_body_*.xml` 放到独立临时目录，避免 `publish.py --all` 把待决策接口也发布出去。

10. 返回给上游触发器 skill 的结果必须包含：是否发布 wiki、push ref、before/after、识别到的接口方法、入参/出参变化摘要、工程名、解析出的 wiki 父页面 ID/URL 及其来源（explicit / project-map / default / user-required）、wiki 搜索判定（`update_candidate` / `create`）、搜索候选列表、已新增页面、跳过项与人工复核项。若显式 `publish_to_wiki=false`，已新增页面字段写“未发布（publish_to_wiki=false）”；若搜索有候选，字段写“未发布（等待决策）”；若父页面解析为空，字段写“未发布（等待用户指定父页面）”。

## 边界

- 当前自动文档维护只覆盖 `gen-api-doc` 支持的 Java Thrift/RPC 接口。
- HTTP Controller 只识别和报告，不自动维护 Confluence 接口文档。
- 删除接口不自动删除 wiki 页面；只报告给上游触发器 skill 或负责人确认。
- `publish_to_wiki` 默认 `true`，会在搜索判定为 `create` 时渲染并新增文档；显式传入 `publish_to_wiki=false` 时不写 wiki，但仍必须执行 wiki 搜索取得 `wiki-search.json`，且不生成只供预览的 `page_body*.xml`。
- 搜索到候选文档时必须停止并抛出候选结果让上游触发器 skill 或用户决策，不自动更新；显式不发布时也必须展示该判定。
- 对无法确定是否影响接口契约的 DTO 嵌套变更，宁可进入人工复核，也不要误更新文档。

## 参考

- 变更检测与入参/出参比较规则见 [detection-rules.md](references/detection-rules.md)。
- 具体 DTO 提取、渲染、发布细节沿用 `gen-api-doc`。

## 统一配置

本 skill 从 `~/.zhaopin/team-config.yaml` 读取以下配置（读取器 `~/.zhaopin/team_config.py`，Python 内 `cfg("section.key")`，缺失即报错退出，无硬编码回退；环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径）。优先级：CLI 参数 / 原有环境变量 > 配置文件。

| 键 | 用途 |
|------|------|
| `auto_gen_api_doc.project_parent_page_ids` | 工程名 → 父页面 ID 映射（detect_changes.py `source=project-map`）；当前仅 java-a-jobhunt-hero → 526385159 |
| `auto_gen_api_doc.default_parent_page_id` | 未命中工程映射时的默认父页面（`source=default`）；当前为空 = 无兜底，须用户输入并确认（`source=user-required`） |
| `urls.wiki` | wiki 基地址（detect_changes.py / search_wiki_docs.py 的 WIKI_BASE） |
