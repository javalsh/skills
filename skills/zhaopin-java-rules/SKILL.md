---
name: zhaopin-java-rules
description: 智联Java开发规范
---

这是一份智联Java开发规范的总结，用于给开发过程提供指导。

## 一、模块内分层

### 1.1 包结构标配

工程通常都使用Gradle管理，一个工程内可能存在多个Gradle SubProject。
每个SubProject的代码路径下统一采用如下结构：

```
<module>/
├── service/        对外契约：RPC 接口实现，DTO ↔ BO 转换
├── business/       对内契约：跨模块 SPI，承载实际业务逻辑
├── bo/             业务对象（贫血 BO）；状态枚举内置状态机
├── repository/     持久化：DAO + model + mapper（模块私域）
├── converter/      转换器：DTO↔BO（serviceConverter）、BO↔持久化模型（converter）
├── event/          领域事件载荷类
├── constant/       常量、状态枚举
├── exception/      模块业务异常（继承服务级基类异常）
├── autoconfigure/  Spring 自动装配（按需）
└── util/           模块内工具
```

如果一个SubProject中存在多个业务模块，可以使用 Spring Modulith Module 对业务模块进行隔离，即在SubProject的代码路径下，存在多个目录表示各个业务模块。每个业务模块内部的结构，和上述结构一致。

### 1.2 各层契约

| 层 | 调用方 | 入参/出参 | 失败语义 | 事务 |
|----|--------|-----------|----------|------|
| **service** | 外部进程（前端、其他微服务） | DTO | 业务异常自然透出，由 RPC 框架序列化为客户端错误码 | 不开启事务 |
| **business** | 同进程其他模块的 business / 本模块 service | BO；"无"用 `Optional<T>` | 业务规则违反抛业务异常；查不到不抛 | `@Transactional` |
| **repository** | 仅本模块 business | **BO**（持久化模型严格不出本层） | `DataAccessException` 自然抛出 | 由 business 控制 |

### 1.3 红线

- ❌ service 直调 repository（必须经过 business）
- ❌ 跨模块直调对方 repository
- ❌ 跨模块共享聚合根写权限（写只能由所属模块发起）
- ❌ business 方法签名出现 DTO 类型
- ❌ repository 方法签名出现持久化模型 / Mapper 类型（入参 / 出参一律 BO，持久化模型严格不出 repository 包）
- ❌ BO 上挂 Spring 注解或持久化注解
- ❌ business 用业务异常表达"查不到"（必须用 Optional / 空集合）
- ❌ business / service 直接给持久化模型的时间审计字段赋值（必须经 Repository 层 `changeTimeForInsert` / `changeTimeForUpdate` 收口，详见 §4.4）

### 1.4 Converter 实现约定

**强制规范**：模块内 `converter/` 包下的转换器统一使用 [MapStruct](https://mapstruct.org/) 在编译期生成实现，并统一由 Spring 容器管理（开启 `defaultComponentModel=spring`），**禁止**手写反射 / `BeanUtils.copy` / 逐字段 setter 拷贝。

#### 职责隔离

| 层级 | 转换方向 | 类命名 |
|------|---------|--------|
| **service** | DTO ↔ BO | `<Aggregate>ServiceConverter` |
| **repository** | 持久化模型 ↔ BO（**仅在 repository 包内部使用**） | `<Aggregate>Converter` |
| **business** | **不得出现转换** | — |

方法命名统一为 `convertTo<TargetType>`（如 `convertToXxxBO` / `convertToXxx` / `convertToXxxDTO`）。

#### 依赖与编译参数

子工程 `build.gradle` 必须声明：

```groovy
dependencies {
    implementation 'org.mapstruct:mapstruct:1.6.3'
    annotationProcessor 'org.mapstruct:mapstruct-processor:1.6.3'
    // 与 Lombok 协同：让 MapStruct 处理器能识别 Lombok 生成的 getter/setter
    annotationProcessor 'org.projectlombok:lombok-mapstruct-binding:0.2.0'
}

compileJava {
    options.compilerArgs += [
        '-Amapstruct.defaultComponentModel=spring',
        '-Amapstruct.unmappedTargetPolicy=ERROR'
    ]
}
```

#### 两种声明形式

**形式一：`interface`**——无需注入 Bean、无复杂转换逻辑时使用：

```java
@Mapper(componentModel = "spring")
public interface XxxServiceConverter {

    XxxDTO convertToXxxDTO(XxxBO bo);

    XxxBO convertToXxxBO(XxxDTO dto);
}
```

**形式二：`abstract class`**——需要注入 Spring Bean（如 `ObjectMapper` 处理 JSON 列）或共享状态时使用：

```java
@Mapper(componentModel = "spring")
public abstract class XxxConverter {

    @Autowired
    protected ObjectMapper objectMapper;

    @Mapping(target = "tags", source = "tagsJson")
    public abstract XxxBO convertToXxxBO(Xxx source);

    /** 签名 String → List<String> 被 MapStruct 自动选用为 JSON 列的转换器 */
    protected List<String> mapTags(String json) {
        // 容错：空 / 非法 JSON 返回空列表
    }
}
```

#### 常用注解速查

| 场景 | 写法 |
|------|------|
| 字段名不一致 | `@Mapping(target = "x", source = "y")` |
| 忽略字段 | `@Mapping(target = "id", ignore = true)` |
| 常量赋值 | `@Mapping(target = "state", constant = "DRAFT")` |
| 复用其他转换器 | `@Mapper(uses = CommonConverter.class)` |
| 部分更新（仅非空） | `@BeanMapping(nullValuePropertyMappingStrategy = IGNORE)` |
| 转换前后钩子 | `@BeforeMapping` / `@AfterMapping` |
| 自定义类型转换 | 在同一 `@Mapper` 内定义签名匹配的 `default` / `protected` 方法 |

#### 红线

- ❌ converter 类上加 `@Service` / `@Component`（应由 `@Mapper(componentModel = "spring")` 声明交由容器管理）
- ❌ 在 `business/` / `service/` 中手写字段拷贝或使用 `BeanUtils.copyProperties`
- ❌ 跨层混用（Service 层 converter 出现持久化模型、Repository 层 converter 出现 DTO）
- ❌ 在 converter 中放置与转换无关的工厂方法（如 `newXxxBO(...)`）——converter 只负责双方对象互转


## 二、跨模块通信

如果使用了 Spring Modulith Module 对业务模块进行分割，则不同业务模块之间的通信，会涉及到以下内容：

### 2.1 同步：调对方 business

跨模块的同步调用统一走对方模块的 `business` 包，不走 `service`（service 是对外的，不是对内的）。

```
moduleA.business.ModuleABusiness
        │
        │  Optional<XxxBO> findXxx(XxxId id)
        ▼
moduleB.business.ModuleBBusiness        ← @NamedInterface("api")
        │
        ▼
moduleB.repository.XxxRepository        ← 模块私域，外部不可见
```

**约束**：
- 暴露给跨模块的 `business` 包用 Spring Modulith `@NamedInterface("api")` 显式标记
- 暴露给跨模块的 `bo` 包同样标记 `@NamedInterface("api")`
- 跨模块入参 / 出参一律 BO，不允许使用持久化模型 / Mapper 类型
- 调用方拿到的 BO 应视为只读快照，不得回写后由对方持久化

### 2.2 异步：领域事件

#### 事件 payload —— 半瘦事件

事件类只包含**聚合 ID + 主要关联 ID + 时间戳**，不包含业务字段快照。订阅方按需回查。

```java
// 范例
public record XxxSubmittedEvent(
    XxxId xxxId,
    YyyId yyyId,
    Instant occurredAt
) { }
```

**判定规则**：
- 必带：聚合根 ID、`occurredAt`
- 可带：与事件主语义相关的不变量 ID（让订阅者免一次回查即可定位主体）
- 不可带：业务文本字段、可变状态字段、计算结果

#### 发布位置 —— Business 层方法末尾

```java
// 范例
@Transactional
public XxxBO submit(SubmitXxxBO bo) {
    // ① 跨模块校验
    // ② 业务规则
    // ③ 落库
    repository.insert(xxx);
    // ④ 事件（方法末尾、显式调用）
    eventPublisher.publishEvent(new XxxSubmittedEvent(...));
    return xxx;
}
```

**禁止**：
- ❌ 在聚合根上累积事件、由 repository 拦截发布
- ❌ 在 service 层发布事件
- ❌ 跨模块同步调用替代事件（破坏单向依赖）

#### 订阅 —— `@ApplicationModuleListener`

```java
@ApplicationModuleListener  // 默认 = AFTER_COMMIT + async + @Transactional
public void on(XxxSubmittedEvent event) {
    // 订阅者在新事务中处理
    // 必要时回查最新状态
}
```

### 2.3 模块依赖矩阵

模块之间的同步与异步依赖以架构图为白名单，**任何不在矩阵上的依赖一律视为违规**。

CI 中通过 Spring Modulith 的 `ApplicationModules.verify()` 守住边界（在 BootstrapTest 中执行）。

---

## 三、聚合根与状态机

### 3.1 贫血 BO 风格

聚合根使用贫血 BO（数据袋）：
- 构造器、getter、setter（或 record）
- **不**承载业务方法（不写 `confirm()` / `cancel()` 这类）
- **不**依赖 Spring 容器、不挂持久化注解

业务编排集中放在 business 层；聚合不变量由 business + 状态枚举 + DB 约束三方守护。

### 3.2 状态机收口在枚举

聚合根的状态字段类型必须是枚举，且状态转移合法性、活跃态判定都收口在该枚举内：

```java
@Getter
public enum XxxStatus {

    STATE_A(1),
    STATE_B(2),
    STATE_C(3);

    /** DB 编码值；持久化映射规范见 §3.3 */
    private final int value;

    XxxStatus(int value) {
        this.value = value;
    }

    /** 转移表：仅活跃态作为 key；终态不在 key 中 */
    private static final Map<XxxStatus, Set<XxxStatus>> TRANSITIONS = Map.of(
        STATE_A, EnumSet.of(STATE_B, STATE_C),
        STATE_B, EnumSet.of(STATE_C)
    );

    public boolean canTransitTo(XxxStatus target) {
        return TRANSITIONS.getOrDefault(this, Set.of()).contains(target);
    }

    /** 非终态即活跃态 */
    public boolean isActive() {
        return TRANSITIONS.containsKey(this);
    }
}
```

Business 在每次状态变更前显式调用 `canTransitTo`：

```java
if (!entity.getStatus().canTransitTo(targetStatus)) {
    throw new IllegalXxxStateException(...);
}
```

### 3.3 枚举的持久化映射

所有需要持久化的枚举统一遵循以下规范：

**枚举侧约束**：

- 必须声明一个 `private final int value` 字段，并通过构造器初始化
- 必须暴露 `int getValue()`（统一用 Lombok `@Getter` 生成，禁止手写）
- `value` 取值规则：按业务声明顺序从 `1` 开始累加；新增成员只允许追加更大的整数值，**禁止复用历史值、禁止跳号、禁止使用 0**
- 命名上保持 `<Aggregate>Status` / `<Concept>Type` / `<Concept>Enum`（见 §六）
- **不**使用 `name()` / `ordinal()` 作为 DB 编码——`ordinal()` 会随成员顺序变化而漂移，`name()` 是字符串语义

**DB 侧约束**：

- 持久化枚举的列类型必须是整型（推荐 `INT`）
- **禁止**使用 `VARCHAR` 存储枚举字符串名称
- 列注释中必须显式列出 `value -> 枚举名` 的映射，便于 DBA 与排障：

```sql
status SMALLINT NOT NULL,  -- 1=STATE_A, 2=STATE_B, 3=STATE_C, ...
```

**最小可持久化枚举范式**（无状态机的纯类型枚举）：

```java
@Getter
public enum XxxType {
    TYPE_A(1),
    TYPE_B(2),
    TYPE_C(3);

    private final int value;

    XxxType(int value) {
        this.value = value;
    }
}
```

**红线**：

- ❌ 持久化枚举不带 `int value` 字段
- ❌ DB 列用 `VARCHAR` 存枚举名
- ❌ 复用 / 跳号 / 重新排列已上线的 `value`
- ❌ 用 `ordinal()` 当 DB 编码

---

## 四、持久化与一致性

### 4.0 持久化模型边界（数据库对象局限于 Repository 层）

**铁律**：持久化模型只在 `repository/` 包内部流通，**绝不出现在 repository 之外的任何方法签名、字段、返回值或局部变量类型上**。

- Repository 方法的**入参和出参一律是 BO**（或 BO 集合 / `Optional<BO>`）
- 持久化模型 ↔ BO 的转换（即 `<Aggregate>Converter`）调用点**收口在 Repository 实现内**
- Business 层**永不感知**持久化模型的存在；从 Business 视角看，Repository 是一个纯 BO 仓储

**最小骨架范例**：

```java
@Repository
@RequiredArgsConstructor
public class XxxDAO {

    private final XxxMapper xxxMapper;
    private final XxxConverter xxxConverter;

    /** 入参 BO；内部转持久化模型后落库；时间字段由 changeTimeForInsert 统一填充；DB 回填的 id 写回 BO */
    public void insert(XxxBO bo) {
        XxxEntity entity = xxxConverter.convertToEntity(bo);
        changeTimeForInsert(entity);
        xxxMapper.insertSelective(entity);
        bo.setId(entity.getId());
    }

    /** 出参 BO；持久化模型不外泄 */
    public Optional<XxxBO> findById(Long id) {
        return Optional.ofNullable(xxxMapper.selectByPrimaryKey(id))
                .map(xxxConverter::convertToXxxBO);
    }

    /** 插入场景统一填充时间字段 */
    private void changeTimeForInsert(XxxEntity entity) {
        Instant now = Instant.now();
        entity.setCreateTime(now);
        entity.setModifiedTime(now);
    }

    /** 更新场景统一刷新 modifiedTime */
    private void changeTimeForUpdate(XxxEntity entity) {
        entity.setModifiedTime(Instant.now());
    }
}
```

**红线**：

- ❌ DAO 公开方法签名出现持久化模型类型
- ❌ Business 层 import `repository.model.*` 或 `repository.mapper.*`
- ❌ 在 Business 中调用持久化模型转换器
- ❌ 把持久化模型作为事件 payload / 跨模块 BO 传递

### 4.1 一事务一聚合根

- 单个 `@Transactional` 方法内只对一个聚合根的根行执行 `INSERT` / `UPDATE`
- 跨聚合写必须经领域事件异步驱动
- 仅做查询的方法可跨聚合，但应使用 `Optional<View>` 只读视图

### 4.2 唯一性约束

| 唯一性类型 | 实现方式 |
|-----------|---------|
| **静态唯一**（手机号、身份证、营业执照号） | 数据库唯一索引 |
| **动态唯一**（活跃态组合唯一） | 部分唯一索引：基于 status 派生的 `is_active` 列 + DB 唯一约束 |
| **业务前置拦截** | Business 层先查再写，DB 兜底捕获 `DuplicateKeyException` 翻译为业务异常 |

### 4.3 并发控制选型准则

同一聚合根的并发修改需选择合适的并发控制手段，准则如下：

| 场景 | 选型 | 原因 |
|------|------|------|
| **单字段状态转移**（仅根据 `status` 判定合法性，只改 `status` + 附属字段） | **条件 UPDATE**：`UPDATE ... SET status=? WHERE id=? AND status=?`，根据 affected rows 判断是否成功 | 原子、无额外字段、不需读-改-写事务 |
| **多字段决策**（需要同时读取多个字段才能判定能否修改） | **乐观锁**：表加 `version` 字段，UPDATE 携带 `WHERE version=?` 并 `version=version+1` | 单个状态谓词不足以表达并发冲突 |

**选型顺序**：优先评估是否仅依赖单个状态字段判定合法性。能用条件 UPDATE 表达的并发场景，不引入 `version` 乐观锁；只有「多字段决策」无法收敛为单个谓词时，才启用 `version` 乐观锁。

**其他约束**：

- 乐观锁限于**状态转移并发**（同一聚合根并发修改），**不**用于"防止重复创建"（那是唯一索引的职责）
- 不论哪种选型，都需在 business 层表达失败语义：重查最新状态后抛出业务异常，使调用方可读取冲突上下文

### 4.4 建表默认字段规范

所有新建表**必须**包含以下默认字段：

| 字段名 | 类型 | 约束 | 说明 |
|--------|------|------|------|
| `id` | `BIGSERIAL` | `NOT NULL PRIMARY KEY` | 自增主键，禁止使用 `INT` |
| `create_time` | `TIMESTAMPTZ` | `NOT NULL` | 业务创建时间 |
| `modified_time` | `TIMESTAMPTZ` | `NOT NULL` | 业务修改时间 |
| `database_create_time` | `TIMESTAMPTZ` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | 数据库创建时间，自动填充，**业务不可读写** |
| `database_modified_time` | `TIMESTAMPTZ` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | 数据库修改时间，自动填充，**业务不可读写** |

**职责分工**：

- `create_time` / `modified_time` / `database_create_time` / `database_modified_time` 一律由 **Repository 层**统一填充，业务层（business）与 service 层 MUST NOT 直接赋值，避免重复处理与口径漂移
- 插入：4 个字段同时写入当前时刻
- 更新：`modified_time` 与 `database_modified_time` 同步刷新为当前时刻；`create_time` / `database_create_time` 不得修改
- DB 侧的 `DEFAULT CURRENT_TIMESTAMP` 仅作绕过 Repository 直写的兜底，不得作为正常路径依赖

**持久化模型字段映射**：

- 持久化模型类（`repository/model/<Aggregate>.java`）必须映射全部 4 个字段（含 `database_create_time` / `database_modified_time`），由 Repository 显式赋值，便于精确控制时间一致性
```java
/** 插入场景：同时写入 createTime / modifiedTime / databaseCreateTime / databaseModifiedTime */
private void changeTimeForInsert(<Aggregate> source) {
    Instant now = Instant.now();
    source.setCreateTime(now);
    source.setModifiedTime(now);
    source.setDatabaseCreateTime(now);
    source.setDatabaseModifiedTime(now);
}

/** 更新场景：同步刷新 modifiedTime 与 databaseModifiedTime */
private void changeTimeForUpdate(<Aggregate> source) {
    Instant now = Instant.now();
    source.setModifiedTime(now);
    source.setDatabaseModifiedTime(now);
}
```

调用约定：

- `insert*` / `save*` 类方法 MUST 调用 `changeTimeForInsert`
- `update*` / 状态转移 / 任何修改已存在记录的方法 MUST 调用 `changeTimeForUpdate`
- 两个方法均为 `private`，时间填充策略不外泄到 Repository 之外

**其他约束**：

- 字段原则上必须 `NOT NULL`
- 时间类型统一使用 `TIMESTAMPTZ`（带时区）
- 表名与字段名仅允许小写字母、数字和下划线

### 4.5 持久化层代码生成

持久化层的 `repository/model/<Aggregate>.java` 与 `repository/mapper/<Aggregate>Mapper.java` 统一由 MyBatis Generator（以下简称 MBG）从数据库结构反向生成，**禁止**手写。手写仅限于 `repository/<Aggregate>Repository.java`（封装 mapper 调用）与 `converter/<Aggregate>Converter.java`（持久化模型↔BO 转换）。

#### 4.5.1 工具链

- MBG + 智联私有插件 `com.zhaopin.common3.mybatis.generator.ZhaopinMapperPlugin`（产出 `extends ZhaopinMapper<Model>` 形态的 mapper）
- 智联私有类型解析器 `com.zhaopin.common3.mybatis.types.MyJavaTypeResolverImpl`
- 配置文件：`src/main/resources/generatorConfig.xml`
- 数据库：与 `env/local/application-replace.yml` 保持一致的本地 PG 连接
- Gradle 任务：`./gradlew :<>:generateMybatisMapper`

#### 4.5.2 配置规范

**按模块拆 `<context>`**：每个 context 对应一个 Spring Modulith 模块，目标包必须为：

- `<javaModelGenerator targetPackage="com.zhaopin.<project>.<module>.repository.model"/>`
- `<javaClientGenerator targetPackage="com.zhaopin.<project>.<module>.repository.mapper" type="ANNOTATEDMAPPER"/>`（不生成 XML）

**context 必填项**：

```xml
<plugin type="com.zhaopin.common3.mybatis.generator.ZhaopinMapperPlugin">
    <property name="mappers" value="com.zhaopin.common3.mybatis.mapper.ZhaopinMapper"/>
    <property name="caseSensitive" value="false"/>
    <property name="lombok" value="Data"/>
</plugin>
<javaTypeResolver type="com.zhaopin.common3.mybatis.types.MyJavaTypeResolverImpl"/>
```

**`<table>` 配置**：

```xml
<table schema="public" tableName="recommendation">
    <generatedKey column="id" sqlStatement="JDBC"/>
    <columnOverride column="status"
                    javaType="com.zhaopin.<project>.<module>.bo.XxxStatus"/>
</table>
```

- **不要声明** `domainObjectName` / `mapperName`：在 `caseSensitive=false` + 下面「表命名约束」的前提下，MBG 默认会驼峰化，例如 `Recommendation` / `RecommendationMapper`。
- `generatedKey` 固定 `sqlStatement="JDBC"`，匹配 §4.4 中 `BIGSERIAL` 主键
- 持久化枚举列必须通过 `<columnOverride column="..." javaType="...XxxStatus"/>` 映射到 §3.3 定义的枚举类型，由 `EnumValueTypeHandler` 接管编解码

**表命名约束**：DDL 中表名 **不带** `t_` 等前缀且由单词下划线拼接（表名规范见 §4.4）。该约束是上述「不声明 domainObjectName」策略在项目中的名称装配前提——`caseSensitive=false` 会把 `t_job` 驼峰化为异常类名 `TJob`。

#### 4.5.3 执行步骤

```bash
./gradlew :<project>:generateMybatisMapper
```

#### 4.5.4 执行后验证

> ⚠️ **`BUILD SUCCESSFUL` 不等于生成成功**。MBG 在数据库连接失败、表不存在等情形下仍可能返回成功状态码且不输出任何文件。

必须在 Gradle 日志中确认以下条目**全部**出现，缺一即视为失败：

```
Connecting to the Database
Introspecting table public.<table>
Saving file <Aggregate>.java
Saving file <Aggregate>Mapper.java
```

并通过 `git status` / `git diff` 复核：

- 生成的 `<Aggregate>.java` 含 `@Table(name = "public.<table>")`、`@Id` / `@GeneratedValue(generator = "JDBC")`、状态枚举字段类型与 §3.3 一致
- `<Aggregate>Mapper.java` 形态为 `extends ZhaopinMapper<<Aggregate>>`
- 重生成会**整文件覆盖**已有 `<Aggregate>.java` / `<Aggregate>Mapper.java`：若历史版本含手写 javadoc 或自定义 `@Select` 等查询方法，须在 commit 前手动迁移，避免静默丢失

**红线**：

- ❌ 手写持久化模型或 Mapper 接口（除合并场景外）
- ❌ 在生成的 Mapper 中追加自定义查询方法（代码重生成会覆盖丢失）

### 4.6 Mapper 使用约定（只用通用方法 + Repository 拼条件）

**铁律**：Mapper 接口严格保持为最小空接口形态，**禁止**在其中追加任何自定义查询 / 更新方法。

所有复杂查询与条件 UPDATE 一律通过通用 Mapper 提供的机制在 **Repository 层**实现：

- **通用方法**：只调用 `ZhaopinMapper` 已提供的 `selectByPrimaryKey` / `selectByExample` / `insertSelective` / `updateByExampleSelective` / `updateByPrimaryKeySelective` / `deleteByExample` 等
- **条件拼接**：使用 `tk.mybatis.mapper.entity.Example` + `example.createCriteria().andEqualTo(...)` / `andIn(...)` / `andGreaterThan(...)` 等组合
- **持久化模型作为 SET 载体**：条件 UPDATE 时构造一个临时 `<Aggregate>` 实例承载待更新字段，结合 `updateByExampleSelective(source, example)` 跳过 null 字段
- **枚举条件**：直接传入枚举值（如 `andEqualTo("status", RecommendationStatus.SUBMITTED)`），靠 `application-database.yml` 中全局配置的 `default-enum-type-handler: com.zhaopin.common3.mybatis.types.EnumValueTypeHandler` 完成 枚举 ↔ SMALLINT 互转（与 §3.3 一致）

**Repository 层条件 UPDATE 范例**：

```java
public boolean confirmByCondition(Long id) {
    if (id == null) {
        throw new IllegalArgumentException("id must not be null");
    }
    XxxEntity entity = new XxxEntity();
    entity.setStatus(XxxStatus.CONFIRMED);
    changeTimeForUpdate(entity);

    Example example = new Example(XxxEntity.class);
    example.createCriteria()
            .andEqualTo("id", id)
            .andEqualTo("status", XxxStatus.SUBMITTED);
    return xxxMapper.updateByExampleSelective(entity, example) > 0;
}
```

**红线**：

- ❌ 在 Mapper 中追加自定义 `@Select` / `@Update` / `@Insert` / `@Delete` 注解 SQL
- ❌ 在 Mapper 中声明非通用框架已有的方法签名
- ❌ 引入 Mapper XML 写复杂 SQL
- ❌ 在 Business / Service 层直接 new `Example`（Example 的构造与拼接必须落在 Repository 实现内部）
- ❌ 直接传入 `XxxStatus.SUBMITTED.getValue()` 整型值绕过 `EnumValueTypeHandler`（除非已确认全局枚举处理器未配置）

---

## 五、异常体系

### 5.1 基础设施

- 服务级统一基类异常（运行时异常）
- **禁止**定义或使用检查型异常
- 错误码：按组织 + 服务 + 序列号的规则编码

### 5.2 服务级基类

示例如下，组织代号、服务编号需要单独申请：
```java
@ThriftStruct
public class RenrenlieRuntimeException extends AbstractCustomizedRuntimeException {

    private static final int GROUP_ID = 1;     // 智联组织代号
    private static final int SERVICE_ID = 53;  // 人人猎服务编号

    public RenrenlieRuntimeException(int sequenceId) {
        super(GROUP_ID, SERVICE_ID, sequenceId);
    }

    public RenrenlieRuntimeException(int sequenceId, String message) {
        super(GROUP_ID, SERVICE_ID, sequenceId, message);
    }

    // 其他构造器按公司基类要求实现
}
```
位置：api 子工程 com.zhaopin.<project>.exception.RenrenlieRuntimeException

### 5.3 模块级具体异常

- 每个具体业务异常**直接**继承服务级基类异常
- 命名：`<语义>Exception`（如 `IllegalXxxStateException`、`XxxNotFoundException`）
- 位置：`<module>/exception/`
- 一个错误码对应一个异常类，**禁止动态错误码**

### 5.4 错误码收口

所有错误码集中管理在 **一份常量类** 中，按定义顺序累加：

```java
public final class ExceptionCodeConstants {

    private ExceptionCodeConstants() { }

    // ===== moduleA =====
    public static final int XXX_NOT_FOUND      = 1;
    public static final int XXX_ILLEGAL_STATE  = 2;

    // ===== moduleB =====
    public static final int YYY_DUPLICATE      = 3;
    // ...
}
```

**约束**：
- 新增错误码必须 PR 评审，禁止跳号、禁止复用历史值

### 5.5 各层异常处理

| 层 | 行为 |
|----|------|
| **business** | 业务规则违反 / "必须存在但缺失" → 抛具体业务异常；"查不到" → 返回 Optional；系统异常向上透传 |
| **service** | 不在内部 try-catch 业务异常；RPC 框架自动序列化异常为客户端错误码；仅当需"屏蔽内部错误码"时显式包装 |
| **跨模块**（business→business） | 调用方 **不 import** 对方模块的异常类；对方 Optional 空值由调用方翻译为自身模块的业务异常 |

**Service 接口异常显式声明**：接口方法的 `throws` 子句 MUST 逐个罗列该方法可能抛出的全部具体业务异常类，**禁止**以基类异常一笔带过。

范例：

```java
XxxDTO confirm(@Valid @NotNull ConfirmXxxRequest request)
        throws XxxNotFoundException,
               XxxStatusIllegalException;
```

### 5.6 红线

- ❌ 跨模块 import 对方异常类
- ❌ 动态错误码 / 一个异常类多个错误码
- ❌ 用业务异常表达"查不到"
- ❌ 定义检查型异常
- ❌ 异常栈跨服务传递（仅传错误码 + message）
- ❌ 接口方法以基类异常兜底，掩盖具体业务异常清单

---

## 六、命名约定

| 元素 | 约定 | 示例 |
|------|------|------|
| 包名 | 全小写，限界上下文单词 | `<root-package>.<module>` |
| 聚合根 BO | 名词单数 + `BO` 后缀 | `OrderBO` |
| 实体 BO | 名词单数 + `BO` 后缀 | `OrderItemBO` |
| 值对象 BO | 名词单数 + `BO` 后缀（保持一致） | `AddressBO` |
| Service 实现 | `<Aggregate>ServiceImpl` | `OrderServiceImpl` |
| Business 类 | `<Module>Business` 或 `<Aggregate>Business` | `OrderBusiness` |
| 领域事件 | `<Aggregate><PastTense>Event` | `OrderSubmittedEvent` |
| 异常类 | `<语义>Exception` | `IllegalOrderStateException` |
| 状态枚举 | `<Aggregate>Status` | `OrderStatus` |
| Repository | `<Aggregate>Repository` | `OrderRepository` |

> 类名 / 字段名出现新业务词时，**先入统一语言词典再落码**。

---

## 七、测试约定

| 范围 | 工具 / 手段 |
|------|------------|
| business 层 | 单元测试覆盖**正常路径 + 典型异常路径**；mock repository 与跨模块 business |
| 模块边界 | `@ApplicationModuleTest` 隔离验证模块内部 |
| 模块依赖白名单 | `ApplicationModules.verify()` 在 BootstrapTest 中执行（CI 强制） |
| 事件 | 用 Spring Modulith `PublishedEvents` 断言事件已发布 |
| Service 层 | 集成测试覆盖 DTO ↔ BO 转换；RPC 异常码透出验证 |

每个用例**至少**覆盖：成功路径 + 业务规则违反 + 状态非法（如适用）。

---

## 八、违规与演进

1. 违反本文需先修订本文（PR 评审通过后再落码）
2. 本文修订涉及交叉时同步更新：
   - 新增聚合根/状态/事件 → 统一语言词典
   - 新增/调整模块依赖 → 架构图
   - 新增用例 → 核心用例文档
3. 公司级规范优先于本文；冲突时以公司规范为准并修订本文。

---

**文档状态**：v1.0（通用化首版）
