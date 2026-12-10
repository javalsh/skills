import { execDsl, resolveSourceName } from '../../core/api/index.js';
import { out, fail } from '../shared/utils.js';
export function registerDebugCommand(program) {
    program
        .command('debug')
        .description('调试单条 DSL（POST /api/solr/dsl）。整策略调试请用 vbstrat actuate --strategy/--parse-strategy')
        .option('--source-name <sn>', '单条 DSL 调试的 solrServerSource')
        .option('--business <bt>', '由 businessType 从 recallNodeSources 查 solrServerSource')
        .option('--node <n>', '配合 --business 指定召回节点 nodeId')
        .requiredOption('--file <path>', '单条 DSL 文件(yaml/json)')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const resolved = resolveSourceName({
            sourceName: opts.sourceName,
            businessType: opts.business,
            nodeId: opts.node != null ? Number(opts.node) : undefined,
        });
        if (!resolved.sourceName) {
            if (resolved.candidates && resolved.candidates.length) {
                const lines = resolved.candidates.map((c) => `  --node ${c.nodeId}  ${c.title}  ${c.solrServerSource || '(solrServerSource 未填)'}`);
                return fail(!!opts.json, `业务 ${opts.business} 有多个 Solr source，请加 --node 指定：\n${lines.join('\n')}`);
            }
            return fail(!!opts.json, `业务 ${opts.business} 在 recallNodeSources 中未找到，请用 --source-name 直给`);
        }
        const res = await execDsl(resolved.sourceName, opts.file);
        out(!!opts.json, res, () => {
            console.log(`POST ${res.url}\nHTTP ${res.status}`);
            console.log(JSON.stringify(res.response ?? res.raw, null, 2));
        });
    });
}
