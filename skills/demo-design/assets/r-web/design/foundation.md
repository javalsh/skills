# 设计基础 — r-web

来源：`node-crm-r-web` 工程代码提炼 —— `pages/talent.search/styles/variables.scss`（新版 token）、`common/styles/basic.less`（全局）、`pages/recommend.resume.new/*`（参照页面）。
**MasterGo 设计稿 file `200427415033793` / page `3:10079` 不可达（DSL 数据转换异常），本文件所有数值均为代码实现值，设计稿待复核。**

## 1. 色板

### 品牌主色（新版 token）

| Token | 值 | 用途 |
| --- | --- | --- |
| `$search-primary` | `#FF3C4E` | 主按钮、选中态、链接、聚焦边框、分页当前页 |
| primary-hover | `#EB2636` | 主按钮 / 链接 hover |
| primary-active | `#B80018` | 主按钮按下 |
| primary-disabled | `#F5B3BB` | 主按钮禁用 |
| primary-bg-05 | `rgba(255,60,78,.05)` | 极浅底 |
| primary-bg-10 | `rgba(255,60,78,.10)` | 浅底（按钮、标签） |
| primary-bg-12 | `rgba(255,60,78,.12)` | 选中行底 |
| primary-bg-15 | `rgba(255,60,78,.15)` | 浅底按钮边框 / 底色 |
| primary-border-20 | `rgba(255,60,78,.20)` | 次级描边 |
| primary-border-45 | `rgba(255,60,78,.45)` | 禁用描边 |
| 选中浅底 | `#FFEBED` | 单选/复选选中底、侧边栏选中底 |
| 排序激活底 | `#FFEEEF` | 工具栏排序激活项底 |
| 表单错误 | `#FA6419` | 校验提示文字 |

### 存量主色（勿在新代码中使用）

| Token | 值 | 位置 |
| --- | --- | --- |
| AntD 全局主题 | `#DD001B` | `common/buildApp/index.js`；旧分页当前页底色 |
| 旧分页文字 | `#7A8193` | `common/styles/basic.less` 的 `.ant-pagination-item a` |

### 中性色

| Token | 值 | 用途 |
| --- | --- | --- |
| 标题 | `#222222` | 标题、正文强调 |
| 正文 | `#4E5366` | 正文、表头文字 |
| 辅助 | `#9399AD` | 辅助文字、分页未选中页码 |
| 占位 | `#A6ACBF` | placeholder、禁用文字 |
| 输入描边 | `#D5D9E5` | 输入框 / 下拉框常态边框 |
| 分割线 | `#E4E7F2` | 区块分割、卡片描边 |
| 标签底 | `#F2F3F7` | 标签、次级按钮底 |
| 悬浮底 | `#F5F7FA` | 面板底、悬浮行底 |
| 页面底 | `#F4F4F8` | `#root` 背景 |
| 强调浅底 | `#FFF4EF` | 提示类按钮底（偏暖） |
| 悬浮粉底 | `#FFF5F6` | 卡片 hover 底 |
| 深色提示条 | `rgba(0,0,0,.75)` | tooltip 背景（AntD 默认；`search-filter-tooltip` 变体为 `#1F1F1F`） |

## 2. 字体

| 项 | 值 |
| --- | --- |
| 字体栈 | `PingFang SC, Hiragino Sans GB, Microsoft YaHei, Arial, sans-serif` |
| 页面基准字号 | **13px**（新体系由旧 14px 统一下调） |
| 字号阶梯 | 16px（弹窗标题、区块标题）/ 14px（下拉选项、弹窗内容、表单）/ 13px（页面正文、分页）/ 12px（辅助、标签、错误提示） |
| 弹窗标题 | 16px，字重 600，行高 24px，色 `#222` |
| 正文行高 | 20–22px |
| placeholder | 色 `#A6ACBF`，字重 400 |

## 3. 间距

- 基础栅格 4px，常用档位：`4 / 8 / 12 / 16 / 20 / 24 / 28 / 32 / 40`。
- 内容最大宽度 **1200px**，居中。
- 面板内边距：`24px 32px`（信息面板）或 `20px`（紧凑面板）。
- 弹窗：标题文字 → 内容文字 40px；内容文字 → 按钮边框 40px；内容区左右 24px。
- 表单行间距 16px；区块之间 12–16px。

## 4. 圆角

| 场景 | 值 |
| --- | --- |
| 页面主面板 / 卡片 | 16px |
| 弹窗（`.ant-modal-content`） | 16px |
| 按钮 | 8px |
| 输入框 / 下拉框 / 日期选择器 | 8px |
| 分页项 / 页码 | 8px |
| 标签 | 4px |
| 小按钮（表格行内） | 6px |

## 5. 阴影

| 场景 | 值 |
| --- | --- |
| 面板 / 浮层卡片 | `0 0 20px 0 rgba(173, 182, 216, 0.3)` |
| 下拉面板 | `0 4px 24px rgba(0, 0, 0, 0.08)` |
| 弹窗 | `0 4px 20px 0 rgb(0 0 0 / 15%)` |
| 输入框聚焦 | **无**（`$search-control-focus-shadow: none`），仅靠边框变色 |

## 6. 滚动条

| 场景 | 宽度 | 圆角 | 滑块 |
| --- | --- | --- | --- |
| 弹窗内容 | 6px | 3px | `#D5D9E5` |
| 下拉面板 | 4px | 2px | `#D5D9E5` |

## 7. 全局 Less 与 token 变量

```less
/* common/styles/basic.less —— 全局 */
#root { background: #f4f4f8; }
.ant-layout-header { padding: 0; height: auto; }
.ant-layout-footer { padding: 0; }
.ant-btn-primary { box-shadow: none; text-shadow: none; }
.ant-menu-vertical-left.ant-menu-sub,
.ant-menu-vertical-right.ant-menu-sub,
.ant-menu-vertical.ant-menu-sub { min-width: 120px !important; }
```

```scss
/* pages/<page>/styles/variables.scss —— 新版 token */
$search-primary: #ff3c4e;
$search-primary-hover: #eb2636;
$search-primary-active: #b80018;
$search-primary-disabled: #f5b3bb;
$search-primary-bg-05: rgba($search-primary, 0.05);
$search-primary-bg-10: rgba($search-primary, 0.1);
$search-primary-bg-12: rgba($search-primary, 0.12);
$search-primary-bg-15: rgba($search-primary, 0.15);
$search-primary-border-20: rgba($search-primary, 0.2);
$search-primary-border-45: rgba($search-primary, 0.45);
$search-primary-focus-shadow: none;   // 统一关闭聚焦阴影
$search-text: #222;
$search-text-secondary: #4e5366;
$search-text-tertiary: #9399ad;
$search-border: $search-primary;
$search-content-width: 1200px;
$search-radius: 16px;
$search-tag-bg: #f5f5f7;
$search-panel-bg: #fff;
$search-control-border: #d5d9e5;
$search-placeholder-color: #a6acbf;
$search-placeholder-font-weight: 400;
$search-dropdown-shadow: 0 4px 24px rgba(0, 0, 0, 0.08);
$search-font-size: 13px;              // 页面正文基准
$search-dropdown-font-size: 14px;
$search-scrollbar-thumb-color: #d5d9e5;
```

## 8. 冲突清单（迁移期必读）

以下为代码中真实存在的双值，新代码按「采用」列取值：

| # | 冲突项 | 存量值 | 新版值 | 采用 |
| --- | --- | --- | --- | --- |
| 1 | 主色 | `#DD001B`（`ConfigProvider`） | `#FF3C4E`（`$search-primary`） | **`#FF3C4E`**，并显式覆盖 `ConfigProvider` |
| 2 | 分页当前页 | 底 `#DD001B` 字 `#FFF`（`basic.less`） | 底 `#FF3C4E` 字 `#FFF`（`.resume-pagination`） | **`#FF3C4E`** |
| 3 | 分页项底色 | `#F4F5F8`，文字 `#7A8193` | 透明底，文字 `#9399AD` | **透明底 + `#9399AD`** |
| 4 | 分页对齐 | `text-align: right`（全局） | 居中（flex + `justify-content: center`） | **居中** |
| 5 | 弹窗标题栏 | 无背景 | 70px 渐变 `linear-gradient(180deg, #FFEAEC 0%, #FFF 99%)` | **渐变标题栏** |
| 6 | 弹窗圆角 | 12px（部分旧弹窗） | 16px（`.search-dialog`） | **16px** |
| 7 | 输入框聚焦 | AntD 默认主色光晕 | `box-shadow: none`，仅边框变 `#FF3C4E` | **关闭阴影** |
| 8 | 页面 / 面板底色 | `#F4F4F8`（`#root`） | `#F5F7FA`（紧凑面板） | 页面用 `#F4F4F8`，面板用 `#FFFFFF`，次级块用 `#F5F7FA` |
| 9 | Element Plus 主色 | 组件库默认蓝 | `#FF3C4E` | **覆写为 `#FF3C4E`** |

## 9. 层级（z-index）

| 层 | 值 |
| --- | --- |
| 下拉、popover | 1030 |
| 页面内弹窗 | 1060 |
| 全局消息 | 1070（必须高于弹窗，否则弹窗内提示被遮挡） |
