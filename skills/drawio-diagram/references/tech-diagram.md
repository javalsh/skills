# 系统架构图与技术链路图

在无参考图的情况下，生成专业、可编辑、可用于技术文档与方案评审的架构图/调用链/消息链路图。优先保证信息层次清楚、视觉统一、评审人能快速读懂核心结构。

> XML 格式、标准文件结构、样式与配色、`@author` 与中文区块注释、常见问题排查等**通用规则见 `SKILL.md`**，本文只描述架构图与技术链路图的特有做法。

## Step 1：明确图的核心信息

1. **确定图表类型**：
   - 系统架构图：突出模块层级、数据/控制流、外部依赖与边界
   - 分层结构图：突出各层职责与层间调用方向
   - 链路图：突出调用顺序、消息流转、回写与补偿分支
2. **提取必要内容**：
   - 有代码时：优先分析包结构（service/business/repository/third）、核心类与依赖关系、MQ Producer/Consumer、RPC 接口定义
   - 无代码时：从用户描述中提取节点、层次、连接、输入输出
   - 不确定的结构不要凭空补全；影响图意的假设需要在输出说明中标注

## Step 2：先设计布局，再写 XML

1. **布局方向**：
   - 自上而下：适合流程、状态流转、决策分支
   - 自左向右：适合调用链、多系统交互、数据流
   - 分层堆叠：适合系统架构、模块分层
2. **专业版式**：
   - 画布建议 `1400-1800` 宽，复杂图可使用 `page="0"` 的自由画布
   - 主模块宽 `300-420px`、高 `60-90px`；主标题 `16px`、模块文字 `12px`、说明文字 `11px`（不要小于 11px）
   - 模块间距至少 `30px`；分组容器内边距至少 `40px`
   - 同一列内所有模块必须使用**相同的 x 坐标和相同的宽度**，不能宽窄混用
   - 回退、异步、补偿连接走外侧，避免穿过主节点

## Step 3：分层架构示例

优先生成未压缩、可读的 XML，便于后续人工编辑和版本对比。分类配色见 `SKILL.md`（接口层用开始/结束色、业务层用业务处理色、数据层用状态/判断色、外部依赖用三方色）。

```xml
<mxfile host="app.diagrams.net">
  <!-- @author wang.jingyao -->
  <diagram name="架构图名称" id="diagram-id">
    <mxGraphModel dx="1600" dy="1000" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1600" pageHeight="1000" background="#F5F5DC">
      <root>
        <mxCell id="0"/>
        <mxCell id="1" parent="0"/>

        <!-- ===== 接入层 ===== -->
        <mxCell id="2" value="接口层：xxxService（Thrift RPC）" style="rounded=1;whiteSpace=wrap;html=1;fillColor=#B6D7A8;strokeColor=#333333;strokeWidth=1;fontSize=12" vertex="1" parent="1">
          <mxGeometry x="100" y="100" width="360" height="64" as="geometry"/>
        </mxCell>
        <!-- ===== 业务层 ===== -->
        <mxCell id="3" value="业务层：XxxBusiness" style="rounded=1;whiteSpace=wrap;html=1;fillColor=#B3D9E6;strokeColor=#333333;strokeWidth=1;fontSize=12" vertex="1" parent="1">
          <mxGeometry x="100" y="220" width="360" height="64" as="geometry"/>
        </mxCell>
        <!-- ===== 数据层 ===== -->
        <mxCell id="4" value="数据层：XxxDAO / Mapper" style="rounded=1;whiteSpace=wrap;html=1;fillColor=#FFEB99;strokeColor=#333333;strokeWidth=1;fontSize=12" vertex="1" parent="1">
          <mxGeometry x="100" y="340" width="360" height="64" as="geometry"/>
        </mxCell>
        <!-- 主连线：层间调用 -->
        <mxCell id="5" value="调用" style="edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;strokeColor=#000000;strokeWidth=2;endArrow=classic;fontSize=11" edge="1" parent="1" source="2" target="3">
          <mxGeometry relative="1" as="geometry"/>
        </mxCell>
        <mxCell id="6" value="" style="edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;strokeColor=#000000;strokeWidth=2;endArrow=classic" edge="1" parent="1" source="3" target="4">
          <mxGeometry relative="1" as="geometry"/>
        </mxCell>
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
```

## Step 4：辅助表达

1. **重复/批量结构**：使用 `x N` 或分组标题表示，不要机械复制导致图拥挤
2. **回退/补偿**：用外侧虚线箭头表达，并在连线上标注触发条件
3. **跨模块信息流**：使用清晰的横向正交箭头，避免穿过节点
4. **标注**：只标关键信息（状态码、表名、方法名），避免堆砌细节
5. **标题与图例**：标题放顶部（业务文档惯例）；图例/说明框放空白区（如右侧或底部）

## 常见图表模板

### 微服务分层架构图
结构：接入层（Controller/Thrift Service）→ 服务层（ServiceImpl）→ 业务层（Business）→ 数据层（DAO/Mapper/DB）；外部依赖（MQ、三方服务、外部平台）放侧边并用独立颜色区分。布局自上而下或自左向右。

### 接口调用链图
结构：调用方 → 网关/接入 → 目标服务（接口层 → 业务层 → 三方层）→ 外部系统；同步调用用实线，异步/回调用虚线。连线上标注关键方法名。

### 消息/事件链路图
结构：生产方（操作入口 / MQ Producer）→ Topic → 消费方（Consumer 类名）→ 处理逻辑（业务层）→ 落库/回写/通知。标注消息体 BO 名称与消费类名。

## 生成后自检（架构/链路特有）

- [ ] 同类模块同色、同尺寸、同字号，连线样式一致
- [ ] 每个模块都能追溯到用户描述或代码实现
- [ ] 节点不重叠，连线不穿过关键文字，外侧跳连留足空间
- [ ] 分组容器底/顶留 ≥ 30px 内边距，最靠边节点完全在容器内不越界
- [ ] 字号足够大、留白充足，装饰性元素不压过主体结构

## 输出模板

输出时说明：图表说明、核心组件、布局与配色、文件位置、Draw.io 打开方式、图题建议。
