import { getBusinessDefinition } from '../../core/api/index.js';
import { out } from '../shared/utils.js';
export function registerBusinessCommand(program) {
    const business = program.command('business').description('meta 后台业务定义查询');
    business
        .command('get')
        .description('查某 businessType 的业务定义（含 graphId/schemaName/configurableQuList 等）')
        .requiredOption('--business <bt>', 'businessType，如 B_RECOMMEND')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const res = await getBusinessDefinition(opts.business);
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`查询失败: ${res.error}`);
            const d = res.data ?? {};
            console.log(`业务定义 [${res.businessType}]「${d.title ?? ''}」`);
            console.log(`  graphId: ${res.graphId ?? '?'}  schemaName: ${d.schemaName ?? '?'}`);
            if (d.description)
                console.log(`  描述: ${d.description}`);
            const qu = Array.isArray(d.configurableQuList) ? d.configurableQuList.map((q) => q.name).filter(Boolean) : [];
            if (qu.length)
                console.log(`  可配 qu(${qu.length}): ${qu.slice(0, 20).join(', ')}${qu.length > 20 ? ' …' : ''}`);
            console.log(`  （取流程图：vbstrat graph --business ${res.businessType}）`);
        });
    });
}
