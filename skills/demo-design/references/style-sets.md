# 风格集总览与注册表

> 注明：以下三套风格集为**参考风格集，源自其他团队项目，非求职侠项目的视觉规范**；可按 `references/capture-style.md`（工作流 C）流程沉淀求职侠自己的风格。

本 skill 提供已沉淀的页面视觉规范（风格集）。当前注册三套，对应智联卓聘的三条业务线；新增风格按 `references/capture-style.md`（工作流 C）的流程产出后在此登记。每套风格集的构成固定：`AGENTS.md`（索引）+ `design/`（7 份组件规范）+ `menu.html`（可视化基线）。

## 1. 风格注册表（风格与工程映射）

| 风格 | 别称 | 目标工程 | 参照页面 | UI 组件库 | 主色 | 组件类前缀 |
| --- | --- | --- | --- | --- | --- | --- |
| `rpo-web` | 启明星、启明星端 | `rpo-web-v3` | `pages/talent.search`（人才库搜索） | Element Plus 2.13.2 | `#426EFF` | `el-*` |
| `hunter-bpc` | 卓聘 b 端、b 端 | `node-highpin-hunter-bpc` | `pages/resume.dispatch`（简历分发） | Ant Design Vue 3.2.20（+ Vant 用于活动页） | `#426EFF` | `ant-*` |
| `r-web` | 猎头端、猎头 h 端、h 端、卓聘 h 端 | `node-crm-r-web` | `pages/recommend.resume.new`（推荐简历） | Ant Design Vue 3.2.13（主）+ Element Plus 2.2.22（辅）+ `@zpfe/datanormalization-components-vue3-b` | `#FF3C4E` | `ant-*` / `s-*` |

别称来源于团队日常口径：**启明星 = rpo-web（RPO 端）、h 端 = r-web（猎头端，node-crm-r-web）、b 端 = hunter-bpc（卓聘 B 端）**。沟通与问答中遇到这些词按本表归一；「猎头」单说时默认指 h 端（r-web）。

> 表中「组件类前缀」与 `design/*.md` 的写法均为**组件库原生前缀**（Element Plus `el-*`、AntD `.ant-*`）；组件层直接照写这些类名，布局与演示壳层一律 `app-` 前缀。

**已沉淀风格对应的工程均未引入 echarts**，因此都没有图表规范。

## 2. 关键差异速查

| 维度 | rpo-web | hunter-bpc | r-web |
| --- | --- | --- | --- |
| 页面底色 | `#F4F5F8` | `#F2F3F7` | `#F4F4F8` |
| 面板圆角 | 12px | 12px | 16px |
| 按钮圆角 | 8px | 4px（全局）/ 8px（业务覆写） | 8px |
| 弹窗圆角 | 10px（大弹窗 12px） | 16px | 16px |
| 弹窗标题栏 | 56px，底 `#F8F9FC` | 73px，渐变 `#E0F2FF → #F2F3F7` | 70px，渐变 `#FFEAEC → #FFF` |
| 表头 | 底 `#F8F9FC`、`#4E5366`、500 字重 | 底随页面（`#F2F3F7` 等）、**无竖分隔线** | 底 `#F2F3F7`、12px / 400 字重、行高 40px |
| 分页 | 项 1px `#EDEFF7` 描边、圆角 6px、白底 | AntD 默认 + 指示条 | 居中、28×28 透明底、圆角 8px、当前页 `#FF3C4E` |
| 菜单形态 | 左侧栏 188px / 折叠 56px | 顶栏 56px + 左侧菜单 | 顶栏 56px（1200px 居中，居中 24px 短下划线） |
| 正文字号 | 14px | 14px | **13px**（弹窗与下拉 14px） |

完整的数值表在各风格的 `design/foundation.md`。

## 3. 数值来源与置信度

| 风格 | MasterGo 设计稿 | 代码核对范围 | 置信度 | 待复核 |
| --- | --- | --- | --- | --- |
| `rpo-web` | file `198175420007676` / page `1:55753`（用户提供） | `rpo-web-v3/styles/*`、`pages/talent.search/*`、`extensions/shared-modules/aside-layout` | 高 | 大弹窗圆角 12px 取自代码注释 |
| `hunter-bpc` | file `166256048661734` / page `329:70149`（首页 `491:029730`、下单必读弹窗 `491:031158`、订单 List `491:025641`） | `common/styles/basic.less`、`pages/resume.dispatch/*`、`common/components/layout/*` | 高 | 主色双值需产品确认 |
| `r-web` | file `200427415033793` / page `3:10079` —— **不可达（DSL 数据转换异常）** | `pages/talent.search/styles/*`（新版 token）、`pages/recommend.resume.new/*`、`common/styles/basic.less` | 中（全部为代码实现值） | 表格为新版体系未覆盖项（由存量实现推导）；弹窗 70px 标题栏、13px 基准字号待设计稿复核 |

`r-web` 的 MasterGo 稿打不开时**不要阻塞流程**：风格集已自带完整数值，只需在交付说明里标注置信度与待复核项。

## 4. 已知冲突项（迁移期必读）

| 风格 | 冲突 | 存量值 | 采用 |
| --- | --- | --- | --- |
| `hunter-bpc` | AntD 主题色 vs 业务用色 | `#587CF7`（`ConfigProvider.config`） | **`#426EFF`**（`basic.less` 与业务样式实际取值） |
| `r-web` | AntD 主题色 vs 新版设计 token | `#DD001B`（`ConfigProvider.config`） | **`#FF3C4E`**（`$search-primary`），页面入口显式覆盖 |
| `r-web` | 分页 | 底 `#F4F5F8` / 当前页 `#DD001B` / 右对齐 | 透明底 / 当前页 `#FF3C4E` / **居中** |
| `r-web` | 输入框聚焦 | AntD 默认主色光晕 | `box-shadow: none`，仅边框变 `#FF3C4E` |

`hunter-bpc` 与 `r-web` 的冲突源于工程级主题色未随设计升级，新代码必须显式覆盖，不能依赖组件库默认值。完整冲突清单见各风格 `design/foundation.md` 的冲突章节。

## 5. MasterGo 溯源方式

需要用设计稿复核时，用 MasterGo MCP 拉取页面图层：

- 工具：`mcp__getPageLayers`（入参 `fileId` + `layerId`，支持 `json` / `yaml` / `tree` 格式）
- `fileId` 取 URL 中 `/file/<fileId>` 段，`layerId` 取 `page_id` 或 `layer_id` 参数
- 返回「DSL数据转换异常」说明该页不可解析，属设计稿侧问题，重试无意义，按代码实现值继续并标注置信度

## 6. 风格集维护

维护动作优先用 `scripts/manage-styles.py`，不要手改多份文件：

- **列表展示**：`python3 scripts/manage-styles.py list` —— 输出全部风格的 ID / 别称 / 目标工程 / 主色 / 文件完整性 / 参照页面，并交叉校验 `assets/` 目录与本文第 1 节注册表（缺文件、漏注册、僵尸注册都以警告列出）。
- **改名 / 改别称**：`python3 scripts/manage-styles.py rename <旧ID> <新ID> [--alias "别称1、别称2"] [--apply]` —— 默认 dry-run 只打印变更清单；`--apply` 执行全局一致性替换（目录名 + 本 skill 内全部引用，按词边界匹配，不会误伤 `rpo-web` 等含同子串的名字）并同步别称三处（`AGENTS.md` 别称行 / 本文第 1 节注册表 / `SKILL.md` A1 表）；**仅改别称**时旧新 ID 传相同值。执行后本文第 1 节的「别称来源于团队日常口径」段落需人工复核。

修改一套风格时保持四处一致，避免规范自相矛盾：

1. `design/foundation.md` 的 token 表（色板 / 圆角 / 字号 / 间距）
2. 同一份 `foundation.md` 末尾的代码片段与冲突清单
3. 受影响的 `design/<组件>.md` 数值表
4. `menu.html` 的 `:root` 变量（**它是唯一可视化基线**，规范改了这里必须同步）

新增风格集：走工作流 C（`references/capture-style.md`）—— 浏览器实测目标页面数值 → 按现有结构生成 9 个文件（`AGENTS.md` 第 1 节写清组件库与主色来源；工程主题色与实测值冲突时单列「主色取值（重要冲突项）」一节；组件索引写全，弹窗 / 表格 / 分页**必须**逐项指明对应文件）→ 在本文第 1、2、3 节登记该风格的映射、差异与置信度。
