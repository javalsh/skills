/**
 * Kiro 命令适配器。
 * 文件：.kiro/prompts/vbstrat-<id>.prompt.md
 */
import path from 'path';
export const kiroAdapter = {
    toolId: 'kiro',
    getFilePath(commandId) {
        return path.join('.kiro', 'prompts', `vbstrat-${commandId}.prompt.md`);
    },
    formatFile(content) {
        return `---
description: ${content.description}
---

${content.body}
`;
    },
};
