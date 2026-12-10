/**
 * /vbstrat:merge — 提示用户去搜推平台完成「策略合并回基线 + 审核上线」。
 * 本工具只负责补丁编辑/调试/验证，合并上线由用户在平台手动操作。
 */
export function getMergeCommand() {
    return {
        id: 'merge',
        name: 'vbstrat merge',
        description: '提示用户去搜推平台完成「策略合并回基线 + 审核上线」。本工具不调用该平台工作流接口。在 /vbstrat:verify 通过后使用。',
        body: `引导用户去搜推平台完成合并回基线 + 审核上线操作。

---

**前置**：策略已通过 /vbstrat:apply 调试，并通过 /vbstrat:verify 核对需求（无 CRITICAL 项）。

**步骤**

1. **提示用户去平台操作**
   \`\`\`bash
   vbstrat merge --id <策略id> [--json]
   \`\`\`
   - 返回提示文案 + 策略平台链接（本工具不调用合并/上线工作流接口）。
   - 告诉用户：策略 <id> 的合并回基线 / 审核上线操作请到搜推平台完成，本工具只负责补丁编辑/调试/验证。
   - 给出可点击的策略平台链接（如 \`https://search-pre.dev.zhaopin.com/v2/app/strategy/<id>\`），让用户在平台上查看策略详情并操作合并/上线。

2. **告知结果**：展示 message + consoleUrl，引导用户去平台。

合并完成后，基线即为新版策略来源，下一个改动可在新策略上进行（/vbstrat:propose 从头再来）。
`,
    };
}
