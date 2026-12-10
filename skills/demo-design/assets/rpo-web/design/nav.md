# 菜单与导航 — rpo-web

导航层**不使用组件库**，直接用 HTML + CSS 实现。可直接复制 `menu.html` 作为页面骨架。
数值取自 `extensions/shared-modules/aside-layout/components/AsideLayout.vue`。

## 1. 整体骨架

| 区域 | 尺寸 | 底色 |
| --- | --- | --- |
| 侧边栏 | 展开 188px / 折叠 56px | `#FFFFFF` |
| 侧边栏与内容区之间 | 无分割线，靠底色差区分（内容区 `#F4F5F8`） | — |
| 顶部栏 | 高 56px | `#FFFFFF` |
| 主内容区 | 自适应，`padding: 16px 24px` | `#F4F5F8` |

折叠状态由容器 `class="is-collapse"` 控制，宽度用 `flex: 0 0 56px` 而非固定 width，避免内容区抖动。

## 2. 侧边栏菜单项

| 状态 | 尺寸 | 圆角 | 底色 | 文字 |
| --- | --- | --- | --- | --- |
| 常态 | 168×56 | 14px | 透明 | 14px `#4E5366` |
| hover | 168×56 | 14px | `#F2F3F7` | 14px `#222` |
| 选中 | 168×56 | 14px | `#5586FE` | 14px `#FFF`，字重 500 |
| 选中 hover | 168×56 | 14px | `#4A7BF6` | `#FFF` |
| 禁用 | 168×56 | 14px | 透明 | 14px `#C5CAD9`，`cursor: not-allowed` |

- 菜单项左右外边距 10px（`padding: 0 10px` 在容器上），相邻项垂直间距 8px（`margin-top: 8px`）。
- 图标 20×20，与文字间距 12px；折叠态下仅显示图标并居中（菜单项变为 36×36，圆角 10px）。
- 徽标（未读数）：高 18px，圆角 9px，底 `#FA5555`，字 11px `#FFF`，右对齐。
- 展开/折叠开关放在侧边栏底部，图标 20px，色 `#9399AD`，hover `#426EFF`。

## 3. 顶部栏

- 左侧：菜单折叠按钮（24px 图标）+ 页面标题（16px 500 `#222`）或面包屑。
- 面包屑：13px，分隔符 `/`（`#C5CAD9`），末项 `#222` 不可点击，其余项 `#9399AD` hover `#426EFF`。
- 右侧：操作按钮组 + 头像（32×32 圆形）+ 用户名（14px `#4E5366`）。
- 底部 1px `#EDEFF7` 分割线。

## 4. 页内标签导航

用于同一页面内的平级视图切换（如「我的人才库 / 推荐人才 / 高级简历」）。

| 项 | 值 |
| --- | --- |
| 标签高度 | 40px |
| 文字 | 14px `#4E5366`，选中 14px 500 `#426EFF` |
| 下划线 | 选中项底部 2px `#426EFF`，宽度等于文字宽度 |
| 间距 | 标签之间 24px |
| 容器 | 底部 1px `#EDEFF7` 分割线 |
| hover | 文字变 `#222`，不显示下划线 |

## 5. 交互与可访问性

- 菜单项使用 `<a>` 或 `<button>` 语义标签，选中项加 `aria-current="page"`。
- 键盘 `Enter` / `Space` 可触发，focus 时显示 `outline: 2px solid rgb(66 110 255 / 40%)`。
- 折叠态需要保留 `title` 属性作为 tooltip。
- 所有 hover / 选中切换 `transition: background-color 0.2s, color 0.2s`。

## 6. 代码片段

```css
.app-aside {
  flex: 0 0 188px;
  background: #fff;
  transition: flex-basis 0.2s ease;
}
.app-aside.is-collapse {
  flex: 0 0 56px;
}
.app-aside__menu-item {
  display: flex;
  align-items: center;
  margin-top: 8px;
  border-radius: 14px;
  padding: 0 10px;
  height: 56px;
  font-size: 14px;
  color: #4e5366;
  cursor: pointer;
  transition: background-color 0.2s, color 0.2s;
}
.app-aside__menu-item:hover {
  background: #f2f3f7;
  color: #222;
}
.app-aside__menu-item.is-active {
  font-weight: 500;
  color: #fff;
  background: #5586fe;
}
```
