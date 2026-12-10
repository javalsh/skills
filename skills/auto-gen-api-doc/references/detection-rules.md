# Push 变更检测与接口契约比较规则

`detect_changes.py`、`compare_api_data.py`、`search_wiki_docs.py` 都只做只读分析：前者从 push 的 before/after 识别候选接口方法，第二个比较 `api_data` 的入参/出参结构，第三个通过 Confluence `cqlSearch` 搜索可能已有的接口文档。默认只生成会影响后续判断和执行的机器可读产物；Markdown 摘要、调试报告等给人看的文件只有显式传 `--summary` 时才生成。`publish_to_wiki` 默认 `true`：搜索无结果时交给 `gen-api-doc/scripts/publish.py` 新增 wiki 页面；搜索到候选时停止并返回候选，不自动更新。显式传 `publish_to_wiki=false` 时只输出摘要不写 wiki。

## 触发输入

上游触发器 skill 可转交两类入口：

1. `merge_request_url`：GitLab MR 调试入口，先运行 `scripts/fetch_gitlab_mr.py` 通过 GitLab API 拉 MR 元信息和 diff，默认只输出影响后续判断的 `mr-context.json`；如人工调试需要 Markdown 摘要，显式传 `--summary <path>`。该脚本只从环境变量 `GITLAB_TOKEN`（或 `--token-env` 指定的环境变量名）读取 token，不接受明文 token 参数。
2. push / 本地仓库入口：在目标仓库目录运行 `detect_changes.py`，按下述优先级自获取 before/after/ref/仓库地址。

`infer_context()` 按以下优先级自获取 before/after/ref/仓库地址：

1. 显式命令行参数 `--before/--after`
2. `--push-record` JSON
3. `read_ci_env()` 读取的 CI 平台环境变量
4. 本地 git 推导（`HEAD`、当前分支、`remote.origin.url`）
5. `--base/--head` 命令行默认值

接口文档父页面显式传入时优先使用（`source=explicit`）；未传时由 `detect_changes.py` 从仓库名或本地目录名解析工程名，查统一配置 `auto_gen_api_doc.project_parent_page_ids` 工程映射（`source=project-map`）；未命中映射时用统一配置 `auto_gen_api_doc.default_parent_page_id`（`source=default`）。`publish_to_wiki` 默认 `true`，发布新增页面时使用该页面；显式为 `false` 时只返回解析结果不写 wiki。

### CI 平台环境变量自获取（`read_ci_env()`）

| 平台 | 识别条件 | before | after | ref | 仓库地址 |
|------|---------|--------|-------|-----|--------|
| GitLab CI | `GITLAB_CI` 存在 | `CI_COMMIT_BEFORE_SHA` | `CI_COMMIT_SHA` | `CI_COMMIT_REF_NAME` | `CI_PROJECT_URL` 或 `CI_REPOSITORY_URL` |
| GitHub Actions | `GITHUB_ACTIONS` 存在 | `GITHUB_EVENT_PATH` 事件文件中的 `before` | 事件文件中的 `after` 或 `GITHUB_SHA` | `GITHUB_REF_NAME` | `https://github.com/<GITHUB_REPOSITORY>` |

GitLab 首次推送新分支时 `CI_COMMIT_BEFORE_SHA` 会是全 0，仍由 `build_diff_range()` 的 `is_zero_sha` 判断降级，逻辑与非 CI 场景一致。

非 CI 环境运行时 `read_ci_env()` 返回空字典，回退到下一条优先级。

推荐落盘 push JSON 后调用：

```bash
python3 scripts/detect_changes.py \
  --root . \
  --push-record push-record.json \
  --output .ai/auto-gen-api-doc/targets.json
```

也可只传 before，after 默认取当前 `HEAD`：

```bash
python3 scripts/detect_changes.py \
  --root . \
  --before <before_sha>
```

- push 模式使用 `before..after`，只覆盖本次 push 引入的代码记录。
- 在 GitLab CI / GitHub Actions 中运行时，即使不传任何参数也会自动命中平台环境变量进入 push 模式。
- 不在 CI 中运行、且未传 before 但上游触发器 skill 显式传 `--diff-mode push` 时，脚本会降级为 `HEAD^..HEAD`，只可靠覆盖单 commit push，并把风险写入人工复核清单。
- 未传 `--before/--after/--push-record` 且未命中任何 CI 环境变量时才回退到 `base...head` 的人工分支对比模式。
- 脚本输出 `wiki_parent_page`，包含工程名、父页面 ID/URL 和来源（`explicit` / `project-map` / `default`），发布新增页面时使用该结果。
- 脚本只扫描 `.java` 文件，并排除 `.git`、`target`、`build`、`out`、`.gradle`。

## 接口候选识别

脚本会把以下情况识别为候选接口方法：

1. Service / Controller / Thrift 文件中的方法签名、注解、Javadoc 或方法体发生变更。
2. 新增 Service / Controller / Thrift 文件时，收录该文件内全部可识别 API 方法。
3. DTO / Request / Response / VO / BO 文件变更时，反查直接出现在 Service 或 Controller 方法签名中的方法。

每个候选项包含：

```json
{
  "method_name": "listOrder",
  "class_name": "RecruitOrderService",
  "source_file": "api/src/main/java/.../RecruitOrderService.java",
  "start_line": 42,
  "end_line": 58,
  "kind": "thrift",
  "engine": "gen-api-doc",
  "reason": "method_diff",
  "confidence": "high"
}
```

## 自动与人工边界

- `engine = "gen-api-doc"`：可进入 before/after `api_data` 生成与契约比较。
- `engine = "manual-review"`：只报告，不自动发布。通常包括 HTTP Controller、未知接口形态、无法直接反推出所属方法的 DTO 变更。
- 同名方法在多个 Service 中出现时，必须人工确认，避免 `gen-api-doc` 按方法名提取到错误接口。

## 入参/出参变化判定

对候选方法分别在 before 与 after 代码上生成 `api_data`，再运行：

```bash
python3 scripts/compare_api_data.py \
  --before .ai/auto-gen-api-doc/snapshots/before \
  --after .ai/auto-gen-api-doc/snapshots/after \
  --output .ai/auto-gen-api-doc/api-diff.json
```

比较口径：

- `request_params`：字段路径、类型、必填性任一变化即视为入参变化。
- `response_params`：字段路径、类型任一变化即视为出参变化；`required` 缺省视为 false。
- before 无、after 有：新增接口，需要新增文档。
- before 有、after 无：删除接口，只进入人工复核，不自动删除 wiki。
- before/after 都有但入参出参无变化：跳过文档发布，即使方法体有代码变更。

## 发布门禁、wiki 搜索与新增

只对 `api-diff.json` 中 `status = "new"` 或 `status = "changed"` 的方法进入后续处理。

`publish_to_wiki` 默认 `true`：必须先执行 wiki 搜索取得 `wiki-search.json`，搜索无结果且接口契约需要维护时渲染并新增 wiki 页面；搜索有候选时停止并返回候选。显式传 `publish_to_wiki=false` 时不要发布 wiki，也不渲染只供预览的 `page_body*.xml`，只在对话中基于必要 JSON 输出 push ref、before/after、diff 范围、context source、候选方法、入参/出参变化摘要、wiki 搜索判定、跳过项与人工复核项。默认不生成只供人工阅读的 Markdown 摘要。

无论 `publish_to_wiki` 是 `false` 还是 `true`，都先执行 wiki 搜索。搜索脚本按以下接口构造请求：

```text
https://wiki.zhaopin.com/rest/searchv3/1.0/cqlSearch?user=<wiki_user>&sessionUuid=<runtime_session_uuid>&cql=siteSearch+~+%22<query>%22&start=0&limit=10&excerpt=highlight&includeArchivedSpaces=false
```

其中 `<query>` 默认取 `api_data.title`，没有 title 时取 `method_name`。`sessionUuid` 只能来自运行时参数或环境变量 `WIKI_SEARCH_SESSION_UUID`，禁止写入仓库。

搜索结果决策规则：

- `result_count = 0` → `action = "create"`：判定为新增候选。
- `result_count > 0` → `action = "update_candidate"`：判定为候选更新。必须把候选页面标题、pageId、URL、摘要抛给上游触发器 skill 或用户做选择，不自动更新。

不渲染 after 文档预览。只有 `publish_to_wiki=true` 且存在 `action = "create"` 的接口时，才为待新增接口渲染 `page_body*.xml` 并进入发布步骤；默认 `publish_to_wiki=true`，因此零命中的待新增接口会继续进入渲染与发布步骤。

新增接口文档父页面按统一配置解析：工程名命中 `auto_gen_api_doc.project_parent_page_ids` 时用映射值，否则用 `auto_gen_api_doc.default_parent_page_id`；页面 URL 为 `{urls.wiki}/pages/viewpage.action?pageId=<解析出的ID>`。上游触发器 skill 传入 `parent_page_id` 时允许覆盖该映射。

仅当 `publish_to_wiki=true` 且 `action = "create"` 时，才发布新增页面，发布命令固定不带 `--update`：

```bash
uv run --with requests python3 <gen-api-doc>/scripts/publish.py --parent-id <显式 parent_page_id 或按工程名解析出的 parent_page_id> --all
```

如果同一批里既有 `update_candidate` 又有 `create`，必须把 `create` 的 `api_data_*.json` / `page_body_*.xml` 放入独立临时目录再运行 `publish.py --all`，避免待决策接口被误发布。`publish_to_wiki=false` 时禁止执行本命令。

## 结果返回

返回给上游触发器 skill 的摘要必须包含：

- push `ref`、`before`、`after`
- 自动候选方法与人工复核项
- 每个方法的入参/出参变化状态
- 工程名、解析出的 wiki 父页面 ID/URL、wiki 搜索判定（`update_candidate` / `create`）、搜索候选页面列表、已新增页面、跳过页面；显式 `publish_to_wiki=false` 时写“未发布（publish_to_wiki=false）”，搜索有结果时写“未发布（等待决策）”
- 未发布原因，例如显式 `publish_to_wiki=false`、搜索存在候选需要决策、route 缺失、HTTP Controller 不支持
