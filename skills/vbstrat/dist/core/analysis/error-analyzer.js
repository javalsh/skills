/**
 * actuator 报错分析框架。可扩展的 analyzer 注册表：每个 analyzer 匹配一类 exception 模式 → 产出诊断。
 * 当前实现：query-string-missing（空 v 叶子 → foreach 求值消歧 → 回溯 dsl description）。
 *
 * 入口 analyzeResponse(response)：遍历 debugger.nodes.RECALL[*].recallDebuggerInfos[*]，
 * 对有 exceptions 的召回路逐个跑 analyzer，汇总诊断。
 */
import { scanSolrRequest } from './solr-parser.js';
import { findEmptyValueCulprits } from './foreach-eval.js';
/** 提取异常摘要里的核心错误词 */
function summarizeException(exc) {
    if (/query string missing/i.test(exc))
        return 'query string missing';
    const m = exc.match(/error:\s*([^,\n]+)/i);
    return m ? m[1].trim().slice(0, 120) : exc.slice(0, 120);
}
// ── analyzer: query string missing（空 v 叶子 + foreach 消歧）──
const queryStringMissingAnalyzer = {
    id: 'query-string-missing',
    matches(exceptions) {
        return exceptions.some((e) => /query string missing/i.test(e));
    },
    analyze(ctx) {
        const out = [];
        const scan = scanSolrRequest(ctx.originalRequest);
        if (scan.emptyVSuspects.length === 0) {
            // solr 侧没找到空 v 叶子：给出兜底诊断
            out.push({
                nodeId: ctx.nodeId,
                recallPath: ctx.recallPath,
                analyzer: this.id,
                errorSummary: 'query string missing',
                detail: '已扫描 originalRequest 的 q/fq，未发现空 v 的叶子匹配子句（已排除 qrange）。' +
                    '可能是其它类型的空查询，请人工核对 originalRequest。',
            });
            return out;
        }
        const suspectFields = [...new Set(scan.emptyVSuspects.map((l) => l.field).filter(Boolean))];
        const culprits = ctx.dsl ? findEmptyValueCulprits(ctx.dsl, suspectFields) : [];
        // 把每个空 v 叶子 → 对应 culprit（按字段配） 组成诊断
        for (const leaf of scan.emptyVSuspects) {
            const matched = culprits.filter((c) => suspectFieldOf(c, leaf));
            if (matched.length === 0) {
                out.push({
                    nodeId: ctx.nodeId,
                    recallPath: ctx.recallPath,
                    analyzer: this.id,
                    field: leaf.field,
                    errorSummary: 'query string missing',
                    rootCause: `${leaf.origin} 中 ${leaf.raw} 的 v 为空`,
                    detail: ctx.dsl
                        ? '已在 dsl 中按字段查找 foreach match 候选，但未求值出空（可能 dsl 形态不含 foreach，或绑定数据缺失）。建议人工核对该字段的 match condition 是否漏判空。'
                        : '该召回路无 dsl 数据，无法回溯到具体 dsl。',
                    suggestion: '检查该字段 match 的 condition 是否对空值做了拦截（如 not(isNull(...))）。',
                });
                continue;
            }
            for (const c of matched) {
                out.push({
                    nodeId: ctx.nodeId,
                    recallPath: ctx.recallPath,
                    analyzer: this.id,
                    field: leaf.field,
                    errorSummary: 'query string missing',
                    rootCause: `${leaf.origin} 中 ${leaf.raw} 的 v 为空`,
                    dslDescription: c.description,
                    emptyVar: c.emptyVar,
                    detail: `对应 DSL（description=「${c.description ?? '?'}」）的 match ${c.field} 的 query=${c.queryExpr}。\n` +
                        `      ${c.emptyVar}。\n` +
                        `      ${c.reason}\n` +
                        `      该 match 的 condition 未拦住空值，故展开出空 v → query string missing。`,
                    suggestion: '给该 match 的 condition 增加非空校验（如把 not(equals(...,\'-1\')) 改为同时排除空串），或在数据侧保证该 key 非空。',
                });
            }
        }
        return out;
    },
};
/** culprit 的字段是否对应该叶子（字段名末段一致） */
function suspectFieldOf(c, leaf) {
    if (!leaf.field)
        return false;
    const last = leaf.field.includes('.') ? leaf.field.slice(leaf.field.lastIndexOf('.') + 1) : leaf.field;
    return c.field === last || c.field === leaf.field;
}
// ── analyzer: undefined field（字段在该 collection 不存在）──
const undefinedFieldAnalyzer = {
    id: 'undefined-field',
    matches(exceptions) {
        return exceptions.some((e) => /undefined field/i.test(e));
    },
    analyze(ctx) {
        const out = [];
        for (const exc of ctx.exceptions) {
            const m = exc.match(/undefined field:\s*"?([^",\n]+)"?/i);
            if (!m)
                continue;
            const field = m[1].trim();
            const cm = exc.match(/\/solr\/([A-Za-z0-9_]+)/);
            const collection = cm ? cm[1] : undefined;
            out.push({
                nodeId: ctx.nodeId,
                recallPath: ctx.recallPath,
                analyzer: this.id,
                field,
                errorSummary: 'undefined field',
                rootCause: `字段 ${field} 在 collection ${collection ?? '?'} 上不存在（undefined field）`,
                detail: `该召回路查询用到字段 ${field}，但目标索引 ${collection ?? '?'} 没有这个字段。` +
                    `常见于：召回路投递到了错误的 collection，或字段名写错/该集合无此字段。`,
                suggestion: `用 vbstrat fields 查证该 businessType 下 ${field} 是否存在；核对此召回节点是否本该查 ${collection ?? '该集合'}。`,
            });
        }
        return out;
    },
};
/** 以字段名为直接子 key 的语法：其下一层 key 是字段名，再下一层才是 {表达式, lang} */
const FIELD_WRAPPER_SYNTAX = new Set([
    'range', 'match', 'match_boolean', 'ngram_match', 'prefix',
    'span_near', 'span_score', 'payload_score', 'payload_boost', 'payload_check',
    'distance', 'knn', 'term', 'terms',
]);
/** 未加单引号的 func 模板调用特征：函数名后紧跟 {{（第一参数是裸模板变量）——与承载语法无关 */
const UNQUOTED_FUNC_TEMPLATE = /\b(?:getByKey|getListByKey|getByIndex|get|containsAny|equals)\s*\(\s*\{\{/;
/**
 * 递归下钻整棵 DSL，找出所有「func 函数第一参数是未加引号模板变量」的字符串表达式。
 * 不预设承载语法（range/match/dis_max/script/foreach 皆可），只认表达式特征本身；
 * 沿途记录最近祖先 description + 语法定位（syntax/field），便于回溯到出问题的语法节点。
 */
function findFuncExprHits(node, ctx = {}, out = []) {
    if (!node || typeof node !== 'object')
        return out;
    const desc = typeof node.description === 'string' ? node.description : ctx.desc;
    // 扫描当前对象的直接字符串属性，命中裸模板 func 调用
    const exprs = {};
    for (const [key, val] of Object.entries(node)) {
        if (typeof val === 'string' && UNQUOTED_FUNC_TEMPLATE.test(val))
            exprs[key] = val;
    }
    if (Object.keys(exprs).length > 0) {
        const gk = ctx.grandKey;
        const pk = ctx.parentKey;
        const syntax = gk && FIELD_WRAPPER_SYNTAX.has(gk) ? gk : pk;
        const field = gk && FIELD_WRAPPER_SYNTAX.has(gk) ? pk : undefined;
        out.push({ syntax, field, exprs, description: desc });
    }
    for (const [key, val] of Object.entries(node)) {
        if (Array.isArray(val)) {
            for (const item of val)
                findFuncExprHits(item, { desc, parentKey: key, grandKey: ctx.parentKey }, out);
        }
        else if (val && typeof val === 'object') {
            findFuncExprHits(val, { desc, parentKey: key, grandKey: ctx.parentKey }, out);
        }
    }
    return out;
}
// ── analyzer: foreach-func-unquoted-arg（foreach lang=func 入参未加单引号）──
//
// 触发链路：
//   1. exception 含 "Evaluate as String error" + "getByKey"
//   2. Caused by: com.zhaopin.dsl.util.lang.func.SyntaxError: Expected identifier at pos N str='...'
//      → lang.func 包名 → 确定是 foreach 的 func 分支
//   3. 从 ctx.dsl 中找到原始模板表达式（含 {{varName}}）
//   4. 检测两类问题：
//      a. {{varName}} 变量占位符未加单引号（展开后是裸对象/数组）
//      b. 数字字面量参数（如 18、99）未加单引号
//
const foreachFuncUnquotedArgAnalyzer = {
    id: 'foreach-func-unquoted-arg',
    matches(exceptions) {
        return exceptions.some((e) => /com\.zhaopin\.dsl\.util\.lang\.func\.SyntaxError.*Expected identifier/i.test(e) ||
            (/Evaluate as String error/i.test(e) && /getByKey.*lang\.func|lang\.func.*getByKey/i.test(e)) ||
            (/Evaluate as String error.*getByKey/i.test(e) && /lang\.func/i.test(e)));
    },
    analyze(ctx) {
        const out = [];
        for (const exc of ctx.exceptions) {
            if (!/com\.zhaopin\.dsl\.util\.lang\.func\.SyntaxError/i.test(exc) &&
                !/Evaluate as String error/i.test(exc))
                continue;
            // 从报错提取展开后的表达式
            const causedByM = exc.match(/SyntaxError[^:]*:\s*Expected identifier at pos\s*(\d+)\s+str='([^'\\]*)'/);
            const evalErrM = exc.match(/Evaluate as String error:\s*([^\n,)]{1,200})/);
            const pos = causedByM ? parseInt(causedByM[1], 10) : undefined;
            const expandedExpr = causedByM ? causedByM[2] : evalErrM?.[1]?.trim();
            // 从 dsl 中递归找原始模板（未加引号的 func 调用）——不预设承载语法，兼容 range/match/dis_max/script/foreach
            let templateExpr;
            let dslDescription;
            let templateField;
            let templateLocation;
            const hits = ctx.dsl ? findFuncExprHits(ctx.dsl) : [];
            if (hits.length > 0) {
                const hit = hits[0];
                templateExpr = Object.entries(hit.exprs).map(([k, v]) => `"${k}": "${v}"`).join(', ');
                dslDescription = hit.description;
                templateField = hit.field;
                templateLocation = [hit.syntax, hit.field].filter(Boolean).join('.');
            }
            // 分析问题
            const issues = [];
            const charAtPos = pos !== undefined && expandedExpr ? expandedExpr[pos] : undefined;
            const isUnquotedObject = charAtPos === '{';
            let badArg;
            if (isUnquotedObject && expandedExpr) {
                const sub = expandedExpr.slice(pos);
                const end = sub.indexOf('}');
                badArg = end >= 0 ? sub.slice(0, end + 1) : sub.slice(0, 60);
            }
            // 问题1：{{varName}} 未加单引号
            if (templateExpr && /\{\{[^}]+\}\}/.test(templateExpr)) {
                const vars = [...new Set(templateExpr.match(/\{\{([^}]+)\}\}/g) ?? [])];
                issues.push(`问题1：模板变量 ${vars?.join(', ')} 未加单引号。` +
                    `FunctionQuery 要求所有入参必须是单引号字符串。` +
                    `展开后 ${badArg ?? 'JSON对象/数组'} 是裸值，解析器不认。`);
            }
            // 问题2：数字字面量未加单引号（容忍第一参数是对象/数组，内部含逗号）
            const numSrc = templateExpr ?? expandedExpr ?? '';
            const numM = numSrc.match(/getByKey\([\s\S]*?,\s*'[^']*'\s*,\s*(\d+)\s*\)/);
            if (numM) {
                issues.push(`问题2：数字字面量 ${numM[1]} 未加单引号。` +
                    `FunctionQuery 的所有参数（包括数字）都必须是单引号字符串，写成 '${numM[1]}'。`);
            }
            // 组装诊断
            const detailLines = [
                `报错栈来自 \`com.zhaopin.dsl.util.lang.func\`（FunctionQParser/StrParser）`,
                `→ 定位到 \`lang: "func"\` 表达式在 FunctionQuery/ValueSourceParser 解析阶段报错。`,
                dslDescription ? `→ DSL（description=「${dslDescription}」）` : '',
                templateLocation ? `→ 命中语法节点：${templateLocation}（lang: "func"）` : '',
                templateExpr ? `→ 原始模板：${templateExpr}` : '',
                expandedExpr ? `→ 展开后表达式：${expandedExpr}` : '',
                pos !== undefined ? `→ 报错位置 pos ${pos}，字符='${charAtPos}'` : '',
                '',
                ...issues,
                '',
                '**根本原因**：FunctionQuery 的 getByKey(arg1, arg2, arg3) 要求所有参数都是单引号字符串。',
                '  · 变量占位符 {{varName}} 展开后是裸值（对象/数组/数字），解析器期望 identifier 但遇到 { 或其他非法字符',
                '  · 数字字面量（如 18、99）也必须写成 \'18\'、\'99\'',
            ];
            out.push({
                nodeId: ctx.nodeId,
                recallPath: ctx.recallPath,
                analyzer: this.id,
                dslDescription,
                field: templateField,
                errorSummary: 'func 表达式入参未加单引号（FunctionQuery SyntaxError）',
                rootCause: `${issues.length} 处问题：${issues.length > 0 ? issues.map((_, i) => `问题${i + 1}`).join('、') : '未识别'}`,
                detail: detailLines.filter(Boolean).join('\n      '),
                suggestion: '修复方法：\n' +
                    '  1. 模板中所有 {{varName}} 改为 \'{{varName}}\' （加单引号）\n' +
                    '  2. 所有数字字面量（18、99）改为 \'18\'、\'99\'\n' +
                    `  例：${templateExpr ? templateExpr.replace(/\{\{([^}]+)\}\}/g, "'{{$1}}'").replace(/,\s*(\d+)\s*\)/g, ",'$1')") : '"gte": "getByKey(\'{{orTag}}\',\'min\',\'18\')", "lte": "getByKey(\'{{orTag}}\',\'max\',\'99\')"'}`,
            });
        }
        return out;
    },
};
const ANALYZERS = [queryStringMissingAnalyzer, undefinedFieldAnalyzer, foreachFuncUnquotedArgAnalyzer];
/** 遍历 actuator 响应，对有 exceptions 的召回路跑 analyzer，汇总诊断。 */
export function analyzeResponse(response) {
    // 兼容两种格式：① actuate 保存的文件（有外层 wrapper）② 原始 API 响应
    const apiResponse = response?.response ?? response;
    const data = apiResponse?.data ?? apiResponse;
    const recallNodes = data?.debugger?.nodes?.RECALL;
    if (!Array.isArray(recallNodes))
        return [];
    const diagnoses = [];
    for (const node of recallNodes) {
        const nodeId = node?.nodeId;
        const infos = node?.debuggerInfo?.recallDebuggerInfos ?? {};
        for (const [recallPath, info] of Object.entries(infos)) {
            const exceptions = Array.isArray(info?.exceptions) ? info.exceptions : [];
            if (exceptions.length === 0)
                continue;
            const ctx = {
                nodeId,
                recallPath,
                exceptions,
                originalRequest: info?.originalRequest,
                dsl: info?.dsl,
            };
            let handled = false;
            for (const a of ANALYZERS) {
                if (a.matches(exceptions)) {
                    diagnoses.push(...a.analyze(ctx));
                    handled = true;
                }
            }
            if (!handled) {
                // 无 analyzer 认领：给原始摘要，不臆造
                diagnoses.push({
                    nodeId,
                    recallPath,
                    analyzer: 'generic',
                    errorSummary: summarizeException(exceptions[0]),
                    detail: '暂无针对此报错的专用分析器，原样呈现异常摘要。',
                });
            }
        }
    }
    return diagnoses;
}
/** 是否有任何召回路报错（供 actuate 决定是否触发分析） */
export function hasRecallExceptions(response) {
    // 兼容两种格式：① actuate 保存的文件（有外层 wrapper）② 原始 API 响应
    const apiResponse = response?.response ?? response;
    const data = apiResponse?.data ?? apiResponse;
    const recallNodes = data?.debugger?.nodes?.RECALL;
    if (!Array.isArray(recallNodes))
        return false;
    return recallNodes.some((n) => {
        const infos = n?.debuggerInfo?.recallDebuggerInfos ?? {};
        return Object.values(infos).some((i) => Array.isArray(i?.exceptions) && i.exceptions.length > 0);
    });
}
/** 把诊断渲染成人类可读多行文本（供 CLI 打印）。 */
export function renderDiagnoses(diagnoses) {
    if (diagnoses.length === 0)
        return '未发现可分析的报错。';
    const lines = [];
    lines.push(`\n⚠ 报错分析（${diagnoses.length} 条）`);
    diagnoses.forEach((d, i) => {
        const loc = `节点${d.nodeId ?? '?'}/召回路${d.recallPath ?? '?'}`;
        lines.push(`\n  [${i + 1}] ${loc}: ${d.errorSummary}`);
        if (d.rootCause)
            lines.push(`      根因: ${d.rootCause}`);
        if (d.dslDescription)
            lines.push(`      对应DSL: ${d.dslDescription}`);
        if (d.detail)
            lines.push(`      详情: ${d.detail}`);
        if (d.suggestion)
            lines.push(`      建议: ${d.suggestion}`);
    });
    return lines.join('\n');
}
