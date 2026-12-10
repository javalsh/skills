/**
 * meta 后台 - 业务定义 + 流程图。两步链路：
 *   getBusinessDefinition({businessType}) → data.graphId
 *   getGraphDefinition({id: graphId})     → data.graph (nodes + edges 拓扑)
 * 两接口都走 metaServer，无需鉴权。端点为空时返回 TODO，不伪造。
 */
import { getConfig, buildMetaUrl, httpPostJson } from './client.js';
/** 拆 {code,data}，code!=200 视为业务错误 */
function unwrap(res) {
    if (!res.ok)
        return { error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    return { data };
}
/** 查某 businessType 的业务定义（含 graphId）。 */
export async function getBusinessDefinition(businessType, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.businessDefinitionGet;
    if (!endpoint) {
        return {
            businessType,
            available: false,
            todo: '业务定义接口未接入。请在 config.json 的 metaEndpoints.businessDefinitionGet 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { businessType }, cfg);
    const u = unwrap(res);
    if ('error' in u)
        return { businessType, available: true, url, status: res.status, error: u.error };
    return {
        businessType,
        available: true,
        url,
        status: res.status,
        data: u.data,
        graphId: typeof u.data?.graphId === 'number' ? u.data.graphId : undefined,
    };
}
/** 查流程图定义（入参 id = 业务定义的 graphId）。 */
export async function getGraphDefinition(id, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.graphDefinitionGet;
    if (!endpoint) {
        return {
            id,
            available: false,
            todo: '流程图接口未接入。请在 config.json 的 metaEndpoints.graphDefinitionGet 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { id }, cfg);
    const u = unwrap(res);
    if ('error' in u)
        return { id, available: true, url, status: res.status, error: u.error };
    return { id, available: true, url, status: res.status, data: u.data };
}
/**
 * 链式：businessType → 业务定义拿 graphId → 流程图定义。一步到位拿某业务的流程图。
 */
export async function getGraphByBusiness(businessType, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const biz = await getBusinessDefinition(businessType, { cwd, cfg });
    if (biz.todo)
        return { businessType, available: false, todo: biz.todo };
    if (biz.error)
        return { businessType, available: true, error: `查业务定义失败: ${biz.error}` };
    if (biz.graphId == null) {
        return { businessType, available: true, error: `业务定义里没有 graphId（businessType=${businessType}）` };
    }
    const gd = await getGraphDefinition(biz.graphId, { cwd, cfg });
    if (gd.todo)
        return { businessType, available: false, graphId: biz.graphId, todo: gd.todo };
    if (gd.error)
        return { businessType, available: true, graphId: biz.graphId, error: `查流程图失败: ${gd.error}` };
    const graph = gd.data?.graph;
    // 用 edges 建 nodeId → 下游列表
    const edgeMap = new Map();
    for (const e of (graph?.edges ?? [])) {
        const s = e?.sourceNodeId;
        const t = e?.targetNodeId;
        if (s == null || t == null)
            continue;
        if (!edgeMap.has(s))
            edgeMap.set(s, []);
        edgeMap.get(s).push(t);
    }
    const nodes = (graph?.nodes ?? []).map((n) => ({
        nodeId: n?.nodeId,
        nodeType: n?.nodeType,
        moduleType: n?.moduleType,
        moduleId: n?.moduleId,
        targets: n?.nodeId != null ? edgeMap.get(n.nodeId) : undefined,
    }));
    // --with-module：把各节点的 moduleId 查成模块详情（去重并发，内置节点无 moduleId 跳过）
    if (opts.withModule) {
        const uniqueIds = [...new Set(nodes.map((n) => n.moduleId).filter((id) => id != null))];
        const moduleCache = new Map();
        await Promise.all(uniqueIds.map(async (id) => {
            const m = await getModuleDefinition(id, { cwd, cfg });
            moduleCache.set(id, m);
        }));
        for (const n of nodes) {
            if (n.moduleId != null)
                n.module = moduleCache.get(n.moduleId);
        }
    }
    return {
        businessType,
        available: true,
        graphId: biz.graphId,
        title: gd.data?.title,
        description: gd.data?.description,
        nodes,
        graph,
    };
}
/**
 * 从 module configuration 抽召回配置对象（第一个含 connection 的对象，如
 * solrBasedRecallModuleConfiguration / ngBasedRecallModuleConfiguration），
 * 拎出 connection/idField/idFieldNames/schemaName。内置节点（无该配置）返回空对象。
 */
function extractRecallConfig(configuration) {
    if (!configuration || typeof configuration !== 'object')
        return {};
    for (const v of Object.values(configuration)) {
        if (v && typeof v === 'object' && typeof v.connection === 'string') {
            const o = v;
            return {
                connection: o.connection,
                idField: typeof o.idField === 'string' ? o.idField : undefined,
                idFieldNames: Array.isArray(o.idFieldNames) ? o.idFieldNames : undefined,
                schemaName: typeof o.schemaName === 'string' && o.schemaName ? o.schemaName : undefined,
            };
        }
    }
    return {};
}
/** 查模块定义（入参 id = graph node 的 moduleId）。返回摘要（type/title/description/connection + 完整 configuration）。 */
export async function getModuleDefinition(id, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.moduleDefinitionGet;
    if (!endpoint) {
        return { id, error: '模块定义接口未接入（metaEndpoints.moduleDefinitionGet 为空）。' };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { id }, cfg);
    const u = unwrap(res);
    if ('error' in u)
        return { id, error: u.error };
    const d = u.data ?? {};
    const rc = extractRecallConfig(d.configuration);
    return {
        id,
        type: d.type,
        title: d.title,
        description: d.description,
        connection: rc.connection,
        idField: rc.idField,
        idFieldNames: rc.idFieldNames,
        schemaName: rc.schemaName,
        configuration: d.configuration,
    };
}
/**
 * 链式：businessType → graph --with-module → 筛 RECALL 节点，拎出各节点 schemaName。
 * schemaName 来自模块 configuration（与 connection 同一配置对象），可直接喂给 fields 查字段。
 */
export async function listRecallSchemas(businessType, opts = {}) {
    const res = await getGraphByBusiness(businessType, { ...opts, withModule: true });
    if (res.todo)
        return { businessType, available: false, todo: res.todo };
    if (res.error)
        return { businessType, available: true, graphId: res.graphId, error: res.error };
    const recalls = (res.nodes ?? [])
        .filter((n) => n.nodeType === 'RECALL')
        .map((n) => ({
        nodeId: n.nodeId,
        moduleType: n.moduleType,
        title: n.module?.title,
        description: n.module?.description,
        schemaName: n.module?.schemaName,
    }));
    return { businessType, available: true, graphId: res.graphId, recalls };
}
