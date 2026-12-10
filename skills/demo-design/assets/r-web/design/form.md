# 表单与输入 — r-web

组件：Ant Design Vue `a-input` / `a-select` / `a-radio` / `a-checkbox` / `a-date-picker` / `a-upload`；辅以 Element Plus。
新体系的统一原则：**只靠边框变色表达聚焦，关闭一切聚焦阴影**（`$search-control-focus-shadow: none`）。

## 1. 控件尺寸

| 控件 | 高度 | 圆角 | 字号 | 边框 |
| --- | --- | --- | --- | --- |
| 输入框 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 下拉选择器 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 日期选择器 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 文本域 | 自适应，内边距 `10px 12px` | 8px | 14px | 1px `#D5D9E5` |
| 单选框 / 复选框 | 16×16 | 2px / 4px | 14px | 1px `#D5D9E5` |
| 标签 | 高 24px | 4px | 13px | 无边框，底 `#F2F3F7` |

## 2. 状态

| 状态 | 边框 | 阴影 | 说明 |
| --- | --- | --- | --- |
| 常态 | `#D5D9E5` | 无 | 文字 `#222` |
| hover | `#C5CAD9`（下拉为 `#FF3C4E`） | 无 | — |
| focus | `#FF3C4E` | **无**（`box-shadow: none !important`） | 选中项文字保持 `#222`，不降级为灰 |
| 禁用 | `#E4E7F2`，底 `#F5F7FA` | 无 | 文字 `#A6ACBF` |
| 错误 | `#FF3C4E` | 无 | 提示文字 12px `#FA6419`，位于控件下方 4px |

占位符：`#A6ACBF`，字重 400（`!important` 覆写 AntD 默认浅灰）。

## 3. 选中态配色

| 控件 | 选中样式 |
| --- | --- |
| 复选框 | 内框边/底 `#FF3C4E`；hover 边框 `#FF3C4E` |
| 单选框 | 边/字 `#FF3C4E`，底 `#FFEBED` |
| 日期选择器 | 面板激活条 `background: #FF3C4E`；选中日期格底 `#FF3C4E`；范围底色 `#FFEBED`；今日边框 `#FF3C4E`；「今天」按钮字色 `#FF3C4E` |

## 4. 表单布局

- label 在左：固定宽 70px（弹窗内，由原 84px 收窄），右对齐，字号 14px，色 `#222`。
- 表单行间距 16px（`.ant-form-item { margin-bottom: 16px }`，末行 `margin-bottom: 0`）。
- 必填标记：label 前 `#FF3C4E` 星号，与文字间距 4px。
- 错误提示固定占位，避免校验时布局跳动。
- 弹窗内表单区：内容文字 ↔ 按钮边框间距 40px。

## 5. 筛选 / 工具栏

- 排序激活项底 `#FFEEEF`，文字 `#FF3C4E`。
- 已选条件标签：高 24px，圆角 4px，底 `#F2F3F7`，字 13px `#4E5366`，右侧 12px 关闭图标（hover `#FF3C4E`）。
- 提示类条幅：`background: linear-gradient(90deg, #FDF2F3 0%, #FFF 100%)`，字 13px `#FF3C4E`，内边距 `8px 12px`，圆角 8px。
- 卡片 hover：描边 `#FF3C4E`，底 `#FFF5F6`。

## 6. 上传

- 拖拽区：`border: 1px dashed #D5D9E5`，圆角 8px，底 `#F5F7FA`，最小高度 120px；居中显示 24px 图标 + 14px `#4E5366` 文案 + 12px `#9399AD` 说明。
- hover / 拖入：边框与文字变 `#FF3C4E`，底 `#FFEBED`。
- 已上传文件项：高 40px，圆角 8px，底 `#F5F7FA`；右侧删除图标 hover `#FF3C4E`。

## 7. 代码片段

```scss
@import './variables.scss';

.ant-input,
.ant-input-affix-wrapper,
.ant-input-number,
.ant-picker,
.ant-select:not(.ant-select-customize-input) .ant-select-selector,
.s-input__inner {
  border-color: $search-control-border;
}

// 统一关闭聚焦阴影，只靠边框变色
.ant-input:focus,
.ant-input-affix-wrapper:focus,
.ant-input-affix-wrapper-focused,
.ant-picker-focused,
.ant-select-focused:not(.ant-select-disabled) .ant-select-selector,
.ant-select-open:not(.ant-select-disabled) .ant-select-selector,
.s-input__inner:focus {
  border-color: $search-primary;
  box-shadow: $search-control-focus-shadow !important; // none
}

.ant-input-textarea textarea {
  padding: 10px 12px !important;
}

.ant-input::placeholder,
.ant-select-selection-placeholder {
  font-weight: $search-placeholder-font-weight !important;
  color: $search-placeholder-color !important;
}

// 下拉打开时选中项文字保持 #222
.ant-select-single.ant-select-open .ant-select-selection-item {
  color: $search-text !important;
}
```
