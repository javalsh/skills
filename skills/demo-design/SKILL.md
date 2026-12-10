---
name: demo-design
description: 用已沉淀的视觉规范（当前 rpo-web / hunter-bpc / r-web 三套风格集）产出高保真页面 demo、把已有 HTML 文件 / demo 目录整体改造成某套风格，或分析一个可访问页面（线上系统 / 本地页面）的 UI 并沉淀为新的风格集放进 assets/。当用户要求"做页面 demo / 出个 demo / 快速搭个高保真页面 / 按某个工程的风格写个页面 / 让这个页面看起来和 rpo-web（或 hunter-bpc、r-web）一致 / 出一版能演示的页面 / 写个菜单导航页面"，或要求"把已有页面或目录改造成某风格 / 统一这批 demo 的视觉风格 / 把这套 AntD 页面改成 Element Plus 风格"，或要求"分析这个网页的 UI / 把这个页面的样式沉淀成一套风格 / 采集这个页面的设计规范放进风格库 / 照某个 URL 新增一套风格"，或要求"列一下现有风格 / 看风格库 / 把某套风格改名或改别称"时使用。新建时先问答确认风格、目标工程与产出形态（零依赖纯 HTML / CDN 组件库版），再复制风格集的 AGENTS.md 索引与 design/*.md 规范，按「类名口径」生成页面；改造时先读原页面提取功能规格（只看功能、不搬旧代码），再按目标风格从零复刻为 Vue + 组件库 CDN 版并输出副本（告知路径）；沉淀风格时用浏览器实测页面量测 token 与组件数值，并用命名问答确认风格 ID 与别称，生成与现有风格同构的新风格集并注册；最后都用 menu.html 对标校验。
---

# 生成或改造高保真页面 demo

> 注明：当前三套风格集（`rpo-web` / `hunter-bpc` / `r-web`）为**参考风格集，源自其他团队项目，非求职侠项目的视觉规范**；可按工作流 C（`references/capture-style.md`）流程沉淀求职侠自己的风格。

已沉淀的风格集以「风格集」的形式随本 skill 提供（当前：`rpo-web` / `hunter-bpc` / `r-web`，注册表见 `references/style-sets.md` 第 1 节；可持续新增）：**每套风格包含 1 份 `AGENTS.md` 索引 + 7 份 `design/*.md` 组件规范 + 1 个自包含 `menu.html` 视觉基线页**。先判断用户属于哪条工作流：

- **工作流 A（新建）**：从零做页面 → 问答定风格与产出形态 → 落地规范文件 → 按规范写页面 → 用 menu.html 对标
- **工作流 B（改造）**：已有写好的 HTML 或 demo 目录，要「改造 / 统一 / 对齐某风格」→ 理解功能 → 从零复刻（Vue + CDN 版）→ 输出副本 → 对标
- **工作流 C（沉淀新风格）**：分析一个可访问页面（线上系统 / 本地页面）的 UI → 浏览器实测量测 → 生成新风格集放进 `assets/` 并注册 → 供 A / B 消费。详见 `references/capture-style.md`
- **风格集管理**：列风格库 / 改名 / 改别称 → 用 `scripts/manage-styles.py` 的 `list` / `rename`，详见「风格集管理」小节

## 前置

- 风格集位于 `assets/<风格>/`，已注册风格见 `references/style-sets.md` 第 1 节（**清单以该注册表为准**；新增风格走工作流 C）
- 每套风格的文件构成固定：`AGENTS.md`（技术选型 + 组件 → design.md 索引）、`design/foundation.md`、`design/button.md`、`design/form.md`、`design/table.md`、`design/dialog.md`、`design/pagination.md`、`design/nav.md`、`menu.html`
- 已沉淀风格**均不含 echarts**：对应工程都未引入 echarts，需要图表时向用户确认，不要擅自引入
- 数值来源与置信度见 `references/style-sets.md`：rpo-web / hunter-bpc 已用 MasterGo 设计稿核对，r-web 设计稿不可达、全部为代码实现值

## 类名口径（所有风格、三条工作流通用）

不要出现 `.btn`、`.aside`、`.card` 这类裸类名（会与组件库和业务样式冲突）；组件层**直接用组件库在页面里的真实类名**：

| 层 | 规则 | 示例 |
|---|---|---|
| 组件层 | 用组件库实际输出的类名（Element Plus `.el-*`、Ant Design `.ant-*`） | `.el-button--primary`、`.el-input__wrapper`、`.el-table__cell`、`.ant-btn-primary` |
| 布局 / 导航 / 演示壳层 | `app-` 前缀 | `.app-aside__menu-item.is-active`、`.app-header__item`、`.app-container`、`.app-card__title` |
| 状态 | `is-` 前缀，不再叠 `app-` | `.is-active`、`.is-collapse`、`.is-disabled` |

样式用普通 CSS / SCSS / Less 均可，**不要为了 demo 引入原子化方案**。三份 `menu.html` 基线已按此口径统一（`.btn` → `.el-button` / `.ant-btn`、`.aside` → `.app-aside`），新页面可直接复制其类名；组件库没有对应物的类名归 `app-`（`.app-swatch`、`.app-plan-card`、`.app-sticky-bar`）。

## 工作流 A：新建 demo

### A1 问答确认（必做，不要跳过）

用 `AskUserQuestion` 一次问完，至少覆盖以下四项：

| 问题 | 选项 | 说明 |
|---|---|---|
| 用哪套风格 | `rpo-web`（启明星端）/ `hunter-bpc`（b 端）/ `r-web`（h 端） | 单选；选项文案带上别称；用户说不清时按「目标工程与风格同源」推荐 |
| 产出形态 | `零依赖纯 HTML`（默认）/ `CDN 组件库版` | 纯 HTML 自包含、双击即开；CDN 版用 Vue + 组件库 UMD 写真实 `<el-form>` / `<el-table>` 等组件（类名即组件库原生的 `.el-*`），但需联网 |
| 产出落到哪里 | 复制到当前工程 / 只输出规范文件 / 只生成页面文件 | 决定是否执行 A2 的复制 |
| 页面范围 | 完整页面骨架 / 指定区块 | 完整骨架用 `menu.html` 打底；指定区块只读对应 `design/*.md` |

补充确认项（用户未提及时按默认）：产出形态取**零依赖纯 HTML**；菜单形态用**纯 HTML**（本 skill 约定，不用组件库菜单）；是否需要弹窗、表格、分页（决定读哪几份 design.md）。用户说「要引用组件库 / 要用 element plus 的表单组件 / 用 UI 组件」时，产出形态取 **CDN 组件库版**。

风格与工程的对应关系：

| 风格 | 别称（用户可能这么说） | 目标工程 | UI 组件库 | 主色 |
|---|---|---|---|---|
| `rpo-web` | 启明星、启明星端 | `rpo-web-v3` | Element Plus 2.13.2 | `#426EFF` |
| `hunter-bpc` | 卓聘 b 端、b 端 | `node-highpin-hunter-bpc` | Ant Design Vue 3.2.20（+ Vant） | `#426EFF` |
| `r-web` | 猎头端、猎头 h 端、h 端、卓聘 h 端 | `node-crm-r-web` | Ant Design Vue 3.2.13（主）+ Element Plus 2.2.22（辅）+ `@zpfe/datanormalization-components-vue3-b` | `#FF3C4E` |

用户用别称提问时**先按下表归一成风格名**再执行，不要要求用户改口（表中没有的别称，先查 `references/style-sets.md` 第 1 节注册表再继续）。单说「猎头」默认指 r-web（猎头端）；只有当上下文明确讲的是 B 端业务时才理解为 hunter-bpc。

### A2 落地规范文件

把选中风格集复制到目标工程（用户选择「只输出规范文件」或「只生成页面文件」时跳过）：

```bash
# 目标工程根目录下：AGENTS.md 直接落根目录，design/ 落到 styles/design/
cp assets/<风格>/AGENTS.md <目标工程>/AGENTS.md
mkdir -p <目标工程>/styles/design && cp assets/<风格>/design/*.md <目标工程>/styles/design/
cp assets/<风格>/menu.html <目标工程>/menu.html
```

只复制本次要用的文件即可；目标工程已有同名 `AGENTS.md` 时**不要覆盖**，改为把内容合并或落成 `AGENTS.md.design.md` 并告知用户。

### A3 按规范生成页面

1. 先读 `AGENTS.md`：确认组件库、主色取值、组件 → design.md 索引
2. 再按页面用到的组件读对应 `design/*.md`，**只读需要的**：
   - 按钮 → `design/button.md`；表单输入 → `design/form.md`；表格列表 → `design/table.md`
   - 弹窗 / 抽屉 / 气泡 / 消息 → `design/dialog.md`；分页 → `design/pagination.md`；菜单导航 → `design/nav.md`
   - 基础 token（色板 / 字体 / 间距 / 圆角 / 阴影 / 冲突清单）→ `design/foundation.md`
   - **类名口径**：规范文件统一使用组件库原生类名（Element Plus `.el-*` / `--el-*`、AntD `.ant-*`），demo 页面照写即可
3. 生成页面时的硬性要求：
   - **菜单导航用纯 HTML + CSS 实现**，直接以 `menu.html` 的菜单结构为模板，不要引入组件库的 Menu 组件
   - 类名按上面的「类名口径」加前缀，不要出现裸类名
   - 主色以 `AGENTS.md` 的「主色取值」为准：`hunter-bpc` 与 `r-web` 处于迁移期，工程配置里的主题色是旧值，必须在页面入口显式覆盖
   - 圆角、字号、间距、阴影一律取 design.md 的数值，不要用组件库默认值
   - **组件库自带组件（message / tooltip / notification 等）以工程真实渲染值为准**：design.md 可能滞后，需按「主题变量 + 工程覆写 + 组件库该版本默认值」核对；可从工程 node_modules 的编译产物（如 `antd.variable.min.css`）或组件库主题源码（如 `element-plus/theme-chalk`）提取真实值，不要用品牌色或臆造尺寸替换默认外观；发现 design.md 与工程不一致时以工程为准，并顺手修正 design.md
   - **下拉控件不要用原生 `<select>`**，用组件库结构类名复刻（`.el-select` + `.el-select__wrapper` / `.ant-select` + `.ant-select-selector`）：组件库版（形态 B）渲染出的就是这套结构，原生控件与组件库版类名无法一一对应，外观也跨浏览器不一致
   - **改单个组件的圆角/尺寸就直接给该组件的类写规则**，不要改组件库的全局量表（如 `--el-border-radius-small`）：这类变量被 checkbox、tag 等一批组件共用，为分页圆角设 6px 会连带把复选框也改成 6px
   - 页面产出自包含 HTML（内联 `<style>`）时，把所有 token 写在 `:root` 里，方便用户改一处换风格
   - 用 `hidden` 属性做显隐时，样式表必须带 `[hidden] { display: none !important }` 兜底：任何 `display: flex/grid` 规则都会覆盖 `hidden` 属性（分页区、折叠区、条件按钮最易踩）
4. **产出形态 A —— 零依赖纯 HTML（默认）**：组件用 `<button class="el-button el-button--primary">` 这类 HTML + CSS 复刻（沿用组件库同名类，样式自己按 design.md 写），不引任何外部资源，双击即开
5. **产出形态 B —— CDN 组件库版**（用户要求引用真实组件库时），在 A 的基础上再满足：
   - **CDN 选型**：优先 `registry.npmmirror.com`，回退 `unpkg.com` / `cdn.jsdelivr.net`。Element Plus 端取 `vue.global.prod.js` + `element-plus/dist/index.full.min.js` + `dist/index.css` + `dist/locale/zh-cn.min.js`（版本对齐 `AGENTS.md`：rpo-web 2.13.2、r-web 2.2.22）；AntD 端取 `ant-design-vue/dist/antd.min.js` + `antd.min.css`
   - **直接用 CDN 原生前缀**：组件库 CSS 输出什么前缀，页面就用什么前缀（Element Plus 即 `.el-` / `--el-`），不要做任何前缀改造
   - **样式顺序**：组件库用 `<link>` 静态引入、放在本页 `<style>` 之前即可（级联按文档顺序生效，与加载完成的先后无关），不需要运行时 fetch + `insertBefore`
   - **in-DOM 模板禁止自闭合自定义标签**：`<el-input />` 会被 HTML 解析器当成未闭合标签、吞掉后续兄弟节点（表格变成多层表头、slot 失效），必须写成 `<el-input></el-input>`
   - **覆盖样式直接写 `.el-*`**：把 design.md 的数值落成 `.el-input__wrapper { ... }` 这类规则即可，不需要双前缀
   - **覆盖组件库内部结构前先量测真实渲染值**：组件库自带的 padding / 间隙会与你的规则叠加（如 `el-pager li` 之间默认无间距、`el-input__wrapper` 的上下 1px padding 会把 32px 的 inner 撑成 34px），与 design.md 定值不符时显式归零（`gap: 8px` / `padding: 0`）
   - **挂载调用必须放在脚本末尾**：mock 数据若用 `var` 声明、又同步调用挂载函数，`var` 赋值不会提升会读到 undefined（原来的异步 `fetch().then(mount)` 天然规避了这个坑，改成同步时务必后移调用）
   - **CDN 不可达时**：页面顶部给一条「组件库未加载，样式不完整」提示，不要白屏；交付说明里标注该版本需联网
6. 生成的页面若交付到真实工程，样式按工程既有约定组织（SCSS/Less 变量文件 + 页面级样式），不要内联到组件里

### A4 用 menu.html 对标

在浏览器打开 `assets/<风格>/menu.html`（它同时是规范的可视化基线：色板 / 按钮 / 表单 / 表格 / 分页 / 弹窗 / 提示 / 右侧工具栏）：

- 逐一对照新页面的色板、按钮圆角与高度、表头底色与高度、分页形状、弹窗标题栏高度与渐变
- 发现不一致时以 design.md 的数值为准；若 menu.html 与 design.md 冲突，说明是规范缺陷，向用户报告冲突项而不是自行取舍
- 基线类名已统一 `el-` / `ant-` / `app-` 口径，新页面可直接复用（如 `.app-aside__menu-item.is-active`、`.el-table__cell`）

### A5 输出交付说明

交付时说明：用了哪套风格、复制了哪些文件到哪个工程、页面对标了哪些 design.md、以及该风格的已知待复核项（尤其 `r-web` 的 MasterGo 设计稿不可达，见 `references/style-sets.md`）。

## 工作流 B：改造已有页面 / 目录

适用于「已有写好的 HTML 或 demo 目录，要改造成某套风格」。与 A 的差异：**不复用原页面的任何代码**——原页面只用来提取功能，样式 / 结构 / 类名全部按目标风格从零复刻，统一产出 **Vue + 组件库 CDN 版**（形态 B，不再产出零依赖纯 HTML 版）。下面的骨架与硬约束之外，详细流程、复刻步骤、验证与止损线、例外的最小改动模式、风险清单**执行前必读** `references/restyle-existing.md`。

| 步骤 | 要点 |
| --- | --- |
| B1 理解功能 | 产出「功能规格清单」六项：数据 / 过滤排序 / 分页 / 交互动作 / 状态 / 特殊行为。JS 全文读，HTML 只扫结构语义、**不读样式与类名**；`scan-page.py` 可选跑（文件清单 / 共享资源 / 组件库前缀） |
| B2 问答确认 | 只问真歧义：风格（未提及时按 A1 表归一）、输出位置（未指定时用默认）。产出形态与深度均有默认值，不为可推导项打断 |
| B3 复刻方案 | 把「功能清单 + 保留项（≤5 条）」一次性贴给用户过目再动手；复刻直接写目标类名，不列映射表 |
| B4 逐文件复刻 | 一份 `:root` token 表（取自 `design/*.md`）+ 从零写 Vue 页面（真实组件标签 / 覆写组件库原生类名 / 命令式逻辑重构为响应式）；**写完一个文件立即打开验证**，不攒到最后 |
| B5 验证 | 功能清单全回归 + 视觉抽样 5-8 项 + 控制台无业务报错 + menu.html 抽查；CDN 全 200、中文 locale；环境性现象设止损线（详见 references/restyle-existing.md 第 6 节） |
| B6 交付说明 | 半屏要点式：风格 / **副本路径** / 功能核对结论 / 保留项与差异 / 待复核项 |

B 的硬约束：

- **产出副本、原代码零改动**：不移动、不删除、不改名任何原文件；副本默认落在输入 demo 目录内的 `restyled/` 子目录（用户指定工作区时落 `<名字>-restyled/`），落定后在交付说明中**明确告知副本路径**
- **只看功能，不搬旧代码**：样式、结构、类名一律不沿用原页面；功能语义（数据构造 / 过滤规则 / 页大小 / 复位行为 / 空态文案）原样保留，并在 B1 清单里写全
- **统一产出 Vue + 组件库 CDN 版**（形态 B，机械约束见 A3 第 5 点）：不产出零依赖纯 HTML 版；CDN 版需联网，交付说明标注
- 结构由真实组件标签渲染，手拼层级时以 `menu.html` 或 CDN 渲染结果为准，不要凭记忆拼层级
- 副本目录只放复刻页 + 它实际引用的资源（图片 / 字体，原样复制、相对路径保持）；原共享 CSS/JS 不复用、不复制
- 用户明确要求「保留原代码结构、最小改动」时，走 `references/restyle-existing.md` 第 8 节的例外模式

## 工作流 C：采集网页 UI 沉淀新风格集

适用于「分析某个页面（线上系统 / 本地页面）的 UI，产出可复用风格集」的诉求（如「分析某个后台系统的列表页，把它的视觉沉淀成一套风格」）。产出 `assets/<风格名>/`（与现有风格同构的 9 个文件）并注册进 `references/style-sets.md`；详细流程、采集脚本用法、字段映射、风险清单**执行前必读** `references/capture-style.md`。

| 步骤 | 要点 |
| --- | --- |
| C1 采集准备 | 问清目标 URL 与具体页面 / tab、登录态；**用命名问答确认风格 ID 与别称**（给候选，不自行拍板）；视口固定 1440×900 |
| C2 页面侦察 | MCP 浏览器（chrome-devtools 优先）打开页面，确认登录与目标区块，识别组件库与页面骨架，截参照图 |
| C3 注入采集脚本 | 把 `scripts/collect-style.js` 全文作为 `evaluate_script` 的 `function` 注入；输出 JSON 落盘 |
| C4 交互态补采 | hover / 弹窗 / 下拉 / 消息提示等交互后补采；采不到标「待补」 |
| C5 生成风格集 | 按字段 → 文件映射表生成 9 个文件，骨架对齐 `assets/rpo-web/`；只写实测值 |
| C6 自检 | 新 `menu.html` 与目标页面并排对标，抽查数值与采集 JSON 一致 |
| C7 注册与同步 | 更新 `style-sets.md` 注册表与 `AGENTS.md` 别称来源；跑校验并同步技能目录 |

C 的硬约束：

- **只沉淀实测值**：数值取自采集 JSON 或组件库该版本默认渲染值；采集不到的标「待补」，不臆造
- 命名（风格 ID + 别称）必须在 C1 用问答与用户确认，不自行拍板；ID 取 kebab-case 且不得与已注册风格重名（先跑 `manage-styles.py list` 核对）
- 页面需登录 / 不可达时请用户提供可访问环境，不凭零散截图猜数值
- 新风格与既有风格高度雷同（同一设计体系）时先与用户确认必要性，可能只需扩展已有风格

## 风格集管理（列表 / 改名）

已沉淀风格集用 `scripts/manage-styles.py` 维护，**不要手改多份文件**：

| 动作 | 命令 | 说明 |
| --- | --- | --- |
| 列表展示 | `python3 scripts/manage-styles.py list` | 输出全部风格的 ID / 别称 / 目标工程 / 主色 / 文件完整性 / 参照页面，并交叉校验 `assets/` 与 `references/style-sets.md` 注册表（缺文件、漏注册、僵尸注册都以警告列出） |
| 改名 / 改别称 | `python3 scripts/manage-styles.py rename <旧ID> <新ID> [--alias "别称1、别称2"]` | 默认 dry-run 只打印变更清单，确认后加 `--apply`；执行全局一致性替换（目录名 + 本 skill 内全部引用，按词边界匹配，不会误伤 `rpo-web` / `node-crm-r-web` 等含同子串的名字），并同步别称三处（`AGENTS.md` 别称行 / 注册表 / A1 表）；**仅改别称**时旧新 ID 传相同值 |

触发场景：用户问「现在有哪些风格 / 列一下风格库」→ `list`；用户要「把某套风格改名为 xx / 换个别称」→ `rename`（先 dry-run 给用户过目再 `--apply`）。改名后 `references/style-sets.md` 第 1 节的「别称来源于团队日常口径」说明段落需人工复核（脚本会提示）。

## 异常处理

| 场景 | 处理方式 |
|---|---|
| 用户没说用哪套风格 | 按目标工程反查 A1 的对应关系表；仍无法判断时用问答确认，不要默认选一套 |
| 用户要求分析线上页面 / URL 的 UI 并沉淀为新风格 | 走工作流 C（`references/capture-style.md`）；先确认目标页面、登录态，并用命名问答确认风格 ID 与别称，不要跳过采集直接生成 |
| 目标页面需登录 / 打不开 | 请用户先在浏览器登录或提供可访问环境；不要凭零散截图臆造数值，也不要阻塞在单一探测上 |
| 用户用别称指代风格（「启明星」「h 端」「b 端」「卓聘 h/b 端」等） | 按 A1 的别称表归一成风格名后继续（表中没有的先查 `references/style-sets.md` 注册表）；只说「猎头」默认取 r-web（猎头端） |
| 用户问「有哪些风格 / 看风格列表」 | 跑 `python3 scripts/manage-styles.py list` 输出并顺带报告警告项，不要凭记忆列 |
| 用户要改风格名 / 别称 | 用 `scripts/manage-styles.py rename`（先 dry-run 给用户过目再 `--apply`）；不要手改目录与多处引用 |
| 目标工程与风格不对应（如在 r-web 里用 rpo-web 风格） | 先确认是否刻意跨风格；是则照做，但要在交付说明里标注组件库不匹配的风险（Element Plus vs AntD） |
| 用户要求 echarts 图表 | 已沉淀风格都未定义图表规范，暂停并向用户确认选型与配色，不要沿用组件库默认 |
| 目标工程已有 `AGENTS.md` | 不覆盖，合并或另存为 `AGENTS.md.design.md` 并告知用户 |
| 组件在 design.md 里没有（如树、穿梭框） | 按 `design/foundation.md` 的 token 推导一版，并在交付说明里标为「规范外，待补充」 |
| MasterGo 设计稿打不开 | 不影响流程：风格集已自带完整数值；不要为了拿稿而阻塞，改为报告该风格的置信度标注 |
| 用户要求改风格主色 | 只改 `foundation.md` 的 token 与 `menu.html` 的 `:root` 变量，`design/*.md` 里的数值表同步更新，保持整套一致 |
| CDN 不可达（内网 / 断网） | 页面顶部给出「组件库未加载，样式不完整」提示条，不要白屏也不要阻塞交付；交付说明里标注「CDN 版需联网」；用户确需离线演示时再按形态 A 补一版零依赖纯 HTML |
| 复刻版行为与原页面不一致 | 回 B1 功能清单逐条核对，补齐隐式逻辑后重验；不要凭印象猜业务规则 |
| 输入目录里混有非 HTML 资产（图片 / 字体等） | 原样复制到输出目录、保持相对路径；不改造、不删除 |
| 输入目录里有 demo 之外的真实业务文件 | 暂停并与用户确认改造范围，只改用户点名的文件 |
| 复刻后交互失效或控制台报错 | 先在功能清单里定位漏项并修复；仍无法稳定的区块，改为保留原交互的最小改动模式并报告原因 |

## references 导航

- `references/restyle-existing.md`：工作流 B（改造已有页面 / 目录）的详细流程：功能提取、复刻步骤（Vue + CDN 版）、验证与止损线、例外的最小改动模式、风险清单 —— 执行改造前必读
- `references/capture-style.md`：工作流 C（采集网页 UI 沉淀新风格集）的详细流程：采集准备、脚本注入、交互态补采、字段 → 文件映射、注册与同步 —— 执行采集前必读
- `scripts/scan-page.py`：盘点输入目录的确定性脚本（文件清单 / 共享资源 / token 现状 / 组件库前缀），工作流 B 可选使用；工作流 A 无需
- `scripts/collect-style.js`：浏览器注入式风格采集脚本（量测设计 token 与组件渲染值，输出 JSON），工作流 C 使用
- `scripts/manage-styles.py`：风格集管理脚本（`list` 列表与注册校验 / `rename` 改名与别称同步），回答「有哪些风格」「改风格名 / 别称」时使用
- `references/style-sets.md`：各风格的注册表与对比表、技术栈映射、数值来源与置信度、已知冲突项 —— 回答「这套规范和设计稿的关系」「为什么有两个主色」时读取
- `assets/<风格>/AGENTS.md`：单套风格的入口索引，落地前必读
- `assets/<风格>/design/*.md`：单套风格的组件级数值规范，按需读取
- `assets/<风格>/menu.html`：单套风格的可视化基线（自包含，浏览器直接打开；类名已统一 `el-` / `ant-` / `app-` 口径，可直接复用）
