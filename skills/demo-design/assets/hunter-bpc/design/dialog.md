# 弹窗与反馈 — hunter-bpc

组件：Ant Design Vue `a-modal` / `a-drawer` / `message` / `a-tooltip`。
数值取自 `pages/resume.dispatch/components/OrderReadModal.vue`（下单必读，MasterGo `491:031158`）、`HistoryInterviewReuseDialog.vue`、`JobSelectDialog.vue`、`ResumeQuickPush.vue`。

## 1. 弹窗尺寸

| 类型 | 宽度 | 圆角 | 场景 |
| --- | --- | --- | --- |
| 提示 / 必读弹窗 | 580px | 16px | 下单必读、规则说明（高度约 295px） |
| 确认弹窗 | 480px | 8px | 删除、二次确认 |
| 表单弹窗 | 640px | 16px | 编辑联系人、面试安排 |
| 大弹窗（选择类） | 900–1000px | 12px | 岗位选择、简历快速推送 |
| 抽屉 | 480 / 640px | 左侧圆角 16px | 简历详情 |

垂直位置：距视口顶部 `100px` 或垂直居中；内容区 `max-height: 600px` + `overflow-y: auto`。

## 2. 渐变标题栏（本风格标志）

标题栏高 **73px**，顶部为浅蓝光晕渐变，是该风格的识别特征：

```less
.ant-modal-header {
  border-bottom: none;
  padding: 24px 48px 24px 24px;
  height: 73px;
  background: linear-gradient(180deg, #e0f2ff 0%, #f2f3f7 100%);
}
```

- 提示类弹窗（`OrderReadModal`）：装饰条高 73px，渐变 `linear-gradient(180deg, #e0f2ff 0%, #fff 66%)`，绝对定位在内容之后（`z-index: 0`）。
- 选择类弹窗（`JobSelectDialog`）：整体底色 `#F2F3F7`，叠加 `linear-gradient(176deg, #dae7ff -1%, rgba(255, 255, 255, 0) 42%)`。
- 标题文字：16px，字重 500–600，色 `#222`，左对齐。
- 关闭按钮：右上角距边 16–24px，图标 16px，色 `#9399AD`，hover `#426EFF`。

## 3. 结构与间距

| 区域 | 规范 |
| --- | --- |
| `.ant-modal-content` | 圆角 16px，`overflow: hidden`，阴影 `0 4px 20px 0 rgb(0 0 0 / 15%)` |
| 标题栏 | 高 73px，内边距 `24px 48px 24px 24px` |
| 内容区 | 内边距 `20px 30px`（配合 `.line-height-36` 类），字号 14px，字色 `#4E5366` |
| 页脚 | 顶部 1px `#EDEFF7` 分割线，右对齐，按钮间距 12px |
| 内容滚动 | 滚动条宽 6px，圆角 3px，滑块 `#D5D9E5` |

页脚按钮组合：左侧「取消」浅底（88×36，`#EDF1FF` / `#426EFF`），右侧「确定」主按钮（88×36，`#426EFF` / `#FFF`）。

## 4. 遮罩与层级

| 项 | 值 |
| --- | --- |
| 遮罩 | `rgb(0 0 0 / 45%)` |
| 弹窗层级 | `1000` |
| 全局消息 | `1010`（必须高于弹窗，避免弹窗内提示被遮挡） |
| 点击遮罩关闭 | 仅纯信息弹窗允许；表单弹窗必须显式点「取消」 |

## 5. 消息反馈

| 类型 | 组件 | 规范 |
| --- | --- | --- |
| 轻提示 | `message` | 顶部居中，距顶 8px；圆角 `2px`，内边距 `10px 16px`，白底 + 三级投影，文字 14px `rgba(0,0,0,.85)`；图标 16px（右侧 8px）：成功 `#52C41A`、警告 `#FAAD14`、错误 `#FF4D4F`、信息 `#1890FF` |
| 二次确认 | `Modal.confirm` | 宽 420–480px，圆角 8px，标题 16px `#222`，正文 14px `#4E5366` |
| 气泡提示 | `a-tooltip` | 深色底 `rgba(0,0,0,.75)`（AntD 默认），文字 14px `#FFF`，圆角 `2px`，内边距 `6px 8px`，最小高 32px、最大宽 250px，箭头 5×5；`black-tooltip` 变体：圆角 8px、内边距 `7px 16px` |
| 页面级提示 | 自定义条 | 圆角 8px，内边距 `10px 16px`，左侧 16px 图标；信息底 `#EDF1FF`，警告底 `#FFF0E7`，错误底 `#FFEDED` |

## 6. 代码片段

```less
// 下单必读弹窗（580×295）
.order-read-modal {
  .ant-modal-content {
    position: relative;
    overflow: hidden;
    border-radius: 16px;
    width: 580px;
    box-shadow: 0 4px 20px 0 rgba(0, 0, 0, 0.15);
  }
  &__decorate {
    position: absolute;
    top: 0;
    left: 0;
    z-index: 0;
    display: block;
    width: 100%;
    height: 73px;
    background: linear-gradient(180deg, #e0f2ff 0%, #fff 66%);
  }

  // 关闭按钮：视觉 12×12、距右上 22px；点击区域 32×32
  .ant-modal-close {
    top: 12px;
    right: 12px;
    width: 32px;
    height: 32px;
  }
  .ant-modal-close-x {
    display: flex;
    justify-content: center;
    align-items: center;
    width: 32px;
    height: 32px;
    font-size: 12px;
    line-height: 32px;
    color: #9399ad;
  }
}

// 全局内容区约束
.ant-modal-body {
  overflow-y: auto;
  max-height: 600px;
}
.line-height-36 .ant-modal-body {
  padding: 20px 30px;
}

// 黑色气泡提示
.black-tooltip .ant-tooltip-inner {
  border-radius: 8px;
  padding: 7px 16px;
  font-size: 14px;
  color: #fff;
}
```
