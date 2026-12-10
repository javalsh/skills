# 分页 — rpo-web

组件：Element Plus `el-pagination`。数值取自 `pages/talent.search/components/TalentSearch.vue`。

## 1. 通用

- 统一使用 `background` 模式，放在列表卡片底部，水平居中。
- 每页条数档位：`[10, 50, 100, 200]`（简历列表）或 `[20, 30, 50]`（高级简历），默认 10。
- 布局顺序：`total, sizes, prev, pager, next`（左起总量 → 每页条数 → 上一页 → 页码 → 下一页）。
- 分页区内边距：`margin: 20px 0 24px`。

## 2. 尺寸与配色

| 元素 | 尺寸 | 圆角 | 边框 | 底色 | 文字 |
| --- | --- | --- | --- | --- | --- |
| 页码 / 上下一页 | 32×32 | 6px | 1px `#EDEFF7` | `#FFF` | `#4E5366` |
| 页码 hover | 同上 | 6px | 1px `#426EFF` | `#FFF` | `#426EFF` |
| 当前页 | 同上 | 6px | 1px `#426EFF` | `#426EFF` | `#FFF`（字重 500） |
| 禁用（上/下一页） | 同上 | 6px | 1px `#E4E7F2` | `#F8F9FC` | `#C5CAD9` |
| 总量文字 | — | — | — | — | 13px `#4E5366` |
| 每页条数下拉 | 高 32px | 6px | 1px `#D5D9E5` | `#FFF` | 13px `#222` |
| 跳页输入框 | 56×32 | 6px | 1px `#D5D9E5` | `#FFF` | 13px `#222` |

页码范围折叠（`el-pagination__more`）使用 3 点图标，色 `#9399AD`，hover `#426EFF`。

## 3. 间距

- 页码之间 8px；上一页/下一页与页码组之间 8px。
- 每页条数下拉与页码组之间 16px；总量文字与下拉之间 16px。
- 跳页文案与输入框之间 8px。

## 4. 小号变体（卡片/弹窗内）

| 项 | 值 |
| --- | --- |
| 尺寸 | 28×28 |
| 圆角 | 6px |
| 字号 | 12px |
| 页码间距 | 4px |

## 5. 空数据

- 数据总量为 0 时**隐藏整个分页区**，只展示表格空态，避免出现「共 0 条」的孤立分页条。
- 数据量小于一页（总量 ≤ 每页条数）时保留分页区，便于用户切换每页条数。

## 6. 代码片段

```css
/* 页码与上下一页统一为白底描边方块 */
.el-pagination .el-pager .number,
.el-pagination .btn-prev,
.el-pagination .btn-next {
  border: 1px solid #edeff7;
  border-radius: 6px;
  min-width: 32px;
  height: 32px;
  background: #fff;
  box-sizing: border-box;
}
.el-pagination .el-pager .number.is-active {
  border-color: #426eff;
  background: #426eff;
  color: #fff;
}
.el-pagination .el-pager .number:hover {
  border-color: #426eff;
  color: #426eff;
}
.el-pagination__sizes .el-select__wrapper,
.el-pagination__editor .el-input__wrapper {
  border-radius: 6px;
}
.el-pagination__total {
  color: #4e5366;
}
```
