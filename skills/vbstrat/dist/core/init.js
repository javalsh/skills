/**
 * init：检测项目里的 AI 工具，把 vbstrat 工作流命令按各家格式落盘。
 * 同时确保用户项目下存在 vbstrat/ 工作区与 config.json。
 */
import path from 'path';
import * as fs from 'fs';
import { AI_TOOLS, detectTools, VBSTRAT_WORKSPACE_DIR } from './config.js';
import { generateCommands, listAdapterToolIds } from './command-generation/index.js';
import { getAllCommands } from './templates/index.js';
import { getPackageConfigPath } from './artifact-graph/paths.js';
/** 解析目标工具：显式 > 检测 > 报错 */
function resolveTools(projectPath, explicit) {
    const adapterIds = listAdapterToolIds();
    if (explicit && explicit.length) {
        return explicit
            .map((v) => AI_TOOLS.find((t) => t.value === v))
            .filter((t) => !!t && adapterIds.includes(t.value));
    }
    return detectTools(projectPath).filter((t) => adapterIds.includes(t.value));
}
export function runInit(options = {}) {
    const projectPath = path.resolve(options.cwd ?? process.cwd());
    const tools = resolveTools(projectPath, options.tools);
    if (tools.length === 0) {
        throw new Error(`未指定或未检测到受支持的 AI 工具（当前支持：${listAdapterToolIds().join(', ')}）。\n请用 --tools claude,kiro 指定。`);
    }
    const commands = getAllCommands();
    const written = [];
    for (const tool of tools) {
        const generated = generateCommands(tool.value, commands);
        for (const g of generated) {
            const abs = path.join(projectPath, g.path);
            fs.mkdirSync(path.dirname(abs), { recursive: true });
            fs.writeFileSync(abs, g.fileContent, 'utf8');
            written.push(g.path);
        }
    }
    // 确保 vbstrat 工作区 + config.json
    const wsRoot = path.join(projectPath, VBSTRAT_WORKSPACE_DIR);
    let workspaceCreated = false;
    if (!fs.existsSync(wsRoot)) {
        fs.mkdirSync(path.join(wsRoot, 'patches'), { recursive: true });
        fs.mkdirSync(path.join(wsRoot, 'baseline'), { recursive: true });
        workspaceCreated = true;
    }
    const wsConfig = path.join(wsRoot, 'config.json');
    if (!fs.existsSync(wsConfig)) {
        fs.copyFileSync(getPackageConfigPath(), wsConfig);
        written.push(path.join(VBSTRAT_WORKSPACE_DIR, 'config.json'));
    }
    return { tools: tools.map((t) => t.value), written, workspaceCreated };
}
