---
name: generate-api-doc
description: 从 Java 代码（Service 接口、DTO）自动提取接口信息，生成符合智联招聘 Wiki 规范的接口文档，并通过 Confluence MCP 发布到用户指定的父页面下。当用户说"生成接口文档"、"写接口文档"、"发布到 Wiki"、"生成 API 文档"时使用。
---

# 生成接口文档并发布到 Confluence

## 触发场景

用户说"生成接口文档"、"写接口文档"、"发布到 Wiki"、"生成 API 文档"时。

## 执行步骤

### 第一步：收集信息

向用户确认以下信息（如果消息中已包含则直接使用）：

1. **目标接口**：Service 接口文件路径，或具体的方法名
2. **父页面链接**：Confluence 父页面 URL，格式如 `https://wiki.zhaopin.com/pages/viewpage.action?pageId=458129519`

### 第二步：读取代码

1. 读取 Service 接口文件，提取：
  - 接口方法名、Javadoc 注释（接口说明）
  - 请求参数类型（Request DTO）、返回值类型（DTO）
2. 读取 Request DTO 文件，提取**当前类自身声明的字段**（忽略继承自父类的字段，如 `BaseRequest`）：
  - 字段名、类型、Javadoc 注释（说明）
  - 是否有 `@NotNull` 或 `@NotBlank` 注解（有则"允许为空"填"否"，否则填"是"）
3. 读取返回值 DTO 文件，提取字段信息（同上，忽略父类字段）
4. 读取项目根目录 `settings.gradle`，提取 `rootProject.name`
5. 读取 `{module}/src/main/resources/application-thrift.yml`，提取 `zhaopin.thrift.http.context`（可能不存在）

### 第三步：推导 URL

**内网域名规则**：

- 取 `rootProject.name` 的值，格式：`http://{rootProject.name}.zpidc.com`
- 示例：`rootProject.name = 'java-a-xiancai-xiancaixiu'` → `http://a-xiancai-xiancaixiu.zpidc.com`

**请求路径规则**：

- 基础路径从 Controller 注解或 Service 方法名推导（如 `addReview` → `/productReview/addReview`）
- 若 `application-thrift.yml` 存在 `context` 配置，路径前加 `/{context}`
- 示例：`context: newcampusactivity` → `/newcampusactivity/productReview/addReview`

**完整 URL**：

- 预上线：`http://cgate-pre.zhaopin.com` + 路径，内网：内网域名 + 路径
- 线上：`https://cgate.zhaopin.com` + 路径，内网：内网域名 + 路径

### 第四步：生成 Confluence XHTML

参考 [template.md](template.md) 中的 XHTML 模板，填入提取的信息，生成完整的 `bodyStorageValue`。

文档结构：

1. **接口说明** - 来自 Service 方法的 Javadoc
2. **请求方式** - URL 表格（预上线/线上两行）
3. **Body 参数** - 字段表格（参数名、允许为空、类型、说明）
4. **返回参数** - 返回值字段表格（参数名、类型、说明，data 子字段缩进展示）
5. **示例** - Request/Response JSON 示例（根据字段构造示例值）

### 第五步：发布到 Confluence

1. 从父页面 URL 解析 `parentId`：`?pageId=xxx` → `xxx`
2. 调用 `confluence_get_page` 获取父页面的 `spaceKey`
3. 调用 `confluence_create_page` 发布：
  - `title`：接口说明（如"新增商品评价"）
  - `bodyStorageValue`：第四步生成的 XHTML
  - `spaceKey`：从父页面继承
  - `parentId`：从 URL 解析

## 字段提取规则

### 参数"允许为空"判断

- 有 `@NotNull` 或 `@NotBlank` → **否**
- 无以上注解 → **是**

### 忽略父类字段

- 只提取当前类 `class Xxx extends YYY` 中**本类声明**的字段
- `YYY`（如 `BaseRequest`、`BaseDTO`）中的字段**不写入文档**

### 嵌套对象字段展开规则

- 返回参数表格中，若某字段类型为自定义 DTO 对象（非基本类型、非 String、非 List），必须读取该 DTO 类并展开其子字段
- 表格使用**5列**：`参数名 | （空） | （空） | 类型 | 说明`
  - 顶层字段（如 `code`、`data`）：第1列填字段名，第2、3列为空
  - data 子字段（如 `id`、`productInfo`）：第1列为空，第2列填字段名，第3列为空
  - 嵌套对象子字段（如 `productInfo.spuName`）：第1、2列为空，第3列填字段名
- 嵌套展开同样忽略父类字段
- Response JSON 示例中也要同步展开嵌套对象的字段

### 类型映射

- `String` → `String`
- `Long` / `Integer` → `Long` / `Integer`
- `List<String>` → `List<String>`
- `Boolean` → `Boolean`

## 注意事项

- 页面标题使用接口的中文说明（来自 Javadoc），如无中文则使用方法名
- 若一个 Service 接口有多个方法，每个方法生成一个独立的 Confluence 页面
- JSON 示例中字符串用空字符串 `""`，数字用 `0`，列表用 `[]`，布尔用 `false`
- 代码宏的 `language` 参数必须使用 `javascript`，**不能用 `json`**（该 Confluence 版本不支持 json，会报 `InvalidValueException`）

