# 阶段 1：Explore（探索）

> 目标：把需求翻译成"本工程里要动哪些层、哪些文件、哪些不确定点"。
> 产物：`docs/changes/<id>/requirement.md`
> 门禁：G1 —— 用户确认需求理解、现状链路、改动面、验收标准、开放问题。

**本阶段只读代码，不写实现代码。** 可以创建 `requirement.md`，但不要改 `src/`。

**首次接触该仓库**：先按 brief「工程画像」表逐项取证填写（取证方法与优先级见 brief 和 `00-codebase-map.md` 第 0 节）；画像没落地不做改动面分析，不拿样例工程的分层名当本工程的结论。

> 下文命令与表格里的 `api/`、`base/`、`com/zhaopin/a/jobhunt/base/...`、`business/<domain>/`、`job_info` / `JobInfo` 等路径、模块名、表名、类名都取自 java-a-jobhunt-base（求职侠业务能力中心）样例。执行前换成画像登记的模块目录与包名，术语表按本仓实体重填；照抄会搜不到东西，更容易把别的工程的结论当成本仓事实。

**写第一份文档前**：按 brief「分支约定」创建需求分支 `feature/dev/<yyyyMMdd>_<id>`（已有同名分支则复用），文档与后续代码都落在该分支上。

---

## 1. 输入来源

| 来源 | 处理方式 |
|---|---|
| PRD / 需求文档（`docs/*.md`、Teambition、Wiki） | 提炼：业务目标、角色、入口、状态流转、字段、边界与异常 |
| UI 稿 / 原型 | 只提取「字段、交互触发点、展示条件」，不要设计前端实现 |
| 口述需求 | 先复述成 3–5 条「用户可感知的行为」，让用户确认 |
| 线上问题 / 日志 | 提取 traceId、接口、错误码、时间点，反查调用链 |
| `docs/` 下已有方案文档 | 作为术语和历史决策的参考，避免重复造能力 |

需求文档里的"系统""职位""投递"等词必须先映射到本工程实体，不能直接开写。

---

## 2. 七步探索法

### Step 1：术语定位

把需求名词映射为标准实体。来源优先级：**代码 > `docs/` 下已有方案文档 > 用户确认**。

| 需求用语 | 本工程实体 | 表 | 代码入口 |
|---|---|---|---|
| 职位 | `JobInfo` | `job_info` | `business/job/` |
| 投递记录 | `JobDeliveryRecordInfo` | `job_delivery_record_info` | `business/deliveryrecord/` |
| 偏好卡片 | `UserPreferenceCardInfo` | `user_preference_card_info` | `business/preference/` |
| 推荐求职意向 | `UserRecommendPurpose` | `user_recommend_purpose` | `business/purpose/` |

查词方法：

```bash
# 从中文/拼音/英文片段反查类名
rg -n "JobInfo|JobDeliveryRecord|UserPreferenceCard|UserRecommendPurpose" base/src/main/java api/src/main/java
rg -n -i "职位|投递|偏好|意向" docs/ base/src/main/java
```

找不到标准词时，在 `requirement.md` 里记录「暂定名 + 待确认」，不要自造同义词。

### Step 2：确认领域边界

本工程没有统一的架构文档时，用代码确认边界：

- 需求属于哪个业务包（`business/<domain>/`）？
- 该业务的关键一致性约束是什么（状态机、互斥、金额守恒）？
- 是否需要跨业务包写数据？跨了就必须通过对方 business 编排或新增接口，不能直接改对方表。
- 是否涉及外部系统（简历平台、passport、主站投递等）？对应 `third/business/` 下是否已有封装？

```bash
ls base/src/main/java/com/zhaopin/a/jobhunt/base/business/<domain>
rg -n "enum .*Status|STATE_|STATUS_" base/src/main/java/com/zhaopin/a/jobhunt/base/constant
```

### Step 3：代码寻址

按"契约 → 实现 → 持久化"顺序找：

```bash
# 1) 找接口契约
ls api/src/main/java/com/zhaopin/a/jobhunt/base/service/<domain>
rg -n "interface .*Service" api/src/main/java/com/zhaopin/a/jobhunt/base/service/<domain>

# 2) 找实现
rg -n "implements .*Service" base/src/main/java/com/zhaopin/a/jobhunt/base/service/<domain>

# 3) 找业务编排
rg -n "class .*Business" base/src/main/java/com/zhaopin/a/jobhunt/base/business/<domain>

# 4) 找持久化
rg -n "class .*DAO" base/src/main/java/com/zhaopin/a/jobhunt/base/repository/dao/<domain>
rg -l "<table_name>" base/src/main/java/com/zhaopin/a/jobhunt/base/repository/mapper base/db

# 5) 找字段/配置/枚举使用点
rg -n "<fieldName>|<configKey>|<EnumName>" base/src/main/java api/src/main/java
```

定位 Apollo 配置时，namespace 以承载该 key 的配置类注解为准（如 `@ApolloConfig("jobhunt-hero-business")` → 该 namespace；`@ConfigurationProperties(prefix = "...")` 按 prefix 绑定，配合 `@ApolloConfigChangeListener` 热刷新）；环境配置文件（如 `base/env/*/application-replace.yml`）只承载环境差异，不能据此推断 key 在哪个 namespace。记录时写全：Apollo 应用、namespace、key、**`dev / qa / pre / prod` 各环境的现有取值**（取不到值时写「未配置」还是「配了未发布」，两种结论不同）、值变更是否热更新。需求要「前端按配置表现」时还要分别记下**给前端下发配置的接口读的那一处**与**后端准入校验读的那一处**（各自按 应用 / 配置分组 / 环境 三个坐标定位），两路不同源就是「前端 enum 字典有数据、后端读不到」的根因，方案阶段必须写清两处同源。

② 先枚举全量再判断，不靠常用类名猜：样例 `rg -n '@ApolloConfig|@EnableApolloConfig' -g '*.java'`（注解值 = namespace，所在类 = 读取方）与 `rg -n '@ConfigurationProperties\(' -g '*.java'`；Nacos、Spring env、Node BFF 配置文件等按实际机制枚举。结果写进工程画像的「配置中心与 namespace 清单」行，后续落点只在清单里选——每个工程的 namespace 数量与命名都不同，别的工程的类名与惯例不作依据。

找不到同域时，用业务动作反查：

```bash
rg -n "saveUserPreferenceCard|getUserPreferenceCard|saveJobBatch" base/src/main/java api/src/main/java
```

### Step 4：画现状链路

用 ASCII 画出**当前**真实调用链，标出文件和方法：

```
Thrift: XxxService.saveFoo
  → XxxServiceImpl.saveFoo                     [base/service/<domain>/]
      → XxxServiceConverter.convertToRequestBO [converter/<domain>/]
      → XxxBusiness.saveFoo                    [business/<domain>/]  写操作 @Transactional
          → XxxDAO.save                        [repository/dao/<domain>/]
              → XxxMapper / XxxCustomMapper    [repository/mapper/]（通用 CRUD + @Select 自定义 SQL）
          → ThirdXxxBusiness.call              [third/business/]
      → XxxServiceConverter.convertToDTO       [converter/<domain>/]
  ← XxxDTO
```

同时标注：

- 哪些步骤有事务？
- 哪些步骤是外部调用？失败会怎样？
- 哪些步骤有幂等/并发控制？
- 哪些字段是时间/金额/状态，单位是什么？
- 本次要动的表当前是什么状况？用 `db-zhaopin` 只读取证：行数与量级、既有索引清单、关键查询是否命中索引（`EXPLAIN` 或 DBA 结论）、读写比；证据写进本阶段的 `requirement.md`，不留到设计时凭印象补。

### Step 5：列改动面

按层列出「新增 / 修改 / 复用」，用表格：

| 层 | 文件 | 动作 | 说明 |
|---|---|---|---|
| api service | `XxxService.java` | 修改 | 新增 `foo(FooRequest)` |
| api dto | `FooRequest.java` / `FooDTO.java` | 新增 | 字段清单 |
| base service | `XxxServiceImpl.java` | 修改 | 新增方法实现 |
| business | `XxxBusiness.java` | 修改 | 新增校验/编排 |
| repository | `XxxDAO.java` | 修改 | 新增查询 |
| mapper | `XxxMapper.java` / `XxxCustomMapper.java` | 修改 | 新增 `@Select` 自定义 SQL |
| model | `XxxInfo.java` | 不改 / 改 | 字段 |
| converter | `XxxServiceConverter.java` / `XxxConverter.java` | 修改 | 新字段映射 |
| third | `ThirdYyyBusiness.java` | 新增 | 外部接口 |
| config | `XxxProperties.java` | 修改 | Apollo key（`@ConfigurationProperties`） |
| db | `base/db/group/<日期>-<表名驼峰>.sql` | 新增 | 建表/加字段脚本 |

**没有出现在表里的层，就是本次不动的层**。如果发现要动 8 个以上文件，先判断是否需求粒度过大。

### Step 6：写验收标准

每条验收标准用 WHEN/THEN，必须是**可观察的系统行为**，不写实现细节：

```markdown
### AC1 正常创建
- WHEN 传入合法的 FooRequest
- THEN 返回成功，数据落库，foo 字段与入参一致

### AC2 重复请求
- WHEN 相同业务键重复提交
- THEN 不重复写入，返回已有记录

### AC3 外部通知失败
- WHEN 三方通知超时
- THEN 主流程仍成功，记录 error 日志
```

覆盖维度：

| 维度 | 示例 |
|---|---|
| 主流程 | 合法入参 → 成功 + 落库 |
| 参数校验 | 必填缺失 / 枚举非法 / 数量超限 → 明确错误 |
| 数据不存在 | ID 查不到 → 空结果或约定错误码 |
| 幂等/重复 | 同一业务键重复请求 → 不重复写入 |
| 并发 | 两请求同时操作同一记录 → 仅一个成功 |
| 外部失败 | 三方超时 → 降级或抛异常，行为明确 |
| 配置开关 | 开关关闭 → 走老逻辑 |
| 权限 | 无权限用户 → 拒绝并返回明确错误码 |
| 时间/金额 | 时区、精度、四舍五入规则 |

### Step 7：列开放问题与确定粒度

每条问题必须带「建议答案 + 影响」，不要只写问号：

```markdown
| # | 问题 | 建议答案 | 影响 |
|---|---|---|---|
| Q1 | 外部接口超时后是否重试？ | 不重试，失败打日志，主流程继续 | 决定 third 方法是否降级 |
| Q2 | 历史数据是否回填？ | 不回填，新逻辑只对新增数据生效 | 决定是否需要迁移脚本 |
| Q3 | 状态 3 是否允许直接跳到 5？ | 不允许，必须经过 4 | 决定状态机校验位置 |
```

常见类别：

- **业务规则**：状态流转、金额计算口径、权限、灰度范围。
- **数据**：历史数据、脏数据、唯一键、并发写入。
- **契约**：字段是否兼容、上下游是否同步发版、错误码。
- **外部依赖**：接口稳定性、超时、鉴权、限流、降级。
- **配置**：开关放哪、默认值、回滚方式。
- **发布**：上线顺序、DDL 与代码先后、回滚是否可逆。

粒度与命名：

- 一个需求目录 = 一个可独立验收的业务目标。
- 命名用业务名，kebab-case，禁止下划线：`preference-card-save`、`auto-delivery-setting-city`。
- 一个需求涉及多个能力时，在 `requirement.md` 里分节列验收标准，不要强行拆多个目录。
- 纯重构/纯配置变更可以不走完整流程，但要有单独的说明。

---

## 3. `requirement.md` 模板

```markdown
# <id> 需求与探索

## 1. 需求转译
- 业务目标：
- 用户可感知行为（3–5 条）：
- 明确不做：

## 2. 领域定位
- 所属业务域/包：
- 关键一致性约束：
- 跨域/外部系统：

## 3. 现状链路
（ASCII 图 + 文件路径 + 方法名）

## 4. 改动面
（按层表格）

## 5. 验收标准
### AC1 ...
- WHEN
- THEN

## 6. 数据与契约
- 表/字段变更：
- 涉及既有表的取证：行数/索引清单/关键 SQL 执行计划（未取证则写"未取证 + 风险"）
- 索引与结构设计：草案 + 待研发确认状态（待确认/已确认人+时间）
- 接口契约变更：
- 时间/金额/状态约定：

## 7. 开放问题
（表格：问题 / 建议答案 / 影响 / 状态）

## 8. 风险与依赖
- 上下游：
- 发布顺序：
- 回滚：

## 9. 参考实现
- 同域最接近的实现：
- 可复用的工具/配置：
```

---

## 4. G1 检查清单

- [ ] 需求被复述为可验证的行为，而不是技术方案
- [ ] 实体名与代码/现有文档一致，无自造同义词
- [ ] 现状链路图能对应到真实文件和方法
- [ ] 改动面按层列全，没有遗漏 converter / mapper / 配置
- [ ] 验收标准覆盖主流程 + 分支 + 异常，且可测试
- [ ] 每个开放问题都有建议答案和影响
- [ ] 明确"不做什么"
- [ ] 用户已确认以上内容

---

## 5. 常见错误

| 错误 | 后果 | 纠正 |
|---|---|---|
| 直接看 PRD 开始写 service | 漏掉 DAO/converter/mapper，编译或运行期才暴露 | 先画链路和改动面 |
| 把"投递"直接当成 `JobDeliveryRecordInfo` | 实际可能是 `AutoDeliveryLog`/`JobDeliveryRecordLog` | 先查代码和已有文档 |
| 把外部调用写在 business | 违反分层，后续无法统一降级/监控 | 设计时放到 `third/business` |
| 只列新增文件，不列修改文件 | 漏掉 converter、mapper、配置 | 用改动面表格逐层扫 |
| 验收标准写"系统正常工作" | 无法验证 | 写清输入、输出、DB/消息变化 |
| 开放问题只写"待确认" | 计划阶段无法做决策 | 每条给建议答案 |
| 需求粒度过大 | review 困难、回滚困难 | 按业务目标拆分 |
| 没取既有关联表的行数与索引就开始设计新表 | 上线后全表扫、慢查询、锁等待、索引冗余 | 探索阶段用 `db-zhaopin` 只读取证，设计交研发确认 |
