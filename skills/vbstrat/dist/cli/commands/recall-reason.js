import * as fs from 'fs';
import * as path from 'path';
import { actuate, parseStrategyById, saveActuateResponse, consumeProdQuota, prodQuotaDenyMessage, } from '../../core/api/index.js';
import { findDocumentInRecall, querySolrDebug, getSolrSourceName, getIdField, } from '../../core/analysis/recall-reason.js';
import { getResponseDir } from '../../core/artifact-graph/paths.js';
import { out, fail } from '../shared/utils.js';
/** 保存召回理由分析完整结果到 vbstrat/response/<businessType>/recall-reason/ 目录 */
function saveRecallReasonResult(result, businessType, cwd) {
    const base = getResponseDir(businessType, cwd);
    const dir = path.join(base, 'recall-reason');
    fs.mkdirSync(dir, { recursive: true });
    const now = new Date();
    const pad = (n, len = 2) => String(n).padStart(len, '0');
    const ts = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
    const docIdShort = String(result.docId || 'unknown').replace(/[^a-zA-Z0-9_-]/g, '_').slice(0, 32);
    const filename = `recall-reason_${docIdShort}_${ts}.json`;
    const filepath = path.join(dir, filename);
    fs.writeFileSync(filepath, JSON.stringify(result, null, 2) + '\n', 'utf8');
    return filepath;
}
export function registerRecallReasonCommand(program) {
    program
        .command('recall-reason')
        .description('分析文档被召回的原因：先请求策略找到文档在哪路召回，再对 Solr 召回源做 debug explain 分析')
        .requiredOption('--file <path>', '请求参数文件(yaml/json)')
        .requiredOption('--doc-id <id>', '要分析的文档 ID')
        .option('--business <bt>', 'businessType')
        .option('--strategy <id>', '策略 ID（数字，自动编译）')
        .option('--env <env>', '调用环境：pre（默认）| prod', 'pre')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        if (!opts.json)
            console.log(`\n===== 召回理由分析：文档 ID = ${opts.docId} =====\n`);
        let strategyId = undefined;
        let businessType = opts.business;
        if (opts.strategy) {
            const id = Number(opts.strategy);
            if (!Number.isInteger(id) || id <= 0) {
                return fail(!!opts.json, `--strategy 需为正整数策略 id，得到「${opts.strategy}」`);
            }
            const parseResult = await parseStrategyById(id);
            if (parseResult.todo)
                return out(!!opts.json, parseResult, () => console.log(`TODO: ${parseResult.todo}`));
            if (!parseResult.ok || !parseResult.machineStrategyId) {
                return fail(!!opts.json, `策略编译失败: ${parseResult.error ?? `HTTP ${parseResult.status}`}`);
            }
            strategyId = parseResult.machineStrategyId;
            if (!businessType)
                businessType = parseResult.businessType;
            if (!opts.json)
                console.log(`策略已编译：机器策略id=${strategyId}（businessType=${businessType ?? '?'}）`);
        }
        const env = opts.env === 'prod' ? 'prod' : 'pre';
        if (env === 'prod') {
            const c = consumeProdQuota();
            if (!c.ok)
                return fail(!!opts.json, prodQuotaDenyMessage(c.reason));
        }
        const res = await actuate({
            businessType,
            strategyId,
            file: opts.file,
            env,
        });
        if (res.error)
            return fail(!!opts.json, `actuator 请求失败: ${res.error}`);
        if (res.todo)
            return out(!!opts.json, res, () => console.log(`TODO: ${res.todo}`));
        const savedTo = saveActuateResponse(res, { env, cwd: process.cwd() });
        if (!opts.json)
            console.log(`响应已保存: ${savedTo}`);
        const foundPaths = findDocumentInRecall(res.response, opts.docId);
        if (foundPaths.length === 0) {
            return out(!!opts.json, { docId: opts.docId, foundPaths: [], solrResults: [] }, () => {
                console.log(`\n文档 ${opts.docId} 未被任何召回路召回。`);
                console.log('可能原因：文档不在召回结果中，或 debugger 未开启 outputOriginalRequest。');
            });
        }
        const bt = res.businessType;
        if (!opts.json) {
            console.log(`\n── 文档 ${opts.docId} 被以下召回路召回 ──`);
            foundPaths.forEach((fp, i) => {
                console.log(`\n  [${i + 1}] 节点 ${fp.nodeId} / 召回路 ${fp.recallPath}${fp.partitionName ? `（分区 ${fp.partitionName}）` : ''}  [引擎: ${fp.engine}]`);
                if (fp.engine === 'solr') {
                    if (fp.q !== undefined)
                        console.log(`      q: ${fp.q}`);
                    if (fp.fq?.length)
                        fp.fq.forEach((f, j) => console.log(`      fq[${j}]: ${f}`));
                }
                else if (fp.engine === 'nebula') {
                    console.log(`      nebulaRequest: ${JSON.stringify(fp.originalRequest)}`);
                }
            });
        }
        const solrResults = [];
        for (const fp of foundPaths) {
            if (fp.engine !== 'solr')
                continue;
            const sourceName = getSolrSourceName(bt ?? '', fp.nodeId);
            if (!sourceName) {
                solrResults.push({
                    nodeId: fp.nodeId, recallPath: fp.recallPath, skip: true,
                    reason: `recallNodeSources 中未找到 businessType=${bt} nodeId=${fp.nodeId} 的 solrServerSource`,
                });
                continue;
            }
            const idField = getIdField(bt ?? '', fp.nodeId);
            if (!opts.json)
                console.log(`\n── Solr Debug 分析 [节点${fp.nodeId}/${fp.recallPath}] sourceName=${sourceName} ──`);
            // 限流：每次 Solr 请求前等待 2s，避免触发限流
            await new Promise((resolve) => setTimeout(resolve, 2000));
            const solrRes = await querySolrDebug(sourceName, fp.originalRequest, opts.docId, idField);
            solrRes.nodeId = fp.nodeId;
            solrRes.recallPath = fp.recallPath;
            if (!opts.json) {
                console.log(`  POST body: ${JSON.stringify(solrRes.solrBody)}`);
                console.log(`  Solr URL: ${solrRes.solrUrl}`);
            }
            solrResults.push(solrRes);
            if (!opts.json) {
                if (solrRes.skip) {
                    console.log(`  跳过: ${solrRes.reason}`);
                }
                else if (solrRes.error) {
                    console.log(`  Solr 请求失败: ${solrRes.error}`);
                }
                else if (solrRes.explain) {
                    console.log(`  Solr 响应: HTTP ${solrRes.status}`);
                    if (solrRes.explain.explain) {
                        console.log(`\n  ── Explain 结果 ──`);
                        console.log(JSON.stringify(solrRes.explain.explain, null, 2));
                    }
                    if (solrRes.explain.explainOther) {
                        console.log(`\n  ── ExplainOther（其他分片解释）──`);
                        console.log(JSON.stringify(solrRes.explain.explainOther, null, 2));
                    }
                    if (solrRes.explain.parsedQuery) {
                        console.log(`\n  ── 解析后的查询 ──`);
                        console.log(solrRes.explain.parsedQuery);
                    }
                }
                else {
                    console.log(`  Solr 响应中无 debug 数据`);
                }
            }
        }
        const nebulaPaths = foundPaths.filter((fp) => fp.engine === 'nebula');
        const result = {
            docId: opts.docId, businessType: bt, foundPaths, solrResults,
            nebulaNote: nebulaPaths.length > 0
                ? `${nebulaPaths.length} 路 Nebula 召回，不支持 Solr debug explain 分析`
                : undefined,
        };
        // 保存完整结果到 vbstrat/response/<businessType>/recall-reason/ 目录
        const savedPath = saveRecallReasonResult(result, bt ?? '_unknown', process.cwd());
        if (!opts.json)
            console.log(`\n📄 完整分析结果已保存: ${savedPath}`);
        // JSON 模式也提示保存路径
        if (opts.json)
            result._savedTo = savedPath;
        out(!!opts.json, result, () => {
            if (nebulaPaths.length > 0) {
                console.log(`\n── Nebula 召回（${nebulaPaths.length} 路）──`);
                nebulaPaths.forEach((fp) => {
                    console.log(`  节点 ${fp.nodeId} / ${fp.recallPath}${fp.partitionName ? `（分区 ${fp.partitionName}）` : ''} — Nebula 召回暂不支持 explain 分析`);
                });
            }
            console.log('\n===== 分析完成 =====');
        });
    });
}
