---
name: dingtalk-doc-reader
description: 读取钉钉文档内容。当用户提供钉钉文档链接（如 https://alidocs.dingtalk.com/i/nodes/... 格式的 URL）时使用，通过 zl-mcp-server 获取文档全文。
---

# 钉钉文档读取

当用户消息中包含钉钉文档链接（URL 域名为 `alidocs.dingtalk.com`）时，使用 `user-zl-mcp-server` 的 `get_dingtalk_doc_content` 工具读取文档内容。

## 使用方法

调用工具：

```
server: user-zl-mcp-server
tool: get_dingtalk_doc_content
arguments: { "url": "<钉钉文档链接>" }
```

读取完成后，将文档内容呈现给用户，并根据用户的实际请求继续处理（如总结、分析、翻译等）。

## 示例

用户输入：`帮我看看这个文档 https://alidocs.dingtalk.com/i/nodes/93NwLYZXWyg6MMkphZEdLbXAJkyEqBQm`

操作：调用 `get_dingtalk_doc_content`，传入该 URL，返回文档内容。
