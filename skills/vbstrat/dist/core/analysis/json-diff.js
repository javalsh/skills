/**
 * 通用 JSON 行级 diff 工具。
 * 用于对比预定义 query 等结构化片段：稳定序列化后做 LCS 行级 diff，
 * 渲染风格对齐 recall-inspector 的 renderRecallStringDiff（+/- 前缀）。
 * 无第三方 diff 依赖，自实现 LCS。
 */
/** 键排序、2 空格缩进的确定性 JSON（消除键顺序带来的伪差异）。
 * ignoreKeys：递归剔除的键名（如 version/watchId），用于忽略引用锚点/标识这类非逻辑字段。 */
export function stableStringify(value, ignoreKeys) {
    const skip = ignoreKeys && ignoreKeys.length > 0 ? new Set(ignoreKeys) : undefined;
    const seen = new WeakSet();
    const sortKeys = (v) => {
        if (v === null || typeof v !== 'object')
            return v;
        if (seen.has(v))
            return v; // 防循环引用
        seen.add(v);
        if (Array.isArray(v))
            return v.map(sortKeys);
        const out = {};
        for (const k of Object.keys(v).sort()) {
            if (skip && skip.has(k))
                continue; // 剔除忽略键
            out[k] = sortKeys(v[k]);
        }
        return out;
    };
    return JSON.stringify(sortKeys(value), null, 2);
}
/** LCS 长度矩阵 → 回溯出编辑序列，逐行标记 same/added/removed */
function lineDiff(a, b) {
    const n = a.length;
    const m = b.length;
    // dp[i][j] = LCS 长度 of a[i..], b[j..]
    const dp = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) {
        for (let j = m - 1; j >= 0; j--) {
            dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
        }
    }
    const ops = [];
    let i = 0;
    let j = 0;
    while (i < n && j < m) {
        if (a[i] === b[j]) {
            ops.push({ type: 'same', text: a[i] });
            i++;
            j++;
        }
        else if (dp[i + 1][j] >= dp[i][j + 1]) {
            ops.push({ type: 'removed', text: a[i] });
            i++;
        }
        else {
            ops.push({ type: 'added', text: b[j] });
            j++;
        }
    }
    while (i < n)
        ops.push({ type: 'removed', text: a[i++] });
    while (j < m)
        ops.push({ type: 'added', text: b[j++] });
    return ops;
}
/**
 * 对两个对象/值做行级 diff。
 * @param a 旧值（-）
 * @param b 新值（+）
 * @param opts.ignoreKeys 递归剔除的键名（如 ['version','watchId']），比较时视为不存在
 */
export function diffJsonLines(a, b, opts) {
    const sa = stableStringify(a ?? null, opts?.ignoreKeys);
    const sb = stableStringify(b ?? null, opts?.ignoreKeys);
    if (sa === sb) {
        return { same: true, added: [], removed: [], sameCount: sa.split('\n').length, changedCount: 0, text: '' };
    }
    const ops = lineDiff(sa.split('\n'), sb.split('\n'));
    const added = [];
    const removed = [];
    const lines = [];
    for (const op of ops) {
        if (op.type === 'same')
            continue; // 相同行省略，只展示变化
        if (op.type === 'removed') {
            removed.push(op.text);
            lines.push(`  - ${op.text}`);
        }
        else {
            added.push(op.text);
            lines.push(`  + ${op.text}`);
        }
    }
    const sameCount = ops.filter((o) => o.type === 'same').length;
    return {
        same: false,
        added,
        removed,
        sameCount,
        changedCount: added.length + removed.length,
        text: lines.join('\n'),
    };
}
