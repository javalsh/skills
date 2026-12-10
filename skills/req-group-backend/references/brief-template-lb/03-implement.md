# 阶段 3：Implement（实施）

> 目标：按 `plan.md` 的任务逐条实现，每完成一组就勾选，不跳层、不越层。
> 门禁：G3 —— 编译通过、`plan.md` 任务全部勾选。

**开工前**：完整读一遍 `docs/changes/<id>/requirement.md` 和 `plan.md`，并核对 brief 的「工程画像」已填。
设计里没写清的点先回到 G2 补齐，不要边写边猜。

**套用方式**：本手册的层序、命令、注解与代码样例来自 java-a-jobhunt-base（求职侠），只作"该写到什么颗粒度"的示范。
换工程时：层序与目录取自该仓库工程画像的分层约定，编译 / 测试 / 启动命令取自画像，写法取自画像登记的开发规范（Java `zhaopin-java-rules`、Node BFF `zhaopin-node-bff-rules`、Web `zhaopin-web-rules`）与本仓同域参考实现；画像与本手册冲突时以画像为准。

**改动落点检查**：动手前确认当前分支是 brief「分支约定」建出的 `feature/dev/<yyyyMMdd>_<id>`；不在需求分支上先按约定创建，不在主干直接改。

---

## 1. 实施顺序

自底向上，保证每一步都能编译（下面 9 步为样例层序，实际按工程画像替换）：

```
0. 从 plan.md 分层落点表抄出「落点对照表」（决策项 / 方案出处 / 指定落点，实现落点后补）
1. api 契约（Request / DTO / Service 接口）
2. repository/model（表结构变更时）
3. repository/mapper（通用 Mapper + @Select 自定义 SQL）
4. converter（Model↔BO、BO↔DTO/Request）
5. repository/dao
6. business
7. base/service 实现
8. autoconfigure / third / MQ / schedule
9. 勾选 plan.md 任务 + 自检
```

> 第 0 步不是形式：写码时每碰到「这个 key / 字段 / 类放在哪」，答案取自这张表，不取自「工程里最常见的写法」。verify 阶段按 `04-verify.md` §3.5 逐条回填并核对。

每完成 2–3 层跑一次编译（命令取自画像，样例）：

```bash
./gradlew :base:compileJava
```

> 编译兜底：画像没登记编译命令或命令跑不通 → 停下取证补画像（试跑通后回写），不得跳过编译继续写码；编译未跑或未通过不 commit / push。编译抓不到未使用 import，提交前按开发规范自查一遍 import 与死代码。

> 注意：本样例工程没有 Flyway/Liquibase。DDL 脚本在 `base/db/{group,default}/` 新增（命名 `{YYYYMMDD}-{表名驼峰}.sql`），由 DBA / 真人执行，代码侧只保证 Model 与目标库结构一致。
> 迁移工具与 DDL 流程按工程画像登记的方式执行；画像未登记时先停下确认，不假设存在迁移工具。

---

## 2. 分层实现手册

### 2.1 api 契约

> 本小节以 Thrift 为例（`@ThriftStruct` / `@ThriftField(n)` 序号规则）；HTTP / REST、gRPC、Node BFF 等工程按画像登记的契约写法替换——注解与序号换成对应的字段兼容与版本策略，「只用新序号、不复用不重排」这条兼容性原则通用，具体机制不照抄。

**Request**（`api/.../dto/<domain>/`，Request 与 DTO 同包）

```java
@Getter
@Setter
@ToString
@ThriftStruct
public class SaveFooRequest {

    @ThriftField(1)
    @NotNull(message = "用户ID不能为空")
    @Positive
    private Long userId;

    @ThriftField(2)
    @NotBlank(message = "备注不能为空")
    @Size(max = 200, message = "备注不能超过200字")
    private String remark;

    @ThriftField(3)
    private List<String> jobNumbers;
}
```

**DTO**（`api/.../dto/<domain>/`）

```java
@Getter
@Setter
@ToString
@ThriftStruct
public class FooDTO {

    @ThriftField(1)
    private Long id;

    @ThriftField(2)
    private Integer status;

    @ThriftField(3)
    private Long createTime;   // epoch millis
}
```

**Service 接口**

```java
@ThriftInterface
public interface FooService {

    SaveFooDTO save(@Valid @NotNull SaveFooRequest request);

    DeleteFooDTO delete(@Valid @NotNull DeleteFooRequest request);
}
```

约定与红线：

- `@ThriftStruct` + `@ThriftField(n)` 必填；`n` 唯一、稳定，**新增字段只能用新序号，禁止复用/重排**。
- 校验注解写字段上（`jakarta.validation`）：`@NotNull`、`@NotBlank`、`@Size`、`@Min`、`@Max`、`@Positive`。
- 接口入出参一律封装类型 `Long` / `Integer` / `Boolean`，禁用 `long` / `int` / `boolean`。
- 时间字段用 `Long`（epoch millis）；金额用 `BigDecimal`。
- 枚举字段直接用枚举类型（Thrift 需确认序列化支持），否则用 `Integer` + 注释合法值。
- 接口动词主推 `save / get / list / count / delete`；出参按动词前缀封装（`SaveXxxDTO` / `GetXxxDTO` 等），禁止 `XxxResultDTO` 形态；分页 / 游标跟随同域现状（样例工程未检索到统一分页基类）。
- 不把内部 BO / Model 暴露到 api 模块。
- 破坏性变更（删字段、改类型、改语义）必须在 `plan.md` 的接口契约变化里说明，并同步上下游。

### 2.2 Model 与 Mapper

> 前提：表结构与索引已由研发确认（见 brief「数据模型设计」），DDL 已由 DBA / 工单执行或已排期；下面的生成方式属样例工程，换工程时按工程画像登记的 ORM / 迁移方式执行。

表结构变更优先用 MyBatis Generator：

```bash
# 1) 在 base/src/main/resources/generatorConfig.xml 中放开目标表
# 2) 执行生成（公司 build-tool 插件任务）
./gradlew :base:mybatisGenerator
# 3) diff 生成物，保留手写自定义 SQL
```

生成后逐项检查：

- `@Table(name = "public.xxx")`、`@Column`、`@Id`、`@GeneratedValue` 是否正确。
- 时间字段是否为 `Instant`；JSONB 列是否为 `PGJsonObject`。
- 自定义 `@Select` SQL 的列清单是否包含新字段。
- tk.mybatis `Example` 查询是否覆盖新字段。
- 是否覆盖了手写方法（有自定义 SQL 时不要全量生成）。

手写 SQL（`XxxCustomMapper` 的 `@Select` 注解）约束：

- 参数用 `#{}`，禁止 `${}`（除非是经过白名单校验的动态列名）。
- 避免 `select *`，显式列名。
- 大列表查询加 `limit` 或分页；`IN` 列表建议 ≤ 500。
- 排序字段必须受控，不能直接拼接前端入参。

### 2.3 Converter

**Model ↔ BO**（`XxxConverter`，两侧时间都用 `Instant`，JSONB 显式转换）

```java
@Mapper(componentModel = "spring",
        unmappedTargetPolicy = ReportingPolicy.IGNORE)
public interface FooConverter {

    FooBO convertToFooBO(FooInfo model);

    FooInfo convertToFooInfo(FooBO bo);

    // PGJsonObject ↔ 结构化 BO 用 default 方法显式解析 / 序列化，解析失败兜底
}
```

**BO ↔ DTO/Request**（`XxxServiceConverter`，DTO 时间是 `Long` 毫秒时间戳）

```java
@Mapper(componentModel = "spring", imports = {Instant.class},
        unmappedTargetPolicy = ReportingPolicy.IGNORE)
public interface FooServiceConverter {

    FooBO convertToFooBO(SaveFooRequest request);

    @Mapping(target = "createTime",
        expression = "java(null == bo.getCreateTime() ? null : bo.getCreateTime().toEpochMilli())")
    FooDTO convertToFooDTO(FooBO bo);

    List<FooDTO> convertToFooDTOList(List<FooBO> boList);
}
```

约定：

- 时间、枚举、JSON（`PGJsonObject`）字段必须显式映射。
- `unmappedTargetPolicy = IGNORE` 会静默丢字段，新增字段后必须回归检查转换映射。
- 禁止 `BeanUtils.copyProperties`；禁止在 business 手写 set 拷贝。

### 2.4 DAO

```java
@Slf4j
@Repository
@RouterForGroupDefault
public class FooDAO {

    @Autowired
    private FooInfoMapper fooInfoMapper;

    @Autowired
    private FooConverter fooConverter;

    public Optional<FooBO> queryById(Long id) {
        Example example = new Example(FooInfo.class);
        example.createCriteria().andEqualTo("id", id);
        List<FooInfo> list = fooInfoMapper.selectByExample(example);
        return list.isEmpty() ? Optional.empty()
            : Optional.of(fooConverter.convertToFooBO(list.get(0)));
    }

    public FooBO insert(FooBO bo) {
        FooInfo entity = fooConverter.convertToFooInfo(bo);
        entity.setCreateTime(Instant.now());
        fooInfoMapper.insertSelective(entity);
        return fooConverter.convertToFooBO(entity);
    }

    public void updateById(FooBO bo) {
        FooInfo entity = fooConverter.convertToFooInfo(bo);
        entity.setCreateTime(null);           // 不覆盖创建时间
        entity.setModifiedTime(Instant.now());
        fooInfoMapper.updateByPrimaryKeySelective(entity);
    }
}
```

约定与红线：

- 方法签名只出现 BO / Model / 基本类型 / 集合（按画像的实体使用范围表），不出现 DTO / Example / Mapper。
- 分库表的路由注解与首参约定跟随同域 DAO（`@RouterForGroupUser` 首参 userId / `@RouterForGroup` 首参 rootOrgId）。
- 分页 / 游标跟随同域现状；样例工程未使用 PageHelper，不引入画像未登记的分页组件。
- 更新默认 `updateByPrimaryKeySelective`；需要把字段置 null 时用 `updateByExampleSelective` 显式处理。
- 批量写要评估行数；超过几千行考虑分批。
- 不在 DAO 里抛业务异常，查不到返回 `null` / `Optional.empty()` / 空集合。

### 2.5 Business

```java
@Slf4j
@Service
public class FooBusiness {

    @Autowired
    private FooDAO fooDAO;

    @Autowired
    private BarBusiness barBusiness;

    @Autowired
    private ThirdNotifyBusiness thirdNotifyBusiness;

    @Transactional(rollbackFor = Exception.class)
    public FooBO save(FooBO bo) {
        // 1. 幂等：业务唯一键 / 状态前置判断
        Optional<FooBO> existing = fooDAO.queryByBizKey(bo.getBizKey());
        if (existing.isPresent()) {
            return existing.get();
        }

        // 2. 业务规则
        if (!FooConstant.canSave(bo.getState())) {
            throw new FooException(
                CommonExceptionCodeEnum.PARAMETER_INVALID.getCode(),
                "当前状态不允许保存");
        }

        // 3. 落库
        FooBO saved = fooDAO.insert(bo);

        // 4. 跨域编排（事务内只做必要的强一致操作）
        barBusiness.onFooSaved(saved);

        // 5. 外部通知：失败不影响主流程（third 内部已兜底）
        thirdNotifyBusiness.notifySaved(saved.getId());
        return saved;
    }
}
```

约定：

- 入参/出参只用 BO；不出现 `Request`/`DTO`/`Mapper`/`Example`（Model 引用按画像实体使用范围表，新代码不扩散存量历史写法）。
- 写操作加 `@Transactional(rollbackFor = Exception.class)`；只读不加。
- 业务异常用领域异常 `XxxException`（api 模块 `exception/<domain>/`）+ `XxxExceptionCodeEnum` / `CommonExceptionCodeEnum`，不自造错误码。
- "正常查不到"返回 `null`/`Optional`/空集合，不抛异常。
- 跨域调对方 `business`；外部调用调 `third/business`。
- 外部调用尽量不要放在事务内；必须放时评估超时，或使用 `TransactionSynchronization.afterCommit`。
- 并发控制按场景选择：唯一索引、状态机 CAS、分布式锁（跟随工程现状，不引入画像未登记的组件）。
- 关键日志带业务键：`log.info("saveFoo done, bizKey={}, id={}", ..., ...)`。

### 2.6 Service 实现

```java
@Slf4j
@Service
@Validated
@ThriftService(group = "a", service = "foo")
public class FooServiceImpl implements FooService {

    @Autowired
    private FooBusiness fooBusiness;

    @Autowired
    private FooServiceConverter fooServiceConverter;

    @Override
    public SaveFooDTO save(SaveFooRequest request) {
        FooBO saved = fooBusiness.save(fooServiceConverter.convertToFooBO(request));
        return fooServiceConverter.convertToSaveFooDTO(saved);
    }
}
```

红线：

- 不注入 DAO / Mapper / Model。
- 不写业务规则、不循环调用 DAO、不加事务。
- 不 catch 业务异常。
- `@ThriftService` 的 `service` / `group` 与同域现有接口一致（样例工程 base 注册在 `group = "a"`）。

### 2.7 third：外部集成

```java
@Slf4j
@Service
public class ThirdNotifyBusiness {

    @Setter
    @ThriftReference(group = "plat", version = "1.0.0")
    private NotifyService notifyService;   // 外部 Thrift 服务（样例）

    @Autowired
    private ThirdNotifyConverter thirdNotifyConverter;

    /** 正常语义：失败翻译为业务异常，调用方感知 */
    public void notify(FooBO bo) {
        try {
            doNotify(bo);
        } catch (Exception e) {
            throw new FooException(
                CommonExceptionCodeEnum.SYSTEM_ERROR.getCode(), "外部通知失败");
        }
    }

    /** 降级语义：失败仅日志，返回 false */
    public boolean notifyWithFallback(FooBO bo) {
        try {
            doNotify(bo);
            return true;
        } catch (Exception e) {
            log.error("notifyWithFallback error, id={}", bo.getId(), e);
            return false;
        }
    }

    private void doNotify(FooBO bo) {
        // 读取配置 → 组装请求 BO → HTTP/RPC → 解析响应 → 三方 DTO 转 BO
    }
}
```

约定：

- 请求/响应 BO 放 `third/bo/<system>/`，转换在 `third/converter/<system>/`。
- 超时、重试、鉴权配置从工程画像 namespace 清单里承载外部地址 / 外部调用的配置类读取（样例工程 hero 侧是 `XxxProperties` / `ApolloBusinessJsonConfiguration`，换工程按清单实际类名），不硬编码成代码常量。
- 远端业务异常（如 `NotExistException`）在 third 内捕获并转为 `Optional` 或本工程语义异常，不透传到业务层。
- 同一能力需要两种失败语义时，提供两个方法，不能在一个方法里又抛又吞。
- 日志记录业务键、耗时、响应码；**禁止打印 token、手机号、身份证、完整简历**。

### 2.8 Config

样例工程 base 未检索到 Apollo 配置类；下面是姐妹工程 hero 的属性绑定写法（换工程按画像登记的机制替换）：

```java
// hero: jobhunt/.../autoconfigure/FooProperties.java
@Data
@Component
@ConfigurationProperties(prefix = "zhaopin.foo")
public class FooProperties {

    /** 通知开关；关闭时走老逻辑。字段初始值即默认值。 */
    private boolean notifyEnabled;

    /** 简历更新时效门槛，单位分钟。 */
    private int notifyThresholdMinutes = 30 * 24 * 60;
}
```

JSON 类配置走统一读取器（hero 样例）：

```java
// 业务侧注入 ApolloBusinessJsonConfiguration（@ApolloConfig("jobhunt-hero-business")）
Optional<FooNotifyConfigBO> config =
    businessJsonConfiguration.getJson("foo.notify.config", FooNotifyConfigBO.class);
// 配置不存在 / 解析失败返回空，调用方按默认行为兜底
```

约定：

- namespace 选择：**先按 `plan.md` 指定的命名空间与配置类**，且两者都取自工程画像的 namespace 清单（② 用枚举命令拿全量，样例：`rg -n '@ApolloConfig|@EnableApolloConfig' -g '*.java'` 与 `rg -n '@ConfigurationProperties\(' -g '*.java'`，注解值 / prefix 即定位坐标、所在类即读取方）。方案没指定时才在这张清单里按语义挑最贴的；工程惯例（样例：hero 业务 JSON `jobhunt-hero-business`、属性按 `zhaopin.*` prefix 绑定）只是缺省参考，每个工程差很多，样例类名不作别的工程的依据。动手前 grep 确认指定配置类存在、注解确实是那个 namespace，不按 `base/env/*/application-replace.yml` 这类环境配置文件推断。清单里没有合适的 namespace → 先补清单并改 `plan.md`、群内说明，再落代码。
- 读取写法跟随画像登记的机制（样例工程是 `@ConfigurationProperties` 绑定 + `@ApolloConfig` JSON 读取器，热刷新由 `ApolloAutoConfiguration` 监听器触发）；namespace 多、类多不是改用 `ConfigService.getConfig("ns")` 编程式读取的理由——编程式读不到绑定的默认值与类型约束，热更新与缺失兜底都要自己写，只在「namespace 不固定的通用配置下发」这类确有需求的场景用，且先写进 `plan.md` 让真人知情。
- 配置记录写全：配置中心的应用与配置分组、key、**`dev / qa / pre / prod` 逐环境取值**（这次不配的环境写依据）、是否热更新、真人确认人与确认时间。
- **本步不碰配置中心**：实施阶段只写代码 + 配置登记表；**不写草稿也不发布**——录入值与发布生效都由真人在配置中心执行，AI 只在事后只读核对实际生效值。要真人动手时逐环境写清「应用 / 配置分组 / 环境 / key / 目标值」；只有真人当次明确点名"代写某个 key"才代写草稿，写完如实报「草稿已改、尚未发布」，绝不把「草稿已改」当成「已生效」回报（见 brief「配置变更」）。
- 配置只由后端读取：前端要用的配置值经接口字段下发（并入现有 DTO 或新增只读接口），不把 namespace / key / 配置原文写进前端代码或接口文档；准入与合法性判断后端按配置再校验一次，不信任前端传回的配置标志。**下发与校验读同一处**：给前端下发配置的接口和后端做准入校验的读取处必须是同一 应用 / 配置分组 / 环境，两路不同源就会出现「前端 enum 字典有数据、后端读不到」——各测各的都正常，合起来不成立。历史代码里已有的前端直读保持原样，新写的地方不沿用。
- 所有配置项必须有默认值（`@Value` 默认值 / `@ConfigurationProperties` 字段初始值）。
- 复杂 JSON 配 `XxxConfigBO` + 容错解析。
- 开关关闭时必须走老逻辑，并在设计里写明。

### 2.9 MQ

Pulsar 消费（姐妹工程 hero 样例，`jobhunt/.../pulsar/consumer/`）：

```java
@Slf4j
@Component
@ConsumerId("fooConsumer")
public class FooEventConsumer implements EventProcessor<FooEventBO> {

    @Autowired
    private FooBusiness fooBusiness;

    @Override
    public void process(FooEventBO event) {
        log.info("FooEventConsumer receive event={}", JSON.toJSONString(event));
        try {
            // 1. 幂等判断（业务唯一键 / 状态）
            // 2. 调 business
            fooBusiness.handle(event);
        } catch (Exception e) {
            log.error("FooEventConsumer process failed, event={}", JSON.toJSONString(event), e);
        }
    }
}
```

Pulsar 生产（base 样例）：注入 `PulsarProducer`（参考 `LandingReservationBusiness` 的短信通知 producer），topic 与序列化按 `application-pulsar.yml` 及同域现状。其他 MQ（RabbitMQ 等）按画像登记的组件与写法替换，幂等与兜底要求不变。

红线：

- 不能假设消息只消费一次；必须幂等。
- 消息体只放 ID + 必要字段，消费方回查（半瘦事件）。
- 消费失败不能无限重试打爆下游；明确重试次数/死信策略。

### 2.10 Schedule

xxl-job 任务（姐妹工程 hero 样例，`jobhunt/.../job/`）：

```java
@Slf4j
@Component
@JobHandler("fooJob")
public class FooJob extends IJobHandler {

    @Autowired
    private FooBusiness fooBusiness;

    @Override
    public ReturnT<String> execute(String param) {
        XxlJobLogger.log("FooJob start, param=" + param);
        FooJobBO jobBO = StringUtils.isBlank(param)
            ? new FooJobBO()
            : JSON.parseObject(param, FooJobBO.class);
        fooBusiness.runFooJob(jobBO);
        return ReturnT.SUCCESS;
    }
}
```

红线：

- 任务只做参数解析 + 调 business；业务逻辑在 business。
- 支持 `minId/maxId/beginTime/endTime` 等断点参数，避免全表扫描。
- 分页处理，单次批量受控；可重复执行（幂等）。
- 打印 taskId、处理范围、处理条数、耗时。

### 2.11 单测（本版不要求）

本版只要求编译通过，不要求写单测或运行定向测试。需要补测试时，参考工程现有测试写法（见 `00-codebase-map.md` 的测试章节）。

---

## 3. 变更类型 SOP

### 3.1 新增只读接口

1. `api`: `XxxRequest`（含分页 / 游标参数，跟随同域现状）、`XxxDTO`、`XxxService` 方法。
2. `base/service`: 实现，Request→BO→business→DTO。
3. `business`: 查询方法，组装 BO。
4. `repository`: DAO 查询；必要时新增 Mapper 自定义 `@Select` SQL。
5. `converter`: ServiceConverter 映射。
6. 不做：事务、幂等、外部通知。

### 3.2 新增写流程

1. 明确事务边界、幂等键、并发控制（design D3/D4）。
2. `api`: Request/DTO/Service。
3. `model/mapper`: 如需新表/字段。
4. `converter`: 双向映射。
5. `DAO`: insert/update/状态查询。
6. `business`: 规则校验 → 幂等 → 落库 → 跨域 → 外部通知；加事务。
7. `service`: 薄实现。

### 3.3 新增表/字段

0. **前置确认**：`plan.md` 的表 / 列 / 索引草案已有研发确认记录（确认人 + 时间，见 brief「数据模型设计」）。未确认时跳过本节，把任务标「阻塞」并升级真人，不自行定表开工。
1. DDL（DBA 工单）：表、列、默认值、非空、索引、注释——按确认稿原样提交，实施中想调整列或索引要回到 ② 重新确认；脚本落 `base/db/{group,default}/{YYYYMMDD}-{表名驼峰}.sql`。
2. Generator 生成 Model/Mapper，diff 保留手写 SQL。
3. 检查自定义 SQL 列清单、Example 查询覆盖。
4. Converter 增加显式映射。
5. BO/DTO/Request 增加字段。
6. 关联既有表：核对本次每条 SQL 的索引命中（`EXPLAIN` 或 DBA 结论），确认没引入全表扫、深分页、跨库 join。
7. 历史数据：默认值/回填方案（design D2）。

### 3.4 外部系统集成

1. `third/bo/<system>/`: 请求/响应 BO。
2. `third/business/ThirdXxxBusiness`: 调用 + 转换 + 异常翻译 + 超时。
3. `autoconfigure`: URL/开关配置（默认值）。
4. `business`: 调 third，决定正常/降级语义。
5. design 写清：超时、重试、降级、敏感信息。

### 3.5 MQ 消费

1. 确认队列/topic、消息体、生产方。
2. Consumer 解析 + 幂等 + 调 business。
3. 幂等方案：唯一键/去重表/状态机。
4. ack/nack 策略、重试上限、死信。

### 3.6 定时任务

1. `job/XxxJob`（hero 样例目录）: 参数解析 + business 调用。
2. `business`: 分页/批量处理，幂等。
3. xxl-job 配置：cron、路由、阻塞策略、超时。

### 3.7 纯配置/开关

1. 在 `plan.md` 指定的命名空间与配置类里增加 key（带默认值），该类必须来自工程画像的 namespace 清单——样例：方案写 `jobhunt-hero-business` + `ApolloBusinessJsonConfiguration` 就用该读取器读新 key，属性开关就进对应 `XxxProperties`，不是顺手塞进清单里那个「看着最常用」的类。方案没指定时才在清单内按语义选，并把「放在哪个 namespace / 类」写进 `verify.md`。
2. business 读取开关，关闭走老逻辑。
3. 不需要 api/DDL/Mapper 改动。
4. 自测时确认读到的是新 key 的真值而不是默认值：默认值命中说明读错命名空间或配置没发布，两种结论不同，先在 2 条里核对代码位置；判定为「没发布」时群内 @ + DING 真人**在缺的那个环境**发布，不自行发布、也不靠默认值绕过。
5. 交付物带 `dev / qa / pre / prod` 四环境清单（环境 / 分组 → key → 值 → 本次是否配置 + 待真人录入 / 待真人发布的环境），群内 @ 真人确认值并由真人动手录入与发布，确认人 / 时间写进 `verify.md` 与 05-测试与上线「上线清单」。

---

## 4. 编码约束

> 本节是从 java-a-jobhunt-base（求职侠）与 `zhaopin-java-rules` 提炼的高频约束，属**兜底清单**：
> 动手前先读工程画像登记的开发规范（Java `zhaopin-java-rules`、Node BFF `zhaopin-node-bff-rules`、Web `zhaopin-web-rules`）与本仓库 `AGENTS.md` / `.qoder/rules`，规范与本节冲突时以规范与本仓既有代码模式为准。

### 4.1 命名

- 类名、方法名、变量名用英文驼峰，**禁用下划线**；业务术语与 `glossary.md` 一致。
- 布尔字段用 `hasXxx` / `isXxx` / `enableXxx`，避免 `status` 二义性；数据库 boolean 字段不加 `is_` 前缀。
- 数据对象不加 `DO` 后缀；集合字段用复数。
- 常量放 `constant/`，不要散落魔法值。

### 4.2 空值与集合

- 查询列表返回空集合而不是 `null`（对上层更友好）；单对象查不到返回 `null`。
- 入参集合判空用 `CollectionUtils.isEmpty`。
- 字符串判空用 `StringUtils.isBlank`。

### 4.3 异常

- 业务异常用领域异常 `XxxException` + `XxxExceptionCodeEnum` / `CommonExceptionCodeEnum`；不要吞异常。
- 外部异常在 third 层翻译；business 只处理业务语义。
- 日志打 error 必须带异常对象和业务键。

### 4.4 批量与性能

- `IN` 查询列表 ≤ 500；超过则分批。
- 循环内不查库（N+1）；先批量查再内存匹配。
- 大导出/大任务分页处理，避免一次性加载。
- 事务内不做耗时外部调用。

### 4.5 安全

- SQL 参数化，禁止拼接。
- 权限校验在 service 或拦截器，越权校验在 business。
- 敏感字段脱敏后再打日志/返回。
- 外部 URL/token 从配置读取，不硬编码。

### 4.6 代码风格

- 跟随所在包现有风格（注入方式、日志、注释）。
- 注释只写"为什么"，不写"做了什么"。
- 不修改文件头的自动生成区块。
- 不引入新依赖，除非 `plan.md` 里已论证。

---

## 5. plan.md 纪律

- 每完成一条立即勾选 `[x]`，不要最后一次性勾。
- 实施中发现设计偏差：
  1. 暂停；
  2. 更新 `plan.md` 的决策或任务范围；
  3. 群内 @ 真人说明偏差和原因（不在 IDE 界面问人，见 brief「真人确认的触达方式」）；
  4. 再继续。
- 不要为了"勾完任务"而跳过分层检查。

---

## 6. G3 自检

- [ ] 画像登记的编译命令通过（样例 `./gradlew :base:compileJava`）
- [ ] 编译是完成前提：最后一遍改动后重新编译通过，未跑或未通过不勾完成、不进入下一组
- [ ] 改动落在需求分支 `feature/dev/<yyyyMMdd>_<id>`，未在主干提交
- [ ] 没有跨层调用（service 不碰 DAO，business 不碰 DTO/Model）——层名按画像替换
- [ ] 写法符合画像登记的开发规范（无未解释偏差）
- [ ] 时间字段 Model `Instant` / DTO `Long`（BO 按画像约定），转换显式
- [ ] 写操作有事务，读操作没有多余事务
- [ ] 幂等/并发方案已落地
- [ ] 外部调用在 third，失败语义明确
- [ ] 新配置有默认值
- [ ] 日志包含业务键，无敏感信息
- [ ] 影响点清单已发群并经后端真人确认（未确认不 commit / push）
- [ ] MR 提至 `pre`，等待人工通过（AI 不 merge、不替真人点 approve）
- [ ] `plan.md` 全部勾选
