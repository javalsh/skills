# export-api

> Java Code → API Discovery → Postman Collection v2.1

扫描 Java 工程源码，自动发现全部 HTTP API（`@RestController` / `@Controller` /
`@ThriftService`），生成可直接导入 **Postman** 和 **ApiPost** 的 Postman Collection
v2.1 文件 + 配套 Environment 文件。解决"工程有大量 Controller/API 时，人工维护
Postman 集合成本高"的问题。

Skill 专注一件事：从代码生成可导入的 API 集合；请求执行、场景编排等
调试能力由 Postman/ApiPost 本身完成。

## 如何使用 Skill

两种调用方式，产物完全相同：

### 方式一：对话触发（推荐）

在 Qoder 对话中直接用自然语言提需求，命中以下表述时 Agent 自动加载本 Skill
并按 SKILL.md 规则执行：

- "生成 Postman Collection" / "生成这个工程的 API 测试文件"
- "接口导入 Postman/ApiPost" / "把 XXService 的接口导出到 ApiPost"
- "扫描 Controller 生成接口集合"

示例：

> 生成 java-a-jobhunt-hero 的 Postman Collection，我要导入 ApiPost

Agent 会自动完成：运行扫描脚本 → 原样转述控制台报告（计数与 partial 原因）→
告知产物路径与导入步骤；未收录工程会先向你确认域名与网关前缀再生成。

### 方式二：直接跑 CLI

无 Agent 的场景（脚本、CI、手工）直接执行 `scripts/gen_postman.py`，
命令与导入步骤见下文[快速开始](#快速开始)。

## 目录结构

```
export-api/
├── SKILL.md                  # Agent 执行规则（对话触发入口）
├── agents/
│   └── openai.yaml           # Codex/OpenAI Agent 展示名与默认提示
├── references/
│   └── usage.md              # 本文档（完整使用手册）
└── scripts/
    ├── api_discovery.py      # API Discovery：Java Code → ApiDefinition[]
    ├── postman_exporter.py   # Exporter：ApiDefinition[] → Collection v2.1 / Environment
    ├── gen_postman.py        # CLI 入口 + 控制台报告
    ├── install.sh            # macOS/Linux 一键安装到 ~/.qoder/skills/export-api/
    └── install.ps1           # Windows PowerShell 一键安装
```

仅依赖 Python 3 标准库，无第三方包。

## 快速开始

### 1. 生成（在 Java 工程根目录下执行）

```bash
SKILL=<本目录绝对路径>

# 全工程扫描（产物默认写到 <工程根>/.postman/）
python3 $SKILL/scripts/gen_postman.py --all

# 只导出指定 Controller（类名/接口名/route，Impl 后缀自动兼容）
python3 $SKILL/scripts/gen_postman.py --service TaskController

# 指定 Controller 的部分方法
python3 $SKILL/scripts/gen_postman.py --service TaskController --methods create detail
```

一次产出两个文件：

| 文件 | 用途 |
|------|------|
| `.postman/<工程名>-api.postman_collection.json` | Collection：顶层 folder = 工程名 → 按 Controller 分组 → 请求 |
| `.postman/<工程名>.postman_environment.json` | Environment：domain/requestPath（collection 变量不算环境，需一并导入） |

### 2. 导入

- **Postman**：Import → 上传 Collection JSON；再 Import → 上传 Environment JSON
- **ApiPost**：导入数据 → 数据来源选 Postman → 上传 Collection JSON；环境同理导入 Environment JSON

导入后树状结构顶层为工程名，其下按 Controller 分组：

```
java-a-jobhunt-hero
├── JobService (13)
│   ├── POST /job/listLatestTopJob（查询最新 Tab 顶部区域）
│   └── ...
└── ResumeService (8)
```

### 3. 导入后配置

- 已收录工程：domain/requestPath 已带值，可直接发请求
- 业务参数：路径变量与 query 参数值均留空（以源码事实为准），导入后按实际情况填写
- 环境激活时环境值覆盖 collection 变量（Postman 优先级），切换 dev/qa/prod 只需新建环境改 domain

## CLI 参数

| 参数 | 说明 |
|------|------|
| `--all` | 扫描全部 Controller / @ThriftService（与 --service/--methods 至少选一） |
| `--service` | 指定 Controller，可多次传入（类名/接口名/route，Impl 后缀自动兼容） |
| `--methods` | 方法名过滤，可跨 Controller |
| `--root` | 工程根目录，默认当前目录 |
| `-o/--output` | 输出文件，默认 `<root>/.postman/<工程名>-api.postman_collection.json` |
| `--title` | Collection 名称，默认工程根目录名 |
| `--domain` | 服务域名（带协议），覆盖统一配置 export_api.projects；不带协议时补 `--scheme`；`--host` 为旧别名 |
| `--request-path` | 网关前缀（如 /jobhunthero），覆盖统一配置 export_api.projects |
| `--scheme` | http/https，默认 http |
| `--no-external-jars` | 禁用从本地 Maven/Gradle 缓存加载 sources jar 展开外部 DTO（默认开启） |

## 域名与网关前缀

统一配置 `export_api.projects`（`~/.zhaopin/team-config.yaml`，经 `~/.zhaopin/team_config.py` 读取）按**工程根目录名**匹配，域名带协议。当前配置值：

```json
{
  "java-a-jobhunt-hero": { "domain": "http://a-jobhunt-hero.zpidc.com", "requestPath": "/jobhunthero" }
}
```

- `domain` 变量 = 域名归一化结果（来自统一配置 export_api.projects 或 `--domain`）：已带协议原样使用、不带协议补 `--scheme`、去尾部斜杠
- `requestPath` 变量 = 网关前缀，**显式出现在每个 URL 中**：
  `{{domain}}{{requestPath}}/config/getConfig`，导入后一眼可见网关前缀
- **未收录工程**：生成不受影响，domain/requestPath 留空串，报告注明"未收录在
  统一配置 export_api.projects，domain 留空待手动配置"；导入后 URL 解析为相对路径、直接发送会失败，
  需在环境/变量中配置一次。不推测域名，确认后可收录进统一配置 export_api.projects

## 产物结构与命名

| 项 | 规则 |
|----|------|
| 层级 | 顶层包裹 folder = 工程名（ApiPost 导入预览不渲染 `info.name`，把 `item[]` 直接当顶层）；其下按 Controller 分组 |
| 分组名 | 接口名优先，否则类名去 Impl；类/接口 Javadoc 有业务描述时为 `类名 描述` |
| 请求名 | `业务含义（METHOD /path）`，含义取自 `@ApiOperation.value`/方法 Javadoc 首句；源码无注释含义时直接用 `METHOD /path` |
| 变量 | collection 级 `domain`/`requestPath`，同名 Environment 文件同值；环境激活时环境值覆盖 collection 变量 |
| 脚本 | 产物只含接口与变量，确保 ApiPost/Postman 导入兼容 |

## 解析规则

| 项 | 规则 |
|----|------|
| 入口类 | `@RestController` / `@Controller` / `@ThriftService`（注解存在性检测会剔除注释干扰） |
| 路径 | context-path（配置中真实找到才拼）+ 类级 `@RequestMapping` + 方法级 mapping；Thrift 类无类级前缀时用 `/service名` |
| HTTP Method | 方法级注解优先；Thrift 方法无注解时按方法名前缀推断（get/list/query/find/search→GET，其余→POST），**入参含对象时定为 POST**（Thrift HTTP 仅 POST + application/json 解析 JSON body，GET 只从 query 取参），推断与修正均在 description 注明 |
| PathVariable | URL 用 `:taskId` 形式 + `url.variable` 数组，值留空 |
| RequestParam | query 参数；`required=false` 或有 defaultValue 标记"非必填" |
| RequestBody | DTO 递归展开为 JSON 骨架（含循环引用防护）；对象入参无 `@RequestBody` 也按 body 处理（Thrift 网关惯例）。对象判定：模型后缀大小写不敏感（DTO/Dto、VO/Vo、Request/Condition/Info/Record/Bo 等），或无后缀但项目内声明为 class；标量与 enum/interface 走 query |
| 示例值 | 类型占位值：String→`""`、数值→`0`、布尔→`false`、枚举→第一个常量名、List→单元素、Map→`{}` |
| Enum | 完整可选值写入 description（如 `枚举: NORMAL/URGENT/SYSTEM`） |
| Validation | `@NotNull/@NotBlank/@NotEmpty`→必填；`@Size/@Min/@Max/@Pattern`→约束写入 description 作为字段说明 |
| Response | 解包 `ResponseEntity<T>`/`Result<T>`/`PageResult<T>` 等，类型写入 description 供调试参考 |
| 失败处理 | 外部依赖 DTO、路径变量不匹配等记为 partial，附原因，不中断整体；外部 DTO 展开不出示例时产物仍写 Content-Type 与空 body 骨架 `{}`，报告注明字段需手填 |

## 控制台报告

生成结束输出报告（计数、产物路径、需手动配置项、partial 原因），Agent 使用时原样转述：

```
API Collection Generation Result

Controller scanned: 1
API discovered: 1
Successfully generated: 1
Partially generated: 0

Generated:
<工程根>/.postman/<工程名>-api.postman_collection.json

Environment file (import together for 环境/Variables):
<工程根>/.postman/<工程名>.postman_environment.json

Need manual configuration:
- domain（当前值: ...，来源: ...）
- requestPath（当前值: ...，网关前缀，URL 中显式可见）
- 业务参数（路径变量与 query 参数值均留空，请按实际情况填写）

Partially parsed APIs:（存在 partial 时输出）
- POST <路径>
    原因: DTO 定义位于当前项目之外: XxxRequest
    产物: body 已写空骨架 {}（含 Content-Type），字段需手填
```

## 解析行为说明

- 外部依赖（jar）中的 DTO 记为 partial 并附原因；产物仍写 Content-Type 与空 body
  骨架 `{}`，字段由用户按接口文档手填
- 同名重载方法解析第一个声明
- context-path 多值冲突时路径保持原样，报告中说明
- ApiPost 导入后确认 `{{domain}}{{requestPath}}` 两变量连写与环境覆盖优先级符合预期

## 实测参考（java-a-jobhunt-hero）

- `--service ResumeService`：8 接口，全部成功生成，约 0.4 秒
- `--all`：16 Controller / 50 接口（成功 50、partial 0）；
  domain/requestPath 自动取统一配置 export_api.projects（`http://a-jobhunt-hero.zpidc.com` + `/jobhunthero`）
