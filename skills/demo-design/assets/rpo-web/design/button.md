# 按钮 — rpo-web

组件：Element Plus。全局规则：`.el-button:not(.is-text) { border-radius: 8px }`。

## 1. 尺寸

| 类型 | 高度 | 左右内边距 | 字号 | 圆角 |
| --- | --- | --- | --- | --- |
| 大（页面主操作） | 40px | 20px | 14px | 8px |
| 默认（表单、弹窗） | 36px | 16px | 14px | 8px |
| 小（表格行内） | 28px | 12px | 12px | 6px |

主操作按钮固定宽度常用值：`106px`（设计稿「搜索」「添加」类）。图标 + 文字时改为内边距自适应。

## 2. 类型与配色

| 类型 | 类名 | 常态 | hover | active | 禁用 |
| --- | --- | --- | --- | --- | --- |
| 主按钮 | `.el-button--primary` | 底 `#426EFF` 字 `#FFF` 边 `#426EFF` | 底 `#5C84FF` | 底 `#3051CC` | 底/边 `#AAC3FF` 字 `#FFF` |
| 次按钮（线性） | `.el-button--default` | 底 `#FFF` 字 `#4E5366` 边 `#D5D9E5` | 字/边 `#426EFF` | 字/边 `#3051CC` | 字 `#A6ACBF` 边 `#E4E7F2` |
| 浅底按钮 | 自定义 | 底 `#EDF1FF` 字 `#426EFF` | 底 `#DCE6FF` | 底 `#CBD9FF` | 底 `#EDF1FF` 字 `#A6ACBF` |
| 文字按钮 | `.el-button.is-text` | 字 `#426EFF` 无内边距 | 字 `#5C84FF` | 字 `#3051CC` | 字 `#A6ACBF` |
| 危险按钮 | `.el-button--danger` | 底 `#FA5555` 字 `#FFF` | 底 `#FF7A7A` | 底 `#D93B3B` | 底 `#F5B7B7` |
| 虚线添加 | 自定义 | 边 1px dashed `rgb(66 110 255 / 40%)` 字 `#426EFF` | 边 `rgb(66 110 255 / 80%)` | — | 字 `#A6ACBF` |

## 3. 结构规范

- 高度与行高一致（按钮内 `line-height: 1`，用 flex 居中，避免字体基线偏移）。
- 图标与文字间距 6px；仅有图标时按钮为正方形（宽 = 高），图标 14–16px。
- 按钮组内相邻按钮间距 8px；弹窗页脚按钮右对齐，两个按钮等宽（`min-width: 88px`），间距 12px。
- 表格行内操作按钮用文字按钮，多个操作用 1px `#EDEFF7` 竖线分隔，左右各留 8px。

## 4. 状态与交互

- 所有状态切换 `transition: all 0.2s ease`。
- 加载中：文字前放置 14px 旋转图标，按钮宽度不变化（禁用点击，保留原底色 70% 透明度）。
- 禁用：`cursor: not-allowed`，不使用 `opacity`，改用色板中的 disabled 值保证对比度。

## 5. 代码片段

```html
<!-- 主按钮 -->
<button class="el-button el-button--primary">搜索</button>

<!-- 次按钮 -->
<button class="el-button">重置</button>

<!-- 文字按钮 -->
<button class="el-button is-text">查看详情</button>
```

```css
.el-button:not(.is-text) {
  border-radius: 8px;
  height: 36px;
  padding: 0 16px;
  font-size: 14px;
  transition: all 0.2s ease;
}
.el-button--primary {
  --el-button-default-bg-color: #426eff;
  --el-button-hover-bg-color: #5c84ff;
  --el-button-active-bg-color: #3051cc;
  --el-button-disabled-bg-color: #aac3ff;
  --el-button-default-border-color: #426eff;
  --el-button-hover-border-color: #5c84ff;
  --el-button-active-border-color: #3051cc;
  --el-button-disabled-border-color: #aac3ff;
}
```
