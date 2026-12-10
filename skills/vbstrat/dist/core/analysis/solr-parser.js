/**
 * 解析 Solr 原生 q/fq 语法（actuator originalRequest 里的编译产物，注意：这是 solr-dsl，
 * 与 agent 写的 meta-dsl / 拼装的 query-dsl 不是一回事）。
 *
 * 目标：找出"空 v 的叶子匹配子句"——它们是 query string missing 的直接现场。
 *
 * 语法要点（实测 case）：
 *   - 局部参数块 {!type k='v' k="v" ...}：type 是匹配器类型（match/parent/qrange/maxscore/...）。
 *   - 叶子值用单引号：{!match f='F' v='val' operator='or' mm=1}
 *   - 嵌套块用双引号：{!parent which='_parent_:true' v="...更多 {!...}..." score=total}
 *     —— 双引号 v 装的是子语法，要递归进去，不是叶子值。
 *   - 结构符 + - AND OR ( ) 包裹布尔逻辑（这里只关心叶子）。
 *   - qrange 的 v 模式恒空（v=''），是设计如此，必须排除。
 */
/** type 恒空 v、需排除的匹配器（qrange 的 v 模式就是空） */
const EMPTY_V_BY_DESIGN = new Set(['qrange']);
/**
 * 从一段 solr 文本里逐个抽出局部参数块 {!...}，对每个：
 *  - 解析 type 与 k=v 键值（值可单/双引号）
 *  - 若某个值里还含 {!，递归解析该值（嵌套块）
 *  - 否则作为叶子记录
 * 用手写扫描处理嵌套引号/大括号，不用正则（正则无法可靠配平嵌套）。
 */
function scanBlock(text, origin, out) {
    let i = 0;
    while (i < text.length) {
        const start = text.indexOf('{!', i);
        if (start === -1)
            break;
        // 找到与之配平的 }
        const block = extractBraceBlock(text, start);
        if (!block)
            break;
        const { inner, end } = block;
        parseLocalParams(inner, origin, out);
        i = end;
    }
}
/** 从 pos 处的 '{' 开始，返回配平到对应 '}' 的内部文本（含引号内大括号跳过） */
function extractBraceBlock(text, pos) {
    // pos 指向 '{'（'{!...}' 的 '{'）
    let depth = 0;
    let i = pos;
    let quote = null;
    for (; i < text.length; i++) {
        const c = text[i];
        if (quote) {
            if (c === '\\') {
                i++;
                continue;
            }
            if (c === quote)
                quote = null;
            continue;
        }
        if (c === "'" || c === '"') {
            quote = c;
            continue;
        }
        if (c === '{')
            depth++;
        else if (c === '}') {
            depth--;
            if (depth === 0) {
                // inner 去掉首 '{!' 和尾 '}'
                const innerStart = text[pos + 1] === '!' ? pos + 2 : pos + 1;
                return { inner: text.slice(innerStart, i), end: i + 1 };
            }
        }
    }
    return null;
}
/**
 * 解析一个局部参数块内部（如 `match f='F' v='' operator='or' mm=1`）。
 * type = 第一个裸 token；其余 k=v。值若含 {! 递归扫描，否则该块作为叶子（若它是值承载型）。
 */
function parseLocalParams(inner, origin, out) {
    const raw = `{!${inner}}`;
    // 取 type（开头到第一个空白）
    const m = inner.match(/^\s*([A-Za-z_]+)\s*/);
    const type = m ? m[1] : '';
    let rest = m ? inner.slice(m[0].length) : inner;
    const kv = {};
    let i = 0;
    while (i < rest.length) {
        // 跳空白
        while (i < rest.length && /\s/.test(rest[i]))
            i++;
        if (i >= rest.length)
            break;
        // key
        let key = '';
        while (i < rest.length && /[A-Za-z0-9_.]/.test(rest[i]))
            key += rest[i++];
        while (i < rest.length && /\s/.test(rest[i]))
            i++;
        if (rest[i] !== '=') {
            // 无值的裸 token，跳过
            continue;
        }
        i++; // =
        while (i < rest.length && /\s/.test(rest[i]))
            i++;
        let value = '';
        let quote = '';
        if (rest[i] === '"' || rest[i] === "'") {
            quote = rest[i];
            i++;
            while (i < rest.length && rest[i] !== quote) {
                if (rest[i] === '\\') {
                    value += rest[i + 1];
                    i += 2;
                }
                else {
                    value += rest[i++];
                }
            }
            i++; // 闭引号
        }
        else {
            while (i < rest.length && !/\s/.test(rest[i]))
                value += rest[i++];
        }
        if (key)
            kv[key] = { value, quote };
    }
    const vEntry = kv['v'];
    // 双引号 v 且含嵌套块 → 递归，不作叶子
    if (vEntry && vEntry.value.includes('{!')) {
        scanBlock(vEntry.value, origin, out);
        return;
    }
    // 值里其它字段也可能藏嵌套（少见），保险起见对所有含 {! 的值递归
    for (const [k, e] of Object.entries(kv)) {
        if (k !== 'v' && e.value.includes('{!'))
            scanBlock(e.value, origin, out);
    }
    // 作为叶子记录（有 f 或 v 的值承载型）
    if (kv['f'] || vEntry) {
        out.push({
            type,
            field: kv['f']?.value,
            v: vEntry?.value,
            raw,
            origin,
        });
    }
}
/** 扫描整个 originalRequest 的 q(字符串) + fq(数组)，找空 v 叶子。 */
export function scanSolrRequest(originalRequest) {
    const leaves = [];
    const q = originalRequest?.q;
    if (typeof q === 'string')
        scanBlock(q, 'q', leaves);
    const fq = originalRequest?.fq;
    if (Array.isArray(fq)) {
        fq.forEach((s, idx) => {
            if (typeof s === 'string')
                scanBlock(s, `fq[${idx}]`, leaves);
        });
    }
    else if (typeof fq === 'string') {
        scanBlock(fq, 'fq', leaves);
    }
    const emptyVSuspects = leaves.filter((l) => l.v !== undefined &&
        l.v === '' &&
        !EMPTY_V_BY_DESIGN.has(l.type) &&
        !!l.field // 叶子匹配一定有字段
    );
    return { leaves, emptyVSuspects };
}
