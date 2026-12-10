# GitLab 与 Ada 发布细节

## GitLab 项目与认证

从当前仓库 remote 确定主机、命名空间和仓库名，通过 `GET /api/v4/projects/:url_encoded_path` 获取数值项目 ID。对完整 `namespace/repository` 做一次 URL 编码；对分支查询参数单独编码。不要用 Ada `name` 代替 GitLab 路径，不按本机目录名猜远端项目。

复用该主机已有的认证配置。令牌只留在进程内的认证请求头中，禁止打印、放在命令行参数或写入工件 JSON；缺少认证、401/403、404 或 API 版本不支持时停止说明，不退回提交标题猜测。拒绝向其他主机的重定向转发凭据。

## MR 查询端点

以下端点相对于该 GitLab 主机的 `/api/v4`，`:id` 是项目 ID，`:iid` 是正整数项目内 MR 编号。

| 用途 | GET 端点 | 核对信息 |
|---|---|---|
| 分支对对应的 MR | `/projects/:id/merge_requests?scope=all&state=merged&source_branch=:source&target_branch=:target` | 精确核对来源/目标分支及 `source_project_id`、`target_project_id`；不能仅凭过滤参数认为已唯一定位 |
| 单个 MR | `/projects/:id/merge_requests/:iid` | `iid`、`state`、`target_branch`、`target_project_id`、`source_project_id`、`diff_refs`、`merge_commit_sha`、`squash_commit_sha` |
| 历史 diff 版本 | `/projects/:id/merge_requests/:iid/versions` | `id`、`created_at`、`base_commit_sha`、`head_commit_sha`、`start_commit_sha`、`state`、`real_size` |
| 指定 diff 版本 | `/projects/:id/merge_requests/:iid/versions/:version_id` | 上述 SHA、`state`、`real_size` 及 `diffs` |
| 当前 MR 文件差异 | `/projects/:id/merge_requests/:iid/diffs` | `old_path`、`new_path`、`new_file`、`deleted_file`、`renamed_file`；按分页读取；实例未提供该端点时返回 404，改用上一行的版本详情 |

对列表请求设置 `per_page=100`，按响应 `X-Next-Page` / 同主机 `Link` 读取到结束；没有分页头时按页请求直到空页，无法确认服务端支持分页时停止。限制响应来自同一主机、项目和 MR，发现分页重复或错误时不使用部分结果。

单个 MR 的 `diff_refs` 可能尚未准备好；缺少必要 SHA 时停止或稍后重新读取，不把空数据当作无改动。

## 固定历史基线

- 单个 MR 的 `diff_refs.base_sha/head_sha/start_sha` 描述当前记录的 diff；versions 的对应名称是 `base_commit_sha/head_commit_sha/start_commit_sha`。
- `base_commit_sha` 是该版本生成时来源/目标分支的共同祖先；`start_commit_sha` 是当时目标分支 HEAD，不能用它冒充共同祖先。
- 分支模式需要历史比较起点：取完整版本列表后按 `created_at`、`id` 排序，而不是假定数组最后一项就是最早版本。展示选中的版本 ID 和基线 SHA。
- 最早 MR 版本只证明“最早记录的 MR 比较基线”，不是 Git 保存的分支创建点。初次创建 MR 前同步过目标分支、分支被复用或变基时尤其要说明区别；要求精确创建点时让用户指定 SHA。
- 当前分支已合入时，重新执行 `merge-base(work, target)` 通常会得到工作分支 HEAD，不能用于恢复原始基线。

验证 API 返回值是完整十六进制提交 SHA，获取缺少的对象并检查对象类型，再执行祖先检查。对象不存在时不得猜测其他提交。显式基线或选中的历史基线必须通过：

```bash
git -C "$repo" cat-file -e "$base_sha^{commit}"
git -C "$repo" merge-base --is-ancestor "$base_sha" "$work_sha"
git -C "$repo" merge-base --is-ancestor "$base_sha" "$target_sha"
```

任一校验失败就停下；历史改写可能需要用户重新指定比较起点。

## 合入证据：兼容 squash、rebase、快进

1. 验证 MR 属于目标项目，状态是 `merged`，目标分支是待发布分支。
2. 分支模式另核对 MR 最终 `diff_refs.head_sha == work_sha`；不相等意味着当前工作分支与这次 MR 不是同一个版本，不能放行。
3. 优先使用 MR `merge_commit_sha`；不存在时使用 `squash_commit_sha`；两者都为空时仅在最终 `diff_refs.head_sha` 可验证是目标祖先时接受快进证据。字段为空是允许出现的合并方式差异，不可拼造 SHA。
4. 对上述实际落地 SHA 执行 `git merge-base --is-ancestor <落地SHA> <target_sha>`。缺少对象时先按精确远端引用/已知 SHA 获取；无法取得或不在目标历史时停止。
5. 来源分支已删除不影响 MR 模式。禁止用 `--merges` 或提交 message 中的 `!123` 定位 MR；这样既会漏掉 squash/快进，也会把 `!12` 与 `!123` 混淆。

祖先关系只证明曾合入，不保证后续没有 revert/修改。实际发布内容永远以目标分支当前版本为准。

## MR 文件清单完整性

1. 取 `diff_refs` 对应的最终 diff version，核对 `head_commit_sha`、`base_commit_sha` 一致，记录 `state` 和 `real_size`；若多条不能唯一判定最终版本，停止确认。
2. 首选读取该版本详情 `GET /projects/:id/merge_requests/:iid/versions/:version_id` 的 `diffs` 数组：一次返回全部条目、不受分页影响。对每个条目收集非空 `old_path`、`new_path`，校验是仓库相对路径后去重，保存字符串数组。移动文件必须同时保留两端；删除的旧目录即使不在本地也不能丢弃。
3. 只有版本详情不含 `diffs` 时才改用 `GET /projects/:id/merge_requests/:iid/diffs`，按分页读取到结束。该端点返回 404 表示当前实例未提供此端点，不是"无改动"，也不能当作认证失败或空清单停止，应回到上一步；两个来源都取不到条目、或无法确认实例支持分页时停止，不发布已取到的部分工件。
4. 检查版本 `state=collected`，`real_size` 为精确整数，且与全部差异条目数相符。`overflow`、`without_files`、旧版超限状态、`1000+`、缺失数量或计数不符均不视为完整。
5. `collapsed` / `too_large` 表示文本 diff 被省略；若文件条目和路径完整，不因此丢弃该文件。文件列表本身也受 GitLab diff limits 限制，不能只看请求 200 或分页结束就宣布完整。
6. API 文件列表受限时，可获取同一 MR 最终 `diff_refs.base_sha` 与 `head_sha` 的对象，在本地执行下列路径级差异，避免文本 diff 限制：

   ```bash
   git -C "$repo" diff --no-renames --name-only -z "$mr_base_sha" "$mr_head_sha" -- > "$changed_file"
   ```

   使用成功取得的完整 SHA 和成功退出的结果；不要替换成当前目标分支或猜 merge commit 的父提交。无法获取这两个对象时停止，请求完整文件清单；不发布已取到的部分工件。

普通合并提交的 first-parent diff 可作交叉核对，但不是通用 MR 定位或文件清单来源。

## Ada 工具返回结构

| 工具 | 入参 | 返回要点 |
|---|---|---|
| `docs` | 无 | 当前文档缓存及规范，先读取再操作 |
| `project_list` | 无 | `[{name, path, type}]`，通过路径匹配工程，再核对名称 |
| `project_detail` | `path` | 工程类型、环境配置、Git 地址和工件数 |
| `artifact_list` | `path`，不传关键词 | `[{type, name, url, scope}]`；本地工件清单不保证与远端目标版本同步 |
| `publish_branches` | `artifacts` URL 数组 | `[{name, branches}]`；`name` 用作发布 `branches` 的 key |
| `publish_start` | `artifacts, branches, env, feature, description`，可选 `auto_publish` | `pipeline_id`；立即创建并启动真实构建，不等于已应用。`auto_publish=true` 时构建完成由工作台自动应用，无需 `publish_apply`（qa/pre 常用），`prod` 保持 `false` |
| `publish_list` | `pipeline_id` | `stage` 及 `buildStages` / `urls`；不传 ID 只列运行中的 ID |
| `publish_apply` | `pipeline_id, apply_list`（两者必填） | 对该流水线的已构建工件应用配置，核查返回结果而非只看流水线终态 |

工件 URL 是标识，不要手动把 local 域名替换成目标环境。`publish_start.artifacts` 是 URL 字符串数组；`publish_apply.apply_list` 是 `publish_list` 返回的 `urls` **对象数组**，必须与同一 `pipeline_id` 配对。每次以当前 MCP schema 为准，不沿用旧版省略 ID 的调用。

`docs` 返回的本地缓存文档可能落后于工作台实现：实测其 MCP 工具表把 `publish_start` 的参数写成 `tag` 且没有 `auto_publish`，而运行时 schema 是 `feature` 并支持 `auto_publish`。缓存文档只用于工程概念（工件类型、生命周期、门控），参数一律按运行时 schema 组装。

工件 `type` 与目录映射来自实测工作台返回值，不是文档推断：

| `type` | `scope` | 磁盘目录形态（实测） |
|---|---|---|
| `pages` | `pages` | 字面点名目录 `pages/myOrder.bdg`，也存在无点名 `pages/index` |
| `widgets` | `widgets` | `widgets/gwdz-contact-editor` |
| `entries` | `entries` | API 工程，字面点名目录 `entries/activity.getCumulativeOrders` |
| `shared-modules` | `extensions/shared-modules` | `extensions/shared-modules/at-monitor` |
| `shared-packages` | `node_modules` | 名字即包名，来自 `zpfe-config.js.sharedPackages` 声明 |

`artifact_list` 会把 `.DS_Store` 之类噪声也作为工件返回（其他团队项目实测：bpc 返回 `pages` 类型、name 为 `.DS_Store` 的条目），但 `project_detail.artifactCount` 与它同口径（实测同为 55），因此数量比对可直接使用；比对布局时排除这类条目。其他未收录的 `type` 一律停下确认，不猜目录。

`project_detail` 还可直接用于归属核验：实测返回 `git`（与工程 `origin` 比对即可确定 GitLab 归属）、`env` 四套域名（`local/qa/pre/production`，用于在确认清单里写明实际目标域名）、`root` 前缀（工程位于 Git 子目录时用于换算相对路径）、`team/productName/moduleName`（用于同名工程区分）。

## 工件扫描跟随工作区，不等于目标分支

`artifact_list` 与 `project_detail.artifactCount` 按工程目录**当前工作区状态**实时扫描，不读远端分支。工作区切走分支后，目标分支新增的工件目录会从清单消失；切回即恢复。构建本身取远端目标分支，与工作区内容无关。

实测（其他团队前端项目 nodeapi-crm-hunter-bapi，参考案例；MR !159 新增 `entries/auth.logout/index.js`，`target_sha` 为 `origin/pre`）：`origin/pre` 下 entries 一级目录 381 个、含 `auth.logout`；工作区当时在 `feature/26Q4云产品折扣`，只有 376 个、无该目录；`artifact_list` 返回 377 条 entries = 376 目录 + 1 条 `.DS_Store` 噪声，`project_detail.artifactCount=378`（377 entries + 1 shared-module）与之同口径。**结论完全由工作区决定**。

因此"目标分支新增工件未登记"必须先排除工作区不在目标分支这一解释：先比对当前 HEAD 与 `target_sha`、并检查该工件目录在工作区是否存在。工作区不对时，对齐它（切分支/检出，属改动用户工作区的动作，需先确认工作区干净并取得用户同意）再重扫；对齐后仍缺失，才可考虑 `artifact_create`。反过来，把工件登记出来不等于要发布它——发布范围仍按改动来源（分支对/MR）的清单界定。

## 构建 ID 与后续发布

- `publish_start` 返回的 `pipeline_id` 就是交给用户后续发布的 ID；一个批次一次构建、一个独立 ID。20 个工件每批 5 个通常产生 4 个 ID，而不是一个总发布 ID。
- `publish` 阶段表示构建已完成、尚待应用。`build` 必须停在这里，不因工具名称含 publish 就误认为创建流水线已发布。
- 后续链路是 `publish_list(pipeline_id)` → 核对状态、项目/分支/环境、SHA与工件 → 用户授权 → `publish_apply(pipeline_id, apply_list=该ID的urls)`。只查到 ID 不等于已获应用授权。
- 本机记录可观察到未应用的 `publish` 状态和多个流水线 ID 共存，但保留时长、重启加载和清理行为没有明确契约。不承诺永久恢复；服务端拒绝创建下一待发布批次时，不以发布旧批次的方式绕过。
- ID 已失效、结束状态无法解释或部分应用不明时，旧 `urls` 只供核对，不能用于强制重放。先说明已知状态；重新构建或重新应用都需要用户重新授权。

## 本地运行记录与批次恢复

用 `git -C "$repo" rev-parse --absolute-git-dir` 定位 Git 元数据目录，在其 `fe-deploy/<run_id>.json` 保存本次记录；创建前检查父目录并采用唯一 run_id，不覆盖别的运行。临时工件清单也放在临时或元数据目录，不污染业务源码。只保存定位与构建证据，不保存令牌或认证头。

记录至少包含：

| 层级 | 字段 |
|---|---|
| 整次计划 | 本地 `run_id`、创建时间、项目路径/名称、输入来源及MR/基线证据、`mode`、`batch_size`、目标分支、确认时 `target_sha`、映射环境 |
| 每批计划 | `index`、原始工件对象和依据文件、工件 URL 数组、已确认 `feature/description`、本批 `auto_publish` 取值 |
| 每批结果 | 实际 `pipeline_id`、最近服务端 stage、完整原始 `urls`、实际构建 SHA/tag 及证据、执行状态、错误或应用结果、更新时间 |

- 本地状态依次为 `planned → building → ready → applying → applied`；`build` 留在 `ready`。`auto_publish=true` 的批次没有 `ready/applying`，由 `building` 直接到 `applied`，且 `applied` 必须有服务端证据（watch 返回空 `urls` 或 `publish_list` 显示已应用），不能凭工具名称推断。失败用 `failed`，超时或无法确认用 `unknown`，不把本地推测替代服务端 stage。
- 每次有副作用的调用前保存计划状态，响应后立即登记实际结果。出现写入失败时先向用户交付已取得的 ID 并停止后续批次，避免丢失恢复入口。
- 恢复时先逐个查询已记录 ID。跳过有服务端结果佐证的已应用批次；对 `ready` 批次用原版本恢复，对 `unknown` 先核对而非重发。记录中没有 ID 的 `planned/building` 批次也不能默认“没启动”，要先排查创建响应丢失。
- 本地 run_id 只是文件索引，不能传给 Ada；本地记录和过去的自动发布模式也不是新会话的应用授权。一次授权仅覆盖当时确认的范围，异常恢复、版本变化或后续按 ID 应用必须重新确认。
- 分批不是原子事务：第 1 批成功、第 2 批失败时停止剩余批次，报告部分完成并保留全部 ID，不自动回滚或重复第 1 批。

## 工件布局与部署边界

`artifact_list` 给的是当前工作台可识别工件。目录约定和脚本匹配规则以 `scripts/affected_artifacts.py` 为准；同名工件、多种目录布局、新增未识别工件或整目录删除都必须核查目标版本，不能猜 URL。

Shared Package 的版本变更通常来自 `package.json`、锁文件以及 `zpfe-config.js.sharedPackages`，而不是被 Git 跟踪的 `node_modules` 文件。定位具体包工件并说明依据；依赖或构建变更不等于可以全量发。删除工件的线上下架不属于普通构建发布，不自动执行。

## 工件依赖语义（决定要不要重建引用方）

Ada 有两类性质不同的"被引用代码"，默认动作相反，不能都按"追宿主"处理：

- **Shared Module 工件**（`extensions/shared-modules/<name>`，`type=shared-modules`）：官方定位为"可独立开发部署上线、实时更新、无需上线宿主页面/接口"。宿主构建产物清单里以 `extensions: ["Shared Module扩展 URN"]` 形式记录引用，运行时按 URN 动态加载。因此**改模块实现默认只发该模块工件**，引用方不重建。
- **编译期源码目录**（`common/`、`shared/`、`extensions/` 下除 `shared-modules` 外的子目录）：改动会被打进引用方的构建产物，引用方要重建才有新代码。这一类不属于任何工件，脚本无法直接给出工件答案。

只有引用关系本身变化（新增/删除这条 import、新建模块工件）才需要重建引用方；而这种变化一定让引用方文件自己出现在改动清单里，已由直接映射覆盖，不需要靠引用反查推断第二跳。

实测数据（bapi，HEAD 378 个工件）：`extensions/shared-modules/*` 的引用写法只有一种（`'extensions/shared-modules/at-monitor'`，无裸别名），路径串匹配可靠；`at-monitor` 的唯一引用者是 `common/http/index.js`，而 `common/http` 被 376 个文件引用、覆盖 377 个 `entries` 工件目录——**若把这跳自动闭合，结论就是全量发布**，与官方语义相反。所以脚本对该情况返回 `0`：模块进 `matched`，`common/http` 记入 `compile_time_paths` 供兼容性核查。

已知噪声：注释掉的 import 也会被路径串匹配命中（实测 2 个文件含 `// import ... from 'common/http'`），因此引用清单只作核查依据，不作为发布授权来源。

## 流水线状态

- `deployment`：检查每个工程的 `createTag/prepareBuild/build/buildResult`，存在失败就汇报，不按运行时长推断成功。
- `publish`：工件构建完成、等待应用；先用流水线构建 SHA 或其明确关联的远端 tag 验证实际提交等于已确认的 `target_sha`，缺失或不一致时阻断应用。再核对 `urls` 的工件身份、版本及范围，取得应用确认。不要把 URL 字面不同的版本后缀误判为另一工件，也不要忽略新增工件。
- `finish`：仅代表结束，结合实际构建和应用结果判断成功/失败。
- 工具超时不等于操作没发生。保留并查询已有 `pipeline_id`；若创建调用未返回 ID，先查运行中流水线并核对参数，不直接再次创建。
- `publish_watch` 是每批的首选等待方式：单次调用直到终态（上限 20 分钟），直接返回 `publish` 阶段的 `urls`；`auto_publish` 流水线由它等到自动发布完成，返回 `urls` 为空即表示已全部上线。仅在超时、返回 `stage=not-found` 或连接中断时降级为 `publish_list(pipeline_id)` 分次查询；轮询不紧密循环，长期无进展时报告状态并暂停主动查询，保留后续恢复入口。

## 官方接口依据

- [GitLab Merge requests API](https://docs.gitlab.com/api/merge_requests/)：MR 状态、差异、diff versions、分页与差异上限。
- Ada 工具契约以当前 MCP schema 和 `docs` 返回的本地文档为准，不将某次部署记录当作通用保证。
