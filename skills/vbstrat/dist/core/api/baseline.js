/**
 * meta 后台 - 基线查询。
 * listBaselineDefinition: POST {metaServer}/baselineDefinition/listBaselineDefinition
 *   body {"businessType","page":{"pageNo","pageSize"}}，无需鉴权。返回 {code,data}，拆 data.items。
 * metaEndpoints.baselineList 为空时返回 TODO。
 */
import { getConfig, buildMetaUrl, httpPostJson } from './client.js';
/**
 * 从 trafficList 抽取所有 scene 维度的值（合并去重）。
 * 只看 key==='scene' 的维度；exclude 维度的值加 `!` 前缀（表示「非该 scene」）。
 * 无 scene 维度时返回 []。
 */
export function extractScenes(trafficList) {
    const out = [];
    for (const rule of trafficList ?? []) {
        for (const dim of rule.trafficDimensions ?? []) {
            if (dim.key !== 'scene')
                continue;
            for (const v of dim.values ?? []) {
                const tag = dim.exclude ? `!${v}` : v;
                if (!out.includes(tag))
                    out.push(tag);
            }
        }
    }
    return out;
}
/**
 * 把 trafficList 规则格式化成可读字符串（供人类展示）。
 * 每条规则 → 各维度 `key{=|≠}[v1,v2]` 用 ` & ` 连；多条规则用 ` | ` 连。
 * 空维度（兜底基线）→ 「(全流量/兜底)」。
 */
export function formatTrafficRules(trafficList) {
    const list = trafficList ?? [];
    if (list.length === 0)
        return '(无流量规则)';
    const rules = list.map((rule) => {
        const dims = rule.trafficDimensions ?? [];
        if (dims.length === 0)
            return '(全流量/兜底)';
        return dims
            .map((dim) => `${dim.key ?? '?'}${dim.exclude ? '≠' : '='}[${(dim.values ?? []).join(',')}]`)
            .join(' & ');
    });
    return rules.join(' | ');
}
/**
 * 列某 businessType 下的所有基线。
 * metaEndpoints.baselineList 为空时返回 TODO。
 */
export async function listBaselineDefinitions(businessType, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.baselineList;
    if (!endpoint) {
        return {
            businessType,
            available: false,
            todo: '列基线接口未接入。请在 config.json 的 metaEndpoints.baselineList 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { businessType, page: { pageNo: 1, pageSize: opts.pageSize ?? 500 } }, cfg);
    if (!res.ok)
        return { businessType, available: true, url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { businessType, available: true, url, status: res.status, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    const items = Array.isArray(data)
        ? data
        : Array.isArray(data?.items)
            ? data.items
            : [];
    return { businessType, available: true, url, status: res.status, items };
}
