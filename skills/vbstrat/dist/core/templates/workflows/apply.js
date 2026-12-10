/**
 * /vbstrat:apply — 上传 → 调试 → 按报错/需求不满足自动修复 的闭环。
 * 新平台流：改好的 strategy.json 上传 → actuate 整体调试（用例驱动红→绿）→ 回改 strategy.json 重试。
 */
export function getApplyCommand() {
    return {
        id: 'apply',
        name: 'vbstrat apply',
        description: '执行一个已在本地编辑好的搜推策略：上传到策略平台、整体调试、按语法报错或需求不满足自动回改 strategy.json 重试。在 /vbstrat:propose 完成后使用。',
        body: `执行策略的上传 → 调试 → 修复闭环。

---

**前置**：/vbstrat:propose 已完成——平台已建策略、本地 \`vbstrat/strategies/<bt>/<id>/strategy.json\` 已按需求加好节点、\`intent.md\` 有验证用例。

**步骤**

1. **读 intent.md 的验证用例**，用 TodoWrite 跟踪每个召回节点的「召对」标准（给定入参 → 预期召到/召不到）。

2. **上传本地 strategy.json**
   \`\`\`bash
   vbstrat strategy upload --id <策略id> --reason "<本次改了什么>" --dry-run --json
   \`\`\`
   先 \`--dry-run\` 回显请求体给用户确认，无误后去掉 \`--dry-run\` 实际上传（含 operatorId）。
   返回 todo（接口未接入）→ 如实告知，不伪造上传成功。

3. **整体调试（用例驱动：红 → 绿）**
   - **先红**：对 intent.md 每个验证用例，先跑一次确认现在召不到/召错（证明用例确实考验这次改动）。
     单条节点用 \`vbstrat debug --business <BT> --file <dsl-file> --json\`（或 \`--source-name <sn>\`）。
   - **整体**：\`vbstrat actuate --strategy <策略id> --file <req.json> --json\`
     （parseStrategy 编译→machineStrategyId→跑完整召回，带报错分析；刚改完本地未上传也可
     \`--parse-strategy <strategy.json>\`）。取线上真实请求当入参：\`vbstrat online-request\`（C推/校园、B搜、B推支持）。
   - **再绿**：上传/改完后重跑每个验证用例，确认现在召对了（绿）、且无语法报错。

4. **修复闭环**（都是回改本地 strategy.json，不改 patches）
   - **语法报错** → 定位出问题的节点（多为召回/合并）→ 回改 strategy.json → 回到步骤 2 重传重调。
     改召回时仍需 \`vbstrat grammar show\` 核对语法，不要凭记忆改。
   - **用例没变绿**（召不到/召错/排序异常）→ 调整召回逻辑（必要时回 /vbstrat:propose 重新对齐）→ 重传重调。
   - **报错分析**：actuate 有报错会自动分析；也可 \`vbstrat analyze-error --file <response.json>\` 回溯到出问题的 dsl。
   - 每轮更新 TodoWrite 用例勾选。

5. **需人确认的问题** → AskUserQuestion 通知用户。

直到调试通过或需用户介入。通过后提示可运行 /vbstrat:verify 核对需求是否真正满足（再 /vbstrat:merge）。
`,
    };
}
