/**
 * /vbstrat:propose — 先探索对齐方案，再创建空策略、旁写 intent.md、直接编辑 strategy.json。
 * 新平台流：strategy create --empty → 改 strategy.json（边写边单条 debug）→ 交给 /vbstrat:apply。
 */
export function getProposeCommand() {
    return {
        id: 'propose',
        name: 'vbstrat propose',
        description: '分析一个搜推策略需求：先探索对齐方案，再在平台创建空策略并下到本地，旁写 intent.md 记需求，然后查证先行、直接编辑 strategy.json 加召回/排序/输出节点（边写边单条 debug）。当用户描述要做的搜索/推荐策略改动时使用。',
        body: `分析搜推策略需求，在平台创建策略并直接编辑本地 strategy.json。

产物（都落在 \`vbstrat/strategies/<businessType>/<id>/\`）：
- **strategy.json** —— 策略本体（唯一真产物，改它、上传它、调试它）
- **intent.md** —— 轻量需求基准：需求/意图、几路召回、加权合并思路、每个召回节点的「验证用例」（给定入参 + 预期召到/召不到）。供 /vbstrat:verify 核对，也供跨会话续接。

完成后用 /vbstrat:apply 执行上传调试闭环。

**先探索对齐，再落产物**：策略需求一开始往往不够清晰（要哪几路召回、怎么加权/合并是方案级决策）。
先和用户把思路对齐，再创建策略、写 DSL，避免过早落到具体节点上、回头大改。

---

**输入**：一段需求描述。

**步骤**

1. **探索对齐（思想伙伴模式：先想清楚，不建策略、不写 DSL）**
   这一步**只讨论思路**。目标是和用户对齐方案级决策：
   - **意图**：这次改动到底想解决什么搜推问题？期望的结果变化是什么？
   - **业务**：落在哪个 businessType（中文场景先映射，多候选用 AskUserQuestion 让用户选）。
   - **召回方案**：大致要哪几路召回（solr规则/NG协同/向量/行为）？每路大致怎么召、覆盖什么需求？
   - **排序/加权**：要不要动 ranking？rerank 想对什么加权、方向和量级大概怎样？
   - **合并**：多路怎么合并、配额/去重大致思路。
   把有分歧或多选项的方案级问题用 AskUserQuestion 摆给用户选，**对齐清楚再往下**。

   **身份 Gate（写操作硬门槛，对齐阶段必须先确认）**：
   - **① 操作业务**：明确这次落在哪个 businessType。
   - **② 操作人 ERP 账号**：问清楚用谁的账号操作。
   写操作（strategy create/upload）未登录会自动发起 SSO 登录；也可先手动
   \`vbstrat login\` 或 \`vbstrat identity get\` 看门槛是否通过。
   **未通过门槛前只能查询（fields/params/grammar/strategy get/baseline list 等）。**

2. **在平台创建空策略并下到本地（须四项澄清）**
   对齐后，创建一个空策略作为承载本次改动的容器。title/description/reason 须与用户澄清、不能臆造：
   \`\`\`bash
   vbstrat strategy create --empty --business <BUSINESS_TYPE> \\
     --title "<策略标题>" --description "<一句话描述>" --reason "<为什么建>" --dry-run
   \`\`\`
   先 \`--dry-run\` 回显请求体给用户确认，无误后去掉 \`--dry-run\` 实际创建。
   成功后平台返回策略 id，命令自动把策略下到 \`vbstrat/strategies/<BUSINESS_TYPE>/<id>/strategy.json\`
   （空策略只含 \`nodeId=100\` 的 NULL 输出节点）。返回 todo（接口未接入）→ 如实告知，不伪造。

   > 若是基于某条现有基线派生补丁：先 \`vbstrat baseline list --business <BUSINESS_TYPE>\` 选基线拿策略 id，
   > 再 \`vbstrat strategy create --from-baseline <源策略id>\`（自动取源策略最新 version+title 拼补丁名、下到本地）。
   > 或只想在源策略上直接改：\`vbstrat strategy get --id <id>\` 下到本地改。

3. **旁写 intent.md（需求基准）**
   在策略目录 \`vbstrat/strategies/<BUSINESS_TYPE>/<id>/\` 下写 \`intent.md\`，记录：
   - **需求/意图**：这次要解决什么、期望结果变化。
   - **召回思路**：要哪几路、每路覆盖什么需求。
   - **排序/合并思路**：rerank 加权诉求、合并/配额规则。
   - **命中的索引字段 + \`$qu.*\` 入参**：登记名字/类型，标「已查证」列（下一步查证后打勾）。
   - **验证用例**：每个召回节点给「入参 + 预期召到/召不到」，供 apply 红→绿调试和 verify 核对。
   把第 1 步和用户对齐的方案落进来（承接，不要推翻重来）。

4. **查证先行（动手写 DSL 前，硬性门槛）**
   - \`vbstrat fields --business <bt> --node <nodeId> --json\` 查证每个要用的索引字段（能定位到召回节点时直取模块定义里的 schemaName，零推断；模糊提问才按 \`knowledge/schema-types.md\` 推断后 \`--schema <name>\` 直查），登记进 intent.md 字段表并打「已查证」勾。
   - \`vbstrat params <BUSINESS_TYPE> --json\` 查每个 \`$qu.*\` 入参（接口未接入会返回 todo，此时列推测项让用户确认）。
   - **字段找不到、语法拿不准 → 用 AskUserQuestion 逐个确认，禁止臆造字段。**
   四项全绿（字段全查证 / \`$qu.*\` 全解析 / 字段语法看过 / 待确认清单清空）才进第 5 步。

5. **直接编辑 strategy.json 加节点（边写边单条 debug）**
   打开 \`vbstrat/strategies/<BUSINESS_TYPE>/<id>/strategy.json\`，按对齐的方案往 \`humanStrategy.nodes\` 加召回/排序/输出节点。
   - 每个字段先 \`vbstrat grammar for-field <BUSINESS_TYPE> <field> --json\` 看支持的 query，
     再 \`vbstrat grammar show <syntax> --json\` 看语法和 demo；严格按 demo 写 q/fq/fl/rerank，
     只用 intent.md 已登记的字段和 \`$qu.*\` 入参。
   - **边写边单条调试**：每写完一路召回节点的 DSL，立刻用单条 DSL 调试接口验证它能跑、召对：
     \`\`\`bash
     vbstrat debug --business <BUSINESS_TYPE> --file <该节点的-dsl.json/yaml> --json
     \`\`\`
     （或 \`--source-name <sn>\`）。不要攒到最后一次性整体调，尽早发现语法/字段错。
   - **输出闭环**：召回 select/fl 选出的字段，记得映射进 \`nodeId=100\` 输出节点的 documentProperties，
     否则结果静默丢字段（这点 /vbstrat:verify 会专项核对）。

6. **中途发现需确认的问题** → AskUserQuestion 通知用户，确认后再继续。

**输出**：平台已建策略、本地 strategy.json 已按需求加好节点（各节点单条 debug 过）、intent.md 记录需求基准。
提示运行 /vbstrat:apply 做整体上传+调试闭环。
`,
    };
}
