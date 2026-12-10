# 表单与输入 — hunter-bpc

组件：Ant Design Vue `a-input` / `a-select` / `a-radio` / `a-checkbox` / `a-date-picker` / `a-upload`。
数值取自 `pages/resume.dispatch/components/jobInterview/*` 与 `SetJobFilter.vue`。

## 1. 控件尺寸

| 控件 | 高度 | 圆角 | 字号 | 边框 |
| --- | --- | --- | --- | --- |
| 输入框 | 36px（line-height 34px） | 8px | 14px | 1px `#D5D9E5` |
| 下拉选择器 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 自动完成（搜索型下拉） | 32px | 8px | 13px | 1px `#D5D9E5` |
| 文本域 | 自适应，内边距 `10px 12px` | 8px | 14px | 1px `#D5D9E5` |
| 日期选择器 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 单选按钮组 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 复选框外观块 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 复选框内框 | 16×16 | 4px | — | 1px `#D5D9E5` |

## 2. 状态

| 状态 | 边框 | 阴影 | 文字 |
| --- | --- | --- | --- |
| 常态 | `#D5D9E5` | 无 | `#222` |
| hover | `#426EFF` | 无 | `#222` |
| focus / open | `rgb(66 110 255 / 50%)` | `0 2px 4px 0 rgb(147 183 255 / 10%)` | `#222` |
| 禁用 | `#E4E7F3`，底 `#F6F7FB` | 无 | `#A6ACBF` |
| 错误 | `#FA5555` | 无 | 提示文字 12px `#FA6419`，位于控件下方 4px |

占位符：`#A6ACBF`。下拉打开时选中项文字保持 `#222`，不降级为灰色。

## 3. 表单布局

- label 在左：宽度按最长 label 自适应（常见 84–100px），右对齐，`margin-right: 12px`，字色 `#222`。
- 表单行间距 16–24px；一行多列时列间距 24px。
- 表单内容区统一加 `.line-height-36` 类，使控件与标签垂直居中（`padding: 20px 30px`）。
- 必填标记：label 前红色 `*`（`#FA5555`），与文字间距 4px。
- 错误提示固定占位，避免校验时布局跳动。

## 4. 筛选区（列表页顶部）

- 结构：`关键词输入框 + 下拉筛选 + 右侧按钮组（查询 / 重置）`。
- 输入框与下拉统一宽 198px（`common/components/hunterOrder/panelComponents`），高 36px，圆角 8px。
- 已选条件以标签形式回显（外观与 `rpo-web` 的 chip 一致）：高 28px，圆角 6px，底 `#F2F3F7`，字 12px `#4E5366`，标签之间间距 8px，右侧 12px 关闭图标（hover `#FA5555`）。
- 选中态外观块（如城市/岗位筛选卡）：`border: 1px solid #426EFF; color: #426EFF; background: #EDF1FF`。
- 空态筛选卡：`border: 1px dashed #426EFF`，圆角 12px，文字 16px 500 `#426EFF`（如 `MatchFilter` 的 `308×222` 卡片）。

## 5. 上传

- 拖拽区：`border: 1px dashed #D5D9E5`，圆角 8px，底 `#F6F7FB`，最小高度 120px；居中显示 24px 图标 + 14px `#4E5366` 文案 + 12px `#9399AD` 说明。
- hover / 拖入：边框与文字变 `#426EFF`，底 `#EDF1FF`。
- 已上传文件项：高 40px，圆角 8px，底 `#F6F7FB`；右侧删除图标 hover 变 `#FA5555`。

## 6. 代码片段

```less
// 输入框 / 下拉统一
.s-input__inner,
.ant-select:not(.ant-select-customize-input) .ant-select-selector {
  border: 1px solid #d5d9e5;
  border-radius: 8px;
  height: 36px;
}

.ant-select-selector {
  border: 1px solid #d5d9e5 !important;
  border-radius: 8px !important;
}
.ant-select:not(.ant-select-disabled):hover .ant-select-selector,
.ant-select-focused:not(.ant-select-disabled) .ant-select-selector {
  border-color: rgba(66, 110, 255, 0.5) !important;
  box-shadow: 0 2px 4px 0 rgba(147, 183, 255, 0.1) !important;
}

.ant-input {
  border: 1px solid #d5d9e5;
  border-radius: 8px;
  padding: 10px 12px;
  resize: none;
}

// 筛选外观块选中态
.filter-chip {
  border: 1px solid #426eff;
  border-radius: 8px;
  padding: 0 12px;
  height: 36px;
  color: #426eff;
  background: #edf1ff;
  cursor: pointer;
}
```
