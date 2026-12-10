/**
 * meta 后台 - 策略补丁详情查询 + 预定义联动/单独下载。
 * getHumanStrategyDefinition: POST {metaServer}/humanStrategyDefinition/getHumanStrategyDefinition
 *   body {"id": <id>}，无需鉴权。返回 {code,data}，拆 data。
 * 落盘结构：
 *   vbstrat/strategies/<businessType>/<id>/
 *     strategy.json                        策略本体
 *     predefined/<name>.json   策略里引用的每个预定义（去重）
 * metaEndpoints.humanStrategyGet 为空时返回 TODO，不伪造。
 */
import path from 'path';
import * as fs from 'fs';
import { getConfig, buildMetaUrl, httpPostJson, httpGet } from './client.js';
import { getStrategiesRoot } from '../artifact-graph/paths.js';
import { getPredefinedDefinition, getPredefinedHistory } from './predefined.js';
import { getOperatorId, setOperatorId } from './operator.js';
import { checkWriteGate } from './identity.js';
import { diffJsonLines } from '../analysis/json-diff.js';
/** 把任意字符串转成安全文件名（保留中文，替换路径/控制字符） */
function safeFileName(name) {
    return name
        .replace(/[/\\:*?"<>|]/g, '_')
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 180);
}
/** businessType 作为目录名；缺失时归入 _unknown，避免落到 strategies 根目录 */
export function businessTypeDir(businessType) {
    const bt = (businessType ?? '').trim();
    return bt ? safeFileName(bt) : '_unknown';
}
/** 上传 reason 末尾统一追加的 AI 生成标记。 */
export const AI_REASON_MARK = '【AI 生成】';
/**
 * 组装上传 reason：本次修改描述 + 「AI 生成」标记。
 * - 描述为空时给出兜底文案（仍标注 AI 生成），不伪造具体改动内容。
 * - 幂等：描述里已含标记则不重复追加（重试/重复上传不会越叠越长）。
 */
export function composeUploadReason(description) {
    const desc = (description ?? '').trim();
    if (desc.includes(AI_REASON_MARK))
        return desc; // 已带标记，原样用
    const base = desc || '策略修改（未提供具体描述）';
    return `${base} ${AI_REASON_MARK}`;
}
/**
 * 拼策略平台 web 控制台超链接 = {strategyConsoleUrl}/{id}。
 * 未配置 strategyConsoleUrl 时返回 undefined（调用方不打印链接）。
 */
export function buildStrategyConsoleUrl(cfg, id) {
    const base = cfg.strategyConsoleUrl?.replace(/\/+$/, '');
    if (!base)
        return undefined;
    return `${base}/${id}`;
}
/**
 * 可点击超链接，按消费场景自适应：
 * - url 为空 → 只返回 label（无链接可拼时不影响展示）。
 * - 真 TTY（用户直接在 iTerm2/VSCode 终端跑）→ ANSI OSC8 转义，终端渲染成可点 label。
 * - 非 TTY（被 AI 当工具结果读取 / 管道 / 重定向 / CI）→ **Markdown 链接 `[label](url)`**。
 *   这是关键：在 Claude Code 等场景 vbstrat 输出被 AI 读取后重新表述，Markdown 链接能被
 *   渲染成可点；若用 `label (url)` 纯文本，AI 整理成表格时常把 url 丢掉只剩 label。
 */
export function terminalLink(url, label) {
    if (!url)
        return label;
    const tty = !!process.stdout.isTTY && process.env.TERM !== 'dumb';
    if (!tty)
        return `[${label}](${url})`;
    const ESC = '\x1b';
    const BEL = '\x07'; // OSC8 用 BEL 结尾，终端兼容性比 ST(ESC\) 更广
    return `${ESC}]8;;${url}${BEL}${label}${ESC}]8;;${BEL}`;
}
/**
 * 把数字策略 id 渲染成指向策略平台的可点击超链接（label = id 本身）。
 * 配置缺失（无 strategyConsoleUrl）时返回纯 id 文本。供 strategy get/upload、baseline list 展示用。
 */
export function strategyIdLink(cfg, id) {
    return terminalLink(buildStrategyConsoleUrl(cfg, id), String(id));
}
/** 递归收集策略里所有 predefined 引用，按 categoryId+name 去重 */
export function collectPredefinedRefs(root) {
    const map = new Map();
    (function walk(x) {
        if (Array.isArray(x)) {
            x.forEach(walk);
        }
        else if (x && typeof x === 'object') {
            if (x.predefined && typeof x.predefined === 'object' && x.predefined.name != null) {
                const p = x.predefined;
                const key = `${p.categoryId}__${p.name}`;
                if (!map.has(key)) {
                    map.set(key, { categoryId: p.categoryId, name: p.name, version: p.version });
                }
            }
            for (const k of Object.keys(x))
                walk(x[k]);
        }
    })(root);
    return [...map.values()];
}
/** 并发执行，限制并发数 */
async function runPool(items, limit, fn) {
    const results = new Array(items.length);
    let next = 0;
    async function worker() {
        while (next < items.length) {
            const i = next++;
            results[i] = await fn(items[i]);
        }
    }
    await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
    return results;
}
/**
 * 扫描策略数据里的 predefined 引用并下载到 <dir>/predefined/。可复用。
 * 递归处理：下载的预定义其 query 里若又引用别的预定义，继续下载，直到没有新引用为止（BFS，带去重 + 循环保护）。
 */
export async function downloadPredefined(strategyData, dir, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const businessType = strategyData?.businessType;
    const firstRefs = collectPredefinedRefs(strategyData);
    if (!businessType || firstRefs.length === 0) {
        return { total: firstRefs.length, ok: 0, failed: 0, maxDepth: 0, fellBackToLatest: 0, results: [] };
    }
    const predefinedDir = path.join(dir, 'predefined');
    fs.mkdirSync(predefinedDir, { recursive: true });
    const concurrency = opts.concurrency ?? 8;
    const seen = new Set(); // categoryId__name 去重，防循环引用
    const results = [];
    let maxDepth = 0;
    // 逐层（BFS）：当前层下载完后，从下载到的 query 里再扫出下一层引用
    let frontier = firstRefs;
    let depth = 0;
    while (frontier.length > 0) {
        // 本层去重：过滤掉已处理过的引用
        const batch = frontier.filter((ref) => {
            const key = `${ref.categoryId}__${ref.name}`;
            if (seen.has(key))
                return false;
            seen.add(key);
            return true;
        });
        if (batch.length === 0)
            break;
        maxDepth = depth;
        const historyEnabled = !!cfg.metaEndpoints?.predefinedHistory;
        const dl = await runPool(batch, concurrency, async (ref) => {
            const wantVer = typeof ref.version === 'number' && ref.version > 0 ? ref.version : undefined;
            let data;
            let error;
            let usedLatest = false;
            // 优先按策略引用的确切版本取（getPredefinedHistory）；未配置历史接口或引用未带版本时按现状取最新版；
            // 引用了确切版本但该版本历史已缺失（code=562）时回退最新版并标注。
            if (historyEnabled && wantVer !== undefined) {
                const h = await getPredefinedHistory(businessType, ref.categoryId, ref.name, wantVer, { cwd, cfg });
                if (h.notFound) {
                    const latest = await getPredefinedDefinition(businessType, ref.categoryId, ref.name, { cwd, cfg });
                    data = latest.data;
                    error = latest.error;
                    usedLatest = true;
                }
                else if (h.error) {
                    error = h.error;
                }
                else {
                    data = h.data;
                }
            }
            else {
                const latest = await getPredefinedDefinition(businessType, ref.categoryId, ref.name, { cwd, cfg });
                data = latest.data;
                error = latest.error ?? latest.todo;
            }
            if (data == null) {
                return {
                    res: { categoryId: ref.categoryId, name: ref.name, ok: false, error: error ?? '无数据', depth, referencedVersion: wantVer },
                    nested: [],
                };
            }
            const file = path.join(predefinedDir, `${safeFileName(ref.name)}.json`);
            fs.writeFileSync(file, JSON.stringify(data, null, 2) + '\n', 'utf8');
            const savedVersion = typeof data?.version === 'number' ? data.version : undefined;
            // 从下载到的预定义里再扫嵌套引用（其 query 字段可能引用别的预定义，且带各自版本）
            const nested = collectPredefinedRefs(data);
            return {
                res: { categoryId: ref.categoryId, name: ref.name, ok: true, savedTo: file, depth, referencedVersion: wantVer, savedVersion, usedLatest },
                nested,
            };
        });
        results.push(...dl.map((d) => d.res));
        // 收集下一层引用（未去重的，下一轮 batch 过滤里再去重）
        frontier = dl.flatMap((d) => d.nested);
        depth += 1;
    }
    return {
        total: results.length,
        ok: results.filter((d) => d.ok).length,
        failed: results.filter((d) => !d.ok).length,
        maxDepth,
        fellBackToLatest: results.filter((d) => d.usedLatest).length,
        results,
    };
}
/**
 * 递归收集策略里所有 rankingGraphNodeConfiguration 节点下 items 的 rankingName。
 * 就近向上找 nodeId（节点对象上的 nodeId 字段），带上以便落盘到 ranking/<nodeId>/。
 * 按 nodeId+rankingName 去重。
 */
export function collectRankingRefs(root) {
    const map = new Map();
    (function walk(x, nodeId) {
        if (Array.isArray(x)) {
            x.forEach((e) => walk(e, nodeId));
            return;
        }
        if (!x || typeof x !== 'object')
            return;
        // 节点对象自带 nodeId 时，向下传递
        const curNodeId = x.nodeId != null ? x.nodeId : nodeId;
        const rc = x.rankingGraphNodeConfiguration;
        if (rc && typeof rc === 'object' && Array.isArray(rc.items)) {
            for (const item of rc.items) {
                const name = item?.rankingName;
                if (typeof name === 'string' && name) {
                    const nid = curNodeId ?? '_unknown';
                    const key = `${nid}__${name}`;
                    if (!map.has(key))
                        map.set(key, { nodeId: nid, rankingName: name });
                }
            }
        }
        for (const k of Object.keys(x))
            walk(x[k], curNodeId);
    })(root, undefined);
    return [...map.values()];
}
/**
 * 扫描策略里的 rankingGraphNodeConfiguration 节点，下载各 rankingName 的 zml ranker 配置到
 * <dir>/ranking/<nodeId>/<rankingName>.json。
 * 下载成功后若 data.config.extractors[] 有 exp，继续下载到
 * <dir>/ranking/<nodeId>/extractors/<exp>.json，URL 拼法相同。
 * 配置缺失（zmlRankerBaseUrl / zmlServiceByBusiness[businessType] 为空）时返回 todo，不伪造下载。
 */
export async function downloadRanking(strategyData, dir, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const businessType = strategyData?.businessType;
    const refs = collectRankingRefs(strategyData);
    if (refs.length === 0) {
        return { total: 0, ok: 0, failed: 0, results: [], extractorTotal: 0, extractorOk: 0, extractorFailed: 0, estimatorTotal: 0, estimatorOk: 0, estimatorFailed: 0, rankerTotal: 0, rankerOk: 0, rankerFailed: 0 };
    }
    const base = cfg.zmlRankerBaseUrl?.replace(/\/+$/, '');
    const estimatorBase = cfg.zmlEstimatorBaseUrl?.replace(/\/+$/, '');
    const service = businessType ? cfg.zmlServiceByBusiness?.[businessType] : undefined;
    if (!base) {
        return { total: refs.length, ok: 0, failed: refs.length, results: [], extractorTotal: 0, extractorOk: 0, extractorFailed: 0, estimatorTotal: 0, estimatorOk: 0, estimatorFailed: 0, rankerTotal: 0, rankerOk: 0, rankerFailed: 0, todo: 'zml ranker 下载基址未配置。请在 config.json 的 zmlRankerBaseUrl 填写后启用。' };
    }
    if (!service) {
        return { total: refs.length, ok: 0, failed: refs.length, results: [], extractorTotal: 0, extractorOk: 0, extractorFailed: 0, estimatorTotal: 0, estimatorOk: 0, estimatorFailed: 0, rankerTotal: 0, rankerOk: 0, rankerFailed: 0, todo: `businessType=${businessType ?? '(空)'} 未在 config.json 的 zmlServiceByBusiness 配置 zml 服务名，无法拼下载 URL。` };
    }
    const rankingDir = path.join(dir, 'ranking');
    const concurrency = opts.concurrency ?? 8;
    /** 递归删除对象中所有值为 null/空对象/空数组 的属性 */
    function removeEmptyValues(obj) {
        if (Array.isArray(obj)) {
            const filtered = obj.map(removeEmptyValues).filter((item) => {
                if (item === null || item === undefined)
                    return false;
                if (typeof item === 'object' && !Array.isArray(item) && Object.keys(item).length === 0)
                    return false;
                if (Array.isArray(item) && item.length === 0)
                    return false;
                return true;
            });
            return filtered.length > 0 ? filtered : undefined;
        }
        if (obj && typeof obj === 'object') {
            const cleaned = {};
            for (const key of Object.keys(obj)) {
                const val = removeEmptyValues(obj[key]);
                if (val === null || val === undefined)
                    continue;
                if (typeof val === 'object' && !Array.isArray(val) && Object.keys(val).length === 0)
                    continue;
                if (Array.isArray(val) && val.length === 0)
                    continue;
                cleaned[key] = val;
            }
            return Object.keys(cleaned).length > 0 ? cleaned : undefined;
        }
        return obj;
    }
    const results = await runPool(refs, concurrency, async (ref) => {
        const url = `${base}/${service}/${ref.rankingName}`;
        const res = await httpGet(url, cfg);
        if (!res.ok) {
            return { nodeId: ref.nodeId, rankingName: ref.rankingName, ok: false, url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
        }
        const body = res.json ?? res.text;
        if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
            return { nodeId: ref.nodeId, rankingName: ref.rankingName, ok: false, url, status: res.status, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
        }
        const nodeDir = path.join(rankingDir, safeFileName(String(ref.nodeId)));
        fs.mkdirSync(nodeDir, { recursive: true });
        const file = path.join(nodeDir, `${safeFileName(ref.rankingName)}.json`);
        // 只保存 data 部分，并删除所有 null/空对象/空数组
        let dataToSave = (body && typeof body === 'object' && 'data' in body) ? body.data : body;
        dataToSave = removeEmptyValues(dataToSave);
        fs.writeFileSync(file, (typeof dataToSave === 'string' ? dataToSave : JSON.stringify(dataToSave, null, 2)) + '\n', 'utf8');
        // 下载 extractors：从 body.data.config.extractors[].exp 收集，去重后并发下载
        const extractorList = [];
        const rawExtractors = body?.data?.config?.extractors;
        if (Array.isArray(rawExtractors)) {
            const seen = new Set();
            for (const e of rawExtractors) {
                if (typeof e?.exp === 'string' && e.exp && !seen.has(e.exp)) {
                    seen.add(e.exp);
                    extractorList.push(e.exp);
                }
            }
        }
        let extractors;
        if (extractorList.length > 0) {
            const extractorDir = path.join(nodeDir, 'extractors');
            fs.mkdirSync(extractorDir, { recursive: true });
            extractors = await runPool(extractorList, concurrency, async (exp) => {
                const expUrl = `${base}/${service}/${exp}`;
                const expRes = await httpGet(expUrl, cfg);
                if (!expRes.ok) {
                    return { exp, ok: false, url: expUrl, status: expRes.status, error: expRes.error ?? `HTTP ${expRes.status}` };
                }
                let expBody = expRes.json ?? expRes.text;
                if (expBody && typeof expBody === 'object' && 'code' in expBody && expBody.code !== 200) {
                    return { exp, ok: false, url: expUrl, status: expRes.status, error: `业务错误 code=${expBody.code}` };
                }
                // extractor 也只保存 data 部分，并删除空值
                expBody = (expBody && typeof expBody === 'object' && 'data' in expBody) ? expBody.data : expBody;
                expBody = removeEmptyValues(expBody);
                const expFile = path.join(extractorDir, `${safeFileName(exp)}.json`);
                fs.writeFileSync(expFile, (typeof expBody === 'string' ? expBody : JSON.stringify(expBody, null, 2)) + '\n', 'utf8');
                return { exp, ok: true, savedTo: expFile, url: expUrl, status: expRes.status };
            });
        }
        // 下载 estimators：从 body.data.config.estimators[].exp 收集，去重后并发下载
        // URL 用 zmlEstimatorBaseUrl（路径无 /ranker/ 段），未配置则跳过不伪造
        const estimatorList = [];
        const rawEstimators = body?.data?.config?.estimators;
        if (Array.isArray(rawEstimators)) {
            const seen = new Set();
            for (const e of rawEstimators) {
                if (typeof e?.exp === 'string' && e.exp && !seen.has(e.exp)) {
                    seen.add(e.exp);
                    estimatorList.push(e.exp);
                }
            }
        }
        let estimators;
        if (estimatorList.length > 0) {
            if (!estimatorBase) {
                // 未配置 estimatorBase：标记 todo，不下载
                estimators = estimatorList.map((exp) => ({
                    exp, ok: false,
                    error: 'zmlEstimatorBaseUrl 未配置，请在 config.json 填写后启用',
                }));
            }
            else {
                const estimatorDir = path.join(nodeDir, 'estimators');
                fs.mkdirSync(estimatorDir, { recursive: true });
                estimators = await runPool(estimatorList, concurrency, async (exp) => {
                    const expUrl = `${estimatorBase}/${service}/${exp}`;
                    const expRes = await httpGet(expUrl, cfg);
                    if (!expRes.ok) {
                        return { exp, ok: false, url: expUrl, status: expRes.status, error: expRes.error ?? `HTTP ${expRes.status}` };
                    }
                    let expBody = expRes.json ?? expRes.text;
                    if (expBody && typeof expBody === 'object' && 'code' in expBody && expBody.code !== 200) {
                        return { exp, ok: false, url: expUrl, status: expRes.status, error: `业务错误 code=${expBody.code}` };
                    }
                    expBody = (expBody && typeof expBody === 'object' && 'data' in expBody) ? expBody.data : expBody;
                    expBody = removeEmptyValues(expBody);
                    const expFile = path.join(estimatorDir, `${safeFileName(exp)}.json`);
                    fs.writeFileSync(expFile, (typeof expBody === 'string' ? expBody : JSON.stringify(expBody, null, 2)) + '\n', 'utf8');
                    return { exp, ok: true, savedTo: expFile, url: expUrl, status: expRes.status };
                });
            }
        }
        // 下载 rankers：从 body.data.config.rankers[].name 收集，去重后并发下载 groovy 代码
        // URL 格式: https://p-zml-console.dev.zhaopin.com/api/udf/groovy/download/adjuster/{rankerName}.groovy
        // 使用 cfg.zmlRankerGroovyBaseUrl 配置（默认 https://p-zml-console.dev.zhaopin.com/api/udf/groovy/download）
        const rankerList = [];
        const rawRankers = body?.data?.config?.rankers;
        if (Array.isArray(rawRankers)) {
            const seen = new Set();
            for (const r of rawRankers) {
                if (typeof r?.name === 'string' && r.name && !seen.has(r.name)) {
                    seen.add(r.name);
                    rankerList.push(r.name);
                }
            }
        }
        let rankers;
        if (rankerList.length > 0) {
            const rankerGroovyBase = cfg.zmlRankerGroovyBaseUrl?.replace(/\/+$/, '');
            if (!rankerGroovyBase) {
                // 未配置 zmlRankerGroovyBaseUrl：标记 todo，不下载
                rankers = rankerList.map((name) => ({
                    name, ok: false,
                    error: 'zmlRankerGroovyBaseUrl 未配置，请在 config.json 填写后启用',
                }));
            }
            else {
                const rankerDir = path.join(nodeDir, 'rankers');
                fs.mkdirSync(rankerDir, { recursive: true });
                rankers = await runPool(rankerList, concurrency, async (name) => {
                    const rankerUrl = `${rankerGroovyBase}/api/udf/groovy/download/adjuster/${name}.groovy`;
                    const rankerRes = await httpGet(rankerUrl, cfg);
                    if (!rankerRes.ok) {
                        return { name, ok: false, url: rankerUrl, status: rankerRes.status, error: rankerRes.error ?? `HTTP ${rankerRes.status}` };
                    }
                    // groovy 代码是纯文本，直接保存
                    const groovyCode = rankerRes.text ?? '';
                    const rankerFile = path.join(rankerDir, `${safeFileName(name)}.groovy`);
                    fs.writeFileSync(rankerFile, groovyCode, 'utf8');
                    return { name, ok: true, savedTo: rankerFile, url: rankerUrl, status: rankerRes.status };
                });
            }
        }
        return { nodeId: ref.nodeId, rankingName: ref.rankingName, ok: true, savedTo: file, url, status: res.status, extractors, estimators, rankers };
    });
    const allExtractors = results.flatMap((r) => r.extractors ?? []);
    const allEstimators = results.flatMap((r) => r.estimators ?? []);
    const allRankers = results.flatMap((r) => r.rankers ?? []);
    return {
        total: results.length,
        ok: results.filter((r) => r.ok).length,
        failed: results.filter((r) => !r.ok).length,
        results,
        extractorTotal: allExtractors.length,
        extractorOk: allExtractors.filter((e) => e.ok).length,
        extractorFailed: allExtractors.filter((e) => !e.ok).length,
        estimatorTotal: allEstimators.length,
        estimatorOk: allEstimators.filter((e) => e.ok).length,
        estimatorFailed: allEstimators.filter((e) => !e.ok).length,
        rankerTotal: allRankers.length,
        rankerOk: allRankers.filter((r) => r.ok).length,
        rankerFailed: allRankers.filter((r) => !r.ok).length,
    };
}
/** 拉取策略本体（拆 data），不落盘。失败时返回 error。 */
async function fetchStrategyData(id, cfg) {
    const endpoint = cfg.metaEndpoints?.humanStrategyGet;
    if (!endpoint) {
        return { todo: '查询补丁策略详情接口未接入。请在 config.json 的 metaEndpoints.humanStrategyGet 填写后启用。' };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { id }, cfg);
    if (!res.ok)
        return { url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { url, status: res.status, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    return { url, status: res.status, data };
}
/**
 * 查询补丁策略详情并保存到本地，默认联动下载其引用的所有预定义。
 * @param id 显示策略 ID
 * @param opts.out 自定义策略目录；默认 vbstrat/strategies/<businessType>/<id>/
 * @param opts.predefined 是否下载预定义（默认 true）
 * @param opts.concurrency 预定义下载并发（默认 8）
 */
export async function getHumanStrategyDefinition(id, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = getConfig(cwd);
    const fetched = await fetchStrategyData(id, cfg);
    if (fetched.todo)
        return { id, available: false, todo: fetched.todo };
    if (fetched.error) {
        return { id, available: true, url: fetched.url, status: fetched.status, error: fetched.error };
    }
    const data = fetched.data;
    // 落盘目录：默认 strategies/<businessType>/<id>/，--out 指定则用作策略目录
    const dir = opts.out
        ? path.resolve(cwd, opts.out)
        : path.join(getStrategiesRoot(cwd), businessTypeDir(data?.businessType), String(id));
    fs.mkdirSync(dir, { recursive: true });
    const savedTo = path.join(dir, 'strategy.json');
    fs.writeFileSync(savedTo, (typeof data === 'string' ? data : JSON.stringify(data, null, 2)) + '\n', 'utf8');
    const result = {
        id,
        available: true,
        url: fetched.url,
        status: fetched.status,
        data,
        dir,
        savedTo,
        consoleUrl: buildStrategyConsoleUrl(cfg, id),
    };
    if (opts.ranking !== false) {
        result.ranking = await downloadRanking(data, dir, { cwd, cfg, concurrency: opts.concurrency });
    }
    if (opts.predefined === false)
        return result;
    result.predefined = await downloadPredefined(data, dir, { cwd, cfg, concurrency: opts.concurrency });
    return result;
}
/**
 * 单独下载某策略的所有预定义。
 * 优先读本地 <dir>/strategy.json（避免重复拉大策略）；本地没有或 refresh 时远程拉取。
 * @param id 显示策略 ID
 * @param opts.out 策略目录；默认 vbstrat/strategies/<businessType>/<id>/
 * @param opts.refresh 强制远程重新拉取策略
 */
export async function downloadPredefinedById(id, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = getConfig(cwd);
    const root = getStrategiesRoot(cwd);
    // 解析策略目录：--out 优先；否则在 strategies/<businessType>/<id>/ 里按 id 查找已下载的目录。
    let dir = opts.out ? path.resolve(cwd, opts.out) : findStrategyDirById(root, id);
    let data;
    let source;
    const localStrategy = dir ? path.join(dir, 'strategy.json') : undefined;
    if (!opts.refresh && localStrategy && fs.existsSync(localStrategy)) {
        try {
            data = JSON.parse(fs.readFileSync(localStrategy, 'utf8'));
            source = 'local';
        }
        catch (e) {
            return { id, available: true, dir, error: `本地 strategy.json 解析失败: ${e?.message}` };
        }
    }
    else {
        const fetched = await fetchStrategyData(id, cfg);
        if (fetched.todo)
            return { id, available: false, todo: fetched.todo };
        if (fetched.error)
            return { id, available: true, dir, error: fetched.error };
        data = fetched.data;
        source = 'remote';
        // 远程拿到 businessType 后才能定目录（--out 时仍用 --out）
        if (!opts.out)
            dir = path.join(root, businessTypeDir(data?.businessType), String(id));
    }
    if (!dir)
        dir = path.join(root, businessTypeDir(data?.businessType), String(id));
    fs.mkdirSync(dir, { recursive: true });
    const predefined = await downloadPredefined(data, dir, { cwd, cfg, concurrency: opts.concurrency });
    return { id, available: true, dir, source, businessType: data?.businessType, predefined };
}
/**
 * 审计某策略引用的所有预定义的版本差异（引用版 V 总是落盘到 predefined/，与 strategy get 同一落点）。
 * 对比对象由 opts.vs 二选一指定：
 *  - vs='prev'：引用版 V vs 上一版 V-1，下载 V-1 到 predefined_old/（V=1 无上一版则跳过）；不碰 predefined_new/。
 *  - vs='latest'：引用版 V vs 最新版 L（getPredefinedDefinition），仅当 L≠V 时落盘到 predefined_new/
 *      并对比（陈旧检测 stale=L>V 且内容有差异）；L=V 既不保存也不比；不碰 predefined_old/。
 *  - 汇总报告写 predefined-version-diff.json。
 * 策略加载：本地优先，--refresh 或本地缺失时远程拉取（与 downloadPredefinedById 同构）。
 */
export async function auditPredefinedVersions(id, opts) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = getConfig(cwd);
    const root = getStrategiesRoot(cwd);
    if (!cfg.metaEndpoints?.predefinedHistory) {
        return {
            id,
            available: false,
            todo: '查询预定义历史接口未接入。请在 config.json 的 metaEndpoints.predefinedHistory 填写后启用。',
        };
    }
    // 解析策略目录 + 加载策略（本地优先/远程），逻辑同 downloadPredefinedById
    let dir = opts.out ? path.resolve(cwd, opts.out) : findStrategyDirById(root, id);
    let data;
    let source;
    const localStrategy = dir ? path.join(dir, 'strategy.json') : undefined;
    if (!opts.refresh && localStrategy && fs.existsSync(localStrategy)) {
        try {
            data = JSON.parse(fs.readFileSync(localStrategy, 'utf8'));
            source = 'local';
        }
        catch (e) {
            return { id, available: true, dir, error: `本地 strategy.json 解析失败: ${e?.message}` };
        }
    }
    else {
        const fetched = await fetchStrategyData(id, cfg);
        if (fetched.todo)
            return { id, available: false, todo: fetched.todo };
        if (fetched.error)
            return { id, available: true, dir, error: fetched.error };
        data = fetched.data;
        source = 'remote';
        if (!opts.out)
            dir = path.join(root, businessTypeDir(data?.businessType), String(id));
    }
    if (!dir)
        dir = path.join(root, businessTypeDir(data?.businessType), String(id));
    const businessType = data?.businessType;
    const refs = collectPredefinedRefs(data);
    if (!businessType || refs.length === 0) {
        return {
            id,
            available: true,
            dir,
            source,
            businessType,
            vs: opts.vs,
            stats: { total: refs.length, failed: 0 },
            items: [],
        };
    }
    const predefinedDir = path.join(dir, 'predefined');
    const oldDir = path.join(dir, 'predefined_old');
    const newDir = path.join(dir, 'predefined_new');
    const concurrency = opts.concurrency ?? 8;
    // 对比以预定义 query 为准，剔除 query 内各层的 version/watchId（引用锚点/标识，非逻辑变化）
    const ignoreKeys = ['version', 'watchId'];
    const items = await runPool(refs, concurrency, async (ref) => {
        const V = typeof ref.version === 'number' && ref.version > 0 ? ref.version : 1;
        const item = {
            categoryId: ref.categoryId,
            name: ref.name,
            referencedVersion: V,
            changedVsPrev: false,
            changedVsLatest: false,
            stale: false,
        };
        const notes = [];
        // 引用版 V 内容
        const referenced = await getPredefinedHistory(businessType, ref.categoryId, ref.name, V, { cwd, cfg });
        if (referenced.error)
            notes.push(`引用版 v${V} 取失败：${referenced.error}`);
        else if (referenced.notFound)
            notes.push(`引用版 v${V} 历史不存在`);
        const refQuery = referenced.data?.query;
        // 引用版 V 落盘到 predefined/（与 strategy get 一致的落点，使三目录对照自洽）
        if (referenced.data) {
            try {
                fs.mkdirSync(predefinedDir, { recursive: true });
                const file = path.join(predefinedDir, `${safeFileName(ref.name)}.json`);
                fs.writeFileSync(file, JSON.stringify(referenced.data, null, 2) + '\n', 'utf8');
                item.refSavedTo = file;
            }
            catch (e) {
                notes.push(`引用版落盘失败：${e?.message ?? e}`);
            }
        }
        // ① vs 前一版 V-1：下载到 predefined_old/ 并对比（V=1 无上一版，跳过；仅 vs=prev 模式）
        if (opts.vs === 'prev' && V > 1) {
            item.prevVersion = V - 1;
            const previous = await getPredefinedHistory(businessType, ref.categoryId, ref.name, V - 1, { cwd, cfg });
            if (previous.error)
                notes.push(`上一版 v${V - 1} 取失败：${previous.error}`);
            else if (previous.notFound)
                notes.push(`上一版 v${V - 1} 历史不存在`);
            else if (previous.data) {
                try {
                    fs.mkdirSync(oldDir, { recursive: true });
                    const file = path.join(oldDir, `${safeFileName(ref.name)}.json`);
                    fs.writeFileSync(file, JSON.stringify(previous.data, null, 2) + '\n', 'utf8');
                    item.prevSavedTo = file;
                }
                catch (e) {
                    notes.push(`上一版落盘失败：${e?.message ?? e}`);
                }
                // 引用版 vs 上一版
                if (refQuery !== undefined) {
                    const d = diffJsonLines(previous.data.query, refQuery, { ignoreKeys });
                    item.changedVsPrev = !d.same;
                    if (!d.same)
                        item.vsPrevDiff = d.text;
                }
            }
        }
        // ② vs 最新版 L（getPredefinedDefinition 忽略 version，返回最新完整内容；仅 vs=latest 模式）
        if (opts.vs === 'latest') {
            const latest = await getPredefinedDefinition(businessType, ref.categoryId, ref.name, { cwd, cfg });
            if (latest.error)
                notes.push(`最新版取失败：${latest.error}`);
            const latestVer = typeof latest.data?.version === 'number' ? latest.data.version : undefined;
            item.latestVersion = latestVer;
            if (latestVer !== undefined && latest.data) {
                if (latestVer === V) {
                    // 与引用版同一版本：不保存也无需比
                    item.changedVsLatest = false;
                }
                else {
                    // 版本不同才落盘 predefined_new/ 并对比
                    try {
                        fs.mkdirSync(newDir, { recursive: true });
                        const file = path.join(newDir, `${safeFileName(ref.name)}.json`);
                        fs.writeFileSync(file, JSON.stringify(latest.data, null, 2) + '\n', 'utf8');
                        item.latestSavedTo = file;
                    }
                    catch (e) {
                        notes.push(`最新版落盘失败：${e?.message ?? e}`);
                    }
                    if (refQuery !== undefined) {
                        const d = diffJsonLines(refQuery, latest.data.query, { ignoreKeys });
                        item.changedVsLatest = !d.same;
                        if (!d.same)
                            item.vsLatestDiff = d.text;
                        item.stale = latestVer > V && !d.same;
                    }
                }
            }
        }
        if (notes.length > 0)
            item.note = notes.join('；');
        return item;
    });
    // 排序：有差异（陈旧优先）> 其余；同组按 name
    items.sort((a, b) => {
        const rank = opts.vs === 'prev'
            ? (x) => (x.changedVsPrev ? 0 : 1)
            : (x) => (x.stale ? 0 : x.changedVsLatest ? 1 : 2);
        return rank(a) - rank(b) || String(a.name).localeCompare(String(b.name));
    });
    const stats = opts.vs === 'prev'
        ? {
            total: items.length,
            comparablePrev: items.filter((i) => i.prevVersion !== undefined && i.prevSavedTo).length,
            changedVsPrev: items.filter((i) => i.changedVsPrev).length,
            failed: items.filter((i) => i.note && !i.prevSavedTo).length,
        }
        : {
            total: items.length,
            comparableLatest: items.filter((i) => i.latestVersion !== undefined).length,
            changedVsLatest: items.filter((i) => i.changedVsLatest).length,
            stale: items.filter((i) => i.stale).length,
            failed: items.filter((i) => i.note && i.latestVersion === undefined).length,
        };
    const reportFile = path.join(dir, 'predefined-version-diff.json');
    fs.writeFileSync(reportFile, JSON.stringify({ id, businessType, vs: opts.vs, generatedAt: new Date().toISOString(), stats, items }, null, 2) + '\n', 'utf8');
    return {
        id,
        available: true,
        dir,
        source,
        businessType,
        vs: opts.vs,
        predefinedDir: items.some((i) => i.refSavedTo) ? predefinedDir : undefined,
        oldDir: opts.vs === 'prev' && items.some((i) => i.prevSavedTo) ? oldDir : undefined,
        newDir: opts.vs === 'latest' && items.some((i) => i.latestSavedTo) ? newDir : undefined,
        reportFile,
        stats,
        items,
    };
}
/** 在 strategies/<businessType>/<id>/ 结构里按 id 查找已存在的策略目录；找不到返回 undefined */
export function findStrategyDirById(root, id) {
    if (!fs.existsSync(root))
        return undefined;
    const idStr = String(id);
    for (const bt of fs.readdirSync(root)) {
        const candidate = path.join(root, bt, idStr);
        if (fs.existsSync(path.join(candidate, 'strategy.json')))
            return candidate;
    }
    return undefined;
}
/**
 * 从上传接口的报错里提炼可读诊断 + 可能原因建议。供 CLI/agent 直接转述给用户，避免"发现报错就不知所措"。
 * 平台校验错误形态：{code:400, message, data: "<JSON字符串>"}，data 解析后是 {items:[{path,message}]}。
 * 优先解析字段级 items 作为主诊断；再按关键词补充原因建议。
 */
function analyzeUploadError(args) {
    const { kind, httpStatus, bizCode, rawBody } = args;
    // 提取平台 message
    let message;
    if (rawBody && typeof rawBody === 'object') {
        message = rawBody.message ?? rawBody.msg ?? rawBody.error ?? rawBody.errorMessage ?? rawBody.errMsg;
    }
    else if (typeof rawBody === 'string') {
        message = rawBody.slice(0, 500);
    }
    // 解析字段级校验错误：data 可能是 JSON 字符串 {items:[{path,message}]}，也可能直接是对象
    let fieldErrors;
    const dataRaw = rawBody && typeof rawBody === 'object' ? rawBody.data : undefined;
    let dataObj = dataRaw;
    if (typeof dataRaw === 'string') {
        try {
            dataObj = JSON.parse(dataRaw);
        }
        catch {
            /* 不是 JSON 就算了 */
        }
    }
    const items = Array.isArray(dataObj?.items) ? dataObj.items : Array.isArray(dataObj) ? dataObj : undefined;
    if (items) {
        fieldErrors = items
            .filter((it) => it && (it.path || it.message))
            .map((it) => ({ path: String(it.path ?? '?'), message: String(it.message ?? '') }));
        if (fieldErrors && fieldErrors.length === 0)
            fieldErrors = undefined;
    }
    const hints = [];
    // 字段级错误优先：逐条给可执行建议
    if (fieldErrors?.length) {
        const paths = fieldErrors.map((f) => f.path.toLowerCase()).join(' ');
        if (paths.includes('operatorid')) {
            hints.push('operatorId 校验失败：本命令会强制注入 operatorId，若仍报错检查 vbstrat operator get 的值是否为有效正整数用户ID。');
        }
        if (paths.includes('nodes') || paths.includes('humanstrategy')) {
            hints.push('humanStrategy.nodes 相关：策略节点不能为空/不合法，确认本地已加好召回节点（dslList 非空、形态正确）。');
        }
        if (paths.includes('version')) {
            hints.push('version 相关：接口要求带版本号。确认本地 strategy.json 里有 version 字段（一般 strategy get 拉下来就有；新建/精简的策略可能缺）。');
        }
        if (paths.includes('description') || paths.includes('title')) {
            hints.push('description/title 不能为空：补上策略的标题/描述字段。');
        }
        hints.push('以上字段错误来自平台校验，逐条对照本地 strategy.json 修正后重试（--dry-run 可回显将发送的请求体）。');
        return { kind, httpStatus, bizCode, message, fieldErrors, hints };
    }
    // 无字段级错误时，退回关键词匹配
    const text = `${message ?? ''} ${JSON.stringify(rawBody ?? '')}`.toLowerCase();
    if (text.includes('operatorid') || text.includes('操作人')) {
        hints.push('operatorId 相关：确认请求体已带 "operatorId"（本命令会强制注入），且为有效正整数用户ID。vbstrat operator set --id <你的ID> 可改上下文。');
    }
    if (text.includes('conflict') || text.includes('版本冲突') || text.includes('已被修改') || text.includes('过期')) {
        hints.push('疑似版本冲突：本地版本可能落后。先 vbstrat strategy get --id <id> --refresh 拉最新再改再传。');
    }
    if (kind === 'http' && httpStatus === 404) {
        hints.push('404：检查 config.json 的 metaServer + metaEndpoints.humanStrategyUpdate 路径是否正确。');
    }
    if (kind === 'http' && (httpStatus === 401 || httpStatus === 403)) {
        hints.push('鉴权问题：该接口走 meta 域无鉴权头，若返回 401/403 需确认网关策略或环境是否变更。');
    }
    if (kind === 'network') {
        hints.push('网络/连接失败：确认能访问 metaServer（pre 环境），或稍后重试。');
    }
    if (hints.length === 0) {
        hints.push('未匹配到已知原因。请把上面的平台 message / response 原文反馈给用户，并对照请求体（--dry-run 可回显）排查；不要直接放弃。');
    }
    return { kind, httpStatus, bizCode, message, fieldErrors, hints };
}
/**
 * 上传/更新本地改好的显示策略（含 meta dsl）到平台。
 * 读 vbstrat/strategies/<businessType>/<id>/strategy.json，整个对象 + operatorId 发给 updateHumanStrategyDefinition。
 * 这是写操作：dryRun=true 时只回显请求体不调接口；metaEndpoints.humanStrategyUpdate 为空时返回 TODO，不伪造成功。
 * operatorId 处理：显式传入则用之并写入上下文；不传则从上下文读取（无则用默认 13013831）。强制以字符串塞进 strategy 对象（覆盖文件里可能存在的旧值）。
 * 上传成功后用接口返回的 data 覆盖本地 strategy.json（savedBack=true），保持本地与平台一致。
 * 报错时带回 response 原文 + errorDetail（诊断与建议），供转述给用户。
 * @param id 显示策略 ID
 * @param opts.operatorId 操作人ID（不传则从上下文取）
 * @param opts.dryRun 只回显请求体不实际上传
 * @param opts.file 自定义策略文件路径（默认按 id 查找）
 */
export async function uploadHumanStrategyDefinition(id, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = getConfig(cwd);
    const consoleUrl = buildStrategyConsoleUrl(cfg, id);
    // operatorId：显式传入 → 用之并持久化到上下文；否则按链解析（context → config → 默认）
    let operatorId;
    let operatorSource;
    if (opts.operatorId != null && String(opts.operatorId).trim() !== '') {
        operatorId = String(opts.operatorId);
        operatorSource = 'arg';
        setOperatorId(operatorId, cwd);
    }
    else {
        const ctx = getOperatorId(cwd);
        operatorId = ctx.operatorId;
        operatorSource = ctx.source;
    }
    // 定位本地策略文件
    const localFile = opts.file != null
        ? path.resolve(cwd, opts.file)
        : (() => {
            const dir = findStrategyDirById(getStrategiesRoot(cwd), id);
            return dir ? path.join(dir, 'strategy.json') : undefined;
        })();
    if (!localFile || !fs.existsSync(localFile)) {
        return {
            id,
            available: true,
            operatorId,
            operatorSource,
            error: `本地未找到策略 ${id} 的 strategy.json。请先 vbstrat strategy get --id ${id} 拉取并在本地修改。`,
        };
    }
    let strategy;
    try {
        strategy = JSON.parse(fs.readFileSync(localFile, 'utf8'));
    }
    catch (e) {
        return { id, available: true, localFile, operatorId, operatorSource, error: `本地 strategy.json 解析失败: ${e?.message}` };
    }
    // 请求体：回传整个策略对象，并【强制】注入 operatorId（字符串形态 "operatorId":"13013831"）。
    // 放在 spread 之后，确保覆盖文件里可能存在的旧 operatorId —— 缺了它接口会报错。
    // reason：本次修改描述 + 「AI 生成」标记，覆盖文件里的旧 reason。
    const reason = composeUploadReason(opts.reason);
    const requestBody = { ...strategy, operatorId, reason };
    if (opts.dryRun) {
        return { id, available: true, localFile, operatorId, operatorSource, dryRun: true, requestBody, reason, consoleUrl };
    }
    // 写门槛（dry-run 已豁免）：未确认 ERP 或缺真实凭据时拒绝，不发请求。
    const gate = checkWriteGate({ cwd });
    if (!gate.allowed) {
        return {
            id,
            available: true,
            localFile,
            operatorId,
            operatorSource,
            requestBody,
            gateBlocked: true,
            gateReasons: gate.reasons,
        };
    }
    const endpoint = cfg.metaEndpoints?.humanStrategyUpdate;
    if (!endpoint) {
        return {
            id,
            available: false,
            localFile,
            operatorId,
            operatorSource,
            todo: '上传策略接口未接入。请在 config.json 的 metaEndpoints.humanStrategyUpdate 填写后启用。当前策略已在本地改好，待接口就绪即可上传。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, requestBody, cfg);
    if (!res.ok) {
        // 网络层失败（status=0）或 HTTP 非 2xx
        const kind = res.status === 0 ? 'network' : 'http';
        const detail = analyzeUploadError({ kind, httpStatus: res.status, rawBody: res.json ?? res.text });
        return {
            id,
            available: true,
            url,
            status: res.status,
            localFile,
            operatorId,
            operatorSource,
            requestBody,
            response: res.json ?? res.text,
            error: res.error ?? `HTTP ${res.status}${detail.message ? ` ${detail.message}` : ''}`,
            errorDetail: detail,
        };
    }
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        const detail = analyzeUploadError({ kind: 'business', bizCode: body.code, rawBody: body });
        return {
            id,
            available: true,
            url,
            status: res.status,
            localFile,
            operatorId,
            operatorSource,
            requestBody,
            response: body,
            error: `业务错误 code=${body.code}${detail.message ? ` ${detail.message}` : ''}`,
            errorDetail: detail,
        };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    // 上传成功：用接口返回的 data（最新策略，含新 version 等）覆盖本地 strategy.json，保持本地与平台一致
    let savedBack = false;
    if (data != null && typeof data === 'object') {
        try {
            fs.writeFileSync(localFile, JSON.stringify(data, null, 2) + '\n', 'utf8');
            savedBack = true;
        }
        catch {
            /* 写回失败不影响上传成功的结论，savedBack 保持 false */
        }
    }
    return { id, available: true, url, status: res.status, localFile, operatorId, operatorSource, data, savedBack, reason, consoleUrl };
}
/**
 * 从 createHumanStrategyDefinition 返回体里提取新建策略 id。
 * 平台返回结构未真机核实，防御性按常见字段依次尝试：data 直接是数字 / data.id /
 * data.humanStrategyVersionId.id / data.humanStrategyId。取不到返回 undefined。
 */
function extractCreatedStrategyId(data) {
    if (data == null)
        return undefined;
    if (typeof data === 'number')
        return data;
    if (typeof data === 'object') {
        const cands = [data.id, data.humanStrategyVersionId?.id, data.humanStrategyId, data.strategyId];
        for (const c of cands) {
            if (c != null && /^\d+$/.test(String(c)))
                return Number(c);
        }
    }
    return undefined;
}
/**
 * 创建空补丁策略：调 createHumanStrategyDefinition 在平台建一个只含 nodeId=100(policyType:NULL)
 * 输出节点的空策略，建成后按返回 id 自动 strategy get 下到 strategies/<bt>/<id>/。
 * 这是写操作：dryRun=true 只回显请求体不调接口；endpoint 为空时返回 TODO，不伪造。
 * operatorId 从登录身份解析链取，强制以数字塞进请求体（对齐平台样例的数字形态）。
 * title/description/reason/businessType 由调用方(CLI)确保已从用户澄清。
 *
 * @param opts.businessType 业务类型（必填，如 HOT_WORD）
 * @param opts.title/description/reason 补丁标题/描述/原因（均须用户澄清）
 * @param opts.dryRun 只回显请求体不实际创建
 * @param opts.download 建成后是否自动下载（默认 true）
 */
export async function createEmptyHumanStrategy(opts) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = getConfig(cwd);
    // operatorId：从登录身份解析链取（加密身份 state / operator.json 覆盖）
    const { operatorId, source: operatorSource } = getOperatorId(cwd);
    const requestBody = {
        businessType: opts.businessType,
        title: opts.title,
        description: opts.description,
        reason: opts.reason,
        // 平台样例里 operatorId 是数字；转 Number 塞入
        operatorId: /^\d+$/.test(operatorId) ? Number(operatorId) : operatorId,
        humanStrategy: {
            nodes: [{ nodeId: 100, policyType: 'NULL' }],
        },
    };
    if (opts.dryRun) {
        return { dryRun: true, requestBody, operatorId, operatorSource };
    }
    // 写门槛（dry-run 已豁免）
    const gate = checkWriteGate({ cwd });
    if (!gate.allowed) {
        return { gateBlocked: true, gateReasons: gate.reasons, requestBody, operatorId, operatorSource };
    }
    const endpoint = cfg.metaEndpoints?.humanStrategyCreate;
    if (!endpoint) {
        return {
            todo: '创建策略接口未接入。请在 config.json 的 metaEndpoints.humanStrategyCreate 填写后启用。',
            requestBody,
            operatorId,
            operatorSource,
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, requestBody, cfg);
    if (!res.ok) {
        return {
            url,
            status: res.status,
            requestBody,
            operatorId,
            operatorSource,
            response: res.json ?? res.text,
            error: res.error ?? `HTTP ${res.status}`,
        };
    }
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return {
            url,
            status: res.status,
            requestBody,
            operatorId,
            operatorSource,
            response: body,
            error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}`,
        };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    const newId = extractCreatedStrategyId(data);
    const result = {
        url,
        status: res.status,
        requestBody,
        operatorId,
        operatorSource,
        response: body,
        id: newId,
        businessType: opts.businessType,
    };
    if (newId == null) {
        // 建成但没从返回体认出 id：如实带回原文，不下载、不臆造
        result.error = '创建请求成功，但未能从返回体识别新策略 id（返回字段可能与预期不同）。请查看 response 原文，手动 vbstrat strategy get --id <id> 下载。';
        return result;
    }
    result.consoleUrl = buildStrategyConsoleUrl(cfg, newId);
    if (opts.download === false)
        return result;
    // 复用 strategy get 下到 strategies/<bt>/<id>/（含预定义，空补丁通常无引用）
    const dl = await getHumanStrategyDefinition(newId, { cwd });
    result.download = dl;
    result.savedTo = dl.savedTo;
    return result;
}
/** 生成补丁名用的时间戳（YYYYMMDD-HHmm，本地时区） */
function patchTimestamp(d = new Date()) {
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`;
}
/**
 * 基于某基线策略创建补丁：调 createHumanStrategyPatch。
 * 流程：① 先下载源策略（取 businessType / 最新 version / title）→ ② 自动拼
 * title（源title + "补丁策略" + 时间戳）、description（基于源策略创建的说明）→
 * ③ 强制注入 operatorId + 写门槛 → ④ POST createHumanStrategyPatch → ⑤ 按返回 id 下载新策略。
 * 这是写操作：dryRun=true 需要先下载源策略拿 version/title 才能拼请求体，故 dry-run 也会读源策略（只读）。
 * endpoint 为空时返回 TODO，不伪造。
 *
 * @param opts.sourceId 源基线策略 id（必填，用户须提供）
 * @param opts.reason 创建原因（用户澄清；缺省用默认）
 * @param opts.dryRun 只回显请求体不实际创建
 * @param opts.download 建成后是否自动下载（默认 true）
 */
export async function createPatchFromBaseline(opts) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = getConfig(cwd);
    // ① 下载源策略：拿 businessType / 最新 version / title（也落盘到本地供参考）
    const src = await getHumanStrategyDefinition(opts.sourceId, { cwd });
    if (src.todo)
        return { todo: src.todo, sourceId: opts.sourceId };
    if (src.error) {
        return { sourceId: opts.sourceId, error: `下载源策略 ${opts.sourceId} 失败: ${src.error}` };
    }
    const srcData = src.data ?? {};
    const businessType = srcData.businessType;
    const sourceVersion = typeof srcData.version === 'number' ? srcData.version : undefined;
    const sourceTitle = srcData.title ?? `策略${opts.sourceId}`;
    if (!businessType) {
        return {
            sourceId: opts.sourceId,
            sourceVersion,
            sourceTitle,
            sourceSavedTo: src.savedTo,
            error: `源策略 ${opts.sourceId} 未读到 businessType，无法创建补丁。`,
        };
    }
    if (sourceVersion == null) {
        return {
            sourceId: opts.sourceId,
            sourceTitle,
            sourceSavedTo: src.savedTo,
            error: `源策略 ${opts.sourceId} 未读到 version，无法创建补丁。`,
        };
    }
    // ② title / description：用户指定则用用户的，否则自动生成
    const title = opts.title && opts.title.trim() !== ''
        ? opts.title.trim()
        : `${sourceTitle}-补丁策略-${patchTimestamp()}`;
    const description = opts.description && opts.description.trim() !== ''
        ? opts.description.trim()
        : `基于基线策略「${sourceTitle}」(id=${opts.sourceId}, version=${sourceVersion}) 创建的补丁`;
    const reason = opts.reason && opts.reason.trim() !== '' ? opts.reason : '基于基线策略创建补丁';
    // ③ operatorId：从登录身份解析链取，强制数字塞入
    const { operatorId, source: operatorSource } = getOperatorId(cwd);
    const requestBody = {
        businessType,
        title,
        description,
        reason,
        operatorId: /^\d+$/.test(operatorId) ? Number(operatorId) : operatorId,
        sourceHumanStrategyId: opts.sourceId,
        sourceHumanStrategyVersion: sourceVersion,
    };
    const base = {
        sourceId: opts.sourceId,
        sourceVersion,
        sourceTitle,
        sourceSavedTo: src.savedTo,
        businessType,
        requestBody,
        operatorId,
        operatorSource,
    };
    if (opts.dryRun) {
        return { ...base, dryRun: true };
    }
    // 写门槛
    const gate = checkWriteGate({ cwd });
    if (!gate.allowed) {
        return { ...base, gateBlocked: true, gateReasons: gate.reasons };
    }
    const endpoint = cfg.metaEndpoints?.humanStrategyCreatePatch;
    if (!endpoint) {
        return {
            ...base,
            todo: '基于基线创建补丁接口未接入。请在 config.json 的 metaEndpoints.humanStrategyCreatePatch 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, requestBody, cfg);
    if (!res.ok) {
        return { ...base, url, status: res.status, response: res.json ?? res.text, error: res.error ?? `HTTP ${res.status}` };
    }
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return {
            ...base,
            url,
            status: res.status,
            response: body,
            error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}`,
        };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    const newId = extractCreatedStrategyId(data);
    const result = { ...base, url, status: res.status, response: body, id: newId };
    if (newId == null) {
        result.error = '创建请求成功，但未能从返回体识别新策略 id（返回字段可能与预期不同）。请查看 response 原文，手动 vbstrat strategy get --id <id> 下载。';
        return result;
    }
    result.consoleUrl = buildStrategyConsoleUrl(cfg, newId);
    if (opts.download === false)
        return result;
    const dl = await getHumanStrategyDefinition(newId, { cwd });
    result.download = dl;
    result.savedTo = dl.savedTo;
    return result;
}
