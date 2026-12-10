# 分页 — hunter-bpc

组件：Ant Design Vue `a-pagination`。工程内分页样式分散在各页面，**建议按本文档基线统一**，新页面不要再自造。

## 1. 通用

- 位置：列表卡片底部，居中或右对齐（同一系统内保持一致，推荐居中）。
- 每页条数档位：`[10, 20, 50, 100]`，默认 10。
- 布局：`total, sizes, prev, pager, next, jumper`（右侧可带跳页输入框）。
- 分页区上下留白：`margin: 20px 0 24px`。

## 2. 尺寸与配色（推荐基线）

| 元素 | 尺寸 | 圆角 | 边框 | 底色 | 文字 |
| --- | --- | --- | --- | --- | --- |
| 页码 / 上下一页 | 32×32 | 6px | 1px `#EDEFF7` | `#FFF` | `#4E5366` |
| 页码 hover | 同上 | 6px | 1px `#426EFF` | `#FFF` | `#426EFF` |
| 当前页 | 同上 | 6px | 无 | `#426EFF` | `#FFF`，字重 500 |
| 禁用（上/下一页） | 同上 | 6px | 1px `#E4E7F3` | `#F6F7FB` | `#A6ACBF` |
| 总量文字 | — | — | — | — | 13px `#9399AD` |
| 每页条数下拉 | 高 32px | 6px | 1px `#D5D9E5` | `#FFF` | 13px `#222` |
| 跳页输入框 | 高 28–32px | 6px | 1px `#D5D9E5` | `#FFF` | 13px `#222` |

> 现状说明：工程内已存在两套写法 —— `pages/myOrder.xcbg` 使用 28px 小号变体（圆角 3px、hover `#587CF7`），其余页面多为 AntD 默认。**新代码请使用上表基线**，不要引入 `#587CF7`。

## 3. 小号变体（卡片内、弹窗内）

| 项 | 值 |
| --- | --- |
| 尺寸 | 28×28 |
| 圆角 | 6px |
| 字号 | 12px |
| 页码间距 | 4px |
| 每页条数下拉 | 高 28px，圆角 6px |

## 4. 间距

- 页码之间 8px（小号 4px）；上一页/下一页与页码组之间 8px。
- 每页条数下拉与页码组之间 16px；总量文字与下拉之间 16px。
- 跳页文案与输入框之间 8px。

## 5. 空数据

- 数据总量为 0 时隐藏整个分页区，仅展示表格空态（`EmptyData`，高 160px）。
- 总量 ≤ 每页条数时保留分页区，便于切换每页条数。

## 6. 代码片段

```less
.pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  margin: 20px 0 24px;

  .ant-pagination-item,
  .ant-pagination-prev,
  .ant-pagination-next {
    border: 1px solid #edeff7;
    border-radius: 6px;
    min-width: 32px;
    height: 32px;
    line-height: 30px;
    background: #fff;

    a { color: #4e5366; }
  }

  .ant-pagination-item:hover {
    border-color: #426eff;
    a { color: #426eff; }
  }

  .ant-pagination-item-active {
    border-color: #426eff;
    background: #426eff;

    a, &:hover a { color: #fff; }
  }

  .ant-pagination-disabled {
    border-color: #e4e7f3;
    background: #f6f7fb;
    a { color: #a6acbf; }
  }

  .ant-pagination-total-text { color: #9399ad; font-size: 13px; }
  .ant-pagination-options-quick-jumper input { border-radius: 6px; }
}
```
