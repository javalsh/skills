# meta 后台服务接口（索引）

`java-s-meta` 是搜推策略维护的 Java 后台。本框架通过它查询/创建/上传策略补丁、查预定义、查 qu 可用字段。

> **用法：本文件只是索引 + 公共约定。查某个接口的入参/出参/CLI 细节时，按需读 `knowledge/api/<接口>.md` 单个文件，不要整目录读。**

## 公共约定

- **暴露方式**：全部是 **Thrift RPC 服务**（`@ThriftService`），同时支持 GraphQL（`@GraphqlQuery`）与 OAPI 网关（`@OapiService`）。下表"服务名"指 Thrift 服务名。
- **调用形态**：本框架经 HTTP POST 调网关路径（如 `/predefinedDefinition/listPredefinedDefinition`），路径配置在 `config.json` 的 `metaEndpoints.*`。
- **出参包裹**：响应主体在 `data` 字段里；列表类接口为 `data.items[]`。
- **分页形态**：`"page": { "pageNo": 1, "pageSize": 500 }`。
- **operatorId**：写接口必填（`@NotNull @Positive`），CLI 从登录身份（`vbstrat/context/identity.json`）注入；未登录时写操作被硬拦截。

## 接口索引

| # | 功能 | 服务名#方法 | 必填入参 | CLI | 文档 |
|---|---|---|---|---|---|
| 1 | 查询补丁策略详情 | `humanStrategyDefinition#getHumanStrategyDefinition` | `id` | `strategy get` | [api/strategy-get.md](api/strategy-get.md) |
| 2 | 查看流程图 | `graphDefinition#listGraphDefinition` | （无） | `graph`（实际走 get 链路） | [api/graph-list.md](api/graph-list.md) |
| 3/4 | 创建策略补丁 | `humanStrategyDefinition#createHumanStrategyPatch` | `operatorId` | `strategy create` | [api/strategy-create-patch.md](api/strategy-create-patch.md) |
| 4b | 上传/更新显示策略 | `humanStrategyDefinition#updateHumanStrategyDefinition` | 整个 strategy 对象 + `operatorId` | `strategy upload` | [api/strategy-upload.md](api/strategy-upload.md) |
| 5 | 查询预定义 | `predefinedDefinition#getPredefinedDefinition` | `businessType`,`categoryId`,`name` | `predefined get` | [api/predefined-get.md](api/predefined-get.md) |
| 5b | 列预定义（查找先用） | `predefinedDefinition#listPredefinedDefinition` | `businessType`,`page` | `predefined list` | [api/predefined-list.md](api/predefined-list.md) |
| 6 | 创建预定义 | `predefinedDefinition#createPredefinedDefinition` | `businessType`,`categoryId`,`name`,`title`,`query`,`operatorId` | `predefined create` | [api/predefined-create.md](api/predefined-create.md) |
| 7 | qu 当前可用字段 | `typeDefinition#listTypeDefinition` | （无，可选 `keyword`） | `params` | [api/type-definition-list.md](api/type-definition-list.md) |
| 8 | 列某业务的基线 | `baselineDefinition#listBaselineDefinition` | `businessType`,`page` | `baseline list` | [api/baseline-list.md](api/baseline-list.md) |
| 9 | ERP 账号查鉴权身份 | `identity#identityByErp`（待接入） | `erp` | `identity set` | [api/identity-by-erp.md](api/identity-by-erp.md) |
| 10 | 登录换取用户身份 | `gateway-login` `GET /login/getUserByToken`（非 meta 后台） | `token` | `login` | [api/login-get-user-by-token.md](api/login-get-user-by-token.md) |

## 其他已接入但未单独成文的接口

以下接口已在 CLI 接入，细节以 SKILL.md 对应章节与 `src/core/api/` 实现为准，文档待补：

| 功能 | 服务名#方法 | CLI |
|---|---|---|
| 查业务定义（取 graphId） | `businessDefinition#getBusinessDefinition` | `graph --business` 内部使用 |
| 查单个流程图详情 | `graphDefinition#getGraphDefinition` | `graph` |
| 查模块详情（连接串/schemaName/idFieldNames） | `moduleDefinition#getModuleDefinition` | `module get` / `graph --with-module` / `fields --business [--node]`（直取 schemaName 查字段） |
| 列预定义分类 | `predefinedCategory#listPredefinedCategory` | `predefined categories` |
| 策略实际执行/调试 | actuate / debug 相关 | `actuate` / `debug` |
