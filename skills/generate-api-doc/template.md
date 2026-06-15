# Confluence XHTML 接口文档模板

以下为完整的 `bodyStorageValue` 模板，使用 Confluence Storage Format（XHTML）。
将 `{{占位符}}` 替换为实际内容。

## 完整模板

```xml
<h2>1. 接口说明</h2>
<p>{{接口说明，来自 Javadoc}}</p>

<h2>2. 请求方式</h2>
<table class="confluenceTable">
  <colgroup>
    <col style="width: 80px;" />
    <col style="width: 460px;" />
    <col style="width: 80px;" />
  </colgroup>
  <tbody>
    <tr>
      <th class="confluenceTh">调用方式</th>
      <th class="confluenceTh">url</th>
      <th class="confluenceTh">环境</th>
    </tr>
    <tr>
      <td class="confluenceTd">https</td>
      <td class="confluenceTd">
        <p>域名：http://cgate-pre.zhaopin.com</p>
        <p>内网域名：{{内网域名，如 http://campus-activity-activity.zpidc.com}}</p>
        <p>请求类型：POST</p>
        <p>请求路径：{{完整路径，如 /newcampusactivity/productReview/addReview}}</p>
      </td>
      <td class="confluenceTd">预上线</td>
    </tr>
    <tr>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">
        <p>域名：https://cgate.zhaopin.com</p>
        <p>内网域名：{{内网域名}}</p>
        <p>请求类型：POST</p>
        <p>请求路径：{{完整路径}}</p>
      </td>
      <td class="confluenceTd">线上</td>
    </tr>
  </tbody>
</table>

<h2>3. Body参数</h2>
<table class="confluenceTable">
  <colgroup>
    <col style="width: 160px;" />
    <col style="width: 100px;" />
    <col style="width: 100px;" />
    <col style="width: 260px;" />
  </colgroup>
  <tbody>
    <tr>
      <th class="confluenceTh">参数名</th>
      <th class="confluenceTh">允许为空</th>
      <th class="confluenceTh">类型</th>
      <th class="confluenceTh">说明</th>
    </tr>
    <!-- 每个字段一行，示例： -->
    <tr>
      <td class="confluenceTd">orderSn</td>
      <td class="confluenceTd">否</td>
      <td class="confluenceTd">String</td>
      <td class="confluenceTd">订单号</td>
    </tr>
    <!-- 重复以上 <tr> 结构，直到所有字段完成 -->
  </tbody>
</table>

<h2>返回参数</h2>
<table class="confluenceTable">
  <colgroup>
    <col style="width: 110px;" />
    <col style="width: 110px;" />
    <col style="width: 110px;" />
    <col style="width: 100px;" />
    <col style="width: 220px;" />
  </colgroup>
  <tbody>
    <tr>
      <th class="confluenceTh">参数名</th>
      <th class="confluenceTh"></th>
      <th class="confluenceTh"></th>
      <th class="confluenceTh">类型</th>
      <th class="confluenceTh">说明</th>
    </tr>
    <!-- 顶层字段：第1列填字段名，第2、3列为空 -->
    <tr>
      <td class="confluenceTd">code</td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">int</td>
      <td class="confluenceTd">操作状态（200：成功，其他：失败）</td>
    </tr>
    <tr>
      <td class="confluenceTd">message</td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">String</td>
      <td class="confluenceTd">操作消息</td>
    </tr>
    <tr>
      <td class="confluenceTd">taskId</td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">String</td>
      <td class="confluenceTd">任务号</td>
    </tr>
    <tr>
      <td class="confluenceTd">time</td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">String</td>
      <td class="confluenceTd">操作时间</td>
    </tr>
    <tr>
      <td class="confluenceTd">data</td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">Object</td>
      <td class="confluenceTd">数据</td>
    </tr>
    <!-- data 子字段：第1列为空，第2列填字段名，第3列为空 -->
    <tr>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">result</td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">Boolean</td>
      <td class="confluenceTd">结果</td>
    </tr>
    <!-- 若 data 子字段为嵌套对象，需继续展开：第1、2列为空，第3列填子字段名 -->
    <tr>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">nestedObj</td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">Object</td>
      <td class="confluenceTd">嵌套对象说明</td>
    </tr>
    <tr>
      <td class="confluenceTd"></td>
      <td class="confluenceTd"></td>
      <td class="confluenceTd">fieldA</td>
      <td class="confluenceTd">String</td>
      <td class="confluenceTd">嵌套对象的字段A</td>
    </tr>
    <!-- 重复以上结构，直到所有字段完成 -->
  </tbody>
</table>

<p>示例</p>
<p>Request:</p>
<ac:structured-macro ac:name="code">
  <ac:parameter ac:name="language">javascript</ac:parameter>
  <ac:plain-text-body><![CDATA[
POST https://cgate-pre.zhaopin.com{{完整路径}}
Content-Type: application/json

{
  "{{字段名}}": {{示例值}}
}
  ]]></ac:plain-text-body>
</ac:structured-macro>

<p>Response:</p>
<ac:structured-macro ac:name="code">
  <ac:parameter ac:name="language">javascript</ac:parameter>
  <ac:plain-text-body><![CDATA[
{
  "code": 200,
  "message": "success",
  "taskId": "",
  "time": "2026-04-13 10:00:00",
  "data": {
    "{{data子字段名}}": {{示例值}}
  }
}
  ]]></ac:plain-text-body>
</ac:structured-macro>
```

## 字段示例值参考

| 类型 | 示例值 |
|------|--------|
| String | `""` |
| Integer / Long | `0` |
| Boolean | `false` |
| List | `[]` |
| Object | `{}` |

## 注意事项

- `bodyStorageValue` 中不要包含 `<html>`、`<body>` 等外层标签，直接从 `<h2>` 开始
- 表格的 `class="confluenceTable"` 和单元格的 `class="confluenceTh"` / `class="confluenceTd"` 必须保留
- 代码块使用 `<ac:structured-macro ac:name="code">` 格式，不要用 `<pre>` 标签
- data 子字段行：第一列 `<td>` 为空，第二列填字段名
