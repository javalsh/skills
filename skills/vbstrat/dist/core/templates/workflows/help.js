/**
 * /vbstrat:help — vbstrat 全流程自描述导览。
 * 动态读 `vbstrat workflows --json`（真相源 = getAllCommands()），呈现给用户，避免与实际命令漂移。
 */
export function getHelpCommand() {
    return {
        id: 'help',
        name: 'vbstrat help',
        description: '列出 vbstrat 全部工作流命令、各自用途与推荐使用顺序。不知道从哪开始、想看整体流程时用。',
        body: `给用户一份 vbstrat 全流程导览：有哪些命令、各自干嘛、按什么顺序用。

---

**步骤**

1. **动态取命令清单**（不要凭记忆列，命令可能更新）：
   \`\`\`bash
   vbstrat workflows --json
   \`\`\`
   返回 { order: [...], commands: [{id,name,description}] }。order 是推荐使用顺序。

2. **按 order 呈现给用户**，每条给出 \`/vbstrat:<id>\`、一句话用途（取 description）、以及它在流程中的位置。
   典型主线：
   - **/vbstrat:propose** — 探索对齐需求 → 平台建空策略下到本地 → 旁写 intent.md → 查证先行、直接编辑 strategy.json 加召回/排序/输出节点（边写边单条 debug）
   - **/vbstrat:apply** — 上传 strategy.json → 整体调试（用例驱动红→绿）→ 按报错/需求不满足回改重试
   - **/vbstrat:verify** — 合并前四维度核对（完整性/正确性/一致性/端到端字段映射闭环），基准是 intent.md，分级 CRITICAL/WARNING/SUGGESTION
   - **/vbstrat:merge** — 按策略 id 发起合并回基线 + 审核上线平台工作流

3. **补一句心智**：动手（写 DSL/建预定义/改策略）前先查证（字段/入参/语法/已有预定义），见 SKILL.md「查证先行」。

**输出**：一份简洁的全流程导览，让用户知道现在该用哪个命令、下一步是什么。
`,
    };
}
