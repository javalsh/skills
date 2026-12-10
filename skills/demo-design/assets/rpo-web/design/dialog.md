# 弹窗与反馈 — rpo-web

组件：Element Plus `el-dialog` / `el-drawer` / `el-message` / `el-tooltip`。

## 1. 弹窗尺寸

| 类型 | 宽度 | 圆角 | 场景 |
| --- | --- | --- | --- |
| 确认弹窗 | 480px | 10px | 删除、编辑收藏夹等短表单 |
| 常规表单弹窗 | 640px | 10px | 3–6 个字段 |
| 大弹窗 | 900px+ | 12px | 批量导入、简历预览 |
| 全高弹窗 | `calc(100vh - 40px)` | 12px | 搜索结果、NLP 检索等沉浸式场景 |
| 抽屉 | 480 / 640px | 左侧圆角 12px | 详情查看 |

垂直间距：常规弹窗距视口顶部 `15vh`；全高弹窗用 `calc(100vh - 20vh)` 或 `calc(100vh - 40px)`。

## 2. 结构

```css
.el-dialog {
  overflow: hidden;
  border-radius: 10px;
}
/* 标题栏：高 56px，浅灰底，左右 24px */
.el-dialog__header {
  display: flex;
  align-items: center;
  height: 56px;
  padding: 0 24px;
  background: #f8f9fc;
}
.el-dialog__header .el-dialog__title {
  font-size: 16px;
  font-weight: 500;
  color: #222;
}
/* 内容区：上下 30px、左右 20px，字号 14px */
.el-dialog__body {
  padding: 30px 20px;
  font-size: 14px;
  color: #4e5366;
}
/* 页脚：顶部 1px 分割线，右对齐，按钮间距 12px */
.el-dialog__footer {
  border-top: 1px solid #edeff7;
  padding: 16px 24px;
  text-align: right;
}
```

- 关闭按钮：右上角距边 16px，尺寸 16px，色 `#9399AD`，hover `#426EFF`。
- 弹窗内输入框：`border-radius: 8px; box-shadow: 0 0 0 1px #e4e7f2`（替代边框）。
- 内容超出时仅 body 区滚动，标题栏与页脚固定；滚动条宽 6px，圆角 3px，滑块 `#D5D9E5`。
- 沉浸式大弹窗可把 body 底色设为 `#F2F3F7`，header 保持透明。

## 3. 遮罩与层级

| 项 | 值 |
| --- | --- |
| 遮罩 | `rgb(0 0 0 / 45%)` |
| 层级 | 弹窗遮罩 2000；全局消息 3000（高于所有弹窗，如保存检索条件弹窗 1060、popover 1030） |
| 关闭方式 | 点击遮罩关闭仅用于纯信息弹窗；表单弹窗必须显式点「取消」 |

## 4. 消息反馈

| 类型 | 组件 | 规范 |
| --- | --- | --- |
| 轻提示 | `el-message` | 顶部居中，距顶 20px；圆角 `4px`，内边距 `11px 15px`；类型色文字/图标 + 同系浅底：成功 `#67C23A` / `#F0F9EB`、警告 `#E6A23C` / `#FDF6EC`、错误 `#F56C6C` / `#FEF0F0`、信息 `#909399` / `#F4F4F5`，1px 同系描边、无阴影；3s 自动关闭 |
| 二次确认 | `el-message-box` | 宽 420px，圆角 10px，标题 16px，正文 14px `#4E5366`，按钮右对齐 |
| 气泡提示 | `el-tooltip` | 深色底 `#303133`（1px 同色描边），文字 12px / 行高 20px `#FFF`，圆角 `4px`，内边距 `5px 11px`，箭头 10×10 |
| 气泡确认 | `el-popconfirm` | 最小宽 160px，圆角 8px，正文 13px，按钮右对齐 |
| 页面级提示 | 自定义 Alert | 圆角 8px，内边距 `10px 16px`，左侧 16px 图标；信息底 `#EDF1FF`，警告底 `#FFF0E7`，错误底 `#FFEDED` |

消息提示的层级必须高于弹窗，否则弹窗内触发的提示会被遮挡。

## 5. 代码片段

```css
/* 高于保存检索条件弹窗（1060）与 popover（1030） */
.el-message {
  z-index: 3000;
}
.el-dialog {
  --el-dialog-padding-primary: 0px;
  overflow: hidden;
  border-radius: 10px;
}
.el-dialog__body .el-input__wrapper {
  border-radius: 8px;
  box-shadow: 0 0 0 1px #e4e7f2;
}
.el-dialog__body {
  overflow-y: auto;
  max-height: 60vh;
}
.el-dialog__body::-webkit-scrollbar {
  width: 6px;
}
.el-dialog__body::-webkit-scrollbar-thumb {
  border-radius: 3px;
  background: #d5d9e5;
}
```
