import { runInit } from '../../core/init.js';
import { out, fail } from '../shared/utils.js';
export function registerInitCommand(program) {
    program
        .command('init')
        .description('检测 AI 工具并安装 vbstrat 工作流命令')
        .option('--tools <list>', '逗号分隔的工具，如 claude,kiro')
        .option('--json', '结构化输出')
        .action((opts) => {
        try {
            const tools = opts.tools ? String(opts.tools).split(',').map((s) => s.trim()) : undefined;
            const res = runInit({ tools });
            out(!!opts.json, res, () => {
                console.log(`已为工具安装命令: ${res.tools.join(', ')}`);
                res.written.forEach((w) => console.log(`  + ${w}`));
                if (res.workspaceCreated)
                    console.log('已创建 vbstrat/ 工作区');
            });
        }
        catch (e) {
            fail(!!opts.json, e.message);
        }
    });
}
