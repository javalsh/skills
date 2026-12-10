/**
 * 从 actuator 响应中提取各召回路的详细信息（originalRequest / dsl / 命中数等）。
 * 供 analyze-recall（分析单响应）和 diff-recall（对比两响应）使用。
 *
 * Solr vs Nebula 判定：
 *   - originalRequest 有 q/fq 字段 → Solr
 *   - originalRequest 有 nGql / nebulaQuery / statements 字段 → Nebula
 *   - 两者都没有 / 无 originalRequest → unknown
 */
/** 推断索引引擎类型 */
function detectEngine(originalRequest) {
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
 * 从 actuator 响应中提取所有召回路信息。
 * @param response actuator 响应（含 data.debugger，或 response.data.debugger）
 * @param opts.nodeIds 只提取指定节点（省略=全部）
 * @param opts.paths  只提取指定召回路名（省略=全部）
 */
export function extractRecallInfos(response, opts = {}) {
    const data = response?.data ?? response;
    const recallNodes = data?.debugger?.nodes?.RECALL;
    if (!Array.isArray(recallNodes))
        return [];
    const results = [];
    for (const node of recallNodes) {
        const nodeId = node?.nodeId;
        if (opts.nodeIds && !opts.nodeIds.map(String).includes(String(nodeId)))
            continue;
        const infos = node?.debuggerInfo?.recallDebuggerInfos ?? {};
        for (const [recallPath, info] of Object.entries(infos)) {
            if (opts.paths && !opts.paths.includes(recallPath))
                continue;
            const engine = detectEngine(info?.originalRequest);
            const isNebula = engine === 'nebula';
            results.push({
                nodeId,
                recallPath,
                partitionName: info?.partitionName ?? undefined,
                engine,
                state: info?.state ?? undefined,
                foundCount: info?.foundCount ?? null,
                recallCount: info?.recallCount ?? null,
                cutoffCount: info?.cutoffCount ?? null,
                exceptions: Array.isArray(info?.exceptions) ? info.exceptions : [],
                q: !isNebula ? info?.originalRequest?.q : undefined,
                fq: !isNebula && Array.isArray(info?.originalRequest?.fq) ? info.originalRequest.fq : undefined,
                nebulaRequest: isNebula ? info?.originalRequest : undefined,
                originalRequest: info?.originalRequest,
                dsl: info?.dsl,
                documentCount: Array.isArray(info?.documents) ? info.documents.length : 0,
            });
        }
    }
    return results;
}
/** 校验响应是否具备所需分析字段 */
export function checkDebugReadiness(response, mode = 'request') {
    const infos = extractRecallInfos(response);
    const missingOriginalRequest = [];
    const missingDsl = [];
    for (const r of infos) {
        const key = `节点${r.nodeId}/${r.recallPath}`;
        if ((mode === 'request' || mode === 'both') && !r.originalRequest) {
            missingOriginalRequest.push(key);
        }
        if ((mode === 'dsl' || mode === 'both') && !r.dsl) {
            missingDsl.push(key);
        }
    }
    return {
        hasOriginalRequest: missingOriginalRequest.length === 0 && infos.length > 0,
        hasDsl: missingDsl.length === 0 && infos.length > 0,
        missingOriginalRequest,
        missingDsl,
    };
}
/**
 * 对比两个响应的召回路（按 nodeId + recallPath 对齐）。
 * mode: 'request' 对比 originalRequest，'dsl' 对比 dsl，'both' 两者都对比。
 */
export function diffRecallResponses(response1, response2, mode = 'request') {
    const infos1 = extractRecallInfos(response1);
    const infos2 = extractRecallInfos(response2);
    const key = (r) => `${r.nodeId}::${r.recallPath}`;
    const map1 = new Map(infos1.map((r) => [key(r), r]));
    const map2 = new Map(infos2.map((r) => [key(r), r]));
    const allKeys = new Set([...map1.keys(), ...map2.keys()]);
    const diffs = [];
    for (const k of allKeys) {
        const r1 = map1.get(k);
        const r2 = map2.get(k);
        const nodeId = (r1 ?? r2).nodeId;
        const recallPath = (r1 ?? r2).recallPath;
        const engine = (r1 ?? r2).engine;
        if (!r1) {
            diffs.push({ nodeId, recallPath, engine, onlyIn2: true, info2: r2 });
            continue;
        }
        if (!r2) {
            diffs.push({ nodeId, recallPath, engine, onlyIn1: true, info1: r1 });
            continue;
        }
        const cmp1 = mode === 'dsl' ? r1.dsl : mode === 'both' ? { request: r1.originalRequest, dsl: r1.dsl } : r1.originalRequest;
        const cmp2 = mode === 'dsl' ? r2.dsl : mode === 'both' ? { request: r2.originalRequest, dsl: r2.dsl } : r2.originalRequest;
        const same = JSON.stringify(cmp1) === JSON.stringify(cmp2);
        diffs.push({ nodeId, recallPath, engine, same, changed: !same, info1: r1, info2: r2 });
    }
    // 按 nodeId → recallPath 排序
    diffs.sort((a, b) => {
        const na = String(a.nodeId), nb = String(b.nodeId);
        if (na !== nb)
            return na.localeCompare(nb);
        return a.recallPath.localeCompare(b.recallPath);
    });
    return diffs;
}
/** 渲染单条召回路信息（human-readable） */
export function renderRecallPathInfo(r, showDsl = false, showRequest = true) {
    const lines = [];
    const hasErr = r.exceptions.length > 0;
    const tag = hasErr ? ' ⚠' : '';
    lines.push(`\n节点 ${r.nodeId} / 召回路 ${r.recallPath}${r.partitionName ? `（分区 ${r.partitionName}）` : ''}  [${r.engine}]${tag}`);
    lines.push(`  状态: ${r.state ?? '?'}  found:${r.foundCount ?? '?'}  recall:${r.recallCount ?? '?'}  cutoff:${r.cutoffCount ?? '?'}  docs:${r.documentCount}`);
    if (hasErr)
        lines.push(`  ⚠ 异常: ${r.exceptions.join(' | ')}`);
    if (showRequest) {
        if (r.engine === 'solr') {
            if (r.q !== undefined)
                lines.push(`  q: ${r.q}`);
            if (r.fq?.length)
                r.fq.forEach((f, i) => lines.push(`  fq[${i}]: ${f}`));
            if (r.q === undefined && !r.fq?.length)
                lines.push('  (originalRequest 为空或未开启 outputOriginalRequest)');
        }
        else if (r.engine === 'nebula') {
            lines.push(`  nebulaRequest: ${JSON.stringify(r.nebulaRequest, null, 2).split('\n').join('\n  ')}`);
        }
        else {
            if (r.originalRequest) {
                lines.push(`  originalRequest: ${JSON.stringify(r.originalRequest, null, 2).split('\n').join('\n  ')}`);
            }
            else {
                lines.push('  (originalRequest 为空或未开启 outputOriginalRequest)');
            }
        }
    }
    if (showDsl) {
        if (r.dsl) {
            lines.push(`  dsl: ${JSON.stringify(r.dsl, null, 2).split('\n').join('\n  ')}`);
        }
        else {
            lines.push('  (dsl 为空或未开启 outputDsl)');
        }
    }
    return lines.join('\n');
}
/**
 * 把 Nebula nGQL WHERE 子句拆成子条件列表（按 AND 拆，保留括号结构摘要）。
 * 把 Solr q/fq 拆成 [q, fq[0], fq[1], ...] 列表。
 */
export function splitQueryIntoClauses(info) {
    if (info.engine === 'nebula') {
        const ngql = typeof info.originalRequest === 'string' ? info.originalRequest : '';
        if (!ngql)
            return [];
        // 提取 WHERE 后面的部分（到 YIELD）
        const whereMatch = ngql.match(/WHERE\s+([\s\S]+?)\s+YIELD/i);
        const whereStr = whereMatch ? whereMatch[1] : ngql;
        // 按 AND 分割（简单拆分，不处理括号深度）
        return whereStr.split(/\bAND\b/).map((s) => s.trim()).filter(Boolean);
    }
    if (info.engine === 'solr') {
        const clauses = [];
        if (info.q)
            clauses.push(`q: ${info.q}`);
        (info.fq ?? []).forEach((f, i) => clauses.push(`fq[${i}]: ${f}`));
        return clauses;
    }
    // unknown: stringify整体
    return info.originalRequest ? [JSON.stringify(info.originalRequest)] : [];
}
/**
 * 对两条召回路做字符串级 diff（LCS 最长公共子序列算法）。
 * 返回每个子句的 same/added/removed 状态。
 */
export function diffRecallPaths(r1, r2) {
    const c1 = splitQueryIntoClauses(r1);
    const c2 = splitQueryIntoClauses(r2);
    // LCS DP
    const m = c1.length, n = c2.length;
    const dp = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
    for (let i = 1; i <= m; i++) {
        for (let j = 1; j <= n; j++) {
            dp[i][j] = c1[i - 1] === c2[j - 1] ? dp[i - 1][j - 1] + 1 : Math.max(dp[i - 1][j], dp[i][j - 1]);
        }
    }
    // 回溯
    const clauses = [];
    let i = m, j = n;
    while (i > 0 || j > 0) {
        if (i > 0 && j > 0 && c1[i - 1] === c2[j - 1]) {
            clauses.unshift({ type: 'same', text1: c1[i - 1], text2: c2[j - 1] });
            i--;
            j--;
        }
        else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) {
            clauses.unshift({ type: 'added', text2: c2[j - 1] });
            j--;
        }
        else {
            clauses.unshift({ type: 'removed', text1: c1[i - 1] });
            i--;
        }
    }
    const same = clauses.every((c) => c.type === 'same');
    return { same, clauses, found1: r1.foundCount, found2: r2.foundCount, recall1: r1.recallCount, recall2: r2.recallCount };
}
/** 渲染字符串级 diff 为人类可读文本 */
export function renderRecallStringDiff(nodeId, recallPath, engine, d) {
    const lines = [];
    const cnt = `found: ${d.found1 ?? '?'} → ${d.found2 ?? '?'}  recall: ${d.recall1 ?? '?'} → ${d.recall2 ?? '?'}`;
    if (d.same) {
        lines.push(`  节点${nodeId}/${recallPath} [${engine}] — 相同  ${cnt}`);
        return lines.join('\n');
    }
    lines.push(`\n▶ 节点${nodeId}/${recallPath} [${engine}]  ${cnt}`);
    for (const c of d.clauses) {
        if (c.type === 'same')
            continue; // 相同子句默认省略
        if (c.type === 'removed')
            lines.push(`  - ${c.text1}`);
        if (c.type === 'added')
            lines.push(`  + ${c.text2}`);
    }
    // 附：same 数量汇总
    const sameCount = d.clauses.filter((c) => c.type === 'same').length;
    const diffCount = d.clauses.filter((c) => c.type !== 'same').length;
    lines.push(`  （相同子句 ${sameCount} 条，差异 ${diffCount} 条）`);
    return lines.join('\n');
}
