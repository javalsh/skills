/**
 * foreach params 表达式（func 语言）的解析 + 求值，逐字节复刻 java-s-dsl 的 ValueSourceParser/ValueSource。
 * 仅用于静态分析"foreach 子查询 value 是否会求值为空"，不是运行时引擎。
 *
 * 支持的 function（来源 com.zhaopin.dsl.util.lang.func）：
 *   getByKey(json, keyPath[, def])  逗号分隔 keyPath 逐层下钻 fastjson 对象；缺失给 def，否则抛错。返回 root.toString()
 *   get / getByIndex(list, index[, sep])  按 sep(默认',') 切分取第 index 项（越界抛错）
 *   equals(a, b[, ignoreCase])      字符串相等 → "true"/"false"
 *   containsAny(a, b[, ignoreCase]) 两个列表(默认逗号)是否有交集 → "true"/"false"
 *   not(boolStr)                    "true"→"false"，"false"→"true"，否则抛错
 *   and(a,...) / or(a,...)          全/任一为 "true"
 * 字面量：'...'(单引号) 字符串、{{name}} 占位（绑定到 ctx 的具体值）。
 */
/** 该字符串是否像一个 func 表达式（含已知函数名+括号）。 */
export function isFuncExpression(value) {
    if (!value || !(value.includes('(') && value.includes(')')))
        return false;
    return /\b(getByKey|getByIndex|get|equals|containsAny|not|and|or)\s*\(/.test(value);
}
class Parser {
    s;
    i = 0;
    constructor(s) {
        this.s = s;
    }
    ws() {
        while (this.i < this.s.length && /\s/.test(this.s[this.i]))
            this.i++;
    }
    parse() {
        this.ws();
        const n = this.parseExpr();
        this.ws();
        if (this.i < this.s.length)
            throw new Error(`func 解析残留: ...${this.s.slice(this.i, this.i + 20)}`);
        return n;
    }
    parseExpr() {
        this.ws();
        const c = this.s[this.i];
        if (c === "'" || c === '"')
            return this.parseString(c);
        if (c === '{' && this.s[this.i + 1] === '{')
            return this.parsePlaceholder();
        return this.parseCallOrBareWord();
    }
    parseString(quote) {
        this.i++; // 开引号
        let out = '';
        while (this.i < this.s.length && this.s[this.i] !== quote) {
            if (this.s[this.i] === '\\' && this.i + 1 < this.s.length) {
                out += this.s[this.i + 1];
                this.i += 2;
            }
            else {
                out += this.s[this.i++];
            }
        }
        this.i++; // 闭引号
        // 字面量里也可能含 {{name}}：标成 str，求值时再替换
        return { kind: 'str', value: out };
    }
    parsePlaceholder() {
        this.i += 2; // {{
        let name = '';
        while (this.i < this.s.length && !(this.s[this.i] === '}' && this.s[this.i + 1] === '}')) {
            name += this.s[this.i++];
        }
        this.i += 2; // }}
        return { kind: 'placeholder', name: name.trim() };
    }
    parseCallOrBareWord() {
        let name = '';
        while (this.i < this.s.length && /[A-Za-z0-9_]/.test(this.s[this.i]))
            name += this.s[this.i++];
        this.ws();
        if (this.s[this.i] === '(') {
            this.i++; // (
            const args = [];
            this.ws();
            if (this.s[this.i] !== ')') {
                do {
                    args.push(this.parseExpr());
                    this.ws();
                } while (this.s[this.i] === ',' && ++this.i);
            }
            this.ws();
            if (this.s[this.i] !== ')')
                throw new Error(`func 缺少 ) : ${name}(`);
            this.i++; // )
            return { kind: 'call', name, args };
        }
        // 裸词（如 true/false/数字）当字面量
        return { kind: 'str', value: name };
    }
}
// ───────────────────────── 求值（复刻 java 语义） ─────────────────────────
/** 把 {{name}} 在串里替换为 ctx 值（字面量里嵌占位也支持） */
function substitute(s, ctx) {
    return s.replace(/\{\{\s*([^}]+?)\s*\}\}/g, (_, name) => ctx[name] ?? '');
}
/** fastjson 风格的 JSON 解析（容错：失败返回 null） */
function tryParseJson(s) {
    try {
        return JSON.parse(s);
    }
    catch {
        return undefined;
    }
}
/** getByKey：逗号路径逐层下钻，缺失给 def 否则抛。复刻 GetByKeyValueSource。 */
function evalGetByKey(jsonString, keyPath, defValue) {
    const keys = keyPath.split(',').map((k) => k.trim());
    if (keys.length === 0)
        throw new Error('getByKey: no keys');
    let root = tryParseJson(jsonString);
    for (const key of keys) {
        if (root == null || typeof root !== 'object') {
            if (defValue == null)
                throw new Error(`get by key error: ${keyPath}`);
            return defValue;
        }
        root = root[key];
        if (root == null) {
            if (defValue == null)
                throw new Error(`get by key error: ${keyPath}`);
            return defValue;
        }
    }
    // java 返回 root.toString()：对象→JSON、标量→原值串
    return typeof root === 'object' ? JSON.stringify(root) : String(root);
}
/** 列表切分（默认逗号），复刻 resolveListString 大致行为 */
function resolveList(s, sep = ',') {
    if (s == null)
        return [];
    return s.split(new RegExp(sep)).map((x) => x.trim()).filter((x) => x.length > 0);
}
function evalNode(node, ctx) {
    switch (node.kind) {
        case 'str':
            return substitute(node.value, ctx);
        case 'placeholder':
            // java 是先把 {{name}} 文本替换进表达式再解析；这里等价：占位求值=绑定值
            return ctx[node.name] ?? '';
        case 'call': {
            const a = (idx) => evalNode(node.args[idx], ctx);
            switch (node.name) {
                case 'getByKey': {
                    const json = a(0);
                    const keyPath = a(1);
                    const def = node.args.length > 2 ? a(2) : undefined;
                    return evalGetByKey(json, keyPath, def);
                }
                case 'get':
                case 'getByIndex': {
                    const list = a(0);
                    const index = parseInt(a(1), 10);
                    const sep = node.args.length > 2 ? a(2) : ',';
                    const arr = resolveList(list, sep);
                    if (index < 0 || index >= arr.length)
                        throw new Error(`index out of range: get(${list},${index})`);
                    return arr[index];
                }
                case 'equals': {
                    const x = a(0);
                    const y = a(1);
                    const ic = node.args.length > 2 && a(2).toLowerCase() === 'true';
                    return (ic ? x.toLowerCase() === y.toLowerCase() : x === y) ? 'true' : 'false';
                }
                case 'containsAny': {
                    const ic = node.args.length > 2 && a(2).toLowerCase() === 'true';
                    const la = resolveList(a(0)).map((x) => (ic ? x.toLowerCase() : x));
                    const lb = resolveList(a(1)).map((x) => (ic ? x.toLowerCase() : x));
                    return la.some((x) => lb.includes(x)) ? 'true' : 'false';
                }
                case 'not': {
                    const v = a(0);
                    if (v.toLowerCase() === 'true')
                        return 'false';
                    if (v.toLowerCase() === 'false')
                        return 'true';
                    throw new Error(`not a bool value in not: ${v}`);
                }
                case 'and': {
                    for (const arg of node.args) {
                        const v = evalNode(arg, ctx);
                        if (v.toLowerCase() === 'false')
                            return 'false';
                        if (v.toLowerCase() !== 'true')
                            throw new Error(`not a bool value in and: ${v}`);
                    }
                    return 'true';
                }
                case 'or': {
                    for (const arg of node.args) {
                        const v = evalNode(arg, ctx);
                        if (v.toLowerCase() === 'true')
                            return 'true';
                        if (v.toLowerCase() !== 'false')
                            throw new Error(`not a bool value in or: ${v}`);
                    }
                    return 'false';
                }
                default:
                    throw new Error(`未知 func: ${node.name}`);
            }
        }
    }
}
/**
 * 求值一个 func 表达式（或纯字面量/占位）。
 * @param expr 形如 getByKey(getByKey('{{andTag}}','jobType'),'codeList')
 * @param ctx  {{name}} → 具体值（如 { andTag: '{"jobType":{"codeList":""}}' }）
 */
export function evalFuncExpression(expr, ctx = {}) {
    // 非 func：当作字面量（含占位替换）直接返回
    if (!isFuncExpression(expr)) {
        return { ok: true, value: substitute(expr, ctx) };
    }
    try {
        const ast = new Parser(expr).parse();
        return { ok: true, value: evalNode(ast, ctx) };
    }
    catch (e) {
        return { ok: false, error: e?.message ?? '求值失败' };
    }
}
/** 求值为布尔（condition 用）。非法/抛错按 java 行为视作 false 不安全——这里返回 undefined 让调用方决定。 */
export function evalFuncAsBool(expr, ctx = {}) {
    const r = evalFuncExpression(expr, ctx);
    if (!r.ok || r.value == null)
        return undefined;
    if (r.value.toLowerCase() === 'true')
        return true;
    if (r.value.toLowerCase() === 'false')
        return false;
    return undefined;
}
function preview(s, n = 60) {
    if (s == null)
        return '';
    return s.length > n ? s.slice(0, n) + '…' : s;
}
function evalNodeTraced(node, ctx, steps) {
    switch (node.kind) {
        case 'str':
            return substitute(node.value, ctx);
        case 'placeholder':
            return ctx[node.name] ?? '';
        case 'call': {
            const a = (idx) => evalNodeTraced(node.args[idx], ctx, steps);
            switch (node.name) {
                case 'getByKey': {
                    const json = a(0);
                    const keyPath = a(1);
                    const def = node.args.length > 2 ? a(2) : undefined;
                    const out = evalGetByKey(json, keyPath, def);
                    steps.push({
                        fn: 'getByKey',
                        arg: keyPath,
                        inputPreview: preview(json),
                        output: out,
                        empty: out === '' || out == null,
                    });
                    return out;
                }
                case 'get':
                case 'getByIndex': {
                    const list = a(0);
                    const index = parseInt(a(1), 10);
                    const sep = node.args.length > 2 ? a(2) : ',';
                    const arr = resolveList(list, sep);
                    if (index < 0 || index >= arr.length)
                        throw new Error(`index out of range: get(${list},${index})`);
                    const out = arr[index];
                    steps.push({ fn: node.name, arg: String(index), inputPreview: preview(list), output: out, empty: out === '' });
                    return out;
                }
                case 'equals': {
                    const x = a(0);
                    const y = a(1);
                    const ic = node.args.length > 2 && a(2).toLowerCase() === 'true';
                    return (ic ? x.toLowerCase() === y.toLowerCase() : x === y) ? 'true' : 'false';
                }
                case 'containsAny': {
                    const ic = node.args.length > 2 && a(2).toLowerCase() === 'true';
                    const la = resolveList(a(0)).map((x) => (ic ? x.toLowerCase() : x));
                    const lb = resolveList(a(1)).map((x) => (ic ? x.toLowerCase() : x));
                    return la.some((x) => lb.includes(x)) ? 'true' : 'false';
                }
                case 'not': {
                    const v = a(0);
                    if (v.toLowerCase() === 'true')
                        return 'false';
                    if (v.toLowerCase() === 'false')
                        return 'true';
                    throw new Error(`not a bool value in not: ${v}`);
                }
                case 'and': {
                    for (const arg of node.args) {
                        const v = evalNodeTraced(arg, ctx, steps);
                        if (v.toLowerCase() === 'false')
                            return 'false';
                        if (v.toLowerCase() !== 'true')
                            throw new Error(`not a bool value in and: ${v}`);
                    }
                    return 'true';
                }
                case 'or': {
                    for (const arg of node.args) {
                        const v = evalNodeTraced(arg, ctx, steps);
                        if (v.toLowerCase() === 'true')
                            return 'true';
                        if (v.toLowerCase() !== 'false')
                            throw new Error(`not a bool value in or: ${v}`);
                    }
                    return 'false';
                }
                default:
                    throw new Error(`未知 func: ${node.name}`);
            }
        }
    }
}
/** 带 trace 的求值：返回值 + 每步 getByKey/get 的取值链，用于精确指出"哪一级 key 变空"。 */
export function evalFuncTraced(expr, ctx = {}) {
    if (!isFuncExpression(expr)) {
        const v = substitute(expr, ctx);
        return { ok: true, value: v, steps: [], finalEmpty: v === '' || v == null };
    }
    const steps = [];
    try {
        const ast = new Parser(expr).parse();
        const v = evalNodeTraced(ast, ctx, steps);
        return { ok: true, value: v, steps, finalEmpty: v === '' || v == null };
    }
    catch (e) {
        return { ok: false, error: e?.message ?? '求值失败', steps, finalEmpty: false };
    }
}
