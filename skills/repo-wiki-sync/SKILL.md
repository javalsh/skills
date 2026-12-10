---
name: repo-wiki-sync
description: GitLab CI/CD 合并后自动同步 Repo Wiki 到文档分支。依赖 Qoder CLI 的 qoder wiki 命令生成 wiki。当代码合并到 master、main 或 master-vue3 分支时，将触发分支最新代码合并到对应的文档分支（master-doc / master-vue3-doc），再通过 qoder wiki 基于最新代码生成或更新 repo wiki，并提交推送。由 Qoder Wake 自动化触发，也可手动触发（用户提供项目名或仓库路径与目标分支名），触发词包括"wiki 同步"、"更新 wiki"、"repo wiki"、"文档同步"、"wiki sync"、"合并后更新文档"、"给 X 项目生成 wiki"。
---

# Repo Wiki Sync

GitLab CI/CD 合并触发后，自动将 repo wiki 同步到对应的文档分支。

## 前置条件

- `git` 已安装且已认证（可 push 到远程仓库）
- Qoder CLI 已安装且已登录。脚本自动探测 CLI 入口（依次尝试 `qoder` → `qodercli` → `~/.qoder/entry/qoder` → `~/.qoder/bin/qodercli/qodercli-*` 最新版本），全部缺失时提示用户参考 https://qoder.com 安装。认证失败不做前置联网检查（可能长时间挂起），统一在运行时从 `qoder wiki` 输出检测，失败即提示运行 `qoder login`
- Wake 自动触发：ticket 包含 `branch`（合并目标分支）、`commit`、`repository` 字段，仓库按 `repository` 字段 clone
- 手动触发（对话）：项目已 clone 在**专用 wiki 目录**（如 `~/docs/<项目名>`），该目录只用于 repo wiki 生成、禁止开发改动，保证工作区永远干净；目录不存在时先 clone，仓库 URL 不确定则询问用户。具体工作目录以会话给定为准（受管会话可能限定目录，如 `Desktop/docs`）

**clone 目录命名规则**：

| 源分支 | clone 目录名 | 示例 |
|---|---|---|
| `master` / `main` | `<项目名>` | `java-a-jobhunt-hero` |
| `master-vue3` | `<项目名>-vue3` | `<项目名>-vue3`（Vue3 前端工程） |

同一项目 Vue2 / Vue3 并存时，`-vue3` 后缀避免目录与文档分支混淆；无论目录名如何，**git 分支白名单与映射不变**（见下）。

**脚本执行限制（受管环境）**：Qoder Wake 的 IM/Work 会话可能因权限 guard 拒绝执行或读取 extension 路径下的 skill 脚本（如 `denied_stale_runtime_extension_path`），也会拒绝直接修改 skill 运行时镜像与直接执行 `qoderwake` 管理命令。遇到此类拒绝不要反复重试：优先从会话可访问的 skill 副本执行脚本；都不可用时，按 Step 1–3 的命令清单手动执行等价 git / `qoder wiki` / commit-push 操作。Skill 内容更新请走 `"${QODERWAKE_CLI_PATH:-qoderwake}" skill manage`（patch / write_file / edit），不要改 runtime mirror。

## 分支映射规则

分支白名单与映射来自统一配置 `repo_wiki_sync.branch_map`（执行前读取：`python3 ~/.zhaopin/team_config.py get repo_wiki_sync.branch_map --json`）。当前配置值：

| 合并目标分支 | 文档分支 | 说明 |
|---|---|---|
| `master`、`main` | `master-doc` | 后端代码对应文档、Vue2 代码对应文档 |
| `master-vue3` | `master-vue3-doc` | Vue3 代码对应文档 |

**硬性约束**：仅 `branch_map` 值集合中的文档分支可追踪 repo-wiki。任何其他分支不允许生成或提交 wiki 文件。遇到不在映射表中的分支时，立即终止并报错。

## 完整工作流

### Step 1：定位仓库并初始化分支

确认操作仓库 `$REPO_PATH` 与源分支 `$SOURCE_BRANCH`（必须命中分支映射表）：

| 触发来源 | 仓库定位 |
|---|---|
| Wake ticket（自动） | 按 ticket 的 `repository` 字段 clone；源分支 = ticket 的 `branch` |
| 手动对话（人工） | 使用专用 wiki 目录下的项目 clone（目录名见上表命名规则）；源分支 = 用户提供的分支 |

**手动触发时的仓库定位（项目名 → 仓库 → clone）**：

1. 用 GitLab MCP 检索项目（如 `search_repositories`），**按 `path_with_namespace` 精确匹配**目标仓库。只给了项目短名时尤其要小心：搜索 `java-a-jobhunt` 会同时命中 `zokupro/java-a-jobhunt-hero` 与 `zokupro/java-a-jobhunt-base`，只看 `name` 会选错仓库
2. 目标目录不存在时 clone，URL 取 GitLab 返回的 `http_url_to_repo` / `ssh_url_to_repo`
3. **clone 可能超过命令默认超时**：大仓库请用后台任务或显式延长超时执行；clone 后校验 `.git` 存在且 `git branch -a` 可见目标源分支，再进入 init
4. 运行初始化脚本（目录不存在时可直接传 `--clone-url` 让脚本 clone）：

```bash
bash scripts/repo-wiki-sync.sh init "$SOURCE_BRANCH" --repo-path "$REPO_PATH" [--clone-url <git-url>]
```

脚本输出 JSON：

```json
{
  "source_branch": "master-vue3",
  "doc_branch": "master-vue3-doc",
  "repo_path": "/path/to/repo"
}
```

脚本执行的 git 操作：
1. 目录不存在且有 `--clone-url` → 先 `git clone`
2. `git fetch --all` 拉取最新远程引用
3. Checkout 源分支并 `git pull` 获取最新代码
4. 检查 doc 分支是否存在（先查远程，再查本地）
5. 已存在 → checkout 并 pull，再执行 **Step 1a 合并**（见下）
6. 不存在 → 从 `origin/<源分支>` 创建（自带最新代码）并 push

如果脚本报错（分支名不合法、git 操作失败），终止流程并输出错误。

### Step 1a（关键）：合并源分支代码到 doc 分支

> **⚠️ 此步骤是 wiki 能检测到代码变更的前提。跳过此步骤 → doc 分支代码陈旧 → `qoder wiki` 基于旧代码增量比对 → 永远输出「无变更」。**

doc 分支（`master-doc` / `master-vue3-doc`）只累积 `.qoder/repowiki/` 的 wiki 提交，**不追踪源代码变更**。如果不在生成 wiki 前把源分支最新代码合并进来，doc 分支上的代码快照永远停留在上次创建/合并时的状态，`qoder wiki` 分析的是陈旧代码，自然检测不到任何变更。

**使用脚本时**：`init` 子命令已自动执行此合并（脚本内 `git merge --no-edit origin/<源分支>`），无需额外操作。

**手动执行时**（脚本被权限 guard 拒绝等场景）：在 checkout 到 doc 分支并 pull 之后，**必须**执行：

```bash
git merge --no-edit "origin/$SOURCE_BRANCH"
```

- 合并成功 → 继续 Step 2 生成 wiki
- 合并冲突 → **终止并报错**，保留冲突现场供人工解决。**不得跳过 merge 直接生成 wiki**（wiki 会基于陈旧代码，输出「无变更」）

### Step 2：生成或更新 Repo Wiki

> **前置断言**：进入 Step 2 前，必须确认 Step 1a 的合并已执行（doc 分支已包含源分支最新代码）。如果跳过了合并，`qoder wiki` 基于陈旧代码增量比对，输出一定是「无变更」。

在 doc 分支上，通过 `generate-wiki` 子命令调用 Qoder CLI 生成 wiki：

```bash
bash scripts/repo-wiki-sync.sh generate-wiki "$SOURCE_BRANCH" --repo-path "$REPO_PATH"
```

**`qoder wiki` 参数清单**：

| 参数 | 说明 | 默认 |
|---|---|---|
| `-r, --repo <path>` | 仓库路径，可多次指定多仓库 | 必填 |
| `--branch <branch>` | 指定 git 分支（CLI 分析该分支快照内容；`--regenerate` 之外的复用/写回发生在当前 checkout 分支的 `.qoder/repowiki`） | 自动检测 HEAD |
| `--language <lang>` | 生成语言，逗号分隔可多语言 | 统一配置 `repo_wiki_sync.wiki_language` |
| `--output <human\|json>` | 日志格式：human 简洁；json 结构化（status / error_code），用于诊断 | `human` |
| `--regenerate` | 删除已有 wiki 数据、跳过复用路径，从零重建 | 不加 = 增量 |
| `-f <file>` | 配置文件（页面白名单/notes 定制，非必需） | `./config.yaml` |

> 注意：`-f` 默认读取仓库根目录 `./config.yaml`，若目标仓库根目录存在同名文件会被 CLI 自动加载。本流程不维护配置文件，生成前确认无意外 `config.yaml` 即可。

**生成 vs 更新场景判断**（脚本自动决策，输出 `Mode: generate / update / regenerate`）：

| 场景 | 模式 | 判定依据 |
|---|---|---|
| 首次生成（doc 分支无 `<wiki_dir>/<语言>/meta/repowiki-metadata.json`，wiki_dir 取统一配置 `repo_wiki_sync.wiki_dir`） | `generate` | 无历史数据，直接全量生成 |
| 常规合并后同步（代码有小幅变更） | `update` | 已有 metadata，CLI 按 `last_commit_id` 增量更新受影响文档，其余复用 |
| 上次生成中途失败（云端任务残留 PAUSED） | `update`（重跑自动续传）或 `regenerate`（彻底重建） | 已有 metadata；重跑时 CLI 输出 `Existing wiki is PAUSED, backend will auto-resume` 并自动续传；只有想从零重来才加 `--regenerate` |
| 仓库结构大改（新增/删除/重命名大量 skill、目录重构） | `regenerate` | 手动加 `--regenerate`，旧页面结构已失效，复用无意义 |
| 上次生成中途失败或页面结构混乱 | `regenerate` | 同上，强制重建 |
| 人为想重新规划页面结构 | `regenerate` | 同上 |

脚本执行流程：
1. **清理 SDK 环境变量**：自动 unset `QODER_AGENT_SDK_ENTRYPOINT` 等从 IDE 继承的变量，避免 CLI 误入 SDK 模式
2. **探测 CLI 入口**：依次尝试 `qoder` → `qodercli` → `~/.qoder/entry/qoder` → 最新版本化二进制，全部不可用时终止并提示安装
3. **模式判定**：无 metadata 文件 → `generate`；已有 metadata → `update`；传了 `--regenerate` → 强制 `regenerate`
4. **后台执行 `qoder wiki`**：`<cli> wiki --repo <path> --language <语言，默认取统一配置 repo_wiki_sync.wiki_language> --branch <branch>`（regenerate 模式追加 `--regenerate`），输出重定向到临时文件。**诊断失败时用 `--output-format json`**（透传 `--output json`），human 输出的失败 reason 常只有笼统 `Wiki generation failed`，JSON 结构化日志才带 `status` / `error_code` / `server_error_code` / `attempt n/3` 等关键信息
5. **轮询进度**：每 5 秒读取临时文件最后一行，**相同行不重复输出**；进度类似 `[status] Generating documents: 3/8 (37.5%)`，每 5 分钟无新进展会输出一次警告
6. **卡死检测**：默认 1200 秒（`--hang-timeout` 可调）无任何新输出即判定挂起（常见：长时间停在 `Building table of contents...`、进程 CPU ≈ 0%），自动 kill 并给出恢复提示。**挂起多为 CLI 等待后端/云端响应，人工确认网络与后端后再重跑**
7. **失败标记检测**：轮询中识别 `✗` / `[error]` / `"level":"error"` 等失败标记，标记后 60 秒仍无新输出则提前终止，不必等进程自然退出（CLI 挂起时不会退出）
8. **结果判定**：认证错误（输出含 `requires authentication` 等）→ 提示运行 `qoder login` 后终止；**退出码非 0 或输出含失败标记 → 判失败**并输出完整日志与恢复提示（失败/取消会残留云端 PAUSED 任务，重跑自动续传，或加 `--regenerate`）；两者都没有 → 判成功，输出含 `✅` / `Wiki update completed` / `Wiki updated successfully`（CLI 1.1.45 实测完成文案）时明确提示完成，缺失时仅告警不判失败（CLI 输出文案可能随版本变化）

> 不做 `qoder auth status` 前置检查：该命令不存在（CLI 无 auth 子命令），且登录后联网校验可能长时间挂起。认证失败统一在运行时从 `qoder wiki` 输出中检测，立即失败并给出登录提示。

wiki 文件输出到统一配置 `repo_wiki_sync.wiki_dir` 指定的目录（当前值 `.qoder/repowiki/`，含 `zh/content/` 文档和 `knowledge/zh/` 知识卡片）。页面结构与内容由 `qoder wiki` 自动规划，无需手工维护 `.qoder/repowiki/wiki_plan.yaml` 配置文件；仅当需要固定 wiki 页面结构（如多仓库统一布局）时才自行补充该配置。

### Step 3：提交并推送

运行提交脚本将 wiki 变更推送到 doc 分支：

```bash
bash scripts/repo-wiki-sync.sh commit-push "$DOC_BRANCH" "chore: sync repo wiki from $SOURCE_BRANCH ($COMMIT_SHORT)" --repo-path "$REPO_PATH"
```

其中：
- `$DOC_BRANCH` 来自 Step 1 输出的 `doc_branch`
- `$COMMIT_SHORT` 用 `git rev-parse --short=8 origin/$SOURCE_BRANCH` 计算（ticket 的 `commit` 字段可能不足 8 位，仅作兜底来源）

脚本行为：
- 校验当前分支必须是 doc 分支（安全断言）
- Stage 统一配置 `repo_wiki_sync.wiki_dir` 指定的 wiki 目录（使用 `git add -f`：目标仓库的 `.gitignore` 可能忽略该目录，普通 add 会报错退出）
- 有变更 → commit + push
- 无变更 → 跳过，输出 `{"status": "skipped"}`

### Step 4：输出结果摘要

向用户或 Qoder Wake 报告执行结果：

```
- 源分支: master-vue3
- 文档分支: master-vue3-doc
- Wiki 状态: 已更新并推送 / 无变更，跳过 / 生成失败 / 仍在生成
- 提交: abc12345
```

> **如实汇报**：wiki 未真正完成（生成中 / 失败 / 卡死）时，不得报告"已更新并推送"。汇报前核对 `generate-wiki` 输出与 `.qoder/repowiki` 实际产物；提交信息以 commit-push 结果为准。若任务要求把结果经 IM/DWS 发给第三方，先完成 commit-push 再发送，且 IM/DWS 命令需在会话根目录下执行（工作目录被限定在 `~/docs` 等外部目录时会报 `DWS_CWD_NOT_ALLOWED`，先切回会话根目录运行）。

## 错误处理

| 场景 | 处理方式 |
|---|---|
| 分支名不在统一配置 `repo_wiki_sync.branch_map` 中 | 终止并报错，不做任何 git 操作 |
| git fetch / pull 失败 | 终止并报错，保留当前分支状态 |
| doc 分支创建失败 | 终止并报错，可能是权限问题 |
| 源分支 merge 进 doc 分支失败（冲突） | 终止并报错，保留冲突现场供人工解决；解决后重跑 init。不得跳过 merge 直接生成（wiki 会基于陈旧代码） |
| 仓库目录不存在且未给 `--clone-url` | 终止并提示先 clone（可用 `--clone-url` 自动 clone） |
| clone 超时（前台命令默认 2 分钟） | 后台执行或延长超时；clone 后校验 `.git` 与远端分支可见性 |
| Qoder CLI 未安装 | 终止并报错，提示安装 Qoder CLI |
| Qoder CLI 未认证 | 运行时检测 `qoder wiki` 输出，终止并提示运行 `qoder login` |
| SDK 环境变量干扰 | 脚本自动清理，无需人工干预 |
| wiki 生成失败（退出码非 0，或输出含失败标记） | 不执行 commit-push，输出完整日志供排查；失败残留云端 PAUSED 任务，直接重跑即自动续传，从零重建加 `--regenerate` |
| wiki 生成卡死（长时间停在 Building table of contents...，无新输出） | 脚本默认 20 分钟（`--hang-timeout` 可调）无进展自动 kill；确认后端/网络后重跑，或 `--regenerate` |
| 失败日志诊断不足（human 无 error_code） | 用 `--output-format json` 重跑，读结构化 `status` / `error_code` / `server_error_code` |
| wiki 无变更 | 正常跳过 commit-push，报告"无变更" |
| commit-push 时分支不匹配 | 拒绝提交，防止误提交到其他分支 |
| 脚本 / 镜像路径被权限 guard 拒绝 | 从会话可访问的 skill 副本执行，或按 Step 1–3 命令清单手动执行；不反复重试被拒路径 |

## 约束说明

1. **分支白名单**：脚本从统一配置 `repo_wiki_sync.branch_map` 读取校验，仅接受映射表中的源分支，仅允许映射表值集合中的文档分支作为提交目标。
2. **不修改源代码**：wiki 文件仅提交到 doc 分支，不影响源分支（master/main/master-vue3）的代码。
3. **doc 分支专供自动化**：不要在 doc 分支上用 IDE 或 CLI 人工生成 wiki——IDE 会以当前 checkout（doc 分支快照）为分析源，陈旧内容会污染增量检测；人工查看/编辑 wiki 请在源分支或其他本地目录进行。
4. **幂等执行**：重复触发时，如果 wiki 内容无变化，脚本会跳过提交。
5. **不自动删除**：不会删除 doc 分支上已有的文件，仅做增量更新。
6. **失败可恢复**：生成失败/被中断是常见状态（网络、后端、进程被杀），残留的云端 PAUSED 任务会被下一次运行自动续传；无需手动清理，`--regenerate` 仅在需要推翻重来时使用。
7. **doc 分支与源分支保持同步**：init 总是把源分支最新代码 merge 进 doc 分支（合并冲突即终止报错，不跳过）。doc 分支上除 `.qoder/repowiki/` 外的文件应与源分支一致；不要在 doc 分支上人工改动代码文件，否则后续 merge 必冲突。

## 统一配置

配置来源 `~/.zhaopin/team-config.yaml`（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖路径；命令行参数优先于配置文件）：

| 键 | 用途 |
|----|------|
| `repo_wiki_sync.branch_map` | 源分支 → 文档分支白名单映射（JSON 对象） |
| `repo_wiki_sync.wiki_language` | generate-wiki 默认语言（`--language` 优先） |
| `repo_wiki_sync.wiki_dir` | wiki 产物目录（相对仓库根，如 `.qoder/repowiki`） |
