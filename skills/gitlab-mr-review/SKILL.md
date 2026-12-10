---
name: gitlab-mr-review
description: GitLab MR 代码审查技能。AI 扫描代码变更后创建 MR 到 codereview 分支，并钉钉通知指定人。也支持输入 MR 链接直接分析变更。当用户提到“代码审查”、“review”、“MR”、“merge request”、“code review”、“帮我审查”、“review 一下”、“提 MR”、“创建 MR”、“合并请求”、“分析 MR”、“看下这个 MR”时使用。
---

# GitLab MR 代码审查

两种工作模式：
1. **create-mr** — AI 先扫描当前分支的代码变更，展示问题后询问用户是否创建 MR，创建后自动钉钉通知指定人
2. **review-mr** — 输入任意 MR 链接，通过 API 获取 diff 并分析代码变动，不依赖当前工作区

## 前置条件

### GitLab Token

Token 读取顺序（找到即停止）：

1. 环境变量 `GITLAB_TOKEN`
2. 统一配置 `credential_files.gitlab_token` 指向的文件（读取：`python3 ~/.zhaopin/team_config.py get credential_files.gitlab_token`，含 `~` 需展开）
3. git credential

**如未配置**，提示用户创建：

1. 打开统一配置 `urls.gitlab_dev` 拼接 `/-/profile/personal_access_tokens` 得到的地址（读取：`python3 ~/.zhaopin/team_config.py get urls.gitlab_dev`）
2. 创建 scope=`api` 的 Personal Access Token
3. 保存到 `credential_files.gitlab_token` 指向的文件（文件内容仅一行 Token）
4. 收紧权限：`chmod 600 <该文件>`

### 系统依赖

- `curl`、`jq`、`git`
- `dws`（钉钉通知功能需要，未安装时通知会跳过但不影响 MR 创建）

## 脚本用法

```bash
SCRIPT=".qoder/skills/gitlab-mr-review/scripts/gitlab-mr.sh"
```

### create-mr（默认命令）

**最简用法**（只需一个备注）：

```bash
bash $SCRIPT "偏好卡片"
```

| 参数 | 必填 | 说明 |
|------|------|------|
| `"<备注>"` 或 `--note` | 是 | MR 标题/备注 |
| `--source <branch>` | 否 | 源分支（默认当前 git 分支） |
| `--notify <姓名>` | 否 | 创建后钉钉通知（多人逗号分隔，使用姓名/花名） |

### review-mr（分析已有 MR）

```bash
bash $SCRIPT review-mr <MR_URL>
```

| 参数 | 必填 | 说明 |
|------|------|------|
| `<MR_URL>` | 是 | GitLab MR 链接（支持 `/-/merge_requests/` 格式） |

**特点**：不依赖当前工作区，从 URL 自动解析 host、项目路径和 MR IID，任何目录下均可执行。

### 全局 flag

- `--dry-run` — 仅打印将要执行的操作，不实际调用
- `--base-url` — 覆盖 GitLab 地址
- `--project` — 显式指定项目路径

### 自动行为（create-mr）

- 目标分支取统一配置 `gitlab_mr_review.target_branch`（不存在时自动基于远端 master 创建）
- 源分支默认取当前 git 分支
- GitLab Host 和项目路径从 `git remote origin` 自动解析

### 示例

```bash
# create-mr：当前分支 → 统一配置的目标分支
bash $SCRIPT "求职意向推荐优化"

# create-mr：通知张钗
bash $SCRIPT "偏好卡片" --notify "张钗"

# review-mr：分析已有 MR
bash $SCRIPT review-mr https://gitlab.dev.zhaopin.com/zokupro/java-a-jobhunt-hero/-/merge_requests/3237

# 预览不执行
bash $SCRIPT --dry-run "测试"
```

完整帮助：`bash $SCRIPT --help`

## 工作流 A：create-mr（本地变更 → 创建 MR）

### Step 1: 确定审查目标

```bash
git rev-parse --abbrev-ref HEAD        # 当前分支（即 MR 源分支）
git log --oneline master..HEAD          # 查看本分支提交
```

### Step 2: 获取本地 Diff 并 AI 分析

通过本地 git diff 获取变更内容（无需 MR 即可分析）：

```bash
git diff master...HEAD                  # 获取与 master 的差异
```

AI 对 diff 进行全量代码扫描，分析要点：

1. **逻辑缺陷** — 边界条件、空指针、状态判断遗漏
2. **安全问题** — 注入、越权、敏感信息泄露
3. **性能问题** — 循环内 IO/DB 调用、N+1 查询、大数据量遍历
4. **代码规范** — 命名、重复代码、魔法值
5. **设计问题** — 职责划分、扩展性、事务边界

输出结构化结果：每条问题标注严重度（🔴严重 / 🟠警告 / 🟡建议 / ℹ️信息）、文件、行号、问题描述、修复建议。

### Step 3: 展示扫描结果并询问用户

将 AI 分析结果完整展示给用户，包括：
- 变更概况（文件数、新增/删除行数）
- 按严重度分组的问题清单
- 整体评价和建议

然后询问用户：

- **继续创建 MR** — 创建 MR 并通知指定人
- **先修复再创建** — 用户先本地修复问题，修复后再重新触发
- **仅查看不创建 MR** — 只看分析结果，流程结束

同时询问通知对象（姓名，多人逗号分隔）。若用户明确表示不需要通知，则省略 `--notify` 参数。

如果用户选择「先修复」或「仅查看」，流程到此结束。

### Step 4: 创建 MR 并通知

用户确认继续后，必须通过询问用户来获取通知对象姓名（支持用户输入，多人逗号分隔），不要凭空假设或跳过询问；若用户明确表示不需要通知，则省略 `--notify` 参数。然后执行：

```bash
bash $SCRIPT "<备注>" --notify "<姓名>"
```

脚本自动完成：
1. 检测当前分支为源分支
2. 检查目标分支（统一配置 `gitlab_mr_review.target_branch`）是否存在，不存在则基于 master 创建
3. 创建 MR：当前分支 → 目标分支
4. 发送钉钉通知（包含 MR 链接）

### Step 5: 输出结果

向用户展示：
- MR 链接
- 钉钉通知发送状态
- 后续操作建议（等待审查人在 GitLab 上查看 MR）

## 工作流 B：review-mr（输入 MR 链接 → 分析变更）

当用户提供 MR 链接时，不依赖当前工作区，直接通过 API 获取变更并分析。

### Step 1: 获取 MR Diff

```bash
bash $SCRIPT review-mr "<MR_URL>"
```

脚本自动完成：
1. 从 URL 解析 GitLab host、项目路径、MR IID
2. 通过 API 获取 MR 详情（标题、作者、分支、状态）
3. 获取 MR diff（优先 `/diffs` 端点，降级 `/changes`）
4. 输出结构化 JSON（包含 MR 信息 + 所有文件变更）

### Step 2: AI 分析代码变更

对脚本输出的 diff 进行全量代码扫描，分析要点：

1. **逻辑缺陷** — 边界条件、空指针、状态判断遗漏
2. **安全问题** — 注入、越权、敏感信息泄露
3. **性能问题** — 循环内 IO/DB 调用、N+1 查询、大数据量遍历
4. **代码规范** — 命名、重复代码、魔法值
5. **设计问题** — 职责划分、扩展性、事务边界

### Step 3: 展示分析结果

向用户输出：
- MR 概况（标题、作者、源分支 → 目标分支、状态）
- 变更统计（文件数、新增/删除行数）
- 按严重度分组的问题清单（文件、行号、问题描述、修复建议）
- 整体评价和建议

## 评论格式规范

AI 分析结果中的严重度标记：

| 标记 | 含义 |
|------|------|
| 🔴 | 严重（必须修复：逻辑缺陷、安全漏洞、数据风险） |
| 🟠 | 警告（应当修复：潜在 bug、性能隐患） |
| 🟡 | 建议（可选优化：可读性、规范） |
| ℹ️ | 信息（说明性备注，无需处理） |

## 错误处理

| 场景 | 表现 | 建议处理 |
|------|------|----------|
| 未配置 Token | "GitLab Token 未配置" | 创建 `credential_files.gitlab_token` 指向的文件 |
| Token 无效 | HTTP 401 | 重新生成 Token |
| 项目路径解析失败 | "无法解析项目路径" | 使用 `--project` 显式传入 |
| 目标分支创建失败 | API 错误 | 检查 Token 权限是否有 write_repository |
| 钉钉通知失败 | dws 命令报错 | MR 已创建成功，通知可手动补发 |
| MR 已存在 | HTTP 409 | 源分支已有 opened MR，直接使用已有的 |

## 注意事项

1. **Token 安全** — 不通过命令行参数传递 Token，只从环境变量或文件读取
2. **自动解析** — create-mr 从 git remote 解析；review-mr 从 MR URL 解析
3. **Dry-Run** — 调试或不确定时先加 `--dry-run` 预览
4. **目标分支固定** — create-mr 始终为统一配置 `gitlab_mr_review.target_branch` 指定的分支，防止误操作合并到主干
5. **钉钉通知** — 通过姓名/花名指定，`dws` 自动解析为 userId 发送单聊消息
6. **review-mr 无侵入** — 不修改当前工作区任何文件，不依赖当前 git 仓库，纯 API 调用

## 统一配置

配置来源 `~/.zhaopin/team-config.yaml`（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖路径；命令行参数与原有环境变量优先于配置文件）：

| 键 | 用途 |
|----|------|
| `gitlab_mr_review.target_branch` | create-mr 的 MR 目标分支 |
| `credential_files.gitlab_token` | GitLab Token 文件路径（含 `~` 需展开） |
| `urls.gitlab_dev` | Token 申请页地址前缀（拼接 `/-/profile/personal_access_tokens`） |
