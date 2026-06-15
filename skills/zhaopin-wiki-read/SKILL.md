---
name: zhaopin-wiki-read
description: Fetch and read a page from the Zhaopin company Confluence wiki (wiki.zhaopin.com) as markdown. Use when the user shares a wiki link or page ID and asks to read, study, check, or analyze the page.
---

# Read Zhaopin Wiki Page

Fetch the body of a Confluence page from wiki.zhaopin.com and convert it to readable markdown.

## Prerequisites

- **Credential file**: `~/.zhaopin/credential` — wiki credentials as `username:password`.
- **Tools**: `curl`, `jq`, `uv` — install via `brew install jq uv` if missing.

## When to use

- User shares a wiki.zhaopin.com link or a Confluence page ID and asks to "read", "study", "check", or "analyze" the page.
- User refers to "company wiki" or "Zhaopin wiki" in the same way.

## Instructions

1. **Resolve the page ID**
   - From URL: `https://wiki.zhaopin.com/pages/viewpage.action?pageId=426049814` → page ID is `426049814`.
   - If the user gives only a page ID, use it as-is.

2. **Fetch and convert content** — run the following command (replace `{PAGE_ID}`):

   ```bash
   curl -sSL -u $(cat ~/.zhaopin/credential) \
     "https://wiki.zhaopin.com/rest/api/content/{PAGE_ID}?expand=space,body.view" \
     | jq -r '.body.view.value' \
     | uvx markitdown -x .html
   ```

3. Use the command output (clean markdown) to answer the user's question.

## Example

For page `https://wiki.zhaopin.com/pages/viewpage.action?pageId=426049814`:

```bash
curl -sSL -u $(cat ~/.zhaopin/credential) \
  "https://wiki.zhaopin.com/rest/api/content/426049814?expand=space,body.view" \
  | jq -r '.body.view.value' \
  | uvx markitdown -x .html
```
