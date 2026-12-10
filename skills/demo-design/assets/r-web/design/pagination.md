# 分页 — r-web

组件：Ant Design Vue `a-pagination`，根节点加 **`.resume-pagination`** 类。
来源：`pages/talent.search/styles/pagination.scss`（新版体系，覆盖 `common/styles/basic.less` 中的存量规则）。

## 1. 容器

| 项 | 值 |
| --- | --- |
| 布局 | `display: flex; flex-wrap: wrap; justify-content: center; align-items: center`（**居中**；存量全局规则为右对齐，必须覆写） |
| 间距 | `gap: 4px` |
| 上边距 | 28px |
| 下边距 | 39px |
| 字号 | 13px（`$search-font-size`） |
| 结构顺序 | 每页条数（`order: -1`）→ 页码 → 快速跳转（`order: 100`） |
| 实现要点 | `.ant-pagination-options { display: contents }`，让子项直接参与 flex 排序 |

## 2. 页码与箭头的统一规格

| 项 | 值 |
| --- | --- |
| 尺寸 | 最小宽 28px、高 28px、行高 28px |
| 圆角 | 8px |
| 边框 | **无**（`border: none`） |
| 底色 | 透明 |
| 文字色 | `#9399AD` |
| hover 文字色 | `#FF3C4E` |
| 过渡 | `color .2s` |
| 当前页 | 底 `#FF3C4E`，文字 `#FFFFFF`（hover 仍为白字） |
| 禁用（上/下一页） | 文字 `rgba(147,153,173,.35)`，底透明 |
| 上/下一页 | 与前一项间距 4px（`.ant-pagination-prev { margin-right: 4px }`） |
| 省略号（`jump-prev` / `jump-next`） | 与页码同尺寸，hover 文字 `#FF3C4E` |

**禁止**沿用 `common/styles/basic.less` 的存量分页样式（底 `#F4F5F8`、文字 `#7A8193`、当前页 `#DD001B`、右对齐、`margin: 0 4px`）。

## 3. 每页条数

| 项 | 值 |
| --- | --- |
| 宽 / 高 | 100px × 28px |
| 圆角 | 8px |
| 边框 | 1px `#D5D9E5`，底 `#FFFFFF` |
| 内边距 | `0 28px 0 12px` |
| 箭头 | 距右 10px，垂直居中，色 `#9399AD` |
| focus / hover 边框 | `#FF3C4E`，`box-shadow: none` |
| 当前值文字 | `#222`；占位文字 `#A6ACBF` / 400 |
| 与页码间距 | 右间距 8px |

其下拉面板：圆角 16px、内边距 8px、阴影 `0 4px 24px rgba(0,0,0,.08)`；选项最小高 40px、圆角 8px、内容居中、文字 14px `#4E5366`；选中/激活文字 `#FF3C4E`（选中 500 字重），**无底色**。

## 4. 快速跳转

| 项 | 值 |
| --- | --- |
| 文案色 | `#9399AD`，字号 13px，不换行 |
| 输入框 | 56px × 28px、圆角 8px、边框 1px `#D5D9E5`、内边距 `0 12px`、文字居中 13px `#222`、底 `#FFFFFF` |
| 输入框左右间距 | 8px |
| focus / hover | 边框 `#FF3C4E`，无外发光 |
| 与前一项间距 | 左间距 4px |

## 5. 代码片段

```scss
@import './variables.scss';

$search-pagination-border: $search-control-border;

.resume-pagination.ant-pagination {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  align-items: center;
  margin-top: 28px;
  margin-bottom: 39px;
  gap: 4px;
  font-size: 13px;

  .ant-pagination-options { display: contents; margin-left: 0; }

  .ant-pagination-options-size-changer {
    order: -1;
    margin-right: 8px;
    width: 100px;
  }

  .ant-pagination-options-quick-jumper {
    order: 100;
    margin-left: 4px;
    font-size: 13px;
    white-space: nowrap;
    color: #9399ad;

    input {
      margin: 0 8px;
      border: 1px solid $search-pagination-border;
      border-radius: 8px;
      padding: 0 12px;
      width: 56px;
      height: 28px;
      font-size: 13px;
      text-align: center;
      color: #222;
      background: #fff;

      &:hover,
      &:focus { border-color: $search-border; outline: none; box-shadow: none; }
    }
  }

  .ant-pagination-prev { margin-right: 4px; }

  .ant-pagination-item,
  .ant-pagination-prev,
  .ant-pagination-next,
  .ant-pagination-jump-prev,
  .ant-pagination-jump-next {
    border: none;
    border-radius: 8px;
    min-width: 28px;
    height: 28px;
    line-height: 28px;
    background: transparent;

    a { color: #9399ad; transition: color 0.2s; }
  }

  .ant-pagination-item-active {
    background: $search-border;

    a,
    &:hover a { color: #fff; }
  }

  .ant-pagination-item:not(.ant-pagination-item-active):hover a { color: $search-border; }
}
```

## 6. 与表格/列表的衔接

- 表格下方：`margin-top: 24px`（紧凑场景）或 28px（标准场景），`margin-bottom: 0`。
- 卡片流列表下方：保持 39px 下边距，形成页面呼吸感。
