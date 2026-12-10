# 按钮 — r-web

r-web 存在**两套按钮体系**，新页面优先使用 AntD `a-button`，与业务组件库（`s-button`）混用时要保证主色一致。

## 1. 两套体系对照

| 体系 | 类名 | 来源 | 说明 |
| --- | --- | --- | --- |
| AntD（主） | `.ant-btn` / `.ant-btn-primary` | `ant-design-vue` 3.2.13 | 新页面首选 |
| B 端组件库 | `.s-button--primary` / `--plain` / `--text` / `--default` | `@zpfe/datanormalization-components-vue3-b` | 由 `$dn-primary` 系列变量驱动，取值与 `$search-primary` 同源 |

## 2. 尺寸

| 类型 | 高度 | 左右内边距 | 字号 | 圆角 |
| --- | --- | --- | --- | --- |
| 大（页面主操作） | 40–44px | 24px | 14px | 8px |
| 默认（表单、弹窗页脚） | 36px | 16–20px | 14px | 8px |
| 小（列表行内、工具栏） | 28px | 12px | 13px | 6px |

业务常用固定宽度：`88px`（弹窗页脚）、`200px`（结算/提交主操作，见 `RecommendReport`）。

## 3. 类型与配色

| 类型 | AntD 类名 | 常态 | hover | active / 禁用 |
| --- | --- | --- | --- | --- |
| 主按钮 | `.ant-btn-primary` | 底 `#FF3C4E` 字 `#FFF` | 底 `#EB2636` | 底 `#B80018`；禁用底 `#F5B3BB` |
| 次按钮（线性） | `.ant-btn default` | 底 `#FFF` 字 `#4E5366` 边 `#D5D9E5` | 字/边 `#FF3C4E` | 字 `#A6ACBF` 边 `#E4E7F2` |
| 浅底按钮 | `.s-button--plain` | 底 `rgba(255,60,78,.15)` 字 `#FF3C4E` | 底 `rgba(255,60,78,.05)` 字 `#EB2636` | 字/边 `rgba(255,60,78,.45)` |
| 暖底按钮 | 自定义 | 底 `#FFF4EF` 字 `#FF3C4E`，高 36px，圆角 8px | 底 `#FFEBED` | 字 `#A6ACBF` |
| 文字按钮 | `.ant-btn-link` / `.s-button--text` | 字 `#FF3C4E` | 字 `#EB2636` | 字 `#B80018`；禁用 `#A6ACBF` |
| 复选框式按钮 | `.ant-radio-wrapper-checked` | 边 `#FF3C4E` 字 `#FF3C4E` 底 `#FFEBED` | — | — |

`common/styles/basic.less` 全局关闭了主按钮的阴影：`.ant-btn-primary { box-shadow: none; text-shadow: none }`。

## 4. 结构规范

- 按钮内使用 flex 居中，图标与文字间距 6px。
- 弹窗页脚按钮右对齐，间距 12px。
- 表格行内操作用文字按钮（12–13px `#FF3C4E`），多个操作用 1px `#E4E7F2` 竖线分隔，左右各 8px。
- 面板底部的提交类主操作按钮可用固定宽 200px，右对齐。
- 卡片 hover 态：描边变 `#FF3C4E`，底色变 `#FFF5F6`。

## 5. 状态与交互

- `transition: all 0.2s`。
- 加载中：按钮内旋转图标 + 禁用点击，宽度不变。
- 禁用：`cursor: not-allowed`，使用 `#A6ACBF` / `#F5B3BB` 而非 `opacity`，保证可读性。
- 所有按钮 hover 不得出现 AntD 默认的蓝色。

## 6. 代码片段

```less
// 主按钮统一到新版主色
.ant-btn-primary {
  border-color: #ff3c4e;
  background: #ff3c4e;

  &:hover { border-color: #eb2636; background: #eb2636; }
  &:active { border-color: #b80018; background: #b80018; }
  &[disabled] { border-color: #f5b3bb; background: #f5b3bb; }
}

// 次按钮
.ant-btn:not(.ant-btn-primary):not(.ant-btn-link):not([disabled]) {
  border-color: #d5d9e5;
  color: #4e5366;

  &:hover { border-color: #ff3c4e; color: #ff3c4e; }
}

// 业务组件库按钮（由变量驱动，这里给出取值来源）
.s-button--primary {
  border-color: #ff3c4e;
  background: #ff3c4e;

  &:hover { border-color: #eb2636; background: #eb2636; }
  &:active { border-color: #b80018; background: #b80018; }
  &.is-disabled { border-color: #f5b3bb; background: #f5b3bb; }
}
```
