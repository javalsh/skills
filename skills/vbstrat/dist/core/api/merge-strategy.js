/**
 * 合并策略回基线 + 发起基线审核上线工作流。【不实现本地调用，提示用户去平台操作】
 * 命令行工具只完成策略补丁的编辑/调试/验证，合并上线在搜推平台手动操作。
 * 返回提示 + 平台链接，不发请求。
 */
import { getConfig } from './client.js';
import { buildStrategyConsoleUrl } from './strategy.js';
/**
 * 提示用户去搜推平台完成「策略合并回基线 + 审核上线」。
 * 本工具不调用该平台工作流接口，只返回提示 + 平台链接。
 * @param id 已调试通过并 verify 的策略 id
 */
export async function mergeStrategy(id, cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    const consoleUrl = buildStrategyConsoleUrl(cfg, id);
    return {
        id,
        message: `策略 ${id} 的合并回基线 / 审核上线操作请到搜推平台完成。本工具只负责补丁编辑/调试/验证。`,
        consoleUrl,
        workflowAvailable: false,
    };
}
