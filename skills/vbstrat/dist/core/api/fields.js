/**
 * 召回索引字段查询。
 * 接口：GET {gateway}/api/schema/indexField?schema=<schemaName>
 * schema 是召回索引 schema 名（如 jd_search_rule / cv_vector / word_rule），
 * 见 knowledge/schema-types.md 的 Schema 全集表。
 * 支持按字段名精确查找（含 nestPath 子字段）。
 */
import { getConfig, buildUrl, httpGet } from './client.js';
/** 从接口响应中提取字段数组（兼容 data.body / body / data 几种结构） */
function extractFields(json) {
    if (!json)
        return undefined;
    const candidates = [json?.data?.body, json?.body, json?.data, json];
    for (const c of candidates) {
        if (Array.isArray(c))
            return c;
    }
    return undefined;
}
/** 查询某召回 schema 的字段。schema 名见 knowledge/schema-types.md。 */
export async function queryFields(schema, cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    const url = buildUrl(cfg, cfg.endpoints.fields, { schema });
    const res = await httpGet(url, cfg);
    if (!res.ok) {
        return {
            schema,
            url,
            ok: false,
            status: res.status,
            error: res.error ?? `HTTP ${res.status}`,
            raw: res.text,
        };
    }
    const fields = extractFields(res.json);
    if (!fields) {
        return { schema, url, ok: true, status: res.status, raw: res.text ?? JSON.stringify(res.json).slice(0, 2000) };
    }
    return { schema, url, ok: true, status: res.status, fields };
}
/** 在字段集中查找单个字段（支持 CV_JOBS.TITLE 这类子索引路径） */
export function findField(fields, name) {
    // 1. 顶层
    const top = fields.find((f) => f.field === name || f.name === name);
    if (top) {
        return {
            found: true,
            nested: top.type === 'nestPath',
            field: top,
            queries: Array.from(new Set(top.query ?? [])),
        };
    }
    // 2. 子索引字段
    for (const parent of fields) {
        if (parent.type !== 'nestPath' || !parent.children)
            continue;
        const child = parent.children.find((c) => c.field === name || c.name === name);
        if (child) {
            return {
                found: true,
                nested: true,
                nestedPath: parent.field,
                field: child,
                queries: Array.from(new Set(child.query ?? [])),
            };
        }
    }
    return { found: false, message: `未找到字段: ${name}（子索引字段请用完整路径，如 CV_JOBS.TITLE）` };
}
