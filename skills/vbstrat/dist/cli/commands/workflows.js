import { getAllCommands, WORKFLOW_ORDER } from '../../core/templates/index.js';
import { out } from '../shared/utils.js';
export function registerWorkflowsCommand(program) {
    program
        .command('workflows')
        .description('列出 vbstrat 全部工作流命令、用途与推荐使用顺序')
        .option('--json', '结构化输出')
        .action((opts) => {
        const commands = getAllCommands().map((c) => ({
            id: c.id,
            name: c.name,
            description: c.description,
        }));
        const data = { order: WORKFLOW_ORDER, commands };
        out(!!opts.json, data, () => {
            console.log('vbstrat 工作流命令（推荐按顺序使用）：\n');
            WORKFLOW_ORDER.forEach((id, i) => {
                const c = commands.find((x) => x.id === id);
                if (c)
                    console.log(`  ${i + 1}. /vbstrat:${c.id}\n     ${c.description}\n`);
            });
            const extras = commands.filter((c) => !WORKFLOW_ORDER.includes(c.id));
            if (extras.length) {
                console.log('  其它：');
                extras.forEach((c) => console.log(`  · /vbstrat:${c.id} — ${c.description}`));
            }
        });
    });
}
