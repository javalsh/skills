/**
 * ES 流量日志 - 取线上真实请求。
 * 用途：调试某策略时，不用手编请求体，直接去 ES 流量日志按 businessType + baselineName
 *   捞一条线上真实请求（_source.request），喂给 actuator（vbstrat actuate）跑召回。
 *
 * 接口：POST {gatewayServerPre}{endpoints.trafficLogQuery}?sourceName=<按业务映射>
 *   - 走 gatewayServerPre 域（同 fields/debug）。
 *   - sourceName 由 trafficLogSourceByBusiness[businessType] 映射；不在映射表里的业务不支持。
 *   - body 为 ES query DSL：bool.filter 按 businessType（+ 可选 baselineName + 可选任意白名单字段）精确匹配，
 *     按 timestamp 倒序取最近的 size 条（默认 1，上限 50）。
 *     不传 baselineName 时不限基线，任取该业务（场景：用户说“随便来一条”）。
 *   - 自定义条件（filters）：用户说 userId=123 / traceId=xxx / scene=DEFAULT 都能查，
 *     字段名按 trafficLogQueryableFields[sourceName] 白名单校验（mapping 里除 request/documentsObj/payloadsObj 外均可查），
 *     非法字段拒绝并列出可用字段（jd 库特有 userId；cv 库特有 jobNumber/staffId/rootOrgId）。
 *   - 命中 doc 的 _source.request 即 actuator 请求体（可能是 JSON 字符串，解析成对象返回）。
 *
 * 仅 C搜(C_SEARCH)、C推(社招 C_RECOMMEND / 校园 C_RECOMMEND_CAMPUS)、B搜(B_SEARCH)、B推(B_RECOMMEND) 支持。
 */
import { getConfig, buildUrl, httpPostJson } from './client.js';
/** 当前支持取线上请求的 businessType 列表（取自 config，供报错/文档提示用） */
export function listTrafficLogBusinessTypes(cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    return Object.keys(cfg.trafficLogSourceByBusiness ?? {}).filter((k) => !k.startsWith('_'));
}
/** 某 sourceName 可作查询条件的字段白名单（取自 config 的 trafficLogQueryableFields）。
 *  支持 $extends 引用：字段值为 `{ "$extends": "<sharedKey>", "fields": [...] }` 时，
 *  自动合并共享字段 + 特有字段。 */
export function listTrafficLogQueryableFields(sourceName, cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    const raw = cfg.trafficLogQueryableFields?.[sourceName];
    if (!raw)
        return [];
    // 兼容旧格式：直接是 string[]
    if (Array.isArray(raw))
        return raw;
    // 新格式：{ $extends: string, fields: string[] }
    if (typeof raw === 'object' && raw !== null && '$extends' in raw) {
        const sharedKey = raw.$extends;
        const shared = cfg.trafficLogQueryableFields?.[sharedKey];
        const sharedFields = (shared && typeof shared === 'object' && 'fields' in shared)
            ? shared.fields ?? []
            : [];
        const ownFields = Array.isArray(raw.fields) ? raw.fields : [];
        return [...sharedFields, ...ownFields];
    }
    return [];
}
/** 从 ES 响应里取命中文档数组。网关把 ES 原生响应包在 body 里：{success,body:{hits:{hits:[...]}}}；
 *  也兼容 {code,data} 包装和裸 ES 响应。 */
function extractHits(json) {
    if (!json)
        return [];
    // 逐层剥可能的网关包装：body（本接口实际）/ data（其它 meta 接口风格）
    const roots = [json?.body, json?.data, json];
    for (const root of roots) {
        const hits = root?.hits?.hits;
        if (Array.isArray(hits))
            return hits;
    }
    // 兜底：root.hits 直接是数组
    for (const root of roots) {
        if (Array.isArray(root?.hits))
            return root.hits;
    }
    return [];
}
/** _source.request 可能是 JSON 字符串，尽量解析成对象；解析失败原样返回 */
function parseRequest(raw) {
    if (typeof raw !== 'string')
        return raw;
    const s = raw.trim();
    if (!s)
        return raw;
    try {
        return JSON.parse(s);
    }
    catch {
        return raw;
    }
}
/**
 * 按 businessType（+ 可选 baselineName + 可选自定义条件 filters）去 ES 流量日志取最近的线上真实请求（timestamp 倒序，默认 1 条，opts.size 可取多条）。
 * baselineName 为空时不限基线，任取该业务（命中文档的 _source.baselineName 可看实际基线）。
 * filters 的字段名按 trafficLogQueryableFields[sourceName] 白名单校验，非法字段拒绝并列出可用字段。
 * 不支持的业务（不在 trafficLogSourceByBusiness）返回 supported=false。
 * trafficLogQuery 端点为空时返回 TODO。
 */
export async function getOnlineRequest(businessType, baselineName, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const baseline = (baselineName ?? '').trim();
    const sourceName = cfg.trafficLogSourceByBusiness?.[businessType];
    if (!sourceName) {
        const supportedList = listTrafficLogBusinessTypes(cwd);
        return {
            businessType,
            baselineName: baseline,
            supported: false,
            error: `businessType「${businessType}」不支持取线上请求。仅支持：${supportedList.join(', ')}（C推社招/校园、B搜、B推）。`,
        };
    }
    const endpoint = cfg.endpoints?.trafficLogQuery;
    if (!endpoint) {
        return {
            businessType,
            baselineName: baseline,
            supported: true,
            sourceName,
            todo: 'ES 流量日志查询接口未接入。请在 config.json 的 endpoints.trafficLogQuery 填写后启用。',
        };
    }
    const url = buildUrl(cfg, endpoint, { sourceName });
    // 自定义条件：字段名按白名单校验（mapping 里 request/documentsObj/payloadsObj 不可查）
    const filters = opts.filters ?? {};
    const filterKeys = Object.keys(filters);
    if (filterKeys.length > 0) {
        const allowed = cfg.trafficLogQueryableFields?.[sourceName];
        if (Array.isArray(allowed) && allowed.length > 0) {
            const bad = filterKeys.filter((k) => !allowed.includes(k));
            if (bad.length > 0) {
                return {
                    businessType,
                    baselineName: baseline,
                    supported: true,
                    sourceName,
                    appliedFilters: filters,
                    error: `不支持的查询字段：${bad.join(', ')}。${sourceName} 可用字段：${allowed.join(', ')}`,
                };
            }
        }
    }
    // baseline 为空时不限基线；按 timestamp 倒序取最近的 size 条（默认 1，上限 50）
    const size = Math.min(Math.max(Math.trunc(opts.size ?? 1) || 1, 1), 50);
    const filter = [{ match: { businessType } }];
    if (baseline)
        filter.push({ match: { baselineName: baseline } });
    for (const k of filterKeys)
        filter.push({ match: { [k]: { query: filters[k] } } });
    const body = {
        query: { bool: { filter } },
        size,
        sort: [{ timestamp: { order: 'desc' } }],
    };
    const res = await httpPostJson(url, body, cfg);
    if (!res.ok) {
        return { businessType, baselineName: baseline, supported: true, sourceName, url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
    }
    const json = res.json ?? res.text;
    // 网关业务错误：success=false（本接口）或 {code}≠200（兼容其它风格）
    if (json && typeof json === 'object') {
        if (json.success === false) {
            return { businessType, baselineName: baseline, supported: true, sourceName, url, status: res.status, error: `ES 查询失败: ${json.error ?? json.message ?? '网关 success=false'}` };
        }
        if ('code' in json && json.code != null && json.code !== 200) {
            return { businessType, baselineName: baseline, supported: true, sourceName, url, status: res.status, error: `业务错误 code=${json.code}${json.message ? ` ${json.message}` : ''}` };
        }
    }
    const hits = extractHits(json);
    if (hits.length === 0) {
        return {
            businessType,
            baselineName: baseline,
            supported: true,
            sourceName,
            url,
            status: res.status,
            hitCount: 0,
            appliedFilters: filterKeys.length ? filters : undefined,
            error: `ES 未命中：businessType=${businessType}${baseline ? ` baselineName=${baseline}` : ''}${filterKeys.length ? ` ${filterKeys.map((k) => `${k}=${filters[k]}`).join(' ')}` : ''} 在 ${sourceName} 里没查到流量日志。${baseline ? `核对 baselineName 是否正确（可用 vbstrat baseline list --business ${businessType} 查）。` : ''}${filterKeys.length ? '核对条件值是否正确（keyword 精确匹配，大小写敏感）。' : ''}`,
        };
    }
    const docs = hits.map((h) => {
        const source = h?._source ?? h ?? {};
        return { request: parseRequest(source?.request), source };
    });
    const source = docs[0].source;
    const request = docs[0].request;
    if (request == null || request === '') {
        return {
            businessType,
            baselineName: baseline,
            supported: true,
            sourceName,
            url,
            status: res.status,
            hitCount: hits.length,
            source,
            error: '命中了流量日志，但文档里没有 request 字段。',
        };
    }
    return {
        businessType,
        baselineName: baseline,
        supported: true,
        sourceName,
        url,
        status: res.status,
        hitCount: hits.length,
        appliedFilters: filterKeys.length ? filters : undefined,
        request,
        source,
        docs,
    };
}
