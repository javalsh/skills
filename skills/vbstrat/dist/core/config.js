/**
 * AI 工具表与目录常量。首版只放有 adapter 的工具 + agents 兜底。
 */
import * as fs from 'fs';
import path from 'path';
export const VBSTRAT_WORKSPACE_DIR = 'vbstrat';
export const AI_TOOLS = [
    { name: 'Claude Code', value: 'claude', skillsDir: '.claude' },
    { name: 'Kiro', value: 'kiro', skillsDir: '.kiro' },
    { name: 'AGENTS.md (兜底)', value: 'agents' },
];
/** 扫描项目，返回检测到 skillsDir 的工具 */
export function detectTools(projectPath) {
    return AI_TOOLS.filter((t) => {
        if (!t.skillsDir)
            return false;
        const paths = t.detectionPaths ?? [t.skillsDir];
        return paths.some((p) => {
            try {
                return fs.statSync(path.join(projectPath, p));
            }
            catch {
                return false;
            }
        });
    });
}
