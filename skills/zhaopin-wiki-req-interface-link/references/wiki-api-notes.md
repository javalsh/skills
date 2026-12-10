# 智联 wiki API 操作要点（zhaopin-wiki-req-interface-link 专用）

本文件记录 wiki.zhaopin.com 上创建/更新页面时会踩的坑，执行前必读。

## 基础

- 鉴权：`curl -sSL -u $(cat ~/.zhaopin/credential) ...`（credential 为 `user:pass`，严禁打印）
- REST 基址：`https://wiki.zhaopin.com/rest/api`
- **索引页写入空间**：读统一配置 `wiki_req_interface_link.space_key`；索引页总目录缺省读统一配置 `wiki_req_interface_link.default_root`（当前为空 = 必须用户指定并确认），可通过 `--root` 或 `--parent-id` 传入
- **接口文档可能在多个空间**：ZHSK（迁移后的域名包树，求职侠接口文档在 a-jobhunt-hero / a-jobhunt-base 域名包下）；历史文档可能仍在其他空间（如原猎头团队的 ZPheadhunter、highpin，仅作参考）——按标题定位接口文档时用全局搜索（不带 space 过滤），只有索引页本身必须写在 ZHSK
- 页面链接格式：`https://wiki.zhaopin.com/pages/viewpage.action?pageId={id}`

## 创建页面

```bash
curl -sSL -u $(cat ~/.zhaopin/credential) -X POST \
  -H "Content-Type: application/json" \
  -d '{"type":"page","title":"标题","space":{"key":"ZHSK"},"ancestors":[{"id":"父页面id"}],"body":{"storage":{"value":"<p>正文 HTML</p>","representation":"storage"}}}' \
  "https://wiki.zhaopin.com/rest/api/content"
```

## 更新页面（含改正文/标题）

1. `GET /content/{id}?expand=version` 取当前 `version.number`
2. `PUT /content/{id}`，body 中 `"version":{"number":当前版本+1}`（**必须 +1**，否则 409）
3. 保留 `title`、`type`、`ancestors`（取当前父级 id，`GET /content/{id}?expand=ancestors` 的 `ancestors[-1].id`）

## 标题唯一性（关键）

该 wiki 页面标题在**整个空间内唯一**，与父目录无关。创建同名页报 400：
`A page with this title already exists ... in the space with key ZHSK`
→ 需求索引页重名一律走「更新」；包/目录重名一律复用已有页面（按子页清单确认 id），不要新建。

## 检索索引滞后（关键）

CQL 标题搜索（`/content/search?cql=space=ZHSK AND title="xxx"`）依赖搜索索引，
**刚创建/改名的页面可能搜不到**。权威做法是 child API 逐层枚举：

```bash
curl -sSL -u $(cat ~/.zhaopin/credential) "https://wiki.zhaopin.com/rest/api/content/{父id}/child/page?limit=200&start={偏移}"
```

- `limit` 最大 200，超出用 `start` 翻页；`.size` 是本页条数，不是总数
- 搜索命中为空时：先在该文档最可能所在的包下用 child API 找；仍找不到 → 停止猜测，把未定位项列给用户，请其给链接或更精确的名称

## 其他陷阱

- 本实例**没有** move 接口（`/content/{id}/move/append/...` 返回 404）；移动页面用 PUT 更新 `ancestors`（版本+1）
- DELETE 只进回收站，被删页面的 id 仍可作父级但页面不可见——**不要**复用删除过的 id 当父级
- 接口文档正文中的「请求路径」单元格可能内嵌完整 URL（如 `http://域名/recruit/xxx/yyy`），也可能被标签拆散成 `activity/ goldCoin/ getJackpotPool`；解析路径时优先取 URL 中的路径部分，再考虑拼接断开的段
- 批量操作限速：串行 + 失败重试 1 次，别并发压 wiki

## 表格格式（需求索引页正文）

正文用 storage 格式 HTML：

```html
<table>
<tbody>
<tr><th>名称</th><th>wiki</th><th>说明</th></tr>
<tr>
  <td><a href="https://wiki.zhaopin.com/pages/viewpage.action?pageId=123">接口文档标题</a></td>
  <td><a href="https://wiki.zhaopin.com/pages/viewpage.action?pageId=123">https://wiki.zhaopin.com/pages/viewpage.action?pageId=123</a></td>
  <td>C端-&gt;简历-&gt;求职方向推荐</td>
</tr>
</tbody>
</table>
```

说明列多行用 `<br/>`；无说明留空。标题/说明中的 `&` `<` `>` 需转义为 `&amp;` `&lt;` `&gt;`。
