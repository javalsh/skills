/**
 * 在编译后的 query-dsl（含 foreach + 具体 params 数据）里，
 * 找出"某字段的 match 子查询展开后 value 为空、但其 condition 仍通过"的 culprit。
 * 这是把 solr 侧空 v 叶子回溯到 dsl 的核心——靠 foreach 求值消歧（同字段可能多处）。
 */
import { evalFuncExpression, evalFuncAsBool, evalFuncTraced, isFuncExpression, } from './func-eval.js';
/** dsl 字段名与 solr 字段名是否对应（solr 可能带 collection 前缀 CV_JOBS.X） */
export function fieldMatches(dslField, solrField) {
    if (dslField === solrField)
        return true;
    const solrLast = solrField.includes('.') ? solrField.slice(solrField.lastIndexOf('.') + 1) : solrField;
    return dslField === solrLast;
}
/** 把 foreach 一个 params（name→listExpr）在 ctx 下展开成多份 ctx（lockstep 同索引并行）。
 *  同时产出每份对应的绑定链增量（指出该项来自哪个 param 的第几项）。 */
function expandForeachParams(params, ctx) {
    const names = Object.keys(params);
    if (names.length === 0)
        return [{ ctx, bindings: [] }];
    const lists = {};
    const defExprs = {};
    let minLen = Infinity;
    for (const name of names) {
        const expr = String(params[name]);
        defExprs[name] = expr;
        const r = evalFuncExpression(expr, ctx);
        let arr = [];
        if (r.ok && r.value != null) {
            try {
                const parsed = JSON.parse(r.value);
                if (Array.isArray(parsed)) {
                    arr = parsed.map((e) => (typeof e === 'object' ? JSON.stringify(e) : String(e)));
                }
                else {
                    arr = [r.value];
                }
            }
            catch {
                arr = r.value.split(',').map((x) => x.trim()).filter(Boolean);
            }
        }
        lists[name] = arr;
        minLen = Math.min(minLen, arr.length);
    }
    if (!isFinite(minLen))
        minLen = 0;
    const out = [];
    for (let idx = 0; idx < minLen; idx++) {
        const child = { ...ctx };
        const bindings = [];
        for (const name of names) {
            child[name] = lists[name][idx];
            bindings.push({
                name,
                defExpr: defExprs[name],
                index: idx,
                valuePreview: lists[name][idx].length > 80 ? lists[name][idx].slice(0, 80) + '…' : lists[name][idx],
            });
        }
        out.push({ ctx: child, bindings });
    }
    return out;
}
/**
 * DFS 遍历 dsl，携带 ctx(foreach 绑定)、绑定链、最近 description。
 * 命中目标字段的 match 时，带 trace 求值其 query，若空且路径上所有 condition 通过 → culprit。
 */
export function findEmptyValueCulprits(dsl, suspectSolrFields) {
    const culprits = [];
    function visit(node, ctx, chain, lastDesc) {
        if (node == null || typeof node !== 'object')
            return;
        if (Array.isArray(node)) {
            for (const item of node)
                visit(item, ctx, chain, lastDesc);
            return;
        }
        if (node.if && typeof node.if === 'object') {
            const ifn = node.if;
            const desc = typeof ifn.description === 'string' ? ifn.description : lastDesc;
            const cond = ifn.condition;
            if (cond !== undefined && cond !== null) {
                const cs = String(cond);
                let pass;
                if (cs === 'true')
                    pass = true;
                else if (cs === 'false')
                    pass = false;
                else if (isFuncExpression(cs))
                    pass = evalFuncAsBool(cs, ctx);
                else
                    pass = true;
                if (pass === false)
                    return;
            }
            visit(ifn.query, ctx, chain, desc);
            return;
        }
        if (node.foreach && typeof node.foreach === 'object') {
            const fe = node.foreach;
            const params = fe.params && typeof fe.params === 'object' ? fe.params : {};
            const expanded = expandForeachParams(params, ctx);
            for (const e of expanded)
                visit(fe.query, e.ctx, [...chain, ...e.bindings], lastDesc);
            return;
        }
        if (node.match && typeof node.match === 'object') {
            for (const [field, spec] of Object.entries(node.match)) {
                const hit = suspectSolrFields.some((sf) => fieldMatches(field, sf));
                if (!hit)
                    continue;
                const queryExpr = spec?.query;
                if (typeof queryExpr !== 'string')
                    continue;
                const tr = evalFuncTraced(queryExpr, ctx);
                const isEmpty = tr.ok && tr.finalEmpty;
                if (isEmpty) {
                    culprits.push({
                        description: lastDesc,
                        field,
                        queryExpr,
                        binding: ctx,
                        bindingChain: chain,
                        traceSteps: tr.steps,
                        emptyVar: describeEmptyVar(chain, tr.steps),
                        reason: explainEmpty(tr.steps, chain),
                    });
                }
            }
            return;
        }
        for (const v of Object.values(node))
            visit(v, ctx, chain, lastDesc);
    }
    visit(dsl, {}, [], undefined);
    return culprits;
}
/** 点名导致空的变量：foreach 最内层 param 名 + getByKey 取空的那级 key 路径 */
function describeEmptyVar(chain, steps) {
    const innerVar = chain.length ? chain[chain.length - 1].name : '(无foreach变量)';
    // 找第一个产出空的 getByKey 步骤的 key
    const emptyStep = steps.find((s) => s.empty && s.fn === 'getByKey');
    const allKeys = steps.filter((s) => s.fn === 'getByKey').map((s) => s.arg).filter(Boolean);
    const keyPath = allKeys.join('.');
    if (emptyStep) {
        return `foreach 变量 {{${innerVar}}} 的 ${keyPath} 取到空值（在 key='${emptyStep.arg}' 处变空）`;
    }
    return `foreach 变量 {{${innerVar}}} 经 ${keyPath} 求值为空`;
}
/** 解释：绑定链（值从哪个 param 第几项来）+ 取值链（哪一级 key 空） */
function explainEmpty(steps, chain) {
    const chainStr = chain
        .map((b) => `${b.name}=${b.defExpr.length > 30 ? b.defExpr.slice(0, 30) + '…' : b.defExpr}[第${b.index}项]`)
        .join(' → ');
    const stepStr = steps
        .filter((s) => s.fn === 'getByKey' || s.fn === 'get' || s.fn === 'getByIndex')
        .map((s) => `${s.fn}('${s.arg}')→${s.empty ? '空' : '「' + (s.output ?? '') + '」'}`)
        .join(' → ');
    return `绑定链: ${chainStr || '(无)'}；取值链: ${stepStr || '(无)'}`;
}
