/**
 * WorkBuddy 命令适配器。
 * 文件：.workbuddy/commands/vbstrat/<id>.md
 */
import path from 'path';
function escapeYaml(value) {
    if (/[:\n\r#{}[\],&*!|>'"%@`]|^\s|\s$/.test(value)) {
        return `"${value.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\n/g, '\\n')}"`;
    }
    return value;
}
export const workbuddyAdapter = {
    toolId: 'workbuddy',
    getFilePath(commandId) {
        return path.join('.workbuddy', 'commands', 'vbstrat', `${commandId}.md`);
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
