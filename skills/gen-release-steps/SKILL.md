---
name: gen-release-steps
description: 基于本地分支差异生成上线步骤文档并发布到 Confluence wiki：提取数据库表结构变更（JPA Entity 反查，经 DBServe 只读核对 PRE 库生成规范化 DDL）、Apollo 配置、上游依赖、XXL-JOB 定时任务，从 PRE 平台补全配置当前值与调度周期，从 Teambition 任务补全需求说明并把人员解析为 wiki @提及，渲染六章节上线清单、本地预览后发布，收尾输出执行总揽报告。当用户提到"生成上线步骤""生成上线文档""上线准备文档""上线步骤文档""发布上线步骤""上线准备"或 generate release steps、release preparation document、release steps doc 等请求时使用；用户同时给出 Teambition 任务链接时一并补全需求说明。
---

# 根据需求分支生成上线步骤文档

Python 脚本做确定性工作（本地 diff、数据库核对、平台核对、渲染、发布），AI 只做语义补充（缺失的配置用途说明）。核对环境固定且不问用户：Apollo、XXL-JOB 与数据库**三处统一读 PRE 预上线**。生成上线文档时 DDL 已在 PRE 执行完毕，PRE 才是上线前的真实终态；QA 库混有其他需求的未上线变更，拿它当基线会给 DDL 掺噪声。未命中项一律留空由上线负责人在 wiki 补充。

**自动化优先，全流程只提一次问**：只在 Step 1 动手前问一次（一条消息问齐需求分支、TB 任务链接、wiki 父页面 ID），之后 collect_diff → PRE 库核对 → 平台核对 → 补全 → 渲染 → 发布 → 报告一路跑完不再提问。需要人判断的风险不靠追问解决，而是走确定性默认动作，再由配置表备注列与 Step 7 报告汇总给上线负责人。

流程：

```text
collect_diff.py ─> db_schema_check.py ─> apollo_check.py ─> xxljob_check.py ─> requirement_fill.py ─> AI 补充 ─> render.py ─> preview.py ─> [publish.py] ─> report.py
```

| 步骤 | 脚本 | 数据源与环境 | 产物 / 降级 |
|------|------|--------------|-------------|
| Step 2 | collect_diff.py | 本地 git（零网络） | release_data.json 骨架；fetch 失败与脏工作区仅告警 |
| Step 2.5 | db_schema_check.py | **PRE 库**元数据（经 DBServe 只读通道） | 规范化 DDL 写入 `services[].content`；可降级留空 |
| Step 3 | apollo_check.py | **PRE** Apollo config-service（只读） | 配置当前值与 namespace 归属；可降级 |
| Step 3.5 | xxljob_check.py | **PRE** XXL-JOB admin（只读） | 定时任务 cron；可降级 |
| Step 3.6 | requirement_fill.py | TB 入参 + dws 通讯录 + wiki | 需求说明与上线通知人员；可选，可降级 |
| Step 5 / 5.5 / 6 / 7 | render.py / preview.py / publish.py / report.py | Jinja2、本地、wiki | page_body.xml、preview.html、发布、控制台总揽 |

**作用域为当前一个工程仓库**：一次运行只处理一个工程，`projects` 恒为一项。多工程同批上线时，分别在各仓库跑完整链路、各自产出一份上线清单文档。本 skill 不提供合并能力，不要尝试合并多份 `release_data.json`，也不要去寻找合并脚本。

本文所有命令里的 `$SKILL` 指代本 SKILL.md 所在目录。**跑任何命令前先赋值**，否则 `$SKILL` 展开为空字符串、路径退化成 `/scripts/xxx.py` 而报「没有那个文件或目录」：

```bash
SKILL="$HOME/.qoder/skills/gen-release-steps"   # install.sh 的安装位置；直接跑仓库源码时改成 <仓库根>/skills/backend/gen-release-steps
```

## 前置条件

- **已安装本 skill**：在仓库根目录执行 `bash skills/backend/gen-release-steps/scripts/install.sh`，它会先清空再重装到 `~/.qoder/skills/gen-release-steps`（所以自定义配置不要放在安装目录内，见下文「团队约定配置」）
- `~/.zhaopin/credential`：wiki 凭证，内容为 `用户名:密码`（Basic Auth）；同时用于 XXL-JOB PRE 平台的 SSO 登录（缺失时 Step 3.5 自动降级，不阻塞）与 Step 3.6 把姓名解析为 @人 所需的 userkey
- `uv`：render.py / publish.py 的第三方依赖通过 `uv run --with ...` 按需加载，无需预装 venv（db_schema_check.py 是纯标准库，`python3` 直接跑）
- **`ztc-db-query` skill（Step 2.5 软依赖）**：数据库核对经它的 `scripts/dbserve.py` 子进程走 DBServe 只读通道，鉴权（`DBSERVE_API_KEY` 或 SSO）、限流与元数据缓存都由它负责，配置见其 SKILL.md。脚本按 `ZTC_DB_QUERY_SCRIPT` 环境变量 > 安装后同级目录 > 仓库 `skills/data/` 的顺序自动定位；找不到即降级（`tool_missing`），不阻塞其余步骤
- PRE 库定位信息**无需用户准备**：Step 2.5 在源分支文件树里按**后缀**匹配库配置文件（后缀来自统一配置 `gen_release_steps.db_config_suffix`，当前值 `env/preDocker/application-database.yml`；经 `git show` 读取；匹配的是后缀，模块前缀不影响，多模块工程实测为 `jobhunt/env/preDocker/application-database.yml`；命中多个时取路径最短者），**只取其中的 dbname 与 host** 去 DBServe 授权库列表里匹配 `db_id`，读不到即降级；yml 里的账号密码一律不用、不落任何产物与日志
- 在**目标工程根目录**运行：当前目录必须是 git 仓库；工作区有未提交改动不阻塞（分支间 diff 与工作区无关，仅告警提示未提交改动不纳入分析）
- `~/.zhaopin/apollo_secret`（可选）：仅当 Apollo PRE 环境启用了访问密钥时需要，文件只存密钥原文；未启用密钥的环境（多数情况）零凭证直连
- `dws`（可选）：钉钉通讯录 CLI，仅 Step 3.6 用它把 Teambition 人员 ID 解析为姓名；缺失时该步降级，人员字段留空

## 团队约定配置（可选）

域名、平台地址、仓库文件形态、日志与看板深链的拼法集中在 `scripts/team_profile.py`，默认值来自统一配置 `~/.zhaopin/team-config.yaml` 的 `gen_release_steps` 节（当前值为原猎头团队参考值，AI 项目研发组按本项目补充，**不做任何覆盖行为完全不变**；配置缺失即报错退出，无硬编码回退）。其他团队复用时按 `GEN_RELEASE_STEPS_PROFILE` 环境变量 > `~/.zhaopin/team-profile.json` > 统一配置 `gen_release_steps` 节的优先级覆盖，只写要改的键。查看当前生效值与告警：

```bash
python3 "$SKILL/scripts/team_profile.py" --print
```

**何时读取 [references/team-profile.md](references/team-profile.md)**：仅当需要为本团队覆盖任一项约定时（换 wiki / Apollo / XXL-JOB 域名、换日志与看板站点、换仓库文件形态），那里有覆盖优先级、全部 21 个可覆盖键的默认值与用途、硬约束与示例。不改平台约定时按默认值跑即可，不必读；本团队专属值已配置（grafana 应用中心看板 pnx2KLxmk/app-center 已验证含求职侠应用，DDL 规范页 15126176）。

## 参数收集

| 参数 | 必填 | 规则 |
|------|------|------|
| 需求分支 | 是 | 合法的 git 分支名：非空、不含空白字符与 `~ ^ : ? * [` 等 git 非法字符；不得与目标分支相同 |
| wiki 父页面 ID | 否 | 正整数；可从父页面 URL `?pageId=<ID>` 中提取。**给了就视为已授权，Step 6 直接发布不再等确认**；没给则流程止于 Step 5.5 本地预览 |
| 目标分支 | 否 | 缺省 `origin/master`；上线 release 分支时由用户显式指定（如 `release/26.08`） |
| Teambition 任务链接 | 否 | `https://www.teambition.com/task/<24位十六进制ID>`；提供时执行 Step 3.6 补全需求说明，缺省则需求说明保持留空 |

核对环境已锁死、不向用户询问：Apollo 与 XXL-JOB 只连预上线（PRE）域名，数据库只查 PRE 库（经 DBServe），均不提供切换生产的开关。三处环境一致（见开头说明），不要试图改成别的环境。

- **一次问全**：用户只给了分支信息（或连分支也没给）时，在**同一条消息**里一次性问齐三项——需求分支（必填）、Teambition 任务链接（可选，决定 Step 3.6 能否补需求说明与上线通知）、wiki 父页面 ID 或 URL（可选，决定终点是发布还是本地预览）；问完即动手，收齐前不执行任何步骤
- **只问没提到的**：请求里已表明「只出预览」「没有 TB 链接」「先不发布」的，对应项不再问；需求分支任何情况下不得用默认值猜测
- **一轮为限**：用户答「没有」就走降级——需求说明留空（`checks.requirement` 记 `no_tb_link`）、流程止于 Step 5.5 本地预览，Step 7 总揽会给出发布命令；不得二轮追问
- **Step 2 之后不再提问**：平台核对、AI 补充、渲染、发布全程零提问，判断类风险一律走 Step 4 的确定性默认动作，由备注列与 Step 7 报告汇总
- 用户给出的参数格式非法时，说明上表规则后**重新收集**该参数，再进入执行流程

## 执行流程

### Step 1：参数收集与校验

按上表**一条消息问齐**需求分支（必填）、TB 任务链接与 wiki 父页面 ID（均可选，只问用户没提到的，答「没有」即降级且不再问）；父页面 ID 决定流程终点是发布到 wiki 还是止于本地预览，可从用户给的父页面 URL `?pageId=<ID>` 直接提取。确认目标分支。脚本在执行前都会再做一次入参校验，失败时一次性列出全部不合法参数并以非零状态码退出；收到校验错误时向用户说明规则、重新收集参数后重跑，不要逐个试错。**本步问完就是全流程最后一次提问。**

### Step 2：collect_diff.py — 本地分支差异提取四类准备项

```bash
python3 "$SKILL/scripts/collect_diff.py" --source <需求分支>
# 显式指定目标分支（缺省 origin/master）：
python3 "$SKILL/scripts/collect_diff.py" --source <需求分支> --target <目标分支>
# 可选：--output <路径>，缺省当前目录 release_data.json
```

脚本只依赖本地 git，不访问 GitLab API。依次执行：入参校验 → 环境检查（在仓库内、分支可解析——远端 `origin/<分支>` 优先、本地分支回退；脏工作区仅告警；先尝试 `git fetch origin`，失败仅告警）→ 差异提取。确定性提取四类准备项：

- **数据库变更**：从 JPA Entity 反查（**完全不扫描 `*.sql`**）——diff 中新增的 Entity 文件（`@Table`）→ 新增表并收录全部实例字段；修改型 Entity 只认 `+` 行 `@Column` 锚定的新增字段 → 改表新增列。必须锚定字段声明上下文（`@Column(name="x")` 紧跟 `private <T> <name>;`），因为 getter 的 Javadoc 也含列名（实测 `@return open_recommend_status - ...`），裸搜列名会双命中。本步只出**骨架**（表名/schema/列名/Java 类型/列注释/主键信号）：PG 类型与长度、可空、默认值、索引、表注释一律留给 Step 2.5 从 PRE 库补——Entity 里 0 处 `length=`，`String` 推不出 `character varying(256)`，**推不出就不猜**
- **Apollo 配置**：同时扫描 `+` 与 `-` 行的 `@Value`/`getProperty`/yml 配置引用——仅 `+` 行 → `新增`；`-` 与 `+` 均出现 → `推测修改`（记录旧/新引用行为变更依据）；仅 `-` 行 → `清理候选`（代码不再引用，提示确认平台是否下线）。同时自动填两个字段：`desc`（说明）取 `@Value` 上方 Javadoc/行注释的**首行正文**（优先读源分支全文，读不到则回退 diff 新增行；无注释则留空）；`target_value`（修改值）以 `@Value("${key:default}")` 的**代码默认值**为基线，等 Step 3 平台核对后覆盖
- **上游依赖**：pom.xml 中 artifactId 以 `-api` 结尾且非本工程坐标的变更
- **XXL-JOB**：新增 `@JobHandler` 任务（cron 留空，由 Step 3.5 从 PRE 平台补全，补不到则留空给上线负责人）；`desc`（用途）同样取 `@JobHandler` 上方类 Javadoc **首行正文**（`@Slf4j`/`@Component` 等注解会被跳过）自动填充

产出 `release_data.json` 骨架（`projects[]` 记录项目名、Apollo appId 与对比分支；数据库变更/依赖/定时任务条目均带 `service` 归属项目，渲染时按项目分节），并把本次提取的降级（fetch 失败、脏工作区）与提取计数写入 `checks.collect`——这些告警只打在 stderr，落盘后 Step 7 的报告才能替它们留底（fetch 失败意味着差异可能漏掉他人已推送的提交，属上线安全风险）。同时在控制台输出 `===== AI 补充提示 =====` 清单（配置语义、推测修改项、清理候选、namespace 来源、数据库变更核对、零代码改动核对、待确认手动项、cron 待补全）。清单逐项带可定位引用（服务 | namespace:key / handler + 类 + 执行器），**只出现在控制台，不写入任何产物文件**。它是 Step 4 的补充清单与风险台账，**不是提问清单**：按 Step 4 的默认动作逐项处理即可，不要照着它向用户提问，也不要因为「没销账」而停在渲染前。

### Step 2.5：db_schema_check.py — 经 DBServe 查 PRE 库核对表结构并生成 DDL（可降级）

```bash
python3 "$SKILL/scripts/db_schema_check.py" --input release_data.json
# 可选：--source <需求分支>（缺省取数据文件里的 source_branch）；--repo <工程路径> 缺省当前目录；
#       --timeout <秒> 缺省 300（dbserve.py 子进程超时，需覆盖其限流等待与 429 退避）；
#       --output <路径> 缺省原地更新
```

把 Step 2 的 Entity 骨架补成**变更后的完整表结构终态**。库定位信息只在源分支文件树里按**后缀**匹配
库配置文件（后缀读统一配置 `gen_release_steps.db_config_suffix`）后读（`git show`，不新增凭证文件、不问用户；模块前缀不影响，
命中多个时取路径最短者），**只取其中的 dbname 与 host**：按 `default-data-source` 顺序，拿 dbname 去
DBServe 授权库列表里精确匹配 `db_id`，同名多库时用 host（即 `domainname`）消歧，匹配不上即降级
（工程无数据源分组注解，只有 `AllMapper` 与 `PGJsonObject`）。命中后逐库探测、命中即停，
经 `dbserve.py` 的三个元数据子命令取结构：`databases`（授权库列表）、`tables --db-id`（表清单与
表注释）、`describe --db-id --table`（列的类型/长度/可空/默认值/注释 + 索引）。

**只读边界（红线）**：本脚本只发 `DBSERVE_SUBCOMMANDS` 白名单里的三个元数据子命令，客户端层面发不出
`query`/`validate` 等能执行 SQL 的命令；DBServe 通道本身只读；**绝不执行任何 DDL/DML**——生成的 DDL
只是文本产物，由上线负责人拿到生产执行；环境锁死 PRE，不提供切换生产的开关。鉴权（API Key / SSO）、
限流节流、429 退避与元数据缓存全由 ztc-db-query 的 `dbserve.py` 负责，本脚本不重复实现、也不传
`--no-cache`（重跑幂等受益于缓存）。yml 里的账号密码一律不参与连接，且不打印、不进日志、不进 `checks`、
不进 `release_data.json`、不出现在告警文本里（认证失败只说「认证失败」，不回显连接串）。

产物：规范化 DDL 文本写入 `services[].content`（顺序：改表 `ALTER TABLE ... ADD COLUMN` +
`COMMENT ON COLUMN` → 新表 `CREATE TABLE` + `COMMENT ON TABLE`/`COLUMN` 全列 → 末尾集中
`CREATE INDEX IF NOT EXISTS`）；结构化明细写入 `services[].tables[]`（每列带 `pg_type`/`nullable`/
`column_default`/`resolved`）；核对结果写 `checks.db`。**`content` 已有非空值时不覆盖**（人工定稿的 DDL
优先），重跑幂等。收尾输出 `===== PRE 库表结构核对完成 =====`（仅控制台）：核对到几张表、查不到的表、
查不到类型的列。

三条归一化规则（库里的原始输出与团队手写格式不同，不归一就对不上统一配置 `gen_release_steps.reference_page_ids.ddl_format` 指定的参考页）：
① 主键列且类型为 `bigint`、default 匹配 `nextval('<表>_<列>_seq')` 标准模式时还原为
`BIGSERIAL PRIMARY KEY`；**不匹配该模式就退回忠实输出** `bigint NOT NULL DEFAULT nextval(...)` +
`PRIMARY KEY`，不做反推。② 索引定义注入 `IF NOT EXISTS`、剥 `public.` schema 前缀、剥默认
`USING btree`。③ 排除 `is_primary` 主键索引（`CREATE TABLE` 已含 `PRIMARY KEY`，不排会重复建）。
`describe` 的 IndexInfo 每（索引,列）一条，按 `index_name` 归并成一条 `CREATE [UNIQUE ]INDEX`：
`index_definition` 是**该列在索引里的表达式**（不是整条 DDL，实测返回如 `job_number`、
`lower(name)`），`index_method` 与 `index_predicate` 分别提供 `USING gin` 与部分索引的
`WHERE`——三者都不能丢，丢了重建出的索引语义就与原索引不同。表达式缺失时退回列名，
仍不猜类型。列类型同理：DBServe 的 `data_type` 已自带修饰符（`character varying(500)`、
`numeric(12,2)`），不得再拿 `char_max_length` 拼一次。

三处**原理上取不到**的缺口不猜、也不新造机制，由 Step 7 报告恒列自查提示：基础数据变更（DML）在代码与
库结构里都无痕迹；改表的新增索引无法与既有索引区分（区分需比对生产库，属只读红线），故**改表不生成索引
DDL**；**只加索引、不动 Entity 的表整张都不进清单**——反查的唯一入口是「Entity 文件在 diff 区间内有改动」，
该表 Entity 零改动时既不进 `tables[]`、也不会去查它的索引（端到端实测：原团队参考页里某张表上的索引，
因该表 Entity 在区间内未动，生成物就少了这一条）。这是路线的固有边界，
**不得**为补它去扫全库表清单或比对生产库，由「改表的新增索引」自查提示兜底交人工核对。
新增表的索引从 PRE 库全量取（排除主键索引），因此可能含非本次新增项——`CREATE INDEX IF NOT EXISTS`
幂等，多输出无害而漏输出会造成生产缺索引。

**红线：绝不按 Java 类型猜 PG 类型。** 某列在 `describe` 结果里查不到类型或长度时，该列不生成 DDL、
`resolved=false`、`checks.db` 记 `column_type_unresolved`，报告点名交上线负责人补：这段 SQL 要拿到生产
执行，`character varying(255)` 与实际 `(256)` 之差就是生产事故。

查不到、连不上一律降级：仅告警 + 退出码 0 + 机器可读原因写 `checks.db`，`content` 留空由 wiki 渲染灰字
占位，不阻塞后续步骤。七个原因见「异常处理」。

### Step 3：apollo_check.py — 读取 Apollo PRE 平台当前值（可降级）

```bash
python3 "$SKILL/scripts/apollo_check.py" --input release_data.json
# 平台固定为 PRE（z-apollo-configservice-pre.zpidc.com），不提供 QA/PRO 切换
# 可选：--app-id <服务名> 只读某服务（其余服务的配置项不核对，会记为 scope_limited 降级，Step 7 报告里可见）；--cluster <集群> 缺省 default；
#       --host <config-service地址> 覆盖内置 PRE 地址；--output <路径> 缺省原地更新
```

**新增/修改等动作完全由代码差异判定，针对上线后的目标环境**；本步只经 config-service **只读**接口（`GET /configs/{appId}/{cluster}/{namespace}`）读取 PRE 预上线环境的**已发布生效值**，不改变任何 action、不生成提示：

- 命中 → `namespace_source=platform`，写入 `current_value`，并把 `target_value`（修改值）**覆盖为平台真值**
- 声明 namespace 未命中、其他已拉取 namespace 命中 → 纠正 namespace 归属并写入当前值
- 未命中 → `namespace_source=inferred`，其余字段保持代码推断（`target_value` 维持代码默认值基线）

`target_value` 只在原值为空或等于 `default_value`（即自动基线）时才覆盖，AI/用户已定稿的值不动，重跑本脚本安全。

网络不可达、401 无密钥等异常一律降级：保留代码推断结果并告警，不阻塞后续步骤。

收尾输出 `===== AI 补充提示 =====`（仅控制台）：按平台读值结果分三组列出 `target_value` 仍为自动基线的项（推测修改 / 平台已存在带当前值 / 平台尚未配置）。**修改值基线取自 PRE，而上线面向生产，两者常不一致**（域名带 `-pre`、测试白名单/测试公司 ID、预发联调参数等）：该风险由备注列标注、Step 7 报告汇总，由上线负责人在 wiki 定稿；AI 保留基线不改写、不提问。

### Step 3.5：xxljob_check.py — 读取 XXL-JOB PRE 平台存量任务 cron（可降级）

```bash
python3 "$SKILL/scripts/xxljob_check.py" --input release_data.json
# 平台固定为 https://xxljob-admin-pre.zhaopin.com
# 可选：--output <路径> 缺省原地更新
```

用 `~/.zhaopin/credential` 走 SSO 三步登录（POST `zpsso/login` → GET `zsg/nextJump` → CAS 自动回跳建立 xxljob session），随后：

- **反查 jobGroup**：GET `/jobinfo` 拉执行器下拉框 HTML，用 collect_diff 提取的 `app_name` 精确匹配得到执行器 ID
- **拉取任务列表**：POST `/jobinfo/pageList` 取该执行器全部任务
- **原地补 cron**：按 `executorHandler` 精确匹配任务，把平台的 `jobCron` 写入 `release_data.json` 中 cron 为空的 XXL-JOB 条目；已有值不覆盖

四种结果分组输出到控制台：`[已补全]` / `[已有值]` / `[平台未命中]`（新任务或 handler 名称不一致）/ `[执行器未注册]`。未命中项 cron 保留空，**不提问、不猜调度周期**，由 Step 7 报告列出、上线负责人在 wiki 页面补充。

credential 缺失、SSO 失败、平台不可达一律降级：告警后继续，保留空 cron，不阻塞后续步骤。

### Step 3.6：requirement_fill.py — 从 Teambition 任务补全「一、需求说明」与「二、上线通知」（可选）

用户给出 TB 任务链接（`https://www.teambition.com/task/<24位十六进制ID>`）时执行；未给出则跳过，两章均保持留空骨架。

TB 数据只能由 AI 通过 Teambition MCP 读取（脚本没有 TB 凭证），字段来源固定：

| wiki 行 | TB 来源 | 读取方式 |
|---------|---------|----------|
| 需求文档 | 任务链接 | 直接用用户给的 URL |
| 上线内容 | 任务标题 | `get_task_detail(taskId)` 的 `content` |
| 产品 | 任务执行者 | `get_task_detail(taskId)` 的 `executorId` |
| 研发 | 子任务执行人 | `get_task_detail(parentTaskId=<同一 taskId>)` 各条 `executorId`，去重 |
| 测试 | 「测试 owner」人员字段 | `get_task_detail` 的 `customfields` 中该 lookup 字段自带姓名 |

**识别口径已固定，直接取用、不做反推**：lookup 型自定义字段的 `value` 自带人员姓名与 userId，测试 owner 即其中**唯一的单人 lookup 字段**；多人 lookup 属研发/参与人类字段，不进测试行；研发取子任务 `executorId`。`get_task_detail` 只返回 cfId、不返回字段中文名，因此**禁止**为判定 cfId 语义去查同项目历史任务做交叉验证，也禁止凭 cfId 字面或字段出现顺序猜测——口径外的字段直接留空即可。

价值、上线日期、研发负责人在 TB 无稳定来源（`dueDate` 是需求截止日，不是上线日期），脚本永不写入，留空由上线负责人在 wiki 补充。

把读到的人员 **ID**（不是姓名）作为参数传入，脚本内部调 `dws contact user get` 解析姓名（TB `executorId` 与钉钉 `orgUserId` 同源）；不要把 TB 原始 JSON 落盘再喂给脚本：

```bash
python3 "$SKILL/scripts/requirement_fill.py" --input release_data.json \
  --task-id <24位任务ID> --content "<任务标题>" \
  --executor-id <执行者ID> --developer-ids <ID,ID,...> --tester-names <姓名,姓名>
# 可选：--names <id到姓名映射.json> 直接用映射、不调 dws；--usernames <姓名=wiki账号,...> 同名歧义时人工指定；
#       --no-wiki 跳过 userkey 解析（人员退为纯文本）；--output <路径> 缺省原地更新
```

传参判断：子任务中明显是测试性质的（标题含「功能测试」「测试」等），其执行人**不计入** `--developer-ids`，避免把测试同学写进研发行。

人员在 wiki 上必须是 **@提及**（`<ac:link><ri:user ri:userkey="…" /></ac:link>`）而不是纯文本——纯文本既没头像也不会触发通知。userkey 由脚本调 wiki 接口按姓名解析（`wiki_user.py`：搜索账号 → 取 userKey），**拼音不可推**（如张钗对应 `zhangchai.example`、张晓龙却是带重名后缀的 `zhangxiaolong2.example`——此处账号均为示例占位，真实账号以 wiki 查询为准）。同名账号（如「张萌」有 `zhangmeng.example` 与 `zhang.meng.example`，示例占位）按 wiki 内容活动消歧，从未建过内容的空账号落选；仍无法定夺时不猜测，告警并列出候选账号，用 `--usernames 姓名=账号` 重跑。

**脚本回报的 `mention` / `text_only` 计数即最终结论，禁止二次复核**：不要再手工调 `wiki_user.py` 的 `search_usernames` / `has_content` 验证已解析出的人员，也不要因账号名字面观感（如 `demo-sample01` 看着像测试账号）就质疑解析结果、把它包装成「需用户确认」项抛出去——wiki 账号名与显示名是否相像不构成正确性证据，搜索命中唯一候选且脚本未告警歧义就是定稿。只有脚本自己告警「同名歧义」时，才走上面的 `--usernames` 路径。

只填空缺：已有非空值不覆盖（包括上线负责人此前在本地或 wiki 改过的内容），已有人员仅缺 userkey 时只补 userkey 不改姓名，重跑安全。`dws` 未安装、未登录、ID 解析不到、wiki 不可达或姓名解析不到一律降级——告警后该字段留空或退为纯文本姓名，退出码仍为 0，不阻塞渲染。收尾输出 `===== 需求说明补全结果 =====`（仅控制台），向用户复述五项填值与三项留空项，并标出哪些人只是文本、未成为 @提及。

### Step 4：AI 补充 release_data.json

读取 `release_data.json`，按 Step 2 的 `===== AI 补充提示 =====` 清单逐项补充。**字段结构以 `assets/release-data.schema.json` 为权威定义**，补充前先读取该 schema，不在此处凭记忆罗列字段表。

**本步一律不向用户提问。**每项风险都有下面对应规则里的确定性默认动作，做完就往下走；风险由配置表备注列（Step 5）与 Step 7 报告汇总给上线负责人，不在对话里追问。

补充规则：

- **配置语义**：`desc`（说明）已由 Step 2 从 Javadoc 首行自动提取，只对缺失项（无注释或 `getProperty` 引用）结合代码补写；`default_value` 为代码默认值，`current_value` 由平台读值填写，`target_value`（修改值）**保留自动基线不改写**（平台真值优先，否则代码默认值）：不逐项核对、不提问、不臆断改值，跨环境差异（域名带 `-pre`、测试白名单、预发联调参数）交给备注列与报告承担
- **推测修改项**：保留 PRE 基线，备注列自动标注「代码引用变化，平台值可能需调整」、变更依据照常渲染；缺 `desc` 时结合代码补写，**不改 `target_value`**。报告会把它们列进【待人工补充】，由上线负责人在 wiki 定稿
- **清理候选**：留在配置表**不删除**，备注列自动标注「代码已不再引用，平台是否下线待确认」；报告列出，由上线负责人决定是否下线
- **零代码改动核对**：**不提问、不追加条目**（无证据不臆造）。不改代码只改平台值的变更在 diff 里没有痕迹，报告恒列一行自查提示，由上线负责人核对后自行手工补入
- **定时任务**：`cron` 优先由 Step 3.5 xxljob_check.py 从 PRE 平台自动补全；平台未命中（新任务或 handler 名称不一致）时**留空即可**（schema 允许 cron 为空），不提问、不猜业务周期，由报告列出、上线负责人在 wiki 页面补充。`desc`（用途）已由 Step 2 从类 Javadoc 首行自动提取，只对缺失项（类无注释）结合代码补写
- **手动准备项**（数据库脚本、清洗历史数据等）：**恒保留占位条目、`content` 留空**，wiki 渲染为灰字「（内容由上线负责人补充）」，报告会把空项列进【待人工补充】。**不得臆造内容**——尤其不得编造含具体 ID 的 SQL 或清洗范围，代码仓库里查无来源的数值一律不写
- **表结构变更只看 Entity 反查结果**：Step 2 的表计数为 0 就认定本次无表结构变更，**禁止**为二次确认去读 Mapper XML diff 或全库 grep 列名——Mapper XML 的 `Base_Column_List` / `resultMap` 由实体生成、是下游产物，不能作为表结构依据
- **数据库 DDL 一律不由 AI 写**：`services[].content` 只由 Step 2.5 生成。`resolved=false` 的表/列/索引**不得**由 AI 按 Java 类型补 PG 类型、也不得凭印象补 DDL（与「不得编造含具体 ID 的 SQL」同类红线）；缺口保持留空，由报告点名、上线负责人在 wiki 补。已有非空 `content` 是人工定稿，不得改写
- **条目调序**：调整后 `order` 必须从 1 连续递增
- **标题**：release_data.json 的 `title` 恒用 Step 2 生成的 `<目标分支> 上线步骤`（正文/回退用），不提问、不改写；**Step 6 的 wiki 页面标题由 publish.py 自动取「当前日期 + 需求标题」**（`requirement.content`，如 `2026-09-04 求职方向探索推荐`；日期为发布当天），缺需求标题时回退该 `title`，仍无则报错要求显式传 `--title`
- **需求说明与上线通知**：`requirement` 段只由 Step 3.6 从 TB 写入；价值/上线日期/研发负责人 TB 无稳定来源，不臆断填写也不追问，保持留空

### Step 5：render.py — 渲染为 Confluence XHTML

```bash
uv run --with jinja2 python3 "$SKILL/scripts/render.py"
# 文件不在当前目录时显式指定：
uv run --with jinja2 python3 "$SKILL/scripts/render.py" --input <release_data.json文件或目录> --output <输出文件>
```

先按 schema 校验（条目顺序、数据库表结构与 DDL 内容、配置 namespace/key、定时任务 handler 与 cron 等），缺失时一次性列出全部错误并退出；按错误列表回到 Step 4 逐项补充后重跑。校验通过后输出 `page_body.xml`。产物为团队标准六章节上线清单（锚定参考页 pageId=528023569——原团队参考页，按本项目补充；单项目也统一使用）：

- **上线最终状态**（成功/取消/回滚 task-list）→ **一、需求说明** → **二、上线通知** → **三、上线步骤** → **四、回滚步骤** → **五、可用性保障方案** → **六、bug或异常分析报告**
- 需求说明与上线通知共用同一份 `requirement` 段（Step 3.6 写入）：上线通知的「产品经理」「测试」直接取需求说明的产品与测试，两章必然一致；人员渲染为 @提及（无 userkey 时退回姓名文本），需求文档的链接文字用上线内容（任务标题）而非裸 URL，上线通知末列生成「已通知」勾选框；未写入的行与钉钉群一样保持**留空骨架**，由上线负责人在 wiki 填写，不向用户追问
- 三、上线步骤：数据库变更**每服务一个 code 宏**（只带 `language=sql`，无 `title` 参数、无「需要SQL」小节标题——内容只含 DDL，锚定参考页取统一配置 `gen_release_steps.reference_page_ids.ddl_format`，当前 15126176），单个 CDATA 装该服务全部 DDL；`content` 为空（PRE 库降级）时渲染灰字占位「（结构未从 PRE 库取到，由上线负责人补充）」而非空宏。配置表以「apollo配置」段头 + 每服务一行「服务：<appId>（N 项，已核对：PRE）」小节标题开头，表本体按团队标准**七列**（操作 / namespace / key / 说明 / 默认值 / 修改值 / 备注），说明列取 `desc`、默认值列取 `default_value`、修改值列取 `target_value`，`current_value` 不渲染仅供 AI 核对；依赖表首列为归属项目；定时任务表以「定时任务配置」段头 + 一行「服务：<项目名、…>（N 项，已核对：PRE）」服务行开头（多项目时服务名以、分隔去重，表不分节），表本体五列（归属项目 / 任务名 / 用途 / 执行器名称 / 调度周期），用途列取 `desc`、执行器名称列取 `executor_name`（缺失时回退 `app_name`）；收尾自动生成执行表（上线项目/申请执行sql/配置apollo/配置xxl-job/发布应用/前端发布，负责人与完成情况留空）
- 四、回滚步骤：每项目一行「回滚至版本：线上版本」
- 五、可用性保障方案：每项目一行（后端服务日志 | 部署 app_name | 空 | 堆叠链接）。部署 app_name 由 collect_diff 从 log4j2.xml 的 `logPath` 末段解析（prodDocker 优先，写入 `projects[].deploy_app_name`；与工程名/Apollo appId 相互独立、含业务线中缀，**不可字符串推导**），末列据此自动拼 kibana discover 深链（`index:logstash-<app>`）与 grafana docker-b/docker-a 两条单环境深链（`var-app_name=<app>`）；app_name 取不到时末列渲染灰字占位「（未从 log4j2.xml 识别到部署 app_name…）」待人工补，**绝不拼可能出错的深链**；末行留空由上线负责人按需追加
- 六、bug或异常分析报告：**章节标题恒定输出但内容恒为空**。本 skill 不做代码审视（原预留的 `codecheck` 字段已整体移除——无来源的占位只会让人以为漏跑了某一步），如需内容由上线负责人在 wiki 自行补充，不要向用户追问
- 备注列文案（按出现顺序，多条以 `<br />` 分隔）：① `action=清理候选` → 「代码已不再引用，平台是否下线待确认」；② `action=推测修改` → 「代码引用变化，平台值可能需调整」；③ 平台命中且 `target_value` 等于 `current_value`（修改值仍为自动基线）→ 「修改值取自 PRE 平台真值，生产环境需核对」；④ 平台未命中 → 有代码默认值时「代码有默认值，平台无需配置」，无默认值时 `action=新增` → 「代码新增，平台未创建；namespace 取自代码类注解」、其余（推测修改等）→ 「namespace 推断，平台未命中」；⑤ `note`（仅平台未命中时渲染）；⑥ 变更依据（有 `change_evidence` 就渲染，**平台命中也保留**——它是推测修改的唯一凭据）。①② 与 ③④ 可并存，零提问流程靠它们把风险写进 wiki 而不是靠对话追问
- 超过 80 字符的值截断预览并以 expand 宏折叠全文；namespace 列保持干净（推断语义只放备注列）；服务行汇总已核对环境

### Step 5.5：preview.py — 本地预览（发布前必做）

```bash
python3 "$SKILL/scripts/preview.py" --input page_body.xml [--open]
# 缺省输出 <input 同目录>/preview.html；--open 用默认浏览器打开
# 可选：--data <release_data.json> 指定姓名映射来源（缺省取 --input 同目录的 release_data.json）
```

把 Confluence XHTML 转为本地可直接打开的 HTML（状态宏→彩色彽标、expand→折叠、code→代码块、任务清单→复选框、@人→`@姓名` 蓝色标签）。**preview.html 恒产出**，供上线负责人核对排版与内容；用户已在 Step 1 给出父页面 ID 时视为已授权发布，**直接进 Step 6，不停下来等确认**；没给则 preview.html 就是交付物。

@人 在 storage 格式里只有 userkey、没有可见文本，本地预览又拿不到 wiki 显示名，因此 preview.py **只读**同目录 `release_data.json` 取 userkey→姓名映射（不修改它）；映射缺失时显示「@未知账号」并把 userkey 放进 tooltip，不会静默留空。预览时顺手核对：产品与测试在第一、第二章是否为同一个人。

### Step 6：publish.py — 发布到 wiki（可选，需父页面 ID）

```bash
uv run --with requests python3 "$SKILL/scripts/publish.py" --parent-id <父页面ID>
# 页面标题自动取「当前日期 + 需求标题」（requirement.content），如 2026-09-04 求职方向探索推荐；需覆盖才追加 --title "<标题>"
# 更新同名已有页面（版本号 +1）：追加 --update
# 指定非缺省的渲染产物：追加 --input <page_body.xml路径>
# 数据文件不在 --input 同目录时：追加 --data <release_data.json路径>
```

发布前预检父页面下同标题子页面：不存在则创建；已存在且未加 `--update` 则输出已有页面 URL 并跳过（`checks.publish` 记 `skipped_exists`）；加 `--update` 则更新。成功后输出页面完整 URL，将其与对比分支一并展示给用户。**给了父页面 ID 即视为已授权，不再等用户确认**；同名页面仍默认跳过不覆盖，要覆盖由用户自行加 `--update` 重跑。

**未提供父页面 ID 时跳过本步**（不要以缺参方式运行），流程止于 Step 5.5 的本地预览，用户拿到 preview.html 即为交付物。发布结果（新建 / 更新 / 同名跳过 / 失败）会写入 `release_data.json` 的 `checks.publish`，供 Step 7 区分「没发布」与「发布失败」；写入失败只告警，不影响已发布页面的成败判定。

### Step 7：report.py — 执行总揽（每次流程收尾必做）

```bash
python3 "$SKILL/scripts/report.py"
# 数据文件不在当前目录时显式指定：
python3 "$SKILL/scripts/report.py" --input <release_data.json文件或目录>
```

只读 `release_data.json`（含各核对脚本写入的 `checks` 段）与同目录产物存在性，不触达任何平台、不修改数据文件、不做 schema 校验（数据残缺时更要能出报告，校验是 render.py 的职责）。输出五段控制台总揽：

- **已自动填充**：数据库变更 / 配置 / 依赖 / 定时任务 / 需求说明各填了多少，来源是代码还是平台（数据库变更给出「N 张表（新表 x、改表 y、已核对 PRE z）」）
- **待人工补充**：仍为空的字段逐项列出「缺什么 — 为什么缺」，含 TB 无稳定来源而恒留空的价值/上线日期/研发负责人、未解析的表/列/索引逐条点名（`[数据库变更]` 前缀），以及**恒列的三行自查提示**——仅调平台值的配置项、基础数据变更（DML）、改表的新增索引：这三类在 diff 与库元数据里都无痕迹；新增表输出了 `CREATE INDEX` 时另附一行披露「索引取自 PRE 库当前全量、可能含非本次新增项」（表建好后可能被别的上线追加过索引）
- **降级事件**：哪一步降级、机器可读原因、对应补救命令、告警原文（如差异提取时 fetch 失败、Apollo 401、XXL-JOB SSO 失败、wiki 同名歧义）
- **未执行的步骤**：没跑过的核对与未发布，各附可直接执行的补救命令（已见成效的步骤不列，见下）
- **发布状态**：已新建/已更新（带页面 URL）、同名跳过、发布失败（带告警原文），或「未发布（仅生成本地预览）」

「哪些没填」取自数据本身的空缺，「为什么没填」取自 `checks` 里的 status/reasons，两者结合才能给出可执行的补救动作。`checks` 是机器写的核对元数据，**不渲染进 wiki 页面**。某个键缺失只说明这一步没留下核对记录（旧版产物就没这个段），不等于没跑：报告会用数据本身的痕迹交叉判断（配置项已有 PRE 真值、cron 已全部就位、TB 来源字段已填），不会把已见成效的步骤误报为「未执行」而与同一份报告里的「平台命中 N」自相矛盾。报告只打控制台、不落文件——待确认项不进产物是本 skill 的既有纪律。把总揽原文转述给用户，让他一眼看清「哪些自动填好了、哪些要自己补、哪一步因为什么没做成」。

## 异常处理

| 错误场景 | 处理方式 |
|----------|----------|
| 工作区存在未提交改动 | 不阻塞：脚本仅告警（分支间 diff 不受影响）；若用户担心未提交改动遗漏，提示其先提交后重跑 |
| 分支无法解析 | 确认分支名与是否已推送远端；脚本先 `git fetch origin`，仍失败时向用户核实分支名 |
| `git fetch origin` 失败 | 正常降级：告警后使用本地已有的远端引用继续 |
| PRE 库配置读不到（源分支文件树里没有后缀为统一配置 `gen_release_steps.db_config_suffix` 值的文件） | 降级（`no_db_config`）：告警 + 退出码 0，`content` 留空、wiki 渲染灰字占位；确认源分支配置文件的**文件名后缀**是否一致（模块前缀不影响匹配，但文件名不同就匹配不到）；不提供指定配置路径的逃生口，补上文件后重跑 Step 2.5 |
| 找不到 ztc-db-query 的 `dbserve.py` | 降级（`tool_missing`）：安装 ztc-db-query skill（见其 SKILL.md），或设环境变量 `ZTC_DB_QUERY_SCRIPT` 指向其 `scripts/dbserve.py` 后重跑 Step 2.5；DDL 留空由上线负责人在 wiki 补 |
| 源分支的库名不在 DBServe 授权库列表 | 降级（`db_not_authorized`）：在 DBServe 平台为该库申请授权后重跑 Step 2.5；同名多库时核对源分支配置里的 host（脚本用 host 与 `domainname` 双匹配消歧） |
| DBServe 网络不可达 / 子进程超时 | 降级（`unreachable`）：确认已连内网/VPN 后重跑 Step 2.5，必要时用 `--timeout` 放宽（缺省 300 秒，需覆盖 dbserve.py 的限流等待与 429 退避）；DDL 留空由上线负责人在 wiki 补 |
| DBServe 认证失败 | 降级（`auth_failed`）：告警**只说认证失败，不回显凭证与连接串**；按 ztc-db-query 的 SKILL.md 配置 `DBSERVE_API_KEY` 或重做 SSO 登录后重跑 Step 2.5 |
| PRE 库的 tables 清单查不到该表 | 降级（`table_not_found`）：该表整体不生成 DDL；核对表名/schema 与建表是否已在 PRE 执行，确实取不到则由上线负责人在 wiki 补写 |
| 某列在 describe 结果里查不到类型或长度 | 降级（`column_type_unresolved`）：**该列不生成、绝不按 Java 类型猜 PG 类型**；报告点名，由上线负责人补该列定义（长度以库中实际为准） |
| Apollo config-service 不可达 | 降级：跳过平台读值，配置项无 `current_value`、`target_value` 保留代码默认值基线，备注列标注 namespace 来源，向用户说明后继续 |
| Apollo 返回 401 | PRE 环境启用了访问密钥：请用户提供密钥写入 `~/.zhaopin/apollo_secret`（仅密钥原文）后重跑；无法获取则降级继续 |
| XXL-JOB credential 缺失 / SSO 失败 / 平台不可达 | 降级：跳过 Step 3.5，cron 保留空；向用户说明后可继续，未定稿项由上线负责人在 wiki 补充 |
| XXL-JOB 执行器未注册 | 降级：告警后继续，涉及任务 cron 保留空；确认执行器已在 PRE 平台注册后可重跑 Step 3.5 |
| XXL-JOB handler 未命中 | 视为新任务：cron 保留空，**不提问、不猜调度周期**；Step 7 报告列出，由上线负责人在 wiki 补充 |
| TB 自定义字段无法判定语义 | `get_task_detail` 只返回 cfId 不返回字段中文名：按 Step 3.6 固定口径识别（测试 owner = 唯一的单人 lookup，其 `value` 自带姓名；研发 = 子任务执行人），**不得**查历史任务交叉验证、也不得凭 cfId 猜测；口径外无法判定语义的字段保持留空，把实测值与 cfId 列在控制台供用户自行判断，需要时再传参重跑 Step 3.6（不提问） |
| `dws` 未安装 / 未登录 / ID 解析不到 | 降级：告警后相关人员字段留空，退出码 0 继续渲染；确认通讯录可用后可重跑 Step 3.6 补齐 |
| wiki 姓名解析不到 / 凭证缺失 / 网络异常 | 降级：人员退为纯文本姓名（无 @提及），退出码 0 继续；补齐凭证后可重跑 Step 3.6，已有姓名会被升级为 @提及 |
| wiki 同名账号无法定夺 | 不猜测、不提问：告警列出候选账号并降级为纯文本姓名（`checks.requirement` 记 `ambiguous_name`），Step 7 报告给出 `--usernames 姓名=账号` 重跑命令，由用户自行决定是否重跑 Step 3.6 |
| Entity 反查为 0 张表 | 认定本次无表结构变更：**不得**为二次确认去读 Mapper XML diff 或全库 grep 列名（Mapper XML 由实体生成、是下游产物）；「数据库脚本」手动项保持占位留空，由上线负责人填写 |
| 人员 userkey 已解析成功 | 脚本回报 `mention` / `text_only` 计数后即定稿：**不得**再手工调 `wiki_user.py` 复核账号，也不得以账号名字面观感为由列为「需用户确认」（详见 Step 3.6）；仅在脚本报「同名歧义」时介入 |
| 同名页面已存在 | 默认 `[SKIP]` 跳过并输出已有页面 URL，`checks.publish` 记 `skipped_exists`，Step 7 报告展示；要覆盖由用户自行加 `--update` 重跑（不主动问） |
| 未提供 wiki 父页面 ID | Step 1 已问过一次，仍没给就不阻塞：跳过 Step 6，流程止于 Step 5.5 本地预览；Step 7 总揽会给出发布命令，需要时再单独跑 |
| publish.py 发布失败（401/403/网络/父页面不存在） | 退出码 1，失败原因写入 `checks.publish`；Step 7 总揽显示「发布失败」与告警原文并给出排查方向，不会误报为「未发布（仅生成本地预览）」 |
| render.py 校验失败 | 按脚本列出的错误清单回到 Step 4 逐项补充后重跑渲染 |
| `~/.zhaopin/credential` 缺失 | 按脚本提示创建该文件并写入 `用户名:密码` 后重试发布 |

## 安全约束

- **平台只读红线**：Apollo 仅调用 `GET /configs/...` 只读接口；XXL-JOB 仅调用 `GET /jobinfo`、`POST /jobinfo/pageList` 只读接口；不得调用任何写接口、不得在平台新增/修改/发布配置或调度任务
- **平台环境锁死 PRE**：Apollo 与 XXL-JOB 均只连预上线环境（`z-apollo-configservice-pre.zpidc.com` / `xxljob-admin-pre.zhaopin.com`），不提供 PRO 切换；`--host` 仅作为特殊场景的逃生口，正常流程不要使用。数据库同样锁死 PRE（见下），三处核对环境一致
- **数据库只读红线**：Step 2.5 只经 ztc-db-query 的 `dbserve.py` 发 `DBSERVE_SUBCOMMANDS` 白名单里的三个元数据子命令（`databases` / `tables` / `describe`），客户端层面发不出 `query`、`validate` 等能执行 SQL 的命令；DBServe 通道本身只读；**绝不执行任何 DDL/DML**——生成的 DDL 只是文本产物，由人拿到生产执行
- **数据库环境锁死 PRE**：库定位信息只从源分支里后缀为统一配置 `gen_release_steps.db_config_suffix` 值的配置文件读（后缀匹配，模块前缀不影响，命中多个取路径最短者），且**只取 dbname 与 host** 用于匹配 DBServe 授权库；不提供切换生产的开关，不接受在命令行传连接串，**也不提供指定配置文件路径的参数**——比对基线错一个环境，就会把「生产现状」当成「变更后终态」，漏掉本该执行的 DDL
- **数据库凭证零使用零泄露**：yml 里的账号密码一律不参与连接（鉴权由 dbserve.py 的 API Key / SSO 负责），不打印、不进日志、不进 `checks`、不进 `release_data.json`、不出现在告警文本里；认证失败只说「认证失败」，不回显连接串
- **不按 Java 类型猜 PG 类型**：`describe` 结果里查不到类型/长度的列不生成 DDL（`resolved=false` + `column_type_unresolved`），缺口交报告点名——这段 SQL 要拿到生产执行，长度差一位就是生产事故
- **凭证零落盘**：流程不索取、不保存任何平台登录凭证；`~/.zhaopin/credential` 仅用于 wiki 发布与 XXL-JOB SSO 登录，`apollo_secret` 仅在环境启用访问密钥时由用户自愿提供；不要在输出、日志或对话中泄露凭证内容
- **不改动代码仓库**：collect_diff 对工作区只读（仅 `git fetch`），不得代用户提交、合并或推送

## 测试说明

单元测试均不触达真实远端（git / HTTP / dbserve.py 子进程 / dws 全部以测试替身注入，Step 2.5 的用例连 ztc-db-query 真实存在都不要求）。按依赖分两处，记住这一条就够：**`scripts/test_*.py` 是纯标准库用例（`python3` 直接跑），`tests/` 是需要第三方库的用例（`uv run --with` 跑）**。在 skill 目录下两条命令跑完全部用例：

```bash
python3 -m unittest discover -s scripts -p "test_*.py" -t scripts
uv run --with jinja2,requests,pyyaml python3 -m unittest discover -s tests -p "test_*.py"
```

**已知覆盖缺口**：`scripts/test_wiki_user.py` 只覆盖降级与异常路径，夹具账号全是占位值、不锚定任何真实 wiki 账号（姓名以本团队成员作示例），因此 `wiki_user.py` 的成功路径（取到 userkey、同名消歧、批量并行解析）没有回归保护。改动 `wiki_user.py` 的解析逻辑时必须人工验证同名消歧：拿一个真实存在重名账号的姓名跑 Step 3.6，确认脚本告警列出候选而不是猜一个。

## 统一配置

本 skill 从 `~/.zhaopin/team-config.yaml` 读取配置（读取器 `~/.zhaopin/team_config.py`，Python 内 `cfg("section.key")`，缺失即报错退出，无硬编码回退；环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径）。优先级：CLI 参数 / `GEN_RELEASE_STEPS_PROFILE` / `~/.zhaopin/team-profile.json` > 配置文件。

| 键 | 用途 |
|------|------|
| `gen_release_steps.wiki`（`base_url` / `credential_path`） | wiki 站点根与凭据文件路径（team_profile.py） |
| `gen_release_steps.apollo`（`pre_host` / `default_cluster` / `secret_path`） | Apollo PRE 地址、缺省集群、访问密钥文件路径 |
| `gen_release_steps.xxljob`（`pre_host` / `sso_login_url` / `zsg_next_jump_url` / `credential_path`） | XXL-JOB PRE 地址与 SSO 登录链路 |
| `gen_release_steps.repo`（`default_target` / `xxljob_app_name_key` / `log_config_glob` / `app_properties_glob` / `api_artifact_suffix` / `prod_env_keyword`） | 差异目标分支与仓库文件形态约定 |
| `gen_release_steps.observability`（`kibana_base_url` / `log_index_prefix` / `grafana_base_url` / `grafana_dashboard_uid` / `grafana_dashboard_slug` / `grafana_environments`） | Kibana / Grafana 深链拼法与双活环境名 |
| `gen_release_steps.db_config_suffix` | db_schema_check.py 在源分支反查库配置文件的路径后缀 |
| `gen_release_steps.reference_page_ids.ddl_format` | DDL 归一化格式锚定的 wiki 参考页 ID |
| `urls.teambition_task_prefix` | requirement_fill.py 拼 TB 任务链接的前缀 |

凭据内容不进配置，只存路径（`*_path` 键使用时 expanduser）。各键当前值与覆盖方式详见 [references/team-profile.md](references/team-profile.md)。
