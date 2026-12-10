---
name: fe-deploy
description: 从分支对或已合并 MR 的改动识别 Ada 前端工件（含 API 工程 entries 工件），共享模块工件默认只发自身、引用方仅作兼容性核查，支持只列工件、只构建不发布、构建后直接发布三种执行模式，未指定模式时按目标环境取默认（pre 系构建后自动发布，master 系只构建不发布），用户显式指定可覆盖；支持 batch-size 限制每批工件数及凭 pipeline_id 后续发布。默认从当前仓库和 zpfe-config.js 自动识别项目。目标分支白名单与环境映射执行前读统一配置 fe_deploy.branch_env_map（当前为 pre、pre-vue3、master、master-vue3，分别映射 pre 或 prod）。用户要求列出涉及工件、构建或发布前端分支/MR、分批部署、获取构建ID或按已有ID发布时使用。
---

# 前端部署到 Ada 工作台

先选择改动来源，再选择执行模式和批大小，两者互不混用。所有有副作用的调用必须落在用户已确认的本次批次计划内；不要自动合并、推送、切分支、导入工程或发布工作分支。

## 输入参数与硬约束

| 参数 | 取值 | 必填 | 说明 |
|---|---|---|---|
| 输入来源 | 输入A 分支对 / 输入B 已合并 MR / 已有构建，三选一 | 必填 | 三种来源互斥，不混用；决定后续走哪条分析路径 |
| 工作分支 | 合法 Git 分支名 | 仅输入A | 先用 `check-ref-format` 校验，再取远端引用；分支已删除时改走输入B |
| 目标分支 | 统一配置 `fe_deploy.branch_env_map` 的键（白名单） | 输入A 必填；输入B 由 MR 元数据提供 | 精确匹配，映射 `env` 见下表；校验失败即停止 |
| MR 编号 | `!<iid>` 正整数 | 仅输入B | 项目内 `iid`，不是 GitLab 全局 `id`；需 `state=merged` |
| 构建 ID | `pipeline_id`，可给多个或给本 skill 的运行记录 | 仅已有构建 | 只恢复发布已有构建，不重新识别改动、不调用 `publish_start` |
| 仓库路径 | 本地 Git 仓库目录 | 可选 | 默认当前项目仓库；上下文不唯一时只询问该项 |
| 历史基线 SHA | 完整 commit SHA | 可选，仅输入A | 未提供时取该 MR 最早 diff 版本的 `base_commit_sha` |
| 执行模式 | `--mode list` / `build` / `deploy` | 可选 | 未指定时按环境取默认，见“执行模式与批大小” |
| 批大小 | `--batch-size N`，N 为正整数 | 可选 | 每批最多 N 个唯一工件；省略表示全部工件一批 |

- 对三种来源统一执行上面的目标分支白名单；不接受前缀匹配、其他分支或环境覆盖参数。
- 不把 MR `iid` 当作 `pipeline_id`，也不把 GitLab 全局 `id` 当作项目内 `iid`。
- 默认使用当前项目仓库，不要求用户重复填写可读取的项目名。

**执行前先读统一配置 `fe_deploy.branch_env_map` 校验目标分支并取环境映射**：

```bash
python3 "$HOME/.zhaopin/team_config.py" get fe_deploy.branch_env_map --json
```

目标分支必须精确命中该 JSON 对象的键，`env` 取对应值；不在键集合中即停止。当前配置值：

| 目标分支（精确匹配） | Ada `env` |
|---|---|
| `pre` / `pre-vue3` | `pre` |
| `master` / `master-vue3` | `prod` |

`master` 是分支名，不是环境参数；生产环境在工程配置中称为 `production`，发布 API 使用 `prod`。

### 内部脚本参数

| 脚本 | 参数 | 必填 | 说明 |
|---|---|---|---|
| `affected_artifacts.py` | `--repo` | 是 | 仓库目录；工程在子目录时先转成工程相对路径 |
| | `--artifacts` | 是 | `artifact_list` 返回的完整工件 JSON 数组文件 |
| | `--files` / `--files-json` | 二选一 | 前者为换行分隔路径（配合 `--null`），后者为 MR `old_path`/`new_path` 合并后的 JSON 数组 |
| | `--null` | 否 | 声明输入为 `git diff --name-only -z` 的 NUL 分隔输出；不可与 `--files-json` 合用 |
| `shared_module_impact.py` | `--repo` / `--artifacts` | 是 | 同上；`--artifacts` 必须是完整工件数组 |
| | `--rev` | 是 | 扫描引用用的 revision，传已确认的 `target_sha`；默认 `HEAD` 只在工作区等于目标分支时使用 |
| | `--files` / `--files-json` / `--null` | 是 | 与 `affected_artifacts.py` 同一份改动清单，两个脚本必须用同一输入 |
| `plan_batches.py` | `--artifacts` | 是 | 已完成核查的最终工件数组 |
| | `--mode` | 否 | 默认 `list`；只写入计划，不调用 Ada |
| | `--batch-size` | 否 | 正整数；省略表示全部工件一批 |

`affected_artifacts.py` 与 `plan_batches.py` 的退出码：`0` 完成分类或生成计划；`2` 输入错误；`3` 必须人工处理（禁止按部分匹配结果继续）。`shared_module_impact.py` 用同一套退出码，其 `3` 表示模块或引用方无法唯一归属到单一工件、或依赖链超过深度上限。

## 执行模式与批大小

| 用户选择 / `--mode` | 行为 | 允许的流水线调用 |
|---|---|---|
| 1 / `list`：只列工件 | 输出工件、依据、未解决项和分组预览，不构建、不发布 | 不调用 `publish_start` / `publish_apply` |
| 2 / `build`：只构建 | 各批构建到 `stage=publish`，返回每批 `pipeline_id` 与待发布记录 | 允许 `publish_start` / `publish_watch` / `publish_list`，禁止 `publish_apply`，且 `auto_publish` 必须为 `false` |
| 3 / `deploy`：构建完直接发布 | 确认本次完整计划后，每批构建、核验、发布成功再处理下一批；`pre` 用 `auto_publish` 由工作台构建后自动应用，`prod` 逐批核验后 `publish_apply` | 允许本次授权范围内的构建、查询和应用 |

- 按明确意图解析：“只列/分析”对应 `list`，“只构建/不发布”对应 `build`，“构建完直接发布/构建并发布”对应 `deploy`。用户显式指定的模式优先，可覆盖环境默认。
- 未指定模式时按目标环境取默认：`pre` / `pre-vue3` → `deploy`（构建后自动发布）；`master` / `master-vue3` → `build`（只构建不发布）。默认只决定模式，不替代首次计划确认，`deploy` 的授权要求不变。
- “部署”一类不含模式的表述按环境默认解析，但必须在首次确认中写明所选模式；目标环境无法从白名单唯一确定时停下确认，不擅自应用。
- `--batch-size N` 表示每批最多选择 N 个唯一工件，必须为正整数；省略表示全部工件一批。先按原始 URL 去重，再按已确认清单顺序分组，不能按文件数或构建产物记录条数计数。
- 20 个工件、`--batch-size 5` 形成 4 批；21 个形成 `5+5+5+5+1`。空清单生成 0 批，不创建空流水线。
- 默认串行：`build` 等本批构建完成并登记待发布记录后开始下一批；`deploy` 等本批应用成功后开始下一批。任一失败、状态不明、SHA/范围变化都停止后续批次，不自动回滚已成功批次。
- `deploy` 的自动应用方式按环境分流：`env=pre` 传 `publish_start(auto_publish=true)`，构建完成后由工作台直接应用，本批不再调 `publish_apply`，同时**放弃应用前的核验窗口**；`env=prod` 一律 `auto_publish=false`，逐批核验后再 `publish_apply`。用户在首次确认中要求"发布前先看构建产物"时，`pre` 也改回 `false`。
- `deploy` 的首次确认必须明确包含“本次列出的所有批次构建成功且核验通过后直接发布”，`pre` 批次须写明采用 `auto_publish` 而非应用前核验；这次授权覆盖这些批次各自的 `publish_start` 和 `publish_apply`，不逐批重复询问。只有构建授权、范围变化、异常恢复或之后按 ID 发布时，须重新取得相应应用授权。

示例：`工作分支 feature/x，目标 pre，--mode list --batch-size 5`；`MR !123，--mode build --batch-size 5`；`MR !123，--mode deploy --batch-size 5`；`发布 pipeline_id=<构建后返回的ID>`。

## 项目自动定位

1. 调 Ada MCP `docs` 读取当前工具规范，再调 `project_list`。从用户指定路径或当前目录确定 Git 仓库及 Ada 工程根目录；若工程在子目录，记录其相对 Git 根目录的前缀。
2. `docs` 缓存文档只用于工程概念（工件类型、生命周期、门控）；调用参数一律以工具的运行时输入 schema 为准。两者冲突时（例如参数名或是否有自动发布开关）按 schema 执行，并在计划中说明依据，不按缓存文档拼参数。
3. 静态读取工程根目录 `zpfe-config.js` 的顶层 `name`，不要通过 `require` 执行工程配置。配置动态生成、缺失或无法唯一解析时，结合 `project_detail` 核实，不猜项目名。
4. 按规范化后的真实路径匹配 `project_list.path`，再核对配置 `name`。同名工程可能有 desktop/vue3 两个目录，不得只按名称取第一个；路径或名称冲突时停下。工程未托管时说明需要先导入，不擅自导入或 clone。
5. 从仓库 `origin` 解析 GitLab 主机与 `namespace/repository`，去掉 `.git` 并正确处理 HTTPS/SSH 地址。GitLab 项目路径与 Ada 工程 `name` 不是同一个标识。先与 `project_detail` 返回的 Git 地址比对，一致即确定归属、不再询问；不一致、多个 remote 或 fork 归属不清时才停下确认。
6. 用已配置的 GitLab 认证执行只读 API 请求；不输出凭据、不把令牌写进命令行或临时文件、不向非该 GitLab 主机转发认证。准确端点与分页规则见 [GitLab 与发布细节](references/ada-publish-flow.md)。

## 输入A：固定历史基线到目标分支

1. 先校验目标分支白名单及两个 Git 分支名称，再获取精确的远端引用，不依赖过期的本地分支：

   ```bash
   git -C "$repo" check-ref-format --branch "$work"
   git -C "$repo" check-ref-format --branch "$target"
   git -C "$repo" fetch origin "+refs/heads/$target:refs/remotes/origin/$target" "+refs/heads/$work:refs/remotes/origin/$work"
   target_sha=$(git -C "$repo" rev-parse --verify "refs/remotes/origin/$target^{commit}")
   work_sha=$(git -C "$repo" rev-parse --verify "refs/remotes/origin/$work^{commit}")
   ```

   每一步非零退出立即停下，不继续使用旧 ref。工作分支已删除时改请用户提供 MR 编号，走输入B。

2. 通过 GitLab API 列出当前项目的 MR，精确筛选 `source_branch=工作分支`、`target_branch=目标分支`、`state=merged`，取完分页，并逐条核对来源/目标项目及 MR 最终 `diff_refs.head_sha` 与 `work_sha`。只接受唯一对应的已合并 MR；分支复用、多条候选、fork 或工作分支在合并后新增提交时停下确认，不能拿旧 MR 放行新提交。
3. 固定 `base_sha`，并记录来源：
   - 优先用用户明确给出的历史基线 SHA，验证该对象存在且是 `work_sha`、`target_sha` 的祖先。
   - 否则读取唯一 MR 的完整 diff versions，按 `created_at`、`id` 排序，取最早版本的 `base_commit_sha` 作为该 MR 可追溯的历史比较基线，验证祖先关系，在发布清单中明确说明其来源。
   - MR 最早记录不保证等于“创建工作分支的那个提交”；若用户要求精确创建点、版本不完整、发生过改写使祖先校验不成立或仍有歧义，请用户提供基线 SHA，不自行推断。
   - 没有对应 MR 时，只有用户提供了可靠基线且 `work_sha` 是 `target_sha` 的祖先，才允许按直接合并路径继续；否则停止。
4. 检查改动已落入目标分支：普通合并可验证 `work_sha` 的祖先关系；squash/rebase 不能仅用来源 SHA 判定未合并，应核对同一个 MR 的 `state=merged`、最终来源 SHA，并验证 API 返回的合并/压缩提交在 `target_sha` 历史内。具体证据规则见参考文件。发现 revert 或后续覆盖时说明目标分支实际状态，不把“曾合入”说成“代码仍原样存在”。
5. 用固定 SHA 计算 **基线到目标分支** 的差异：

   ```bash
   git -C "$repo" diff --no-renames --name-only -z "$base_sha" "$target_sha" -- > "$changed_file"
   ```

   先确认输出文件的父目录存在，使用临时路径；退出成功后才消费结果。`--no-renames` 保留跨工件移动的旧、新路径，`-z` 保留中文、空格及换行文件名。

**不要在合并后重新用 `merge-base(work, target)` 充当历史基线，也不要改成 `base..work`。此模式包含基线之后目标分支的其他净改动，清单中必须说明；只想发布单个 MR 涉及的工件时使用输入B。**

## 输入B：已合并 MR

1. 从当前 GitLab 项目读取 `GET /projects/:id/merge_requests/:iid`。验证 `iid`、`target_project_id`、`state=merged`，从响应的 `target_branch` 取发布分支并校验白名单；不搜索提交标题、不从包含提交的分支反猜目标分支。
2. 获取远端目标分支并固定 `target_sha`；使用参考文件的规则验证 MR 合并结果仍在目标历史中。来源分支已删除、squash 或快进合并不应依赖 `git log --merges`。
3. 获取 MR 最终版本的完整变更文件列表，保存去重后的 `old_path`、`new_path` 字符串数组为 JSON。保留新增、删除、重命名、二进制文件；不要按是否存在文本 `diff` 过滤。完整性校验及 API 限流/截断时的本地 diff 替代规则见参考文件。
4. 仅用这份 MR 文件清单映射工件，**不要 diff 基线到当前目标分支来替代 MR 范围**。发布的仍是目标分支当前版本，因此同一工件上后续合入的代码也会被构建；不承诺只发布 MR 当时的快照。

## 工件映射与人工处理

1. 调 `artifact_list(path=工程根目录)`，不传关键词，保存完整工件数组。先比对 `project_detail` 的工件数量与 `artifact_list` 条数，两者同口径，不一致说明扫描异常，按下条停下处理。**`artifact_list` 与 `project_detail` 扫描的是工作区当前目录状态，不是目标分支**：工作区不在 `target_sha` 上时，目标分支新增的工件目录本来就不在结果里，这属于扫描跟随工作区，不等于工件缺失。因此判定“新增工件未登记”之前，必须先确认工作区是否等于目标分支（比对当前 HEAD 与 `target_sha`、以及该工件目录在工作区的存在性）；不等时先与用户确认把工作区对齐到目标分支再重扫，只有对齐后仍缺失才考虑创建工件。核对 `target_sha` 中的布局用 `git ls-tree` / `git show` 只读检查，不擅自 checkout。工件确实缺失时，只有在用户明确授权后才调 `artifact_create`；不编造 URL，也不把目标分支已整目录删除的工件提交给构建。
2. 若 Ada 工程位于 Git 子目录，将变更路径转换为工程相对路径；工程外的改动单独列出审查，不静默丢弃。从 skill 安装目录定位脚本的绝对路径，不把业务仓库的 `scripts/` 当作本 skill：

   ```bash
   python3 "$skill_dir/scripts/affected_artifacts.py" --repo "$project_path" --artifacts "$artifacts_json" --files "$changed_file" --null
   ```

   MR 的 JSON 路径数组改用 `--files-json "$changed_json"`，不带 `--files` / `--null`。
3. 工件类型按 `artifact_list` 的 `type` 映射目录：`pages`、`widgets`、`entries`（API 工程）、`shared-modules`、`shared-packages`。点名与斜杠两种目录布局都可能出现，以工程实际布局为准。消费脚本 JSON 的 `matched`、`ignored`、`unmatched`、`ambiguous`，并检查 `summary.unsupported_types`：出现未收录的 `type` 时停下向用户确认该类型的工件目录，不按文档或名称猜测映射。退出码 `0` 表示完成自动分类；`2` 表示输入错误；`3` 表示必须人工处理，禁止直接发布已有的部分匹配结果。忽略范围如下，精确清单以 `scripts/affected_artifacts.py` 的忽略常量为准，两处必须同一次修改保持一致：
   - 仓库根目录下的工具、编辑器与 AI 配置目录：`.cursor/`、`.vscode/`、`.qoder/`、`.ai-tracker/`、`.idea/`、`.github/`、`.gitlab/`；连同 `openspec/` 变更流程文档。该目录规则只匹配仓库根，嵌套在 `pages/`、`common/` 等业务目录下的同名目录不忽略。
   - 任意层级的 agent 指令文档（`AGENTS.md`、`CLAUDE.md`、`GEMINI.md`、`.cursorrules`、`.windsurfrules`）与 TypeScript 声明文件 `*.d.ts`：编译期擦除，无运行时影响。
   - 常规文档文件名（README、CHANGELOG、LICENSE 等）与 `docs/` 目录下的纯文本后缀。
   - 构建与 CI 配置必须保留人工核查，不得忽略：`.gitlab-ci.yml`、`.eslintrc.js`、`.stylelintrc.js`、`.eslintignore`、`.stylelintignore`、`.gitignore`、`.browserslistrc`、`babel.config.js`、`tsconfig.json`、`env/*.json`、`hosts-config.json`。
4. 逐项消除未匹配与歧义：
   - 对 `package.json`、锁文件、`zpfe-config.js` 比较实际 diff，结合目标版本的 `sharedPackages` 配置确定具体包工件；普通打包依赖、构建配置或 `shared/` 源码可能需要重新构建直接使用它们的工件，给出证据和候选让用户确认，不能判为无影响或擅自全量发布。
   - 多重归属或点名/斜杠布局冲突时，先调 `artifact_detail(path, name)` 取该工件的 `scope` 与 `urnInfo` 复核：工件与 URN 一一对应，URN 解析出的模块名和资源名比从目录反推更可靠；仍不唯一才请用户判断。
   - `shared/`、`extensions/` 下除 `shared-modules` 以外的子目录（实测有 `services`、`utils`、`bootstrap`、`policy`、`render`）以及 `common/` 都是源码目录，不是工件；这些路径的改动只能通过引用链证据判断影响，不能按目录名当作工件提交。
   - 未知代码、缺失工件或多重归属必须查清；纯文档被程序导入等特殊情况要覆核 `ignored`，不因文件后缀跳过运行时代码。
   - 用户明确排除某项时记录文件、原因与确认；解析错误或仍有未知项时不允许继续。
5. 改动落在 `extensions/shared-modules/<name>/` 时，用同一份改动清单跑引用反查，找出直接引用该模块的文件及其所属工件：

   ```bash
   python3 "$skill_dir/scripts/shared_module_impact.py" --repo "$project_path" --artifacts "$artifacts_json" --rev "$target_sha" --files "$changed_file" --null
   ```

   Shared Module 是可独立开发、独立部署上线的工件：宿主构建时把这条引用编译成运行时 URN 动态加载，**实时更新，无需同时上线宿主页面/接口**（Ada 官方工件文档）。所以这个工件的默认动作是**只发模块自身**；`runtime_referrers`（宿主工件）和 `compile_time_paths`（`common/` 等非工件源码里的引用点）只用于兼容性核查，不自动进入发布清单，也不需要为它们继续追下一跳。
   真正需要重建引用方的只有一种情况：**引用关系本身发生变化**（新增或删除这条 import、新建模块工件）。这类变化必然让引用方文件自己出现在改动清单里，由上面的直接映射覆盖，不靠本脚本推断。`--rev` 传已确认的 `target_sha`，扫描该 revision，不受工作区是否等于目标分支影响。脚本返回 `3` 只发生在模块或引用方无法唯一归属到单一工件、或依赖链超过深度上限时；任何情况下都不得据此判定“无宿主影响”，也不得据此扩大为全量发布。
6. 只发布直接改动对应、或人工核实且用户确认的工件，不因共享模块变动自动扩大发布所有宿主。工件数组为空且所有文件均已解释时报告“无待发布 Ada 工件”，结束流程。

## 批次计划：两种输入共用

1. 将已完成核查的最终工件对象数组保存为 `selected_artifacts.json`。不要把含 `unmatched/ambiguous` 的部分结果当作最终清单；`list` 可以展示未解决项，但要标为“不完整，禁止执行”。
2. 调离线规划器分组；省略批大小时去掉 `--batch-size`，不传 `0`：

   ```bash
   python3 "$skill_dir/scripts/plan_batches.py" --artifacts "$selected_artifacts_json" --mode "$mode" --batch-size "$batch_size"
   ```

   脚本只输出计划，不调用 Ada。`mode`、`batch-size` 是本 skill 参数，不是 `publish_start` 的参数。
3. 输出仓库路径、Ada 名称、输入范围、MR/基线证据、目标分支及 `target_sha`、环境、工件与依据、总数、各批工件和未解决项；有共享模块改动时附上引用反查得到的宿主候选、引用链 `via` 与 `depth`。分支对突出“包含目标分支同期改动”，MR 突出“构建目标分支当前版本”。`list` 到此结束，不要求构建或应用授权，不产生流水线 ID。
4. `build/deploy` 另准备每批 `feature` 和 `description`，整个计划保持同一目标 SHA。多批 feature 用本次唯一英文前缀加 `-b1/-b2` 等区分；预留后缀长度，确保整体为小写短横线英文且不超过 20 字符，description 不超过 20 字。把实际值展示在首次确认中，不在执行中偷偷更改。
5. 确认整个计划及执行模式；`build` 只授权构建，`deploy` 明确授权本次全部已列批次核验后自动应用，并写明各环境采用 `auto_publish` 还是应用前核验后 `publish_apply`。生产发布仍需满足 Ada 的上线审批要求。

## 逐批构建与可选自动发布

1. 只处理下一待执行批次。调 `publish_branches(artifacts=本批URL数组)`，核对所有返回项目及分支；`branches` key 使用返回的 `name`，未知项目、缺少分支或范围不符都停止。每批使用独立流水线，不能把所有工件传入一次调用后假装分批。
2. 每次构建前重新 fetch 并验证目标分支仍等于整次计划的 `target_sha`。若变化，停止剩余批次并重新分析/确认；保留已构建、已发布的结果，不把新旧 SHA 混在同一个计划里，不自动重发已完成批次。
3. 在本地 Git 元数据目录保存唯一的运行记录，具体字段见参考文件；先登记本批 `planned` 再调用 `publish_start`，只传本批原始 URL：

   ```json
   {
     "artifacts": ["<本批已确认工件的原始URL>"],
     "branches": {"<publish_branches返回的项目名>": {"branch": "<目标分支>"}},
     "env": "<上表映射值>",
     "feature": "<本批已确认feature>",
     "description": "<本批已确认description>",
     "auto_publish": "<deploy 且 env=pre 为 true，其余为 false>"
   }
   ```

4. 立即保存并报告返回的 `pipeline_id` 与批次号，不用本地 run_id 冒充它。每批优先用 `publish_watch(pipeline_id)` 单次等待到终态（上限 20 分钟）：它直接返回 `publish` 阶段的 `urls`，`auto_publish` 流水线还会等到自动发布完成、返回 `urls` 为空即表示已全部上线、无需再调 `publish_apply`。仅在 watch 超时、返回 `not-found` 或连接中断时，降级为 `publish_list(pipeline_id)` 分次查询；不紧密循环或盲目重建。`stage=deployment` 用 `buildStages` 看各工程构建进度与失败信息；`finish` 不等于成功；`not-found` 可能是已上线被清理、被取消或工作台重启未恢复，须查证后再定状态。
5. `auto_publish=false` 的批次仅在 `stage=publish` 后取得该流水线的 `urls` 对象数组，核对其工件范围完整且恰为本批。用流水线实际构建 SHA 或明确关联的远端 tag 验证与计划 SHA 相同，不能用当前分支 HEAD 代替。`auto_publish=true` 的批次无此窗口，改为用 tag/SHA 证据核验已应用范围，异常时按“已发布但待核实”处理并停止后续批次，不尝试回滚。证据不足或不一致时标为“已构建但待核实”，停止后续批次。
6. 保存已核验的原始 `urls`、SHA/tag证据与 `ready` 状态，按执行模式分流：
   - `build`：不调用 `publish_apply`，留下“待发布”状态及 ID，再构建下一批；不要为了让下一批启动而应用上一批。若服务不允许积存待发布流水线，停止并说明，不擅自改模式。
   - `deploy`（`auto_publish=false`）：在首次授权仍有效的情况下直接调用 `publish_apply`，必须同时传**本批** `pipeline_id` 和**本批** `urls`，不能混用其他批次的 ID 或产物。参数对应关系如下：

     ```javascript
     publish_apply({ pipeline_id: batch.pipeline_id, apply_list: batch.urls })
     ```

     `apply_list` 透传工具返回的对象数组，保留全部字段，不改成 URL 字符串数组。应用前登记 `applying`，成功后记录 `applied` 与结果，再进入下一批；无需正常路径逐批重复询问。
   - `deploy`（`auto_publish=true`）：不调用 `publish_apply`，以 watch 返回的空 `urls` 或 `publish_list` 状态确认已上线，登记 `applied` 并附证据；状态无法确认时按“已构建但发布状态不明”报告并停止后续批次，不重复触发构建。
7. 最终输出逐批表：批次、工件数、`pipeline_id`、构建状态、发布状态；附本地运行记录路径。`build` 交付所有待发布 ID 和“发布 pipeline_id=…”用法，`deploy` 明确已发布/失败/未执行的批次。任一部分失败不得宣称整体完成，不自动回滚或重复已成功批次。

## 按 ID 发布已有构建

1. 用户可给一个或多个 `pipeline_id`，或先前返回的本地运行记录。读取原记录并查询每个 ID 的当前状态；这是恢复已有构建，不再调用 `publish_start`，不根据当前目标分支重新构建。本地记录缺失或 ID 查不到时，调不带参数的 `publish_list` 取工作台当前运行中的流水线列表作为第二条定位路径；列表只提供候选 ID，不能替代项目、分支、环境和 SHA 的核验。
2. 验证流水线属于指定项目、原目标分支及映射环境，构建 SHA 和工件范围与原记录一致；记录不是授权凭证。只给 ID 且没有记录时，必须从流水线/tag等证据补齐上下文后让用户确认，无法核实就停止。
3. 只接受仍处于 `publish` 的待发布批次，使用本次查询返回的原始 `urls`，不凭旧缓存直接重放。已应用的批次跳过；`deployment` 继续观察；失败、`finish` 状态含义不明、ID 查不到或部分应用不明时停止查证，不自动重建或重试。
4. 目标分支现在可能已前进；发布的是此 ID 对应的**已构建版本**，不是最新 HEAD。展示原 SHA/tag、构建时间、工件和环境，再取得这一次应用授权；若用户要最新代码，重新选择构建流程。
5. 多个 ID 按原批次顺序逐批应用；每个 ID 只能配它自己的 `urls`。已构建批次不能通过新的 `batch-size` 重新切片或拼接，不支持时不要以部分 `apply_list` 猜测应用语义。范围和 SHA 校验通过后调用 `publish_apply(pipeline_id, apply_list)` 并更新记录。
6. 不保证流水线 ID 永久有效或跨工作台重启可恢复；每次以实时查询为准。保存记录辅助定位，不把它当作服务端状态丢失后的强行发布入口。

## 验证

运行 `python3 -B -m unittest discover -s "$skill_dir/scripts" -p 'test_*.py'` 检查离线回归；`shared_module_impact.py` 的回归在一次性 Git 仓库中构造真实引用与 revision，但仍不覆盖工作台侧行为。这些都不等于真实部署验证。API 认证、企业 GitLab 版本差异及实际流水线应在获授权的发布任务中验证。

## 参考

- [GitLab 与 Ada 发布细节](references/ada-publish-flow.md)：API 端点、历史基线、MR 差异完整性和流水线响应。

## 统一配置

配置来源 `~/.zhaopin/team-config.yaml`（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖路径）：

| 键 | 用途 |
|----|------|
| `fe_deploy.branch_env_map` | 目标分支白名单 → Ada `env` 映射（JSON 对象，如 `{"pre":"pre","pre-vue3":"pre","master":"prod","master-vue3":"prod"}`） |
