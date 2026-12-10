/**
 * Codex prompt adapter.
 * 文件：.codex/prompts/vbstrat-<id>.md
 */
import path from 'path';
export const codexAdapter = {
    toolId: 'codex',
    getFilePath(commandId) {
        return path.join('.codex', 'prompts', `vbstrat-${commandId}.md`);
    },
    formatFile(content) {
        return `# ${content.name}

${content.description}

${content.body}
`;
    },
};
