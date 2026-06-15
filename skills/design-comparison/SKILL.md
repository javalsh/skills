---
name: design-comparison
description: >-
  将线上/开发环境的 UI 与设计稿进行逐项精确对比，输出差异报告。
  当用户要求对比设计稿、检查 UI 还原度、或验证样式修改是否符合设计规范时使用。
---

# 设计稿对比

将浏览器中的实际 UI 与设计稿进行系统化、量化对比，输出结构化差异报告。

## 前提条件

- **MCP: chrome-devtools** — 用于截图和执行 JS 测量脚本
- **MCP: mastergo-magic-mcp** — 获取设计稿 DSL 数据
- 浏览器已打开目标页面，弹窗/组件已展开

## 核心原则

1. **量化优先**：所有属性必须用 JS 精确测量，禁止目测判断
2. **全面扫描**：逐区域、逐元素扫描，不可只检查"改过的"部分
3. **区域过渡**：必须检查区域之间的间距（如 header→body、body→footer）
4. **批量测量**：一次 evaluate_script 尽可能多测，减少往返

## 指令

### Step 1: 获取设计稿基准数据

从设计稿中提取所有数值规格。使用 mastergo-magic-mcp 的 `getDsl` 获取关键图层的 DSL。

将设计稿划分为以下区域，记录每个区域的规格：

```
┌─────────────────────────────────────┐
│  Header 区域                        │
│  (标题、副标题、关闭按钮、背景)       │
├─────────────────────────────────────┤
│  Body 区域                          │
│  (表单项、输入框、标签、滑块等)       │
├─────────────────────────────────────┤
│  Footer 区域                        │
│  (操作按钮、辅助操作)                │
└─────────────────────────────────────┘
```

### Step 2: 执行全量测量脚本

**必须一次性测量以下所有维度**，按检查清单逐项采集。使用 `evaluate_script` 批量获取。

#### 检查清单

按以下 7 大类、逐区域检查：

**A. 容器与布局**
- [ ] 容器宽高（modal/card/panel）
- [ ] 圆角（border-radius）
- [ ] 背景（颜色/渐变方向与色值/图片）
- [ ] 边框（border 颜色、宽度、样式）
- [ ] 阴影（box-shadow）

**B. 区域间距（最易遗漏）**
- [ ] 容器顶部到第一个元素的距离
- [ ] Header 区域到 Body 区域的间距
- [ ] Body 区域到 Footer 区域的间距
- [ ] 容器底部到最后一个元素的距离
- [ ] 容器左右到内容的 padding

**C. 元素定位**
- [ ] 每个独立元素距容器四边的距离（top/right/bottom/left）
- [ ] 关闭/最小化等功能按钮的精确位置
- [ ] 浮动元素（icon、badge）的相对位置

**D. 排版（Typography）**
- [ ] 字号（font-size）
- [ ] 字重（font-weight）
- [ ] 颜色（color）
- [ ] 行高（line-height）
- [ ] 字间距（letter-spacing）
- [ ] 文本对齐（text-align）

**E. 表单元素**
- [ ] 输入框/选择器：宽、高、圆角、边框色、背景色
- [ ] Label 宽度是否统一（同行元素的 label 必须等宽才能对齐）
- [ ] 表单项之间的垂直间距
- [ ] 同行表单项之间的水平间距
- [ ] 每行的表单项数量与排列方式

**F. 按钮与交互元素**
- [ ] 按钮：宽、高（或 min-width/height）、圆角
- [ ] 按钮：背景色、文字色、边框
- [ ] 按钮组间距
- [ ] 图标：尺寸（svg viewBox / font-size）、颜色
- [ ] 图标与文字的间距

**G. 特殊元素**
- [ ] Slider/Range：轨道高度、thumb 尺寸、颜色
- [ ] Tag/Badge：高度、圆角、背景色、文字色
- [ ] 分割线（Divider）：颜色、粗细、margin

### Step 3: 对比与输出差异报告

测量脚本模板（根据实际组件调整选择器）：

```javascript
() => {
  const cs = (el) => window.getComputedStyle(el);
  const rect = (el, ref) => {
    const r = el.getBoundingClientRect();
    const p = ref.getBoundingClientRect();
    return {
      top: Math.round(r.top - p.top),
      right: Math.round(p.right - r.right),
      bottom: Math.round(p.bottom - r.bottom),
      left: Math.round(r.left - p.left),
      width: Math.round(r.width),
      height: Math.round(r.height),
    };
  };
  const container = document.querySelector('目标容器选择器');
  // ... 测量各元素
  return { /* 所有测量值 */ };
}
```

将测量结果与设计稿基准对比，输出差异表：

```markdown
## 差异报告

### A. 容器与布局
| 属性 | 设计值 | 实际值 | 差异 | 状态 |
|------|--------|--------|------|------|
| modal border-radius | 16px | 8px | +8px | ❌ |
| header background | linear-gradient(...) | #fff | 不匹配 | ❌ |

### B. 区域间距
| 位置 | 设计值 | 实际值 | 差异 | 状态 |
|------|--------|--------|------|------|
| header→body 间距 | 0px | 56px | +56px | ❌ |
| 容器底→footer | 24px | 64px | +40px | ❌ |

### C. 元素定位
...（同表格格式）

（所有 7 类检查项均需列出，✅ 表示一致，❌ 表示有差异）
```

### Step 4: 修复后复验

每次修复后：
1. 刷新页面或用 JS 注入样式快速验证
2. 重新执行测量脚本，确认修复的属性值已达标
3. 同时检查修复是否引入新问题（如改 padding 导致高度变化）

## 常见遗漏场景

以下是历史高频遗漏项，每次对比时**强制检查**：

| 场景 | 具体检查点 |
|------|-----------|
| 区域过渡间距 | scrollView/wrapper 的默认 padding，form 的 margin-top |
| 功能按钮定位 | 关闭按钮的 top + right，不能只检查一个方向 |
| Label 对齐 | 同行多个 form-item 的 label 宽度必须一致 |
| 圆角一致性 | 同类元素（select、tag-input）的圆角必须统一 |
| 组件库默认样式 | 组件库自带的 padding/margin 会叠加自定义样式 |
| 布局方向 | flex-direction 是否正确（row vs column） |
| 图标还原 | 图标的类型（字体/SVG）、尺寸、颜色 |
| 按钮尺寸 | min-width 和 height，不只是看 padding |

## 注意事项

- 设计稿中的数值可能有小数，实际实现取整即可，±1px 视为一致
- 某些组件库内部样式需要用更高优先级覆盖，注意 specificity
- 修改某个属性后，务必检查相邻元素是否受影响（级联效应）
- 如果设计稿中有多个状态（hover、active、展开/收起），每个状态都要对比
