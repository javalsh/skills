/**
 * 策略部位查询：离线查某策略某部位（fq/q/rerank）里某关键词的条款怎么写，
 * 并把命中条款里引用的 predefined 递归展开成真实写法。
 *
 * 部位映射：fq = 召回 DSL 的 filter，q = query，rerank = 二排。
 * 流程：
 *   1. 读本地 vbstrat/strategies/<businessType>/<id>/strategy.json；没有则远程拉取（连带预定义）。
 *   2. 遍历每个召回节点每条 DSL 的指定部位，递归匹配关键词。
 *   3. 命中条款若引用 predefined，按本地 predefined/ 回查（兼容新旧命名），
 *      本地缺失则回退 metaEndpoints.predefinedGet 远程查询；并递归展开嵌套引用。
 */
import path from 'path';
import * as fs from 'fs';
import { getConfig } from './client.js';
import { getStrategiesRoot } from '../artifact-graph/paths.js';
import { getHumanStrategyDefinition, findStrategyDirById, businessTypeDir } from './strategy.js';
import { getPredefinedDefinition } from './predefined.js';
/** 部位别名归一化 */
const PART_KEYS = {
    fq: 'filter',
    filter: 'filter',
    q: 'query',
    query: 'query',
    rerank: 'rerank',
    二排: 'rerank',
};
export function normalizePart(input) {
    return PART_KEYS[input?.toLowerCase?.() ?? input] ?? PART_KEYS[input] ?? null;
}
/** 同 strategy.ts：保持一致的安全文件名规则 */
function safeFileName(name) {
    return name
        .replace(/[/\\:*?"<>|]/g, '_')
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 180);
}
/** 本地按名字回查 predefined 文件，兼容 <name>.json 与 <categoryId>_<name>.json */
function loadLocalPredefined(predefinedDir, categoryId, name) {
    const safe = safeFileName(name);
    const candidates = [
        path.join(predefinedDir, `${safe}.json`),
        path.join(predefinedDir, `${categoryId}_${safe}.json`),
    ];
    for (const p of candidates) {
        if (fs.existsSync(p)) {
            try {
                return JSON.parse(fs.readFileSync(p, 'utf8'));
            }
            catch {
                return null;
            }
        }
    }
    return null;
}
/**
 * 展开一个 predefined 引用为其真实 query，并递归展开 query 内嵌套的 predefined。
 * @param seen 循环保护：已展开的 categoryId__name 集合
 */
async function expandPredefined(ref, ctx) {
    const key = `${ref.categoryId}__${ref.name}`;
    const base = {
        categoryId: ref.categoryId,
        name: ref.name,
        version: ref.version,
        source: 'missing',
    };
    if (ctx.seen.has(key)) {
        return { ...base, source: 'circular', circular: true };
    }
    ctx.seen.add(key);
    // 1. 本地回查
    let detail = loadLocalPredefined(ctx.predefinedDir, ref.categoryId, ref.name);
    let source = detail ? 'local' : 'missing';
    // 2. 本地缺失 → 远程查询
    if (!detail) {
        const r = await getPredefinedDefinition(ctx.businessType, ref.categoryId, ref.name, {
            cwd: ctx.cwd,
            cfg: ctx.cfg,
        });
        if (r.available && !r.error && r.data != null) {
            detail = r.data;
            source = 'remote';
        }
        else {
            return { ...base, source: 'missing', error: r.error ?? r.todo ?? '本地与远程均未找到' };
        }
    }
    // 3. 递归展开 query 里的嵌套 predefined
    const expandedQuery = await expandNestedRefs(detail?.query, ctx);
    return { ...base, source, query: expandedQuery };
}
/**
 * 深拷贝一段 query 结构，把其中每个 {predefined:{...}} 节点就地替换为
 * { predefined: {...原始引用}, __resolved: <展开详情> }，递归到底。
 */
async function expandNestedRefs(node, ctx) {
    if (Array.isArray(node)) {
        const out = [];
        for (const x of node)
            out.push(await expandNestedRefs(x, ctx));
        return out;
    }
    if (node && typeof node === 'object') {
        if (node.predefined && typeof node.predefined === 'object' && node.predefined.name != null) {
            const p = node.predefined;
            const expansion = await expandPredefined({ categoryId: p.categoryId, name: p.name, version: p.version }, ctx);
            return { predefined: p, __resolved: expansion };
        }
        const out = {};
        for (const k of Object.keys(node))
            out[k] = await expandNestedRefs(node[k], ctx);
        return out;
    }
    return node;
}
/** 判断某条款是否匹配关键词，返回命中原因或 null */
function clauseMatches(node, kw) {
    if (!node || typeof node !== 'object')
        return null;
    if (node.predefined?.name && node.predefined.name.includes(kw)) {
        return `predefined name: ${node.predefined.name}`;
    }
    if (typeof node.fieldName === 'string' && node.fieldName.includes(kw)) {
        return `fieldName: ${node.fieldName}`;
    }
    if (typeof node.description === 'string' && node.description.includes(kw)) {
        return `description: ${node.description}`;
    }
    if (typeof node.name === 'string' && node.name.includes(kw)) {
        return `name: ${node.name}`;
    }
    if (node.expression && typeof node.expression.expression === 'string' && node.expression.expression.includes(kw)) {
        return `expression`;
    }
    if (typeof node.expression === 'string' && node.expression.includes(kw)) {
        return `expression`;
    }
    return null;
}
/** 在某部位结构里递归找所有匹配关键词的条款，记录 path */
function findHitsInPart(part, kw) {
    const hits = [];
    (function walk(node, p) {
        if (Array.isArray(node)) {
            node.forEach((x, i) => walk(x, `${p}[${i}]`));
            return;
        }
        if (node && typeof node === 'object') {
            const reason = clauseMatches(node, kw);
            if (reason)
                hits.push({ path: p || '$', matchedOn: reason, clause: node });
            // 不下钻进 predefined 子对象：里面只有引用元数据（categoryId/name/version/watchId），
            // 不含真实写法，否则会与外层条款重复命中。真实写法由 expansion 展开给出。
            for (const k of Object.keys(node)) {
                if (k === 'predefined')
                    continue;
                walk(node[k], p ? `${p}.${k}` : k);
            }
        }
    })(part, '');
    return hits;
}
/** 取召回节点列表（兼容 humanStrategy.nodes 结构） */
function getRecallNodes(strategyData) {
    const nodes = strategyData?.humanStrategy?.nodes;
    if (!Array.isArray(nodes))
        return [];
    return nodes.filter((n) => n?.configuration?.recallGraphNodeConfiguration?.dslList);
}
/**
 * 查询策略某部位某关键词的条款写法，并展开 predefined。
 */
export async function queryStrategyClause(id, part, keyword, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = getConfig(cwd);
    // 本地按 strategies/<businessType>/<id>/ 查找；--out 优先
    let dir = opts.out
        ? path.resolve(cwd, opts.out)
        : findStrategyDirById(getStrategiesRoot(cwd), id);
    const localStrategy = dir ? path.join(dir, 'strategy.json') : undefined;
    // 默认：查询策略详情前先远程下载更新（保证看到的是最新策略），再读本地。
    // 仅当 --local 且本地存在时才跳过下载直接读本地缓存。
    let strategyData;
    let source;
    if (opts.local && !opts.refresh && localStrategy && fs.existsSync(localStrategy)) {
        try {
            strategyData = JSON.parse(fs.readFileSync(localStrategy, 'utf8'));
            source = 'local';
        }
        catch (e) {
            return { id, part, keyword, available: true, hits: [], error: `本地 strategy.json 解析失败: ${e?.message}` };
        }
    }
    else {
        const fetched = await getHumanStrategyDefinition(id, { out: opts.out, cwd, predefined: true });
        if (fetched.todo)
            return { id, part, keyword, available: false, hits: [], todo: fetched.todo };
        if (fetched.error)
            return { id, part, keyword, available: true, hits: [], error: fetched.error };
        strategyData = fetched.data;
        dir = fetched.dir ?? dir; // 用 get 落盘后的真实目录（含 businessType）
        source = 'remote';
    }
    const businessType = strategyData?.businessType;
    if (!dir)
        dir = path.join(getStrategiesRoot(cwd), businessTypeDir(businessType), String(id));
    const predefinedDir = path.join(dir, 'predefined');
    const recallNodes = getRecallNodes(strategyData);
    const result = {
        id,
        part,
        keyword,
        available: true,
        source,
        businessType,
        dir,
        scannedNodes: recallNodes.length,
        scannedDsls: 0,
        hits: [],
    };
    // 2. 遍历每个召回节点每条 DSL 的指定部位
    const rawHits = [];
    for (const node of recallNodes) {
        const dslList = node.configuration.recallGraphNodeConfiguration.dslList;
        for (let di = 0; di < dslList.length; di++) {
            result.scannedDsls++;
            const dsl = dslList[di];
            const partData = dsl?.[part];
            if (partData == null)
                continue;
            const found = findHitsInPart(partData, keyword);
            for (const h of found) {
                rawHits.push({
                    nodeId: node.nodeId,
                    dslIndex: di,
                    dslName: dsl.name,
                    dslDescription: dsl.description,
                    path: `${part}.${h.path}`,
                    matchedOn: h.matchedOn,
                    clause: h.clause,
                });
            }
        }
    }
    // 3. 命中条款若是 predefined 引用，递归展开（每条 hit 独立 seen 集合）
    for (const hit of rawHits) {
        const p = hit.clause?.predefined;
        if (p && typeof p === 'object' && p.name != null) {
            hit.expansion = await expandPredefined({ categoryId: p.categoryId, name: p.name, version: p.version }, { businessType, predefinedDir, cwd, cfg, seen: new Set() });
        }
    }
    result.hits = rawHits;
    return result;
}
