---
name: export-api
description: 扫描 Java 工程源码自动发现 HTTP API（@RestController/@Controller/@ThriftService），生成 Postman Collection v2.1 JSON，可直接导入 Postman 和 ApiPost。当用户提到"生成 Postman Collection""接口导入 Postman/ApiPost""扫描 Controller 生成接口集合""导出接口""导出 API""把某个方法/接口导出"或直接给出 Java 方法名要求导出时使用。
---

# Java Code → API Discovery → Postman Collection

从 Java 工程源码扫描 HTTP API，生成一份可直接导入 Postman / ApiPost 的
Collection v2.1 JSON。代码是唯一事实来源：接口路径、参数与含义均从源码注解和注释提取。

## 架构

```
Java Code
    ↓  scripts/api_discovery.py（API Discovery）
ApiDefinition[]（method/path/controller/params/body/response/partial_reasons）
    ↓  scripts/postman_exporter.py（Exporter）
scripts/gen_postman.py（CLI + 报告）
    ↓
.postman/<工程名>-api.postman_collection.json   （Collection，含顶层工程名包裹 folder）
.postman/<工程名>.postman_environment.json     （Environment：domain/requestPath）
```

## 前置

- skill 未安装时先运行 `scripts/install.sh`（macOS/Linux）或 `scripts/install.ps1`（Windows），安装后位于 `~/.qoder/skills/export-api/`，以下 `$SKILL` 指代该路径
- 仅需 `python3`（脚本只用 Python 标准库，无 pip/uv/venv 依赖）
- 在 **Java 工程根目录**下执行；重启 Qoder 会话后 skill 才会出现在可用列表

Windows 环境：将 `python3` 换为 `python`，路径中的 `/` 换为 `\`（`$env:USERPROFILE\.qoder\skills\export-api\...`），其余命令相同。

## 执行方式

在 Java 工程根目录下执行：

```bash
# 全工程扫描
python3 "$SKILL/scripts/gen_postman.py" --all

# 指定 Controller（类名/接口名/route，可多次传入）
python3 "$SKILL/scripts/gen_postman.py" --service TaskController

# 指定 Controller 的部分方法
python3 "$SKILL/scripts/gen_postman.py" --service X --methods create detail

# 只给方法名，跨 Controller 全局过滤（不需要指定 --service）
python3 "$SKILL/scripts/gen_postman.py" --methods getQuickPushJobInterviewInfo getQuickPushRebuyOrderInfo

# 其他参数
--root <dir>       工程根目录（默认当前目录）
-o <file>          输出文件（默认 <root>/.postman/<工程名>-api.postman_collection.json）
--title <name>     Collection 名称
--domain <url>     覆盖统一配置 export_api.projects 的域名（带协议；--host 为旧别名）
--request-path     覆盖统一配置 export_api.projects 的网关前缀
--scheme http|https  默认 http
--no-external-jars  跳过从本地 Maven/Gradle 缓存加载 sources jar（默认开启，用于展开外部依赖 DTO）
```

执行后把控制台报告转述给用户（含 discovered/generated/partial 计数与原因）。
产物文件路径必须用 Markdown 链接格式输出，例如：`[project-api.postman_collection.json](file:///absolute/path/to/.postman/project-api.postman_collection.json)`，确保用户可直接点击打开。

### 场景判断

- 用户给出**方法名**（如「导出接口 getXxx createXxx」）→ 直接用 `--methods`，**不要追问 Controller 名**
- 用户给出**类名/Service 名**（如「导出 TaskController」）→ 用 `--service`
- 用户说「全部导出」「生成整个工程的」→ 用 `--all`
- 无法判断范围时默认 `--all`（全量生成不丢接口，用户可在工具中按需筛选）

## 域名与网关前缀

- 统一配置 `export_api.projects`（`~/.zhaopin/team-config.yaml`，经 `~/.zhaopin/team_config.py` 读取）按工程根目录名提供域名与网关前缀，分别写入两个
  collection 变量：`domain`（带协议域名）与 `requestPath`（网关前缀）
- URL 形如 `{{domain}}{{requestPath}}/config/getConfig`，网关前缀显式可见
- 同时产出同名 Environment 文件（domain/requestPath），导入后填充
  ApiPost 环境 / Postman 环境
- 工程未收录时 domain 留空，**不要自行推测域名**；提示用户导入后在
  Postman/ApiPost 环境变量中配置一次 domain 即可全局生效
- 新工程需要收录时，先向用户确认域名与网关前缀，再追加统一配置 `export_api.projects` 条目

## 导入树结构（重要）

ApiPost 导入 Postman Collection 时**不渲染 `info.name`**，会把 collection 的
`item[]` 直接当顶层。因此产物在 `item[]` 里放一个名为工程名的**顶层包裹 folder**，
下级才是各 Service 分组，保证 ApiPost/Postman 导入后都能看到：

```
java-a-jobhunt-hero          ← 顶层包裹 folder（工程名）
├── JobService               ← Service 分组
├── ResumeService
└── ...
```

## 生成规则（必须遵守）

1. **参数值以源码事实为准**：body 示例用类型占位值（String→""、数值→0、布尔→false、
   枚举→第一个常量名），path/query 参数值留空，导入后由用户按业务填写
2. **请求名取自注释**：命名=`METHOD /path（业务含义）`，含义取自 @ApiOperation/
   Javadoc 首句（截断 @param/@return 等标签）；源码无注释时直接用 `METHOD /path`
3. **context-path 取自配置**：只在 application*.yml/properties 中真实找到
   `server.servlet.context-path` 才拼接；找不到或多值冲突时输出 note，路径保持原样
4. **产物保持纯净**：只含接口与变量（无 event/exec），确保 ApiPost/Postman 导入兼容
5. **部分解析进报告**：DTO 位于外部依赖、路径变量对不上 @PathVariable 等情况
   记入 partial_reasons 并在报告说明，单接口失败不中断整体生成

## 导入方式（告知用户）

```
Postman：Import → 上传 Collection JSON；再 Import → 上传 Environment JSON
ApiPost：导入数据 → 数据来源选 Postman → 上传 Collection JSON；
         环境同理导入 Environment JSON
```

导入后需配置：domain（未收录工程）、按实际业务填写参数值。
导入步骤由用户在 Postman/ApiPost 中手动完成。

## 解析行为说明

- 外部依赖（jar 包）中的 DTO 记为 partial 并附原因，用户可按报告在工具中手动补参
- 响应类型写入请求 description 供调试参考，响应示例以实际请求结果为准
- Validation 约束写入 description 作为字段说明
- 同名重载方法解析第一个声明

## 附加资源

- 完整使用手册（两种调用方式、CLI 参数、域名配置、生成与解析规则、控制台报告、
  实测数据）见 [references/usage.md](references/usage.md)；回答用户关于参数、
  产物或导入配置的问题时读取。

## 统一配置

配置来源 `~/.zhaopin/team-config.yaml`（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖路径；`--domain` / `--request-path` 命令行参数优先于配置文件）：

| 键 | 用途 |
|----|------|
| `export_api.projects` | 工程根目录名 → `{domain, requestPath}` 注册表（JSON 对象） |
