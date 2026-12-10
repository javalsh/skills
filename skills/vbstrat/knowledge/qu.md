# $qu 上下文变量体系（qu knowledge）

> 本文是 SKILL.md「上下文参数与 qu」组的细节补充：体系全景、`qu-var-knowledge.json` 数据说明、烘焙运维、易踩坑。命令用法速查以 SKILL.md 为准。

## 一、qu 是什么

`$qu.<varId>.<字段...>` 是召回 meta-dsl 里的上下文取值前缀之一（另一个是 `$request.*`，见 SKILL.md「解析 $request / $qu」）。每个 `varId` 对应一个 **qu 变量**：

- **定义**在 meta 后台（`quDefinition/listQuDefinition`，权威全集，约 190 个），声明变量 id、标题、输出类型 `outputTypeId`；
- **实现**在两个 Java 仓库的 `@QuService` 注解类里：
  - `java-s-qu` —— 存量仓库，**只读不改**；
  - `java-s-expression`（expression-qu 模块）—— 增量仓库，**新变量一律落这**（`config.quDevRepo`）。
- 输出类型的字段结构在 `typeDefinition/listTypeDefinition`（缓存于 `vbstrat/context/type-definitions.json`）。

**读侧/写侧分工（铁则）**：`params --expr '$qu.X'` 查 meta **命中 = 已存在直接用，绝不碰代码**；仅未命中（真·全新变量）才进写侧 `qu reuse` → `qu locate`。闭环非全自动：改完代码人工打包发版后，`params --refresh` 才查得到（发版前验证闸）。

## 二、qu-var-knowledge.json 是什么、给谁用

**构建期烘焙产物，给 CLI 程序读的机器数据，不是给 AI/人通读的**（190 变量近万行，禁止整读）。

- 生成方：`scripts/extract-qu-knowledge.mjs`（扫两个 Java 仓库源码 + 合并 meta 的 qu/type 定义缓存）。
- 消费方（唯一）：`src/core/api/qu-dev.ts` ——
  - `vbstrat qu reuse`：按 outputType + 语义相似度找可复用 @QuService 候选；
  - `vbstrat qu field`：扫 `outputFields` 反查"某字段落在哪个变量"。
- 分发：随 skill zip 进 git；`pack-skill.sh` 打包时自动重烘焙（可 `--no-bake` 跳过）。

### 字段速查（`variables[]` 单条）

| 字段 | 含义 |
|---|---|
| `varId` / `title` / `description` | meta 定义的变量 id 与说明 |
| `outputType` / `outputBOClass` | 输出类型 id 与 BO 全限定类名 |
| `outputFields` | 输出字段结构（type 定义展开），`qu field` 反查的数据源；占产物 ~40% 体积，换自包含（不依赖 type 缓存新鲜度），刻意保留 |
| `implemented` / `repo` / `file` | 实现位置（repo=null 且 implemented=false 即孤儿） |
| `dependsOnVarIds` / `dependsOnSource` | 真实依赖的其它 varId + 来源（`annotation` 精确 / `inferred-from-bo` 入参 BO 反查兜底有噪声 / `none`） |
| `scenes` | 适用业务 scene（`@QuDependsOn scene`），空 = 未声明 |
| `orphanReplacementCandidates` / `orphanNote` | **仅孤儿变量才写入**：疑似改名替代候选与判断说明 |

默认产物是瘦身版（只含 CLI 消费的字段）；烘焙加 `--full` 才保留调试全量字段（`paramResolve`/`inputVariables`/`inferredDepsFromBO`/`outputBOFromCode`/`dependsOnBusinessRequest`，零 CLI 消费方）。

### `_meta` 健康度自检（重要）

| 指标 | 健康值（2026-07 基准） | 坏数据特征 |
|---|---|---|
| `totalVars` | 190（meta 全集） | — |
| `implemented` | ≈165~170 | **骤降为 0 = 烘焙时找不到 Java 仓库**，全部变量被误标 orphan |
| `orphan` | ≈23~25 | 骤升为 = totalVars 同上 |
| `generatedFrom` / `generatedAt` | 两仓库 HEAD 短 SHA + 烘焙时间 | 溯源用：判断这份数据基于哪版代码、陈旧多久 |

**坏数据已有三道机器防线**（不再只靠人看 diff）：
1. 烘焙脚本：仓库目录不存在 → 报错退出不产出；抽取结果 implemented=0 → 拒绝写盘（`--force` 才放行）；
2. `pack-skill.sh`：打包前校验 `_meta.implemented`，坏数据阻断打包；
3. CLI 读取（`qu reuse`/`qu field`）：implemented=0 时打警告提示重烘（不阻断）。

人工铁律不变：**看到 `implemented: 0` 一律视为坏数据，不提交、不打包。**

## 三、烘焙运维

```bash
node scripts/extract-qu-knowledge.mjs            # 默认路径见下；产出 knowledge/qu-var-knowledge.json（瘦身版）
node scripts/extract-qu-knowledge.mjs --refresh  # 烘焙前先 params --refresh 重拉 meta 定义（缓存过期漏字段时）
node scripts/extract-qu-knowledge.mjs --qu <path> --exp <path>   # 仓库不在默认位置时显式指定
node scripts/extract-qu-knowledge.mjs --full     # 保留调试全量字段（排查依赖推断时用，不进 git）
# --force：跳过 implemented=0 写盘闸，仅调试，正常永远用不到
```

- 默认仓库路径：`/Volumes/Workspace/workspace_zhaopin/_search_new/java-s-qu` 与 `_search_new/java-s-expression`（脚本 `REPO_QU`/`REPO_EXP`，本机布局变了要同步改）。
- 何时重跑：两 Java 仓库 master 有变更（不常动）、meta 新增 qu/type 定义、或发现烘焙数据健康度异常。
- 烘焙后必查 `_meta`（见上表）+ 抽测 `qu reuse --need '<需求>'` 能给出候选。

## 四、易踩坑

1. ~~缺仓库静默产坏数据~~（**已修**）：早期脚本在仓库目录不存在时不报错，把全部 190 个变量标成 orphan 覆盖好文件，靠 git diff 才发现。现在缺仓库直接报错退出、implemented=0 拒绝写盘（见上方三道防线）。
2. ~~pack-skill.sh 烘焙容错会沿用坏文件~~（**已修**）：烘焙失败仍只警告沿用现有文件，但新增的 1.6 健康度门禁会拦住坏数据阻断打包；日志出现 `⚠ 烘焙失败` 时沿用的一定是健康文件。
3. **`qu reuse` 的相对分数才有意义**：中英混合语义相似度绝对值被中文分母稀释偏低，排序可靠、数值不能当阈值。
4. **`qu field` 用单个词**："期望城市"这类连词可能命不中（子串匹配），拆成"城市"。
5. **烘焙知识 = meta 全集而非待开发清单**：`qu reuse` 候选全是"已存在、可直接用"的变量，首选永远是 `params` 查候选字段直接用，确认不满足才新建代码。

## 五、维护

- 新增/改动 qu 相关 CLI 能力时同步更新本文；烘焙脚本字段有增删时更新「字段速查」表。
- 本文与 `knowledge/glossary.md`（术语）、SKILL.md「上下文参数与 qu」（命令路由）互为补充，不重复展开命令 flag 细节。
