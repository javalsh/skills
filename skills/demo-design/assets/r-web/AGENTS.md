# AGENTS.md — r-web 风格（CRM R 端 / 推荐简历）

> 本文件是「r-web 风格」的入口索引，由 skill `demo-design` 产出。
> **别称**：猎头端、猎头 h 端、h 端、卓聘 h 端 —— 用户提到这些词即指本风格（r-web）。
> 参照页面：`node-crm-r-web/pages/recommend.resume.new`（推荐简历）。
>
> **数据来源与置信度**：MasterGo 设计稿（file `200427415033793` / page `3:10079`）因 DSL 数据转换异常**不可达**，本套规范全部由工程代码提炼（`pages/talent.search/styles/*` 新版 token 体系 + `pages/recommend.resume.new/*` + `common/styles/basic.less`）。与设计稿的差异需在拿到可用稿后复核，冲突项见 `design/foundation.md` 第 8 节。

## 1. 技术选型

| 项 | 选型 | 版本 | 约定 |
| --- | --- | --- | --- |
| 框架 | Vue | 3.3.8 | `<script setup>` + JSX，页面入口 `index.js` + `index.server.js`（SSR） |
| UI 组件库 | **Ant Design Vue（主）** | 3.2.13 | 组件、表格、弹窗、分页均以 AntD 为准 |
| UI 组件库 | Element Plus（辅） | 2.2.22 | 仅在 AntD 无对应能力时使用，需按 `design/foundation.md` 覆写主色 |
| B 端组件库 | `@zpfe/datanormalization-components-vue3-b` | — | `s-button--*` 系列按钮，主色由 `$dn-primary` 驱动 |
| 样式方案 | Less + SCSS | — | 全局规则 `common/styles/basic.less`；页面级 `.scss` 与组件内 `<style scoped>` |
| 图表 | **不使用 echarts** | — | 工程未引入 echarts。如需新增，主数据色使用 `#FF3C4E` |

## 2. 主色取值（重要冲突项）

工程处于**主色迁移期**，两个值同时存在：

| 来源 | 值 | 位置 | 状态 |
| --- | --- | --- | --- |
| 全局 AntD 主题 | `#DD001B` | `common/buildApp/index.js` 的 `ConfigProvider.config` | 存量，未显式覆写的页面继承 |
| 新版设计 token | `#FF3C4E` | `pages/talent.search/styles/variables.scss` 的 `$search-primary`；`pages/talent.search/index.js` 显式覆盖 ConfigProvider | **新代码统一使用** |

**结论：新页面一律使用 `#FF3C4E`**，并在页面入口显式调用 `ConfigProvider.config({ theme: { primaryColor: '#FF3C4E' } })`，不要依赖全局默认值，否则 AntD 组件（复选框、日期选择器、分页等）会回落到 `#DD001B`。

## 3. 风格总览

- **定位**：内容密集的 CRM 工作台，白底大圆角面板浮在浅灰底上，主色仅用于关键操作与选中态。
- **主色**：`#FF3C4E`；hover `#EB2636`；active `#B80018`；disabled `#F5B3BB`；浅底 `#FFEBED`。
- **底色**：`#root` 页面底 `#F4F4F8`；面板 `#FFFFFF` 或 `#F5F7FA`；标签底 `#F2F3F7`。
- **圆角**：面板 16px｜按钮 8px｜输入框 8px｜弹窗 16px｜分页 8px｜标签 4px。
- **字号**：正文 13px（页面基准，替换旧 14px）｜下拉与弹窗内容 14px｜标题 16px。
- **栅格**：内容最大宽度 1200px。

详细 token 见 `design/foundation.md`。

## 4. 组件 → design.md 索引

| 场景 | 规范文件 |
| --- | --- |
| 色板 / 字体 / 间距 / 圆角 / 阴影 / 冲突清单 | `design/foundation.md` |
| 按钮（AntD + `s-button` 双体系） | `design/button.md` |
| 表单与输入（输入框 / 下拉 / 单选复选 / 日期 / 上传） | `design/form.md` |
| 表格与列表页 | `design/table.md` |
| **弹窗 / 抽屉 / 消息与气泡提示（70px 渐变标题栏）** | `design/dialog.md` |
| **分页** | `design/pagination.md` |
| **菜单与导航（HTML 实现）** | `design/nav.md` + `menu.html` |

## 5. 菜单导航约定

菜单**不使用组件库**，直接用 HTML + CSS 实现。

- 侧边栏展开 200px / 折叠 64px；菜单项高 40px，圆角 8px，选中态底 `#FFEBED` + 字 `#FF3C4E`。
- 页内标签导航选中项使用 3px `#FF3C4E` 竖条或 2px 下划线（`RecommendReport` 既有做法为标题前 3px 竖条）。
- 直接复制 `menu.html` 作为页面骨架，替换菜单文案与 `data-menu` 值即可。

## 6. 落地步骤

1. 复制 `design/` 到目标工程（建议 `styles/design/`），本文件放工程根目录。
2. 建立 token：把 `design/foundation.md` 的变量表落到 `pages/<page>/styles/variables.scss`。
3. 页面入口显式设置 `ConfigProvider.config({ theme: { primaryColor: '#FF3C4E' } })`。
4. 浏览器打开 `menu.html` 核对视觉基线，再按各 `design/*.md` 落地组件。
