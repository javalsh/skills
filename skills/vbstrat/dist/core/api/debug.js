/**
 * 调试单条 DSL：复用已通的 /api/solr/dsl（移植自 dsl_query.sh）。
 * 整策略调试请用 actuate（parseStrategy 编译 → machineStrategyId → actuator 完整召回）。
 */
import * as fs from 'fs';
import YAML from 'yaml';
import { getConfig, buildUrl, httpPostJson } from './client.js';
/**
 * Solr sourceName 解析：--source-name 直给 > recallNodeSources.<bt>.<nodeId>.solrServerSource > loadbalancerSource 兜底。
 * 不指定 nodeId 时：若该业务下所有召回节点 solrServerSource 唯一则直接返回；多个则返回 undefined。
 */
export function resolveSourceName(opts, cwd = process.cwd()) {
    if (opts.sourceName)
        return { sourceName: opts.sourceName };
    if (!opts.businessType)
        return {};
    const cfg = getConfig(cwd);
    const ns = cfg.recallNodeSources?.[opts.businessType];
    if (!ns)
        return {};
    const nodeIds = Object.keys(ns).filter((k) => !k.startsWith('_'));
    // 指定了 nodeId：精确命中
    if (opts.nodeId != null) {
        const hit = ns[String(opts.nodeId)];
        if (hit) {
            const sn = hit.solrServerSource || hit.loadbalancerSource;
            if (sn)
                return { sourceName: sn };
        }
    }
    // 未指定 nodeId：检查是否所有节点 solrServerSource 唯一
    const sources = nodeIds.map((nid) => ({
        nodeId: Number(nid),
        title: ns[nid]?.title ?? '',
        solrServerSource: ns[nid]?.solrServerSource || '',
        loadbalancerSource: ns[nid]?.loadbalancerSource || '',
    }));
    const uniqueSolr = [...new Set(sources.map((s) => s.solrServerSource).filter(Boolean))];
    if (uniqueSolr.length === 1)
        return { sourceName: uniqueSolr[0] };
    // 没有 solrServerSource 时尝试 loadbalancerSource
    const uniqueLb = [...new Set(sources.map((s) => s.loadbalancerSource).filter(Boolean))];
    if (uniqueLb.length === 1)
        return { sourceName: uniqueLb[0] };
    // 多个 source → 返回候选供调用方提示
    return { candidates: sources };
}
/** 调试单条 DSL：POST /api/solr/dsl?sourceName=X，body 为完整 DSL JSON（支持 yaml/json 文件） */
export async function execDsl(sourceName, dslFile, cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    if (!fs.existsSync(dslFile)) {
        return { sourceName, url: '', status: 0, ok: false, error: `DSL file not found: ${dslFile}` };
    }
    const text = fs.readFileSync(dslFile, 'utf8');
    let body;
    try {
        body = dslFile.endsWith('.json') ? JSON.parse(text) : YAML.parse(text);
    }
    catch (e) {
        return { sourceName, url: '', status: 0, ok: false, error: `parse failed: ${e?.message}` };
    }
    const url = buildUrl(cfg, cfg.endpoints.dslExec, { sourceName });
    const res = await httpPostJson(url, body, cfg);
    return {
        sourceName,
        url,
        status: res.status,
        ok: res.ok,
        response: res.json,
        raw: res.text,
        error: res.ok ? undefined : res.error ?? `HTTP ${res.status}`,
    };
}
