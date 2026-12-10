import * as fs from 'fs';
import { listResponseFiles } from '../../core/api/index.js';
import { extractRecallInfos, diffRecallPaths, renderRecallStringDiff } from '../../core/analysis/recall-inspector.js';
import { out, fail } from '../shared/utils.js';
export function registerDiffRecallCommand(program) {
    program
        .command('diff-recall')
        .description('对比两个 actuator 响应的召回语法差异（按 nodeId+召回路对齐）')
        .option('--file1 <path>', '基准响应')
        .option('--file2 <path>', '对比响应')
        .option('--business <bt>', '业务类型')
        .option('--mode <mode>', '对比维度：request（默认）| dsl | both', 'request')
        .option('--node <id>', '只对比指定 nodeId')
        .option('--changed-only', '只展示有差异的召回路')
        .option('--analyze', '对差异语法做知识库级详细解读')
        .option('--json', '结构化输出')
        .action((opts) => {
        let f1 = opts.file1, f2 = opts.file2;
        if (!f1 || !f2) {
            const bt = opts.business;
            if (!bt)
                return fail(!!opts.json, '请指定 --file1/--file2 或 --business <bt>');
            if (!f1) {
                const files = listResponseFiles(bt, { env: 'pre', cwd: process.cwd(), limit: 1 });
                if (files.length === 0)
                    return fail(!!opts.json, `vbstrat/response/${bt}/ 下未找到 pre 响应`);
                f1 = files[0];
                if (!opts.json)
                    console.log(`file1 (pre): ${f1}`);
            }
            if (!f2) {
                const files = listResponseFiles(bt, { env: 'prod', cwd: process.cwd(), limit: 1 });
                if (files.length === 0)
                    return fail(!!opts.json, `vbstrat/response/${bt}/ 下未找到 prod 响应`);
                f2 = files[0];
                if (!opts.json)
                    console.log(`file2 (prod): ${f2}`);
            }
        }
        for (const f of [f1, f2]) {
            if (!fs.existsSync(f))
                return fail(!!opts.json, `文件不存在: ${f}`);
        }
        let r1, r2;
        try {
            r1 = JSON.parse(fs.readFileSync(f1, 'utf8'));
        }
        catch (e) {
            return fail(!!opts.json, `file1 解析失败: ${e?.message}`);
        }
        try {
            r2 = JSON.parse(fs.readFileSync(f2, 'utf8'));
        }
        catch (e) {
            return fail(!!opts.json, `file2 解析失败: ${e?.message}`);
        }
        if (r1.response && r1.businessType)
            r1 = r1.response;
        if (r2.response && r2.businessType)
            r2 = r2.response;
        const mode = (opts.mode === 'dsl' || opts.mode === 'both') ? opts.mode : 'request';
        const nodeIds = opts.node ? String(opts.node).split(',').map((s) => s.trim()) : undefined;
        const infos1 = extractRecallInfos(r1, { nodeIds });
        const infos2 = extractRecallInfos(r2, { nodeIds });
        const key = (r) => `${r.nodeId}::${r.recallPath}`;
        const map1 = new Map(infos1.map((r) => [key(r), r]));
        const map2 = new Map(infos2.map((r) => [key(r), r]));
        const allKeys = [...new Set([...map1.keys(), ...map2.keys()])].sort();
        let totalChanged = 0, totalSame = 0, totalOnly1 = 0, totalOnly2 = 0;
        const lines = [];
        for (const k of allKeys) {
            const ri1 = map1.get(k), ri2 = map2.get(k);
            const loc = ri1 ?? ri2;
            if (!ri1) {
                totalOnly2++;
                lines.push(`\n+ 节点${loc.nodeId}/${loc.recallPath} [${loc.engine}] → 仅 file2（新增）`);
                continue;
            }
            if (!ri2) {
                totalOnly1++;
                lines.push(`\n- 节点${loc.nodeId}/${loc.recallPath} [${loc.engine}] → 仅 file1（删除）`);
                continue;
            }
            if (mode === 'request' || mode === 'both') {
                const d = diffRecallPaths(ri1, ri2);
                if (d.same) {
                    totalSame++;
                    if (!opts.changedOnly)
                        lines.push(renderRecallStringDiff(loc.nodeId, loc.recallPath, loc.engine, d));
                }
                else {
                    totalChanged++;
                    lines.push(renderRecallStringDiff(loc.nodeId, loc.recallPath, loc.engine, d));
                }
            }
            if (mode === 'dsl' || mode === 'both') {
                const j1 = JSON.stringify(ri1.dsl, null, 2);
                const j2 = JSON.stringify(ri2.dsl, null, 2);
                if (j1 !== j2) {
                    if (mode === 'dsl')
                        totalChanged++;
                    lines.push(`  dsl变化 节点${loc.nodeId}/${loc.recallPath}:`);
                    lines.push(`    [file1] ${j1?.slice(0, 300) ?? '(无)'}`);
                    lines.push(`    [file2] ${j2?.slice(0, 300) ?? '(无)'}`);
                }
                else if (mode === 'dsl') {
                    totalSame++;
                }
            }
        }
        const summary = { total: allKeys.length, changed: totalChanged, same: totalSame, onlyIn1: totalOnly1, onlyIn2: totalOnly2 };
        out(!!opts.json, { mode, summary, file1: f1, file2: f2 }, () => {
            console.log(`\n=== 召回语法对比（模式: ${mode}）===`);
            console.log(`  总: ${allKeys.length}  变化: ${totalChanged}  相同: ${totalSame}  仅file1: ${totalOnly1}  仅file2: ${totalOnly2}`);
            lines.forEach((l) => console.log(l));
            if (opts.analyze && totalChanged > 0) {
                console.log('\n── 知识库解读提示 ──');
                console.log('  AI 应对上述 +/- 差异子句，结合以下知识库解释变化含义：');
                console.log('  Solr: knowledge/solr-dsl/solr-dsl.md');
                console.log('  Nebula: knowledge/nebula-dsl/nebula-dsl.md');
            }
        });
    });
}
