/**
 * 适配器注册表 + 命令生成入口。
 */
import { claudeAdapter } from './adapters/claude.js';
import { kiroAdapter } from './adapters/kiro.js';
const ADAPTERS = [claudeAdapter, kiroAdapter];
export function getAdapter(toolId) {
    return ADAPTERS.find((a) => a.toolId === toolId);
}
export function listAdapterToolIds() {
    return ADAPTERS.map((a) => a.toolId);
}
/** 为某工具生成全部命令文件 */
export function generateCommands(toolId, commands) {
    const adapter = getAdapter(toolId);
    if (!adapter)
        throw new Error(`no adapter for tool: ${toolId}`);
    return commands.map((c) => ({
        path: adapter.getFilePath(c.id),
        fileContent: adapter.formatFile(c),
    }));
}
