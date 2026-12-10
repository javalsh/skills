import * as fs from 'fs';
import { listResponseFiles } from '../../core/api/index.js';
import { extractRecallInfos, checkDebugReadiness, renderRecallPathInfo } from '../../core/analysis/recall-inspector.js';
import { out, fail } from '../shared/utils.js';
export function registerAnalyzeRecallCommand(program) {
    program
        .command('analyze-recall')
        .description('提取/展示 actuator 响应中每条召回路的原生查询语法（Solr q/fq 或 Nebula）或编译后 DSL')
        .option('--file <path>', 'actuator 响应 JSON 文件')
        .option('--business <bt>', '业务类型')
        .option('--env <env>', '环境筛选（pre|prod）', 'pre')
        .option('--mode <mode>', '分析模式：request（默认）| dsl | both', 'request')
        .option('--node <id>', '只展示指定 nodeId')
        .option('--path <name>', '只展示指定召回路名')
        .option('--analyze', '对召回语法做知识库级详细解读')
        .option('--json', '结构化输出')
        .action((opts) => {
        let filePath = opts.file;
        if (!filePath) {
            const bt = opts.business;
            if (!bt)
                return fail(!!opts.json, '请指定 --file <路径> 或 --business <bt>');
            const envFilter = opts.env === 'prod' ? 'prod' : 'pre';
            const files = listResponseFiles(bt, { env: envFilter, cwd: process.cwd(), limit: 1 });
            if (files.length === 0)
                return fail(!!opts.json, `vbstrat/response/${bt}/ 下未找到响应文件`);
            filePath = files[0];
            if (!opts.json)
                console.log(`自动使用最近响应: ${filePath}`);
        }
        if (!fs.existsSync(filePath))
            return fail(!!opts.json, `文件不存在: ${filePath}`);
        let response;
        try {
            response = JSON.parse(fs.readFileSync(filePath, 'utf8'));
        }
        catch (e) {
            return fail(!!opts.json, `解析失败: ${e?.message}`);
        }
        if (response.response && response.businessType)
            response = response.response;
        const mode = (opts.mode === 'dsl' || opts.mode === 'both') ? opts.mode : 'request';
        const nodeIds = opts.node ? String(opts.node).split(',').map((s) => s.trim()) : undefined;
        const paths = opts.path ? String(opts.path).split(',').map((s) => s.trim()) : undefined;
        const check = checkDebugReadiness(response, mode);
        const missingList = mode === 'dsl' ? check.missingDsl : check.missingOriginalRequest;
        if (missingList.length > 0 && !opts.json) {
            console.warn(`\n⚠ 以下召回路缺少${mode === 'dsl' ? ' dsl' : ' originalRequest'}：`);
            missingList.forEach((m) => console.warn(`  - ${m}`));
            console.warn('请在请求体 debuggerOptions.nodeOptions[].options 中开启对应字段后重新调试。\n');
        }
        const infos = extractRecallInfos(response, { nodeIds, paths });
        if (infos.length === 0)
            return out(!!opts.json, { infos: [] }, () => console.log('响应中无召回路信息。'));
        out(!!opts.json, { mode, analyze: !!opts.analyze, infos }, () => {
            const showReq = mode === 'request' || mode === 'both';
            const showDsl = mode === 'dsl' || mode === 'both';
            console.log(`\n=== 召回路分析（${infos.length} 条，模式: ${mode}）===`);
            infos.forEach((r) => console.log(renderRecallPathInfo(r, showDsl, showReq)));
            if (opts.analyze) {
                const engines = [...new Set(infos.map((r) => r.engine))];
                console.log('\n── 知识库解读提示 ──');
                engines.forEach((e) => {
                    if (e === 'solr')
                        console.log('  Solr 语法参考: knowledge/solr-dsl/solr-dsl.md');
                    if (e === 'nebula')
                        console.log('  Nebula 语法参考: knowledge/nebula-dsl/nebula-dsl.md');
                });
                console.log('  AI 应结合上述知识库对每条 q/fq 或 nGQL 子句逐一解释。');
            }
        });
    });
}
