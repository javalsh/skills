import { getOperatorId, setOperatorId } from '../../core/api/index.js';
import { out, fail } from '../shared/utils.js';
export function registerOperatorCommand(program) {
    const operator = program.command('operator').description('operatorId 上下文（写操作复用）');
    operator
        .command('get')
        .description('查看当前 operatorId（上下文未设置则回显默认值）')
        .option('--json', '结构化输出')
        .action((opts) => {
        const ctx = getOperatorId();
        out(!!opts.json, ctx, () => {
            const srcLabel = { context: 'operator.json', identity: '登录身份', unset: '未设置' }[ctx.source];
            console.log(ctx.operatorId ? `operatorId: ${ctx.operatorId}（来源:${srcLabel}）` : 'operatorId: 未设置（请先 vbstrat login 或 operator set）');
            console.log(`上下文文件: ${ctx.file}`);
        });
    });
    operator
        .command('set')
        .description('设置 operatorId 并保存到上下文，供 strategy upload 等写操作复用')
        .requiredOption('--id <operatorId>', 'operatorId（数字）')
        .option('--json', '结构化输出')
        .action((opts) => {
        if (!/^\d+$/.test(String(opts.id)))
            return fail(!!opts.json, '--id 必须是数字 operatorId');
        const ctx = setOperatorId(opts.id);
        out(!!opts.json, ctx, () => console.log(`已保存 operatorId: ${ctx.operatorId} → ${ctx.file}`));
    });
}
