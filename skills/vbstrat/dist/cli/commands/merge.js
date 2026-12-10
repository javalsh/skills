import { mergeStrategy } from '../../core/api/index.js';
import { out, fail } from '../shared/utils.js';
export function registerMergeCommand(program) {
    program
        .command('merge')
        .description('提示用户去搜推平台完成「策略合并回基线 + 审核上线」（本工具不调用该工作流）')
        .requiredOption('--id <strategyId>', '已调试通过并 verify 的策略 id')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        if (!/^\d+$/.test(String(opts.id))) {
            return fail(!!opts.json, '--id 必须是数字策略 id');
        }
        const id = Number(opts.id);
        const res = await mergeStrategy(id);
        out(!!opts.json, res, () => {
            console.log(res.message);
            if (res.consoleUrl) {
                console.log(`策略平台: ${res.consoleUrl}`);
            }
        });
    });
}
