# AGENTS.md — hunter-bpc 风格（猎头简历分发）

> 本文件是「hunter-bpc 风格」的入口索引，由 skill `demo-design` 产出。
> **别称**：卓聘 b 端、b 端 —— 用户提到「b 端」即指本风格（hunter-bpc）。
> 注意区分：「猎头端 / 猎头 h 端 / h 端」指 r-web，不是本风格。
> 风格来源：MasterGo 设计稿（file `166256048661734` / page `329:70149`）+ `node-highpin-hunter-bpc` 工程代码核对。
> 参照页面：`pages/resume.dispatch`（简历分发）。可直接复制到目标工程根目录使用。

## 1. 技术选型

| 项 | 选型 | 版本 | 约定 |
| --- | --- | --- | --- |
| 框架 | Vue | 3.2.41 | `<script setup>`，页面入口 `index.js` + `index.server.js`（SSR） |
| UI 组件库 | **Ant Design Vue** | 3.2.20 | 组件与栅格以 AntD 为准；另有 Vant 用于活动类页面 |
| 样式方案 | Less（全局）+ SCSS（组件 scoped） | — | 全局规则集中在 `common/styles/basic.less` |
| 图标 | `@ant-design/icons-vue` + 业务切图 | — | 常用尺寸 14 / 16 / 20 |
| 图表 | **不使用 echarts** | — | 工程未引入 echarts。如需新增，需先与设计确认色板，暂以 `#426EFF` 作为主数据色 |

## 2. 主色取值（重要冲突项）

工程存在**两个主色来源**，落地时必须显式指定，不能依赖 AntD 默认：

| 来源 | 值 | 位置 |
| --- | --- | --- |
| AntD 主题注入 | `#587CF7` | `common/buildApp/index.js` 的 `ConfigProvider.config({ theme: { primaryColor } })` |
| 业务实际用色 | `#426EFF` | `common/styles/basic.less` 覆写 `.ant-btn-primary`，以及 `pages/resume.dispatch/*` 全部业务样式 |

**结论：新页面一律使用 `#426EFF`**，不要用 `#587CF7`；`#587CF7` 只出现在未覆写的 AntD 组件默认态（如分页 hover），属于历史遗留。若需彻底统一，应改 `ConfigProvider` 的 `primaryColor` 为 `#426EFF`。

## 3. 风格总览

- **定位**：运营感较强的业务后台，头部渐变光晕 + 大圆角卡片，强调「下单/分发」主流程。
- **主色**：`#426EFF`；浅底 `#EDF1FF`。
- **底色**：页面 `#F2F3F7`（部分页面 `#F1F2F6`）；卡片与内容区 `#FFFFFF`；页脚 `#F5F6FA`。
- **圆角**：按钮 4px（全局）/ 8px（业务覆写）｜输入框 8px｜卡片 12px｜弹窗 16px｜标签 4px。
- **字号**：正文 14px｜辅助 13px / 12px｜小区块标题 16px｜页面主标题 22–28px（营销位 45px）。
- **表格**：表头底色随页面取值（`#F2F3F7` / `#F6F7FB` / `#E5F1FF`），**无竖分隔线**。

详细 token 见 `design/foundation.md`。

## 4. 组件 → design.md 索引

| 场景 | 规范文件 |
| --- | --- |
| 色板 / 字体 / 间距 / 圆角 / 阴影 / 布局骨架 | `design/foundation.md` |
| 按钮（主/次/文字/图标/禁用） | `design/button.md` |
| 表单与输入（输入框 / 下拉 / 单选复选 / 日期 / 上传） | `design/form.md` |
| 表格与列表页（订单列表、候选人列表） | `design/table.md` |
| **弹窗 / 抽屉 / 消息与气泡提示（含渐变标题栏）** | `design/dialog.md` |
| **分页** | `design/pagination.md` |
| **菜单与导航（HTML 实现）** | `design/nav.md` + `menu.html` |

## 5. 菜单导航约定

菜单**不使用组件库**，直接用 HTML + CSS 实现；顶部导航沿用「Logo + 横向菜单 + 选中指示条」结构。

- 顶部栏高度 56px；横向菜单选中项通过 `::after` 画指示条（宽 `calc(25% - 10px)`，水平居中）。
- 左侧菜单用 HTML 实现，选中项底色 `#EDF1FF` + 文字 `#426EFF`，圆角 8px。
- 直接复制 `menu.html` 作为页面骨架，替换菜单文案与 `data-menu` 值即可。

## 6. 落地步骤

1. 复制 `design/` 到目标工程（建议 `styles/design/`），本文件放工程根目录。
2. 在 `common/styles/basic.less` 中补齐全局覆写（按钮圆角、表头无竖线、横向菜单指示条）。
3. 新页面业务样式统一使用 `#426EFF`，禁止引入 `#587CF7`。
4. 浏览器打开 `menu.html` 核对视觉基线，再按各 `design/*.md` 落地组件。
