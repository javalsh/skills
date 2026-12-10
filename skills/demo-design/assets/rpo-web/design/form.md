# 表单与输入 — rpo-web

组件：Element Plus。所有表单控件的聚焦外发光统一使用主色 10% 透明值，不使用组件库默认蓝色。

## 1. 控件尺寸

| 控件 | 高度 | 圆角 | 字号 | 边框 |
| --- | --- | --- | --- | --- |
| 输入框 / 文本域 | 36px（文本域自适应，内边距 10px 12px） | 8px | 14px | 1px `#D5D9E5` |
| 下拉选择器 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 小号筛选器（搜索栏内） | 32px | 6px | 13px | 1px `#D5D9E5` |
| 日期选择器 | 36px | 8px | 14px | 1px `#D5D9E5` |
| 单选框 / 复选框 | 16×16 | 2px / 4px | 14px | 1px `#D5D9E5` |
| 标签（chip） | 28px | 6px | 12px | 无边框，底 `#F2F3F7` |

## 2. 状态

| 状态 | 边框 | 外发光 | 文字 |
| --- | --- | --- | --- |
| 常态 | `#D5D9E5` | 无 | `#222` |
| hover | `#C5CAD9` | 无 | `#222` |
| focus | `#426EFF` | `0 0 0 2px rgb(66 110 255 / 10%)` | `#222` |
| 禁用 | `#E4E7F2`，底 `#F8F9FC` | 无 | `#A6ACBF` |
| 错误 | `#FA5555` | `0 0 0 2px rgb(250 85 85 / 10%)` | 提示文字 12px `#FA5555`，位于控件下方 4px |
| 只读 | 无边框，底 `#F8F9FC` | 无 | `#4E5366` |

占位符：`#A6ACBF`，字重 400。

弹窗内输入框改用 `box-shadow: 0 0 0 1px #E4E7F2` 替代边框，圆角 8px；聚焦时 shadow 变 `0 0 0 1px #426EFF`。

## 3. 表单布局

- label 在左：固定宽度（设计稿 70–84px），右对齐，`margin-right: 12px`，文字 14px `#222`。
- 表单行纵向间距 16px；一行多列时列间距 16px。
- 必填标记：label 前红色 `*`，`#FA5555`，与文字间距 4px。
- 错误提示固定占位 `min-height: 20px`，避免校验时布局跳动。

## 4. 搜索栏（列表页顶部）

- 结构：`筛选控件（32px）+ 垂直 1px 分隔线 + 已选条件 chip 区 + 右侧「重置 / 搜索」按钮组`。
- 已选条件 chip：高 28px，圆角 6px，底 `#F2F3F7`，字 12px `#4E5366`，右侧 12px 关闭图标（hover 变 `#426EFF`）。
- chip 之间间距 8px；条件超过一行时自动换行，行间距 8px。
- 展开/收起筛选：文字按钮 13px `#426EFF`，带 12px 箭头图标（旋转 180° 表示展开）。

## 5. 上传

- 拖拽区：`border: 1px dashed #D5D9E5`，圆角 8px，底 `#F8F9FC`，最小高度 120px，居中显示 24px 上传图标 + 14px `#4E5366` 文案 + 12px `#9399AD` 说明。
- hover / 拖入：边框与文字变 `#426EFF`，底 `#F5F7FF`。
- 已上传文件项：高 40px，圆角 6px，底 `#F8F9FC`，左侧文件图标，右侧删除图标（hover `#FA5555`）。

## 6. 代码片段

```css
.el-input__wrapper {
  border-radius: 8px;
  box-shadow: 0 0 0 1px #d5d9e5;
}
.el-input__wrapper.is-focus {
  box-shadow: 0 0 0 1px #426eff, 0 0 0 2px rgb(66 110 255 / 10%);
}
.el-input__inner::placeholder {
  color: #a6acbf;
  font-weight: 400;
}
.el-select__wrapper {
  border-radius: 8px;
  min-height: 36px;
}
.el-form-item {
  margin-bottom: 16px;
}
```
