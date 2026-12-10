# 设计基础 — hunter-bpc

来源：MasterGo file `166256048661734` / page `329:70149`（首页 `491:029730`、下单必读弹窗 `491:031158`、订单 List `491:025641`），与 `node-highpin-hunter-bpc` 代码核对。

## 1. 色板

### 主色

| Token | 值 | 用途 |
| --- | --- | --- |
| 主色 | `#426EFF` | 主按钮、选中态、链接、强调文字（**业务统一用色**） |
| 主色浅底 | `#EDF1FF` | 次级按钮底、选中标签底、选中卡片底 |
| 主色半透明描边 | `rgb(66 110 255 / 50%)` | 下拉框聚焦边框 |
| 主色浅阴影 | `rgb(147 183 255 / 10%)` | 聚焦外阴影 |
| 历史遗留主色 | `#587CF7` | 仅出现在未覆写的 AntD 默认态（如分页 hover），**新代码不要使用** |

### 中性色

| Token | 值 | 用途 |
| --- | --- | --- |
| 标题黑 | `#222222` | 标题、正文强调 |
| 正文灰 | `#4E5366` | 正文、表头文字、次级按钮字色 |
| 辅助灰 | `#9399AD` | 辅助文字、说明文案 |
| 浅灰 | `#A6ACBF` | 禁用文字、浅占位 |
| 描边 | `#D5D9E5` | 输入框常态边框 |
| 浅描边 | `#E4E7F3` | 卡片 / 表格描边 |
| 分割线 | `#EDEFF7` | 行分隔、区块分隔 |
| 页面底 | `#F2F3F7` | 页面背景（部分页面 `#F1F2F6`） |
| 表头底 | `#F2F3F7` / `#F6F7FB` / `#E5F1FF` | 按页面取值，同一页内保持一致 |
| 页脚底 | `#F5F6FA` | 底部页脚 |
| 页脚文字 | `#7A7F99` | 版权与备案信息 |

### 语义色

| 语义 | 值 | 用途 |
| --- | --- | --- |
| 警告 / 提示 | `#FA6419` | 结算提醒、表单错误提示文字 |
| 危险 | `#FA5555` | 删除、失败 |
| 成功 | `#00BF9F` | 完成、支付成功 |
| 深色提示条 | `rgba(0,0,0,.75)` | tooltip 背景（AntD 默认；页面级 `black-tooltip` 变体在其上改圆角 8px、内边距 `7px 16px`） |

## 2. 字体

| 项 | 值 |
| --- | --- |
| 字体栈 | `PingFang SC, Hiragino Sans GB, Microsoft YaHei, Arial, sans-serif` |
| 字号阶梯 | 45px（营销大数字）/ 28px（页面主标题）/ 22px（区块大标题）/ 18px（卡片主标题）/ 16px（区块标题、弹窗标题）/ 14px（正文、表单、按钮）/ 13px（表格、次级正文）/ 12px（辅助、标签）/ 11px（角标） |
| 行高 | 大标题 1.2；正文 1.57（22px）；辅助 1.5 |
| 字重 | 大标题 600；区块标题 500；正文 400；关键数字 600 |

## 3. 间距

- 基础栅格 4px，常用档位：`4 / 8 / 12 / 16 / 20 / 24 / 30 / 32 / 40`。
- 弹窗内容区 `20px 30px`（配合 `.line-height-36` 类使用）。
- 卡片内边距 20px；卡片之间 16px；表单行间距 16–24px。
- 页面内容区左右留白 24–32px，底部吸底栏预留 `padding-bottom: 72px`。

## 4. 圆角

| 场景 | 值 |
| --- | --- |
| 全局按钮（`.ant-btn`） | 4px |
| 业务按钮（resume.dispatch 覆写） | 8px |
| 输入框 / 下拉框 / 文本域 | 8px |
| 复选框内框 | 4px |
| 标签 | 4px |
| 卡片（JobFilterCard / MatchFilter） | 12px |
| 空态容器 | 4px（仅上圆角） |
| 弹窗（`.ant-modal-content`） | 16px |
| 小弹窗（如删除确认） | 8px |

## 5. 阴影

| 场景 | 值 |
| --- | --- |
| 卡片 | `0 4px 8px 0 #E8ECF1` |
| 弹窗 | `0 4px 20px 0 rgb(0 0 0 / 15%)` |
| 吸底操作栏 | `0 -2px 16px 0 rgb(197 202 217 / 40%)` |
| 下拉聚焦 | `0 2px 4px 0 rgb(147 183 255 / 10%)` |

## 6. 全局 Less 覆写（`common/styles/basic.less`）

```less
// 按钮圆角与主色
.ant-btn { border-radius: 4px; }
.ant-btn-primary {
  border-radius: 4px;
  background-color: #426eff;
}
.ant-btn-link { padding: 0; }

// 表格：去掉表头竖分隔线
.ant-table-thead > tr > th:not(:last-child, .ant-table-selection-column, .ant-table-row-expand-icon-cell, [colspan])::before {
  width: 0;
}

// 横向菜单：选中指示条宽 25% - 10px，水平居中
.ant-menu-horizontal > .ant-menu-item::after,
.ant-menu-horizontal > .ant-menu-submenu::after {
  left: 50%;
  transform: translate(-50%);
  width: calc(25% - 10px);
}

// 单选按钮组统一 36px
.ant-radio-button-wrapper {
  padding: 0;
  height: 36px;
  text-align: center;
  line-height: 36px;
}

// 弹窗内容区约束
.ant-modal-body { overflow-y: auto; max-height: 600px; }
.line-height-36 .ant-modal-body { padding: 20px 30px; }
```

## 7. 布局骨架

| 区域 | 尺寸 | 说明 |
| --- | --- | --- |
| 顶部导航 | 高 56px，白底 | 左 Logo（126px 宽）+ 横线菜单 + 右侧用户区 |
| 页面内容区 | `padding: 16px 24px` | 底色 `#F2F3F7` |
| 主体卡片 | 圆角 12px，内边距 20px | 白底，阴影 `0 4px 8px 0 #E8ECF1` |
| 吸底操作栏 | 高 56–64px | 白底，阴影 `0 -2px 16px 0 rgb(197 202 217 / 40%)` |
| 页脚 | `line-height: 60px`，`padding: 24px 50px` | 文字 14px `#7A7F99`，底 `#F5F6FA` |

## 8. 层级（z-index）

| 层 | 值 |
| --- | --- |
| 常规内容 | 0–10 |
| 吸顶 / 吸底栏 | 100 |
| 下拉、气泡 | 1000 |
| 弹窗遮罩 | 1000 |
| 全局消息 | 1010 |
