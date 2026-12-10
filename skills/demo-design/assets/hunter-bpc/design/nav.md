# 菜单与导航 — hunter-bpc

导航层**不使用组件库**，直接用 HTML + CSS 实现。可直接复制 `menu.html` 作为页面骨架。
数值取自 `common/components/layout/components/PageHeader.vue` 与 `common/styles/basic.less`。

## 1. 整体骨架

| 区域 | 尺寸 | 底色 |
| --- | --- | --- |
| 顶部导航 | 高 56px | `#FFFFFF` |
| 页面内容区 | `padding: 16px 24px` | `#F2F3F7` |
| 页脚 | `padding: 24px 50px`，高 60px | `#F5F6FA`，文字 14px `#7A7F99` |

顶部导航底部 1px `#EDEFF7` 分割线（或 1px `#E4E7F3`，与页面卡片描边一致）。

## 2. 顶部导航结构

```
[Logo 126px] [横向菜单项 × N] ······ [右侧：操作入口 + 消息 + 头像 + 用户名]
```

| 元素 | 规范 |
| --- | --- |
| Logo | 宽 126px，高 32px，距左 24px |
| 菜单项 | 高度 56px（撑满导航），左右内边距 20px，文字 14px `#4E5366` |
| 菜单项 hover | 文字 `#426EFF` |
| 菜单项选中 | 文字 `#426EFF`，字重 500，底部指示条 |
| 选中指示条 | 高 2px，色 `#426EFF`，宽 `calc(25% - 10px)`，水平居中（`left: 50%; transform: translateX(-50%)`） |
| 右侧用户区 | 头像 32×32 圆形 + 用户名 14px `#4E5366`，与菜单区之间留最小 24px |

指示条宽度按菜单项宽度的 25% 居中，是该风格的既有实现；菜单项数量变化时保持同样的「短横线居中」观感即可。

## 3. 左侧菜单（页面内二级导航）

| 状态 | 高 | 圆角 | 底色 | 文字 |
| --- | --- | --- | --- | --- |
| 常态 | 40px | 8px | 透明 | 14px `#4E5366` |
| hover | 40px | 8px | `#F6F7FB` | 14px `#222` |
| 选中 | 40px | 8px | `#EDF1FF` | 14px 500 `#426EFF` |
| 禁用 | 40px | 8px | 透明 | 14px `#A6ACBF`，`cursor: not-allowed` |

- 菜单宽度 168–200px，菜单项左右外边距 8px，相邻项垂直间距 4px。
- 图标 16px，与文字间距 8px。
- 徽标：高 18px，圆角 9px，底 `#FA5555`，字 11px `#FFF`，右对齐。

## 4. 页内标签导航

| 项 | 值 |
| --- | --- |
| 高度 | 40px |
| 文字 | 14px `#4E5366`，选中 14px 500 `#426EFF` |
| 下划线 | 选中项底部 2px `#426EFF`，宽度等于文字宽度 |
| 间距 | 标签之间 24px |
| 容器 | 底部 1px `#EDEFF7` 分割线 |

## 5. 吸底操作栏

- 高度 56–64px，白底，顶部无分割线，阴影 `0 -2px 16px 0 rgb(197 202 217 / 40%)`。
- 左侧：金额 / 数量等汇总信息（金额 22px 600 `#426EFF`）。
- 右侧：主操作按钮（152×44，圆角 8px）。
- 出现时页面底部预留 `padding-bottom: 72px`。

## 6. 交互与可访问性

- 菜单项使用 `<a>` 或 `<button>` 语义标签，选中项加 `aria-current="page"`。
- 键盘 `Enter` / `Space` 可触发，focus 时 `outline: 2px solid rgb(66 110 255 / 50%)`。
- 所有 hover / 选中切换 `transition: background-color 0.2s, color 0.2s`。

## 7. 代码片段

```less
// 全局：横向菜单指示条
.ant-menu-horizontal > .ant-menu-item::after,
.ant-menu-horizontal > .ant-menu-submenu::after {
  left: 50%;
  transform: translate(-50%);
  width: calc(25% - 10px);
}

// 纯 HTML 实现的导航
.app-header {
  display: flex;
  align-items: center;
  flex-shrink: 0;
  border-bottom: 1px solid #edeff7;
  padding: 0 24px;
  height: 56px;
  background: #fff;

  &__logo { width: 126px; height: 32px; }

  &__menu {
    display: flex;
    margin-left: 24px;
    height: 100%;
  }

  &__menu-item {
    position: relative;
    display: flex;
    align-items: center;
    padding: 0 20px;
    height: 100%;
    font-size: 14px;
    color: #4e5366;
    cursor: pointer;
    transition: color 0.2s;

    &:hover { color: #426eff; }

    &.is-active {
      font-weight: 500;
      color: #426eff;

      &::after {
        position: absolute;
        bottom: 0;
        left: 50%;
        transform: translateX(-50%);
        width: calc(25% - 10px);
        height: 2px;
        background: #426eff;
        content: "";
      }
    }
  }
}
```
