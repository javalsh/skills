import { resolveRequestParam } from '../../core/api/index.js';
import { out } from '../shared/utils.js';
export function registerParamsCommand(program) {
    program
        .command('params')
        .alias('requestParams')
        .description('解析 $request / $qu 表达式到上下文字段定义（自动经 qu 变量 outputTypeId 定位类型）')
        .requiredOption('--expr <expr>', '表达式，如 $request.keyword 或 $qu.searchKeywordIntentForC.bm25IntentStruct')
        .option('--business <bt>', 'businessType（解析 $request 时必填）')
        .option('--refresh', '强制重新拉取 qu/类型定义缓存')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const res = await resolveRequestParam(opts.expr, {
            businessType: opts.business,
            refresh: !!opts.refresh,
        });
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error) {
                console.log(`解析失败: ${res.error}`);
                if (res.missHint)
                    console.log(`\n→ ${res.missHint}`);
                return;
            }
            const prefix = res.kind === 'request' ? '$request' : '$qu';
            console.log(`表达式 ${res.expr}（${prefix}，来源:${res.source === 'local' ? '本地缓存' : '远程'}）`);
            if (res.kind === 'request')
                console.log(`businessType: ${res.businessType}`);
            if (res.quVariable) {
                const q = res.quVariable;
                console.log(`qu 变量: ${q.id}「${q.title ?? ''}」outputTypeId=${q.outputTypeId}`);
            }
            if (res.rootType) {
                console.log(`根类型: ${res.rootType.className ?? res.rootType.id}「${res.rootType.title ?? ''}」`);
            }
            if (res.resolved && 'isRoot' in res.resolved) {
                const t = res.resolved.type;
                console.log(`\n命中根类型本身，字段列表（${t.fields?.length ?? 0}）:`);
                (t.fields ?? []).forEach((f) => console.log(`  - ${f.id} : ${f.type}${f.extraClassName ? `<${f.extraClassName}>` : ''}  「${f.title ?? ''}」`));
                return;
            }
            if (res.steps?.length) {
                console.log('\n字段下钻:');
                res.steps.forEach((s, i) => {
                    if (s.error) {
                        console.log(`  ${i + 1}. ${s.segment}  ✗ ${s.error}`);
                    }
                    else {
                        const f = s.field;
                        const typeStr = `${f.type}${s.nextClassName ? `<${s.nextClassName}>` : ''}`;
                        console.log(`  ${i + 1}. ${s.segment} : ${typeStr}  「${f.title ?? ''}」${f.description ? ` — ${f.description}` : ''}`);
                    }
                });
            }
        });
    });
}
