/**
 * Claude Code 命令适配器。
 * 文件：.claude/commands/vbstrat/<id>.md
 */
import path from 'path';
function escapeYaml(value) {
    if (/[:\n\r#{}[\],&*!|>'"%@`]|^\s|\s$/.test(value)) {
        return `"${value.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\n/g, '\\n')}"`;
    }
    return value;
}
export const claudeAdapter = {
    toolId: 'claude',
    getFilePath(commandId) {
        return path.join('.claude', 'commands', 'vbstrat', `${commandId}.md`);
    },
    formatFile(content) {
        return `---
name: ${escapeYaml(content.name)}
description: ${escapeYaml(content.description)}
---

${content.body}
`;
    },
};
