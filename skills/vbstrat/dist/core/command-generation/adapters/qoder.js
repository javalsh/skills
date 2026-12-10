/**
 * Qoder prompt adapter.
 * 文件：.qoder/prompts/vbstrat-<id>.md
 */
import path from 'path';
export const qoderAdapter = {
    toolId: 'qoder',
    getFilePath(commandId) {
        return path.join('.qoder', 'prompts', `vbstrat-${commandId}.md`);
    },
    formatFile(content) {
        return `# ${content.name}

${content.description}

${content.body}
`;
    },
};
