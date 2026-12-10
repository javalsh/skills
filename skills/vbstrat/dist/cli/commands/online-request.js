import * as fs from 'fs';
import path from 'path';
import { getOnlineRequest, listTrafficLogBusinessTypes } from '../../core/api/index.js';
import { getRequestDir } from '../../core/artifact-graph/paths.js';
import { out, fail } from '../shared/utils.js';
export function registerOnlineRequestCommand(program) {
    program
        .command('online-request')
        .alias('online-req')
        .description('从 ES 流量日志按 businessType 取最近的线上真实请求')
        .requiredOption('--business <bt>', 'businessType')
        .option('--baseline <name>', 'baselineName')
        .option('--where <字段=值...>', '自定义查询条件', (v, acc) => [...acc, v], [])
        .option('--size <n>', '取最近的 N 条', '1')
        .option('--out <path>', '把取到的 request 写到文件')
        .option('--full', '输出整条流量日志文档')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const filters = {};
        for (const w of (opts.where ?? [])) {
            const i = w.indexOf('=');
            if (i <= 0)
                return fail(!!opts.json, `--where 格式错误：「${w}」，应为 <字段>=<值>`);
            filters[w.slice(0, i).trim()] = w.slice(i + 1).trim();
        }
        if (filters.start === undefined)
            filters.start = '0';
        const size = Math.min(Math.max(parseInt(opts.size, 10) || 1, 1), 50);
        const res = await getOnlineRequest(opts.business, opts.baseline, { filters, size });
        let written = [];
        if (opts.out && res.request != null) {
            try {
                let outPath = opts.out;
                if (!path.isAbsolute(outPath) && path.dirname(outPath) === '.') {
                    const dir = getRequestDir(String(opts.business).toUpperCase(), process.cwd());
                    fs.mkdirSync(dir, { recursive: true });
                    outPath = path.join(dir, outPath);
                }
                const docs = (res.docs ?? []).filter((d) => d.request != null && d.request !== '');
                if (docs.length > 1) {
                    const ext = path.extname(outPath) || '.json';
                    const stem = outPath.slice(0, outPath.length - ext.length);
                    docs.forEach((d, i) => {
                        const p = `${stem}_${String(i + 1).padStart(2, '0')}${ext}`;
                        fs.writeFileSync(p, JSON.stringify(d.request, null, 2));
                        written.push(p);
                    });
                }
                else {
                    fs.writeFileSync(outPath, JSON.stringify(res.request, null, 2));
                    written.push(outPath);
                }
            }
            catch (e) {
                return fail(!!opts.json, `写文件失败: ${e?.message}`);
            }
        }
        out(!!opts.json, { ...res, written }, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (!res.supported) {
                console.error(`不支持: ${res.error}`);
                console.log(`支持的业务: ${listTrafficLogBusinessTypes().join(', ')}`);
                return;
            }
            if (res.error)
                return console.error(`错误: ${res.error}`);
            const hitBaseline = res.baselineName || res.source?.baselineName || '(不限)';
            console.log(`线上请求 [${res.businessType}] baselineName=${hitBaseline}`);
            if (res.appliedFilters)
                console.log(`条件: ${Object.entries(res.appliedFilters).map(([k, v]) => `${k}=${v}`).join(' ')}`);
            console.log(`命中 ${res.hitCount} 条`);
            const docs = res.docs ?? [];
            if (docs.length > 1) {
                docs.forEach((d, i) => {
                    const s = d.source ?? {};
                    console.log(`  [${String(i + 1).padStart(2, '0')}] ${s.timestamp ?? '?'}  scene=${s.scene ?? '?'}${written[i] ? `\n       → ${written[i]}` : ''}`);
                });
                if (written.length)
                    console.log(`\n已写入 ${written.length} 个文件`);
                return;
            }
            if (opts.full) {
                console.log('\n── 流量日志文档(_source) ──');
                console.log(JSON.stringify(res.source, null, 2));
            }
            else {
                console.log('\n── request（可喂 actuate）──');
                console.log(JSON.stringify(res.request, null, 2));
            }
            if (written.length) {
                console.log(`\n已写入: ${written[0]}`);
                console.log(`下一步调试该策略：vbstrat actuate --strategy <数字策略id> --file ${written[0]}`);
            }
            else if (!opts.out) {
                console.log(`\n提示：加 --out req.json 存成文件`);
            }
        });
    });
}
