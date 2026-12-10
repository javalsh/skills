# 表格与列表 — rpo-web

组件：Element Plus `el-table`。数值直接取自 `pages/talent.search/components/PremiumResumeTable.vue` 与 `TalentSearch.vue`。

## 1. 容器

```css
.el-table {
  --el-table-header-bg-color: #f8f9fc;
  border: 1px solid #e4e7f2;
  border-radius: 8px;
}
```

表头背景必须显式设置 `--el-table-header-bg-color: #f8f9fc`，否则固定列（fixed）区域会回落到组件库默认灰。

## 2. 表头与单元格

| 项 | 值 |
| --- | --- |
| 表头高度 | 44px |
| 表头文字 | 13px，字重 500，色 `#4E5366`，左对齐，`padding: 0 12px` |
| 表头分隔线 | 底部 1px `#EDEFF7`，无竖分隔线 |
| 单元格最小高度 | 48px（`td.el-table__cell { height: 48px }`） |
| 单元格文字 | 13–14px，色 `#222`，`padding: 12px` |
| 次级文字（如备注） | 12px，色 `#9399AD` |
| 行分隔线 | 底部 1px `#EDEFF7` |
| 行 hover | 底 `#F5F7FF` |
| 选中行 | 底 `#EDF1FF` |
| 奇数行斑马纹 | 不使用 |

## 3. 列宽与内容

- 首列（姓名/标题）最小宽度 160px，超出用 `text-overflow: ellipsis` 单行截断，hover 用 tooltip 显示全文。
- 操作列固定在右侧，宽度按按钮数量计算（每个文字按钮按 56px 预留），右对齐。
- 数字类列（薪资、年限）右对齐；状态类列用标签呈现。
- 空态：居中显示 160×120 插画 + 14px `#9399AD`「暂无数据」，垂直内边距 60px。

## 4. 行内标签

| 语义 | 样式 |
| --- | --- |
| 进行中 / 主状态 | 底 `#EDF1FF`，字 `#426EFF` |
| 成功 / 完成 | 底 `#E6F9F5`，字 `#00BF9F` |
| 警告 / 待处理 | 底 `#FFF0E7`，字 `#FA6419` |
| 失败 / 已关闭 | 底 `#FFEDED`，字 `#FA5555` |
| 默认 / 未知 | 底 `#F2F3F7`，字 `#4E5366` |

标签尺寸：高 22px，圆角 4px，内边距 `0 8px`，字号 12px。

## 5. 列表页骨架

```
页面（底 #F4F5F8）
└── 搜索 / 筛选卡片（白底，圆角 12px，内边距 20px）
└── 结果卡片（白底，圆角 12px，内边距 20px 上下 0 左右）
    ├── 卡片头部：左标题区（20px）+ 右侧操作区，高 56px
    ├── 表格区
    └── 分页区（见 design/pagination.md）
```

卡片间距 16px；卡片与页面边缘 24px。

## 6. 卡片式列表（TalentCard）

| 项 | 值 |
| --- | --- |
| 卡片尺寸 | 圆角 12px，最小高度 168px，内边距 20px |
| 描边 | 1px `#E4E7F2`，hover 变 `#426EFF` |
| 标题 | 16px 600 `#222`，hover `#426EFF` |
| 元信息行 | 13px `#4E5366`，行间距 8px |
| 标签区 | 12px，底 `#F2F3F7`，字 `#4E5366`，高 22px，圆角 4px |
| 底部操作区 | 顶部 1px `#EDEFF7` 分割线，按钮间距 16px |
| 栅格 | 每行 3 列（1200px 容器），列间距 16px，行间距 16px |

## 7. 代码片段

```css
.el-table {
  --el-table-header-bg-color: #f8f9fc;
  border: 1px solid #e4e7f2;
  border-radius: 8px;
}
th.el-table__cell {
  font-weight: 500;
  color: #4e5366;
  background: #f8f9fc;
}
td.el-table__cell {
  height: 48px; /* table-cell 的 height 即最小高度语义 */
}
.el-table__body tr:hover > td.el-table__cell {
  background: #f5f7ff;
}
```
