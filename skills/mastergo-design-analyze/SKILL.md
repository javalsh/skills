---
name: mastergo-design-analyze
description: 分析MasterGo设计稿，适用于只有pageId，没有layerId的MasterGo URL
---

# MasterGo 设计稿分析

从只有pageId，没有layerId的 MasterGo 设计稿 URL 中自动提取图层树、空间语义关系和标注说明，输出结构化分析报告。

## 前提条件

- **MCP: chrome-devtools** — 用于打开 MasterGo 页面并执行 JS 脚本
- **MCP: mastergo-magic-mcp** — （可选）后续用提取到的 layerId 获取 DSL

## 何时使用

- 用户提供 MasterGo 设计稿 URL 中，只有pageId，没有layerId
- 需要获取设计稿中所有 layer 的 ID 列表
- 需要理解设计稿中不同 Frame 代表的 UI 状态
- 准备调用 MasterGo MCP 的 `getDsl` / `getMeta` 前，需要确定 layerId

## 指令

### Step 1: 解析 URL

从 MasterGo URL 中提取参数：

```
https://mastergo.com/file/{fileId}?page_id={pageId}&devMode=true&layer_id={layerId}
```

- `fileId`: 文件 ID（必需）
- `pageId`: 页面 ID（可选，如未提供则分析所有页面）
- `layerId`: 图层 ID（可选）

URL 中 `pageId` 和 `layerId` 的冒号会被 URL 编码为 `%3A`，需还原为 `:`。

### Step 2: 在浏览器中打开设计稿

使用 chrome-devtools MCP 打开页面：

```
工具: new_page
参数: { "url": "https://mastergo.com/file/{fileId}?page_id={pageId}&devMode=true" }
```

如果页面需要登录，截图提示用户登录后重试。

### Step 3: 等待页面加载

页面加载需要几秒，等待 `mg` 全局对象可用：

```
工具: evaluate_script
参数: { "function": "() => typeof mg !== 'undefined' && mg.document ? 'ready' : 'loading'" }
```

如果返回 `loading`，等待 2-3 秒后重试，最多 5 次。

### Step 4: 提取图层数据

读取并执行提取脚本。用 Read 打开 `scripts/extract-layers.js`（路径相对于 skill 根目录）。

读取脚本内容，将其中的 `__PAGE_ID__` 替换为实际的 pageId，然后通过 `evaluate_script` 执行：

```
工具: evaluate_script
参数: { "function": "<脚本内容，替换 __PAGE_ID__ 后>" }
```

如果未指定 pageId，先执行以下脚本获取页面列表，让用户选择：

```javascript
() => mg.document.children.map(p => ({ id: p.id, name: p.name }))
```

### Step 5: 输出分析报告

根据提取结果，按以下模板输出报告：

---

#### 报告模板

```markdown
## 设计稿分析：{pageName}

**文件**: {fileId} | **页面**: {pageId} ({pageName})

### Section: {sectionTitle}

> {section 的语义说明，如"对比基准/修改后的UI/特定客户版本"}

| # | 图层 | Layer ID | 描述 | URL |
|---|------|----------|------|-----|
| 1 | {name} | {id} | {语义描述} | [链接]({url}) |

**修改说明**（如有标注）：
| 标注 | 内容 |
|------|------|
| ① | {修改点} |
```

#### 语义描述生成规则

"描述"列需要综合以下信息生成：

1. **Section 标题** → 整体上下文（如"新版"="修改后的 UI"）
2. **下方描述文本** → 该 Frame 的具体修改说明
3. **Frame 内部文本差异** → 推断 UI 状态（如"下拉框展开/关闭"）
4. **标注气泡** → 标记了哪些修改点

#### URL 生成规则

```
https://mastergo.com/file/{fileId}?page_id={pageId}&devMode=true&layer_id={layerId}
```

其中 layerId 中的 `:` 需 URL 编码为 `%3A`。

### Step 6:（可选）获取特定图层的 DSL

用户可能需要某个图层的详细 DSL。使用 MasterGo MCP：

```
工具: mcp__getDsl
参数: { "fileId": "{fileId}", "layerId": "{layerId}" }
```

## 注意事项

- 背景层（通常名为"UI底版"或类似名称）包含 section 标题和布局框架，不应作为独立 UI 状态输出，但需要提取其中的文本用于空间分析
- 小尺寸 INSTANCE 元素（宽高 < 30px）通常是标注气泡，需提取其中的数字
- TEXT 类型的顶层节点通常是修改说明或标注文字，不是 UI 状态
- 主要关注 FRAME 类型的顶层节点，它们代表不同的 UI 状态/画面
