# 表格与列表 — hunter-bpc

组件：Ant Design Vue `a-table`。表头底色**按页面统一取值**，同一页面内不得混用；全局去掉表头竖分隔线。

## 1. 表头与单元格

| 项 | 值 |
| --- | --- |
| 表头高度 | 44–48px |
| 表头文字 | 13px，字重 400–600（按页面），色 `#4E5366`，左对齐 |
| 表头底色 | 从 `#F2F3F7` / `#F6F7FB` / `#E5F1FF` 中选一个，同页统一 |
| 表头竖分隔线 | **不使用**（`.ant-table-thead > tr > th::before { width: 0 }`） |
| 表头圆角 | 首列左上、末列右上 8px（表格有独立容器时） |
| 单元格内边距 | `11px 8px 10px 15px` |
| 单元格文字 | 13–14px，色 `#222`（次级信息 `#4E5366`） |
| 行分隔线 | 底部 1px `#EDEFF7`；表头底部 1px `#EDEFF7` |
| 行 hover | 底 `#F6F7FB` |
| 选中行 | 底 `#EDF1FF` |
| 斑马纹 | 不使用 |

无表头场景（纯信息表格）：`border-bottom: 0`，字重 400，色 `#4E5366`。

## 2. 列宽与内容

- 首列（候选人/订单号）最小宽度 180px；超出用 `text-overflow: ellipsis` 单行截断，hover 用 tooltip 显示全文。
- 操作列右对齐，每个文字按钮按 56px 预留宽度。
- 金额、数量类列右对齐；状态类列用标签呈现。
- 空态：高 160px，白底，仅上圆角 4px（`EmptyData` 组件），居中显示插画 + 14px `#9399AD`「暂无数据」。

## 3. 行内标签

| 语义 | 样式 |
| --- | --- |
| 主状态 / 进行中 | 底 `#EDF1FF`，字 `#426EFF` |
| 成功 / 已完成 | 底 `#E6F9F5`，字 `#00BF9F` |
| 警告 / 待支付 | 底 `#FFF0E7`，字 `#FA6419` |
| 失败 / 已关闭 | 底 `#FFEDED`，字 `#FA5555` |
| 默认 | 底 `#F2F3F7`，字 `#4E5366` |

标签尺寸：高 20–22px，圆角 4px，内边距 `0 6px`，字号 12px，字重 400。

## 4. 列表页骨架

```
页面（底 #F2F3F7）
├── 顶部导航（56px，白底）
├── 筛选/操作卡片（白底，圆角 12px，内边距 20px，阴影 0 4px 8px 0 #E8ECF1）
├── 结果卡片（白底，圆角 12px）
│   ├── 卡片头部：左标题（16px 500）+ 右侧操作区
│   ├── 表格区
│   └── 分页区（见 design/pagination.md）
└── 吸底操作栏（白底，阴影 0 -2px 16px 0 rgb(197 202 217 / 40%)）
```

卡片之间 16px；吸底栏出现时页面底部预留 `padding-bottom: 72px`。

## 5. 卡片式列表

| 项 | 值 |
| --- | --- |
| 卡片 | 圆角 12px，内边距 20px，白底，阴影 `0 4px 8px 0 #E8ECF1` |
| 标题 | 18px 600 `#222`（套餐类卡片主标题） |
| 副标题 / 描述 | 13px `#9399AD` |
| 价格数字 | 28px 600 `#426EFF` |
| 套餐卡尺寸 | 268×164，圆角 10px |
| 卡片间距 | 16px；栅格每行 3–4 列 |
| 选中态 | 描边 1px `#426EFF`，底 `#EDF1FF` |

## 6. 代码片段

```less
// 全局：去掉表头竖线
.ant-table-thead > tr > th:not(:last-child, .ant-table-selection-column, .ant-table-row-expand-icon-cell, [colspan])::before {
  width: 0;
}

// 页面级表头
.order-list {
  .ant-table-thead > tr > th {
    border-bottom: 0;
    font-weight: normal;
    color: #4e5366;
    background: #f6f7fb;
  }
  .ant-table-tbody > tr > td {
    border-bottom: 1px solid #edeff7;
    color: #222;
  }
  .ant-table-tbody > tr:hover > td {
    background: #f6f7fb;
  }
}
```
