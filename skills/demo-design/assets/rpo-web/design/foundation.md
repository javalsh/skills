# 设计基础 — rpo-web

来源：MasterGo file `198175420007676` / page `1:55753`，与 `rpo-web-v3/styles/*` 代码核对。
置信度：色板、圆角、组件尺寸为高置信；表格/分页/弹窗数值直接取自工程样式代码。

## 1. 色板

### 品牌主色

| Token | 值 | 用途 |
| --- | --- | --- |
| `--rpo-color-primary` | `#426EFF` | 主按钮、选中态、链接、聚焦边框 |
| primary-hover | `#5C84FF` | 主按钮 / 链接 hover |
| primary-active | `#3051CC` | 主按钮按下 |
| primary-disabled | `#AAC3FF` | 主按钮禁用 |
| 菜单选中底 | `#5586FE` | 侧边栏菜单选中底色（设计稿专用值，非主色） |
| 主色浅底 | `#EDF1FF` | 次级按钮底、选中标签底 |
| 主色更浅底 | `#F5F7FF` | 区块高亮底 |
| 聚焦外发光 | `rgb(66 110 255 / 10%)` | 输入框聚焦 shadow |
| 强聚焦外发光 | `rgb(66 110 255 / 20%)` | 强聚焦场景 |
| 虚线边框 | `rgb(66 110 255 / 40%)` | 虚线「添加」类按钮 |

### 中性色（智联设计系统 B 阶）

| Token | 值 | 用途 |
| --- | --- | --- |
| B1 | `#222222` | 标题、强调文字 |
| B2 | `#4E5366` | 正文、表头文字、分页总量 |
| B3 | `#9399AD` | 辅助文字、次级占位 |
| B4 | `#A6ACBF` | 禁用文字、浅占位 |
| B6 | `#C5CAD9` | 次要描边 |
| B7 | `#D5D9E5` | 输入框常态边框 |
| B8 | `#E4E7F2` | 卡片 / 表格描边 |
| B9 | `#EDEFF7` | 分割线、分页边框 |
| B10 | `#F2F3F7` | 悬浮底、大弹窗底色 |
| 页面底 | `#F4F5F8` | 页面背景 |
| 表头底 | `#F8F9FC` | 表格表头、弹窗标题栏 |

### 语义色

| 语义 | 值 | 用途 |
| --- | --- | --- |
| 危险 / 错误 | `#FA5555` | 删除、校验失败 |
| 警告 | `#FA6419` | 提醒、即将过期 |
| 成功 | `#00BF9F` | 完成、通过 |

## 2. 字体

| 项 | 值 |
| --- | --- |
| 字体栈 | `PingFang SC, Hiragino Sans GB, Microsoft YaHei, WenQuanYi Micro Hei, Arial, sans-serif` |
| 页面默认色 | `#222` |
| 字号阶梯 | 20px（页面标题）/ 16px（区块标题、弹窗标题）/ 14px（正文、表单、表格）/ 12px（辅助、标签） |
| 行高 | 标题 24px；正文 22px；辅助 20px |
| 字重 | 标题与表头 500–600；正文 400；数字强调 600 |

## 3. 间距

- 基础栅格 4px，常用档位：`4 / 8 / 12 / 16 / 20 / 24 / 30 / 40`。
- 卡片内边距 20–24px；区块之间 16px；表单行间距 16px；弹窗内容区 20–30px。
- 页面主内容最大宽度 1200–1400px，左右留白 24px。

## 4. 圆角

| 场景 | 值 |
| --- | --- |
| 按钮（非文字按钮） | 8px |
| 输入框 / 下拉框 / 日期选择器 | 8px |
| 弹窗内输入框 | 8px（`box-shadow: 0 0 0 1px #E4E7F2` 替代边框） |
| 表格容器 | 8px |
| 分页按钮 / 页码 | 6px |
| 卡片 | 12px |
| 大弹窗（搜索类） | 12px |
| 常规弹窗 | 10px |
| 侧边栏菜单项 | 14px |
| 标签 / chip | 6px |

## 5. 阴影

| 场景 | 值 |
| --- | --- |
| 卡片悬浮 | `0 4px 12px rgb(0 0 0 / 6%)`（工程默认，设计稿未单独标注） |
| 下拉面板 / 浮层 | `0 4px 16px rgb(0 0 0 / 8%)` |
| 弹窗 | 由遮罩 `rgb(0 0 0 / 45%)` 承载层次，不额外加阴影 |
| 吸底操作栏 | `0 -2px 12px rgb(213 217 229 / 40%)` |

## 6. 全局 CSS 变量（可直接粘贴到 `:root`）

```css
:root {
  --rpo-color-primary: #426eff;
  --rpo-color-primary-focus-shadow: rgb(66 110 255 / 10%);
  --rpo-color-primary-focus-shadow-strong: rgb(66 110 255 / 20%);
  --rpo-color-primary-dashed-border: rgb(66 110 255 / 40%);

  /* Element Plus 主题接入 */
  --el-color-primary: var(--rpo-color-primary);
}
/* 明确 .el-button--primary，否则变量覆盖不上 */
.el-button--primary {
  --el-button-default-bg-color: var(--rpo-color-primary);
  --el-button-hover-bg-color: #5c84ff;
  --el-button-active-bg-color: #3051cc;
  --el-button-disabled-bg-color: #aac3ff;
  --el-button-default-border-color: var(--rpo-color-primary);
  --el-button-hover-border-color: #5c84ff;
  --el-button-active-border-color: #3051cc;
  --el-button-disabled-border-color: #aac3ff;
  --el-button-default-text-color: #fff;
  --el-button-hover-text-color: #fff;
  --el-button-active-text-color: #fff;
  --el-button-disabled-text-color: #fff;
}
.el-dialog {
  --el-dialog-padding-primary: 0px;
}
```

## 7. 布局骨架

| 区域 | 尺寸 | 说明 |
| --- | --- | --- |
| 侧边栏 | 展开 188px / 折叠 56px | 折叠仅保留图标，选中底色 `#5586FE` |
| 顶部栏 | 高度 56px | 面包屑 / 页面标题 + 右侧操作区 |
| 主内容区 | `padding: 16px 24px` | 底色 `#F4F5F8`，内容以白底卡片承载 |
| 卡片 | 圆角 12px，内边距 20px | 列表型卡片高度约 168px |
| 吸底操作栏 | 高度 56px | 顶部 1px `#EDEFF7` 分割线 |

## 8. 层级（z-index）

| 层 | 值 |
| --- | --- |
| 常规内容 | 0–10 |
| 吸顶 / 吸底栏 | 100 |
| 下拉、气泡 | 1000 |
| 弹窗遮罩 | 2000 |
| 全局消息 | 3000 |
