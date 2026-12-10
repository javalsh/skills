import { getGraphDefinition, getGraphByBusiness } from '../../core/api/index.js';
import { out, fail } from '../shared/utils.js';
export function registerGraphCommand(program) {
    program
        .command('graph')
        .description('查某业务的流程图（链式：businessType→graphId→流程图；或 --id 直接查 graphId）')
        .option('--business <bt>', 'businessType（链式自动取 graphId）')
        .option('--id <graphId>', '直接按 graphId 查')
        .option('--with-module', '展开每个节点的模块详情')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        if (opts.id) {
            const id = Number(opts.id);
            if (!Number.isInteger(id) || id <= 0)
                return fail(!!opts.json, '--id 必须是正整数 graphId');
            const res = await getGraphDefinition(id);
            return out(!!opts.json, res, () => {
                if (res.todo)
                    return console.log(`TODO: ${res.todo}`);
                if (res.error)
                    return console.log(`查询失败: ${res.error}`);
                const g = res.data?.graph ?? {};
                console.log(`流程图 #${res.id}「${res.data?.title ?? ''}」 节点${(g.nodes ?? []).length} 边${(g.edges ?? []).length}`);
            });
        }
        if (!opts.business)
            return fail(!!opts.json, '需要 --business 或 --id');
        const res = await getGraphByBusiness(opts.business, { withModule: !!opts.withModule });
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`查询失败: ${res.error}`);
            console.log(`流程图 [${res.businessType}] graphId=${res.graphId}「${res.title ?? ''}」`);
            if (res.description)
                console.log(`  描述: ${res.description}`);
            const nodes = res.nodes ?? [];
            console.log(`\n  节点（${nodes.length}）+ 拓扑：`);
            for (const n of nodes) {
                const tgt = n.targets && n.targets.length ? ` → ${n.targets.join(',')}` : '';
                const mod = n.moduleType ? ` (${n.moduleType})` : '';
                console.log(`    #${n.nodeId ?? '?'} ${n.nodeType ?? '?'}${mod}${tgt}`);
                if (n.module) {
                    const m = n.module;
                    if (m.error)
                        console.log(`        模块#${n.moduleId}: ${m.error}`);
                    else {
                        console.log(`        模块#${m.id}「${m.title ?? ''}」${m.connection ? ` conn=${m.connection}` : ''}${m.schemaName ? ` schema=${m.schemaName}` : ''}`);
                        if (m.description)
                            console.log(`          描述: ${m.description}`);
                        if (m.idField)
                            console.log(`          idField: ${m.idField}`);
                        if (m.idFieldNames)
                            console.log(`          idFieldNames: [${m.idFieldNames.join(', ')}]`);
                    }
                }
            }
        });
    });
}
