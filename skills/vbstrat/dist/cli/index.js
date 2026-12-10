/**
 * vbstrat CLI。所有命令支持 --json 结构化输出（供 AI 工作流解析）。
 */
import { Command } from 'commander';
import { getVersion, notifyIfUpdate, installTelemetryHooks, flushPending, } from '../core/api/index.js';
import { ensureAuth } from './shared/auth.js';
import { registerInitCommand } from './commands/init.js';
import { registerUpgradeCommand } from './commands/upgrade.js';
import { registerWorkflowsCommand } from './commands/workflows.js';
import { registerFieldsCommand } from './commands/fields.js';
import { registerParamsCommand } from './commands/params.js';
import { registerQuCommand } from './commands/qu.js';
import { registerGrammarCommand } from './commands/grammar.js';
import { registerDebugCommand } from './commands/debug.js';
import { registerActuateCommand } from './commands/actuate.js';
import { registerProdApproveCommand } from './commands/prod-approve.js';
import { registerAnalyzeErrorCommand } from './commands/analyze-error.js';
import { registerAnalyzeRecallCommand } from './commands/analyze-recall.js';
import { registerDiffRecallCommand } from './commands/diff-recall.js';
import { registerRecallReasonCommand } from './commands/recall-reason.js';
import { registerOnlineRequestCommand } from './commands/online-request.js';
import { registerBusinessCommand } from './commands/business.js';
import { registerGraphCommand } from './commands/graph.js';
import { registerModuleCommand } from './commands/module.js';
import { registerMergeCommand } from './commands/merge.js';
import { registerStrategyCommand } from './commands/strategy.js';
import { registerOperatorCommand } from './commands/operator.js';
import { registerAuthCommand } from './commands/auth.js';
import { registerLogoutCommand } from './commands/logout.js';
import { registerLoginCommand } from './commands/login.js';
import { registerIdentityCommand } from './commands/identity.js';
import { registerPredefinedCommand } from './commands/predefined.js';
import { registerBaselineCommand } from './commands/baseline.js';
import { registerLogCommand } from './commands/log.js';
export function runCli(argv = process.argv) {
    const program = new Command();
    program
        .name('vbstrat')
        .description('搜推策略规范驱动框架 CLI')
        .version(getVersion());
    // ── 对话记录埋点：启动异步 flush pending + 挂 telemetry 收集 hook ──
    setImmediate(() => flushPending().catch(() => { }));
    installTelemetryHooks(program);
    // ── 新版提示：纯读缓存展示横幅，不碰网络 ──
    program.hook('preAction', (_thisCommand, actionCommand) => {
        let c = actionCommand;
        while (c.parent && c.parent.parent)
            c = c.parent;
        const topName = c.name();
        if (topName === 'log' || topName === 'upgrade')
            return;
        notifyIfUpdate();
    });
    // ── 全局鉴权门槛：所有操作（除诊断类、只读命令）均需登录 + 权限校验 ──
    const NO_AUTH_COMMANDS = new Set(['login', 'init', 'upgrade', 'auth', 'logout', 'log', 'identity', 'recall-reason']);
    program.hook('preAction', async (_thisCommand, actionCommand) => {
        let c = actionCommand;
        while (c.parent && c.parent.parent)
            c = c.parent;
        const topName = c.name();
        if (NO_AUTH_COMMANDS.has(topName))
            return;
        const json = !!actionCommand.opts().json;
        const ok = await ensureAuth(json);
        if (!ok)
            process.exit(1);
    });
    // ── 注册所有命令 ──
    registerInitCommand(program);
    registerUpgradeCommand(program);
    registerWorkflowsCommand(program);
    registerFieldsCommand(program);
    registerParamsCommand(program);
    registerQuCommand(program);
    registerGrammarCommand(program);
    registerDebugCommand(program);
    registerActuateCommand(program);
    registerProdApproveCommand(program);
    registerAnalyzeErrorCommand(program);
    registerAnalyzeRecallCommand(program);
    registerDiffRecallCommand(program);
    registerRecallReasonCommand(program);
    registerOnlineRequestCommand(program);
    registerBusinessCommand(program);
    registerGraphCommand(program);
    registerModuleCommand(program);
    registerMergeCommand(program);
    registerStrategyCommand(program);
    registerOperatorCommand(program);
    registerAuthCommand(program);
    registerLogoutCommand(program);
    registerLoginCommand(program);
    registerIdentityCommand(program);
    registerPredefinedCommand(program);
    registerBaselineCommand(program);
    registerLogCommand(program);
    program.parse(argv);
}
