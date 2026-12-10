import { queryFields, findField, getConfig, listRecallSchemas } from '../../core/api/index.js';
import { out } from '../shared/utils.js';
async function resolveSchema(opts) {
    if (opts.schema)
        return { schema: opts.schema, source: '--schema 指定' };
    if (!opts.business)
        return { error: '需要 --schema <name>，或 --business <bt> [--node <nodeId>] 从召回节点直取 schema' };
    const cfg = getConfig();
    const configSources = cfg.recallNodeSources;
    if (configSources && configSources[opts.business]) {
        const bizNodes = configSources[opts.business];
        const configNodeIds = Object.keys(bizNodes).filter((k) => !k.startsWith('_'));
        if (opts.node) {
            const hit = bizNodes[opts.node];
            if (hit && hit.schema) {
                return { schema: hit.schema, source: `recallNodeSources.${opts.business}["${opts.node}"]（${hit.title}）` };
            }
        }
        else {
            const schemas = [...new Set(configNodeIds.map((nid) => bizNodes[nid]?.schema).filter(Boolean))];
            if (schemas.length === 1) {
                return { schema: schemas[0], source: `recallNodeSources.${opts.business}（全部 ${configNodeIds.length} 个节点共用）` };
            }
            if (schemas.length > 0) {
                const candidates = configNodeIds.map((nid) => ({
                    nodeId: Number(nid),
                    moduleType: 'SOLR_BASED_RECALL',
                    title: bizNodes[nid]?.title ?? '',
                    schemaName: bizNodes[nid]?.schema ?? '',
                }));
                return {
                    error: `业务 ${opts.business} 有多个召回 schema，请加 --node <nodeId> 指定哪路召回`,
                    candidates,
                };
            }
        }
    }
    const rs = await listRecallSchemas(opts.business);
    if (rs.todo)
        return { error: `TODO: ${rs.todo}` };
    if (rs.error)
        return { error: `查召回节点 schema 失败: ${rs.error}` };
    const recalls = rs.recalls ?? [];
    if (!recalls.length)
        return { error: `业务 ${opts.business} 没有 RECALL 节点` };
    if (opts.node) {
        const nodeId = Number(opts.node);
        if (!Number.isInteger(nodeId))
            return { error: '--node 必须是整数 nodeId' };
        const hit = recalls.find((r) => r.nodeId === nodeId);
        if (!hit) {
            return {
                error: `业务 ${opts.business} 没有 nodeId=${nodeId} 的召回节点（召回节点: ${recalls.map((r) => r.nodeId).join(', ')}）`,
                candidates: recalls,
            };
        }
        if (!hit.schemaName)
            return { error: `节点 ${nodeId}「${hit.title ?? ''}」的模块定义里没有 schemaName`, candidates: recalls };
        return { schema: hit.schemaName, source: `${opts.business} 节点 ${nodeId}「${hit.title ?? ''}」的模块定义` };
    }
    const uniq = [...new Set(recalls.map((r) => r.schemaName).filter(Boolean))];
    if (uniq.length === 1)
        return { schema: uniq[0], source: `${opts.business} 全部召回节点共用的唯一 schema` };
    return {
        error: `业务 ${opts.business} 有多个召回 schema，请加 --node <nodeId> 指定哪路召回`,
        candidates: recalls,
    };
}
function printRecallCandidates(candidates) {
    console.log('召回节点候选：');
    candidates.forEach((r) => console.log(`  --node ${r.nodeId}  ${r.schemaName ?? '(无schemaName)'}  「${r.title ?? ''}」 ${r.moduleType ?? ''}`));
}
export function registerFieldsCommand(program) {
    program
        .command('fields')
        .description('查询召回索引字段（--schema 直查，或 --business [--node] 从召回节点模块定义直取 schema）')
        .option('--schema <name>', '召回索引 schema 名')
        .option('--business <bt>', 'businessType')
        .option('--node <nodeId>', '召回节点 nodeId（配合 --business；多 schema 业务必填）')
        .option('--field <name>', '查找单个字段（含子索引路径）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const r = await resolveSchema(opts);
        if (!r.schema) {
            if (opts.json)
                return void console.log(JSON.stringify({ ok: false, error: r.error, candidates: r.candidates }, null, 2));
            console.log(`无法确定 schema: ${r.error}`);
            if (r.candidates?.length)
                printRecallCandidates(r.candidates);
            process.exitCode = 1;
            return;
        }
        const res = await queryFields(r.schema);
        if (opts.field && res.fields) {
            const lookup = findField(res.fields, opts.field);
            out(!!opts.json, { schema: r.schema, schemaSource: r.source, ...lookup }, () => {
                console.log(`schema: ${r.schema}（来源: ${r.source}）`);
                if (!lookup.found)
                    return console.log(lookup.message);
                console.log(JSON.stringify(lookup.field, null, 2));
                if (lookup.nested)
                    console.log(`\n⚠ 子索引字段，需用 nested 语法（path: ${lookup.nestedPath ?? lookup.field?.field}）`);
                console.log(`可用 query 语法: ${(lookup.queries ?? []).join(', ')}`);
            });
            return;
        }
        out(!!opts.json, { schemaSource: r.source, ...res }, () => {
            if (!res.ok)
                return console.log(`查询失败: ${res.error}`);
            console.log(`schema: ${res.schema}（来源: ${r.source}）  字段数: ${res.fields?.length ?? 0}`);
            (res.fields ?? []).slice(0, 200).forEach((f) => console.log(`  - ${f.field}  [${f.type ?? '?'}]  query:[${(f.query ?? []).join(',')}]`));
        });
    });
}
