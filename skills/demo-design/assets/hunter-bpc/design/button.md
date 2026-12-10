# 按钮 — hunter-bpc

组件：Ant Design Vue `a-button`。全局圆角 4px（`common/styles/basic.less`）；业务页内按钮覆写为 8px。

## 1. 尺寸

| 类型 | 高度 | 左右内边距 | 字号 | 圆角 |
| --- | --- | --- | --- | --- |
| 大（下单/支付主操作） | 44px | 48px | 14px | 8px |
| 默认（表单、弹窗） | 36px | 20px | 14px | 8px |
| 小（列表行内、标签区） | 30px | 10px | 13px | 8px |
| 迷你（表格行内） | 24px | 8px | 12px | 4px |

业务常用固定宽度：`88px`（弹窗页脚）、`93px`（卡片操作）、`152px`（结算主操作）。

## 2. 类型与配色

| 类型 | 类名 | 常态 | hover | active / 禁用 |
| --- | --- | --- | --- | --- |
| 主按钮 | `.ant-btn-primary` | 底 `#426EFF` 字 `#FFF` | 底 `#5C84FF` | 底 `#3051CC`；禁用底 `#AAC3FF` |
| 次按钮（线性） | `.ant-btn` | 底 `#FFF` 字 `#4E5366` 边 `#D5D9E5` | 字/边 `#426EFF` | 字 `#A6ACBF` 边 `#E4E7F2` |
| 浅底按钮 | 自定义 | 底 `#EDF1FF` 字 `#426EFF` | 底 `#DCE6FF` | 禁用字 `#A6ACBF` |
| 文字按钮 | `.ant-btn-link` | 字 `#426EFF`，`padding: 0` | 字 `#5C84FF` | 字 `#A6ACBF` |
| 危险按钮 | `.ant-btn-dangerous` | 底 `#FA5555` 字 `#FFF` | 底 `#FF7A7A` | 底 `#F5B7B7` |
| 虚线添加 | 自定义 | 边 1px dashed `#426EFF` 字 `#426EFF` | 底 `#F5F7FF` | — |

弹窗页脚标准组合：左侧「取消」= 浅底（`#EDF1FF` 底 / `#426EFF` 字），右侧「确定」= 主按钮（`#426EFF` 底 / `#FFF` 字），两者均为 88×36、圆角 8px。

## 3. 结构规范

- 按钮内使用 flex 居中，`line-height: 1`，避免基线偏移。
- 图标与文字间距 6px；图标按钮为正方形（宽 = 高），图标 14–16px。
- 弹窗页脚按钮右对齐，间距 12px；页脚区域顶部 1px `#EDEFF7` 分割线。
- 表格行内操作用文字按钮（`.ant-btn-link`，`padding: 0`），多个操作用 1px `#EDEFF7` 竖线分隔，左右各 8px。
- 吸底栏内的主操作按钮右对齐，与左侧信息区之间留最小 24px 间距。

## 4. 状态与交互

- 所有状态切换 `transition: all 0.2s`。
- 加载中：按钮内显示旋转图标并禁用点击，宽度不变。
- 禁用：`cursor: not-allowed`，用色板中的 disabled 值而非 `opacity`，保证文字对比度。

## 5. 代码片段

```less
// 全局（common/styles/basic.less）
.ant-btn { border-radius: 4px; }
.ant-btn-primary {
  border-radius: 4px;
  background-color: #426eff;
}
.ant-btn-link { padding: 0; }

// 业务页内覆写为 8px
.resume-dispatch {
  .ant-btn {
    border-radius: 8px;
    height: 36px;
    padding: 0 20px;
  }
  .ant-btn-primary {
    border-color: #426eff;
    background: #426eff;
    &:hover { border-color: #5c84ff; background: #5c84ff; }
  }
  .ant-btn:not(.ant-btn-primary):not(.ant-btn-link) {
    border-color: #d5d9e5;
    color: #4e5366;
    &:hover { border-color: #426eff; color: #426eff; }
  }
}
```
