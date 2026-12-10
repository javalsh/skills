# 表格与列表 — r-web

> **来源说明**：新版体系（`pages/talent.search/styles/`、`pages/recommend.resume.new/`）**未定义表格样式**，本文件由存量通用实现提炼（`common/components/hunterOrder/Cumulativeincome.vue`、`Recommended.vue`、`JobDetailPage.vue` 等）并对齐新版 token 得来，数值均为代码实现值。

## 1. 表头

| 项 | 值 |
| --- | --- |
| 高度 | 40px（`padding-top/bottom: 0` + `line-height: 40px`） |
| 底色 | `#F2F3F7` |
| 字号 | 12px |
| 字重 | 400（AntD 默认 600 需覆写） |
| 文字色 | `#4E5366` |
| 左右内边距 | 16px |
| 竖分隔线 | 无（`.ant-table-cell::before { width: 0 !important }`） |
| 圆角 | 首列 `12px 0 0`；右侧固定列 `0 12px 0 0` |
| 排序图标 | 12px，与文字间距 4px，激活色 `#FF3C4E` |

## 2. 表体

| 项 | 值 |
| --- | --- |
| 行高 | 由内容决定（单元格 `padding: 8px 16px`） |
| 字号 | 14px |
| 文字色 | `#222222` |
| 行底色 | 白底 `#FFFFFF` |
| 行 hover | `#F5F7FA` |
| 行选中 | `rgba(255,60,78,.12)` |
| 单元格边框 | 无（`border: none`），仅行间 1px `#E4E7F2` 或纯白分隔 |
| 右侧固定列 | `padding: 8px 16px 8px 6px`（末列左侧收窄） |
| 斑马纹 | 存量做法为奇数行 `#F7F8FA` / 偶数行 `#FCFDFD`；**新版页面建议改为纯白 + hover**，与 `.resume-pagination` 的轻量观感一致 |

## 3. 外框与容器

```scss
.ant-table-container { border: none; }

.ant-table-content {
  overflow: hidden;
  border: 1px solid #e4e7f2;
  border-radius: 10px;
}
```

存量值：外框 `1px #EDEFF7` + 圆角 `10px`。使用新版 token 时把描边统一为 `#E4E7F2`（`$search-control-border` 之外的区块分割色）。

表格所在面板：白底、圆角 16px、内边距 `24px 32px`、阴影 `0 0 20px 0 rgba(173,182,216,.3)`。

## 4. 列与内容

- 操作列固定右侧（`fixed: 'right'`），宽度 120–160px；列内操作按钮为文字按钮 13px `#FF3C4E`，多个操作用 1px `#E4E7F2` 竖线分隔，左右各 8px。
- 文本列超长省略：`overflow: hidden; text-overflow: ellipsis; white-space: nowrap`（如 200px 宽文本列）。
- 状态标签：高 24px、圆角 4px、底 `#F2F3F7`、字 13px `#4E5366`；`#FF3C4E` 类状态底 `#FFEBED` 字 `#FF3C4E`。
- 空态：居中，图标 64px `#D5D9E5` + 文案 14px `#9399AD`，上下留白各 40px。
- 加载态：表头保持，表体覆盖 `rgba(255,255,255,.6)` 遮罩 + 旋转图标 `#FF3C4E`。

## 5. 分页衔接

表格下方统一接 `.resume-pagination`（见 `design/pagination.md`）：居中、上边距 28px、下边距 39px、字号 13px。

## 6. 代码片段

```scss
@import './variables.scss';

.ant-table {
  font-size: 14px;
  color: $search-text;

  .ant-table-thead .ant-table-cell {
    padding-top: 0;
    padding-bottom: 0;
    height: 40px;
    line-height: 40px;
    border-bottom: none;
    font-size: 12px;
    font-weight: 400;
    color: $search-text-secondary;
    background: #f2f3f7;

    &::before { width: 0 !important; }
    &:first-child { border-radius: 12px 0 0; }
  }

  .ant-table-cell-fix-right-first { border-radius: 0 12px 0 0; }

  .ant-table-tbody {
    .ant-table-cell { padding: 8px 16px; border-bottom: 1px solid #e4e7f2; }
    tr:hover > td { background: #f5f7fa !important; }
    tr.ant-table-row-selected > td { background: rgba(255, 60, 78, 0.12) !important; }
  }
}
```
