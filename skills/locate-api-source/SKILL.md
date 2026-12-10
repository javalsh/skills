---
name: locate-api-source
description: 定位后端接口地址所属的 ZPFE API 工程与 entries 目录，判断封装方式（是否 GraphQL 形式），并追踪该入口内部请求了哪些后端接口。当用户给出后端请求地址（如 zhuopin.zhaopin.com/api/recruitOrder/listOrderPhase）、API 请求路径（如 /api/recruitOrder/listOrderPhase）或 entries 目录名（如 recruitOrder.listOrderPhase），询问"在哪个工程/哪个目录、是否 graphql 封装、调用了哪些后端接口"时使用。反向能力：用户给出后端内部接口地址（如 http://crm-highpin-recruit.zpidc.com/recruit/recruitOrder/listOrderPhase），需要知道它在哪个前端 API 工程中、对应的前端预发与线上地址时使用。
---

# 定位 API 请求来源与追踪后端调用

工作区内的 ZPFE API 工程（含 `entries/` 与 `zpfe-config.js` 的 Node BFF 工程）遵循统一约定：`entries/` 下每个文件夹是一个 HTTP 接口入口，文件夹名用 `.` 分隔，实际请求地址 = `zpfe-config.js` 的 `env.<环境>.host` + `url.root` + 文件夹名（`.` 换 `/`）。本 skill 用脚本做确定性定位，再结合 references 追踪入口内请求的后端接口。注册工程为其他团队前端工程参考（求职侠项目本身为 Java 后端工程），注册表以统一配置 `locate_api_source.projects` 为准。

## 前置

- 脚本位于 `scripts/lookup.py`（纯 Python 标准库，无依赖），运行环境 `python3`
- **默认查 GitLab 远端**（默认分支取统一配置 `locate_api_source.default_branch`，`--branch pre` 可换）：正向按 host 匹配后 clone 对应工程扫描；反向并行 sparse clone 全部注册工程查询。需要本机 git 凭证可用（osxkeychain/credential helper）
- 仅当显式指定本地工作区（`--workspace <工作区根目录>`，如 `/Users/lianduan/Desktop/work_space/work_programs`，或环境变量 `$ZPFE_WORKSPACE`）才走本地扫描；`--remote` 可强制远端（覆盖已指定的工作区）

## Step 1：解析用户输入

| 输入形态 | 示例 | 处理 |
|---|---|---|
| 后端请求地址（含 host） | `https://zhuopin.zhaopin.com/api/recruitOrder/listOrderPhase` | 解析 host + path，host 定位工程，path 去掉 root 定位目录 |
| API 请求路径（仅 path） | `/api/recruitOrder/listOrderPhase` | 按各工程 root 前缀 + 目录名全工程搜索（仅本地模式可用） |
| entries 目录名（点分隔） | `recruitOrder.listOrderPhase` | 全工程搜索同名目录（仅本地模式可用） |

host 允许 pre/production 任选（如 `zhuopin-pre.zhaopin.com` 会归到同一工程，标记环境为 pre）。纯 path/目录名输入没有 host，远端无法全工程搜索，需指定 `--workspace` 或提供带 host 的完整地址。

## Step 2：运行 lookup.py 定位

```bash
# 默认远端（GitLab 默认分支，取统一配置 locate_api_source.default_branch）
python3 scripts/lookup.py "<输入地址>"
# 查 pre 分支（本地工程当前在 pre 上开发时用；分支不存在时按注册表 branches 自动回退）
python3 scripts/lookup.py "<输入地址>" --branch pre
# 指定本地工作区时走本地（更快，且支持纯 path/目录名输入）
python3 scripts/lookup.py "<输入地址>" --workspace <工作区根目录>
```

- 输出：工程目录、zpfe name、GitLab 地址、匹配环境与 host、url root、entries 目录、文件构成、封装方式（graphql/http）、HTTP 封装的 baseURL（env key + 具体值）、后端调用候选（http 方法调用、URL 字面量、env key 引用）
- 需要机器可读结果（供后续解析）加 `--json`
- 多个工程共享同一 host 时（如 rd5.zhaopin.com 归属 node-b-wxmp-api 与 nodeapi-b-rd5-highpin），脚本用 root 前缀消歧，并优先保留真正找到 entry 目录的结果

## Step 3：判断封装方式

脚本已输出"封装方式"行，判定规则：

- **graphql 形式**：entry 目录内存在 `_schema.js/_schema.ts`，或 index 文件 import `common/graphql` 的 `createSchema/execute`，或 import `@zpfe/graphql-helper`。注意两层含义：`common/graphql` 是 BFF 进程内的 GraphQL schema 定义（请求经 `execute` 本地解析后进入 `_schema` 的 `resolve`），真正的后端 HTTP 调用发生在 `resolve` 内；`sxh-b-api` 的 `core-graphql` 模式同理，后端动作在 `core/service/<域>/<动作>.ts`
- **http 形式**：index 文件直接 `import { post, get } from 'common/http'`（或 `core/http`、`utils/axios`、裸 `axios`），无 `_schema` 文件
- 封装模式共 8 类（common-graphql-http / api-functions / shared-const-axios / mixed-env-axios / server-actions / core-graphql / proxy / skeleton），定义与各工程归属见 `references/projects.md`

回答"是否使用 graphQL 形式封装"时：graphql 形式回答"是"并说明是 `common/graphql createSchema/execute` 模式还是 `@zpfe/graphql-helper` 模式；纯 http 形式回答"否"，说明实际用的封装（common/http、裸 axios 等）。

## Step 4：追踪内部请求的后端接口

按工程封装模式读取代码（详细方法表见 `references/projects.md` 的"封装模式分类"与"追踪后端接口的通用步骤"）：

1. 读 entry 的 `index.(js|ts)`；graphql 形式还要读 `_schema.(js|ts)` 的 `resolve`
2. 按需读被引用文件解析 URL 来源：
   - `api-functions`（wxmp/rd5-highpin/videointerview）：entry import 的函数 → 查 `api/*.js` 内函数体
   - `shared-const-axios`（cliveapi/zhibo/xjh/sxh 系等）：entry import 的常量名 → 查 `shared/*-api.ts` 的常量定义
   - `server-actions`（pisces）：查 `server/<业务域>/index.ts` 的 `urls`
   - `core-graphql`（sxh-b-api）：查 `core/service/<域>/<动作>.ts`
3. 相对路径（`post(ctx, '/xxx/yyy')`）补 baseURL：脚本已从 `common/http` 的 `baseURL=env.<key>` 与 `env/<环境>.json` 解析出具体值；若脚本未解析（如裸 axios），按 `env/<环境>.json` 补 `${env.key}` 的值
4. 汇总输出：每个后端调用一行 **HTTP 方法 + 完整后端地址 + 来源 env key + 所在文件**

## Step 5：输出格式

```
定位结果：
- 工程：nodeapi-crm-hunter-bapi（GitLab: rpo/nodeapi-crm-hunter-bapi，pre/production: zhuopin(-pre).zhaopin.com，root /api/）
- entries 目录：entries/recruitOrder.listOrderPhase
- 封装方式：graphql 形式（common/graphql createSchema/execute + _schema.js）
- 内部请求的后端接口：
  1. GET  http://crm-highpin-recruit.zpidc.com/recruit/recruitOrder/listOrderPhase
     来源：entries/recruitOrder.listOrderPhase/_schema.js 的 resolve 调 get(ctx, '/recruitOrder/listOrderPhase')，baseURL=env.highpin（common/http）
```

## Step 6：反向定位（后端内部地址 → 前端 API 工程 + 前端地址）

用户给出的是**后端内部接口地址**（如 `http://crm-rpo-rpo.zpidc.com/rpo/config/getConfig`），要回答"在哪个前端 API 项目中、前端预发/线上地址是什么"时：

```bash
# 默认远端：并行 sparse clone 全部注册工程（只拉 env/）定位候选，再拉候选工程 entries/ 搜索
python3 scripts/lookup.py "<后端内部接口地址>" --reverse [--branch master|pre]
# 指定本地工作区时走本地（更快）
python3 scripts/lookup.py "<后端内部接口地址>" --reverse --workspace <工作区根目录>
```

原理与输出：

1. 解析后端 host + path，逐个工程读 `env/production.json`、`env/pre.json`，找值为 URL 且 host 相同的 env key（如 `rpo=http://crm-rpo-rpo.zpidc.com`）
2. 用 env key 值的路径前缀剥离后端地址的 path（若 key 值无路径前缀则接口路径即完整 path，如 `/rpo/config/getConfig`）
3. 在候选工程的 `entries/` 中搜索该接口路径：先精确匹配目录名（斜杠换点分隔），再全文搜索代码中的字面量，命中即确定为该工程与目录
4. 输出工程、entries 目录、匹配的 env key、**前端预发（pre）与线上（production）地址**（`https://<pre|production host><url.root><目录名斜杠化>`，另附 local/qa 供参考）

```
工程目录: rpo-api
GitLab: https://gitlab.dev.zhaopin.com/rpo/rpo-api
匹配 env key:
  - rpo=http://crm-rpo-rpo.zpidc.com（pre）
  - rpo=http://crm-rpo-rpo.zpidc.com（production）
entries 目录: entries/config.getConfig
前端地址:
  - pre（预发）: https://qiming-pre.zhaopin.com/api/config/getConfig
  - production（线上）: https://qiming.zhaopin.com/api/config/getConfig
```

注意：

- 同一后端 host 可能被多个工程共用（如 `crm-rpo-rpo.zpidc.com` 归 kankan、r-api、hunter-bapi、rpo-api、rpo-api-open 等），脚本靠"接口路径在哪个工程的 entries 代码中出现"消歧，输出只保留真正命中代码的工程
- 后端接口路径与前端 entries 目录名**不一定相同**（如 rd6-api 的 `activity.2024.520.getPopupType` 调的是 `/activity/remindPopup/getPopupType`），所以目录名匹配失败时会继续全文搜索，不能只靠目录名下结论
- 默认远端：并行 sparse clone（`--filter=blob:none --sparse`，只拉 `env/`）全部注册工程定位候选，再拉候选工程的 `entries/` 搜索；分支不存在时按注册表 branches 回退（如 main、pre）；查询完临时目录自动清理
- 前端地址 scheme 约定：pre/production 用 `https://`，local/qa 用 `http://`；host 取自各工程 `zpfe-config.js` 的 `env.<环境>.host`

## 异常处理

| 场景 | 处理方式 |
|---|---|
| 指定 `--workspace` 但未发现 zpfe-config.js 工程 | 检查路径是否正确（应为包含各 API 工程的目录）；脚本自动改查远端 GitLab 并提示 |
| host 未匹配任何工程 | 本地模式自动按 path 全工程搜索；仍无结果则确认 host 是否属于这些 API 工程（工程 host 清单见统一配置 `locate_api_source.projects`） |
| 纯 path/目录名输入且未指定 `--workspace` | 远端无法全工程搜索，脚本提示指定 `--workspace` 或提供带 host 的完整地址 |
| 找到工程但 entry 目录不存在 | 脚本输出候选目录（名称包含目标串的目录列表）；可能是路径写错或该接口在别的分支，加 `--branch pre` 重查 |
| 远端 clone 失败 | 确认本机 git 能访问 `gitlab.dev.zhaopin.com`（`git ls-remote` 验证）；确认分支名存在（master/pre，个别工程只有其一，缺失时按注册表 branches 自动回退） |
| 共享 host 歧义（如 rd5.zhaopin.com） | 输入带完整 root 前缀的 path；脚本按 root 消歧 |
| entry 里只有常量名没有 URL（shared/api、server 模式） | 按 Step 4 读被引用的 `shared/*-api.ts` 或 `server/<域>/index.ts` 解析常量定义 |
| baseURL 未解析出具体值 | 读工程 `env/pre.json` 或 `env/production.json` 中对应 key 的值手动拼接 |
| `--reverse` 未找到任何工程 | 确认该后端 host 出现在某工程的 `env/production.json`/`env/pre.json` 中；若 host 匹配了但接口路径没在代码里搜到，可能是路径写错或接口在别的分支（`--branch pre` 重查） |
| `--reverse` 输入无 host（纯 path） | 脚本报错退出；反向定位必须给带 host 的后端内部地址，纯 path 请用正向模式（不带 `--reverse`） |
| 远端模式个别工程 clone 失败 | 脚本 warn 后跳过该工程继续查；分支缺失时自动按注册表 branches 回退（main/pre/master）；全部失败确认本机 git 能访问 `gitlab.dev.zhaopin.com`（`git ls-remote` 验证） |

## references 导航

- `references/projects.md`：各参考工程（其他团队前端工程）的封装模式详解与追踪方法（含各工程后端 env key 清单）——需要追踪"内部请求了哪些后端接口"或区分工程封装风格时读取；注册表以统一配置为准
- 统一配置 `locate_api_source`：机器可读工程注册表（host/root/GitLab/分支/模式），脚本使用，一般不需人工阅读

## 统一配置

配置来源 `~/.zhaopin/team-config.yaml`（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖路径；`--branch` 命令行参数优先于配置文件）：

| 键 | 用途 |
|----|------|
| `locate_api_source.gitlab_base` | GitLab 根地址（拼接注册表各工程 gitlab 路径） |
| `locate_api_source.projects` | ZPFE API 工程注册表（dir/name/root/hosts/branches/pattern/base_url_env） |
| `locate_api_source.default_branch` | 远端查询默认分支（`--branch` 优先） |
