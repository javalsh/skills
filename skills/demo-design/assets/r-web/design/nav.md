# 菜单与导航 — r-web

**约定：菜单不使用组件库，直接用 HTML + CSS 实现。** 页面骨架直接复制本目录同级的 `menu.html`。
来源：`common/components/layout/AppHeader.vue`（顶栏导航）、`GlobalRightToolbar.vue`（右侧工具栏）、`AppLayout.vue`（页面容器）、`AppHeaderTip.vue`（顶部提示条）、`pages/recommend.resume.new/components/RecommendReport.vue`（竖条标题）。

## 1. 顶栏

| 项 | 值 |
| --- | --- |
| 高度 | 56px |
| 底色 | `#FFFFFF`，下边框 1px `#F0F0F0`，阴影 `0 1px 4px rgba(0,0,0,.04)` |
| 内容宽 | 1200px 居中（与 `$search-content-width` 一致） |
| Logo | 高 40px，`width: auto`，左贴 0 |
| 菜单起点 | 距 logo 80px（`margin-left: 80px`） |
| 菜单项行高 | 56px（与顶栏等高，整块可点） |
| 菜单项间距 | 右间距 40px，最后一项 0 |
| 菜单字号 | **16px**（hover / 选中不得回落到 14px，否则抖动） |
| 常态字色 | `#222222` |
| hover 字色 | `#FF3C4E` |
| 选中态 | 字 `#FF3C4E` + 字重 **600** |
| 下划线 | 用 `::before` 绘制（**不要用 AntD 的 `::after`**，它会带主题色 `#DD001B`）：距底 8px、高 2px、居中 24px 宽（`linear-gradient(90deg, transparent calc(50% - 12px), #FF3C4E calc(50% - 12px), #FF3C4E calc(50% + 12px), transparent calc(50% + 12px))`），opacity 0 → 1，过渡 `.3s cubic-bezier(.645,.045,.355,1)` |
| 二级菜单 | 展开时箭头图标 12×12 旋转 180°；面板最小宽 120px |

## 2. 顶栏右侧

- 用户区：头像 20×20 圆形，用户名 14px / 500 / 最大宽 120px 省略，箭头 12×12 距文字 4px。
- 消息红点：6×6 圆形 `#FA5555`，偏移 `top: -1px; right: -3px`。
- 全局右侧工具栏（浮动）：固定右侧垂直居中，宽 48px、圆角 24px、内边距 `14px 10px`、边框 1px `#E4E7F2`、底 `rgba(255,255,255,.96)`、阴影 `0 2px 8px 0 rgba(0,51,153,.1)`。
  - 图标区 28×20（背景图 20×20 居中），hover 变 `#FF3C4E`。
  - 分隔线 28×1 `#E4E7F2`，上下各 14px。
  - 气泡：圆角 8px、内边距 `6px 10px`、13px `#1F2329`、白底、阴影 `0 4px 12px rgba(34,34,34,.12)`。
  - 二维码卡片：147×175（运营版 199 高），圆角 12px，内边距 16px，二维码 115×115。

## 3. 顶部提示条

| 项 | 值 |
| --- | --- |
| 尺寸 | 1197 × 48px |
| 圆角 / 描边 | 12px / 1px `#FFDADD` |
| 底色 | `#FFF4F4` |
| 内边距 | `0 12px`，图标 20×20 距文字 8px |
| 位置 | 顶栏下方，`transform: translateY(-4px)` |

## 4. 页内标签导航

- AntD `a-tabs` 的 `ink-bar`：`border-bottom: none`，**高 3px**，宽度收敛为居中 16px 短条：`background: linear-gradient(90deg, transparent, transparent calc(50% - 8px), #FF3C4E 0, #FF3C4E calc(50% + 8px), transparent 0)`。
- 标签字号 16px，间距 50px，常态字色 `#4E5366`，选中 `#FF3C4E`。
- 区块标题竖条（`RecommendReport` 既有做法）：标题 18px / 600 / `#222`，行高 25px；左侧 3px × 16px 圆角 2px `#FF3C4E` 竖条，偏移 `top: 4px; left: -11px`。
- 竖向菜单（左侧 200px 导航 + 折叠 64px）按 rpo-web 风格处理；r-web 现有页面为**横向顶栏**结构，无左侧栏。

## 5. 页面容器

```less
.app-container {
  position: relative;
  top: 0;
  margin: 20px auto 0;
  width: 1200px;
  min-height: calc(100vh - 280px);
}
```

## 6. 代码片段

```html
<header class="app-header">
  <a class="app-header__logo" href="./index.html">智联卓聘</a>
  <nav class="app-header__nav">
    <a class="app-header__item is-active" href="#">推荐简历</a>
    <a class="app-header__item" href="#">人才搜索</a>
    <a class="app-header__item" href="#">我的订单</a>
  </nav>
</header>
```

```less
.app-header {
  display: flex;
  align-items: center;
  margin: 0 auto;
  width: 1200px;
  height: 56px;

  &__logo { height: 40px; font-size: 20px; font-weight: 600; color: #ff3c4e; line-height: 40px; }

  &__nav { display: flex; margin-left: 80px; height: 100%; }

  &__item {
    position: relative;
    display: flex;
    align-items: center;
    margin-right: 40px;
    height: 100%;
    font-size: 16px;
    color: #222;
    text-decoration: none;
    transition: color 0.2s;

    // 居中 24px 短下划线，替代 AntD 的整条下划线
    &::before {
      position: absolute;
      right: 0;
      bottom: 8px;
      left: 0;
      height: 2px;
      background: linear-gradient(
        90deg,
        transparent calc(50% - 12px),
        #ff3c4e calc(50% - 12px),
        #ff3c4e calc(50% + 12px),
        transparent calc(50% + 12px)
      );
      content: '';
      opacity: 0;
      transition: opacity 0.3s cubic-bezier(0.645, 0.045, 0.355, 1);
    }

    &:hover,
    &.is-active { color: #ff3c4e; }

    &.is-active { font-weight: 600; }

    &:hover::before,
    &.is-active::before { opacity: 1; }

    &:last-child { margin-right: 0; }
  }
}
```
