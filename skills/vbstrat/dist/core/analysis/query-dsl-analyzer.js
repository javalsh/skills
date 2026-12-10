/**
 * query-dsl func 函数报错分析器。
 *
 * 识别 "Evaluate as String error: <expr>" 和 "Expected integer instead of quoted string" 两类报错，
 * 定位具体函数+参数位置，给出修复建议（加/去单引号）。
 *
 * 知识来源：knowledge/query-dsl/foreach-functions.md
 * 源码来源：java-s-dsl/dsl-api/.../lang/func/ValueSourceParser.java
 */
// ── 参数约束知识表（来自 ValueSourceParser 源码）──────────────────
/** 哪些参数位置要求字符串字面量（强转 (String) 不能是 Long/Double/Boolean） */
const STRING_REQUIRED_PARAMS = {
    getByKey: [0, 1, 2], // json, keyPath, defaultValue 均要求 String
    getListByKey: [0, 1], // json, keyPath 要求 String；topN 是 parseInt()
    containsAny: [0, 1], // listA, listB 要求 String；ignoreCase 是 parseArg()
    equals: [0, 1], // a, b 要求 String；ignoreCase 是 parseArg()
};
/** 哪些参数位置要求整数字面量（parseInt()，带引号反而报错） */
const INTEGER_REQUIRED_PARAMS = {
    get: [1], // list, index, delimiter — index 必须是整数
    getByIndex: [1],
    getListByKey: [2], // topN 是 parseInt()
};
/** 函数参数语义说明（用于生成友好错误消息） */
const PARAM_DESCRIPTIONS = {
    getByKey: ['json字符串', 'key路径', '默认值（可选）'],
    getListByKey: ['json字符串', 'key路径', 'topN取前N条（可选）'],
    get: ['列表字符串', '下标（整数）', '分隔符（可选）'],
    getByIndex: ['列表字符串', '下标（整数）', '分隔符（可选）'],
    containsAny: ['列表A', '列表B', 'ignoreCase（可选）'],
    equals: ['字符串A', '字符串B', 'ignoreCase（可选）'],
};
// ── 解析函数表达式提取参数 ─────────────────────────────────────────
/**
 * 简单提取函数调用的参数列表字符串（不处理嵌套括号中的逗号）。
 * 返回 [funcName, [arg1, arg2, ...]]
 */
function parseFuncCall(expr) {
    const m = expr.match(/^(\w+)\s*\((.+)\)\s*$/s);
    if (!m)
        return null;
    const name = m[1];
    // 简单分割参数：处理括号嵌套
    const argsStr = m[2];
    const args = [];
    let depth = 0, start = 0;
    for (let i = 0; i < argsStr.length; i++) {
        const ch = argsStr[i];
        if (ch === '(' || ch === '{')
            depth++;
        else if (ch === ')' || ch === '}')
            depth--;
        else if (ch === ',' && depth === 0) {
            args.push(argsStr.slice(start, i).trim());
            start = i + 1;
        }
    }
    args.push(argsStr.slice(start).trim());
    return { name, args };
}
/** 判断一个参数是否是"裸数值"（没有引号，是整数或小数字面量） */
function isBareNumber(arg) {
    return /^[+-]?\d+(\.\d+)?$/.test(arg.trim());
}
/** 判断一个参数是否是引号字符串 */
function isQuotedString(arg) {
    const t = arg.trim();
    return (t.startsWith("'") && t.endsWith("'")) || (t.startsWith('"') && t.endsWith('"'));
}
/** 给参数加单引号 */
function addQuotes(arg) {
    const t = arg.trim();
    if (isQuotedString(t))
        return t; // 已有引号
    return `'${t}'`;
}
/** 重建带修复的函数表达式 */
function rebuildExpr(name, args) {
    return `${name}(${args.join(',')})`;
}
// ── 主分析入口 ────────────────────────────────────────────────────
/** 从单条异常字符串中识别并诊断 query-dsl func 报错 */
export function analyzeQueryDslException(exc) {
    // 1) Evaluate as String error
    const evalErrMatch = exc.match(/Evaluate as String error:\s*([^\s,;)]+(?:\([^)]*\))?[^\s,;]*)/);
    if (evalErrMatch) {
        const rawExpr = evalErrMatch[1];
        return diagnoseEvalAsString(rawExpr, exc);
    }
    // 2) Expected integer instead of quoted string
    const intErrMatch = exc.match(/Expected integer instead of quoted string[:\s]*([^\s,]+)/);
    if (intErrMatch) {
        return {
            errorType: 'integer-expected',
            errorSummary: exc.slice(0, 200),
            funcExpr: intErrMatch[1],
            detail: '某函数的整数参数（如 get/getByIndex 的 index，getListByKey 的 topN）被错误地加了引号。',
            fix: '把该参数的引号去掉，直接写整数字面量，如 get({{list}},0) 而非 get({{list}},\'0\')',
        };
    }
    // 3) com.zhaopin.dsl 类报错但不是上面两种
    if (exc.includes('com.zhaopin.dsl') || exc.includes('FuncEvaluator') || exc.includes('ValueSourceParser')) {
        return {
            errorType: 'unknown-dsl',
            errorSummary: exc.slice(0, 200),
            detail: '检测到 query-dsl func 引擎报错，但未能匹配到具体函数/参数。建议人工核对 foreach query 中 lang=func 的表达式。',
            fix: '检查 foreach query 里所有 lang=func 表达式，确认：字符串参数加了单引号（\'..\'），整数参数（get/getByIndex/getListByKey 的 index/topN）没有引号。',
        };
    }
    return null;
}
function diagnoseEvalAsString(rawExpr, fullExc) {
    const parsed = parseFuncCall(rawExpr);
    if (!parsed) {
        return {
            errorType: 'eval-as-string',
            errorSummary: fullExc.slice(0, 200),
            funcExpr: rawExpr,
            detail: `函数表达式 "${rawExpr}" 因某参数不是字符串（整数/小数/布尔字面量被强转 String 失败）。`,
            fix: '把整数/小数字面量参数加单引号：如 18 → \'18\'，99 → \'99\'。',
        };
    }
    const { name, args } = parsed;
    const reqPositions = STRING_REQUIRED_PARAMS[name] ?? [];
    // 找第一个有问题的参数
    let badIdx = -1;
    let badVal = '';
    for (const pos of reqPositions) {
        if (pos >= args.length)
            continue;
        const arg = args[pos];
        // 裸数值 → 肯定错
        if (isBareNumber(arg)) {
            badIdx = pos;
            badVal = arg;
            break;
        }
        // true/false 字面量被当作 ConstBoolValueSource，强转 String 也会失败
        if (arg === 'true' || arg === 'false') {
            badIdx = pos;
            badVal = arg;
            break;
        }
    }
    // 生成修复后表达式
    let fixedExpr;
    if (badIdx >= 0) {
        const fixedArgs = args.map((a, i) => {
            if (reqPositions.includes(i) && (isBareNumber(a) || a === 'true' || a === 'false')) {
                return addQuotes(a);
            }
            return a;
        });
        fixedExpr = rebuildExpr(name, fixedArgs);
    }
    const paramNames = PARAM_DESCRIPTIONS[name] ?? [];
    const paramDesc = badIdx >= 0 ? `第${badIdx + 1}参数（${paramNames[badIdx] ?? '参数' + (badIdx + 1)}）` : '某参数';
    const detail = badIdx >= 0
        ? `函数 \`${name}\` 的${paramDesc} \`${badVal}\` 是${isBareNumber(badVal) ? '数值' : '布尔'}字面量，但该参数要求字符串类型（源码用 \`(String) fp.parseValueSource().evaluate()\` 强转）。` +
            `Long/Double/Boolean 不能强转 String → ClassCastException。`
        : `函数 \`${name}\` 中某个需要字符串的参数传入了非字符串值。检查以下位置：${reqPositions.map(i => `第${i + 1}参数`).join('、')}。`;
    return {
        errorType: 'eval-as-string',
        errorSummary: fullExc.slice(0, 200),
        funcExpr: rawExpr,
        funcName: name,
        badParam: badIdx >= 0 ? { index: badIdx, value: badVal } : undefined,
        detail,
        fix: badIdx >= 0
            ? `把 \`${badVal}\` 改为 \`'${badVal}'\`（加单引号）。` + (fixedExpr ? `\n  修复后：${fixedExpr}` : '')
            : '在所有需要字符串的参数位置加单引号。',
        fixedExpr,
    };
}
/** 渲染 QueryDslDiagnosis 为人类可读文本 */
export function renderQueryDslDiagnosis(d, index) {
    const lines = [];
    lines.push(`\n  [${index}] query-dsl func 报错 (${d.errorType})`);
    if (d.funcExpr)
        lines.push(`      出错表达式: ${d.funcExpr}`);
    if (d.badParam)
        lines.push(`      问题参数:   第${d.badParam.index + 1}参数 = ${d.badParam.value}（需加单引号）`);
    lines.push(`      详情: ${d.detail}`);
    lines.push(`      修复: ${d.fix}`);
    return lines.join('\n');
}
