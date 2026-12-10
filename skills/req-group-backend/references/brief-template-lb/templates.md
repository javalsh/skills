# 模板与填写示例

> 三份文档放在 `docs/changes/<id>/`：`requirement.md`、`plan.md`、`verify.md`。
> 本文件给出完整骨架和一个填写示例。骨架是通用的；示例来自 java-a-jobhunt-base（求职侠），
> 换工程时保留章节结构，把层名、注解、编译命令、配置中心换成本仓库「工程画像」登记的值。

---

## 1. requirement.md（探索阶段）

```markdown
# <id> 需求与探索

## 1. 需求转译
- 业务目标：
- 用户可感知行为（3–5 条）：
  1.
  2.
  3.
- 明确不做：

## 2. 领域定位
- 所属业务域/包：
- 关键一致性约束：
- 跨域/外部系统：

## 3. 现状链路
（ASCII 图，标注文件路径与方法）

## 4. 改动面
| 层 | 文件 | 动作（新增/修改/复用） | 说明 |
|---|---|---|---|
| api service | | | |
| api dto（Request/DTO） | | | |
| base service | | | |
| business | | | |
| repository/dao | | | |
| mapper | | | |
| model | | | |
| converter | | | |
| third | | | |
| config | | | |

## 5. 验收标准
### AC1 ...
- WHEN
- THEN

## 6. 数据与契约
- 表/字段变更：
- 涉及既有表的取证：行数 / 既有索引 / 关键 SQL 执行计划
- 索引与结构设计：草案要点 + 研发确认状态（待确认 / 已确认人+时间）
- 接口契约变更：
- 时间/金额/状态约定：
- 兼容性：

## 7. 开放问题
| # | 问题 | 建议答案 | 影响 | 状态 |
|---|---|---|---|---|
| Q1 | | | | 待确认 |

## 8. 风险与依赖
- 上下游：
- 发布顺序：
- 回滚：

## 9. 参考实现
- 同域最接近：
- 可复用工具/配置：
```

---

## 2. plan.md（计划阶段）

```markdown
# <id> 技术方案

## 1. 方案摘要
（3–5 句话）

## 2. 接口契约变化
（Request / DTO / 字段 / 序号 / 错误码 / 兼容性）

## 3. 数据模型变化
（DDL / 表 / 列定义 / 主键与唯一键 / 索引清单及其服务的 SQL 与选择性 / 与既有表的关联和执行计划依据 / 默认值 / 历史数据 / 回滚 / 研发确认人与确认时间）

## 4. 分层落点
| 层 | 文件 | 改动 | 说明 |
|---|---|---|---|

## 5. 关键决策
| # | 决策点 | 结论 | 理由 | 拒绝的方案 |
|---|---|---|---|---|
| D1 | 接口契约 | | | |
| D2 | 数据模型 | | | |
| D3 | 事务边界 | | | |
| D4 | 并发/幂等 | | | |
| D5 | 分层落点 | | | |
| D6 | 外部集成 | | | |
| D7 | 配置 | | | |
| D8 | MQ/定时任务 | | | |
| D9 | 兼容与发布 | | | |
| D10 | 可观测性/安全 | | | |

## 6. 任务清单
### 数据层
- [ ]

### 转换层
- [ ]

### 业务层
- [ ]

### 契约层
- [ ]

### 配置与集成
- [ ]

### 测试与验证
- [ ]

## 7. 发布与回滚
- 上线顺序：
- 配置变更：（逐条按 `dev / qa / pre / prod` 列 环境 / 分组 → key → 值 → 本次是否配置 + 真人确认人与确认时间；录入与发布均由真人执行，此处只出待真人动手的清单）
- DDL 执行顺序：
- 回滚步骤：
```

> 不适用的决策点写"不涉及"，不要留空。

---

## 3. 填写示例：投递记录详情展示推荐求职意向

> 示例需求为演示用途；类名 / 表名取自 java-a-jobhunt-base 真实代码，新增类与字段是示例产物。

### 3.1 requirement.md 示例

```markdown
# delivery-record-purpose-display 需求与探索

## 1. 需求转译
- 业务目标：投递记录详情直接展示用户的推荐求职意向，减少用户来回切换页面核对意向。
- 用户可感知行为：
  1. 投递详情出现求职意向列表（职位类型 / 城市 / 推荐理由）
  2. 意向超过上限时只展示推荐优先级最高的前 N 条
  3. 没有有效意向时不展示该模块
- 明确不做：不做意向生成与修改功能，不改意向维护入口。

## 2. 领域定位
- 所属业务域/包：`business/deliveryrecord/`（跨域只读 `business/purpose/`）
- 关键一致性约束：意向必须 state 有效且属于同一 userId
- 跨域/外部系统：只读 `user_recommend_purpose`，无外部调用

## 3. 现状链路
（略，见探索记录）

## 4. 改动面
| 层 | 文件 | 动作 | 说明 |
|---|---|---|---|
| api dto | `DeliveryRecordPurposeDTO` | 新增 | purposeType/cityDisplay/recommendReason |
| api dto | `JobDeliveryRecordDetailDTO` | 修改 | 增加 purposes |
| base service | `JobDeliveryRecordServiceImpl` | 修改 | 调 business 填充字段 |
| business | `DeliveryRecordPurposeBusiness` | 新增 | 跨域取意向 + 截断规则 |
| repository/dao | `UserRecommendPurposeDAO` | 复用 | list(userId, purposeTypes) |
| converter | `DeliveryRecordPurposeServiceConverter` | 新增 | BO→DTO |
| config | `DeliveryPurposeProperties` | 新增 | 展示条数上限（示例） |

## 5. 验收标准
### AC1 有意向
- WHEN 用户存在有效推荐求职意向
- THEN 响应 `purposes` 非空，含职位类型 / 城市 / 推荐理由展示字段

### AC2 超过上限
- WHEN 有效意向数超过配置上限 N
- THEN 按推荐优先级只返回前 N 条（N 未配置时默认 8）

### AC3 无意向
- WHEN 用户没有有效意向
- THEN `purposes` 为空列表，其他详情字段不受影响

### AC4 无效意向
- WHEN 意向 state 无效
- THEN 不返回该条意向

## 6. 数据与契约
- 表/字段变更：无
- 接口契约变更：`JobDeliveryRecordDetailDTO` 新增字段（向后兼容）
- 兼容性：老调用方忽略新字段

## 7. 开放问题
| # | 问题 | 建议答案 | 影响 | 状态 |
|---|---|---|---|---|
| Q1 | 配置上限为 0 或负数？ | 视为非法，回退默认 8 | 决定截断分支兜底 | 已确认 |

## 8. 风险与依赖
- 上下游：hero / 前端需读取新字段，可先发布 base
- 回滚：删除字段读取即可，无数据变更
```

### 3.2 plan.md 示例

```markdown
# delivery-record-purpose-display 技术方案

## 1. 方案摘要
在投递详情组装时，通过新增的 `DeliveryRecordPurposeBusiness` 跨域调用
`UserRecommendPurposeBusiness.listUserRecommendPurpose` 取有效意向并按上限截断，
结果经 converter 转为 `DeliveryRecordPurposeDTO` 塞进详情响应。规则集中在 business，
DAO 复用既有查询，service 只做编排。

## 2. 接口契约变化
- 新增 `DeliveryRecordPurposeDTO`：`purposeType`、`cityDisplay`、`recommendReason`
- `JobDeliveryRecordDetailDTO` 增加 `purposes` 字段，使用新的 `@ThriftField` 序号

## 3. 数据模型变化
无 DDL，复用 `user_recommend_purpose`：只读、按 userId 与既有索引查询，行数与执行计划已在 `requirement.md` 取证。
新增列或索引本次不涉及；若后续需要加列/加索引，先出草案交研发确认，确认后由 DBA 执行。

## 4. 分层落点
| 层 | 文件 | 改动 | 说明 |
|---|---|---|---|
| api dto | `DeliveryRecordPurposeDTO` | 新增 | 3 个字段 |
| api dto | `JobDeliveryRecordDetailDTO` | 修改 | 增加 purposes |
| service | `JobDeliveryRecordServiceImpl` | 修改 | 调用 business |
| business | `DeliveryRecordPurposeBusiness` | 新增 | 截断规则 |
| dao | `UserRecommendPurposeDAO` | 复用 | list 返回 BO |
| converter | `DeliveryRecordPurposeServiceConverter` | 新增 | BO→DTO |
| config | `DeliveryPurposeProperties` | 新增 | 上限配置（示例） |

## 5. 关键决策
| # | 决策点 | 结论 | 理由 | 拒绝的方案 |
|---|---|---|---|---|
| D1 | 接口契约 | 详情响应加字段，不新建接口 | 兼容老调用方 | 独立接口（前端改两处） |
| D2 | 数据模型 | 无 DDL，复用现表 | 字段已存在 | 新增冗余表（维护成本高） |
| D3 | 事务边界 | 只读，无事务 | 查询场景 | — |
| D4 | 并发/幂等 | 不涉及 | 只读 | — |
| D5 | 分层落点 | 规则在 business，跨域调对方 business 不调对方 DAO | 规则集中、守跨域边界 | 写在 service（难维护） |
| D6 | 外部集成 | 不涉及 | — | — |
| D7 | 配置 | 上限放 base `autoconfigure/DeliveryPurposeProperties`（`@ConfigurationProperties(prefix = "zhaopin.jobhunt.delivery-purpose")`，仿 `EncryptProperties` 绑定模式；供给 namespace 按工程画像现场取证） | 与现有属性绑定同模式 | 硬编码 |
| D8 | MQ/定时任务 | 不涉及 | — | — |
| D9 | 兼容与发布 | 先发 base，再发 hero / 前端 | 字段向后兼容 | 同时发（回滚困难） |
| D10 | 可观测性/安全 | 无意向时 debug 日志；沿用投递详情权限 | 便于排查，无新增入口 | 无日志 |

## 6. 任务清单
### 契约层
- [ ] 1.1 新增 `DeliveryRecordPurposeDTO`（purposeType、cityDisplay、recommendReason）→ AC1
- [ ] 1.2 `JobDeliveryRecordDetailDTO` 增加 `@ThriftField(n) purposes`
- [ ] 1.3 确认新字段序号不与已有冲突

### 数据层
- [ ] 2.1 确认 `UserRecommendPurposeDAO.list(userId, purposeTypes)` 覆盖本次查询，不新增 SQL → AC1/AC4
- [ ] 2.2 返回 BO，不返回 Model

### 转换层
- [ ] 3.1 `DeliveryRecordPurposeServiceConverter` 增加 BO→DTO 映射
- [ ] 3.2 空值 / 空列表映射正确 → AC3

### 业务层
- [ ] 4.1 新增 `DeliveryRecordPurposeBusiness.resolve(userId)` 调 `UserRecommendPurposeBusiness` → AC1
- [ ] 4.2 实现有效过滤 / 优先级排序 / 上限截断分支 → AC1–AC4
- [ ] 4.3 读取 `DeliveryPurposeProperties.maxDisplayCount`（默认 8，非法值回退）→ AC2

### 服务层
- [ ] 5.1 `JobDeliveryRecordServiceImpl` 详情方法调 business 并填充 `purposes`
- [ ] 5.2 不写业务规则、不注入 DAO

### 配置
- [ ] 6.1 `DeliveryPurposeProperties` 增加 `maxDisplayCount`（默认 8），并登记 `dev / qa / pre / prod` 四环境取值交真人确认（值的录入与发布都由真人做，AI 不自动配置）
- [ ] 6.2 配置缺失 / 非法时回退默认值

### 编译验证
- [ ] 7.1 `./gradlew :base:compileJava`
- [ ] 7.2 分层自查 + 验收追溯
```

---

## 4. 验收标准写法对比

| 不合格 | 合格 |
|---|---|
| 系统正常工作 | WHEN 传入合法 FooRequest，THEN 返回成功且数据落库 |
| 重复请求不会重复 | WHEN 相同业务键重复提交，THEN 只写入一条并返回已有记录 |
| 外部失败有兜底 | WHEN 三方超时，THEN 主流程成功并记录 error 日志 |
| 配置生效 | WHEN 开关为 false，THEN 走老逻辑且响应与改造前一致 |

---

## 5. verify.md

直接使用同目录的 `04-verify.md` 第 6 节的模板。

---

## 6. 一页纸检查表

```markdown
[ ] 需求已转译为可验证行为
[ ] 实体名与代码/现有文档一致
[ ] 现状链路画清
[ ] requirement.md 含改动面 + 验收标准 + 开放问题
[ ] plan.md 含方案 + D1–D10 + 任务清单
[ ] 每条验收标准可测
[ ] 任务按层拆分并关联 AC
[ ] 编译通过
[ ] 分层扫描通过
[ ] 验收追溯无 ❌
[ ] verify.md 完成
[ ] 目录已归档 + 长期文档已同步
[ ] MR 引用归档路径
```
