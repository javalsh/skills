import { actuate, parseStrategy, parseStrategyById, listActuatorDomains, saveActuateResponse, makeResponseTimeTag, consumeProdQuota, prodQuotaDenyMessage, } from '../../core/api/index.js';
import { analyzeResponse, hasRecallExceptions, renderDiagnoses } from '../../core/analysis/error-analyzer.js';
import { out, fail, printIndented } from '../shared/utils.js';
function renderActuateResult(res, diagnoses, savedTo) {
    if (res.error)
        return console.error(`错误: ${res.error}`);
    if (res.todo)
        return console.log(`TODO: ${res.todo}`);
    const tag = res.mode === 'actuateByStrategyId' ? `指定策略(机器策略id=${res.strategyId})` : '不指定策略';
    console.log(`调用策略 [${res.businessType}] ${tag}`);
    if (savedTo)
        console.log(`响应已保存: ${savedTo}`);
    console.log(`POST ${res.url}`);
    if (res.dryRun) {
        console.log('— dry-run，未实际请求。将发送的请求体：');
        console.log(printIndented(res.requestBody, 2));
        return;
    }
    console.log(`HTTP ${res.status}${res.ok ? '' : '  ⚠ 异常'}`);
    const s = res.summary;
    if (!s) {
        console.log(JSON.stringify(res.response ?? res.raw, null, 2));
        return;
    }
    console.log(`状态 ${s.state ?? '?'} · 耗时 ${s.elapsed ?? '?'}ms · 命中 totalCount=${s.totalCount ?? '?'}`);
    const DOC_LIMIT = 10;
    const fromTag = s.documentsFrom === 'recall' ? '（输出节点为空，回退展示召回路命中）' : '';
    console.log(`\n── 文档列表（${s.returnedCount} 条）${fromTag} ──`);
    if (s.documents.length === 0) {
        console.log('  （无文档）');
    }
    else {
        const shown = s.documents.slice(0, DOC_LIMIT);
        shown.forEach((d, i) => {
            const props = d.properties ? Object.entries(d.properties)
                .filter(([k, v]) => k !== 'ID' && k !== 'score' && v != null && v !== '')
                .map(([k, v]) => `${k}=${v}`).join(' ') : '';
            console.log(`  ${String(i + 1).padStart(2)}. [${d.source ?? '?'}] score=${d.score ?? '?'} id=${d.id ?? '?'}  ${props}`);
        });
        if (s.documents.length > DOC_LIMIT) {
            console.log(`  … 省略 ${s.documents.length - DOC_LIMIT} 条（完整列表见 --json）`);
        }
    }
    console.log(`\n── 节点结果情况（${s.nodes.length} 个节点${s.exceptionNodeCount ? `，⚠ ${s.exceptionNodeCount} 个有异常` : ''}）──`);
    const STAGE_ORDER = {
        CACHE_READER: 0, RECALL: 1, MERGE: 2, OUTPUT: 3, CACHE_WRITER: 4,
    };
    const dash = (v) => (v != null ? String(v) : '-');
    const groups = new Map();
    for (const n of s.nodes) {
        const t = n.nodeType ?? '?';
        if (!groups.has(t))
            groups.set(t, []);
        groups.get(t).push(n);
    }
    const orderedTypes = [...groups.keys()].sort((a, b) => (STAGE_ORDER[a] ?? 9) - (STAGE_ORDER[b] ?? 9));
    const idW = Math.max(...s.nodes.map((n) => ('#' + (n.nodeId ?? '?')).length));
    const stateW = Math.max(...s.nodes.map((n) => (n.state ?? '-').length));
    const elapW = Math.max(...s.nodes.map((n) => (dash(n.elapsed) + 'ms').length));
    orderedTypes.forEach((t) => {
        const arr = groups.get(t);
        console.log(`  ${t}`);
        arr.forEach((n, i) => {
            const twig = i === arr.length - 1 ? '└' : '├';
            const idCol = ('#' + (n.nodeId ?? '?')).padEnd(idW);
            const stateCol = (n.state ?? '-').padEnd(stateW);
            const elapCol = (dash(n.elapsed) + 'ms').padStart(elapW);
            const parts = (n.partitions && n.partitions.length)
                ? ' 分片[' + n.partitions.map((p) => `${p.name}:${dash(p.recallCount)}`).join(',') + ']' : '';
            const cnt = `found=${dash(n.foundCount)} recall=${dash(n.recallCount)} cutoff=${dash(n.cutoffCount)}`;
            const excTag = n.exception ? `  ⚠ ${n.exception}` : '';
            const emptyTag = n.state === 'EMPTY_RESULT' ? '  ◦ 空结果' : '';
            console.log(`    ${twig} ${idCol}  ${stateCol}  ${elapCol}  ${cnt}${parts}${excTag}${emptyTag}`);
        });
    });
    if (diagnoses.length)
        console.log(renderDiagnoses(diagnoses));
}
export function registerActuateCommand(program) {
    program
        .command('actuate')
        .description('调用/调试策略（actuator）。注意区分：策略ID=数字(显示策略,先编译)；机器策略ID=UUID/hex(actuator 直接用)')
        .option('--business <bt>', 'businessType')
        .option('--strategy <id>', '【策略 ID·数字】自动 get→编译→拿机器策略id→调用')
        .option('--strategy-id <mid>', '【机器策略 ID·UUID/hex】直接当 actuator strategyId')
        .option('--parse-strategy <strategyFile>', '【本地策略文件】先编译拿机器策略id 再调')
        .option('--file <path>', '请求参数文件(yaml/json)')
        .option('--dry-run', '仅回显将发送的请求')
        .option('--env <env>', '调用环境：pre（默认）| prod | both/pre,prod', 'pre')
        .option('--list', '列出全部 businessType → actuator 域名映射')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const envSpec = String(opts.env ?? 'pre').toLowerCase().trim();
        const isBoth = envSpec === 'both' ||
            envSpec.split(',').map((s) => s.trim()).filter(Boolean).sort().join(',') === 'pre,prod';
        const envs = isBoth ? ['pre', 'prod'] : [envSpec === 'prod' ? 'prod' : 'pre'];
        const env = envs[0];
        if (envs.includes('prod') && !opts.dryRun && !opts.list) {
            const c = consumeProdQuota();
            if (!c.ok)
                return fail(!!opts.json, prodQuotaDenyMessage(c.reason));
        }
        if (opts.list) {
            const items = listActuatorDomains({ env });
            return out(!!opts.json, { env, items }, () => {
                console.log(`共 ${items.length} 个 businessType → actuator 域名 [${env}环境]:`);
                items.forEach((it) => console.log(`  ${it.businessType.padEnd(34)} ${it.domain}`));
            });
        }
        let strategyId = opts.strategyId;
        let businessType = opts.business;
        const parseResult = opts.strategy
            ? await (async () => {
                const id = Number(opts.strategy);
                if (!Number.isInteger(id) || id <= 0) {
                    return { _badId: true };
                }
                return parseStrategyById(id);
            })()
            : opts.parseStrategy
                ? await parseStrategy(opts.parseStrategy)
                : undefined;
        if (parseResult?._badId) {
            return fail(!!opts.json, `--strategy 需为正整数策略 id，得到「${opts.strategy}」。机器策略 id 请用 --strategy-id。`);
        }
        if (parseResult) {
            const ps = parseResult;
            if (ps.todo)
                return out(!!opts.json, ps, () => console.log(`TODO: ${ps.todo}`));
            if (!ps.ok || !ps.machineStrategyId) {
                return out(!!opts.json, ps, () => {
                    console.error(`策略编译失败或未拿到机器策略 id: ${ps.error ?? `HTTP ${ps.status}`}`);
                    if (ps.fieldErrors?.length) {
                        console.error('字段校验错误:');
                        ps.fieldErrors.forEach((fe) => console.error(`  ${fe.path}: ${fe.message}`));
                    }
                });
            }
            strategyId = ps.machineStrategyId;
            if (!businessType)
                businessType = ps.businessType;
            if (!opts.json)
                console.log(`策略已编译：机器策略id=${strategyId}（businessType=${businessType ?? '?'}）`);
        }
        const sharedTimeTag = envs.length > 1 ? makeResponseTimeTag() : undefined;
        const results = [];
        for (const e of envs) {
            const res = await actuate({
                businessType,
                strategyId,
                file: opts.file,
                dryRun: !!opts.dryRun,
                env: e,
            });
            let savedTo;
            if (res.ok && !res.dryRun && res.businessType) {
                try {
                    savedTo = saveActuateResponse(res, { env: e, cwd: process.cwd(), timeTag: sharedTimeTag });
                    res.savedTo = savedTo;
                }
                catch { /* 保存失败不影响主流程 */ }
            }
            const diagnoses = res.response && hasRecallExceptions(res.response) ? analyzeResponse(res.response) : [];
            results.push({ env: e, ...res, diagnoses });
            if (!opts.json) {
                if (envs.length > 1)
                    console.log(`\n━━━━━━ [${e}] ━━━━━━`);
                renderActuateResult(res, diagnoses, savedTo);
            }
        }
        if (opts.json) {
            console.log(JSON.stringify(envs.length > 1 ? { envs, results } : results[0], null, 2));
        }
        else if (envs.length > 1) {
            const saved = results.map((r) => r.savedTo).filter(Boolean);
            if (saved.length === 2) {
                console.log(`\n── 两环境响应已落盘（同后缀，前缀 pre/prod 区分）──`);
                saved.forEach((p) => console.log(`  ${p}`));
                console.log(`对比召回语法: vbstrat diff-recall --file1 ${saved[0]} --file2 ${saved[1]}`);
            }
        }
    });
}
