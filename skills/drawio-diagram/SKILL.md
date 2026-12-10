---
name: drawio-diagram
description: 为业务流程、状态机、系统架构、时序交互、数据链路等生成标准 Draw.io (.drawio) 格式的可视化图表；支持从零生成与风格迁移两种模式。从零生成：业务流程图、状态机图、系统架构图、UML 时序图等；风格迁移：参考图 + 内容描述/项目 → 按参考图风格生成新图。确保 XML 格式正确，可直接在 Draw.io 中打开编辑。
---

# Draw.io 图表

生成**标准 Draw.io 格式图表**（.drawio 文件），支持两种模式：**从零生成**（业务流程图、状态机、系统架构等）与**风格迁移**（参考图 + 内容 → 按参考图风格生成新图）。

## Step 0：任务识别与路由

| 条件 | 执行 |
|------|------|
| 用户提供**参考图**，且希望「按这张图的风格」画新图 | `references/style-migration.md` |
| 需要 UML 时序图 / 交互图 / 消息流图 | `references/uml-diagram.md` |
| 需要系统架构图 / 模块分层图 / 调用链图 / 消息链路图 | `references/tech-diagram.md` |
| 其他情况（业务流程图、状态机图等从零生成） | `references/generation.md` |

下方「项目约定」和「通用规范」对**所有类型**都适用，是这些规则的唯一来源；各 reference 只描述该图表类型的**特有**规则，不再重复通用内容。

## 项目约定（必须遵守）

> 以下约定来自当前项目规范，生成图表时必须遵守。

### 1. 文件注释

- 新建 .drawio 文件时，`<mxfile>` 内加作者注释：`<!-- @author wang.jingyao -->`
- 文件内部用**中文注释**标注区块，如 `<!-- ===== 主流程：自动投递阶段 ===== -->`、`<!-- 异常/旁路连线 -->`
- 区块注释放在被标注元素上方，使用 `===== 区块名 =====` 形式便于定位和折叠

### 2. 标签与术语

- 节点、连线、说明均使用**中文**；技术标识符（枚举名、类名、表名）保留原文，如 `AutoDeliveryPlanResultEnum`、`auto_delivery_setting_info`
- 标注状态采用「中文名(编码)」格式，如「正常(1)」「冻结(2)」
- 业务术语与项目保持一致：自动投递、投递记录、求职意向、偏好卡片、简历、职位等
- 专有名词：jobhunt / 求职侠指 java-a-jobhunt-hero（C端BFF）与 java-a-jobhunt-base（业务能力中心）项目

### 3. 内容可追溯

- 图上关键状态、操作、分支应能追溯至代码（枚举值、方法名、MQ 消费者），必要时在说明框中标注类名/方法名

## 通用规范（所有类型共用）

### 1. XML 格式严格性

- ✅ 所有标签必须正确闭合：`<mxCell>` 对应 `</mxCell>`，绝不能写成 `</mCell>`
- ✅ 使用 `vertex="1"` 标记节点，`edge="1"` 标记连线
- ✅ 每个元素必须有唯一 `id`，从 0 开始递增；连线的 `source`/`target` 必须指向存在的节点
- ✅ 除根元素 0、1 外，所有元素都有 `parent="1"`
- ✅ 特殊字符必须转义：`&` → `&amp;`，`<` → `&lt;`，`>` → `&gt;`
- ✅ 换行使用 `&lt;br&gt;`（配合 `html=1`）

### 2. 标准文件结构

```xml
<mxfile host="app.diagrams.net">
  <!-- @author wang.jingyao -->
  <diagram name="图表名称" id="图表id">
    <mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="宽度" pageHeight="高度" background="#F5F5DC">
      <root>
        <mxCell id="0"/>
        <mxCell id="1" parent="0"/>

        <!-- 所有图形元素从 id="2" 开始 -->
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
```

### 3. 常用样式与配色

**元素样式：**

- **流程/业务节点**：`rounded=1;whiteSpace=wrap;html=1;fillColor=#颜色;strokeColor=#333333;strokeWidth=1;fontSize=12`
- **判断节点（菱形）**：`rhombus;whiteSpace=wrap;html=1;fillColor=#FFEB99;strokeColor=#333333;strokeWidth=1;fontSize=12`
- **主连线**：`edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;strokeColor=#000000;strokeWidth=2;endArrow=classic`
- **异常/退回/终止连线**：主连线基础上加 `dashed=1;strokeColor=#CC4125`
- **分组容器**：`rounded=1;arcSize=10;dashed=1;fillColor=#FFF9E6;strokeColor=#999999`
- **说明/图例框**：`fillColor=#FFF9E6;strokeColor=#999999`，配 `align=left;spacingLeft=8`

**分类配色（fillColor，业务图与技术图通用）：**

| 类别 | 颜色 |
|------|------|
| 页面背景 | `#F5F5DC` |
| 开始/结束节点 | `#B6D7A8` |
| 业务处理节点 | `#B3D9E6` |
| 状态/判断节点 | `#FFEB99` |
| 关键动作/确认节点 | `#F4CCCC` |
| 外部系统/三方交互 | `#E6E6FA` |
| 阶段分组/结项节点 | `#FFD966` |
| 说明/图例框 | `#FFF9E6` |

> UML 时序图使用另一套参与者配色与白色背景，见 `references/uml-diagram.md`。

### 4. 输出要求

1. 图表说明（2-3 行，含主要分支说明）
2. 使用指南：Draw.io 打开（app.diagrams.net / VSCode Draw.io 插件）、导出 PNG/SVG/PDF、图题建议

### 5. 常见问题排查

- "Not a diagram file"：检查 `<mxfile>`、`<diagram>`、`<mxGraphModel>` 的嵌套关系与 `host`
- "Opening and ending tag mismatch"：确保 `</mxCell>` 正确闭合
- 节点/连线不显示：检查 `vertex`/`edge`、`parent`、`source`/`target`
- 中文乱码：UTF-8 编码，特殊字符转义
- 图看起来不专业：优先检查字号是否过小、模块是否拥挤、颜色是否过多、连线是否穿过主体

## 参考资源

- Draw.io：https://app.diagrams.net/
- 官方文档：https://www.drawio.com/doc/
