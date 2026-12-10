# AGENTS.md — rpo-web 风格（RPO 人才搜索）

> 本文件是「rpo-web 风格」的入口索引，由 skill `demo-design` 产出。
> **别称**：启明星、启明星端 —— 用户提到「启明星」即指本风格（rpo-web）。
> 风格来源：MasterGo 设计稿（file `198175420007676` / page `1:55753`）+ `rpo-web-v3` 工程代码核对。
> 参照页面：`rpo-web-v3/pages/talent.search`（人才库搜索）。可直接复制到目标工程根目录使用。

## 1. 技术选型

| 项 | 选型 | 版本 | 约定 |
| --- | --- | --- | --- |
| 框架 | Vue | 3.5.x | `<script setup>` + TypeScript |
| UI 组件库 | **Element Plus** | 2.13.2 | 类名与 CSS 变量使用组件库原生 `el-` 前缀 |
| 样式方案 | SCSS | — | 组件视觉与布局均由 SCSS 承担 |
| 图标 | Element Plus Icons + 业务切图 | — | 常用尺寸 16 / 20 / 24 |
| 图表 | **不使用 echarts** | — | 工程未引入 echarts。如需新增，主数据色沿用 `--rpo-color-primary`，其余色序暂无团队约定，需先与设计确认 |

组件层直接使用组件库原生类名与 CSS 变量：`.el-button`、`.el-dialog`、`.el-table`、`.el-pagination`、`--el-color-primary`。

## 2. 风格总览

- **定位**：重信息、轻装饰的后台工作台风格；白底卡片 + 浅灰页面底，主色单点强调。
- **主色**：`#426EFF`（`--rpo-color-primary`）；hover `#5C84FF`；active `#3051CC`；disabled `#AAC3FF`。
- **底色**：页面 `#F4F5F8`；卡片/内容区 `#FFFFFF`；悬浮与表头 `#F2F3F7` / `#F8F9FC`。
- **圆角**：按钮 8px｜输入框 8px｜表格 8px｜卡片 12px｜弹窗 10px（大弹窗 12px）｜分页 6px。
- **字号**：正文 14px｜辅助 12px｜区块标题 16px｜页面标题 20px。
- **布局**：桌面端，`body` min-width 1280px，侧边栏 188px / 折叠 56px。

详细 token 见 `design/foundation.md`。

## 3. 组件 → design.md 索引

| 场景 | 规范文件 |
| --- | --- |
| 色板 / 字体 / 间距 / 圆角 / 阴影 / 布局骨架 | `design/foundation.md` |
| 按钮（主/次/文字/图标/禁用） | `design/button.md` |
| 表单与输入（输入框 / 下拉 / 单选复选 / 日期 / 上传） | `design/form.md` |
| 表格与列表页 | `design/table.md` |
| **弹窗 / 抽屉 / 消息与气泡提示** | `design/dialog.md` |
| **分页** | `design/pagination.md` |
| **菜单与导航（HTML 实现）** | `design/nav.md` + `menu.html` |

## 4. 菜单导航约定

菜单**不使用组件库**，直接用 HTML + CSS 实现，避免组件库默认样式覆盖成本，也便于折叠态与 IM 挂载点定制。

- 侧边栏展开 188px / 折叠 56px；菜单项 168×56，圆角 14px；选中态底色 `#5586FE` + 白字。
- 直接复制 `menu.html` 作为页面骨架，替换菜单文案与 `data-menu` 值即可。

## 5. 落地步骤

1. 复制 `design/` 到目标工程（建议 `styles/design/`），本文件放工程根目录。
2. 按 `design/foundation.md` 的 `:root` 变量表建立全局 CSS 变量。
3. 覆盖 Element Plus 主题：`:root` 内声明 `--el-color-primary: var(--rpo-color-primary)`。
4. 浏览器打开 `menu.html` 核对视觉基线，再按各 `design/*.md` 落地组件。
