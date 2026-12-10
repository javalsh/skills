import { grammarList, grammarShow, queryFields, findField } from '../../core/api/index.js';
import { out, fail } from '../shared/utils.js';
export function registerGrammarCommand(program) {
    const grammar = program.command('grammar').description('recall 语法参考');
    grammar
        .command('list')
        .option('--json', '结构化输出')
        .action((opts) => {
        const res = grammarList();
        out(!!opts.json, res, () => {
            console.log(`原子语法: ${res.atom.join(', ')}`);
            console.log(`复合语法: ${res.composite.join(', ')}`);
        });
    });
    grammar
        .command('show <syntax>')
        .option('--json', '结构化输出')
        .action((syntax, opts) => {
        const res = grammarShow(syntax);
        out(!!opts.json, res, () => {
            console.log(`DSL: ${res.syntax}\n分类: ${res.category}\n必要参数: ${res.params}`);
            if (res.note)
                return console.log(res.note);
            console.log(`样例文件:\n${res.exampleFiles.map((f) => '  - ' + f).join('\n')}`);
            if (res.example)
                console.log(`\n示例:\n${res.example}`);
        });
    });
    grammar
        .command('for-field <field>')
        .description('查字段支持的 query 语法及对应 demo（--schema 直查，或 --business [--node] 直取 schema）')
        .option('--schema <name>', '召回索引 schema 名')
        .option('--business <bt>', 'businessType')
        .option('--node <nodeId>', '召回节点 nodeId')
        .option('--json', '结构化输出')
        .action(async (field, opts) => {
        // resolveSchema is in fields.ts, but we need it here too. Use a simplified inline version
        const { getConfig, listRecallSchemas } = await import('../../core/api/index.js');
        const resolveSchema = async (o) => {
            if (o.schema)
                return { schema: o.schema, source: '--schema 指定' };
            if (!o.business)
                return { error: '需要 --schema <name> 或 --business <bt>' };
            const cfg = getConfig();
            const configSources = cfg.recallNodeSources;
            if (configSources && configSources[o.business]) {
                const bizNodes = configSources[o.business];
                const nodeIds = Object.keys(bizNodes).filter((k) => !k.startsWith('_'));
                if (o.node) {
                    const hit = bizNodes[o.node];
                    if (hit?.schema)
                        return { schema: hit.schema, source: `recallNodeSources.${o.business}["${o.node}"]` };
                }
                else {
                    const schemas = [...new Set(nodeIds.map((nid) => bizNodes[nid]?.schema).filter(Boolean))];
                    if (schemas.length === 1)
                        return { schema: schemas[0], source: `recallNodeSources.${o.business}` };
                }
            }
            const rs = await listRecallSchemas(o.business);
            if (rs.error)
                return { error: rs.error };
            const recalls = rs.recalls ?? [];
            if (o.node) {
                const hit = recalls.find((r) => r.nodeId === Number(o.node));
                if (!hit?.schemaName)
                    return { error: `未找到 schema` };
                return { schema: hit.schemaName, source: `${o.business} 节点 ${o.node}` };
            }
            const uniq = [...new Set(recalls.map((r) => r.schemaName).filter(Boolean))];
            if (uniq.length === 1)
                return { schema: uniq[0], source: `${o.business} 唯一 schema` };
            return { error: `${o.business} 有多个召回 schema` };
        };
        const r = await resolveSchema(opts);
        if (!r.schema) {
            if (opts.json)
                return void console.log(JSON.stringify({ ok: false, error: r.error }, null, 2));
            console.log(`无法确定 schema: ${r.error}`);
            process.exitCode = 1;
            return;
        }
        const res = await queryFields(r.schema);
        if (!res.ok || !res.fields)
            return fail(!!opts.json, res.error ?? '查询字段失败');
        const lookup = findField(res.fields, field);
        if (!lookup.found)
            return fail(!!opts.json, lookup.message ?? '字段未找到');
        const details = (lookup.queries ?? []).map((q) => grammarShow(q));
        out(!!opts.json, { schema: r.schema, schemaSource: r.source, field, ...lookup, grammars: details }, () => {
            console.log(`schema: ${r.schema}（来源: ${r.source}）`);
            console.log(`字段 ${field}  query 候选: ${(lookup.queries ?? []).join(', ')}`);
            if (lookup.nested)
                console.log(`⚠ 子索引，需 nested 包裹（path: ${lookup.nestedPath}）`);
            details.forEach((d) => console.log(`\n--- ${d.syntax} ---\n必要参数: ${d.params}\n${d.example ?? d.note ?? ''}`));
        });
    });
}
