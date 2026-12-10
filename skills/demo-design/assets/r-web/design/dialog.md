# 弹窗与反馈 — r-web

组件：Ant Design Vue `a-modal`（弹窗）、`a-drawer`（抽屉）、`a-message` / `a-notification`（全局提示）、`a-tooltip` / `a-popover`（气泡）。
来源：`pages/talent.search/styles/dialog.scss`、`tooltip.scss`、`message.scss`、`scrollbar.scss`（新版体系）。

## 1. 弹窗主体

| 项 | 值 |
| --- | --- |
| 类名约定 | 根节点加 `.search-dialog`（变体 `.search-dialog--save`） |
| 圆角 | **16px**（`.ant-modal-content { overflow: hidden }`，保证标题栏渐变不溢出） |
| 标题栏高度 | **70px**（`$search-dialog-header-height`，由原 48px 增高） |
| 标题栏背景 | `linear-gradient(180deg, #FFEAEC 0%, #FFF 99%), #FFF` |
| 保存类变体背景 | `linear-gradient(174deg, #FFEAEC 2%, transparent 69%), #FFF` |
| 标题栏内边距 | `padding: 24px 24px 0`，`border-bottom: none` |
| 标题文字 | 16px / 600 / 行高 24px / `#222` |
| 内容区 | `padding: 18px 24px 24px`（顶部 18px 为「标题 → 内容」40px 视觉间距的补偿值，见下方公式） |
| 内容字号 | 14px（`$search-dialog-font-size`） |
| 遮罩 | `rgba(0,0,0,.45)` |
| 弹窗阴影 | `0 4px 20px 0 rgb(0 0 0 / 15%)` |
| 关闭按钮 | 点击区 40×40，定位 `top: 12px; right: 12px`；图标 16px，色 `#939393` |

**间距口径（重要）**：标题文字 → 内容文字 = 40px；内容文字 → 按钮上边框 = 40px。`body` 顶部 padding 由公式推导：

```scss
$search-dialog-header-title-bottom-space: $search-dialog-header-height - 24px - 24px; // 22px
$search-dialog-body-padding-top: 40px - 22px;                                        // 18px
```

## 2. 弹窗页脚

- 自定义页脚容器 `.search-dialog__footer`：`display: flex; justify-content: flex-end; gap: 12px; margin-top: 40px`。
- 按钮 `.search-dialog__btn`：高 36px、最小宽 88px、圆角 8px、左右内边距 24px、字号 14px、无边框。
  - 取消：字 `#FF3C4E`，底 `#FFEEEF`（`$toolbar-sort-active-bg`）。
  - 确认：字 `#FFF`，底 `#FF3C4E`；禁用 `opacity: .6`。
- 三个及以上按钮时允许换行（`--triple { flex-wrap: wrap }`）。

## 3. 弹窗内表单与文本

| 元素 | 规格 |
| --- | --- |
| 表单行间距 | 16px（末行 0） |
| label 宽 | 固定 70px（`$search-dialog-label-width`，右对齐），字号 14px `#222` |
| 普通行 `.search-dialog__row` | flex 居中，行高 22px，字号 14px |
| 说明文字 `.search-dialog__desc` | 14px `#4E5366`，行高 22px，下间距 16px |
| 输入框 `.search-dialog__input` | 高 40px，圆角 8px |
| 文本域 `.search-dialog__textarea` | 最小高 80px，圆角 8px，不可拖拽缩放 |
| 下拉 `.search-dialog__select` | selector 高 40px、圆角 8px、`box-shadow: none` |
| 错误提示 | 12px `#FA6419`，位于控件下方 4px |
| 链接 `.search-dialog__link` | 无边框无背景，14px `#FF3C4E` |
| 警告 `.search-dialog__tip--warning` | 14px `#FF3C4E` |
| 高亮数值 `.search-dialog__equity-count` | 14px / 500 / `#FF3C4E` |
| 手机号高亮 | `#F88D09` |

## 4. 抽屉

- 宽度 480px（表单）/ 640px（详情），圆角仅左侧 16px。
- 头部与弹窗同源：高 70px、同一渐变、标题 16px/600/`#222`。
- 内容区 `padding: 24px`，底部操作区固定在底部并加 `border-top: 1px solid #E4E7F2`。

## 5. 全局提示与气泡

| 类型 | 规格 |
| --- | --- |
| `a-message` | `z-index: 1070`（工程覆写，必须高于页面内弹窗 1060）；圆角 `2px`，内边距 `10px 16px`，白底 + 三级投影，字号 14px `rgba(0,0,0,.85)`；图标 16px：成功 `#52C41A`、警告 `#FAAD14`、错误 `#FF4D4F`、信息 `#1890FF` |
| `a-notification` | 右上角，宽 384px，圆角 16px |
| tooltip | 底 `rgba(0,0,0,.75)`（AntD 默认），字色 `#FFF`，字号 14px，内边距 `6px 8px`，圆角 `2px`，最小高 32px、最大宽 250px，箭头 5×5；`search-filter-tooltip` 变体：底 `#1F1F1F` / 12px / 圆角 8px / 内边距 `8px 12px` |
| popover | `z-index: 1030`，圆角 16px，内边距 8px，阴影 `0 4px 24px rgba(0,0,0,.08)`，选项行高 24px / 最小高 40px |

下拉面板（select dropdown）与 popover 同规格：圆角 16px、内边距 8px、选项圆角 8px、选项文字 14px `#4E5366`；激活/选中项字色 `#FF3C4E`（选中 500 字重，无底色）。

## 6. 滚动条

| 场景 | 宽 | 圆角 | 滑块 |
| --- | --- | --- | --- |
| 弹窗内容 | 6px | 3px | `#D5D9E5` |
| 下拉 / popover | 4px | 2px | `#D5D9E5` |

## 7. 代码片段

```scss
@import './variables.scss';

.search-dialog {
  font-size: 14px;

  .ant-modal-content { overflow: hidden; border-radius: 16px; }

  .ant-modal-header {
    margin: 0;
    border-bottom: none;
    padding: 24px 24px 0;
    height: 70px;
    background: linear-gradient(180deg, #ffeaec 0%, #fff 99%), #fff;
    box-sizing: border-box;
  }

  .ant-modal-title { line-height: 24px; font-size: 16px; font-weight: 600; color: #222; }

  .ant-modal-close {
    top: 12px;
    right: 12px;
    display: flex;
    justify-content: center;
    align-items: center;
    width: 40px;
    height: 40px;
    color: #939393;

    .ant-modal-close-x { width: 16px; height: 16px; font-size: 16px; line-height: 16px; }
  }

  .ant-modal-body { padding: 18px 24px 24px; font-size: 14px; }

  &--save .ant-modal-header { background: linear-gradient(174deg, #ffeaec 2%, rgba(255, 255, 255, 0) 69%), #fff; }
}

.search-dialog__footer {
  display: flex;
  justify-content: flex-end;
  margin-top: 40px;
  gap: 12px;
}

.search-dialog__btn {
  border: none;
  border-radius: 8px;
  padding: 0 24px;
  min-width: 88px;
  height: 36px;
  line-height: 36px;
  font-size: 14px;

  &--cancel { color: #ff3c4e; background: #ffeeef; }
  &--confirm { color: #fff; background: #ff3c4e; }
}
```
