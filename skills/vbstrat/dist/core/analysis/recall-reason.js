/**
 * 召回理由分析：分析某个文档为什么被召回。
 *
 * 工作流：
 * 1. 从 actuator 响应中找到文档所在的召回路和分区
 * 2. 如果是 Solr 召回，构建 Solr debug 查询（去掉 fq，加 ID:docId，加 debug 参数）
 * 3. 请求 Solr 获取 explain 数据
 * 4. 如果 q 为空，跳过 Solr debug 分析
 */
import { getConfig, buildUrl, httpPostJson } from '../api/client.js';
/** Solr query 参数模板，originalRequest 字段覆盖模板默认值 */
const SOLR_PARAMS_TEMPLATE = {
    fl: '*',
    q: '*:*',
    fq: ['*:*'],
    sort: '_update_ desc',
    rq: '',
    rqq: '',
    start: '0',
    rows: '10',
};
/**
 * 从 actuator 响应中查找指定文档 ID 在哪些召回路中被召回。
 */
export function findDocumentInRecall(response, docId) {
    const data = response?.data ?? response;
    const recallNodes = data?.debugger?.nodes?.RECALL;
    if (!Array.isArray(recallNodes))
        return [];
    const results = [];
    for (const node of recallNodes) {
        const nodeId = node?.nodeId;
        const infos = node?.debuggerInfo?.recallDebuggerInfos ?? {};
        for (const [recallPath, info] of Object.entries(infos)) {
            const documents = Array.isArray(info?.documents) ? info.documents : [];
            const found = documents.find((doc) => {
                const docIdFromResp = doc?.id ?? doc?.properties?.ID ?? doc?.properties?.UID;
                return String(docIdFromResp) === String(docId);
            });
            if (found) {
                const engine = detectEngine(info?.originalRequest);
                results.push({
                    nodeId,
                    recallPath,
                    partitionName: info?.partitionName ?? undefined,
                    engine,
                    document: found,
                    originalRequest: info?.originalRequest,
                    q: info?.originalRequest?.q,
                    fq: Array.isArray(info?.originalRequest?.fq) ? info.originalRequest.fq : [],
                });
            }
        }
    }
    return results;
}
/** 推断索引引擎类型 */
export function detectEngine(originalRequest) {
    if (!originalRequest)
        return 'unknown';
    // 字符串：nGQL 以 GO FROM / MATCH / LOOKUP 等关键字开头
    if (typeof originalRequest === 'string') {
        const t = originalRequest.trimStart().toUpperCase();
        if (/^(GO\s+FROM\b|MATCH\s|LOOKUP\s+ON\b|INSERT\s+VERTEX\b|UPDATE\s+VERTEX\b)/.test(t))
            return 'nebula';
        return 'unknown';
    }
    if (typeof originalRequest !== 'object')
        return 'unknown';
    if ('q' in originalRequest || 'fq' in originalRequest)
        return 'solr';
    if ('nGql' in originalRequest || 'nebulaQuery' in originalRequest || 'statements' in originalRequest)
        return 'nebula';
    return 'unknown';
}
/**
 * 构建 Solr debug 查询并请求。
 * 1. 从模板 + originalRequest 构建 params（originalRequest 字段覆盖模板，不存在的字段保留模板默认值）
 * 2. 去掉原有 fq，替换为 ID:docId
 * 3. 添加 debug 参数
 * 4. POST /api/solr/query?sourceName=xxx 发送请求
 */
export async function querySolrDebug(sourceName, originalRequest, docId, idField = 'ID', cwd = process.cwd()) {
    const q = originalRequest?.q;
    // q 为空或 *:* 时跳过
    if (q === undefined || q === null || (typeof q === 'string' && q.trim() === '') || q === '*:*') {
        return { skip: true, reason: 'q 为空或为 *:*，无法进行 Solr debug 分析', nodeId: '', recallPath: '', sourceName };
    }
    // 从模板起步，用 originalRequest 覆盖已有字段
    const params = { ...SOLR_PARAMS_TEMPLATE };
    if (q !== undefined)
        params.q = q;
    if (originalRequest?.fl !== undefined)
        params.fl = originalRequest.fl;
    if (originalRequest?.sort !== undefined)
        params.sort = originalRequest.sort;
    if (originalRequest?.rq !== undefined)
        params.rq = originalRequest.rq;
    if (originalRequest?.rqq !== undefined)
        params.rqq = originalRequest.rqq;
    if (originalRequest?.start !== undefined)
        params.start = originalRequest.start;
    if (originalRequest?.rows !== undefined)
        params.rows = originalRequest.rows;
    // 替换 fq：只保留 ID:docId
    params.fq = [`${idField}:${docId}`];
    // debug 参数
    params.debug = 'results';
    params['debug.explain.structured'] = 'true';
    params.rows = '1';
    params.wt = 'json';
    const body = { params };
    const cfg = getConfig(cwd);
    const url = buildUrl(cfg, '/api/solr/query', { sourceName });
    const res = await httpPostJson(url, body, cfg);
    const raw = res.json;
    // 网关响应可能包装在 data 或 body 下，逐层解包
    const inner = raw?.data ?? raw?.body ?? raw;
    const explain = (res.ok && inner) ? extractExplainSummary(inner) : null;
    return {
        nodeId: '', recallPath: '', sourceName, idField,
        solrBody: body, solrUrl: url,
        status: res.status, ok: res.ok,
        error: res.ok ? undefined : (res.error ?? `HTTP ${res.status}`),
        explain,
        rawResponse: raw,
        solrError: raw?.error, solrSuccess: raw?.success,
    };
}
/**
 * 从 recallNodeSources 配置中获取某业务某节点的 Solr source name。
 */
export function getSolrSourceName(businessType, nodeId, cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    const ns = cfg.recallNodeSources?.[businessType];
    if (!ns)
        return undefined;
    const hit = ns[String(nodeId)];
    if (!hit)
        return undefined;
    return hit.solrServerSource || hit.loadbalancerSource;
}
/**
 * 从 recallNodeSources 配置中获取某业务某节点的 idField。
 */
export function getIdField(businessType, nodeId, cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    const ns = cfg.recallNodeSources?.[businessType];
    if (!ns)
        return 'ID';
    const hit = ns[String(nodeId)];
    return hit?.idField || 'ID';
}
/**
 * 从 explain 响应中提取关键信息供人类阅读。
 */
export function extractExplainSummary(solrResponse) {
    // 网关响应格式：{ code, data: { debug: {...} } }，需要先解包 data
    const inner = solrResponse?.data ?? solrResponse;
    const debug = inner?.debug;
    if (!debug)
        return null;
    return {
        explain: debug?.explain ?? null,
        explainOther: debug?.explainOther ?? null,
        timing: debug?.timing ?? null,
        parsedQuery: debug?.parsedquery ?? null,
        params: debug?.['params'] ?? null,
    };
}
