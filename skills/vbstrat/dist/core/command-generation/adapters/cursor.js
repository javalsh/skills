/**
 * Cursor rule adapter.
 * 文件：.cursor/rules/vbstrat-<id>.mdc
 */
import path from 'path';
export const cursorAdapter = {
    toolId: 'cursor',
    getFilePath(commandId) {
        return path.join('.cursor', 'rules', `vbstrat-${commandId}.mdc`);
    },
    formatFile(content) {
        return `---
description: ${content.description}
alwaysApply: false
---

# ${content.name}

${content.body}
`;
    },
};
