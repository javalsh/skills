# 工程画像样例与骨架（java-a-jobhunt-base · 求职侠）

> 本文件是 LB 后端模板「工程画像」节的展开。所有路径均以仓库根目录为基准。
> 目标：让 Agent 在动手前能准确回答「改哪一层、哪个文件、用什么写法」。
>
> **用法**：第 2～8 节是 java-a-jobhunt-base（求职侠业务能力中心，GitLab `zokupro/java-a-jobhunt-base`）的**样例画像**，展示"画像要写到多细、写法长什么样"。换任何后端工程（Java / Node BFF / Go / Python 均可），照第 1 节的骨架重新取证填一份，写进 brief 的「工程画像」表与 `docs/changes/<id>/requirement.md`，不要把样例的层名、命令、注解当成通用事实套用。
> 样例里的 Apollo / Thrift / MyBatis / Gradle 等结论只在 java-a-jobhunt-base 成立；姐妹工程 java-a-jobhunt-hero（C 端 BFF）的取值单独标注，不混用。

## 0. 通用画像骨架（任何工程先填这张表）

| 项 | 取证方法 | 输出要求 |
|---|---|---|
| 语言 / 框架 / 构建工具 | 读构建文件（`build.gradle` / `pom.xml` / `package.json` / `go.mod` / `pyproject.toml`）与 CI 配置 | 写明版本来源文件路径 |
| 编译（语法）命令 | 构建文件里的 task / script + README / CONTRIBUTING | 单条可直接执行的命令 |
| 测试命令与是否要求 | `test` 任务、CI 的测试阶段、仓库规范文件 | 命令 + 本次是否必须跑 |
| 本地启动命令 | README、启动类 / `main` 入口、`*.env` / `application.yml` | 命令 + 依赖的外部中间件 |
| 分层与目录职责 | 顶层目录树 + 同域参考实现 + 仓库文档（repowiki / `docs/`） | 从外到内的层序 + 每层能做什么、不能做什么 |
| 对外契约写法 | 接口定义文件（Controller / `@ThriftService` / proto / router）+ 序列化注解 | 契约声明位置 + 字段兼容规则（如"只增不改序号"） |
| 持久化与 DDL | ORM / mapper 目录、迁移工具配置、DBA 流程文档 | ORM 与生成方式 + DDL 由谁执行 |
| 既有表取证方式 | 只读库工具（如 `db-zhaopin`）、执行计划由谁给（DBA / QA 库 EXPLAIN） | 取行数、索引清单、执行计划的操作路径 |
| 服务称谓与跨通道标识 | `git remote -v` 取 git_addr → 部署平台按短名只读查服务名 / fullname / 集群 → 配置中心按 appId 列 namespace → 日志平台核 app 名 | 每个服务一行：口语简称 / git_addr / 部署平台服务名 / 配置中心 appId（含该系统的 `env`、`cluster` 写法）/ 日志 app 名 / 域名 / 各环境基线分支与集群；**一个短名命中多个服务时全部列出并写明区分依据**；日志 app 名是排障时锁定检索范围用的，缺它就会退化成全业务域扫日志 |
| 配置中心 | 配置类头部注解（`@ApolloConfig` / `@EnableApolloConfig` / `@ConfigurationProperties`）或配置文件 | 应用 / namespace / key 的定位方法，不按环境 yml 猜 |
| 定时任务 / MQ | 任务注解（`@JobHandler` / XXL-JOB / cron）、consumer / producer 目录 | 组件名 + 注册位置 |
| 适用开发规范 | 仓库 `AGENTS.md` / `QODER.md` / `.qoder/rules`；按语言取 `zhaopin-java-rules` / `zhaopin-node-bff-rules` / `zhaopin-web-rules` | 规范名 + 本次改动相关条款 |
| 分层 / 规范扫描脚本 | 仓库或 skill 内的 lint / check 脚本、`package.json` scripts | 命令；无则写"人工按规范逐条自查" |
| 同域参考实现 | 按层序找同一业务域的完整链路（契约 → 实现 → 编排 → 持久化） | 具体文件路径清单 |

取证优先级（与 brief 一致）：该仓库 repowiki → `query-project-kb` → 仓库内既有约定文件 → 同域参考实现代码。识别不出的项写「未确认 + 已查证据」，不拿样例值凑数。

## 1. 工程坐标

| 项 | 值 |
|---|---|
| 构建 | Gradle 8.8（`gradle/wrapper/gradle-wrapper.properties`），Java 21；公司 `com.zhaopin.infra.build-tool` 插件（根 `build.gradle`），bom `2506.j`（`gradle.properties`） |
| 框架 | Spring Boot 3.4.13（`base/build.gradle` appModule），Thrift RPC（`@ThriftInterface` / `@ThriftService`），校验用 `jakarta.validation` |
| 持久化 | PostgreSQL + MyBatis + tk.mybatis `Mapper`/`AllMapper`（`com.zhaopin.common3.mybatis`）；JSONB 列用 `PGJsonObject` |
| 转换 | MapStruct 1.5.5.Final（编译期生成，`base/build.gradle`） |
| 配置 | Apollo（appModule depends `apollo`）；base 未检索到 `@EnableApolloConfig` / `@Value` 配置类，属性绑定见 `autoconfigure/EncryptProperties`（`@ConfigurationProperties(prefix = "zhaopin.jobhunt.encrypt")`）；环境差异配置在 `base/env/{local,preDocker,qaDocker,prodDocker}/`。姐妹工程 hero 的 Apollo 写法见 4.7 |
| 服务称谓（样例） | GitLab `https://gitlab.dev.zhaopin.com/zokupro/java-a-jobhunt-base`。**短名有歧义**：口语「jobhunt / 求职侠」同时命中姐妹工程 `java-a-jobhunt-hero`（C 端 BFF，GitLab `zokupro/java-a-jobhunt-hero`，内部域名 `http://a-jobhunt-hero.zpidc.com`，网关前缀 `/jobhunthero`），群里只说短名时必须让真人点名；部署平台服务名、Apollo appId 与日志 app 名按现场只读核，别照抄别的工程的值 |
| 任务 / 消息 | base 侧只有 Pulsar 生产者（`PulsarProducer`，如 `LandingReservationBusiness` 的短信通知）；xxl-job 任务与 Pulsar 消费者在姐妹工程 hero（见 4.8） |
| 模块 | `api`（契约）、`base`（实现，启动类 `com.zhaopin.a.jobhunt.base.Bootstrap`） |
| 测试 | JUnit 5（`useJUnitPlatform()`）+ Mockito；Spring 上下文测试继承 `BaseTest`（`@SpringBootTest`），测试库 H2（`testRuntimeOnly`） |
| 跨工程边界 | base 是业务能力中心，只被 hero 等内部调用方经 Thrift 调用（`group = "a"`）；**严禁反向调用 hero**。hero 侧封装在 `jobhunt/.../third/business/base/ThirdXxxBusiness`，依赖 `java-a-jobhunt-base-api` 且 `transitive = false` |

## 2. 目录与职责

```
java-a-jobhunt-base/
├── api/                                  # 契约子工程：只放对外类型，不含实现
│   └── src/main/java/com/zhaopin/a/jobhunt/base/
│       ├── service/<domain>/XxxService.java       # @ThriftInterface 接口
│       ├── dto/<domain>/XxxRequest.java           # 入参（Request 也放 dto 包）
│       ├── dto/<domain>/XxxDTO.java               # 出参
│       ├── constant/<domain>/                     # 对外常量/枚举
│       └── exception/<domain>/                    # XxxException / XxxExceptionCodeEnum
│
├── base/                                 # 实现子工程
│   ├── src/main/java/com/zhaopin/a/jobhunt/base/
│   │   ├── Bootstrap.java                         # Spring Boot 启动类
│   │   ├── service/<domain>/XxxServiceImpl.java   # 对外契约实现（薄编排）
│   │   ├── business/<domain>/XxxBusiness.java     # 业务编排 + 事务
│   │   ├── bo/<domain>/XxxBO.java                 # 业务对象（含 BaseRequestBO）
│   │   ├── repository/
│   │   │   ├── dao/<domain>/XxxDAO.java           # 持久化门面（封装 Example/转换）
│   │   │   ├── mapper/XxxInfoMapper.java          # tk.mybatis 通用 Mapper
│   │   │   ├── mapper/XxxCustomMapper.java        # 自定义 SQL（@Select 注解）
│   │   │   ├── model/XxxInfo.java                 # 表实体（不加 DO 后缀）
│   │   │   ├── router/                            # 分库路由注解
│   │   │   └── toolkit/
│   │   ├── converter/<domain>/
│   │   │   ├── XxxConverter.java                  # Model ↔ BO
│   │   │   └── XxxServiceConverter.java           # BO ↔ DTO / Request
│   │   ├── third/
│   │   │   ├── business/<system>/                 # 外部 RPC/HTTP 封装
│   │   │   ├── bo/<system>/                       # 三方数据 BO
│   │   │   └── converter/<system>/
│   │   ├── autoconfigure/                         # EncryptAutoConfiguration / EncryptProperties
│   │   ├── constant/                              # 常量、状态枚举
│   │   └── util/
│   ├── src/main/resources/
│   │   ├── application.yml                        # profiles: database,thrift,redis,pulsar,custom,replace,...
│   │   ├── application-{database,thrift,redis,pulsar,custom}.yml
│   │   └── generatorConfig.xml                    # MyBatis Generator 配置
│   ├── env/{local,preDocker,qaDocker,prodDocker}/ # 各环境额外配置（application-replace.yml 等）
│   └── db/
│       ├── group/                                 # 业务数据表变更 SQL（C 端按 userId 分库）
│       └── default/                               # 规则配置类表变更 SQL（不分库）
│
└── docs/                                          # 需求方案与长期文档
    ├── 「开发方案」<模块>-<年月>.md               # 长期方案/表设计
    └── changes/<id>/                              # 需求过程记录（requirement/plan/verify，按 brief 约定创建）
```

## 3. 分层契约

```
外部调用方（hero 等，经 Thrift）
   │  Request / DTO
   ▼
┌─────────────────────────────────────────────┐
│ api.service.XxxService (@ThriftInterface)   │
└─────────────────────────────────────────────┘
   │  Request → BO（XxxServiceConverter）
   ▼
┌─────────────────────────────────────────────┐
│ base.service.XxxServiceImpl                 │  @Service + @Validated + @ThriftService
│  - 参数校验 / 契约适配 / 返回 DTO              │  不开启事务，不写业务规则
└─────────────────────────────────────────────┘
   │  BO
   ▼
┌─────────────────────────────────────────────┐
│ base.business.XxxBusiness                   │  @Service
│  - 业务规则 / 跨域编排 / 事务 / 幂等             │  写操作 @Transactional(rollbackFor=Exception.class)
└─────────────────────────────────────────────┘
   │  BO                    │  BO
   ▼                        ▼
┌──────────────────┐   ┌──────────────────────┐
│ repository.dao   │   │ third.business       │
│  - 封装查询与转换  │   │  - 外部 RPC/HTTP      │
└──────────────────┘   └──────────────────────┘
   │  Model
   ▼
┌──────────────────────────────┐
│ mapper（通用 CRUD + @Select） │
└──────────────────────────────┘
   │
   ▼
 PostgreSQL（default 库 / group 分库）
```

### 3.1 各层职责与禁止项

| 层 | 只做 | 禁止 |
|---|---|---|
| api service | 定义契约、参数注解、异常声明 | 写实现、依赖 base |
| base service | `@Validated` 校验、Request→BO、调 business、BO→DTO | 直接调 DAO/Mapper；写业务规则；加事务；catch 业务异常 |
| business | 业务规则、跨业务编排、事务、幂等、调用 DAO/third | 出现 DTO/Request；直接写 HTTP/RPC |
| repository.dao | 组装查询条件、Model↔BO 转换、路由注解 | 写业务规则；开启事务 |
| mapper | SQL 接口声明（通用 CRUD + `@Select` 自定义） | 写 Java 业务逻辑 |
| converter | 纯字段映射 | 注入业务 Bean、写查询、放工厂逻辑 |
| third.business | 外部调用、三方 DTO→BO、异常翻译 | 承载业务规则；向业务层返回三方 DTO |

> 数据实体使用范围以仓库 `.cursor/rules/project-structure.mdc` 的严格表为准（Service 层 DTO/BO、Business 层 BO、DAO 层 BO/Model）。存量个别实现（如 `PreferenceCardBusiness` 直接引用 Model）属历史写法，新代码按规范表执行，不扩散。

### 3.2 依赖方向

```
api  ←  base
service ──▶ business ──▶ repository ──▶ mapper ──▶ DB
                  └────▶ third ──▶ 外部系统
service ──▶ converter(ServiceConverter)
repository ──▶ converter(Converter)
Pulsar 生产 / 事件入口 ──▶ business
```

禁止反向依赖：`business → service`、`repository → business`、`base → hero`（跨工程边界）、`base → 外部模块的 api 实现`。

## 4. 各层真实写法

### 4.1 api：契约定义

```java
// api/src/main/java/com/zhaopin/a/jobhunt/base/service/preference/PreferenceCardService.java
@ThriftInterface
public interface PreferenceCardService {
    SaveUserPreferenceCardDTO saveUserPreferenceCard(@Valid @NotNull SaveUserPreferenceCardRequest request);
    UserPreferenceCardDTO getUserPreferenceCard(@Valid @NotNull GetUserPreferenceCardRequest request);
}
```

```java
// api/src/main/java/com/zhaopin/a/jobhunt/base/dto/preference/SaveUserPreferenceCardRequest.java
@Getter @Setter @ToString
@ThriftStruct
public class SaveUserPreferenceCardRequest {
    @NotNull @Positive
    @ThriftField(1)
    private Long userId;

    @NotNull
    @ThriftField(2)
    private List<SaveUserPreferenceCardModuleRequest> modules;
}
```

约定：

- 接口放 `api/.../service/<domain>/`，实现放 `base/.../service/<domain>/XxxServiceImpl.java`。
- 入参必须有且只有一个 `XxxRequest`，出参封装为 `XxxDTO` / `XxxListDTO` / `SaveXxxDTO` 等（动词前缀区分读写，禁止 `XxxResultDTO` 形态）。
- 校验注解（`jakarta.validation`）写在 Request 字段上；接口参数加 `@Valid @NotNull`。
- `@ThriftField(N)` 序号从 1 递增；**已发布字段序号不得改动 / 复用 / 删除**，新增只能追加。
- 接口入出参一律封装类型 `Long` / `Integer` / `Boolean`，禁用 `long` / `int` / `boolean`。
- 接口动词遵循 `api-interface-standards.mdc`：主推 `save / get / list / count / delete`；扩展动词需 javadoc 注明理由；禁用 `add / create / fetch / query` 等同义词。

### 4.2 base service：薄编排

```java
// base/src/main/java/com/zhaopin/a/jobhunt/base/service/preference/PreferenceCardServiceImpl.java
@Service
@Validated
@ThriftService(group = "a", service = "preferenceCard")
public class PreferenceCardServiceImpl implements PreferenceCardService {

    @Autowired
    private PreferenceCardBusiness preferenceCardBusiness;

    @Autowired
    private PreferenceCardServiceConverter preferenceCardServiceConverter;

    @Override
    public SaveUserPreferenceCardDTO saveUserPreferenceCard(SaveUserPreferenceCardRequest request) {
        SaveUserPreferenceCardRequestBO requestBO =
            preferenceCardServiceConverter.convertToSaveUserPreferenceCardRequestBO(request);
        SaveUserPreferenceCardResultBO result = preferenceCardBusiness.saveUserPreferenceCard(requestBO);
        return preferenceCardServiceConverter.convertToSaveUserPreferenceCardDTO(result);
    }
}
```

约定：

- `@ThriftService(group = "a", service = "...")`：base 现有服务注册在 `group = "a"`（个别历史服务在 `plat`），`service` 名与同域现有接口保持一致；调用方 hero 用 `@ThriftReference(group = "a", version = "1.0.0")` 对应。
- 注入方式跟随所在包现状：本工程普遍使用 `@Autowired` 字段注入。
- 只做「转换 → 调 business → 转换」；复杂分支、循环、事务一律下沉到 business。
- 不在 service 内 try-catch 业务异常，RPC 框架会序列化错误码。

### 4.3 business：业务编排与事务

```java
// base/src/main/java/com/zhaopin/a/jobhunt/base/business/preference/PreferenceCardBusiness.java（节选）
@Service
public class PreferenceCardBusiness {

    @Autowired
    private UserPreferenceCardDAO userPreferenceCardDAO;

    public SaveUserPreferenceCardResultBO saveUserPreferenceCard(SaveUserPreferenceCardRequestBO request) {
        // 参数校验：非法时抛领域异常
        if (request.getModules() == null) {
            throw new PreferenceCardException(
                CommonExceptionCodeEnum.PARAMETER_INVALID.getCode(),
                CommonExceptionCodeEnum.PARAMETER_INVALID.getMessage());
        }
        // 业务规则、落库、组装结果 BO
    }
}
```

约定：

- 入参/出参只用 BO；"查不到"用返回 `null`/`Optional`/空集合表达，不要用异常表达正常缺失。
- 只有"不变量被破坏"才抛业务异常：领域异常 `XxxException`（api 模块 `exception/<domain>/`，继承 `AbstractCustomizedRuntimeException`）+ `XxxExceptionCodeEnum` / `CommonExceptionCodeEnum`。
- 写操作加 `@Transactional(rollbackFor = Exception.class)`（参考 `DeliveryRecordBusiness` / `ImAgentSessionBusiness`）；只读方法不加。
- 跨域协作调对方 `business`，不调对方 DAO。
- 外部调用调 `third/business`，不直接写 HTTP/RPC。
- 日志用 `@Slf4j`，关键分支打印业务键（userId / 职位编号 / 记录 ID）。

### 4.4 repository：DAO + Mapper + Model

**DAO**（封装 Example / 转换 / 路由）：

```java
// base/src/main/java/com/zhaopin/a/jobhunt/base/repository/dao/preference/UserPreferenceCardDAO.java（节选）
@Repository
@RouterForGroupDefault
public class UserPreferenceCardDAO {

    @Autowired
    private UserPreferenceCardInfoMapper userPreferenceCardInfoMapper;

    @Autowired
    private UserPreferenceCardConverter userPreferenceCardConverter;

    public Optional<UserPreferenceCardInfo> getByUserId(Long userId) {
        Example example = new Example(UserPreferenceCardInfo.class);
        example.createCriteria().andEqualTo("userId", userId).andEqualTo("state", 1);
        // selectByExample → 转换 / 返回
    }
}
```

约定：

- 类上 `@Repository`；数据源路由注解跟随同域 DAO：不分库表用 `@RouterForGroupDefault`，C 端分库表用 `@RouterForGroupUser`（**公开方法第一个参数必须为 userId**），B 端分库表用 `@RouterForGroup`（第一个参数必须为 rootOrgId）。
- 方法签名按规范表只出现 BO / Model，不出现 DTO / Example / Mapper；返回形态跟随同域现状（`Optional` / 列表 / BO）。
- 未检索到统一分页基类（无 PageHelper / `PageInfoBO`）；分页 / 游标跟随同域现状（如 `JobInfoCandidateCursorMapper` 的游标式读取）。
- 时间字段在 Model 是 `Instant`，DTO 是 `Long`（毫秒时间戳），由 converter 显式转换。
- 批量查询要限制 `IN` 列表大小（建议 ≤ 500），避免超大 SQL。

**Mapper**：

```java
// base/src/main/java/com/zhaopin/a/jobhunt/base/repository/mapper/JobInfoCustomMapper.java（节选）
public interface JobInfoCustomMapper extends Mapper<JobInfo>, AllMapper<JobInfo> {

    @Select("""
        <script>
        SELECT DISTINCT ON (job_number) * FROM job_info
        WHERE user_id = #{userId} AND state = 1
          AND job_number IN
          <foreach collection="jobNumbers" item="jobNumber" open="(" separator="," close=")">
            #{jobNumber}
          </foreach>
        ORDER BY job_number, recall_time DESC, id DESC
        </script>
        """)
    List<JobInfo> selectLatestByJobNumbers(@Param("userId") Long userId,
        @Param("jobNumbers") List<String> jobNumbers);
}
```

- 继承 tk.mybatis 的 `Mapper<T>` + `AllMapper<T>`，通用 CRUD 不手写。
- 自定义 SQL 写在 `XxxCustomMapper` 的 `@Select` 等注解里（Java text block + `<script>`）；本仓当前没有 mapping XML 目录，`generatorConfig.xml` 的 XMLMAPPER 产物路径以现场取证为准。
- 复杂查询的结果对象可以不是 entity，但只能出现在 repository 层内部。

**Model**：

```java
// base/src/main/java/com/zhaopin/a/jobhunt/base/repository/model/UserPreferenceCardInfo.java（节选）
@Data
@Table(name = "public.user_preference_card_info")
public class UserPreferenceCardInfo {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY,
        generator = "select nextval('public.user_preference_card_info_id_seq'::regClass)")
    private Long id;

    @Column(name = "user_id")
    private Long userId;

    /** JSONB 列 */
    @Column(name = "selection_data")
    private PGJsonObject selectionData;

    /** 状态：1-正常 2-无效 */
    @Column(name = "state")
    private Integer state;
}
```

- 实体不加 `DO` 后缀；`jakarta.persistence` 注解；PostgreSQL schema 带 `public.` 前缀。
- 主键序列用 `@GeneratedValue` 的 `generator` 指向 sequence。
- 时间统一 `Instant`；JSONB 用 `PGJsonObject`；状态用 `Integer` + 常量解释；软删除走 `state` 字典，禁用 `deleted` boolean。
- 建表 / 加字段必须在 `base/db/group/`（业务数据，分库）或 `base/db/default/`（规则配置，不分库）新增 `{YYYYMMDD}-{表名驼峰}.sql`，含 `COMMENT ON` 与通用字段（`create_time` / `modified_time` / `database_create_time` / `database_modified_time` / `creator_id` / `modifier_id`）。

### 4.5 converter：MapStruct

```java
// base/src/main/java/com/zhaopin/a/jobhunt/base/converter/preference/UserPreferenceCardConverter.java（节选）
@Mapper(
    componentModel = "spring",
    unmappedTargetPolicy = ReportingPolicy.IGNORE,
    nullValueIterableMappingStrategy = NullValueMappingStrategy.RETURN_DEFAULT
)
public interface UserPreferenceCardConverter {
    UserPreferenceCardModuleBO convertToUserPreferenceCardModuleBO(SaveUserPreferenceCardModuleBO source);
    // 时间 / JSONB / 枚举字段显式 @Mapping 或 default 方法转换
}
```

约定：

- 两类转换器分开：`XxxConverter`（Model↔BO）、`XxxServiceConverter`（BO↔DTO/Request），都放 `converter/<domain>/`。
- 时间、枚举、JSON 字段必须显式 `@Mapping` / default 方法；不要依赖同名自动映射。
- 不加 `@Service`/`@Component`，由 `@Mapper(componentModel="spring")` 注册。
- 禁止在 business/service 手写字段拷贝或 `BeanUtils.copyProperties`。

### 4.6 third：外部集成

```java
// base/src/main/java/com/zhaopin/a/jobhunt/base/third/business/resume/ThirdResumeSearchBusiness.java（节选）
@Slf4j
@Service
public class ThirdResumeSearchBusiness {

    @Setter
    @ThriftReference(group = "plat", version = "1.0.0")
    private SearchService searchService;   // 智联简历平台

    @Autowired
    private ThirdResumeSearchConverter thirdResumeSearchConverter;

    /** 参数非法、远端无数据或调用失败时为空 */
    public Optional<ResumePurposeBO> getResumePurpose(Long userId) {
        // 校验 → 调用 → 三方 DTO 转本工程 BO → 异常兜底
    }
}
```

约定：

- 外部 HTTP/RPC 只在 `third/business/<system>/` 出现；请求/响应 BO 放 `third/bo/<system>/`，转换在 `third/converter/<system>/`。
- 远端业务异常（如 `NotExistException`）在 third 内捕获并转为 `Optional` 或本工程语义异常，不透传到业务层。
- 同一能力如需两种失败语义，提供两个方法：`getXxx()`（翻译为业务异常）与 `getXxxWithFallback()`（兜底）。
- 超时、重试、鉴权参数要从配置读取，不硬编码。
- 记录请求业务键、耗时、响应码；不要打印敏感信息（token、手机号、身份证）。

### 4.7 配置中心（Apollo）

base 样例：未检索到 `@EnableApolloConfig` / `@Value` 配置类；属性绑定用 `@ConfigurationProperties`（如 `EncryptProperties`，prefix `zhaopin.jobhunt.encrypt`），环境差异在 `base/env/*/application-replace.yml`。

姐妹工程 hero 样例（BFF 侧配置写法，换工程时按各自画像取证）：

```java
// hero: jobhunt/src/main/java/com/zhaopin/a/jobhunt/autoconfigure/AutoDeliveryProperties.java（节选）
@Data
@Component
@ConfigurationProperties(prefix = "zhaopin.auto-delivery")
public class AutoDeliveryProperties {
    /** 是否真实调用主站投递接口；关闭时返回模拟受理结果。 */
    private boolean realDeliveryEnabled;
    // 字段初始值即默认值
}
```

```java
// hero: jobhunt/src/main/java/com/zhaopin/a/jobhunt/autoconfigure/ApolloBusinessJsonConfiguration.java（节选）
@Configuration
public class ApolloBusinessJsonConfiguration {
    @ApolloConfig("jobhunt-hero-business")
    private Config config;

    public <T> Optional<T> getJson(String key, Class<T> targetType) { /* 按 key 读 JSON 配置 */ }
}
```

hero 的 `ApolloAutoConfiguration` 用 `@ApolloConfigChangeListener({"application", "application.yml", "style-instructions.yml"})` 发布 `EnvironmentChangeEvent`，触发 `@ConfigurationProperties` 重新绑定（热更新）。

枚举命令（② 跑一次拿全量，结果写进工程画像的配置行）：

```bash
rg -n '@ApolloConfig|@EnableApolloConfig' -g '*.java'   # 注解值 = namespace，所在类 = 读取方
rg -n '@ConfigurationProperties\(' -g '*.java'          # Spring 风格配置类（prefix 定位）
rg -n '@Value\("\$\{' -g '*.java'                       # 各配置类承载的 key 清单
```

下表是求职侠两工程枚举出来的结果，**只作样例**：每个工程的 namespace 与配置类都不同，换工程必须重新枚举，不套用这里的类名与 namespace。

| 配置类型 | 类 | namespace / 绑定 |
|---|---|---|
| 业务 JSON 配置（hero） | `ApolloBusinessJsonConfiguration` | `jobhunt-hero-business`（`@ApolloConfig`） |
| 业务属性（hero） | `AutoDeliveryProperties` 等 `XxxProperties` | `@ConfigurationProperties(prefix = "zhaopin.*")`，经 `ApolloAutoConfiguration` 监听热刷新 |
| 加密属性（base） | `EncryptProperties` | `@ConfigurationProperties(prefix = "zhaopin.jobhunt.encrypt")` |

约定：

- 新配置必须有默认值，保证配置缺失时服务能启动、老逻辑不受影响。
- 复杂 JSON 配置配一个 `XxxConfigBO`，提供解析方法并处理解析失败。
- 开关类配置要写清「关闭时行为」。
- namespace 以承载 key 的配置类注解为准：`@ApolloConfig("jobhunt-hero-business")` 即该 namespace；环境配置文件（`base/env/*/application-replace.yml`）不能据此推断 key 归属。
- 记录配置项时写全：Apollo 应用、namespace、key、是否分环境、值变更是否热更新。

> 跨工程案例（仅作定位示例）：自动投递准入 JSON 配置在 hero 的 Apollo `jobhunt-hero-business` namespace，由 `ApolloBusinessJsonConfiguration#getJson` 按 key 读取（每次读当前值，改值无需发版），`AutoDeliveryEligibilityBusiness` 用它做准入判断；前端表现经 hero 接口字段下发，前端不直读 Apollo。取值样例见 hero 仓库 `docs/auto-delivery-eligibility-apollo-value.json`。

### 4.8 定时任务 / MQ

- base：Pulsar 生产者注入 `PulsarProducer`（参考 `LandingReservationBusiness` 的短信通知 producer）；未检索到 xxl-job 任务与 MQ 消费者。
- 姐妹工程 hero 的定时任务：`@JobHandler("jobRecallDispatchJob")` + `extends IJobHandler`（`jobhunt/.../job/JobRecallDispatchJob.java`），入参 JSON 转任务 BO，业务逻辑下沉 business。
- 姐妹工程 hero 的 Pulsar 消费：`@ConsumerId("jobRecallConsumer")` + `implements EventProcessor<XxxBO>`（`jobhunt/.../pulsar/consumer/JobRecallEventConsumer.java`）；处理前做幂等判断，异常兜底打日志。

## 5. 数据与类型约定

| 场景 | Model | BO | DTO / Request |
|---|---|---|---|
| 时间 | `Instant` | `Instant`（按仓库规范） | `Long`（epoch millis） |
| JSONB | `PGJsonObject` | 结构化 BO / `List<XxxBO>` | DTO 嵌套结构 |
| 状态 | `Integer` | 同左 + 常量枚举 | `Integer`（按契约） |
| 空值 | DB null | `null` / `Optional` / 空集合 | `null` / 空集合 |

- 通用请求 BO：`base/.../bo/BaseRequestBO.java`；未检索到统一分页基类，分页 / 游标跟随同域现状。
- 状态值必须有枚举/常量解释（`constant/<domain>/`），禁止魔法数字散落。
- DTO 时间字段用 `Long` 毫秒时间戳，BO 用 `Instant`（仓库 AGENTS.md 约定），converter 显式转换。

## 6. 命名约定（跟随现状）

| 类型 | 命名 | 示例 |
|---|---|---|
| API 接口 | `XxxService` | `PreferenceCardService` |
| API 实现 | `XxxServiceImpl` | `PreferenceCardServiceImpl` |
| 业务类 | `XxxBusiness` | `PreferenceCardBusiness` |
| DAO | `XxxDAO` | `UserPreferenceCardDAO` |
| Mapper | `XxxInfoMapper` / `XxxCustomMapper` | `UserPreferenceCardInfoMapper` / `JobInfoCustomMapper` |
| 实体 | `XxxInfo` / `Xxx`（不加 DO 后缀） | `UserPreferenceCardInfo` / `JobInfo` |
| BO | `XxxBO` | `UserPreferenceCardBO` |
| DTO | `XxxDTO` | `UserPreferenceCardDTO` |
| 入参 | `XxxRequest` | `SaveUserPreferenceCardRequest` |
| 转换器 | `XxxConverter` / `XxxServiceConverter` | `UserPreferenceCardConverter` / `PreferenceCardServiceConverter` |
| 三方 Business | `ThirdXxxBusiness` | `ThirdResumeSearchBusiness` |
| 定时任务（hero） | `XxxJob` | `JobRecallDispatchJob` |

包名统一小写，按业务域聚合：`service/<domain>`、`business/<domain>`、`repository/dao/<domain>`；类名与方法名禁用下划线。

## 7. 构建、生成与测试

```bash
# 编译（base 依赖 api，会自动编译 api）
./gradlew :base:compileJava

# 检查与测试（仓库 docs 方案文档登记的最小验证）
./gradlew :api:check :base:check
./gradlew :base:test

# 定向测试
./gradlew :base:test --tests "com.zhaopin.a.jobhunt.base.jobsupply.business.JobSupplyBusinessTest"

# MyBatis Generator（公司 build-tool 插件任务，表结构变更后）
./gradlew :base:mybatisGenerator
# 配置：base/src/main/resources/generatorConfig.xml
# 生成：repository/model、repository/mapper；生成物与自定义 @Select SQL 先 diff 再合入
```

本地启动：启动类 `com.zhaopin.a.jobhunt.base.Bootstrap`；`./gradlew :base:bootRun`（env 配置见 `base/env/local/`；依赖 PostgreSQL / Redis / Pulsar / Thrift 注册中心，启动参数约定以现场取证为准）。

生成后必须人工检查：

1. `@Table` / `@Column` / `@Id` / `@GeneratedValue` 是否正确。
2. 新增字段是否进入自定义 SQL 的列清单。
3. Example 查询是否覆盖新字段。
4. 生成物是否覆盖了手写自定义 SQL（避免直接覆盖，先 diff）。

### 测试写法

| 测试对象 | 推荐方式 | 参考 |
|---|---|---|
| business 纯逻辑 | JUnit 5 + Mockito（`@ExtendWith(MockitoExtension.class)` + `@InjectMocks` / `@Mock`） | `base/src/test/java/com/zhaopin/a/jobhunt/base/jobsupply/business/JobSupplyBusinessTest.java` |
| DAO | JUnit 5 + Mockito mock Mapper（`MapperHelper` 初始化 tk.mybatis 实体元数据） | `base/src/test/java/com/zhaopin/a/jobhunt/base/repository/dao/deliveryrecord/AutoDeliverySettingDAOTest.java` |
| converter | JUnit 5 直接调用转换方法 | `base/src/test/java/com/zhaopin/a/jobhunt/base/converter/preference/UserPreferenceCardConverterTest.java` |
| Spring 上下文 / DB | JUnit 5 继承 `BaseTest`（`@ExtendWith(SpringExtension.class)` + `@SpringBootTest`，H2 测试库） | `base/src/test/java/com/zhaopin/a/jobhunt/base/BaseTest.java` |

原则：优先复制同目录现有测试的注解风格；新增逻辑至少覆盖正常路径 + 1 个异常/边界路径；方法名小驼峰，禁用下划线。

## 8. 快速定位参考实现

```bash
# 1. 找业务域
ls base/src/main/java/com/zhaopin/a/jobhunt/base/business/<domain>
ls base/src/main/java/com/zhaopin/a/jobhunt/base/repository/dao/<domain>

# 2. 找接口契约
ls api/src/main/java/com/zhaopin/a/jobhunt/base/service/<domain>

# 3. 找表对应的 SQL / 建表脚本
rg -l "<table_name>" base/src/main/java/com/zhaopin/a/jobhunt/base/repository/mapper base/db

# 4. 找字段使用点
rg -n "fieldName" base/src/main/java api/src/main/java

# 5. 找同类外部集成
ls base/src/main/java/com/zhaopin/a/jobhunt/base/third/business
```

不确定时，优先选**同域、最近半年、有测试**的实现作为模板。