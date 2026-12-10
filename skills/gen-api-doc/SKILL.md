---
name: gen-api-doc
description: 自动分析 Java Thrift RPC 接口的入参/出参 DTO，生成标准化接口文档并写入 Confluence wiki。当用户提到"生成接口文档"时使用。
---

# 生成 Thrift 接口文档到 Confluence wiki

从 Java 工程的 Thrift Service 接口方法出发，用 Python 脚本提取 DTO 字段定义并生成 `api_data.json` 骨架，AI 补充语义字段，Python 渲染为 Confluence 页面并发布到 wiki.zhaopin.com。

## 前置

- skill 未安装时先运行 `scripts/install.sh`（macOS/Linux）或 `scripts/install.ps1`（Windows），安装后位于 `~/.qoder/skills/gen-api-doc/`，以下 `$SKILL` 指代该路径
- 在 **Java 工程根目录**下执行（需要 `api/src/main/java` 路径可访问）
- render.py 需要工程根目录下的 `.ai/gen-wiki-doc.yaml`（预上线/线上域名等配置，缺失时脚本会输出创建指引）；`requestPath` 可留空（写 `requestPath: ""`，表示无路径前缀，渲染时域名后直接拼 route）

### Windows 命令对照

Windows（PowerShell）下 `$SKILL` 为 `$env:USERPROFILE\.qoder\skills\gen-api-doc`，venv 解释器是 `.venv\Scripts\python.exe`（不是 `bin/python`）：

| 步骤 | macOS / Linux | Windows (PowerShell) |
|------|---------------|----------------------|
| Step 1 | `python3 "$SKILL/scripts/fetch_sources.py" <METHOD>` | `python "$env:USERPROFILE\.qoder\skills\gen-api-doc\scripts\fetch_sources.py" <METHOD>` |
| Step 3 | `"$SKILL/.venv/bin/python" "$SKILL/scripts/render.py"` | `& "$env:USERPROFILE\.qoder\skills\gen-api-doc\.venv\Scripts\python.exe" "$env:USERPROFILE\.qoder\skills\gen-api-doc\scripts\render.py"` |
| Step 4 | `"$SKILL/.venv/bin/python" "$SKILL/scripts/publish.py"` | `& "$env:USERPROFILE\.qoder\skills\gen-api-doc\.venv\Scripts\python.exe" "$env:USERPROFILE\.qoder\skills\gen-api-doc\scripts\publish.py"` |
| Step 5 | `python3 ~/.qoder/skills/zhaopin-wiki-req-interface-link/scripts/req_link_page.py ...` | `python "$env:USERPROFILE\.qoder\skills\zhaopin-wiki-req-interface-link\scripts\req_link_page.py" ...` |

注意事项：

- 带引号的 exe 路径在 PowerShell 里 MUST 用调用运算符 `&` 前缀；venv 未装依赖时先运行 `scripts/install.ps1`
- 凭据文件：`~/.zhaopin/credential` 对应 `%USERPROFILE%\.zhaopin\credential`
- 各 Python 脚本已内置 UTF-8 控制台输出兜底，中文不会因 cp936 报 `UnicodeEncodeError`
- 多行参数（Step 5 的 `--items`）在 cmd/PowerShell 下易被引号与换行破坏，Windows 下 MUST 改用 `--items-file items.txt`（UTF-8 编码）

---

## Step 1：生成 api_data.json 骨架

从用户输入获取两个参数：

| 参数 | 说明 | 示例 |
|------|------|------|
| `METHOD_NAME` | Thrift Service 接口方法名（支持多个，批量生成） | `listRecommendDirections` |
| `PARENT_PAGE_ID` | 父页面 ID；缺省用统一配置 `gen_api_doc.default_parent_page_id`，**配置为空时必须向用户询问并获确认**，传参可覆盖 | `526385159` |

- 父页面 ID 可从 URL 提取：`https://wiki.zhaopin.com/pages/viewpage.action?pageId=526385159` → `526385159`
- **METHOD_NAME 缺失时必须主动追问**，不继续执行；PARENT_PAGE_ID 未提供时先读统一配置默认值，**默认值为空则必须向用户询问目标父页面并获明确确认后才能发布**，不得自行猜测目录

### 运行命令（单方法）

```bash
SKILL=~/.qoder/skills/gen-api-doc
python3 "$SKILL/scripts/fetch_sources.py" <METHOD_NAME>
```

脚本在当前目录生成 `api_data.json` 骨架，控制台输出摘要（SERVICE、字段数、route 来源）。

### 运行命令（批量）

```bash
# 方式一：多个方法名
python3 "$SKILL/scripts/fetch_sources.py" <M1> <M2> <M3> ...

# 方式二：提取某接口的全部方法（接口名或实现类名均可）
python3 "$SKILL/scripts/fetch_sources.py" --service ResumeDirectionService
```

批量模式为每个方法生成独立的 `api_data_<method>.json`（单方法仍生成 `api_data.json`），控制台按方法逐个输出摘要。

### 文件查找逻辑（impl 优先，注释不全回退父级接口，route 含 @RequestMapping fallback）

fetch_sources.py 按以下顺序定位方法与注释：

1. **动态发现多模块**：脚本自动扫描 `api/src/main/java/com/zhaopin/` 下的子包目录名（如 `jobhunt`），对每个子包名检查同级目录下是否存在 `{子包名}/src/main/java`，存在则加入搜索路径。**始终包含 `api/src/main/java`**（接口/DTO 定义所在）
2. **优先查找 impl 结尾的实现类**（如 `ResumeDirectionServiceImpl.java`，可能位于 jobhunt 等非 api 模块）：
   - 从实现类 `@ThriftService(group=..., service=...)` 提取 `route`，找不到时回退 `@RequestMapping(path=.../value=.../裸字符串路径）`
   - 从方法 `@ApiOperation(value=..., notes=...)` 提取 title（value）/description（notes），无 `@ApiOperation` 时用方法 Javadoc
3. **注释信息不全时，回退到它 implements 的父级接口**：
   - 实现类方法无 `@ApiOperation`、无 Javadoc，或 notes 缺失时，从 `implements ResumeDirectionService` 找到接口文件（api 模块的 `@ThriftInterface`），用接口方法 Javadoc 补充 title/description（含 `@param`/`@return` 描述）
4. **实现类中找不到方法时**，回退到 `@ThriftInterface` 接口文件查找

**示例（java-a-jobhunt-hero 工程，示意）**：

```java
// jobhunt/src/main/java/com/zhaopin/a/jobhunt/service/resume/ResumeDirectionServiceImpl.java（实现类，注释不全）
@ThriftService(group = "plat", service = "resumeDirection")
public class ResumeDirectionServiceImpl extends BaseService implements ResumeDirectionService {
    @Override
    @ApiOperation(value = "求职方向保存")  // 只有 value，无 notes → 注释不全
    @PostMapping(value = "/saveJobDirection")
    public SaveJobDirectionDTO saveJobDirection(SaveJobDirectionRequest request) {...}
}

// api/src/main/java/com/zhaopin/a/jobhunt/service/resume/ResumeDirectionService.java（父级接口，注释完整）
@ThriftInterface
public interface ResumeDirectionService {
    /**
     * 求职方向保存
     *
     * @param request 保存请求（用户ID、方向名称、期望城市）
     * @return 保存结果
     */
    SaveJobDirectionDTO saveJobDirection(SaveJobDirectionRequest request);
}
```

上例 `saveJobDirection` 的生成结果：title = `求职方向保存`（来自 impl 的 @ApiOperation value），description = `求职方向保存 保存请求（用户ID、方向名称、期望城市） 保存结果`（notes 缺失，回退接口 Javadoc 补齐）；route = `/resumeDirection`（来自 impl 的 @ThriftService）。

**`@RequestMapping` 回退示例（示意，以 java-a-jobhunt-hero 为例）**：

```java
// jobhunt/src/main/java/com/zhaopin/a/jobhunt/service/cli/CliDirectionStatServiceImpl.java
@ThriftService(group = "plat", service = "cli", version = "1.0.0")
@RequestMapping("/cli")                                          // ← route fallback
public class CliDirectionStatServiceImpl implements CliDirectionStatService {
    @Override
    @PostMapping("/listDirectionStatPage")
    @ApiOperation(value = "查询求职方向统计（CLI 工具调用）",
            notes = "按时间段分页查询方向探索任务 + 顶部 summary；时间跨度 ≤ 31 天，pageSize ≤ 100")
    public DirectionStatPageResponse listDirectionStatPage(...) { ... }
}
```

上例 `listDirectionStatPage` 的 route 提取过程：`@ThriftService(service="cli")` → `cli` → route = `/cli`（脚本优先走 @ThriftService）；即使去掉 @ThriftService，`@RequestMapping("/cli")` 也会被正确提取。

**骨架已确定性生成的内容**：`service_name`、`method_name`、字段的 `index/name/type/required`、`desc`（优先级：字段 Javadoc → `@ApiModelProperty(value=...)` → 通用字段名映射 fileName/fileUrl/fileUid，仅补空不覆盖）、response/request 嵌套 `children`（不限制嵌套层数，递归展开直到叶子字段；visited 集合防路径循环引用，自引用树只展开一层、兄弟节点可重复展开；支持 extends 继承，父类字段在前子类在后；无 `@ThriftField` 的纯 Swagger DTO 也支持，index 按声明顺序；公共类型 Page/PageInfo/MiniBean 取固定结构）、`title`（方法注释第一句，可能为空）、`route`（优先级：`@ThriftService(service=...)` → `@RequestMapping(path=.../value=.../裸字符串路径）`，优先实现类，其次接口；都找不到则留空）、`http_method`（实现类方法上的 `@PostMapping/@GetMapping/@PutMapping/@DeleteMapping` 注解优先，回退方法名前缀推断：get/list/query → GET，其余 POST）、`request_example`/`response_example`（按字段类型与命名语义自动生成通用值，如 id→1、金额→"10000.00"、日期→"2026-08-01"、Long 时间戳字段→毫秒值）。

**仅补空原则**：`http_method` 与两个 example 只在为空时自动填充，人工已填值重跑 fetch 不会被覆盖。

脚本运行结束后输出 **`===== AI 补充提示 =====` 清单**，列出每个方法中需要 AI 审查的项：`title`/`description` 缺失、desc 为空的字段（含完整路径），按清单在 Step 2 处理即可。

---

## Step 2：补充语义字段（编辑 api_data.json）

读取 `api_data.json`（批量模式为逐个读取 `api_data_<method>.json`），用文件编辑补充以下字段：

| 字段 | 状态 | 规则 |
|------|------|------|
| `title` | 脚本已填，可能为空 | 方法的中文描述；为空时按方法名推断，如 `listRecommendDirections` → "获取推荐求职方向列表" |
| `route` | 脚本已填，可能为空 | HTTP 路由前缀，形如 `/task`；**脚本已尝试 `@ThriftService(service=...)` → `@RequestMapping(path/value/裸字符串路径）` 两级 fallback，都失败时（控制台有 Error 提示）必须向用户询问实际路由后填入，禁止自行推断** |
| `http_method` | 脚本已推断 | 查询类 GET / 操作类 POST，审查是否符合实际 |
| `description` | 同 `title` | 与 `title` 相同时按业务理解补充一句详细描述 |
| `request_params[].desc` | 脚本已填，可能为空 | 无 Javadoc 的字段按业务理解补充（脚本末尾 AI 提示清单已列出） |
| `request_example` | 脚本已生成（仅补空） | 审查通用值是否符合业务语义，修正关键字段（合同号、状态枚举、分页对象等） |
| `response_example` | 脚本已生成（仅补空） | 同上 |

**WARN 处理**：脚本打印 `WARN: 找不到 Xxx.java` 时，向用户追问一次是否手动补充该 DTO 的字段；用户不提供则保留现状继续，不要反复追问。

**完成标准（自查后进入 Step 3）**：
- `title`、`route`、`http_method`、`request_example`、`response_example` 全部非空
- 所有 param 的 `type` 保持脚本原值，`index` 保持原始 `@ThriftField(N)` 不重排
- 缺失 DTO 的字段已向用户追问过
- **批量模式**：必须逐个补充所有 `api_data_<method>.json`，全部满足上述标准后才进入 Step 3

---

## Step 3：渲染 XHTML 模板

```bash
# 单方法
"$SKILL/.venv/bin/python" "$SKILL/scripts/render.py"

# 批量渲染（扫描所有 api_data_*.json -> page_body_*.xml）
"$SKILL/.venv/bin/python" "$SKILL/scripts/render.py" --all
```

脚本会对每个 `api_data.json` 做必填字段强校验（`title`、`route`、`http_method`、两个 example），缺失时列出全部错误并退出，按错误列表修正后重跑。

**渲染时自动包装**：返回参数和响应示例会自动包装为固定默认结构——`code`（操作状态）、`message`（操作消息）、`taskId`（任务号）、`time`（操作时间）、`data`（数据），接口的实际返回字段嵌套在 `data` 内。AI 在 Step 2 无需关心包装字段。

输出 `page_body.xml`（批量模式输出多个 `page_body_<method>.xml`），验证非空：`ls -la page_body*.xml`

---

## Step 4：发布到 wiki

```bash
# 单方法：缺省用统一配置默认父页面（gen_api_doc.default_parent_page_id）；配置为空时脚本拒绝执行，须先经用户确认父页面再传 --parent-id
"$SKILL/.venv/bin/python" "$SKILL/scripts/publish.py"
"$SKILL/.venv/bin/python" "$SKILL/scripts/publish.py" --parent-id <PARENT_PAGE_ID>

# 批量发布（扫描所有 api_data_*.json + page_body_*.xml 对）
"$SKILL/.venv/bin/python" "$SKILL/scripts/publish.py" --parent-id <PARENT_PAGE_ID> --all

# 只输出落点计划，不写 wiki
"$SKILL/.venv/bin/python" "$SKILL/scripts/publish.py" --parent-id <PARENT_PAGE_ID> --dry-run
```

**目录定位规则（根目录 = --parent-id 指定的父页面，缺省用统一配置默认父页面；两者皆空时停下追问用户）**：

0. 根目录优先取 --parent-id；未指定时用统一配置 `gen_api_doc.default_parent_page_id`；配置为空时脚本报错退出，AI 须向用户询问父页面并获确认后重试
1. 域名定包：按 `.ai/gen-wiki-doc.yaml` 的 `domain` 建一级包，包名 = 域名去掉 `.zpidc.com`（如 `a-jobhunt-hero`）；已存在则复用
2. 路径定子包：请求路径（`requestPath`+`route`+方法名）剥掉首段网关前缀后，除最后一段外每段建一层子包
3. 子包命名：`<一级包名按 - 切分的最后一段>-<模块段名>`（如 `hero-resume`、`hero-cli`）
4. 文档入最深子包，标题用接口名不变；**已存在同标题页面则更新**（版本号自动 +1）；存在多份同名文档时列出全部链接提醒开发修改重复文档，不创建
5. wiki 标题空间内唯一：同名子包全局复用（合并），不重复创建

批量发布时子页面列表按父包在单轮内缓存，同一子包下多个接口不会重复查询（仅在新建页面后增量更新缓存）；只读查询无额外并发，写入保持串行。

页面标题取自每个 `api_data.json` 的 `title` 字段。脚本输出页面 URL，直接展示给用户：

```
https://wiki.zhaopin.com/pages/viewpage.action?pageId=<页面ID>
```

每个成功发布/更新页面后自动清理对应的 `api_data_<method>.json` 和 `page_body_<method>.xml`，失败页面保留文件以便重试。单方法发布成功后 `api_data.json` 和 `page_body.xml` 会自动清理。

---

## Step 5：提示生成需求接口汇总（zhaopin-wiki-req-interface-link）

发布完成后，**必须主动询问用户**：「是否使用 zhaopin-wiki-req-interface-link 生成需求文档接口汇总？」。

用户同意后：

1. 询问需求名称（汇总页标题）
2. 用本次发布的页面组装接口清单（每行 `页面标题|说明|https://wiki.zhaopin.com/pages/viewpage.action?pageId=<ID>`，说明缺省留空）
3. 运行：

```bash
# 汇总页建在指定目录下（--parent-id 沿用 Step 1 的 PARENT_PAGE_ID；统一配置 wiki_req_interface_link.default_root 当前为空，未指定目录时先向用户询问并获确认）
python3 ~/.qoder/skills/zhaopin-wiki-req-interface-link/scripts/req_link_page.py \
  --requirement "<需求名>" --items-file items.txt [--parent-id <目录id>] [--dry-run]
```

先把接口清单写入 `items.txt`（每行 `页面标题|说明|https://wiki.zhaopin.com/pages/viewpage.action?pageId=<ID>`），用 `--items-file` 传入——清单含中文与多行，内联 `--items` 在 Windows cmd/PowerShell 下会被引号与换行破坏。Windows 解释器与路径见「Windows 命令对照」。

先 `--dry-run` 输出计划再正式执行；汇总页为「名称 | wiki | 说明」三列表格。用户拒绝则跳过本步，直接结束。

---

## 异常处理

| 错误场景 | 处理方式 |
|----------|----------|
| `api/src/main/java` 不存在 | 提示用户在 Java 工程根目录下运行 |
| 方法名在所有实现类/接口中找不到 | 报错并终止，列出已找到的方法名供参考 |
| 找到多个同名方法 | 列出候选（ServiceName.methodName），追问用户选哪个 |
| 未找到 `@ThriftService(service=...)` 且没有 `@RequestMapping` | route 留空，追问用户提供实际路由后填入，禁止推断；注意检查实现类是否在 api 同级的模块内（脚本自动发现 `api/src/main/java/com/zhaopin/` 下的子包名模块），不在时脚本不会搜索到 |
| `WARN: 找不到 XxxDTO.java` | 追问用户是否手动补充该 DTO 字段，不补充则保留占位继续 |
| 凭据文件（统一配置 `credential_files.wiki`）不存在 | 提示创建并写入 `username:password` |
| 401 认证失败 | 提示检查凭证是否正确 |
| 同名页面已存在 | 自动更新已有页面（版本号 +1，保留其当前位置） |
| 同名页面存在多份 | 列出全部链接，提醒开发修改重复文档，本次不创建 |
| 同名子包已存在 | 自动复用已有页面（wiki 标题空间内唯一，全局搜索合并） |
| `render.py` 校验失败 | 按脚本列出的错误列表修正 api_data.json 必填字段 |
| 批量中个别方法失败 | 修正对应 `api_data_<method>.json` 后重跑 `render.py --all` + `publish.py --all`（已发布成功的页面会因同名跳过，不会重复创建） |

---

## api_data.json 完整示例（AI 补充后的形态）

```json
{
  "title": "获取推荐求职方向列表",
  "service_name": "ResumeDirectionService",
  "method_name": "listRecommendDirections",
  "route": "/resumeDirection",
  "http_method": "POST",
  "description": "获取推荐求职方向列表",
  "request_params": [
    {
      "index": 1,
      "name": "userId",
      "type": "Long",
      "required": false,
      "desc": "用户id",
      "children": []
    },
    {
      "index": 2,
      "name": "resumeId",
      "type": "Long",
      "required": false,
      "desc": "简历id",
      "children": []
    },
    {
      "index": 3,
      "name": "selectTab",
      "type": "Integer",
      "required": false,
      "desc": "选中的标签 1-推荐方向 2-已选方向",
      "children": []
    },
    {
      "index": 4,
      "name": "pageIndex",
      "type": "Integer",
      "required": false,
      "desc": "页码",
      "children": []
    },
    {
      "index": 5,
      "name": "pageSize",
      "type": "Integer",
      "required": false,
      "desc": "每页数量",
      "children": []
    }
  ],
  "response_params": [
    {
      "name": "directionItems",
      "type": "List<ListRecommendDirectionItemDTO>",
      "desc": "求职方向列表",
      "children": [
        {"name": "id", "type": "Long", "desc": "方向id", "children": []},
        {"name": "directionName", "type": "String", "desc": "方向名称", "children": []},
        {"name": "expectedCity", "type": "String", "desc": "期望城市", "children": []},
        {"name": "matchScore", "type": "String", "desc": "匹配度", "children": []},
        {"name": "recommendReason", "type": "String", "desc": "推荐理由", "children": []}
      ]
    },
    {
      "name": "total",
      "type": "Long",
      "desc": "总条数",
      "children": []
    }
  ],
  "request_example": "{\n  \"userId\": 10001,\n  \"resumeId\": 20001,\n  \"selectTab\": 1,\n  \"pageIndex\": 1,\n  \"pageSize\": 20\n}",
  "response_example": "{...渲染时自动包装为固定结构，见下方说明...}"
}
```

---

## 渲染后的响应结构（自动包装）

`render.py` 渲染时自动将接口返回参数和响应示例包装为以下固定结构，接口的实际返回字段放在 `data` 内。AI 在 Step 2 无需关心包装字段，直接按原有流程补充 `api_data.json` 即可：

```json
{
  "code": 200,
  "message": "操作成功",
  "taskId": "TASK00000000001",
  "time": "2026-08-17 10:00:00",
  "data": {
    // 接口的实际返回字段
  }
}
```

---

## Skill 文件结构

安装后位于 `~/.qoder/skills/gen-api-doc/`：

| 文件 | 用途 |
|------|------|
| `SKILL.md` | 本文件，AI 执行步骤说明 |
| `scripts/fetch_sources.py` | Step 1：提取 DTO 字段并生成 api_data.json 骨架（支持批量/--service，impl 优先查找，**动态发现多模块**：自动扫描 `api/src/main/java/com/zhaopin/` 下子包名对应的模块目录，嵌套 DTO 递归展开 + 公共类型白名单，route 支持 `@ThriftService(service=...)` → `@RequestMapping` 两级 fallback，http_method/示例值仅补空自动生成，输出 AI 补充提示） |
| `scripts/render.py` | Step 3：渲染 XHTML 模板（含必填字段校验，支持 --all 批量） |
| `scripts/publish.py` | Step 4：发布到 Confluence（标题取自 api_data.json，支持 --all 批量、--update 更新、同名预检跳过） |
| `scripts/install.sh` | 安装脚本 |
| `assets/api-doc-template.xml.j2` | Jinja2 模板 |

---

## 统一配置

本 skill 从 `~/.zhaopin/team-config.yaml` 读取以下配置（读取器 `~/.zhaopin/team_config.py`，Python 内 `cfg("section.key")`，缺失即报错退出，无硬编码回退；环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径）。优先级：CLI 参数 > 配置文件。

| 键 | 用途 |
|------|------|
| `gen_api_doc.default_parent_page_id` | publish.py `--parent-id` 缺省时的默认父页面 ID；当前为空 = 无默认，发布前必须用户输入并确认 |
| `urls.wiki` | Confluence wiki 基地址（WIKI_BASE） |
| `credential_files.wiki` | wiki 凭据文件路径（username:password，使用时 expanduser；凭据内容不进配置） |
